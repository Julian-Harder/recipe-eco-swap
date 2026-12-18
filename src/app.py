"""EcoSwap's Streamlit interface. Run with `streamlit run src/app.py` from the project root."""
import logging
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

import altair as alt  # noqa: E402
import pandas as pd  # noqa: E402
import requests  # noqa: E402
import streamlit as st  # noqa: E402

from additive_ui import render_additives  # noqa: E402
from feedback import read_feedback, save_feedback  # noqa: E402
from foods import load_foods, same_food  # noqa: E402
from health import (LABELS, NUTRIENTS, UNITS, annotate_swaps, describe_change, healthier_swaps,  # noqa: E402
                    light_word, load_nutrients, recipe_nutrition, traffic_lights)
from match import AIMatcher, KeywordMatcher, load_categories  # noqa: E402
from normalize import ingredient_proxy_code  # noqa: E402
from off_api import get_product  # noqa: E402
from pesticide_ui import render_pesticide_monitoring  # noqa: E402
from pipeline import SAMPLE_RECIPE  # noqa: E402
from recall_ui import render_barcode_recalls, render_spanish_recalls  # noqa: E402
from recipe_workspace import (MAX_GRAMS, MAX_LINE, MAX_ROWS, MAX_TITLE, comparison, describe_row,  # noqa: E402
                              new_recipe, new_row, parse_ingredient, recipe_options, replace_line, shopping_rows)
from score import score_recipe  # noqa: E402
from swaps import load_swaps  # noqa: E402

LOGGER = logging.getLogger(__name__)
PAGES = ("My Recipe", "Browse", "Planner", "Tracker", "Find & Scan", "Shopping List", "My Cookbook")
BAR_COLOR = "#265743"
ASSETS = Path(__file__).with_name("assets")
SKIP = "skip"
ALL_FOODS = "all_foods"

st.set_page_config(page_title="EcoSwap", page_icon="🌿", layout="wide", initial_sidebar_state="collapsed")
st.html(Path(__file__).with_name("editorial.css"))


@st.cache_resource
def load_reference():
    foods = load_foods()
    categories = load_categories()
    return foods, categories, load_swaps(), KeywordMatcher(categories), load_nutrients()


@st.cache_resource(show_spinner="Loading ingredient matching…")
def load_ai():
    try:
        return AIMatcher(load_reference()[0])
    except (ImportError, OSError, RuntimeError, ValueError):
        LOGGER.warning("The food embedding model could not start.", exc_info=True)
        return None


@st.cache_resource
def load_prices():
    from prices import price_table

    return price_table(load_reference()[0])


def build_catalogue(progress):
    """Score every TheMealDB recipe on the server (Browse and Planner, when data/index/catalog.csv is missing)."""
    from catalog import build_catalog, fetch_all_meals, save_catalog
    from discovery_ui import _mealdb_key

    foods, categories, swaps, keyword, nutrients = load_reference()
    reference = {"foods": foods, "categories": categories, "keyword": keyword, "swaps": swaps,
                 "nutrients": nutrients, "prices": load_prices()}
    meals = fetch_all_meals(api_key=_mealdb_key() or "1")
    catalog, lines = build_catalog(meals, load_ai() or keyword, reference, progress)
    save_catalog(catalog, lines)


def candidates_for(name, matcher, keyword):
    if not name:
        return []
    if proxy_code := ingredient_proxy_code(name):
        return [(proxy_code, 0.0)]  # require the user to confirm this proxy
    if matcher is not None:
        return matcher.top_k(name, 5)
    code, score = keyword.match_food(name)
    return [(code, score)] if code else []


def go_to(page):
    st.session_state["next_page"] = page


def open_recipe(recipe):
    st.session_state.recipe = recipe
    st.session_state.recipe_revision += 1
    go_to("My Recipe")


def import_recipe(title, lines, source=None, servings=None):
    open_recipe(new_recipe(title, lines, source, servings))


def set_recipe_value(field, widget_key):
    st.session_state.recipe[field] = st.session_state[widget_key]


def edit_line(row, line_key, match_key, grams_key):
    previous = row["line"].strip()
    new_line = st.session_state[line_key]
    replace_line(row, new_line)
    if previous != new_line.strip():
        st.session_state.pop(match_key, None)
        st.session_state.pop(grams_key, None)


def set_match(row, widget_key):
    choice = st.session_state[widget_key]
    if choice == ALL_FOODS:
        return
    row.update(food_code=None if choice in (None, SKIP) else choice, match_confirmed=choice is not None, swap=None)


def set_manual_match(row, widget_key, shortlist_key):
    code = st.session_state[widget_key]
    if code:
        row.update(food_code=code, match_confirmed=True, swap=None)
        st.session_state.pop(shortlist_key, None)
        st.session_state.pop(widget_key, None)


def set_grams(row, widget_key):
    row["grams"] = st.session_state[widget_key] or 0.0


def remove_row(row_id):
    rows = st.session_state.recipe["rows"]
    rows[:] = [row for row in rows if row["id"] != row_id]


def add_row():
    rows = st.session_state.recipe["rows"]
    if len(rows) < MAX_ROWS:
        rows.append(new_row())


def set_swap(row, widget_key):
    row["swap"] = st.session_state[widget_key]


def nav_changed():
    page = st.session_state.ecoswap_nav
    if page:
        st.session_state.current_page = page
    else:
        st.session_state.ecoswap_nav = st.session_state.current_page


def render_header():
    page = st.session_state.pop("next_page", None)
    if page:
        st.session_state.ecoswap_nav = page
        st.session_state.current_page = page
    with st.container(key="editorial-header"):
        wordmark, navigation = st.columns([1, 3], vertical_alignment="center")
        wordmark.title("EcoSwap", anchor=False)
        with navigation:
            page = st.segmented_control("Page", PAGES, selection_mode="single", key="ecoswap_nav",
                                        label_visibility="collapsed", on_change=nav_changed)
    return page


def render_hero():
    with st.container(key="recipe-hero"):
        copy, photo = st.columns([1, 1.08], gap="large", vertical_alignment="center")
        with copy:
            st.html("<h2>Cook what you love.<br><em>Make it greener.</em></h2>")
            st.write("Estimate your recipe’s carbon footprint and see which ingredient swaps make a difference.")
            with st.container(horizontal=True):
                st.button("Find a recipe", type="primary", on_click=go_to, args=("Find & Scan",))
                st.button("Plan my week", on_click=go_to, args=("Planner",))
                st.button("Start a blank recipe", type="tertiary", on_click=import_recipe, args=("My recipe", []))
        with photo:
            st.image(str(ASSETS / "hero.webp"), width="stretch")


def render_source(source, servings):
    if not source:
        return
    provider = source.get("provider") or "Recipe source"
    url = source.get("url") or ""
    try:
        if urlsplit(url).scheme == "https" and urlsplit(url).netloc:
            st.link_button(provider, url, type="tertiary")
        else:
            st.text(provider)
    except ValueError:
        st.text(provider)
    if servings is None:
        st.caption("Add the number of servings to see per-serving estimates.")


def render_paste(revision, recipe):
    with st.expander("Paste an ingredient list"):
        with st.form("paste_recipe"):
            text = st.text_area("One ingredient per line", key=f"paste_{revision}", height=150,
                                placeholder="300 g spaghetti\n1 onion, finely chopped\n2 tbsp olive oil")
            if st.form_submit_button("Replace ingredient list"):
                lines = [line.strip() for line in text.splitlines() if line.strip()]
                if not lines:
                    st.warning("Enter at least one ingredient.")
                elif len(lines) > MAX_ROWS or any(len(line) > MAX_LINE for line in lines):
                    st.warning(f"Use up to {MAX_ROWS} lines with up to {MAX_LINE} characters each.")
                else:
                    import_recipe(recipe["title"], lines, recipe["source"], recipe["servings"])
                    st.rerun()


def render_editor(recipe, matcher, foods, categories, keyword):
    revision = st.session_state.recipe_revision
    st.header("My Recipe", anchor=False)
    name, portions = st.columns([3, 1])
    title_key, servings_key = f"title_{revision}", f"servings_{revision}"
    name.text_input("Recipe name", value=recipe["title"], max_chars=MAX_TITLE, key=title_key,
                    on_change=set_recipe_value, args=("title", title_key))
    portions.number_input("Servings", min_value=1, max_value=50, value=recipe["servings"], step=1,
                          placeholder="Enter servings", key=servings_key, on_change=set_recipe_value,
                          args=("servings", servings_key))
    render_source(recipe["source"], recipe["servings"])
    render_paste(revision, recipe)
    st.subheader("Ingredients", anchor=False)
    st.caption("Edit a recipe line or enter its weight in grams. Review suggested matches where prompted.")
    matched = []
    threshold = matcher.threshold if matcher is not None else 1.0
    with st.container(key="ingredient-grid", gap=None):
        for row in recipe["rows"]:
            base = f"{revision}_{row['id']}"
            line_key, grams_key, food_key = f"line_{base}", f"grams_{base}", f"food_{base}"
            line, amount, food_col, remove = st.columns([4, 1.2, 4, 0.85], vertical_alignment="bottom")
            line.text_input("Ingredient and amount", value=row["line"], max_chars=MAX_LINE, key=line_key,
                            on_change=edit_line, args=(row, line_key, food_key, grams_key))
            parsed_name = parse_ingredient(row["line"])["name"]
            candidates = candidates_for(parsed_name, matcher, keyword)
            info = describe_row(row, candidates, foods, categories, keyword, threshold)
            amount.number_input("Grams", min_value=0.0, max_value=float(MAX_GRAMS), step=10.0,
                                value=float(info["weight_grams"]) if info["weight_grams"] is not None else None,
                                placeholder="Weight", disabled=not row["line"].strip(), key=grams_key,
                                on_change=set_grams, args=(row, grams_key))
            labels = {code: foods.at[code, "name"] for code, _ in candidates}
            if info["food_code"]:
                labels.setdefault(info["food_code"], info["food"])
            proxy_code = ingredient_proxy_code(parsed_name)
            if proxy_code in labels:
                labels[proxy_code] += " (Pecorino proxy)"
            labels[ALL_FOODS] = "Search all Agribalyse foods"
            labels[SKIP] = "Exclude from footprint"
            selected = SKIP if row["match_confirmed"] and row["food_code"] is None else info["food_code"]
            options = list(labels)
            pick = food_col.selectbox(
                "Matched food", options, index=options.index(selected) if selected else None,
                disabled=not parsed_name, format_func=labels.get, key=food_key,
                placeholder="Choose a food match", on_change=set_match, args=(row, food_key),
                help=("Agribalyse has no exact Pecorino entry. Choose the sheep’s-milk cheese proxy to include "
                      "an approximation, or search for another food." if proxy_code else None),
            )
            if pick == ALL_FOODS:
                manual_key = f"manual_{base}"
                food_col.selectbox("All Agribalyse foods", foods.index, index=None,
                                   format_func=lambda code: foods.at[code, "name"], key=manual_key,
                                   placeholder="Type a food name", on_change=set_manual_match,
                                   args=(row, manual_key, food_key))
            remove.button("Remove", icon=":material/close:", key=f"remove_{base}", help="Remove ingredient",
                          on_click=remove_row, args=(row["id"],))
            if row["line"].strip():
                matched.append(info)
    st.button("Add ingredient", icon=":material/add:", on_click=add_row, disabled=len(recipe["rows"]) >= MAX_ROWS)
    return matched


def describe_recipe(recipe, matcher, foods, categories, keyword):
    threshold = matcher.threshold if matcher is not None else 1.0
    return [describe_row(row, candidates_for(parse_ingredient(row["line"])["name"], matcher, keyword),
                         foods, categories, keyword, threshold)
            for row in recipe["rows"] if row["line"].strip()]


def render_footprint(scored, total, servings, modified_total, applied):
    st.header("Recipe footprint", anchor=False)
    counted = scored.dropna(subset=["kg_co2e"]).sort_values("kg_co2e", ascending=False, kind="stable")
    partial = len(counted) < len(scored)
    with st.container(key="footprint-metrics"):
        m1, m2, m3 = st.columns(3, gap=None)
        m1.metric("Estimated subtotal" if partial else "Whole recipe",
                  f"{total:.2f} kg CO₂e" if len(counted) else "—")
        m2.metric("Subtotal per serving" if partial else "Per serving",
                  f"{total / servings:.2f} kg CO₂e" if len(counted) and servings else "—")
        with m3.container(key="swap-estimate"):
            st.metric("Subtotal with swaps" if partial else "With your swaps",
                      f"{modified_total:.2f} kg CO₂e" if applied else "—",
                      delta=f"{total - modified_total:.2f} kg saved" if applied else None,
                      delta_color="normal")
    st.caption(f"Agribalyse estimate · {len(counted)} of {len(scored)} ingredients included.")
    if len(counted):
        chart_data = counted.copy()
        duplicate = chart_data["line"].duplicated(keep=False)
        occurrences = chart_data.groupby("line").cumcount().add(1).astype(str)
        chart_data.loc[duplicate, "line"] += " (" + occurrences[duplicate] + ")"
        chart = (alt.Chart(chart_data).mark_bar(color=BAR_COLOR, size=16, cornerRadiusEnd=3).encode(
            x=alt.X("kg_co2e:Q", title="kg CO₂e by ingredient", axis=alt.Axis(tickCount=6)),
            y=alt.Y("line:N", sort=chart_data["line"].tolist(), title=None),
            tooltip=[alt.Tooltip("line:N", title="Ingredient"), alt.Tooltip("food:N", title="Matched food"),
                     alt.Tooltip("kg_co2e:Q", title="kg CO₂e", format=".2f"),
                     alt.Tooltip("share:Q", title="Share of total", format=".0%")]
        ).properties(
            height=alt.Step(32),
            autosize=alt.AutoSizeParams(type="fit-x", contains="padding", resize=True),
        ).configure_axis(
            labelFont="Georgia", titleFont="Georgia", labelFontSize=13, titleFontSize=14,
            labelColor="#4F453F", titleColor="#4F453F", gridOpacity=0.23, domain=False
        ).configure_axisY(labelLimit=150, labelOverlap=False).configure_view(stroke=None))
        st.altair_chart(chart, width="stretch")
        with st.expander("Footprint details"):
            table = counted[["line", "food", "grams", "co2_kg_per_kg", "kg_co2e", "match_score"]]
            st.dataframe(table, hide_index=True, column_config={
                "line": "Ingredient", "food": "Matched food", "grams": st.column_config.NumberColumn("Grams"),
                "co2_kg_per_kg": st.column_config.NumberColumn("kg CO₂e / kg", format="%.2f"),
                "kg_co2e": st.column_config.NumberColumn("kg CO₂e", format="%.2f"),
                "match_score": st.column_config.NumberColumn("Match score", format="%.2f")})
    pending = scored[scored["kg_co2e"].isna()]
    if len(pending):
        with st.expander(f"Review {len(pending)} ingredients outside the estimate", expanded=not len(counted)):
            for row in pending.itertuples():
                st.text(f"{row.line} — {row.reason or 'no emissions factor'}")
    return counted


def group_options(suggestions):
    groups = {}
    for suggestion in suggestions:
        if suggestion["to_code"]:
            groups.setdefault(suggestion["ingredient_id"], {}).setdefault(suggestion["to_code"], suggestion)
    return groups


def sync_swap_widget(row, widget_key, options):
    if row["swap"] is not None and row["swap"] not in options:
        row["swap"] = None
        st.session_state.pop(widget_key, None)


def render_swaps(recipe, suggestions, applied, rows, modified):
    st.header("Lower-impact swaps", anchor=False)
    if not suggestions:
        st.write("No lower-impact swaps found for the ingredients in the estimate.")
        return
    st.caption("Compare replacements at the same weight. Check the notes for practical cooking amounts.")
    groups = group_options(suggestions)
    with st.container(key="swap-panel"):
        for row in recipe["rows"]:
            options = groups.get(row["id"], {})
            key = f"swap_{st.session_state.recipe_revision}_{row['id']}"
            sync_swap_widget(row, key, options)
            if not options:
                continue
            codes = [None, *options]
            labels = {code: f"{choice['to']} · {choice['kg_co2e_saved']:.2f} kg CO₂e saved"
                      for code, choice in options.items()}
            labels[None] = "Keep original ingredient"
            st.selectbox(f"Swap for {row['line']}", codes, index=codes.index(row["swap"]), format_func=labels.get,
                         key=key, on_change=set_swap, args=(row, key))
            with st.expander("Why these swaps?"):
                for choice in options.values():
                    tag = " · AI suggestion" if choice["source"] == "ai" else ""
                    note = choice["notes"] if isinstance(choice["notes"], str) else ""
                    st.markdown(f"**{choice['to']}**{tag} · {choice['reason']}. {note}")
                    if choice.get("also_healthier"):
                        st.caption(describe_change(choice["per_serving_change"]))
    if applied:
        original, revised = st.columns(2)
        for col, title, ingredients in ((original, "Original", rows), (revised, "With swaps", modified)):
            with col:
                st.subheader(title, anchor=False)
                for row in ingredients:
                    st.text(row["line"] if row["grams"] is None else f"{row['grams']:g} g · {row['name']}")
        st.button("Make a shopping list", on_click=go_to, args=("Shopping List",), type="primary")


def render_health(counted, foods, nutrients, servings, similar):
    if servings is None:
        st.caption("Add servings to see nutrition estimates and lower-salt, sugar or saturated-fat swaps.")
        return
    nutrition = recipe_nutrition(counted, nutrients, servings)
    if not nutrition["grams"]:
        st.write("No counted ingredient yet: pick the foods above to see the nutrition.")
    else:
        lights = traffic_lights(nutrition)
        st.caption(f"Per serving (≈ {nutrition['serving_grams']:.0f} g), from the CIQUAL values of the matched foods. "
                   "% = share of an adult’s daily reference intake.")
        with st.container(key="nutrition-metrics"):
            cols = st.columns(len(NUTRIENTS), gap=None)
            for col, n in zip(cols, NUTRIENTS):
                value = nutrition["per_serving"][n]
                col.metric(LABELS[n], f"{value:.0f} {UNITS[n]}" if n == "kcal" else f"{value:.1f} {UNITS[n]}",
                           help=f"{nutrition['ri_pct'][n]:.0f}% of the reference intake")
                col.caption(f"{nutrition['ri_pct'][n]:.0f}% RI" + (f" · {light_word(lights[n])}" if n in lights else ""))
        missing = sorted({line for n in ("satfat_g", "sugars_g", "salt_g") for line in nutrition["missing"][n]})
        if missing:
            st.caption("No CIQUAL value for some nutrients of: " + "; ".join(missing) + ". Those figures may be low.")

        health_swaps = healthier_swaps(counted, foods, nutrients, servings, lights, similar=similar)
        if health_swaps:
            with st.container(key="health-swap-panel"):
                for h in health_swaps:
                    co2 = (f" · :green[also ≈ {-h['kg_co2e_change']:.1f} kg CO₂e less]" if h["also_lower_co2"]
                           else f" · :orange[≈ {h['kg_co2e_change']:.1f} kg CO₂e more]" if h["kg_co2e_change"] >= 0.05
                           else "")
                    st.markdown(f"**{h['from']} → {h['to']}** · AI suggestion{co2}  \n"
                                f"{h['line']}: {describe_change(h['per_serving_change'])}.")
            st.caption("Same weight, same food group: check each swap suits your dish.")
        elif any(lights[n] != "low" for n in ("satfat_g", "sugars_g", "salt_g")):
            st.write("No healthier swap in the same food group for the ingredients that matter most here.")
        else:
            st.write("Saturated fat, sugars and salt are all low for this recipe: no healthier swap needed.")
        st.caption("Traffic lights follow UK front-of-pack guidance. A serving over 30% of the reference intake is high. "
                   "CIQUAL provides estimates for the matched foods.")


def render_feedback(recipe, total, matched):
    with st.expander("Send feedback to the EcoSwap team"):
        with st.form("feedback", clear_on_submit=True):
            useful = st.radio("Would this help you choose lower-impact ingredients?", ["yes", "maybe", "no"],
                              index=None, horizontal=True)
            lines = list(dict.fromkeys(row["line"] for row in matched))
            wrong = st.multiselect("Was any ingredient matched to the wrong food?", lines)
            comment = st.text_area("Anything confusing, missing or wrong?", height=90)
            tester = st.text_input("Your name or team (optional)")
            if st.form_submit_button("Send feedback"):
                if useful is None and not wrong and not comment.strip():
                    st.warning("Answer at least one question before sending.")
                else:
                    save_feedback(tester, useful, wrong, comment, recipe, total, matched)
                    st.success("Thank you. Your feedback was saved.")


def render_recipe(recipe):
    if st.session_state.recipe_revision == 0:
        render_hero()
    foods, categories, swaps, keyword, nutrients = load_reference()
    matcher = load_ai()
    similar = matcher.similar_foods if matcher is not None else None
    if matcher is None:
        st.warning("The ingredient model is temporarily unavailable. Showing keyword matches from Agribalyse.")
        st.button("Retry ingredient model", on_click=load_ai.clear)
    rows = render_editor(recipe, matcher, foods, categories, keyword)
    if not rows:
        st.info("Add ingredients, paste a list, or find a recipe to estimate its footprint.")
        render_feedback("", 0.0, [])
        return
    scored, total, suggestions = recipe_options(rows, swaps, categories, foods, similar)
    modified, applied = comparison(rows, {row["id"]: row["swap"] for row in recipe["rows"]}, suggestions, foods)
    modified_total = score_recipe(modified)[1] if applied else total
    servings = recipe["servings"]
    counted = render_footprint(scored, total, servings, modified_total, applied)
    if servings:
        annotate_swaps(suggestions, counted, nutrients, servings)
    render_swaps(recipe, suggestions, applied, rows, modified)
    with st.expander("Nutrition and healthier swaps"):
        render_health(counted, foods, nutrients, servings, similar)
    render_pesticide_monitoring(modified, bool(applied))
    render_feedback("\n".join(row["line"] for row in rows), total, rows)


def product_label(product):
    return product.get("product_name_en") or product.get("product_name") or f"Barcode {product['code']}"


def product_factor(product):
    try:
        value = float(product.get("co2_total_kg_per_kg"))
    except (TypeError, ValueError):
        return None
    return value if pd.notna(value) and 0 <= value < float("inf") else None


def render_product_details(product, foods):
    name = product_label(product)
    st.subheader(name, anchor=False)
    if product.get("brands"):
        st.text(product["brands"])
    off_code, factor = product.get("agribalyse_code"), product_factor(product)
    if off_code:
        food = foods.at[off_code, "name"] if off_code in foods.index else product.get("agribalyse_name_en")
        st.write(f"Agribalyse reference · {food or off_code}")
    st.write(f"Estimated {factor:.2f} kg CO₂e per kg" if factor is not None else "No emissions figure available.")
    if product.get("eco_grade"):
        st.write(f"Environmental score · {str(product['eco_grade']).upper()}")
    nutrition_grade = str(product.get("nutriscore_grade") or "").upper()
    if nutrition_grade in {"A", "B", "C", "D", "E"}:
        st.write(f"Nutri-Score · {nutrition_grade}")
    render_additives(product)
    if product.get("code") and str(product["code"]).isascii() and str(product["code"]).isdigit():
        st.link_button("Open Food Facts record", f"https://world.openfoodfacts.org/product/{product['code']}")


def lookup_product(code):
    try:
        product = get_product(code)
    except (requests.RequestException, OSError, ValueError):
        st.error("Open Food Facts is temporarily unavailable. Try again shortly.")
        return None
    if product is None:
        st.warning(f"Open Food Facts has no product for {code}.")
    return product


def render_off(barcode):
    # Official recalls may exist for barcodes missing from Open Food Facts.
    render_barcode_recalls(barcode)
    product = lookup_product(barcode)
    if product is None:
        return
    foods, _, _, keyword, _ = load_reference()
    render_product_details(product, foods)
    with st.expander("Compare with a package or ingredient reference"):
        from scanners import normalize_barcode

        with st.form("compare_product"):
            other = st.text_input("Second product barcode", max_chars=20)
            if st.form_submit_button("Compare packaged products"):
                normal = normalize_barcode(other)
                if normal and normal != barcode:
                    st.session_state["barcode_to_compare"] = (barcode, normal)
                else:
                    st.session_state.pop("barcode_to_compare", None)
                    st.warning("Enter a different retail barcode to compare.")
        first, second = st.session_state.get("barcode_to_compare", (None, None))
        if first == barcode:
            render_barcode_recalls(second)
            another = lookup_product(second)
            if another is not None:
                render_product_details(another, foods)
                left, right = product_factor(product), product_factor(another)
                if left is not None and right is not None:
                    st.caption(f"Difference in reported estimates · {abs(right - left):.2f} kg CO₂e per kg")
        if st.button("Compare with the name match"):
            st.session_state["barcode_name_comparison"] = barcode
        if st.session_state.get("barcode_name_comparison") == barcode:
            matcher = load_ai()
            results = candidates_for(product_label(product), matcher, keyword)
            threshold = matcher.threshold if matcher is not None else 1.0
            if results and results[0][1] >= threshold:
                code, _ = results[0]
                st.write(f"{foods.at[code, 'name']} · {foods.at[code, 'co2_kg_per_kg']:.2f} kg CO₂e per kg")
                if product.get("agribalyse_code") and same_food(code, product["agribalyse_code"], foods):
                    st.caption("Matches the Agribalyse reference on Open Food Facts.")
            else:
                st.write("The name is too ambiguous for a confident ingredient match.")
    st.caption("Open Food Facts reports category-level estimates for products that have an Agribalyse reference.")


def render_find():
    from discovery_ui import render_discovery
    from scan_ui import render_product_scan, render_recipe_scan

    st.header("Find & Scan", anchor=False)
    modes = ("Search recipes", "Recipe photo", "Product barcode", "Spain recalls")
    selected = st.radio("Find & Scan options", modes, horizontal=True, key="find_mode", label_visibility="collapsed",
                        index=modes.index(st.session_state.get("find_last_mode", modes[0])))
    st.session_state.find_last_mode = selected
    if selected == "Search recipes":
        render_discovery(import_recipe)
    elif selected == "Recipe photo":
        render_recipe_scan(import_recipe)
    elif selected == "Spain recalls":
        render_spanish_recalls()
    else:
        barcode = render_product_scan()
        if barcode:
            render_off(barcode)
    if "next_page" in st.session_state:
        st.rerun()


def render_shopping_page(recipe):
    from kitchen_ui import render_shopping

    rows_available = any(row["line"].strip() for row in recipe["rows"])
    if not rows_available:
        st.header("Shopping List", anchor=False)
        st.info("Add ingredients in My Recipe to create a shopping list.")
        st.button("Open My Recipe", on_click=go_to, args=("My Recipe",))
        return
    foods, categories, swaps, keyword, _ = load_reference()
    matcher = load_ai()
    rows = describe_recipe(recipe, matcher, foods, categories, keyword)
    if any(row["swap"] for row in recipe["rows"]):
        similar = matcher.similar_foods if matcher is not None else None
        _, _, suggestions = recipe_options(rows, swaps, categories, foods, similar)
        modified, _ = comparison(rows, {row["id"]: row["swap"] for row in recipe["rows"]}, suggestions, foods)
    else:
        modified = rows
    render_shopping(shopping_rows(rows), shopping_rows(modified), recipe["servings"])


def render_sidebar():
    with st.sidebar:
        st.header("About EcoSwap", anchor=False)
        st.write("Created by ESADE Group 8 for Perspectives on AI, Business and Sustainability.")
        with st.expander("Matching and data"):
            st.markdown("EcoSwap multiplies each matched ingredient’s weight by its Agribalyse emissions factor. "
                        "The food embedding model ranks 1,615 foods. On the team’s 29-line holdout, "
                        "matching accuracy was 79% with the model and 48% with keywords.")
            st.caption("Sources include Agribalyse, CIQUAL, TheMealDB and Open Food Facts.")
        with st.expander("For the team"):
            st.caption("Download feedback after each testing session. Streamlit Cloud can clear its disk on restart.")
            st.download_button("Download feedback (CSV)", read_feedback() or "no feedback yet\n",
                               file_name="feedback.csv", mime="text/csv")


def main():
    if "recipe" not in st.session_state:
        st.session_state.recipe = new_recipe("Spaghetti Bolognese", SAMPLE_RECIPE.splitlines(), servings=4)
        st.session_state.recipe_revision = 0
        st.session_state.ecoswap_nav = st.session_state.current_page = "My Recipe"
    render_sidebar()
    page = render_header()
    recipe = st.session_state.recipe
    if page == "My Recipe":
        render_recipe(recipe)
    elif page == "Browse":
        from browse_ui import render_browse

        render_browse(import_recipe, build_catalogue)
    elif page == "Planner":
        from planner_ui import render_planner

        render_planner(import_recipe, build_catalogue)
    elif page == "Tracker":
        from tracker_ui import render_tracker

        foods, categories, swaps, keyword, _ = load_reference()
        render_tracker((foods, categories, swaps, keyword), load_prices(), load_ai())
    elif page == "Find & Scan":
        render_find()
    elif page == "Shopping List":
        render_shopping_page(recipe)
    elif page == "My Cookbook":
        from kitchen_ui import render_cookbook

        render_cookbook(recipe, open_recipe)


main()
