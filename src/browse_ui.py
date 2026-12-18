"""Browse: every catalogue recipe ranked by footprint, with filters for protein, cost and diet."""
import math
import re

import altair as alt
import pandas as pd
import streamlit as st

from catalog import GRADES, load_catalog
from discovery_ui import _link, _plain_markdown

PAGE_SIZE = 12
SORTS = {
    "Lowest footprint": ("kg_co2e_serving", True),
    "Lowest cost": ("eur_serving", True),
    "Most protein": ("protein_g_serving", False),
    "Most protein per kg CO₂e": ("protein_per_kg", False),
    "Biggest saving from one swap": ("best_swap_saving_serving", False),
}
GRADE_COLORS = {"A": "green", "B": "green", "C": "orange", "D": "red", "E": "red"}


@st.cache_data(show_spinner=False)
def catalog_data():
    return load_catalog()


def grade_badge(letter: str) -> str:
    return f":{GRADE_COLORS.get(letter, 'gray')}-badge[Footprint {letter}]"


def grade_legend() -> str:
    lower = 0.0
    parts = []
    for limit, letter in GRADES:
        parts.append(f"{letter} ≤ {limit:g}" if math.isfinite(limit) else f"{letter} > {lower:g}")
        lower = limit
    return "Footprint grades, kg CO₂e per serving: " + " · ".join(parts) + "."


def recipe_source(meal: pd.Series) -> dict:
    source = {"provider": "TheMealDB", "id": meal["id"], "url": meal["url"], "original_url": meal.get("source"),
              "category": meal["category"], "area": meal["area"]}
    if isinstance(meal.get("image_url"), str):
        source["image_url"] = meal["image_url"]
    return {k: v for k, v in source.items() if isinstance(v, str) and v}


def meal_lines(meal_id: str, lines: pd.DataFrame) -> list[str]:
    return lines.loc[lines["meal_id"] == meal_id, "line"].tolist()


def open_meal(meal: pd.Series, lines: pd.DataFrame, on_import) -> None:
    on_import(meal["name"], meal_lines(meal["id"], lines), source=recipe_source(meal),
              servings=None if meal["servings_estimated"] else int(meal["servings"]))


def filter_catalog(catalog: pd.DataFrame, query: str = "", categories=(), vegetarian: bool = False,
                   min_protein: float = 0.0, max_co2: float | None = None, max_eur: float | None = None,
                   min_coverage: float = 0.0) -> pd.DataFrame:
    df = catalog[catalog["coverage"] >= min_coverage]
    if query.strip():
        words = [re.escape(w) for w in query.lower().split()]
        text = df["name"].str.lower() + " " + df["ingredients"].map(lambda names: " ".join(names).lower())
        for word in words:
            df = df[text.loc[df.index].str.contains(word)]
    if categories:
        df = df[df["category"].isin(categories)]
    if vegetarian:
        df = df[df["vegetarian"].astype(bool)]
    if min_protein:
        df = df[df["protein_g_serving"] >= min_protein]
    if max_co2 is not None:
        df = df[df["kg_co2e_serving"] <= max_co2]
    if max_eur is not None:
        df = df[df["eur_serving"] <= max_eur]
    return df


def sort_catalog(df: pd.DataFrame, sort: str) -> pd.DataFrame:
    column, ascending = SORTS[sort]
    df = df.assign(protein_per_kg=df["protein_g_serving"] / df["kg_co2e_serving"].clip(lower=0.05))
    return df.sort_values([column, "name"], ascending=[ascending, True], na_position="last", kind="stable")


def _card(meal: pd.Series, lines: pd.DataFrame, on_import) -> None:
    with st.container(key=f"browse-card-{meal['id']}", border=True):
        if isinstance(meal.get("image_url"), str):  # only photos TheMealDB confirms as Creative Commons
            st.image(meal["image_url"], width="stretch")
            st.caption(_link("Photo: TheMealDB", meal["url"]))
        st.subheader(_plain_markdown(meal["name"]), anchor=False)
        st.markdown(grade_badge(meal["grade"]) + (" :green-badge[Vegetarian]" if meal["vegetarian"] else ""))
        st.markdown(f"**{meal['kg_co2e_serving']:.2f} kg CO₂e** · ≈ €{meal['eur_serving']:.2f} · "
                    f"{meal['protein_g_serving']:.0f} g protein  \nper serving")
        details = [_plain_markdown(v) for v in (meal["area"], meal["category"]) if isinstance(v, str) and v]
        servings = f"{int(meal['servings'])} servings" + (" (estimated)" if meal["servings_estimated"] else "")
        st.caption(" · ".join(details + [servings]))
        if isinstance(meal["top_ingredient"], str) and meal["top_share"] >= 0.4:
            st.caption(f"{_plain_markdown(meal['top_ingredient'])} is {meal['top_share']:.0%} of the footprint.")
        if isinstance(meal["best_swap_to"], str) and meal["best_swap_saving_serving"] >= 0.05:
            st.markdown(f":green[Swap {_plain_markdown(meal['best_swap_from'])} → "
                        f"{_plain_markdown(meal['best_swap_to'])}: −{meal['best_swap_saving_serving']:.2f} kg per serving]")
        if meal["coverage"] < 1:
            st.caption(f"{meal['counted_lines']} of {meal['lines']} ingredients counted; open it to check the rest.")
        st.button("Open in My Recipe", key=f"browse-open-{meal['id']}", type="primary", width="stretch",
                  on_click=open_meal, args=(meal, lines, on_import))


def render_missing(build) -> None:
    st.info("The recipe catalogue has not been built yet. Building it scores every TheMealDB recipe once "
            "(a few minutes); the result is kept until the app restarts.")
    st.caption("To keep it permanently, run `python src/catalog.py` and commit data/index/catalog.csv.")
    if st.button("Build the catalogue now", type="primary"):
        bar = st.progress(0.0, "Scoring recipes…")
        try:
            build(lambda i, n: bar.progress(i / n, f"Scoring recipe {i} of {n}…"))
        except Exception as error:  # the provider or the model can fail; show it and let the user retry
            st.error(f"The catalogue could not be built: {error}")
            return
        catalog_data.clear()
        st.rerun()


def render_browse(on_import, build) -> None:
    st.header("Browse recipes", anchor=False)
    data = catalog_data()
    if data is None:
        render_missing(build)
        return
    catalog, lines = data
    st.caption("Every recipe in TheMealDB, scored with the same Agribalyse factors, CIQUAL nutrition and "
               "Spanish supermarket prices, so you can compare them fairly.")
    with st.container(key="browse-filters", border=True):
        top = st.columns([2, 1.3, 1])
        query = top[0].text_input("Search", placeholder="Dish or ingredient, e.g. chickpea", key="browse_query")
        sort = top[1].selectbox("Sort by", list(SORTS), key="browse_sort")
        vegetarian = top[2].toggle("Vegetarian only", key="browse_veg")
        row = st.columns(3)
        min_protein = row[0].slider("Protein per serving, at least (g)", 0, 60, 0, step=5, key="browse_protein")
        max_co2 = row[1].slider("Footprint per serving, at most (kg CO₂e)", 0.25, 6.0, 6.0, step=0.25,
                                key="browse_co2")
        max_eur = row[2].slider("Cost per serving, at most (€)", 0.5, 8.0, 8.0, step=0.5, key="browse_eur")
        categories = st.multiselect("Categories", sorted(catalog["category"].dropna().unique()), key="browse_categories")
        uncertain = st.checkbox("Include recipes with fewer than 60% of ingredients counted", key="browse_uncertain")
    df = filter_catalog(catalog, query, categories, vegetarian, min_protein,
                        None if max_co2 >= 6.0 else max_co2, None if max_eur >= 8.0 else max_eur,
                        0.0 if uncertain else 0.6)
    df = sort_catalog(df, sort)
    if df.empty:
        st.info("No recipe matches these filters. Widen a slider or clear the search.")
        return
    st.markdown(f"**{len(df)} recipes** · median {df['kg_co2e_serving'].median():.2f} kg CO₂e and "
                f"€{df['eur_serving'].median():.2f} per serving")
    with st.expander("Footprint against protein"):
        chart = alt.Chart(df).mark_circle(size=60, opacity=0.7).encode(
            x=alt.X("kg_co2e_serving:Q", title="kg CO₂e per serving"),
            y=alt.Y("protein_g_serving:Q", title="g protein per serving"),
            color=alt.Color("vegetarian:N", title="Vegetarian", scale=alt.Scale(range=["#8a4b18", "#265743"])),
            tooltip=[alt.Tooltip("name:N", title="Recipe"), alt.Tooltip("kg_co2e_serving:Q", format=".2f"),
                     alt.Tooltip("protein_g_serving:Q", format=".0f"), alt.Tooltip("eur_serving:Q", format=".2f")],
        ).properties(height=320)
        st.altair_chart(chart, width="stretch")
        st.caption("Top left: most protein for the least CO₂e.")
    pages = max(1, math.ceil(len(df) / PAGE_SIZE))
    page = st.number_input("Page", 1, pages, 1, key="browse_page") if pages > 1 else 1
    shown = df.iloc[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]
    for start in range(0, len(shown), 3):
        columns = st.columns(3)
        for column, (_, meal) in zip(columns, shown.iloc[start:start + 3].iterrows()):
            with column:
                _card(meal, lines, on_import)
    st.caption(grade_legend() + " Costs use Spanish average prices for the matched foods; check the Planner "
               "notes for their sources.")
