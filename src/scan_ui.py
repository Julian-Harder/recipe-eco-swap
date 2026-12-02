"""Streamlit inputs for reviewing recipe photos and looking up scanned barcodes."""

import hashlib
from collections.abc import Callable
from pathlib import Path

import streamlit as st
from streamlit.components.v1 import declare_component

from barcode_scan import read_barcodes, valid_gtin
from scanners import IMAGE_EXTENSIONS, ScanError, ingredient_fields, normalize_barcode, open_scan_photo, scan_recipe


_live_scanner = declare_component(
    "barcode_scanner", path=str(Path(__file__).with_name("components") / "barcode_scanner"),
)


def _photo_input(label: str, key: str):
    source = st.radio("Photo source", ["Upload photo", "Use camera"], horizontal=True, key=f"{key}_source")
    if source == "Use camera":
        return st.camera_input(label, key=f"{key}_camera")
    return st.file_uploader(label, type=IMAGE_EXTENSIONS, max_upload_size=10, key=f"{key}_upload")


def _save_draft(key: str) -> None:
    st.session_state[f"{key}_draft"] = st.session_state[key]


def render_recipe_scan(on_import: Callable[[str, list[str], dict | None, int | None], None]) -> None:
    """Let the user confirm the OCR output before opening it in My Recipe."""
    st.subheader("Read a recipe photo")
    st.caption("Use a clear photo of a printed English ingredient list. Crop tightly for the best results. "
               "The app reads the image on its server using Tesseract.")
    photo = _photo_input("Recipe photo", "recipe_scan")
    if st.button("Read recipe photo", disabled=photo is None):
        try:
            with st.spinner("Reading the recipe photo…"):
                result = scan_recipe(photo.getvalue())
        except ScanError as exc:
            st.error(str(exc))
        else:
            suggested = "\n".join(line.text for line in result.ingredients)
            st.session_state["recipe_scan_result"] = result
            st.session_state["recipe_scan_title_draft"] = "Scanned recipe"
            st.session_state["recipe_scan_lines_draft"] = suggested
            st.session_state["recipe_scan_title"] = "Scanned recipe"
            st.session_state["recipe_scan_lines"] = suggested

    result = st.session_state.get("recipe_scan_result")
    if result is None:
        return
    if not result.text:
        st.warning("No text was detected. Try a sharper photo with more light.")
        return

    st.markdown("**Review the ingredients**")
    if not result.ingredients:
        st.info("No ingredient lines could be identified. Open the detected text and enter the ingredients below.")
    with st.expander("Read all detected text"):
        st.text(result.text)
    needs_review = [line.text for line in result.ingredients if line.needs_review]
    if needs_review:
        st.warning("Check the highlighted lines against your photo. Some words or quantities were unclear or missing.")
        st.text("\n".join(needs_review))
    if result.servings:
        st.caption(f"Detected servings: {result.servings}. You can change this in My Recipe.")
    else:
        st.caption("Set the servings in My Recipe after importing.")

    for key in ("recipe_scan_title", "recipe_scan_lines"):
        if key not in st.session_state:
            st.session_state[key] = st.session_state[f"{key}_draft"]
    title = st.text_input("Recipe name", max_chars=120, key="recipe_scan_title",
                          on_change=_save_draft, args=("recipe_scan_title",))
    selected = st.text_area("Ingredients, one per line", key="recipe_scan_lines", height=200,
                            on_change=_save_draft, args=("recipe_scan_lines",))
    if not st.button("Use confirmed ingredients", type="primary"):
        return

    lines = [line.strip() for line in selected.splitlines() if line.strip()]
    if not lines:
        st.error("Enter at least one ingredient to continue.")
        return
    if len(lines) > 60 or any(len(line) > 280 for line in lines):
        st.error("Use up to 60 ingredients of 280 characters each.")
        return
    try:
        for line in lines:
            if not ingredient_fields(line)["name"]:
                raise ScanError("Each line needs an ingredient name.")
    except ScanError as exc:
        st.error(str(exc))
        return
    on_import(title.strip() or "Scanned recipe", lines, None, result.servings)


def _set_barcode(code: str) -> None:
    st.session_state["product_scan_current"] = code
    st.session_state["product_scan_manual"] = code


def _accept_live_barcode(event):
    if not isinstance(event, dict):
        return
    code, timestamp = event.get("code"), event.get("at")
    if type(timestamp) is not int or timestamp <= 0:
        return
    if not isinstance(code, str) or not code.isascii() or not valid_gtin(code):
        return
    if st.session_state.get("product_scan_last_live") != (timestamp, code):
        st.session_state["product_scan_last_live"] = timestamp, code
        _set_barcode(code)


def _render_barcode_upload():
    photo = st.file_uploader("Barcode photo", type=IMAGE_EXTENSIONS, max_upload_size=10, key="product_scan_upload")
    if photo is None:
        return
    data = photo.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    previous_digest, codes, error = st.session_state.get("product_scan_photo", (None, [], None))
    if digest != previous_digest:
        try:
            codes, error = read_barcodes(open_scan_photo(data, max_dimension=2400)), None
        except ImportError:
            codes, error = [], "Barcode photo reading requires OpenCV. Enter the digits below."
        except ScanError as exc:
            codes, error = [], str(exc)
        except ValueError:
            codes, error = [], "The barcode photo could not be read. Try a new photo or enter the digits."
        st.session_state["product_scan_photo"] = digest, codes, error
        if len(codes) == 1:
            _set_barcode(codes[0])
    if error:
        st.error(error)
    elif not codes:
        st.warning("No retail barcode was found. Try a sharper photo or enter the digits below.")
    elif len(codes) > 1:
        choice = st.selectbox("Choose a barcode in this photo", codes, index=None,
                              key=f"product_scan_choice_{digest[:12]}")
        if st.button("Use selected barcode", disabled=choice is None):
            _set_barcode(choice)
    else:
        st.caption(f"Barcode detected: {codes[0]}")
        if st.session_state.get("product_scan_current") != codes[0] and st.button("Use this barcode"):
            _set_barcode(codes[0])


def render_product_scan() -> str | None:
    """Return the selected product code for the existing Open Food Facts lookup."""
    mode = st.radio("Barcode source", ["Manual entry", "Live camera", "Upload photo"], horizontal=True)
    if mode == "Live camera":
        _accept_live_barcode(_live_scanner(key="product_scan_live", default=None))
    elif mode == "Upload photo":
        _render_barcode_upload()

    st.session_state.setdefault("product_scan_manual", st.session_state.get("product_scan_current", ""))
    with st.form("product_scan_lookup"):
        manual = st.text_input("Barcode", max_chars=20, placeholder="e.g. 3017620422003", key="product_scan_manual")
        submit = st.form_submit_button("Look up product", type="primary")
    if submit:
        code = normalize_barcode(manual)
        if code is None:
            st.session_state.pop("product_scan_current", None)
            st.error("Enter a barcode with 8, 12, 13 or 14 digits.")
        else:
            st.session_state["product_scan_current"] = code
    return st.session_state.get("product_scan_current")
