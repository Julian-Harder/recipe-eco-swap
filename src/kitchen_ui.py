"""EcoSwap's shopping and cookbook pages."""

import math
import re
from copy import deepcopy

import requests
import streamlit as st

from additive_ui import render_additives
from kitchen_lists import (
    AISLES, MAX_COOKBOOK_BYTES, MAX_SAVES, SHOPPING_STATUSES, ShoppingItem, build_shopping_list,
    export_cookbook, export_shopping_list, import_cookbook, recipe_key, validate_recipe,
)
from off_api import BASE as OFF_HOME
from off_api import get_product, search_products
from shopping_products import BARCODE, get_recorded_prices


ORIGINAL = "Original recipe"
MODIFIED = "Recipe with swaps"


def _literal(text: str) -> str:
    return re.sub(r"([\\\[\]<>!*`_#+|])", r"\\\1", text)


@st.cache_data(ttl=3600, max_entries=256, show_spinner=False)
def _prices(code: str):
    return get_recorded_prices(code)


def _product_title(product: dict) -> str:
    name = product.get("product_name_en") or product.get("product_name") or "Unnamed product"
    brand = product.get("brands")
    return f"{name} · {brand}" if brand else name


def _environmental_details(product: dict) -> list[str]:
    details = []
    grade = str(product.get("eco_grade") or "").upper()
    if grade in {"A", "B", "C", "D", "E", "F"}:
        details.append(f"Green-Score {grade}")
    try:
        factor = float(product.get("co2_total_kg_per_kg"))
    except (TypeError, ValueError):
        return details
    if math.isfinite(factor) and factor >= 0:
        details.append(f"{factor:.2f} kg CO₂e/kg · Agribalyse estimate")
    return details


def _render_prices(prices) -> None:
    if prices is None:
        st.info("Open Prices is temporarily unavailable.")
        return
    if not prices:
        st.caption("Open Prices has no recorded prices for this barcode.")
    for price in prices:
        discount = " · discounted" if price.discounted else ""
        st.markdown(f"**{price.amount:.2f} {price.currency}**{discount} · "
                    f"{price.observed_on.isoformat()} · {_literal(price.location)} "
                    f"· [Open Prices record]({price.source_url})")


def _render_products(items: list[ShoppingItem]) -> None:
    with st.expander("Find packaged products"):
        st.caption("Search Open Food Facts for one ingredient. Open Prices may have dated prices for individual barcodes.")
        with st.form("kitchen_product_search"):
            indexed = {item.key: item for item in items}
            selected = st.selectbox("Ingredient", options=list(indexed), format_func=lambda key: indexed[key].name)
            submitted = st.form_submit_button("Find products")
        if submitted:
            st.session_state["kitchen_product_search_result"] = (selected, [])
            st.session_state.pop("kitchen_product_details", None)
            try:
                with st.spinner("Searching Open Food Facts…"):
                    results = search_products(indexed[selected].name[:100], page_size=5)
            except (requests.RequestException, OSError, ValueError):
                st.session_state["kitchen_product_search_result"] = (selected, None)
            else:
                products = {str(p["code"]): p for p in results if BARCODE.fullmatch(str(p.get("code") or ""))}
                st.session_state["kitchen_product_search_result"] = (selected, products)

        searched, products = st.session_state.get("kitchen_product_search_result", (None, []))
        if searched != selected:
            return
        if products is None:
            st.info("Open Food Facts search is temporarily unavailable.")
            return
        if not products:
            st.caption("Open Food Facts found no packaged products for this ingredient.")
            return
        for code, product in products.items():
            st.markdown(f"[{_literal(_product_title(product))}]({OFF_HOME}/product/{code})")
            details = _environmental_details(product)
            if details:
                st.caption(" · ".join(details))
        with st.form(f"kitchen_compare_{searched}"):
            selected_codes = st.multiselect(
                "Products to compare", options=list(products), default=[next(iter(products))], max_selections=2,
                format_func=lambda key: _product_title(products[key]),
            )
            compare = st.form_submit_button("Show recorded prices")
        if compare and not selected_codes:
            st.session_state.pop("kitchen_product_details", None)
            st.info("Choose at least one product to see its recorded prices.")
        if compare and selected_codes:
            details = {}
            with st.spinner("Looking up products and recorded prices…"):
                for code in selected_codes:
                    try:
                        detail = get_product(code) or products[code]
                    except (requests.RequestException, OSError, ValueError):
                        detail = None
                    try:
                        prices = _prices(code)
                    except (requests.RequestException, OSError, ValueError):
                        prices = None
                    details[code] = (detail, prices)
            st.session_state["kitchen_product_details"] = details
        details = st.session_state.get("kitchen_product_details", {})
        if details:
            st.caption("Recorded prices may refer to different stores, dates or pack sizes.")
            columns = st.columns(2) if len(details) == 2 else [st.container()]
            for column, (code, (detail, prices)) in zip(columns, details.items()):
                with column:
                    st.markdown(f"**{_literal(_product_title(detail or products[code]))}**")
                    if detail is None:
                        st.caption("Open Food Facts product details are temporarily unavailable.")
                    elif information := _environmental_details(detail):
                        st.caption(" · ".join(information))
                    else:
                        st.caption("Open Food Facts has no environmental figures for this product.")
                    pack = (detail or products[code]).get("product_quantity")
                    unit = (detail or products[code]).get("product_quantity_unit")
                    if pack and unit:
                        st.text(f"Pack size: {pack} {unit}")
                    _render_prices(prices)
                    if detail is not None:
                        render_additives(detail)
        st.caption("Product information from [Open Food Facts](https://world.openfoodfacts.org/).")


def render_shopping(original: list[dict], modified: list[dict], servings: int | None) -> None:
    st.header("Shopping List", anchor=False)
    original_items = build_shopping_list(original, servings, servings)
    modified_items = build_shopping_list(modified, servings, servings)
    if not original_items and not modified_items:
        st.info("Add ingredients in My Recipe to start your shopping list.")
        return

    signature = tuple(row["id"] for row in original), servings
    settings = st.session_state.setdefault("kitchen_shopping_settings", {}).setdefault(
        signature, {"servings": servings, "variant": ORIGINAL},
    )
    if original_items != modified_items:
        variants = [ORIGINAL, MODIFIED]
        variant = st.radio("Shop for", variants, index=variants.index(settings["variant"]), horizontal=True)
        settings["variant"] = variant
    else:
        variant = ORIGINAL
    if servings is None:
        st.caption("Set the number of servings in My Recipe to scale the list.")
    else:
        settings["servings"] = st.number_input(
            "Shopping servings", min_value=1, max_value=50, value=settings["servings"], step=1,
        )
    rows = modified if variant == MODIFIED else original
    items = build_shopping_list(rows, servings, settings["servings"])
    if not items:
        st.info("This recipe has no ingredients on the shopping list.")
        return

    statuses = st.session_state.setdefault("kitchen_shopping_statuses", {})
    with st.container(key="shopping-list"):
        for aisle in AISLES:
            group = [item for item in items if item.aisle == aisle]
            if not group:
                continue
            st.subheader(aisle, anchor=False)
            for item in group:
                ingredient, measure, checklist = st.columns([3, 2, 2], vertical_alignment="center")
                ingredient.markdown(f"**{_literal(item.name)}**")
                measure.write(item.measure)
                previous = statuses.get(item.key, SHOPPING_STATUSES[0])
                statuses[item.key] = checklist.selectbox(
                    f"Shopping status for {item.name}", SHOPPING_STATUSES, index=SHOPPING_STATUSES.index(previous),
                    key=f"kitchen_shopping_status_{item.key}", label_visibility="collapsed",
                )
    st.download_button("Download list", export_shopping_list(items, statuses, variant, settings["servings"]),
                       "ecoswap-shopping-list.txt", mime="text/plain", on_click="ignore")
    _render_products(items)


def _toggle_favorite(entries: dict, key: str) -> None:
    entries[key]["favorite"] = not entries[key]["favorite"]


def render_cookbook(recipe: dict, on_open) -> None:
    st.header("My Cookbook", anchor=False)
    st.caption("Recipes are saved for this browser session. Download your cookbook to reopen them later.")
    entries = st.session_state.setdefault("kitchen_cookbook_entries", {})
    if st.button("Save current recipe", type="primary", disabled=not recipe.get("rows")):
        try:
            active = validate_recipe(recipe)
            key = recipe_key(active)
            if key not in entries and len(entries) >= MAX_SAVES:
                raise ValueError(f"Your session cookbook is full at {MAX_SAVES} recipes. Download a backup to keep a copy.")
        except ValueError as error:
            st.warning(str(error))
        else:
            entries.setdefault(key, {"recipe": active, "favorite": False})
            st.success("Recipe saved in My Cookbook.")

    with st.expander("Import a cookbook backup"):
        upload = st.file_uploader("EcoSwap cookbook file", type=["json"], key="kitchen_cookbook_import")
        if st.button("Import cookbook", disabled=upload is None):
            try:
                if upload.size > MAX_COOKBOOK_BYTES:
                    raise ValueError(f"Choose an EcoSwap cookbook file under {MAX_COOKBOOK_BYTES // 1024**2} MB.")
                imported = import_cookbook(upload.getvalue())
                if len(entries.keys() | imported.keys()) > MAX_SAVES:
                    raise ValueError(
                        f"Importing this file would exceed {MAX_SAVES} recipes. Download a backup of your current saves first."
                    )
            except ValueError as error:
                st.warning(str(error))
            else:
                for key, entry in imported.items():
                    if key in entries:
                        entries[key]["favorite"] |= entry["favorite"]
                    else:
                        entries[key] = entry
                st.success(f"Imported {len(imported)} saved recipes.")

    if not entries:
        st.info("Save the recipe you’re working on or import a cookbook backup.")
        return
    with st.container(key="cookbook-list"):
        ordered = sorted(reversed(entries), key=lambda key: not entries[key]["favorite"])
        for key in ordered:
            entry = entries[key]
            saved = entry["recipe"]
            title = saved["title"].strip() or "Untitled recipe"
            with st.container(border=True):
                st.markdown(f"**{_literal(title)}**")
                count = sum(bool(row["line"].strip()) for row in saved["rows"])
                summary = "1 ingredient" if count == 1 else f"{count} ingredients"
                if saved["servings"]:
                    number = saved["servings"]
                    summary += " · 1 serving" if number == 1 else f" · {number} servings"
                if provider := (saved["source"] or {}).get("provider"):
                    summary += f" · {_literal(provider)}"
                st.caption(summary)
                reopen, favorite, remove = st.columns(3)
                reopen.button("Open recipe", key=f"kitchen_open_{key}",
                              on_click=on_open, args=(deepcopy(saved),))
                favorite.button("Unfavorite" if entry["favorite"] else "Favorite", key=f"kitchen_favorite_{key}",
                                on_click=_toggle_favorite, args=(entries, key))
                remove.button("Remove", key=f"kitchen_remove_{key}", on_click=entries.pop, args=(key,))
    try:
        backup = export_cookbook(entries)
    except ValueError as error:
        st.warning(str(error))
    else:
        st.download_button("Download cookbook", backup, "ecoswap-cookbook.json",
                           mime="application/json", on_click="ignore")
