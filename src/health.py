"""Nutrition of a scored recipe, traffic lights, and swaps that make it healthier.

Uses data/index/nutrients.csv (per 100 g, from CIQUAL; built by src/build_nutrients.py) and the same matched
foods and grams as the CO2e footprint, so a line that is not counted there is not counted here either.

    nutrition = recipe_nutrition(counted, nutrients, servings=4)
    lights = traffic_lights(nutrition)                 # {"satfat_g": "high", "salt_g": "medium", ...}
    swaps = healthier_swaps(counted, foods, nutrients, servings=4, lights=lights, similar=matcher.similar_foods)
    annotate_swaps(co2_swaps, counted, nutrients, servings=4)   # does a CO2e swap also help health?

What "healthier" means here is deliberately narrow and sourced: less saturated fat, salt and sugars, the three
nutrients the UK front-of-pack traffic lights flag (NHS / Food Standards Agency guidance). The app shows the
numbers and the colours; it does not give medical advice. Pesticides are not covered: Agribalyse's toxicity
indicators measure emissions to air, water and soil, not residues in food.
"""
import re
from pathlib import Path

import numpy as np
import pandas as pd

from match import words
from swaps import OFFAL, PROCESSED_FORM, SWAPPABLE_SUBGROUPS

NUTRIENTS_FILE = Path(__file__).resolve().parents[1] / "data" / "index" / "nutrients.csv"

NUTRIENTS = ["kcal", "fat_g", "satfat_g", "sugars_g", "salt_g", "fibre_g", "protein_g"]
LABELS = {"kcal": "Energy", "fat_g": "Fat", "satfat_g": "Saturated fat", "sugars_g": "Sugars",
          "salt_g": "Salt", "fibre_g": "Fibre", "protein_g": "Protein"}
UNITS = {"kcal": "kcal", **{n: "g" for n in NUTRIENTS if n != "kcal"}}

# Reference intakes of an average adult per day: EU Regulation 1169/2011, Annex XIII (the "% RI" on EU and UK
# labels). Fibre has no EU reference intake; 25 g a day is EFSA's adequate intake for adults.
REFERENCE_INTAKE = {"kcal": 2000, "fat_g": 70, "satfat_g": 20, "sugars_g": 90, "salt_g": 6, "protein_g": 50,
                    "fibre_g": 25}

# UK front-of-pack traffic lights for food (NHS, Food Standards Agency): (green up to, red above), per 100 g.
# A portion over 100 g is also red when it holds more than 30% of the reference intake.
TRAFFIC_PER_100G = {"fat_g": (3.0, 17.5), "satfat_g": (1.5, 5.0), "sugars_g": (5.0, 22.5), "salt_g": (0.3, 1.5)}
TRAFFIC_PER_PORTION = {"fat_g": 21.0, "satfat_g": 6.0, "sugars_g": 27.0, "salt_g": 1.8}

# The nutrients a healthier swap tries to lower.
LIMIT = ["satfat_g", "salt_g", "sugars_g"]
MIN_CUT = 0.30  # a healthier food must have at least 30% less of the nutrient per 100 g...
# ...and save at least 5% of the daily reference intake per serving, or the change is too small to matter.
MIN_SAVED_PER_SERVING = {"satfat_g": 1.0, "salt_g": 0.3, "sugars_g": 4.5}
MAX_WORSE = 1.25  # the swap may not raise another LIMIT nutrient by more than 25% per 100 g (plus 0.1 g)
MIN_SHARE = 0.20  # only lines giving at least 20% of the recipe's amount of the nutrient are worth swapping
# Where foods play the same role in a dish: the CO2e swap groups plus fats, sauces and chocolate. Breads are
# left out: the group mixes baguette, crispbread and puffed cereal "bread", which do not replace each other.
HEALTH_SUBGROUPS = SWAPPABLE_SUBGROUPS | {
    "margarines", "autres matières grasses", "sauces", "condiments",
    "chocolats et produits à base de chocolat", "produits à base de poissons et produits de la mer",
}
# Foods never proposed as the healthier one: replacing sugar with sweeteners is a contested health claim.
NOT_PROPOSED = re.compile(r"\bsweeten", re.I)


def load_nutrients(path: Path = NUTRIENTS_FILE) -> pd.DataFrame:
    """Nutrients per 100 g, indexed by Agribalyse code like load_foods()."""
    return pd.read_csv(path, dtype={"code": str}).set_index("code")


def _lines(counted: pd.DataFrame, nutrients: pd.DataFrame) -> pd.DataFrame:
    """Counted lines with grams > 0 and a known food, joined with that food's nutrients per 100 g."""
    df = counted[counted["grams"].notna() & (counted["grams"].astype(float) > 0)].copy()
    df = df[df["food_code"].isin(nutrients.index)]
    return df.join(nutrients[NUTRIENTS], on="food_code")


def recipe_nutrition(counted: pd.DataFrame, nutrients: pd.DataFrame, servings: int = 1) -> dict:
    """Totals, per serving, per 100 g of the dish and % of the reference intake per serving.

    A food with no value for a nutrient adds nothing to it; `missing` lists those lines per nutrient so the app
    can say the figure may be low.
    """
    df = _lines(counted, nutrients)
    grams = float(df["grams"].astype(float).sum())
    totals, missing = {}, {}
    for n in NUTRIENTS:
        amount = df["grams"].astype(float) / 100 * df[n]
        totals[n] = float(amount.sum(skipna=True))
        missing[n] = df.loc[df[n].isna(), "line"].tolist()
    per_serving = {n: v / servings for n, v in totals.items()}
    return {
        "grams": grams,
        "serving_grams": grams / servings if servings else 0.0,
        "total": totals,
        "per_serving": per_serving,
        "per_100g": {n: (v / grams * 100 if grams else 0.0) for n, v in totals.items()},
        "ri_pct": {n: per_serving[n] / REFERENCE_INTAKE[n] * 100 for n in NUTRIENTS},
        "missing": missing,
    }


def traffic_lights(nutrition: dict) -> dict:
    """"low" / "medium" / "high" per nutrient, from the per-100 g thresholds and the per-portion rule."""
    lights = {}
    for n, (green_max, red_above) in TRAFFIC_PER_100G.items():
        per_100g = nutrition["per_100g"][n]
        light = "low" if per_100g <= green_max else ("high" if per_100g > red_above else "medium")
        if nutrition["serving_grams"] > 100 and nutrition["per_serving"][n] > TRAFFIC_PER_PORTION[n]:
            light = "high"
        lights[n] = light
    return lights


def _candidates(code: str, nutrient: str, foods: pd.DataFrame, nutrients: pd.DataFrame,
                similarity: np.ndarray | None) -> list[str]:
    """Same-sub-group foods with ≥ MIN_CUT less of `nutrient` and no other LIMIT nutrient much higher.

    Ranked by the embedding model's similarity to the original when it is available, otherwise by the words
    the names share ("Beef, minced steak, 5% fat" for the 10% one before "Beef, rump steak"), then the lowest
    in the nutrient.
    """
    original = foods.loc[code]
    if original["subgroup"] not in HEALTH_SUBGROUPS or code not in nutrients.index:
        return []
    value = nutrients.at[code, nutrient]
    if pd.isna(value) or value <= 0:
        return []
    table = foods[["name", "subgroup"]].join(nutrients[LIMIT])
    mask = ((table["subgroup"] == original["subgroup"]) & (table.index != code)
            & (table[nutrient] <= (1 - MIN_CUT) * value) & ~table["name"].str.contains(OFFAL)
            & ~table["name"].str.contains(NOT_PROPOSED))
    for other in LIMIT:
        if other != nutrient and pd.notna(nutrients.at[code, other]):
            mask &= table[other].fillna(np.inf) <= MAX_WORSE * nutrients.at[code, other] + 0.1
    if not PROCESSED_FORM.search(original["name"]):
        mask &= ~table["name"].str.contains(PROCESSED_FORM)
    pool = table[mask.to_numpy()]
    if pool.empty:
        return []
    if similarity is not None:
        sim = pd.Series(similarity, index=foods.index).loc[pool.index]
        return sim.sort_values(ascending=False).index.tolist()
    own = words(original["name"])
    shared = pool["name"].map(lambda name: len(own & words(name)))
    return pool.assign(_shared=-shared).sort_values(["_shared", nutrient]).index.tolist()


def _effect(grams: float, old: str, new: str, nutrients: pd.DataFrame, servings: int) -> dict:
    """Change per serving in each LIMIT nutrient when `old` is replaced by the same weight of `new`."""
    out = {}
    for n in LIMIT:
        a, b = nutrients.at[old, n], nutrients.at[new, n]
        out[n] = None if pd.isna(a) or pd.isna(b) else grams / 100 * (b - a) / servings
    return out


def healthier_swaps(counted: pd.DataFrame, foods: pd.DataFrame, nutrients: pd.DataFrame, servings: int = 1,
                    lights: dict | None = None, similar=None, per_line: int = 1) -> list[dict]:
    """Swaps that cut saturated fat, salt or sugars where the recipe is not already low in them.

    For each such nutrient, the lines that give at least MIN_SHARE of it are tried, biggest first. A swap is
    kept if it saves at least MIN_SAVED_PER_SERVING. Each dict says what it changes per serving in all three
    nutrients and in kg CO2e, so the app can show trade-offs ("less salt, more CO2e").
    similar: optional function code -> similarity array aligned with foods.index (AIMatcher.similar_foods).
    """
    df = _lines(counted, nutrients)
    if df.empty:
        return []
    if lights is None:
        lights = traffic_lights(recipe_nutrition(counted, nutrients, servings))
    out, used = [], {}
    order = sorted(LIMIT, key=lambda n: {"high": 0, "medium": 1, "low": 2}[lights.get(n, "low")])
    for nutrient in order:
        if lights.get(nutrient, "low") == "low":
            continue
        amount = df["grams"].astype(float) / 100 * df[nutrient]
        total = amount.sum(skipna=True)
        if not total:
            continue
        for idx in amount.sort_values(ascending=False).index:
            if amount[idx] / total < MIN_SHARE or used.get(idx, 0) >= per_line:
                continue
            row = df.loc[idx]
            code, grams = row["food_code"], float(row["grams"])
            sim = similar(code) if similar is not None else None
            for cand in _candidates(code, nutrient, foods, nutrients, sim):
                effect = _effect(grams, code, cand, nutrients, servings)
                if effect[nutrient] is None or -effect[nutrient] < MIN_SAVED_PER_SERVING[nutrient]:
                    continue
                co2_change = grams / 1000 * (foods.at[cand, "co2_kg_per_kg"] - foods.at[code, "co2_kg_per_kg"])
                out.append({
                    "line": row["line"], "nutrient": nutrient, "from": foods.at[code, "name"], "from_code": code,
                    "to": foods.at[cand, "name"], "to_code": cand, "source": "ai" if similar else "rule",
                    "per_serving_change": effect, "kg_co2e_change": float(co2_change),
                    "also_lower_co2": bool(co2_change < 0),
                })
                used[idx] = used.get(idx, 0) + 1
                break
    return out


def annotate_swaps(swaps: list[dict], counted: pd.DataFrame, nutrients: pd.DataFrame, servings: int = 1) -> list[dict]:
    """Add the health effect of each CO2e swap (dicts from swaps.suggest_swaps that carry to_code).

    Sets per_serving_change and also_healthier: True when at least one of saturated fat, salt and sugars drops
    by MIN_SAVED_PER_SERVING and none rises by that much (beef -> lentils: saturated fat −3.8 g, sugars +1.2 g
    per serving is healthier). Swaps without nutrition data are left unmarked.
    """
    key = "id" if "id" in counted else "line"
    by_ingredient = counted.drop_duplicates(subset=key, keep="last").set_index(key)
    for s in swaps:
        identifier = s.get("ingredient_id") if key == "id" else s["line"]
        if identifier not in by_ingredient.index:
            continue
        old, new = by_ingredient.at[identifier, "food_code"], s.get("to_code")
        if not isinstance(old, str) or not isinstance(new, str) or old not in nutrients.index \
                or new not in nutrients.index:
            continue
        effect = _effect(float(by_ingredient.at[identifier, "grams"]), old, new, nutrients, servings)
        known = {n: v for n, v in effect.items() if v is not None}
        s["per_serving_change"] = effect
        s["also_healthier"] = (any(-v >= MIN_SAVED_PER_SERVING[n] for n, v in known.items())
                               and all(v < MIN_SAVED_PER_SERVING[n] for n, v in known.items()))
    return swaps


def describe_change(change: dict) -> str:
    """"saturated fat −2.3 g, salt +0.1 g per serving" (changes under 0.05 g left out)."""
    parts = [f"{LABELS[n].lower()} {'−' if v < 0 else '+'}{abs(v):.1f} g"
             for n, v in change.items() if v is not None and abs(v) >= 0.05]
    return (", ".join(parts) + " per serving") if parts else "no real change per serving"


def light_word(light: str) -> str:
    return {"low": ":green[Low]", "medium": ":orange[Medium]", "high": ":red[High]"}[light]
