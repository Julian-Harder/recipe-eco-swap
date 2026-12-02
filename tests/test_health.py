"""Health section (src/health.py): nutrition maths, traffic lights, healthier swaps, and the nutrients table."""
import pandas as pd
import pytest

from build_nutrients import number
from health import (LIMIT, MIN_SAVED_PER_SERVING, NUTRIENTS, annotate_swaps, describe_change, healthier_swaps,
                    load_nutrients, recipe_nutrition, traffic_lights)
from match import KeywordMatcher
from pipeline import SAMPLE_RECIPE, run


@pytest.fixture(scope="module")
def nutrients():
    return load_nutrients()


def counted_lines(recipe, foods, categories, swaps):
    scored, _, suggestions = run(recipe, KeywordMatcher(categories), foods=foods, categories=categories, swaps=swaps)
    return scored.dropna(subset=["kg_co2e"]), suggestions


# --- the nutrients table ---------------------------------------------------------------------------------

def test_nutrients_table_covers_the_index(foods, nutrients):
    assert set(nutrients.index) == set(foods.index)
    for col in LIMIT:
        assert nutrients[col].notna().mean() > 0.9, col


def test_nutrients_agree_with_the_calories_in_foods_csv(foods, nutrients):
    both = foods[["kcal_100g"]].join(nutrients["kcal"]).dropna()
    assert len(both) > 1500
    assert ((both["kcal_100g"] - both["kcal"]).abs() < 0.5).all()


def test_nutrient_values_are_plausible(nutrients):
    grams = nutrients.drop(columns="kcal")
    assert (grams.fillna(0) >= 0).all().all() and (grams.fillna(0) <= 100).all().all()
    assert nutrients["kcal"].max() <= 900
    beef = nutrients.loc["6252"]  # Beef, minced steak, 10% fat, raw
    assert beef["protein_g"] == pytest.approx(20.0) and beef["satfat_g"] == pytest.approx(3.93)


@pytest.mark.parametrize("raw,value", [("12,3", 12.3), ("< 0,5", 0.5), ("traces", 0.0), ("-", None), (None, None)])
def test_ciqual_numbers(raw, value):
    assert number(raw) == (pytest.approx(value) if value is not None else None)


# --- nutrition maths ---------------------------------------------------------------------------------------

def tiny():
    nutrients = pd.DataFrame({"code": ["a", "b"], "kcal": [200, 100], "fat_g": [10, 0], "satfat_g": [4, 0],
                              "sugars_g": [0, 10], "salt_g": [1, None], "fibre_g": [0, 2],
                              "protein_g": [20, 1]}).set_index("code")
    counted = pd.DataFrame({"line": ["200g a", "100g b", "salt"], "food_code": ["a", "b", "a"],
                            "grams": [200.0, 100.0, None]})
    return counted, nutrients


def test_recipe_nutrition_totals_per_serving_and_per_100g():
    counted, nutrients = tiny()
    n = recipe_nutrition(counted, nutrients, servings=2)
    assert n["grams"] == 300 and n["serving_grams"] == 150
    assert n["total"]["kcal"] == pytest.approx(500)  # 2 x 200 + 1 x 100
    assert n["per_serving"]["satfat_g"] == pytest.approx(4)  # 8 g / 2
    assert n["per_100g"]["sugars_g"] == pytest.approx(10 / 3)
    assert n["ri_pct"]["salt_g"] == pytest.approx(1 / 6 * 100)  # 1 g per serving of 6 g
    assert n["missing"]["salt_g"] == ["100g b"]  # no salt value for b: listed, not guessed
    assert set(n["total"]) == set(NUTRIENTS)


def test_lines_without_grams_are_not_counted():
    counted, nutrients = tiny()
    assert recipe_nutrition(counted, nutrients)["grams"] == 300  # "salt" has no grams


def lights_for(per_100g, serving_grams=100, per_serving=None):
    return traffic_lights({"per_100g": per_100g, "serving_grams": serving_grams,
                           "per_serving": per_serving or per_100g})


def test_traffic_light_thresholds_per_100g():
    lights = lights_for({"fat_g": 3.0, "satfat_g": 5.0, "sugars_g": 22.6, "salt_g": 0.31})
    assert lights == {"fat_g": "low", "satfat_g": "medium", "sugars_g": "high", "salt_g": "medium"}


def test_a_big_serving_is_high_above_30_percent_of_the_reference_intake():
    per_100g = {"fat_g": 1, "satfat_g": 1, "sugars_g": 1, "salt_g": 0.5}
    per_serving = {"fat_g": 5, "satfat_g": 5, "sugars_g": 5, "salt_g": 2.0}  # salt 2.0 g > 1.8 g
    assert lights_for(per_100g, 400, per_serving)["salt_g"] == "high"
    assert lights_for(per_100g, 90, per_serving)["salt_g"] == "medium"  # rule only for servings over 100 g


# --- swaps -------------------------------------------------------------------------------------------------

def test_bolognese_gets_leaner_mince(foods, categories, swaps, nutrients):
    counted, _ = counted_lines(SAMPLE_RECIPE, foods, categories, swaps)
    lights = traffic_lights(recipe_nutrition(counted, nutrients, 4))
    assert lights["satfat_g"] == "high"
    found = healthier_swaps(counted, foods, nutrients, servings=4, lights=lights)
    beef = [s for s in found if s["line"] == "400g minced beef"]
    assert beef and beef[0]["to"] == "Beef, minced steak, 5% fat, raw"
    assert -beef[0]["per_serving_change"]["satfat_g"] >= MIN_SAVED_PER_SERVING["satfat_g"]


def test_healthier_swaps_stay_in_the_food_group_and_skip_sweeteners(foods, categories, swaps, nutrients):
    recipe = "200g sugar\n200g butter\n200g flour\n4 eggs\n200g dark chocolate\n8 slices bread\n200g cheddar"
    counted, _ = counted_lines(recipe, foods, categories, swaps)
    found = healthier_swaps(counted, foods, nutrients, servings=4)
    assert found
    for s in found:
        assert foods.at[s["from_code"], "subgroup"] == foods.at[s["to_code"], "subgroup"]
        assert "sweeten" not in s["to"].lower()
        assert "bread" not in s["line"]  # breads are not swapped (the group mixes very different breads)


def test_no_swap_when_everything_is_low(foods, categories, swaps, nutrients):
    counted, _ = counted_lines("300g chicken breast\n200g rice\n200g broccoli", foods, categories, swaps)
    lights = traffic_lights(recipe_nutrition(counted, nutrients, 2))
    assert all(lights[n] == "low" for n in LIMIT)
    assert healthier_swaps(counted, foods, nutrients, servings=2, lights=lights) == []


def test_co2_swaps_say_when_they_are_also_healthier(foods, categories, swaps, nutrients):
    counted, suggestions = counted_lines(SAMPLE_RECIPE, foods, categories, swaps)
    annotate_swaps(suggestions, counted, nutrients, servings=4)
    lentils = next(s for s in suggestions if s["to"] == "lentils")
    assert lentils["also_healthier"]  # saturated fat −3.8 g; +1.2 g of sugars is too small to count
    counted, suggestions = counted_lines("300g chicken breast\n200g rice", foods, categories, swaps)
    annotate_swaps(suggestions, counted, nutrients, servings=2)
    chickpeas = next(s for s in suggestions if s["to"] == "chickpeas")
    assert not chickpeas["also_healthier"]  # chicken breast is already lean


def test_describe_change():
    text = describe_change({"satfat_g": -2.34, "salt_g": 0.12, "sugars_g": 0.01})
    assert text == "saturated fat −2.3 g, salt +0.1 g per serving"
    assert describe_change({"satfat_g": None}) == "no real change per serving"
