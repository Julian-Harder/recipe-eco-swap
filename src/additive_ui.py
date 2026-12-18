"""Display label-derived additives and linked regulatory context."""

import re

import requests
import streamlit as st

from off_api import get_additive_taxonomy


E_NUMBER_TAG = re.compile(r"en:(e[0-9]{3,4}[a-z]?(?:-[ivx]+)?)", re.IGNORECASE | re.ASCII)
EU_ADDITIVES = "https://food.ec.europa.eu/food-safety/food-improvement-agents/additives/database_en"
NITRITE_CONTEXT = (
    "The EU lowered maximum levels for nitrites in many foods in October 2025.",
    "[EU Regulation 2023/2108](https://eur-lex.europa.eu/eli/reg/2023/2108/oj/eng)",
)
ADD_CONTEXT = {
    "en:e171": (
        "The EU withdrew authorisation for titanium dioxide as a food additive in 2022.",
        "[EU Regulation 2022/63](https://eur-lex.europa.eu/eli/reg/2022/63/oj/eng)",
    ),
    "en:e249": NITRITE_CONTEXT,
    "en:e250": NITRITE_CONTEXT,
    "en:e950": (
        "In 2025 EFSA set an acceptable daily intake of 15 mg/kg of body weight.",
        "[EFSA assessment](https://www.efsa.europa.eu/en/topics/topic/aspartame)",
    ),
    "en:e951": (
        "EFSA's 2013 review confirmed an acceptable daily intake of 40 mg/kg of body weight for the "
        "general population. This intake level does not apply to people with phenylketonuria.",
        "[EFSA assessment](https://www.efsa.europa.eu/en/topics/topic/aspartame)",
    ),
}


def render_additives(product: dict) -> None:
    st.markdown("**Food additives**")
    raw_tags = product.get("additives_tags")
    ingredients = product.get("ingredients_text")
    has_ingredient_list = isinstance(ingredients, str) and bool(ingredients.strip())
    if not isinstance(raw_tags, list) or (not raw_tags and not has_ingredient_list):
        st.caption("No additive data available in this Open Food Facts record.")
        return
    if not raw_tags:
        st.caption("No additives listed by Open Food Facts. Check the package for the latest ingredient list.")
        return

    tags = tuple(sorted({tag.lower() for tag in raw_tags
                         if isinstance(tag, str) and E_NUMBER_TAG.fullmatch(tag)}))
    if not tags:
        st.caption("Open Food Facts did not supply recognised E numbers for these additives.")
        return

    try:
        taxonomy = get_additive_taxonomy(tags)
    except (requests.RequestException, OSError, ValueError):
        st.caption("Additive names and functions are temporarily unavailable.")
        taxonomy = {}

    for tag in tags:
        code = "E" + tag.removeprefix("en:e")
        entry = taxonomy.get(tag) or {}
        name = (entry.get("name") or {}).get("en", "")
        if name.casefold().startswith(f"{code.casefold()} - "):
            name = name[len(code) + 3:]
        name = name if name.casefold() != code.casefold() else ""
        classes = (entry.get("additives_classes") or {}).get("en", "")
        functions = ", ".join(function.strip().removeprefix("en:").replace("-", " ").capitalize()
                              for function in classes.split(",") if function.strip())
        label = f"{code} — {name}" if name else code
        st.text(f"{label} · {functions}" if functions else label)
        if tag in ADD_CONTEXT:
            summary, source = ADD_CONTEXT[tag]
            st.markdown(f"{summary} {source}")
    st.caption(
        "Additives come from the Open Food Facts label record. Functions shown are typical uses. "
        "The amount per serving is unavailable. "
        f"[EU conditions of use by food category]({EU_ADDITIVES})"
    )
