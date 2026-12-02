"""Find recipes in TheMealDB and turn their measurements into recipe lines.

We search by phrase, then by individual words. For likely typos, a bounded search
over TheMealDB titles provides candidate spellings. The resulting meals all come
from the provider. The educational key is the default; set MEALDB_API_KEY for
supporter access. API responses are cached in data/processed/mealdb_cache/.
"""
import json
import os
import re
import tempfile
import time
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

import requests

from parse import UNIT_ALIASES

CACHE = Path(__file__).resolve().parents[1] / "data" / "processed" / "mealdb_cache"
SEARCH_URL = "https://www.themealdb.com/api/json/v1/{key}/search.php"
HEADERS = {"User-Agent": "EcoSwap (ESADE student project)"}
MAX_RESULTS = 10
MAX_QUERY_LENGTH = 80
MAX_WORD_QUERIES = 4
MAX_LETTER_QUERIES = 2
MAX_PREFIX_QUERIES = 1
SEARCH_TIMEOUT_SECONDS = 8
CACHE_TTL_SECONDS = 86_400
EMPTY_CACHE_TTL_SECONDS = 1_800

# Words that do not help find a dish ("recipe for an easy chicken curry").
STOPWORDS = {"a", "an", "the", "and", "with", "of", "in", "for", "recipe", "recipes", "easy", "quick",
             "simple", "best", "homemade", "style", "my", "how", "to", "make", "reciepy"}
# Measures that are not an amount: the ingredient is kept and the app asks for the grams.
TO_TASTE = re.compile(r"\b(?:to taste|season(?:ing)?|as needed|as required|optional)\b", re.I)
TO_SERVE = re.compile(r"\b(?:to serve|to garnish|garnish|for garnish|for serving|topping)\b", re.I)
UNICODE_FRACTIONS = {"½": "1/2", "⅓": "1/3", "⅔": "2/3", "¼": "1/4", "¾": "3/4"}
# A number: "2", "2.5", "1/2", "1 1/4".
NUM = r"\d+(?:[.,]\d+)?(?:\s+\d+/\d+|/\d+)?"
RANGE = re.compile(rf"^({NUM})\s*(?:-|–|to)\s*({NUM})")  # "2-3 tbsp", "1-2tbsp"
AMOUNT = re.compile(rf"^(?P<num>{NUM})\s*(?P<unit>[a-z]+\.?)?\s*(?P<rest>.*)$")
WORD_MEASURES = {"dash": "pinch", "sprinkle": "pinch", "sprinkling": "pinch"}


class RecipeServiceError(RuntimeError):
    """A provider error that can be shown without revealing the request URL."""


@dataclass(frozen=True)
class DishSearch:
    meals: list[dict]
    corrected_query: str | None = None
    broadened: bool = False


def _validate_payload(data: object) -> dict:
    if isinstance(data, dict) and "meals" in data:
        meals = data["meals"]
        if meals is None or (isinstance(meals, list) and all(isinstance(item, dict) for item in meals)):
            return data
    raise RecipeServiceError("TheMealDB did not return a recipe list. Try again.")


def _read_cache(path: Path) -> dict | None:
    try:
        age = time.time() - path.stat().st_mtime
        if age >= CACHE_TTL_SECONDS:
            return None
        data = _validate_payload(json.loads(path.read_text(encoding="utf-8")))
        if data["meals"] or age < EMPTY_CACHE_TTL_SECONDS:
            return data
    except (OSError, ValueError, RecipeServiceError):
        pass
    return None


def _write_cache(path: Path, data: dict) -> None:
    """Publish a complete file in one rename, even when requests arrive together."""
    tmp_path = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            tmp_path = Path(handle.name)
            json.dump(data, handle, ensure_ascii=False)
        tmp_path.replace(path)
    except OSError:
        pass  # An unwritable cache should not prevent live search.
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def _cached_get(term: str, get, query_type: str, api_key: str, deadline: float) -> list[dict]:
    # Keep keys out of cache paths and use separate caches for public and supporter responses.
    scope = "public" if api_key == "1" else "supporter"
    fingerprint = sha256(f"{scope}:{query_type}:{term}".encode()).hexdigest()
    path = CACHE / f"{fingerprint}.json"
    cached = _read_cache(path)
    if cached is not None:
        return cached["meals"] or []
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise RecipeServiceError("TheMealDB search timed out. Try a shorter dish name.")
    try:
        resp = (get or requests.get)(
            SEARCH_URL.format(key=api_key), params={query_type: term}, headers=HEADERS,
            timeout=min(remaining, 4), allow_redirects=False,
        )
        resp.raise_for_status()
        data = _validate_payload(resp.json())
    except (requests.RequestException, ValueError):
        raise RecipeServiceError("Could not reach TheMealDB. Try again in a moment.") from None
    _write_cache(path, data)
    return data["meals"] or []


def query_words(query: str, longest_first: bool = True) -> list[str]:
    """The words worth searching for; longest first by default (the most specific word is tried first)."""
    found = list(dict.fromkeys(w for w in re.findall(r"[^\W\d_]+", query.casefold())
                               if w not in STOPWORDS and len(w) >= 3))
    return sorted(found, key=len, reverse=True) if longest_first else found


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _web_url(value: object) -> str | None:
    url = _text(value)
    try:
        parts = urlsplit(url)
        if parts.scheme in {"http", "https"} and parts.hostname and not (parts.username or parts.password):
            if not any(char.isspace() or char in "<>\\" for char in url):
                return url
    except ValueError:
        pass
    return None


def _positive_int(value: object) -> int | None:
    return int(str(value)) if re.fullmatch(r"[1-9][0-9]{0,2}", str(value)) else None


def flatten(meal: dict) -> dict:
    """Keep what the app shows; pair strIngredient1..20 with strMeasure1..20."""
    ingredients = []
    for i in range(1, 21):
        name = _text(meal.get(f"strIngredient{i}"))
        if name:
            ingredients.append((name, _text(meal.get(f"strMeasure{i}"))))
    meal_id = str(meal.get("idMeal"))
    meal_id = meal_id if re.fullmatch(r"[0-9]{1,15}", meal_id) else None
    thumbnail = _web_url(meal.get("strMealThumb"))
    cc_confirmed = str(meal.get("strCreativeCommonsConfirmed")).strip().casefold() in {"yes", "true", "1"}
    image_url = None
    if cc_confirmed and thumbnail and thumbnail.startswith("https://www.themealdb.com/images/media/meals/"):
        image_url = thumbnail
    return {
        "id": meal_id,
        "name": _text(meal.get("strMeal")),
        "area": _text(meal.get("strArea")),
        "category": _text(meal.get("strCategory")),
        "thumbnail": thumbnail,
        "image_url": image_url,
        "image_source": _web_url(meal.get("strImageSource")),
        "creative_commons_confirmed": cc_confirmed,
        "source": _web_url(meal.get("strSource")),
        "url": f"https://www.themealdb.com/meal/{meal_id}" if meal_id else None,
        "servings": _positive_int(meal.get("intServings")) or _positive_int(meal.get("strServings")),
        "cook_minutes": _positive_int(meal.get("intCookTime")),
        "ingredients": ingredients,
    }


def rank(meals: list[dict], query: str) -> list[dict]:
    """Most query words in the name first; then the whole phrase; then shorter names (closer to the dish)."""
    words = query_words(query, longest_first=False)
    phrase = " ".join(words)  # in the order typed: "thai curry"

    def key(meal):
        name = meal["name"].casefold()
        hits = sum(1 for w in words if re.search(rf"\b{re.escape(w)}", name))
        return (-hits, phrase not in name, len(name))

    return sorted(meals, key=key)


def _usable_meals(items: list[dict]) -> list[dict]:
    unique = {}
    for meal in map(flatten, items):
        if meal["id"] and meal["name"] and meal["ingredients"]:
            unique.setdefault(meal["id"], meal)
    return list(unique.values())


def _title_words(meals) -> set[str]:
    return {word for meal in meals for word in query_words(meal["name"])}


def _closest_word(word: str, candidates: set[str]) -> str:
    """Require a substantial spelling match before rewriting a user's search."""
    if word in candidates or len(word) < 4:
        return word
    compared = (
        (SequenceMatcher(None, word, candidate).ratio(), candidate)
        for candidate in candidates if abs(len(word) - len(candidate)) <= 2
    )
    score, correction = max(compared, default=(0.0, word))
    return correction if score >= 0.75 else word


def _needs_prefix_search(word: str, candidate: str) -> bool:
    """Expand a weak trailing-letter match to titles that start with another word."""
    return len(word) >= 7 and (word == candidate or (
        candidate.startswith(word[:-2]) and SequenceMatcher(None, word, candidate).ratio() < 0.85
    ))


def _initial(word: str) -> str | None:
    first = unicodedata.normalize("NFKD", word[0])[0]
    return first if first in "abcdefghijklmnopqrstuvwxyz" else None


def _fallback_results(found: dict, query: str, limit: int, corrected_query: str | None = None) -> DishSearch:
    """Prefer titles with every search term even when their words are in a different order."""
    ranked = rank(list(found.values()), query)
    words = set(query_words(query))
    complete = [meal for meal in ranked if words.issubset(query_words(meal["name"]))]
    return DishSearch((complete or ranked)[:limit], corrected_query, broadened=bool(ranked and not complete))


def discover_dishes(query: str, get=None, limit: int = MAX_RESULTS, *, api_key: str | None = None) -> DishSearch:
    """Search by name, then broaden a limited number of terms and correct plausible typos."""
    query = " ".join(query.casefold().split())
    if not query:
        return DishSearch([])
    if len(query) > MAX_QUERY_LENGTH:
        raise ValueError(f"Use a dish name up to {MAX_QUERY_LENGTH} characters.")
    key = (api_key or os.getenv("MEALDB_API_KEY") or "").strip() or "1"
    if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
        raise RecipeServiceError("TheMealDB API key is invalid. Check the app configuration.")
    deadline = time.monotonic() + SEARCH_TIMEOUT_SECONDS

    provider_error = None

    def fetch(term: str, query_type: str = "s", *, optional: bool = False) -> list[dict]:
        nonlocal provider_error
        try:
            return _usable_meals(_cached_get(term, get, query_type, key, deadline))
        except RecipeServiceError as exc:
            if not optional:
                raise
            provider_error = exc
            return []

    phrase_meals = fetch(query)
    if phrase_meals:
        return DishSearch(rank(phrase_meals, query)[:limit])

    found = {}
    words = query_words(query, longest_first=False)
    fallback = [word for word in query_words(query) if word != query]
    for word in fallback[:MAX_WORD_QUERIES]:
        for meal in fetch(word, optional=True):
            found.setdefault(meal["id"], meal)

    known_words = _title_words(found.values())
    missing = [word for word in words if len(word) >= 4 and word not in known_words]
    corrected = {word: _closest_word(word, known_words) for word in missing}
    anchored_query = " ".join(corrected.get(word, word) for word in words)
    if found:
        correction = anchored_query if any(word != candidate for word, candidate in corrected.items()) else None
        anchored = _fallback_results(found, anchored_query, limit, correction)
        if not anchored.broadened:
            return anchored

    unresolved = [word for word, candidate in corrected.items() if word == candidate]
    fuzzy_meals = []
    initials = list(dict.fromkeys(letter for word in unresolved if (letter := _initial(word))))
    for letter in initials[:MAX_LETTER_QUERIES]:
        fuzzy_meals.extend(fetch(letter, "f", optional=True))
    candidates = known_words | _title_words(fuzzy_meals)
    prefix_words = [word for word in unresolved if _needs_prefix_search(word, _closest_word(word, candidates))]
    for word in prefix_words[:MAX_PREFIX_QUERIES]:
        # Name search matches interior words, where first-letter search cannot see them.
        fuzzy_meals.extend(fetch(word[:-2], optional=True))
    candidates.update(_title_words(fuzzy_meals))
    for word in unresolved:
        corrected[word] = _closest_word(word, candidates)
    replacements = {word: replacement for word, replacement in corrected.items() if word != replacement}
    if not replacements:
        if not found and provider_error is not None:
            raise provider_error
        return _fallback_results(found, query, limit)

    corrected_query = " ".join(replacements.get(word, word) for word in words)
    corrected_words = set(replacements.values())
    for meal in fuzzy_meals:
        if corrected_words.intersection(query_words(meal["name"])):
            found.setdefault(meal["id"], meal)
    # The first-letter list includes titles starting with the typo's initial.
    # Search the corrected phrase once to also find titles such as Syrian Spaghetti.
    corrected_meals = fetch(corrected_query, optional=True)
    if corrected_meals:
        return DishSearch(rank(corrected_meals, corrected_query)[:limit], corrected_query)
    if not found and provider_error is not None:
        raise provider_error
    return _fallback_results(found, corrected_query, limit, corrected_query)


def search_dishes(query: str, get=None, limit: int = MAX_RESULTS) -> list[dict]:
    """Return meals for callers that only need the ranked results."""
    return discover_dishes(query, get=get, limit=limit).meals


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
    for sym, fraction in UNICODE_FRACTIONS.items():
        measure = measure.replace(sym, f" {fraction}").strip()
    if re.search(r"/0+\b", measure):
        return f"{ingredient}, {measure}"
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
    if unit and UNIT_ALIASES[unit.rstrip(".")] in {"g", "kg", "oz", "lb"} and rest in {"can", "tin"}:
        if not ingredient.startswith(("canned ", "tinned ")):
            ingredient = f"canned {ingredient}"
        rest = ""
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
