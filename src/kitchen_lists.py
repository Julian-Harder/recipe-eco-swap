"""Shopping quantities from the active recipe and portable, validated cookbook saves."""

import hashlib
import json
import re
from dataclasses import dataclass
from urllib.parse import urlsplit


AISLES = (
    "Produce", "Meat, fish & eggs", "Dairy", "Bakery", "Pantry", "Drinks", "Other ingredients",
)
SHOPPING_STATUSES = ("To buy", "At home", "Purchased")
COOKBOOK_FORMAT = "ecoswap-cookbook"
COOKBOOK_VERSION = 1
MAX_COOKBOOK_BYTES = 8 * 1024 * 1024
MAX_SAVES = 50
RECIPE_SOURCE_FIELDS = (
    "provider", "id", "url", "original_url", "image_url", "category", "area",
)
FOOD_CODE = re.compile(r"[0-9]{1,12}(?:_[0-9]{1,3})?")
PACKAGED = re.compile(r"\b(can|canned|tins?|tinned|dried|pickled|jarred|powder|sauce|paste|oil)\b", re.I)
SPICE = re.compile(r"\b(salt|peppercorns?|(?:black|white|ground) pepper|pepper powder|"
                   r"cumin|cinnamon|paprika|turmeric)\b", re.I)
PRODUCE = re.compile(
    r"\b(tomato(?:es)?|onions?|garlic|ginger|carrots?|"
    r"potato(?:es)?|peppers?|lettuce|spinach|apples?|bananas?|lemons?|limes?|"
    r"herbs?|basil|parsley|mint|cilantro)\b", re.I,
)
GROCERY_TERMS = {
    "Meat, fish & eggs": re.compile(r"\b(beef|chicken|pork|salmon|tuna|eggs?|lamb|prawns?)\b", re.I),
    "Dairy": re.compile(r"\b(milk|cream|butter|cheese|yogh?urt|mozzarella|parmesan)\b", re.I),
    "Bakery": re.compile(r"\b(bread|baguette|rolls?|croissants?)\b", re.I),
    "Pantry": re.compile(r"\b(flour|sugar|rice|pasta|spaghetti|lentils?|beans?)\b", re.I),
}


@dataclass(frozen=True)
class ShoppingItem:
    key: str
    name: str
    amount: float | None
    unit: str | None
    aisle: str

    @property
    def measure(self) -> str:
        if self.amount is None:
            return "Amount to check"
        unit = self.unit or ""
        if unit in {"cup", "clove", "bunch", "piece", "can", "handful", "slice", "head", "sprig", "leaf", "stick", "pinch"}:
            if self.amount != 1:
                unit = {"bunch": "bunches", "leaf": "leaves", "pinch": "pinches"}.get(unit, f"{unit}s")
        if self.amount < 0.01:
            return f"{self.amount:.2g} {unit}".strip()
        return f"{self.amount:,.2f}".rstrip("0").rstrip(".") + (f" {unit}" if unit else "")


def _aisle(row: dict, name: str) -> str:
    category = (row.get("category") or "").lower()
    subgroup = (row.get("subgroup") or "").lower()
    details = f"{name} {category}"
    if "légumineuses" in subgroup or PACKAGED.search(details) or SPICE.search(details):
        return "Pantry"
    if subgroup == "pains et viennoiseries":
        return "Bakery"
    if subgroup in {"fruits", "légumes", "pommes de terre et autres tubercules", "herbes"}:
        return "Produce"
    if subgroup in {"fromages", "laits", "crèmes et spécialités à base de crème",
                    "produits laitiers frais et assimilés", "beurres"}:
        return "Dairy"
    if subgroup.startswith(("viandes", "poissons", "produits à base de poissons", "mollusques",
                            "autres produits à base de viande", "charcuteries", "œufs")):
        return "Meat, fish & eggs"
    if subgroup.startswith("boisson") or subgroup == "eaux":
        return "Drinks"
    if subgroup:
        return "Pantry"
    for aisle, terms in GROCERY_TERMS.items():
        if terms.search(details):
            return aisle
    if PRODUCE.search(details):
        return "Produce"
    return "Other ingredients"


def _number(value: object, minimum: float, maximum: float) -> bool:
    return type(value) in (int, float) and minimum <= value <= maximum


def build_shopping_list(rows: list[dict], recipe_servings: int | None, shopping_servings: int | None) -> list[ShoppingItem]:
    """Scale declared measures, using grams where the editor provides a weight only."""
    scale = shopping_servings / recipe_servings if recipe_servings and shopping_servings else 1
    items = []
    for row in rows:
        name = (row.get("name") or row.get("line") or "").strip()
        if row.get("bypassed") or not name:
            continue
        quantity, unit, grams = row.get("quantity"), row.get("unit"), row.get("grams")
        if _number(quantity, 0, 1_000_000) and quantity > 0 and unit:
            amount = quantity * scale
        elif _number(grams, 0, 1_000_000) and grams > 0:
            amount, unit = grams * scale, "g"
        else:
            amount = unit = None
        key = hashlib.sha256(f"{row['id']}\0{name.casefold()}".encode()).hexdigest()
        items.append(ShoppingItem(key, name, amount, unit, _aisle(row, name)))
    return sorted(items, key=lambda item: AISLES.index(item.aisle))


def export_shopping_list(items: list[ShoppingItem], statuses: dict, variant: str, servings: int | None) -> str:
    header = f"EcoSwap shopping list · {variant}"
    if servings:
        header += f" · {servings} {'serving' if servings == 1 else 'servings'}"
    lines = [header]
    for aisle in AISLES:
        group = [item for item in items if item.aisle == aisle]
        if not group:
            continue
        lines.extend(("", aisle))
        for item in group:
            status = statuses.get(item.key, "To buy")
            check = " " if status == "To buy" else "x"
            lines.append(f"[{check}] {item.name} — {item.measure} ({status})")
    return "\n".join(lines) + "\n"


def _is_text(value: object, limit: int, *, blank: bool = True) -> bool:
    return (
        isinstance(value, str) and len(value) <= limit and (blank or bool(value.strip()))
        and not any(ord(character) < 32 or 0xD800 <= ord(character) <= 0xDFFF for character in value)
    )


def _safe_url(value: str) -> bool:
    try:
        url = urlsplit(value)
        return (
            url.scheme in {"http", "https"} and bool(url.hostname) and url.username is None
            and not any(character.isspace() or character in "\\<>" for character in value)
        )
    except ValueError:
        return False


def _source_metadata(source: dict | None) -> dict | None:
    if source is None:
        return None
    if not isinstance(source, dict):
        raise ValueError("A recipe source must be a set of named fields.")
    metadata = {}
    for key in RECIPE_SOURCE_FIELDS:
        value = source.get(key)
        if value is None:
            continue
        if not _is_text(value, 2048):
            raise ValueError("A recipe source field is invalid.")
        if not key.endswith("url") or _safe_url(value):
            metadata[key] = value
    return metadata or None


def validate_recipe(recipe: dict) -> dict:
    """Copy the editable fields. Food matches are resolved by the recipe editor when reopened."""
    if not isinstance(recipe, dict) or not _is_text(recipe.get("title"), 120):
        raise ValueError("A recipe needs a title field with at most 120 characters.")
    servings = recipe.get("servings")
    if servings is not None and (type(servings) is not int or not 1 <= servings <= 50):
        raise ValueError("Recipe servings must be a whole number from 1 to 50, or blank.")
    rows = recipe.get("rows")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 60:
        raise ValueError("Each recipe needs 1–60 ingredient rows.")
    new_rows = []
    ids = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Each ingredient row needs named fields.")
        row_id, line = row.get("id"), row.get("line")
        if not _is_text(row_id, 100, blank=False) or row_id in ids or not _is_text(line, 280):
            raise ValueError("Ingredient rows need unique IDs and one line of at most 280 characters.")
        ids.add(row_id)
        grams, code, swap = row.get("grams"), row.get("food_code"), row.get("swap")
        confirmed = row.get("match_confirmed", False)
        if grams is not None and not _number(grams, 0, 1_000_000):
            raise ValueError("An edited weight must be between 0 and 1,000,000 grams.")
        if any(value is not None and (not isinstance(value, str) or not FOOD_CODE.fullmatch(value))
               for value in (code, swap)) or type(confirmed) is not bool:
            raise ValueError("A saved food match or swap is invalid.")
        new_rows.append({
            "id": row_id, "line": line, "grams": grams, "food_code": code,
            "match_confirmed": confirmed, "swap": swap,
        })
    if not any(row["line"].strip() for row in new_rows):
        raise ValueError("Add at least one ingredient before saving a recipe.")
    return {
        "title": recipe["title"], "servings": servings, "source": _source_metadata(recipe.get("source")),
        "rows": new_rows,
    }


def recipe_key(recipe: dict) -> str:
    """Key a save by the edited contents, so saving the same recipe twice keeps its favorite status."""
    # Row IDs track widget state within a draft. They do not change the contents of a saved recipe.
    contents = {**recipe, "rows": [{key: value for key, value in row.items() if key != "id"}
                                   for row in recipe["rows"]]}
    return hashlib.sha256(json.dumps(contents, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def export_cookbook(entries: dict) -> bytes:
    payload = {"format": COOKBOOK_FORMAT, "version": COOKBOOK_VERSION, "recipes": list(entries.values())}
    encoded = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    if len(encoded) > MAX_COOKBOOK_BYTES:
        raise ValueError("This cookbook is too large to download in a single file.")
    return encoded


def import_cookbook(data: bytes) -> dict:
    """Read an entire backup before modifying the user's current saves."""
    if len(data) > MAX_COOKBOOK_BYTES:
        raise ValueError(f"Choose an EcoSwap cookbook JSON file under {MAX_COOKBOOK_BYTES // 1024**2} MB.")
    try:
        payload = json.loads(data)
    except (ValueError, RecursionError) as error:
        raise ValueError("This file is not valid cookbook JSON.") from error
    if (not isinstance(payload, dict) or payload.get("format") != COOKBOOK_FORMAT
            or type(payload.get("version")) is not int or payload["version"] != COOKBOOK_VERSION):
        raise ValueError("Choose a JSON backup downloaded from My Cookbook.")
    recipes = payload.get("recipes")
    if not isinstance(recipes, list) or len(recipes) > MAX_SAVES:
        raise ValueError(f"A cookbook backup can contain up to {MAX_SAVES} recipes.")
    entries = {}
    for entry in recipes:
        if not isinstance(entry, dict) or type(entry.get("favorite")) is not bool:
            raise ValueError("A saved recipe is missing its favorite status.")
        recipe = validate_recipe(entry.get("recipe"))
        key = recipe_key(recipe)
        entries[key] = {"recipe": recipe, "favorite": entry["favorite"] or entries.get(key, {}).get("favorite", False)}
    return entries
