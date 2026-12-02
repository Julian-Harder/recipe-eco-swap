"""Streamlit UI: paste a recipe or search a dish, check each ingredient's match, see the CO2e footprint,
the nutrition per serving, and lower-impact and healthier swaps.

Run from the project root:
    streamlit run src/app.py
"""
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import altair as alt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402
import streamlit.components.v1 as components  # noqa: E402

from barcode_scan import valid_gtin  # noqa: E402
from feedback import read_feedback, save_feedback  # noqa: E402
from foods import load_foods, same_food  # noqa: E402
from health import (LABELS, NUTRIENTS, UNITS, annotate_swaps, describe_change, healthier_swaps,  # noqa: E402
                    light_word, load_nutrients, recipe_nutrition, traffic_lights)
from match import AIMatcher, KeywordMatcher, load_categories  # noqa: E402
from parse import parse_line  # noqa: E402
from pipeline import SAMPLE_RECIPE, swap_category  # noqa: E402
from recipe_search import recipe_lines, search_dishes  # noqa: E402
from score import score_recipe  # noqa: E402
from swaps import load_swaps, suggest_swaps  # noqa: E402

SKIP = "skip"
BAR_COLOR = "#265743"
EDITORIAL_STYLES = Path(__file__).with_name("editorial.css")
INGREDIENT_COLUMNS = [3, 6, 1.8]

# Live camera scanner (src/components/barcode_scanner/index.html): reads a barcode from the video by itself and
# returns {"code", "format", "at"}.
barcode_scanner = components.declare_component(
    "barcode_scanner", path=str(Path(__file__).resolve().parent / "components" / "barcode_scanner"))

st.set_page_config(page_title="Recipe Eco-Score", page_icon="🌱", layout="wide")
st.html(EDITORIAL_STYLES)


@st.cache_resource(show_spinner="Loading the food model (the first run downloads ~440 MB)…")
def load_everything():
    foods = load_foods()
    categories = load_categories()
    return foods, categories, load_swaps(), AIMatcher(foods), KeywordMatcher(categories), load_nutrients()


@st.cache_data(show_spinner="Searching TheMealDB…", ttl=3600)
def find_dishes(query: str) -> list[dict]:
    return search_dishes(query)


foods, categories, swaps, matcher, keyword, nutrients = load_everything()

with st.sidebar:
    st.header("How it works")
    st.markdown(
        "Paste a recipe or search a dish.\n\n"
        "Check ingredient matches.\n\n"
        "See the carbon footprint and nutrition.\n\n"
        "Find lower-impact and healthier swaps."
    )
    with st.expander("Matching and data"):
        st.markdown(
            f"**Matcher:** `{matcher.model_name}` ranks 1,615 Agribalyse foods. It preselects a match when its "
            f"score is ≥ {matcher.threshold:.2f}; below that, you choose.\n\n"
            "**Dev set (48 lines):** right food 85% of the time, in the top 5 100% of the time "
            "(keyword baseline: 46%). Synonyms and typos are normalized first.\n\n"
            "**Footprint:** ingredient weight × its Agribalyse emissions factor. Swaps come from curated "
            "rules and similar lower-impact foods found by the model.\n\n"
            "**Health:** nutrition per serving from CIQUAL, UK traffic lights, and same-group swaps with less "
            "saturated fat, salt or sugars."
        )
        st.caption("Data: Agribalyse (ADEME/INRAE), CIQUAL nutrition (ANSES, via Open Food Facts), recipes from "
                   "TheMealDB. Results are estimates per food category, not measurements of a specific product, "
                   "and not medical advice.")
    with st.expander("For the team"):
        st.caption("Download the feedback after every test session: the hosted app's disk is wiped "
                   "when it restarts.")
        st.download_button("Download feedback (CSV)", read_feedback() or "no feedback yet\n",
                           file_name="feedback.csv", mime="text/csv")

with st.container(key="editorial-header", gap="small"):
    st.title("Recipe Eco-Score & Swap Assistant")
    st.markdown("Check your recipe’s footprint and nutrition, and find lower-impact and healthier swaps.")

if "recipe_text" not in st.session_state:
    st.session_state["recipe_text"] = SAMPLE_RECIPE

# Optional: find a recipe by dish name. A chosen recipe is copied into the recipe box, where it can be edited.
mode = st.radio("Start from", ["Paste a recipe", "Search a dish"], horizontal=True, label_visibility="collapsed")
if mode == "Search a dish":
    query = st.text_input("Dish", placeholder="e.g. thai curry, lasagne, chilli con carne")
    if query.strip():
        try:
            meals = find_dishes(query.strip())
        except Exception as exc:  # network down, TheMealDB unavailable
            meals = []
            st.error(f"Could not reach TheMealDB right now ({type(exc).__name__}). Try again, or paste a recipe.")
        else:
            if not meals:
                st.warning("TheMealDB has no recipe with these words. Try a shorter or more common name.")
        if meals:
            pick = st.selectbox("Recipes found", range(len(meals)),
                                format_func=lambda i: " · ".join(x for x in (meals[i]["name"], meals[i]["area"]) if x))
            meal = meals[pick]
            st.caption(f"{len(meal['ingredients'])} ingredients. TheMealDB does not say how many people a recipe "
                       f"serves: set the servings yourself. [Recipe on TheMealDB]({meal['url']})"
                       + (f" · [original source]({meal['source']})" if meal.get("source") else ""))
            if st.button("Use this recipe", type="primary"):
                st.session_state["recipe_text"] = "\n".join(recipe_lines(meal))
                st.session_state["recipe_from"] = (meal["name"], st.session_state["recipe_text"])

left, right = st.columns([4, 1])
recipe = left.text_area("Recipe", key="recipe_text", height=230, help="Use one line per ingredient.")
servings = right.number_input("Servings", min_value=1, max_value=50, value=4)
found_name, found_text = st.session_state.get("recipe_from", (None, None))
if found_name and recipe == found_text:
    right.caption(f"From TheMealDB: {found_name}. Amounts like \"1 onion\" use default weights: check the grams.")
lines = [line.strip() for line in recipe.splitlines() if line.strip()]
if not lines:
    st.info("Paste a recipe to start.")
    st.stop()

# 1. Ingredient matching, with a top-5 dropdown per line
st.subheader("Check the ingredients")
st.caption("Each match shows the food, kg CO₂e per kg, and the match score. Choose a food for lines marked "
           ":orange[please pick] and correct the grams as needed.")
ingredient_grid = st.container(key="ingredient-grid", gap=None)
head = ingredient_grid.columns(INGREDIENT_COLUMNS)
head[0].markdown("**Recipe line**")
head[1].markdown("**Matched food**")
head[2].markdown("**Grams**")

matched = []
for i, line in enumerate(lines):
    parsed = parse_line(line)
    candidates = matcher.top_k(parsed["name"], 5)
    confident = candidates[0][1] >= matcher.threshold
    labels = {code: f"{foods.at[code, 'name']} · {foods.at[code, 'co2_kg_per_kg']:.2f} · {score:.2f}"
              for code, score in candidates}
    labels[SKIP] = "Skip this ingredient (none of these)"
    scores = dict(candidates)

    col_line, col_food, col_grams = ingredient_grid.columns(INGREDIENT_COLUMNS, vertical_alignment="center")
    col_line.markdown(f"{line}" + ("" if confident else "  \n:orange[please pick]"))
    choice = col_food.selectbox(
        f"Food for {line}", list(labels), index=0 if confident else None, format_func=labels.get,
        placeholder="Not sure: pick the right food", key=f"food-{i}-{line}", label_visibility="collapsed")
    grams = col_grams.number_input(
        f"Grams for {line}", min_value=0.0, value=float(parsed["grams"] or 0.0), step=10.0,
        key=f"grams-{i}-{line}", label_visibility="collapsed")

    code = choice if choice not in (None, SKIP) else None
    reason = None
    if choice is None:
        reason = "no food picked"
    elif choice == SKIP:
        reason = "skipped"
    elif grams <= 0:
        reason = "amount unknown: enter grams"
    matched.append({
        "line": line, "name": parsed["name"], "grams": grams if reason is None else None,
        "food_code": code, "food": foods.at[code, "name"] if code else None,
        "match_score": scores.get(code), "co2_kg_per_kg": foods.at[code, "co2_kg_per_kg"] if code else None,
        "category": swap_category(code, categories, foods, keyword), "reason": reason,
    })

scored, total = score_recipe(matched)
counted = scored.dropna(subset=["kg_co2e"]).sort_values("kg_co2e", ascending=False)
suggestions = suggest_swaps(counted, swaps, categories, recipe_text=recipe, foods=foods, similar=matcher.similar_foods)
suggestions = annotate_swaps(suggestions, counted, nutrients, servings)  # does a CO2e swap also help health?

# 2. Footprint
st.subheader("Footprint")
best_saving = {}
for s in suggestions:
    best_saving[s["line"]] = max(best_saving.get(s["line"], 0.0), s["kg_co2e_saved"])
with_swaps = total - sum(best_saving.values())
with st.container(key="footprint-metrics"):
    m1, m2, m3 = st.columns(3, gap=None)
    m1.metric("Whole recipe", f"≈ {total:.1f} kg CO₂e")
    m2.metric("Per serving", f"≈ {total / servings:.2f} kg CO₂e")
    with m3.container(key="swap-estimate"):
        st.metric("With best swaps", f"≈ {with_swaps:.1f} kg CO₂e",
                  delta=f"-{total - with_swaps:.1f} kg" if total > with_swaps else None, delta_color="inverse",
                  help="If you make the biggest-saving swap for each ingredient below.")

if len(counted):
    chart = (
        alt.Chart(counted)
        .mark_bar(color=BAR_COLOR, size=16)
        .encode(
            x=alt.X("kg_co2e:Q", title="kg CO₂e"),
            y=alt.Y("line:N", sort="-x", title=None),
            tooltip=[alt.Tooltip("line:N", title="Recipe line"),
                     alt.Tooltip("food:N", title="Matched food"),
                     alt.Tooltip("kg_co2e:Q", title="kg CO2e", format=".2f"),
                     alt.Tooltip("share:Q", title="Share of total", format=".0%")])
        .properties(height=max(120, 30 * len(counted)))
        .configure_axis(labelFont="Times New Roman", titleFont="Times New Roman", labelFontSize=14,
                        titleFontSize=15, labelColor="#4F453F", titleColor="#4F453F", gridOpacity=0.3, domain=False)
        .configure_axisY(labelLimit=185, labelOverlap=False)
        .configure_view(stroke=None)
    )
    st.altair_chart(chart)
    with st.expander("Table view"):
        table = counted[["line", "food", "grams", "co2_kg_per_kg", "kg_co2e", "share"]].copy()
        table["share"] = table["share"] * 100
        st.dataframe(table, hide_index=True, column_config={
            "line": "Recipe line", "food": "Matched food", "grams": st.column_config.NumberColumn("Grams", format="%.0f"),
            "co2_kg_per_kg": st.column_config.NumberColumn("kg CO2e / kg", format="%.2f"),
            "kg_co2e": st.column_config.NumberColumn("kg CO2e", format="%.2f"),
            "share": st.column_config.NumberColumn("Share", format="%.0f%%")})

not_counted = scored[scored["kg_co2e"].isna()]
if len(not_counted):
    st.warning("Not counted in the total: " + "; ".join(
        f"**{r['line']}** ({r['reason'] or 'no CO2 value'})" for _, r in not_counted.iterrows()))

# 3. Swaps
st.subheader("Lower-impact swaps")
if suggestions:
    with st.container(key="swap-panel"):
        for s in suggestions:
            note = f" *{s['notes']}*" if isinstance(s["notes"], str) and s["notes"] else ""
            tag = " · AI suggestion" if s.get("source") == "ai" else ""
            if s.get("also_healthier"):
                tag += f" · :green[better for health too: {describe_change(s['per_serving_change'])}]"
            st.markdown(f"**{s['from']} → {s['to']}**{tag} · **≈ {s['kg_co2e_saved']:.1f} kg CO₂e saved**  \n"
                        f"{s['line']} ({s['kg_co2e_before']:.1f} → {s['kg_co2e_after']:.1f} kg CO₂e). {s['reason']}.{note}")
    st.caption("Savings assume the same replacement weight. See each swap’s note for practical amounts.")
else:
    st.write("No lower-impact swaps found for these ingredients.")

# Health: nutrition per serving, traffic lights, healthier swaps (same matched foods and grams as above)
st.subheader("Health: nutrition and healthier swaps")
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

    health_swaps = healthier_swaps(counted, foods, nutrients, servings, lights, similar=matcher.similar_foods)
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
    st.caption("Traffic lights: UK front-of-pack guidance (per 100 g of the dish; a serving over 30% of the reference "
               "intake is high). A food guide, not medical advice. Pesticide residues are not covered.")

# 4. A real packaged product from Open Food Facts, compared with our category-level estimate
st.subheader("Check a packaged product (Open Food Facts)")
st.caption("Scan or type the barcode of a product you have at home. Open Food Facts contributors link products to "
           "an Agribalyse food; we show their figure next to what our matcher picks from the product's name.")
# Scanning fills the barcode box below, which runs the same lookup as a typed barcode.
if "barcode" not in st.session_state:
    st.session_state["barcode"] = ""
scan_cam, scan_upload = st.columns(2)
use_camera = scan_cam.toggle("Scan with the camera",
                             help="Point the camera at the barcode: it is read by itself, no photo to take.")
live = None
if use_camera:
    with scan_cam:
        live = barcode_scanner(key="live-barcode", default=None)
upload = scan_upload.file_uploader("Or upload a photo of the barcode", type=["jpg", "jpeg", "png", "webp"],
                                   help="For a photo you already have, or when the camera is not available.")
if isinstance(live, dict) and live.get("at") != st.session_state.get("last_live"):  # a new read, not a rerun
    st.session_state["last_live"] = live.get("at")
    code = str(live.get("code", ""))
    if valid_gtin(code):  # the scanner checks this too; never trust what comes from the browser
        st.session_state["barcode"] = code
        st.session_state["scan_message"] = ("success", f"Barcode read: {code}")
if upload is not None:
    source = upload
    source_id = getattr(source, "file_id", None) or hashlib.sha1(source.getvalue()).hexdigest()
    if st.session_state.get("last_scan") != source_id:  # a new photo: read it once, not on every rerun
        st.session_state["last_scan"] = source_id
        try:
            from barcode_scan import read_barcodes

            found = read_barcodes(source)
        except ImportError:
            st.session_state["scan_message"] = ("error", "The barcode scanner is not installed here "
                                                "(opencv-python-headless). Type the number instead.")
        except ValueError:
            st.session_state["scan_message"] = ("error", "That file is not an image.")
        else:
            if found:
                st.session_state["barcode"] = found[0]
                st.session_state["scan_message"] = ("success", f"Barcode read: {found[0]}")
            else:
                st.session_state["scan_message"] = (
                    "warning", "No barcode found in that photo. Try again closer, flat and in good light, "
                               "or type the number under the barcode.")
kind, text = st.session_state.get("scan_message", (None, None))
if kind and (use_camera or upload is not None):
    getattr(st, kind)(text)
barcode = st.text_input("Barcode", key="barcode", placeholder="e.g. 5000159484695", max_chars=14)
if barcode.strip():
    from off_api import get_product

    try:
        product = get_product(barcode)
    except Exception as exc:  # network down, rate limit, OFF unavailable
        product = None
        st.error(f"Could not reach Open Food Facts right now ({type(exc).__name__}). Try again in a minute.")
    else:
        if product is None:
            st.warning("Open Food Facts does not know this barcode.")
    if product:
        name = product.get("product_name_en") or product.get("product_name") or "(no name)"
        st.markdown(f"**{name}**" + (f" · {product['brands']}" if product.get("brands") else ""))
        c1, c2 = st.columns(2)
        off_code, off_co2 = product.get("agribalyse_code"), product.get("co2_total_kg_per_kg")
        with c1:
            st.markdown("**Open Food Facts says**")
            if off_code:
                label = foods.at[off_code, "name"] if off_code in foods.index else product.get("agribalyse_name_en")
                st.write(f"Agribalyse food: {label or off_code}")
                if off_co2 is not None:
                    st.write(f"≈ {float(off_co2):.2f} kg CO2e per kg")
            else:
                st.write("No Agribalyse link for this product yet.")
            if product.get("eco_grade"):
                st.write(f"Eco-Score: {str(product['eco_grade']).upper()}")
            if product.get("nutriscore_grade") and str(product["nutriscore_grade"]).lower() in "abcde":
                st.write(f"Nutri-Score: {str(product['nutriscore_grade']).upper()}")
        with c2:
            st.markdown("**Our matcher picks (from the name)**")
            code, match_score = matcher.match_food(name) if name != "(no name)" else (None, 0.0)
            if code:
                st.write(f"{foods.at[code, 'name']} (score {match_score:.2f})")
                st.write(f"≈ {foods.at[code, 'co2_kg_per_kg']:.2f} kg CO2e per kg")
            else:
                top = matcher.top_k(name, 1)[0] if name != "(no name)" else None
                st.write("Not confident" + (f" (best guess: {foods.at[top[0], 'name']})" if top else ""))
        if off_code and code:
            if same_food(code, off_code, foods):
                st.success("Same Agribalyse food as Open Food Facts.")
            else:
                st.info("Different food from Open Food Facts: product names often carry brand or marketing words.")

# 5. Feedback from testers (level 4: someone outside the team used it, feedback is logged)
st.divider()
st.subheader("Tell us what you think")
st.caption("You are testing a student prototype (ESADE, Group 8). Your answers help us improve it.")
with st.form("feedback", clear_on_submit=True):
    useful = st.radio("Would this help you choose lower-impact ingredients?", ["yes", "maybe", "no"],
                      index=None, horizontal=True)
    wrong = st.multiselect("Was any ingredient matched to the wrong food?", lines,
                           placeholder="Pick the lines that were wrong (if any)")
    comment = st.text_area("Anything confusing, missing or wrong?", height=90)
    tester = st.text_input("Your name or team (optional)")
    if st.form_submit_button("Send feedback"):
        if useful is None and not wrong and not comment.strip():
            st.warning("Answer at least one question before sending.")
        else:
            save_feedback(tester, useful, wrong, comment, recipe, total, matched)
            st.success("Thank you! Your feedback was saved.")
