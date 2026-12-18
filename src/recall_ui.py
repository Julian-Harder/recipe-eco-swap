"""Display official recall notices with their affected batch identifiers."""

import requests
import streamlit as st

from aesan import INDEX, barcode_matches, recent_notices
from recalls import REGISTRY, pesticide_recalls_for_food, recalls_for_barcode


@st.cache_data(ttl=900, max_entries=256, show_spinner=False)
def _barcode_notices(barcode: str) -> list[dict]:
    return recalls_for_barcode(barcode)


@st.cache_data(ttl=900, max_entries=24, show_spinner=False)
def _pesticide_notices(food_group: str) -> list[dict]:
    return pesticide_recalls_for_food(food_group)


def _render_notice(notice: dict) -> None:
    with st.container(border=True):
        st.text(notice["product"])
        brand = notice["brand"]
        if brand.casefold().strip() in {"sans marque", "pas de marque"}:
            brand = "Unbranded"
        st.text(f"Brand: {brand or 'Not specified'}")
        st.text(f"France · Published {notice['published'] or 'date not specified'}")
        if notice["procedure_end"]:
            st.text(f"Listed procedure end date: {notice['procedure_end']}")
        if notice["batches"]:
            st.text("Affected batch details\n" + "\n".join(notice["batches"]))
        else:
            st.caption("Check the original notice for batch details.")
        if notice["reason"]:
            st.text(notice["reason"])
        st.markdown(f"[Official RappelConso notice]({notice['url']})")


@st.cache_data(ttl=900, show_spinner="Loading recent AESAN notices…")
def _spanish_notices() -> tuple[list[dict], int]:
    return recent_notices()


def _render_aesan_notice(notice: dict) -> None:
    with st.container(border=True):
        st.text(notice["title"])
        st.caption(f"Spain · AESAN · Notice dated {notice['published']}")
        if not notice["products"]:
            st.caption("See the official notice for product and batch details.")
        for product in notice["products"]:
            st.text(product["product"])
            st.text(f"Brand: {product['brand'] or 'Not specified'}")
            if product["supplier"]:
                st.text(f"Named supplier or retailer: {product['supplier']}")
            if product["batches"]:
                st.text("Affected batch or date details\n" + "\n".join(product["batches"]))
            else:
                st.caption("See the official notice for batch details.")
            if product["barcodes"]:
                st.text("GTIN / EAN: " + ", ".join(dict.fromkeys(product["barcodes"])))
        st.markdown(f"[Official AESAN notice]({notice['url']})")


def render_spanish_recalls() -> None:
    st.markdown("**Official food alerts in Spain**")
    try:
        notices, failures = _spanish_notices()
    except (requests.RequestException, OSError, ValueError):
        st.caption(f"Spanish alerts could not be loaded. [AESAN alert search]({INDEX})")
        return
    st.caption(f"{len(notices)} recent notices from the first page of the [AESAN alert search]({INDEX}).")
    if failures:
        st.caption(f"{failures} notices could not be loaded.")
    for notice in notices:
        _render_aesan_notice(notice)


def _render_spanish_barcode_recalls(barcode: str) -> None:
    try:
        notices, failures = _spanish_notices()
    except (requests.RequestException, OSError, ValueError):
        st.caption(f"Spanish recall lookup is temporarily unavailable. [AESAN alert search]({INDEX})")
        return
    matches = barcode_matches(notices, barcode)
    if not matches:
        st.caption(f"No exact barcode match in the {len(notices)} recent AESAN notices checked. "
                   f"[AESAN alert search]({INDEX})")
    else:
        st.warning("Spanish AESAN notice found for this barcode. Check the batch and dates on your pack.")
        for notice in matches:
            _render_aesan_notice(notice)
    if failures:
        st.caption(f"{failures} AESAN notices could not be checked.")


def render_barcode_recalls(barcode: str) -> None:
    _render_french_barcode_recalls(barcode)
    _render_spanish_barcode_recalls(barcode)


def _render_french_barcode_recalls(barcode: str) -> None:
    try:
        notices = _barcode_notices(barcode)
    except (requests.RequestException, OSError, ValueError):
        st.caption("French recall lookup is temporarily unavailable.")
        return
    if not notices:
        st.caption(f"No barcode match in the French [RappelConso register]({REGISTRY}).")
        return
    st.warning("French recall notice found for this barcode. Check the batch and dates on your pack.")
    for notice in notices:
        _render_notice(notice)


def render_pesticide_recalls(food_group: str) -> None:
    st.markdown("**Official pesticide recalls in France**")
    st.caption("RappelConso notices mentioning this food, newest first. Each notice describes specific products or batches.")
    try:
        notices = _pesticide_notices(food_group)
    except (requests.RequestException, OSError, ValueError):
        st.caption("French recall lookup is temporarily unavailable.")
        return
    if not notices:
        st.caption(f"No matching notices found in the French [RappelConso register]({REGISTRY}).")
        return
    for notice in notices:
        _render_notice(notice)
