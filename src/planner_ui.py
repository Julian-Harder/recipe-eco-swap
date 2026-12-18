"""Week planner page: the user's limits -> a set of dinners that meets all of them, and its shopping list."""
import pandas as pd
import streamlit as st

from browse_ui import catalog_data, grade_badge, open_meal, render_missing
from discovery_ui import _plain_markdown
from planner import OBJECTIVES, PlanRequest, plan_week, shopping_list, typical_week
from prices import MAPA_PERIOD

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _request() -> PlanRequest | None:
    with st.form("planner-form", border=True):
        first = st.columns(3)
        dinners = first[0].number_input("Dinners to plan", 1, 7, 5, key="plan_dinners")
        persons = first[1].number_input("People", 1, 8, 2, key="plan_persons")
        objective = first[2].selectbox("Choose the plan with", list(OBJECTIVES), format_func=OBJECTIVES.get,
                                       key="plan_objective")
        second = st.columns(3)
        budget = second[0].number_input("Budget for the week (€)", 0.0, 1000.0, value=None, step=5.0,
                                        placeholder="No limit", key="plan_budget")
        co2 = second[1].number_input("Footprint limit for the week (kg CO₂e)", 0.0, 500.0, value=None, step=1.0,
                                     placeholder="No limit", key="plan_co2")
        protein = second[2].number_input("Protein per person per dinner, on average (g)", 0.0, 150.0, value=None,
                                         step=5.0, placeholder="No minimum", key="plan_protein")
        third = st.columns([1, 2, 1])
        vegetarian = third[0].toggle("Vegetarian", key="plan_veg")
        exclude = third[1].text_input("Leave out ingredients", placeholder="e.g. pork, mushrooms, coriander",
                                      key="plan_exclude")
        variety = third[2].number_input("Most dinners from one category", 1, 7, 2, key="plan_variety",
                                        help="TheMealDB categories such as Chicken, Pasta or Vegetarian.")
        submitted = st.form_submit_button("Plan my week", type="primary")
    if submitted:
        st.session_state["plan_skipped"] = set()
    if not submitted and "plan_request" not in st.session_state:
        return None
    if submitted:
        st.session_state["plan_request"] = PlanRequest(
            dinners=int(dinners), persons=int(persons), budget_eur=budget, max_kg_co2e=co2, min_protein_g=protein,
            vegetarian=vegetarian, exclude=tuple(w for w in exclude.split(",") if w.strip()), objective=objective,
            max_per_category=int(variety))
    return st.session_state["plan_request"]


def _skip(meal_id: str) -> None:
    st.session_state.setdefault("plan_skipped", set()).add(meal_id)


def _metric_delta(value: float, typical: float, unit: str, money: bool = False) -> str | None:
    if typical <= 0:
        return None
    change = value - typical
    text = f"€{abs(change):.2f}" if money else f"{abs(change):.1f} {unit}"
    return f"{'-' if change < 0 else '+'}{text} vs typical"  # ASCII minus: Streamlit reads the sign from it


def render_planner(on_import, build) -> None:
    st.header("Week planner", anchor=False)
    st.caption("Set your limits. The planner searches every combination of catalogue dinners and returns one "
               "that meets all of them, or tells you which limit to change.")
    data = catalog_data()
    if data is None:
        render_missing(build)
        return
    catalog, lines = data
    request = _request()
    if request is None:
        return
    skipped = st.session_state.get("plan_skipped", set())
    result = plan_week(catalog[~catalog["id"].isin(skipped)], request)
    if result.status != "ok":
        st.warning(result.message)
        if skipped:
            st.button("Bring back the dinners you skipped", on_click=st.session_state.pop, args=("plan_skipped",))
        return
    typical = typical_week(catalog, request)
    totals = result.totals
    with st.container(key="plan-metrics"):
        cols = st.columns(3, gap=None)
        cols[0].metric("Footprint for the week", f"{totals['kg_co2e']:.1f} kg CO₂e",
                       _metric_delta(totals["kg_co2e"], typical["kg_co2e"], "kg"), delta_color="inverse")
        cols[1].metric("Estimated cost", f"€{totals['eur']:.2f}",
                       _metric_delta(totals["eur"], typical["eur"], "", money=True), delta_color="inverse")
        cols[2].metric("Protein per person per dinner", f"{totals['protein_g_avg']:.0f} g")
    st.caption(f"Typical = {request.dinners} dinners for {request.persons} at the catalogue’s median footprint "
               "and cost per serving.")

    st.subheader("Your dinners", anchor=False)
    for day, (_, meal) in zip(DAYS, result.meals.iterrows()):
        with st.container(border=True, key=f"plan-dinner-{meal['id']}"):
            text, actions = st.columns([3, 1], vertical_alignment="center")
            with text:
                st.markdown(f"**{day} · {_plain_markdown(meal['name'])}**  \n{grade_badge(meal['grade'])}")
                st.caption(f"Per serving: {meal['kg_co2e_serving']:.2f} kg CO₂e · ≈ €{meal['eur_serving']:.2f} · "
                           f"{meal['protein_g_serving']:.0f} g protein · {meal['category']}")
            with actions:
                st.button("Open", key=f"plan-open-{meal['id']}", width="stretch", on_click=open_meal,
                          args=(meal, lines, on_import))
                st.button("Replace", key=f"plan-skip-{meal['id']}", width="stretch", on_click=_skip,
                          args=(meal["id"],), help="Plan again without this dinner.")

    st.subheader("Shopping list", anchor=False)
    items = shopping_list(result.meals, lines, request.persons)
    st.dataframe(items, hide_index=True, width="stretch", column_config={
        "item": "Ingredient", "grams": st.column_config.NumberColumn("Grams", format="%.0f"),
        "eur": st.column_config.NumberColumn("≈ €", format="%.2f"),
        "kg_co2e": st.column_config.NumberColumn("kg CO₂e", format="%.2f"), "recipes": "Dinners"})
    text = "\n".join(f"[ ] {row.item}" + ("" if pd.isna(row.grams) else f" — {row.grams:.0f} g")
                     for row in items.itertuples())
    st.download_button("Download shopping list", text, file_name="ecoswap-week.txt", mime="text/plain")
    st.caption(f"Prices: Spanish household averages from the Ministry of Agriculture panel ({MAPA_PERIOD}) where "
               "the food matches a panel category, otherwise the team’s estimates of supermarket prices. "
               "Ingredients without an amount are listed without grams.")
