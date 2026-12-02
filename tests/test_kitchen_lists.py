import json

import pytest

from kitchen_lists import (
    COOKBOOK_FORMAT, MAX_COOKBOOK_BYTES, build_shopping_list, export_cookbook, export_shopping_list,
    import_cookbook, recipe_key, validate_recipe,
)


@pytest.fixture
def draft():
    return {
        "title": "Julian’s spaghetti",
        "servings": 4,
        "source": {
            "provider": "TheMealDB", "id": "52771", "url": "https://www.themealdb.com/meal/52771",
            "original_url": "https://example.com/recipe", "area": "Italian",
        },
        "rows": [
            {"id": "a", "line": "400 g minced beef", "grams": 350., "food_code": "6252",
             "match_confirmed": True, "swap": "18152_1"},
            {"id": "b", "line": "2 cups spinach", "grams": None, "food_code": None,
             "match_confirmed": False, "swap": None},
            {"id": "c", "line": "bay leaf", "grams": 0., "food_code": None,
             "match_confirmed": True, "swap": None},
        ],
    }


def test_list_scales_declared_units_and_edited_grams():
    rows = [
        {"id": "garlic", "name": "garlic", "quantity": 3, "unit": "clove", "grams": 15},
        {"id": "can", "name": "canned tomatoes", "quantity": 1, "unit": "can", "grams": 400, "subgroup": "légumes"},
        {"id": "topping", "name": "parmesan", "quantity": None, "unit": None, "grams": 70, "subgroup": "fromages"},
        {"id": "herb", "name": "basil", "quantity": None, "unit": None, "grams": None},
        {"id": "excluded", "name": "pepper", "quantity": 1, "unit": "pinch", "grams": .5, "bypassed": True},
    ]
    items = build_shopping_list(rows, 4, 8)
    assert [(item.name, item.aisle, item.measure) for item in items] == [
        ("garlic", "Produce", "6 cloves"),
        ("basil", "Produce", "Amount to check"),
        ("parmesan", "Dairy", "140 g"),
        ("canned tomatoes", "Pantry", "2 cans"),
    ]


def test_swapped_ingredient_gets_new_checklist_identity_and_export_records_status():
    base = [{"id": "protein", "name": "beef mince", "quantity": 400, "unit": "g", "grams": 400}]
    updated = [{**base[0], "name": "lentils", "quantity": None, "unit": None}]
    original, = build_shopping_list(base, 4, 2)
    resized, = build_shopping_list(base, 4, 6)
    modified, = build_shopping_list(updated, 4, 2)
    assert original.key == resized.key != modified.key
    assert modified.measure == "200 g"
    text = export_shopping_list([modified], {modified.key: "At home"}, "Recipe with swaps", 2)
    assert "Recipe with swaps · 2 servings" in text
    assert "[x] lentils — 200 g (At home)" in text


def test_list_keeps_unmatched_ingredients_with_known_measures_and_unknown_servings():
    rows = [{"id": "a", "name": "olive oil", "quantity": 2, "unit": "tbsp", "grams": None}]
    item, = build_shopping_list(rows, None, None)
    assert item.measure == "2 tbsp"


def test_round_trip_preserves_favorites_source_edits_and_swaps(draft):
    key = recipe_key(draft)
    entries = {key: {"recipe": draft, "favorite": True}}
    exported = export_cookbook(entries)
    imported = import_cookbook(exported)
    assert imported == entries
    draft["rows"][0]["grams"] = 900
    assert imported[key]["recipe"]["rows"][0]["grams"] == 350.


def test_recipe_key_deduplicates_an_equivalent_reimport(draft):
    original = recipe_key(draft)
    draft["rows"][0]["id"] = "fresh-row-id"
    assert recipe_key(draft) == original
    draft["rows"][0]["swap"] = "35700"
    assert recipe_key(draft) != original


def test_untrusted_backup_ignores_calculated_values_and_unsafe_source_links(draft):
    draft["calculated_total"] = 0.1
    draft["rows"][0]["co2_kg_per_kg"] = 0.01
    draft["source"]["evil"] = "unexpected field"
    draft["source"]["url"] = "javascript:alert(1)"
    draft["source"]["image_url"] = "https://name:password@example.com/example.png"
    restored = validate_recipe(draft)
    assert restored["source"] == {
        "provider": "TheMealDB", "id": "52771", "original_url": "https://example.com/recipe", "area": "Italian",
    }
    assert "calculated_total" not in restored
    assert "co2_kg_per_kg" not in restored["rows"][0]


@pytest.mark.parametrize("adjustment", [
    {"grams": -1}, {"grams": float("inf")}, {"grams": float("nan")}, {"grams": True},
    {"line": "two\ningredients"}, {"line": "x" * 281}, {"food_code": ["6252"]},
    {"match_confirmed": 1}, {"swap": "javascript:example"}, {"id": "b"},
])
def test_recipe_validation_rejects_malformed_rows(draft, adjustment):
    draft["rows"][0].update(adjustment)
    with pytest.raises(ValueError):
        validate_recipe(draft)


@pytest.mark.parametrize("data", [
    b"not-json", b"[]", b'{"version":42}', b'{"format":"ecoswap-cookbook","version":true,"recipes":[]}',
])
def test_cookbook_import_rejects_invalid_files(data):
    with pytest.raises(ValueError):
        import_cookbook(data)


def test_import_rejects_over_large_or_invalid_saves(draft):
    with pytest.raises(ValueError, match="under"):
        import_cookbook(b" " * (MAX_COOKBOOK_BYTES + 1))
    payload = {
        "format": COOKBOOK_FORMAT, "version": 1,
        "recipes": [{"recipe": draft, "favorite": True}, {"recipe": {}, "favorite": False}],
    }
    with pytest.raises(ValueError, match="title"):
        import_cookbook(json.dumps(payload).encode())
