"""Recipe drafts and projections shared by the editor and shopping list."""
import math
from uuid import uuid4

import pandas as pd

from parse import parse_line
from pipeline import swap_category
from score import score_recipe
from swaps import suggest_swaps

MAX_ROWS = 60
MAX_LINE = 280
MAX_TITLE = 120
MAX_GRAMS = 1_000_000


def new_row(line=""):
    return {"id": uuid4().hex, "line": line, "grams": None, "food_code": None,
            "match_confirmed": False, "swap": None}


def new_recipe(title, lines, source=None, servings=None):
    return {"title": title, "rows": [new_row(line.strip()) for line in lines if line.strip()],
            "source": source, "servings": servings}


def replace_line(row, line):
    """Keep the row identity while resetting overrides tied to its previous text."""
    if row["line"].strip() != line.strip():
        previous, current = parse_ingredient(row["line"]), parse_ingredient(line)
        row["grams"] = None
        if not current["name"] or previous["name"] != current["name"]:
            row.update(food_code=None, match_confirmed=False, swap=None)
    row["line"] = line


def parse_ingredient(line):
    """An invalid quantity stays editable and is excluded from footprint until corrected."""
    try:
        parsed = parse_line(line)
    except (ValueError, TypeError, ArithmeticError):
        return {"name": "", "quantity": None, "unit": None, "grams": None}
    grams = parsed["grams"]
    if grams is not None and (not math.isfinite(grams) or grams > MAX_GRAMS):
        parsed.update(quantity=None, unit=None, grams=None)
    return parsed


def describe_row(row, candidates, foods, categories, keyword, threshold):
    parsed = parse_ingredient(row["line"])
    scores = dict(candidates)
    best = candidates[0][0] if candidates and candidates[0][1] >= threshold else None
    if row["match_confirmed"]:
        code = row["food_code"] if row["food_code"] in foods.index else None
    else:
        code = best
    manual_grams = row["grams"]
    weight = manual_grams if manual_grams is not None else parsed["grams"]
    omitted = row["match_confirmed"] and row["food_code"] is None
    reason = None
    if not parsed["name"]:
        reason = "check the ingredient and amount"
    elif omitted:
        reason = "excluded from footprint"
    elif code is None:
        reason = "needs a food match"
    elif not weight:
        reason = "needs an amount"
    return {
        "id": row["id"], "line": row["line"].strip(), "name": parsed["name"],
        "quantity": parsed["quantity"] if manual_grams is None else None,
        "unit": parsed["unit"] if manual_grams is None else None,
        "grams": weight if reason is None else None, "weight_grams": weight,
        "food_code": code, "food": foods.at[code, "name"] if code else None,
        "match_score": scores.get(code), "co2_kg_per_kg": foods.at[code, "co2_kg_per_kg"] if code else None,
        "category": swap_category(code, categories, foods, keyword),
        "subgroup": foods.at[code, "subgroup"] if code else None, "reason": reason,
    }


def recipe_options(rows, swaps, categories, foods, similar=None):
    if not rows:
        return pd.DataFrame(), 0.0, []
    scored, total = score_recipe(rows)
    options = suggest_swaps(scored, swaps, categories, foods=foods, similar=similar,
                            recipe_text="\n".join(row["line"] for row in rows))
    return scored, total, options


def comparison(rows, choices, options, foods):
    """Apply one currently eligible recommendation per row using its published factor."""
    allowed = {(option["ingredient_id"], option["to_code"]): option for option in options if option["to_code"]}
    modified = []
    applied = {}
    for row in rows:
        code = choices.get(row["id"])
        swap = allowed.get((row["id"], code))
        if swap:
            applied[row["id"]] = swap
            modified.append({
                **row, "line": f"{row['grams']:g} g {swap['to']}", "name": swap["to"],
                "quantity": None, "unit": None, "food_code": code, "food": swap["to"],
                "subgroup": foods.at[code, "subgroup"] if code in foods.index else None,
                "category": swap["to"] if swap["source"] == "curated" else None,
                "co2_kg_per_kg": swap["kg_co2e_after"] * 1000 / row["grams"],
            })
        else:
            modified.append(row.copy())
    return modified, applied


def shopping_rows(rows):
    """Keep known quantities even when the footprint is waiting for a food match."""
    return [{**row, "name": row["name"] or row["line"], "grams": row["weight_grams"] or None} for row in rows]
