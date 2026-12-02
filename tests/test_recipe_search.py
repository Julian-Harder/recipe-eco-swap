"""Dish search (src/recipe_search.py) without the network: TheMealDB answers come from a stored copy.

tests/fixtures/mealdb_curry.json is a trimmed copy of TheMealDB's answer to search.php?s=curry (8 meals).
"""
import json
from pathlib import Path

import pytest

import recipe_search
from parse import parse_line
from recipe_search import flatten, query_words, rank, recipe_lines, search_dishes, to_line

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "mealdb_curry.json").read_text(encoding="utf-8"))


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


@pytest.fixture
def fake_get(tmp_path, monkeypatch):
    """TheMealDB stand-in: a name search returns the fixture meals whose name contains the term."""
    monkeypatch.setattr(recipe_search, "CACHE", tmp_path / "mealdb_cache")
    calls = []

    def get(url, params=None, **kwargs):
        term = params["s"].lower()
        calls.append(term)
        meals = [m for m in FIXTURE["meals"] if term in m["strMeal"].lower()]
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
    ("Coconut cream", "400ml can", "400 ml coconut cream, can", 400),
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
