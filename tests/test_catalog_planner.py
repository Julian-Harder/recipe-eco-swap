"""The scored recipe catalogue and the week planner."""
import json
from pathlib import Path

import pandas as pd
import pytest

from catalog import CATALOG, build_catalog, grade, load_catalog, load_reference, save_catalog
from match import KeywordMatcher
from planner import PlanRequest, eligible, plan_week, shopping_list, typical_week
from recipe_search import _usable_meals

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def small_catalog():
    reference = load_reference()
    meals = []
    for name in ("mealdb_curry.json", "mealdb_spaghetti.json"):
        meals += _usable_meals(json.loads((FIXTURES / name).read_text())["meals"])
    return build_catalog(meals, KeywordMatcher(reference["categories"]), reference)


def test_build_catalog_scores_every_recipe(small_catalog, tmp_path):
    catalog, lines = small_catalog
    assert len(catalog) == 12 and catalog["id"].is_unique
    assert set(lines["meal_id"]) == set(catalog["id"])
    bolognese = catalog.set_index("name").loc["Spaghetti Bolognese"]
    assert bolognese["grade"] == "E" and not bolognese["vegetarian"]
    assert bolognese["best_swap_from"] == "beef mince"
    assert 2 <= bolognese["servings"] <= 8 and bolognese["servings_estimated"]
    assert (catalog["kg_co2e_serving"] >= 0).all() and catalog["coverage"].between(0, 1).all()
    save_catalog(catalog, lines, tmp_path)
    loaded, loaded_lines = load_catalog(tmp_path)
    assert loaded["ingredients"].iloc[0] == catalog["ingredients"].map(json.loads).iloc[0]
    assert len(loaded_lines) == len(lines)


def test_grades():
    assert [grade(x) for x in (0.2, 0.5, 0.9, 1.5, 3.0, 9.0)] == ["A", "A", "B", "C", "D", "E"]


def recipes(rows):
    """A synthetic catalogue: (id, category, kg CO2e, €, protein g) per serving, all fully counted."""
    return pd.DataFrame([{
        "id": str(i), "name": f"Dish {i}", "category": category, "kg_co2e_serving": co2, "eur_serving": eur,
        "protein_g_serving": protein, "kcal_serving": 600.0, "coverage": 1.0, "weight_coverage": 1.0,
        "servings": 4, "vegetarian": category == "Vegetarian", "ingredients": [f"ingredient {i}"],
    } for i, (category, co2, eur, protein) in enumerate(rows)])


CATALOG_ROWS = [("Beef", 4.0, 3.0, 45), ("Chicken", 1.2, 2.0, 40), ("Chicken", 1.0, 2.2, 38), ("Chicken", 0.9, 2.5, 35),
                ("Vegetarian", 0.3, 1.0, 20), ("Vegetarian", 0.4, 1.5, 28), ("Vegetarian", 0.2, 0.8, 12),
                ("Seafood", 1.5, 4.0, 42), ("Pasta", 0.6, 1.2, 25), ("Dessert", 0.1, 0.5, 5)]


def test_plan_meets_every_limit():
    catalog = recipes(CATALOG_ROWS)
    request = PlanRequest(dinners=4, persons=2, budget_eur=14, max_kg_co2e=6, min_protein_g=30)
    result = plan_week(catalog, request)
    assert result.status == "ok" and len(result.meals) == 4
    assert result.totals["eur"] <= 14 and result.totals["kg_co2e"] <= 6
    assert result.meals["protein_g_serving"].mean() >= 30
    assert "Dessert" not in set(result.meals["category"])            # dinners only
    assert result.meals["category"].value_counts().max() <= 2        # variety
    # Same request, same plan.
    assert plan_week(catalog, request).meals["id"].tolist() == result.meals["id"].tolist()


def test_objectives():
    catalog = recipes(CATALOG_ROWS)
    cheapest = plan_week(catalog, PlanRequest(dinners=2, persons=1, objective="cost"))
    assert sorted(cheapest.meals["id"]) == ["4", "6"]
    most_protein = plan_week(catalog, PlanRequest(dinners=2, persons=1, objective="protein", max_per_category=1))
    assert set(most_protein.meals["id"]) == {"0", "7"}


def test_infeasible_plan_says_which_limit_to_change():
    catalog = recipes(CATALOG_ROWS)
    result = plan_week(catalog, PlanRequest(dinners=3, persons=1, budget_eur=3.0, min_protein_g=20))
    assert result.status == "infeasible" and result.meals.empty
    assert "budget" in result.limits and result.limits["budget"] > 3.0
    assert "raise the budget to at least €" in result.message


def test_filters():
    catalog = recipes(CATALOG_ROWS)
    vegetarian = eligible(catalog, PlanRequest(vegetarian=True))
    assert set(vegetarian["category"]) == {"Vegetarian"}
    assert "Dish 0" not in set(eligible(catalog, PlanRequest(exclude=("ingredient 0",)))["name"])
    uncertain = catalog.assign(weight_coverage=[0.5] + [1.0] * (len(catalog) - 1))
    assert "0" not in set(eligible(uncertain, PlanRequest())["id"])
    assert plan_week(catalog, PlanRequest(dinners=5, vegetarian=True)).status == "too_few"


def test_shopping_list_scales_to_persons():
    chosen = pd.DataFrame([{"id": "a", "servings": 4}, {"id": "b", "servings": 2}])
    lines = pd.DataFrame([
        {"meal_id": "a", "line": "400 g pasta", "name": "pasta", "food": "Dried pasta, raw", "grams": 400.0, "eur": 0.8, "kg_co2e": 0.8},
        {"meal_id": "b", "line": "100 g pasta", "name": "pasta", "food": "Dried pasta, raw", "grams": 100.0, "eur": 0.2, "kg_co2e": 0.2},
        {"meal_id": "b", "line": "salt, to taste", "name": "salt", "food": None, "grams": None, "eur": None, "kg_co2e": None},
        {"meal_id": "c", "line": "1 kg beef", "name": "beef", "food": "Beef", "grams": 1000.0, "eur": 14.0, "kg_co2e": 30.0},
    ])
    items = shopping_list(chosen, lines, persons=2).set_index("item")
    assert items.at["Dried pasta, raw", "grams"] == pytest.approx(400 * 2 / 4 + 100 * 2 / 2)
    assert items.at["Dried pasta, raw", "recipes"] == 2
    assert pd.isna(items.at["salt", "grams"]) and "Beef" not in items.index


def test_typical_week():
    typical = typical_week(recipes(CATALOG_ROWS), PlanRequest(dinners=5, persons=2))
    assert typical["kg_co2e"] > 0 and typical["eur"] > 0


@pytest.mark.skipif(not CATALOG.exists(), reason="data/index/catalog.csv not built")
def test_committed_catalog():
    catalog, lines = load_catalog()
    assert len(catalog) > 500 and catalog["id"].is_unique
    assert set(lines["meal_id"]) <= set(catalog["id"])
    assert catalog["coverage"].median() >= 0.8
    dinners = eligible(catalog, PlanRequest())
    assert len(dinners) > 200
    plan = plan_week(catalog, PlanRequest(dinners=5, persons=2, budget_eur=30, max_kg_co2e=10, min_protein_g=25))
    assert plan.status == "ok"
