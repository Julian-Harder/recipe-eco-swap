"""Find a recipe by dish name in TheMealDB (free, no key) and turn it into recipe lines for the pipeline.

    meals = search_dishes("red thai curry")   # Thai Green Curry, Thai prawn curry, ... best match first
    lines = recipe_lines(meals[0])            # ["225g new potatoes", "100g green beans", ...]

The rest of the app works on recipe text, so a found recipe goes into the recipe box like a pasted one and the
user can edit it before anything is scored. TheMealDB (https://www.themealdb.com) is a crowd-sourced database
of a few hundred recipes, searched by name with the public test key "1". Its name search matches the exact
phrase only, so when the whole query finds nothing, each word is searched and the results are ranked by how
many words of the query their name contains ("red thai curry" -> Thai curries).

Responses are cached as JSON in data/processed/mealdb_cache/ (not in git), like off_api.py.
"""
import json
import re
from pathlib import Path

import requests

from parse import UNIT_ALIASES

CACHE = Path(__file__).resolve().parents[1] / "data" / "processed" / "mealdb_cache"
SEARCH_URL = "https://www.themealdb.com/api/json/v1/1/search.php"
HEADERS = {"User-Agent": "PAIBS-RecipeEcoSwap/0.1 (student project)"}
MAX_RESULTS = 10

# Words that do not help find a dish ("recipe for an easy chicken curry").
STOPWORDS = {"a", "an", "the", "and", "with", "of", "in", "for", "recipe", "recipes", "easy", "quick",
             "simple", "best", "homemade", "style", "my", "how", "to", "make"}
# Measures that are not an amount: the ingredient is kept and the app asks for the grams.
TO_TASTE = re.compile(r"\b(?:to taste|season(?:ing)?|as needed|as required|optional)\b", re.I)
TO_SERVE = re.compile(r"\b(?:to serve|to garnish|garnish|for garnish|for serving|topping)\b", re.I)
UNICODE_FRACTIONS = {"½": 0.5, "⅓": 1 / 3, "⅔": 2 / 3, "¼": 0.25, "¾": 0.75}
# A number: "2", "2.5", "1/2", "1 1/4".
NUM = r"\d+(?:[.,]\d+)?(?:\s+\d+/\d+|/\d+)?"
RANGE = re.compile(rf"^({NUM})\s*(?:-|–|to)\s*({NUM})")  # "2-3 tbsp", "1-2tbsp"
AMOUNT = re.compile(rf"^(?P<num>{NUM})\s*(?P<unit>[a-z]+\.?)?\s*(?P<rest>.*)$")
WORD_MEASURES = {"dash": "pinch", "sprinkle": "pinch", "sprinkling": "pinch"}


def _cached_get(term: str, get=None) -> dict:
    """GET search.php?s=term, cached per term. `get` replaces requests.get in tests."""
    key = re.sub(r"[^a-z0-9]+", "_", term.lower()).strip("_") or "_"
    path = CACHE / f"{key}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    resp = (get or requests.get)(SEARCH_URL, params={"s": term}, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    data = resp.json()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def query_words(query: str, longest_first: bool = True) -> list[str]:
    """The words worth searching for; longest first by default (the most specific word is tried first)."""
    found = list(dict.fromkeys(w for w in re.findall(r"[a-zà-ÿ]+", query.lower())
                               if w not in STOPWORDS and len(w) >= 3))
    return sorted(found, key=len, reverse=True) if longest_first else found


def flatten(meal: dict) -> dict:
    """Keep what the app shows; pair strIngredient1..20 with strMeasure1..20."""
    ingredients = []
    for i in range(1, 21):
        name = (meal.get(f"strIngredient{i}") or "").strip()
        if name:
            ingredients.append((name, (meal.get(f"strMeasure{i}") or "").strip()))
    return {
        "id": meal.get("idMeal"),
        "name": (meal.get("strMeal") or "").strip(),
        "area": meal.get("strArea") or "",
        "category": meal.get("strCategory") or "",
        "thumbnail": meal.get("strMealThumb"),
        "source": meal.get("strSource") or None,
        "url": f"https://www.themealdb.com/meal/{meal.get('idMeal')}" if meal.get("idMeal") else None,
        "ingredients": ingredients,
    }


def rank(meals: list[dict], query: str) -> list[dict]:
    """Most query words in the name first; then the whole phrase; then shorter names (closer to the dish)."""
    words = query_words(query, longest_first=False)
    phrase = " ".join(words)  # in the order typed: "thai curry"

    def key(meal):
        name = meal["name"].lower()
        hits = sum(1 for w in words if re.search(rf"\b{re.escape(w)}", name))
        return (-hits, phrase not in name, len(name))

    return sorted(meals, key=key)


def search_dishes(query: str, get=None, limit: int = MAX_RESULTS) -> list[dict]:
    """Recipes for a dish name, best match first. Raises on network errors (the app shows them)."""
    query = query.strip()
    if not query:
        return []
    found = {}
    terms = [query] + [w for w in query_words(query) if w != query.lower()]
    for i, term in enumerate(terms):
        for meal in _cached_get(term, get).get("meals") or []:
            m = flatten(meal)
            found.setdefault(m["id"], m)
        if i == 0 and found:  # the whole query matched a name: no need for the word-by-word search
            break
    return rank(list(found.values()), query)[:limit]


def _number(text: str) -> float:
    text = text.replace(",", ".").strip()
    if " " in text:
        whole, frac = text.split()
        return float(whole) + _number(frac)
    if "/" in text:
        num, den = text.split("/")
        return float(num) / float(den)
    return float(text)


def to_line(ingredient: str, measure: str) -> str:
    """One TheMealDB ingredient + measure -> a recipe line parse.py understands.

    The amount and unit go first, the rest of the measure after a comma, which parse.py drops from the name
    (descriptive words also lower match scores, see LOG.md):
      "Chicken", "450g boneless"      -> "450 g chicken, boneless"
      "Garlic", "4 Cloves Chopped"    -> "4 cloves garlic, chopped"
      "Fish Sauce", "2-3 tbsp"        -> "2.5 tbsp fish sauce"     (a range becomes its middle)
      "Salt", "To taste"              -> "salt, to taste"          (no amount: the app asks)
      "Rice", "Boiled"                -> "boiled rice"             (no amount: the app asks)
    """
    ingredient = re.sub(r"\s+", " ", ingredient).strip().lower()
    measure = re.sub(r"\s+", " ", measure).strip().lower()
    if not measure:
        return ingredient
    if TO_TASTE.search(measure):
        return f"{ingredient}, to taste"
    if TO_SERVE.search(measure):
        return f"{ingredient}, to serve"
    for sym, val in UNICODE_FRACTIONS.items():
        measure = measure.replace(sym, f" {val:g}").strip()
    rng = RANGE.match(measure)
    if rng:
        mid = (_number(rng.group(1)) + _number(rng.group(2))) / 2
        measure = f"{mid:g} {measure[rng.end():].strip()}".strip()
    m = AMOUNT.match(measure)
    if not m:  # a word only: "boiled", "pinch", "handfull", "juice of 1"
        return f"{WORD_MEASURES.get(measure, measure)} {ingredient}"
    unit, rest = m.group("unit"), m.group("rest").strip()
    if unit and unit.rstrip(".") not in UNIT_ALIASES:  # "2 chopped": not a unit, a description
        rest, unit = f"{unit} {rest}".strip(), None
    amount = m.group("num") + (f" {unit.rstrip('.')}" if unit else "")
    return f"{amount} {ingredient}" + (f", {rest}" if rest else "")


def recipe_lines(meal: dict) -> list[str]:
    return [to_line(name, measure) for name, measure in meal["ingredients"]]


if __name__ == "__main__":
    import sys

    for meal in search_dishes(" ".join(sys.argv[1:]) or "red thai curry")[:3]:
        print(f"{meal['name']} ({meal['area']}, {meal['url']})")
        for line in recipe_lines(meal):
            print("   ", line)
