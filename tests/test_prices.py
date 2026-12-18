"""Spanish prices per kg: every food has one, specific rules win, and panel prices come from the panel file."""
import re

import pandas as pd
import pytest

from prices import FALLBACK_EUR_PER_KG, RULES, cost, load_rules, price_table


@pytest.fixture(scope="module")
def prices(foods):
    return price_table(foods)


def test_every_food_has_a_positive_price_and_a_source(foods, prices):
    assert prices.index.equals(foods.index)
    assert (prices["eur_per_kg"] > 0).all()
    assert set(prices["price_source"]) <= {"mapa", "estimate"}
    # The official panel covers most foods; estimates are the exception.
    assert (prices["price_source"] == "mapa").mean() > 0.9


def test_rules_file_is_consistent(foods):
    rules = pd.read_csv(RULES, dtype=str, keep_default_na=False)
    assert set(rules["subgroup"]) - {""} <= set(foods["subgroup"])
    for rule in rules.itertuples():
        re.compile(rule.pattern)
        assert (rule.source == "mapa") == bool(rule.mapa_product), rule.item
        assert float(rule.eur_per_kg) > 0
    # The last rule catches everything, at the panel's average for all food.
    assert rules.iloc[-1][["subgroup", "pattern"]].tolist() == ["", ""]
    assert float(rules.iloc[-1]["eur_per_kg"]) == FALLBACK_EUR_PER_KG


@pytest.mark.parametrize("code, item", [
    ("36017", "chicken breast"),       # Chicken, breast, without skin, raw
    ("6254", "minced beef"),           # Beef, minced steak, 15% fat
    ("9810", "dried pasta"),
    ("20504", "lentils"),
    ("17270", "extra virgin olive oil"),
    ("20904", "tofu and tempeh"),
    ("11000", "garlic"),                # in the herbs sub-group, but priced as garlic
    ("20068", "tomato paste"),          # not as fresh tomatoes
])
def test_specific_rules_win_over_group_averages(prices, code, item):
    assert prices.at[code, "price_item"] == item


def test_beef_costs_more_than_chicken_and_lentils(prices):
    assert prices.at["6254", "eur_per_kg"] > prices.at["36017", "eur_per_kg"] > prices.at["20504", "eur_per_kg"]


def test_cost(prices):
    assert cost(500, "9810", prices) == pytest.approx(0.5 * prices.at["9810", "eur_per_kg"])
    assert cost(None, "9810", prices) is None and cost(100, None, prices) is None and cost(100, "x", prices) is None


def test_build_prices_copies_the_national_column(tmp_path):
    pytest.importorskip("openpyxl")
    from build_prices import lookup, panel_prices, update

    sheet = pd.DataFrame([["CONSUMO EN HOGARES", None, None], [None, "T.ESPAÑA", "CATALUÑA"],
                          ["PIMIENTOS", 2.5, 2.9], ["ARROZ", 1.6, 1.7], ["PIMIENTOS", 5.1, 5.4]])
    panel = tmp_path / "panel.xlsx"
    sheet.to_excel(panel, sheet_name="PRECIO", header=False, index=False)
    found = panel_prices(panel)
    assert lookup(found, "PIMIENTOS", 2) == 5.1 and lookup(found, "ARROZ", 1) == 1.6
    with pytest.raises(KeyError):
        lookup(found, "PIMIENTOS", 3)

    rules = tmp_path / "rules.csv"
    rules.write_text("item,subgroup,pattern,eur_per_kg,source,mapa_product,mapa_occurrence,note\n"
                     "canned peppers,,,1.0,mapa,PIMIENTOS,2,\nquinoa,,,7.0,estimate,,,\n", encoding="utf-8")
    assert update(rules, panel) == 1
    updated = load_rules(rules)
    assert updated["eur_per_kg"].tolist() == [5.1, 7.0]
