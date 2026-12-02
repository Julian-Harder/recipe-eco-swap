"""Find and preview recipes before importing them into My Recipe."""
import re
from pathlib import Path
from urllib.parse import quote

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from recipe_search import MAX_QUERY_LENGTH, RecipeServiceError, discover_dishes, recipe_lines

ASSET_DIR = Path(__file__).with_name("assets")
QUERY_KEY = "_discover_query"
SEARCH_KEY = "discover_search"


def _plain_markdown(value: str) -> str:
    return re.sub(r"([\\*_{}\[\]()#+.!|<>\x60])", r"\\\1", value).replace("\n", " ")


def _link(label: str, url: str) -> str:
    encoded = quote(url, safe=":/?&=~+-._%#[]!$'*,;@")
    return f"[{label}]({encoded})"


def _mealdb_key() -> str | None:
    try:
        key = st.secrets.get("MEALDB_API_KEY")
    except StreamlitSecretNotFoundError:
        return None
    if isinstance(key, (int, str)) and str(key).strip():
        return str(key).strip()
    return None


def _illustration(meal: dict) -> Path:
    name = meal["name"].casefold()
    category = meal["category"].casefold()
    if category == "pasta" or re.search(r"\b(?:pasta|spaghetti|lasagn[ae]|penne|macaroni)\b", name):
        return ASSET_DIR / "pasta.jpg"
    if re.search(r"\b(?:curry|masala|korma|katsu|vindaloo)\b", name):
        return ASSET_DIR / "curry.jpg"
    if category in {"vegan", "vegetarian"} or "vegetable" in name:
        return ASSET_DIR / "vegetable.jpg"
    return ASSET_DIR / "other.jpg"


def _meal_image(meal: dict) -> None:
    if meal["image_url"]:
        url = meal["image_url"]
        st.image(url, width="stretch")
        links = [_link("Photo: TheMealDB", meal["url"])]
        if meal["image_source"]:
            links.append(_link("Image credit", meal["image_source"]))
        st.caption(" · ".join(links))
    else:
        illustration = _illustration(meal)
        if illustration.is_file():
            st.image(str(illustration), width="stretch")
            st.caption("Illustrative photo")


def _recipe_source(meal: dict) -> dict:
    source = {
        "provider": "TheMealDB",
        "id": meal["id"],
        "url": meal["url"],
        "original_url": meal["source"],
        "category": meal["category"],
        "area": meal["area"],
    }
    if meal["image_url"]:
        source["image_url"] = meal["image_url"]
        if meal["image_source"]:
            source["image_source"] = meal["image_source"]
    return source


def _meal_card(meal: dict, on_import) -> None:
    with st.container(key=f"dish-card-{meal['id']}", border=True):
        _meal_image(meal)
        st.subheader(_plain_markdown(meal["name"]))
        metadata = [_plain_markdown(meal[field]) for field in ("area", "category") if meal[field]]
        if meal["servings"]:
            metadata.append(f"{meal['servings']} servings")
        if meal["cook_minutes"]:
            metadata.append(f"{meal['cook_minutes']} min cooking")
        if metadata:
            st.caption(" · ".join(metadata))
        preview = ", ".join(_plain_markdown(name) for name, _ in meal["ingredients"][:3])
        st.markdown(preview + ("…" if len(meal["ingredients"]) > 3 else ""))
        if st.button("Use this recipe", type="primary", width="stretch", key=f"use-meal-{meal['id']}"):
            on_import(meal["name"], recipe_lines(meal), source=_recipe_source(meal), servings=meal["servings"])
        with st.expander(f"{len(meal['ingredients'])} ingredients"):
            for name, measure in meal["ingredients"]:
                ingredient = " — ".join(_plain_markdown(part) for part in (name, measure) if part)
                st.markdown(f"- {ingredient}")
        links = [_link("TheMealDB", meal["url"])]
        if meal["source"]:
            links.append(_link("Original recipe", meal["source"]))
        st.caption(" · ".join(links))


def render_discovery(on_import) -> None:
    """Search TheMealDB. Keep the submitted query and results while users navigate."""
    previous = st.session_state.get(SEARCH_KEY, {})
    if QUERY_KEY not in st.session_state:
        st.session_state[QUERY_KEY] = previous.get("query", "")

    with st.form("recipe-discovery", border=False):
        query = st.text_input(
            "Search by dish name", key=QUERY_KEY, max_chars=MAX_QUERY_LENGTH,
            placeholder="Spaghetti, chicken curry, vegetable soup…",
        )
        submitted = st.form_submit_button("Find recipes", type="primary")

    if submitted:
        previous = {"query": query.strip()}
        if previous["query"]:
            with st.spinner("Finding recipes on TheMealDB…"):
                try:
                    previous["result"] = discover_dishes(previous["query"], api_key=_mealdb_key())
                except (RecipeServiceError, ValueError) as error:
                    previous["error"] = str(error)
        else:
            previous["error"] = "Enter a dish name to search."
        st.session_state[SEARCH_KEY] = previous

    if "error" in previous:
        st.error(previous["error"])
    result = previous.get("result")
    if result is None:
        return
    if not result.meals:
        st.info("TheMealDB found no matching recipes. Try a shorter dish name or scan a recipe photo.")
        return
    if result.corrected_query:
        st.info(f"Showing recipes for **{_plain_markdown(result.corrected_query)}**.")
    if result.broadened:
        st.caption("Related recipes match part of your search.")
    if any(not meal["servings"] or not meal["cook_minutes"] for meal in result.meals):
        st.caption("When the source leaves servings blank, set them in My Recipe. Cooking time is shown when available.")

    with st.container(key="discover-results"):
        for start in range(0, len(result.meals), 3):
            batch = result.meals[start:start + 3]
            columns = st.columns(3)
            for column, meal in zip(columns, batch):
                with column:
                    _meal_card(meal, on_import)
