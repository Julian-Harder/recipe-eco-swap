"""The recipe catalogue: every TheMealDB recipe scored once with the same pipeline as My Recipe.

    python src/catalog.py             # fetch all recipes (a-z), score them with the AI matcher, write the files
    python src/catalog.py --keyword   # same with the keyword baseline (fast, for testing)

Writes data/index/catalog.csv (one row per recipe: footprint, cost, nutrition per serving, best swap) and
data/index/catalog_lines.csv (one row per ingredient line, used for the planner's shopping list).

Scoring a whole catalogue the same way is what a chat assistant cannot do: every figure is computed from the
same factors, so recipes can be ranked, filtered and combined into a week plan, and they come out the same
every time. Lines the matcher is not confident about are left out and reported as coverage, never guessed.
"""
import json
import math
import re
import string
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd  # noqa: E402

from health import NUTRIENTS, recipe_nutrition  # noqa: E402
from normalize import ingredient_proxy_code  # noqa: E402
from prices import cost  # noqa: E402
from recipe_search import _cached_get, _usable_meals, recipe_lines  # noqa: E402
from recipe_workspace import describe_row, new_row, parse_ingredient, recipe_options  # noqa: E402

INDEX = Path(__file__).resolve().parents[1] / "data" / "index"
CATALOG = INDEX / "catalog.csv"
CATALOG_LINES = INDEX / "catalog_lines.csv"
# TheMealDB rarely gives servings. Then a serving is taken as about 400 g of ingredients, 650 kcal or 40 g of
# protein (a generous main course), whichever gives more servings, between 2 and 8. The protein rule catches dried
# pulses, which weigh little before cooking and have no energy value in CIQUAL for some foods.
SERVING_GRAMS = 400
SERVING_KCAL = 650
SERVING_PROTEIN_G = 40
MIN_SERVINGS, MAX_SERVINGS = 2, 8
# kg CO2e per serving. A: well under a typical meat dish; E: a beef or lamb main course.
GRADES = ((0.5, "A"), (1.0, "B"), (2.0, "C"), (3.5, "D"), (math.inf, "E"))
MAIN_COURSE_EXCLUDED = {"Dessert", "Breakfast", "Side", "Starter"}
MEAT_OR_FISH_CATEGORIES = {"Beef", "Chicken", "Pork", "Lamb", "Goat", "Seafood"}
WATER = re.compile(r"\b(?:water|ice)\b", re.I)  # weighs a lot, emits nothing: left out of weight coverage
ANIMAL_SUBGROUPS = {
    "viandes crues", "viandes cuites", "charcuteries", "autres produits à base de viande", "poissons crus",
    "poissons cuits", "mollusques et crustacés crus", "mollusques et crustacés cuits",
    "produits à base de poissons et produits de la mer",
}
MEAT_WORDS = ("beef", "pork", "chicken", "lamb", "bacon", "ham", "sausage", "chorizo", "turkey", "duck", "veal",
              "mince", "anchov", "fish", "salmon", "tuna", "prawn", "shrimp", "cod", "gelatin", "lard", "pancetta",
              "goat meat", "mutton", "venison", "oxtail", "kidney", "liver", "squid", "mussel", "crab", "lobster")


def grade(kg_per_serving: float) -> str:
    return next(letter for limit, letter in GRADES if kg_per_serving <= limit)


def fetch_all_meals(get=None, api_key: str = "1", pause: float = 0.3) -> list[dict]:
    """Every recipe in TheMealDB, by first letter (the free API's way to list them all)."""
    meals = {}
    for letter in string.ascii_lowercase:
        found = _cached_get(letter, get, "f", api_key, time.monotonic() + 60)
        for meal in _usable_meals(found):
            meals.setdefault(meal["id"], meal)
        if get is None:
            time.sleep(pause)
    return sorted(meals.values(), key=lambda m: m["name"])


def _candidates(name, matcher, keyword):
    if not name:
        return []
    if proxy := ingredient_proxy_code(name):
        return [(proxy, 0.0)]
    if hasattr(matcher, "top_k"):
        return matcher.top_k(name, 5)
    code, score = (matcher or keyword).match_food(name)
    return [(code, score)] if code else []


def score_meal(meal: dict, matcher, reference: dict) -> tuple[dict, list[dict]]:
    """One recipe -> (summary row, ingredient rows). `reference` holds foods, categories, keyword, swaps,
    nutrients and prices (see load_reference)."""
    foods, prices = reference["foods"], reference["prices"]
    threshold = getattr(matcher, "threshold", 1.0)
    lines = recipe_lines(meal)
    rows = [describe_row(new_row(line), _candidates(parse_ingredient(line)["name"], matcher, reference["keyword"]),
                         foods, reference["categories"], reference["keyword"], threshold) for line in lines]
    scored, total, suggestions = recipe_options(rows, reference["swaps"], reference["categories"], foods,
                                                getattr(matcher, "similar_foods", None))
    counted = scored.dropna(subset=["kg_co2e"])
    # Every line with a known weight, matched or not, sizes the dish.
    grams = sum(float(row["weight_grams"]) for row in rows if row["weight_grams"])
    servings, estimated = meal.get("servings"), False
    if not servings:
        totals = recipe_nutrition(counted, reference["nutrients"], 1)["total"] if len(counted) else {}
        portions = max(grams / SERVING_GRAMS, totals.get("kcal", 0.0) / SERVING_KCAL,
                       totals.get("protein_g", 0.0) / SERVING_PROTEIN_G)
        servings = int(min(max(round(portions), MIN_SERVINGS), MAX_SERVINGS))
        estimated = True
    nutrition = recipe_nutrition(counted, reference["nutrients"], servings) if len(counted) else None
    eur = sum(cost(row.grams, row.food_code, prices) or 0.0 for row in counted.itertuples())
    subgroups = set(counted["subgroup"].dropna()) if len(counted) else set()
    text = " ".join(lines).lower()
    vegetarian = (meal["category"] not in MEAT_OR_FISH_CATEGORIES and not (subgroups & ANIMAL_SUBGROUPS)
                  and not any(word in text for word in MEAT_WORDS))
    # Share of the dish's known weight that is counted. Line coverage alone can hide an unmatched main
    # ingredient ("1 lb corned beef"), which would make a meat dish look like a low-footprint one.
    weighed = [row for row in rows if row["weight_grams"] and not WATER.search(row["line"])]
    known = sum(float(row["weight_grams"]) for row in weighed)
    counted_weight = sum(float(row["grams"]) for row in weighed if row["grams"] is not None)
    not_counted = [row["line"] for row in rows if row["grams"] is None]
    best = max(suggestions, key=lambda s: s["kg_co2e_saved"], default=None)
    top = counted.sort_values("kg_co2e", ascending=False).iloc[0] if len(counted) else None
    per_serving = total / servings
    summary = {
        "id": meal["id"], "name": meal["name"], "area": meal["area"], "category": meal["category"],
        "image_url": meal.get("image_url"), "thumbnail": meal.get("thumbnail"), "url": meal.get("url"),
        "source": meal.get("source"), "servings": servings, "servings_estimated": estimated,
        "lines": len(rows), "counted_lines": len(counted), "coverage": len(counted) / len(rows) if rows else 0.0,
        "weight_coverage": round(counted_weight / known, 3) if known else 0.0,
        "not_counted": json.dumps(not_counted, ensure_ascii=False),
        "kg_co2e": round(total, 3), "kg_co2e_serving": round(per_serving, 3), "grade": grade(per_serving),
        "eur_serving": round(eur / servings, 2),
        **{f"{n}_serving": round(nutrition["per_serving"][n], 1) if nutrition else None for n in NUTRIENTS},
        "vegetarian": vegetarian,
        "top_ingredient": None if top is None else top["line"],
        "top_share": None if top is None or not total else round(float(top["kg_co2e"]) / total, 2),
        "best_swap_from": best["from"] if best else None, "best_swap_to": best["to"] if best else None,
        "best_swap_saving_serving": round(best["kg_co2e_saved"] / servings, 3) if best else None,
        "ingredients": json.dumps([row["name"] or row["line"] for row in rows], ensure_ascii=False),
    }
    detail = [{"meal_id": meal["id"], "line": row["line"], "name": row["name"], "food_code": row["food_code"],
               "food": row["food"], "grams": row["grams"],
               "kg_co2e": None if row["grams"] is None or row["co2_kg_per_kg"] is None
               else round(row["grams"] / 1000 * float(row["co2_kg_per_kg"]), 4),
               "eur": None if row["grams"] is None else cost(row["grams"], row["food_code"], prices)}
              for row in rows]
    return summary, detail


def load_reference() -> dict:
    from foods import load_foods
    from health import load_nutrients
    from match import KeywordMatcher, load_categories
    from prices import price_table
    from swaps import load_swaps

    foods = load_foods()
    categories = load_categories()
    return {"foods": foods, "categories": categories, "keyword": KeywordMatcher(categories), "swaps": load_swaps(),
            "nutrients": load_nutrients(), "prices": price_table(foods)}


def build_catalog(meals: list[dict], matcher, reference: dict, progress=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    summaries, details = [], []
    for i, meal in enumerate(meals):
        summary, detail = score_meal(meal, matcher, reference)
        summaries.append(summary)
        details.extend(detail)
        if progress:
            progress(i + 1, len(meals))
    return pd.DataFrame(summaries), pd.DataFrame(details)


def save_catalog(catalog: pd.DataFrame, lines: pd.DataFrame, directory: Path | None = None) -> None:
    directory = INDEX if directory is None else directory
    catalog.to_csv(directory / CATALOG.name, index=False)
    lines.to_csv(directory / CATALOG_LINES.name, index=False)


def load_catalog(directory: Path | None = None) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    directory = INDEX if directory is None else directory
    if not (directory / CATALOG.name).exists():
        return None
    catalog = pd.read_csv(directory / CATALOG.name, dtype={"id": str})
    lines = pd.read_csv(directory / CATALOG_LINES.name, dtype={"meal_id": str, "food_code": str})
    for column in ("ingredients", "not_counted"):
        catalog[column] = catalog[column].map(json.loads)
    return catalog, lines


if __name__ == "__main__":
    from match import AIMatcher, KeywordMatcher

    reference = load_reference()
    matcher = KeywordMatcher(reference["categories"]) if "--keyword" in sys.argv else AIMatcher(reference["foods"])
    meals = fetch_all_meals()
    print(f"{len(meals)} recipes from TheMealDB")
    catalog, lines = build_catalog(meals, matcher, reference,
                                   progress=lambda i, n: i % 100 == 0 and print(f"{i}/{n}", flush=True))
    save_catalog(catalog, lines)
    print(f"\nWrote {CATALOG} and {CATALOG_LINES}")
    print(catalog[["kg_co2e_serving", "eur_serving", "protein_g_serving", "coverage"]].describe().round(2))
