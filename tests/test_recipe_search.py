"""Dish search (src/recipe_search.py) without the network: TheMealDB answers come from a stored copy.

The curry and spaghetti fixtures preserve ingredients and measures from TheMealDB's name searches.
"""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import requests

import recipe_search
from parse import parse_line
from recipe_search import (RecipeServiceError, discover_dishes, flatten, query_words, rank, recipe_lines,
                           search_dishes, to_line)

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "mealdb_curry.json").read_text(encoding="utf-8"))
SPAGHETTI = json.loads((Path(__file__).parent / "fixtures" / "mealdb_spaghetti.json").read_text(encoding="utf-8"))
CARBONADA = {"idMeal": "53141", "strMeal": "Carbonada Criolla", "strIngredient1": "Beef", "strMeasure1": "500g"}


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


@pytest.fixture
def fake_get(tmp_path, monkeypatch):
    """Implement both TheMealDB search modes over the recorded meals."""
    monkeypatch.setattr(recipe_search, "CACHE", tmp_path / "mealdb_cache")
    calls = []

    def get(url, params=None, **kwargs):
        query_type, term = next(iter(params.items()))
        candidates = FIXTURE["meals"] + SPAGHETTI["meals"] + [CARBONADA]
        if query_type == "s":
            calls.append(term)
            meals = [m for m in candidates if term in m["strMeal"].casefold()]
        else:
            calls.append(f"first-letter:{term}")
            meals = [m for m in candidates if m["strMeal"].casefold().startswith(term)]
        return FakeResponse({"meals": meals or None})  # TheMealDB answers {"meals": null} when nothing matches
    get.calls = calls
    return get


def meal(name):
    return flatten(next(m for m in FIXTURE["meals"] if m["strMeal"] == name))


# (ingredient, measure, expected line, expected grams after parse_line; None = the app asks)
LINES = [
    ("Chicken", "450g boneless", "450 g chicken, boneless", 450),
    ("Potatoes", "225g new", "225 g potatoes, new", 225),
    ("coconut milk", "400ml", "400 ml coconut milk", 400),
    ("Garlic", "4 Cloves Chopped", "4 cloves garlic, chopped", 20),
    ("Onion", "1 chopped", "1 onion, chopped", 150),
    ("Sirloin Steak tips", "2 Lbs", "2 lbs sirloin steak tips", 908),
    ("Fish Sauce", "2-3 tbsp", "2.5 tbsp fish sauce", 37.5),
    ("Panang Curry Paste", "1-2tbsp", "1.5 tbsp panang curry paste", 22.5),
    ("Curry Powder", "2 1/2 Tbs", "2 1/2 tbs curry powder", 37.5),
    ("Rice", "1½ cups", "1 1/2 cups rice", 360),
    ("Salt", "½ tsp", "1/2 tsp salt", 2.5),
    ("Stock", "1/0 cups", "stock, 1/0 cups", None),
    ("Coconut cream", "400ml can", "400 ml coconut cream, can", 400),
    ("Tomatoes", "400g can", "400 g canned tomatoes", 400),
    ("Canned Tomatoes", "14 oz tin", "14 oz canned tomatoes", 392),
    ("Thyme", "3 sprigs", "3 sprigs thyme", 3),
    ("basil", "handfull", "handfull basil", 30),
    ("Salt", "Dash", "pinch salt", 0.5),
    ("Salt", "To taste", "salt, to taste", None),
    ("Jasmine Rice", "to serve", "jasmine rice, to serve", None),
    ("chilli", "1 red deseeded and finely sliced, to serve", "chilli, to serve", None),
    ("Cilantro", "Garnish", "cilantro, to serve", None),
    ("Rice", "Boiled", "boiled rice", None),
    ("Lime", "Juice of 1", "juice of 1 lime", None),
    ("Water", "", "water", None),
]


@pytest.mark.parametrize("ingredient,measure,line,grams", LINES)
def test_to_line_gives_lines_the_parser_reads(ingredient, measure, line, grams):
    assert to_line(ingredient, measure) == line
    parsed = parse_line(line)
    assert parsed["grams"] == (pytest.approx(grams) if grams is not None else None)


def test_flatten_pairs_ingredients_with_measures():
    m = meal("Thai Green Curry")
    assert m["name"] == "Thai Green Curry" and m["area"] == "Thai"
    assert len(m["ingredients"]) == 12
    assert m["ingredients"][0] == ("Potatoes", "225g new")
    assert m["url"] == "https://www.themealdb.com/meal/52814"


def test_recipe_lines_of_a_real_recipe_all_parse():
    lines = recipe_lines(meal("Thai Green Curry"))
    assert lines[:3] == ["225 g potatoes, new", "100 g green beans", "1 tbsp sunflower oil"]
    parsed = [parse_line(line) for line in lines]
    assert all(p["name"] for p in parsed)
    weighed = [p["grams"] for p in parsed if p["grams"] is not None]
    # 11 of 12 lines get an amount (only "boiled rice" asks); chicken 450 g, coconut milk 400 ml, potatoes 225 g…
    assert len(weighed) == 11 and sum(weighed) == pytest.approx(1400)


def test_query_words_drop_filler_and_short_words():
    assert query_words("An easy recipe for red Thai curry") == ["curry", "thai", "red"]


def test_whole_query_found_needs_one_request(fake_get):
    found = search_dishes("thai green curry", get=fake_get)
    assert [m["name"] for m in found] == ["Thai Green Curry"]
    assert fake_get.calls == ["thai green curry"]


def test_no_exact_name_falls_back_to_words_ranked_by_overlap(fake_get):
    found = search_dishes("red thai curry", get=fake_get)
    assert fake_get.calls == ["red thai curry", "curry", "thai", "red"]
    names = [m["name"] for m in found]
    assert len(names) == len(set(names))  # a meal found by several words is listed once
    # Meals whose name holds two of the three words come before those with one
    two_words = {"Thai Green Curry", "Thai prawn curry", "Thai pork & peanut curry", "Red curry chicken kebabs"}
    assert set(names[:4]) == two_words
    assert "Jamaican Curry Chicken Recipe" in names[4:]


def test_rank_prefers_the_whole_phrase_then_short_names():
    meals = [{"name": "Thai pork & peanut curry"}, {"name": "Thai curry noodle soup"}, {"name": "Thai prawn curry"}]
    assert [m["name"] for m in rank(meals, "thai curry")] == [
        "Thai curry noodle soup", "Thai prawn curry", "Thai pork & peanut curry"]


def test_nothing_found_returns_an_empty_list(fake_get):
    assert search_dishes("xyzzy plugh", get=fake_get) == []
    assert search_dishes("   ", get=fake_get) == []
    assert fake_get.calls == ["xyzzy plugh", "xyzzy", "plugh", "first-letter:x", "first-letter:p"]


def test_answers_are_cached(fake_get):
    search_dishes("thai green curry", get=fake_get)
    search_dishes("thai green curry", get=fake_get)
    assert fake_get.calls == ["thai green curry"]


def test_network_errors_reach_the_caller(tmp_path, monkeypatch):
    monkeypatch.setattr(recipe_search, "CACHE", tmp_path / "mealdb_cache")

    def offline(*args, **kwargs):
        raise ConnectionError("no network")
    with pytest.raises(ConnectionError):  # the app catches it and shows a message
        search_dishes("lasagne", get=offline)


def test_typo_search_expands_to_recipes_whose_titles_start_with_other_letters(fake_get):
    results = discover_dishes("spegetthi", get=fake_get)
    assert results.corrected_query == "spaghetti"
    assert not results.broadened
    assert fake_get.calls == ["spegetthi", "first-letter:s", "spaghetti"]
    assert {m["name"] for m in results.meals} == {m["strMeal"] for m in SPAGHETTI["meals"]}
    bolognese = next(m for m in results.meals if m["name"] == "Spaghetti Bolognese")
    assert [parse_line(line)["grams"] for line in recipe_lines(bolognese)[:3]] == [300, 15, 5]


def test_mixed_typo_prefers_a_title_containing_both_terms(fake_get):
    results = discover_dishes("spegetthi carbonara", get=fake_get)
    assert results.corrected_query == "spaghetti carbonara"
    assert not results.broadened
    assert [meal["name"] for meal in results.meals] == ["Spaghetti alla Carbonara"]
    assert "first-letter:s" not in fake_get.calls


@pytest.mark.parametrize("query,correction", [
    ("carbonara sphaghetti", "carbonara spaghetti"),
    ("carbonara spaghetti", None),
    ("carbonara alla spaghetti", None),
])
def test_carbonara_search_handles_reverse_order_and_an_optional_word(query, correction, fake_get):
    result = discover_dishes(query, get=fake_get)
    assert [meal["name"] for meal in result.meals] == ["Spaghetti alla Carbonara"]
    assert result.corrected_query == correction and not result.broadened
    assert len(fake_get.calls) <= 4
    if correction:
        assert correction not in fake_get.calls  # The anchored result already has both words.


def test_optional_provider_failure_keeps_complete_dish_result(fake_get):
    def get(url, params, **kwargs):
        if params == {"s": "sphaghetti"}:
            raise requests.Timeout()
        return fake_get(url, params=params, **kwargs)

    result = discover_dishes("carbonara sphaghetti", get=get)
    assert result.corrected_query == "carbonara spaghetti"
    assert [meal["name"] for meal in result.meals] == ["Spaghetti alla Carbonara"]


@pytest.mark.parametrize("query", ["carbonary", "carbonary reciepy"])
def test_tail_typo_prefers_stronger_interior_match_across_titles(query, fake_get):
    result = discover_dishes(query, get=fake_get)
    assert result.corrected_query == "carbonara" and not result.broadened
    assert [meal["name"] for meal in result.meals] == ["Spaghetti alla Carbonara"]
    assert "first-letter:c" in fake_get.calls and "carbona" in fake_get.calls


def test_occurring_word_without_full_phrase_is_broadened(fake_get):
    results = discover_dishes("red thai curry", get=fake_get)
    assert results.meals
    assert results.broadened
    assert results.corrected_query is None


def test_corrupt_cache_is_recovered(fake_get):
    search_dishes("spaghetti", get=fake_get)
    path, = list(recipe_search.CACHE.glob("*.json"))
    path.write_text("{", encoding="utf-8")
    assert len(search_dishes("spaghetti", get=fake_get)) == 4
    assert fake_get.calls == ["spaghetti", "spaghetti"]
    assert json.loads(path.read_text(encoding="utf-8"))["meals"]


def test_concurrent_searches_leave_one_readable_cache_entry(fake_get):
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: search_dishes("spaghetti", get=fake_get), range(6)))
    assert all(len(meals) == 4 for meals in results)
    path, = list(recipe_search.CACHE.iterdir())
    assert len(json.loads(path.read_text(encoding="utf-8"))["meals"]) == 4


def test_failed_response_does_not_expose_configured_api_key(monkeypatch, tmp_path):
    monkeypatch.setattr(recipe_search, "CACHE", tmp_path)
    monkeypatch.setenv("MEALDB_API_KEY", "supporter-example")

    def unavailable(url, **kwargs):
        assert "/supporter-example/search.php" in url
        assert kwargs["allow_redirects"] is False
        raise requests.HTTPError(f"Failed request: {url}")

    with pytest.raises(RecipeServiceError, match="Could not reach TheMealDB") as exc:
        discover_dishes("spaghetti", get=unavailable)
    assert "supporter-example" not in str(exc.value)
    assert exc.value.__suppress_context__
    assert not list(tmp_path.iterdir())


def test_only_confirmed_provider_images_are_displayable():
    raw = {
        "idMeal": "123",
        "strMealThumb": "https://www.themealdb.com/images/media/meals/example.jpg",
        "strImageSource": "https://example.test/photographer",
        "strSource": "javascript:alert(1)",
    }
    assert flatten(raw)["image_url"] is None
    raw["strCreativeCommonsConfirmed"] = "Yes"
    result = flatten(raw)
    assert result["image_url"] == raw["strMealThumb"]
    assert result["image_source"] == raw["strImageSource"]
    assert result["source"] is None
    assert result["servings"] is None and result["cook_minutes"] is None
    raw["strMealThumb"] = "https://other.example.test/recipe.jpg"
    assert flatten(raw)["image_url"] is None
