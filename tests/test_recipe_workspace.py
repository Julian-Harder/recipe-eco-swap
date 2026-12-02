"""Recipe drafts keep editor identity and apply current swap rules to each row."""

import pytest
from match import KeywordMatcher
from recipe_workspace import (comparison, describe_row, new_recipe, parse_ingredient, recipe_options, replace_line,
                              shopping_rows)
from score import score_recipe


def test_duplicate_lines_can_be_swapped_independently(foods, categories, swaps):
    keyword = KeywordMatcher(categories)
    recipe = new_recipe("Two fillings", ["200 g beef mince", "200 g beef mince"], servings=4)
    for row, grams in zip(recipe["rows"], [200.0, 300.0]):
        row["grams"] = grams
    rows = [describe_row(row, [keyword.match_food("beef mince")], foods, categories, keyword, 1.0)
            for row in recipe["rows"]]
    _, total, options = recipe_options(rows, swaps, categories, foods)
    ids = {option["ingredient_id"] for option in options}
    assert ids == {row["id"] for row in rows}
    option = next(option for option in options if option["ingredient_id"] == rows[1]["id"])
    modified, applied = comparison(rows, {rows[1]["id"]: option["to_code"]}, options, foods)
    assert list(applied) == [rows[1]["id"]]
    assert modified[0] == rows[0] and modified[1]["grams"] == 300.0
    assert score_recipe(modified)[1] == pytest.approx(total - option["kg_co2e_saved"])
    assert not comparison(rows, {rows[0]["id"]: "unlisted"}, options, foods)[1]


def test_missing_weight_does_not_schedule_a_swap(foods, categories, swaps):
    keyword = KeywordMatcher(categories)
    recipe = new_recipe("No weight yet", ["beef mince", "1/0 cup milk"])
    rows = [describe_row(row, [], foods, categories, keyword, 1.0) for row in recipe["rows"]]
    assert parse_ingredient("1/0 cup milk")["grams"] is None
    assert [row["name"] for row in shopping_rows(rows)] == ["beef mince", "1/0 cup milk"]
    assert not recipe_options(rows, swaps, categories, foods)[2]


def test_line_edit_preserves_match_when_only_amount_changes():
    recipe = new_recipe("Pasta", ["200 g beef mince"], source={"provider": "TheMealDB"})
    row = recipe["rows"][0]
    row.update(food_code="6252", match_confirmed=True, grams=250.0, swap="20523")
    row_id = row["id"]
    replace_line(row, "300 g beef mince")
    assert row["grams"] is None and row["food_code"] == "6252"
    replace_line(row, "300 g spaghetti")
    assert row["id"] == row_id and row["food_code"] is None and not row["match_confirmed"]
    assert row["swap"] is None
    assert recipe["source"]["provider"] == "TheMealDB"
