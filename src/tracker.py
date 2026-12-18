"""The footprint tracker: saved receipts -> footprint and spend week by week.

A history is a dict {"format": "ecoswap-tracker", "version": 1, "household": int, "entries": [...]}.
Each entry is one shopping trip: {"id", "date" (ISO), "store", "items": [{"name", "food_code", "grams",
"eur", "kg_co2e"}], "total_eur"}. The app keeps it in the browser (src/tracker_store.py), and users can
download it as JSON.
"""
import datetime as dt
import json
import math
import re
from uuid import uuid4

import pandas as pd

FORMAT = "ecoswap-tracker"
VERSION = 1
MAX_ENTRIES = 520  # ten years of weekly shops
MAX_ITEMS = 120
MAX_BYTES = 2 * 1024 * 1024
FOOD_CODE = re.compile(r"[0-9]{1,12}(?:_[0-9]{1,3})?")

# Agribalyse sub-groups -> the groups people recognise on a receipt.
GROUPS = {
    "Meat": {"viandes crues", "viandes cuites", "charcuteries", "autres produits à base de viande"},
    "Fish and seafood": {"poissons crus", "poissons cuits", "mollusques et crustacés crus",
                         "mollusques et crustacés cuits", "produits à base de poissons et produits de la mer"},
    "Dairy and eggs": {"laits", "fromages", "produits laitiers frais et assimilés", "crèmes et spécialités à base de crème",
                       "beurres", "œufs"},
    "Fruit and vegetables": {"fruits", "légumes", "pommes de terre et autres tubercules", "herbes"},
    "Pulses, nuts and plant protein": {"légumineuses", "fruits à coque et graines oléagineuses", "substituts de viande",
                                       "substituts de charcuterie"},
    "Bread, pasta and grains": {"pâtes, riz et céréales", "pains et viennoiseries", "farines et pâtes à tarte"},
    "Drinks": {"boissons sans alcool", "boisson alcoolisées", "eaux"},
}


def food_group(subgroup: str | None) -> str:
    for group, subgroups in GROUPS.items():
        if subgroup in subgroups:
            return group
    return "Other"


def empty_history(household: int = 1, goal: float | None = None) -> dict:
    return {"format": FORMAT, "version": VERSION, "household": household, "goal": goal, "entries": []}


def new_entry(day: dt.date, store: str | None, items: list[dict], total_eur: float | None = None) -> dict:
    return {"id": uuid4().hex, "date": day.isoformat(), "store": store or "", "items": items,
            "total_eur": total_eur}


def item_record(name: str, food_code: str | None, grams: float | None, eur: float | None,
                foods: pd.DataFrame) -> dict:
    """One tracked item; the footprint is computed here so a history stays readable without the index."""
    kg = None
    if food_code in foods.index and grams:
        kg = round(float(grams) / 1000 * float(foods.at[food_code, "co2_kg_per_kg"]), 3)
    return {"name": name, "food_code": food_code if food_code in foods.index else None,
            "grams": None if grams is None else round(float(grams)), "eur": None if eur is None else round(eur, 2),
            "kg_co2e": kg}


def _number(value, low: float, high: float) -> bool:
    return value is None or (isinstance(value, (int, float)) and not isinstance(value, bool)
                             and math.isfinite(value) and low <= value <= high)


def validate_history(data: object) -> dict:
    """Check a history read from the browser or an uploaded file. Raises ValueError with a user message."""
    if not isinstance(data, dict) or data.get("format") != FORMAT or data.get("version") != VERSION:
        raise ValueError("This is not an EcoSwap tracker file.")
    household = data.get("household", 1)
    if not isinstance(household, int) or isinstance(household, bool) or not 1 <= household <= 20:
        raise ValueError("The household size in this file is not valid.")
    goal = data.get("goal")
    if not _number(goal, 0, 1000):
        raise ValueError("The weekly goal in this file is not valid.")
    entries = data.get("entries")
    if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
        raise ValueError("The tracker file has an invalid list of shopping trips.")
    clean = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or len(entry["id"]) > 64:
            raise ValueError("A shopping trip in the file is not valid.")
        try:
            dt.date.fromisoformat(entry.get("date"))
        except (TypeError, ValueError):
            raise ValueError("A shopping trip has an invalid date.") from None
        items = entry.get("items")
        if not isinstance(items, list) or len(items) > MAX_ITEMS:
            raise ValueError("A shopping trip has an invalid item list.")
        for item in items:
            if (not isinstance(item, dict) or not isinstance(item.get("name"), str) or len(item["name"]) > 120
                    or not (item.get("food_code") is None or (isinstance(item["food_code"], str)
                                                              and FOOD_CODE.fullmatch(item["food_code"])))
                    or not all(_number(item.get(k), 0, 1e6) for k in ("grams", "eur", "kg_co2e"))):
                raise ValueError("An item in the tracker file is not valid.")
        if not isinstance(entry.get("store", ""), str) or not _number(entry.get("total_eur"), 0, 1e5):
            raise ValueError("A shopping trip has invalid details.")
        clean.append({"id": entry["id"], "date": entry["date"], "store": entry.get("store", "")[:60],
                      "items": [{k: item.get(k) for k in ("name", "food_code", "grams", "eur", "kg_co2e")}
                                for item in items],
                      "total_eur": entry.get("total_eur")})
    return {**empty_history(household, goal), "entries": clean}


def merge(stored: dict, session: dict) -> dict:
    """Entries from both, without duplicates; the stored settings win unless they were changed in this session."""
    seen = {entry["id"] for entry in stored["entries"]}
    entries = stored["entries"] + [entry for entry in session["entries"] if entry["id"] not in seen]
    changed = session.get("settings_changed")
    household = session["household"] if changed else stored["household"]
    goal = session.get("goal") if changed else stored.get("goal")
    return {**empty_history(household, goal), "entries": entries[-MAX_ENTRIES:]}


def export_history(history: dict) -> bytes:
    data = json.dumps({k: history.get(k) for k in ("format", "version", "household", "goal", "entries")},
                      ensure_ascii=False)
    return data.encode("utf-8")


def import_history(data: bytes) -> dict:
    if len(data) > MAX_BYTES:
        raise ValueError("The tracker file is too large.")
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("The tracker file could not be read.") from None
    return validate_history(parsed)


def week_start(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


def items_frame(history: dict, foods: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for entry in history["entries"]:
        day = dt.date.fromisoformat(entry["date"])
        for item in entry["items"]:
            code = item.get("food_code")
            subgroup = foods.at[code, "subgroup"] if code in foods.index else None
            rows.append({"entry": entry["id"], "date": day, "week": week_start(day), "store": entry.get("store", ""),
                         "name": item["name"], "food_code": code, "grams": item.get("grams"), "eur": item.get("eur"),
                         "kg_co2e": item.get("kg_co2e"), "group": food_group(subgroup)})
    columns = ["entry", "date", "week", "store", "name", "food_code", "grams", "eur", "kg_co2e", "group"]
    return pd.DataFrame(rows, columns=columns)


def weekly(items: pd.DataFrame, household: int = 1) -> pd.DataFrame:
    """One row per week with shopping: footprint, spend, food weight, per person, and the share counted."""
    if items.empty:
        return pd.DataFrame(columns=["week", "kg_co2e", "eur", "kg_food", "trips", "items", "counted",
                                     "kg_co2e_per_person", "eur_per_person"])
    df = items.assign(counted=items["kg_co2e"].notna())
    out = df.groupby("week").agg(kg_co2e=("kg_co2e", "sum"), eur=("eur", "sum"), grams=("grams", "sum"),
                                 trips=("entry", "nunique"), items=("name", "size"), counted=("counted", "mean"))
    out["kg_food"] = out.pop("grams") / 1000
    out["kg_co2e_per_person"] = out["kg_co2e"] / household
    out["eur_per_person"] = out["eur"] / household
    return out.reset_index()


def by_group(items: pd.DataFrame) -> pd.DataFrame:
    """kg CO2e and € by food group per week (long format for a stacked chart)."""
    df = items.dropna(subset=["kg_co2e"])
    return df.groupby(["week", "group"], as_index=False).agg(kg_co2e=("kg_co2e", "sum"), eur=("eur", "sum"))


def top_items(items: pd.DataFrame, week: dt.date, n: int = 3) -> pd.DataFrame:
    """The items with the largest footprint in a week (same food bought twice counts once)."""
    df = items[(items["week"] == week) & items["kg_co2e"].notna()]
    grouped = df.groupby(["food_code", "group"], as_index=False).agg(
        name=("name", "first"), grams=("grams", "sum"), eur=("eur", "sum"), kg_co2e=("kg_co2e", "sum"))
    return grouped.sort_values("kg_co2e", ascending=False).head(n)


def swap_for(code: str, grams: float, foods: pd.DataFrame, categories: pd.DataFrame, swaps: pd.DataFrame,
             keyword) -> dict | None:
    """The curated swap with the largest saving for this food, at the same weight."""
    from pipeline import swap_category

    category = swap_category(code, categories, foods, keyword)
    if category is None:
        return None
    cats = categories.set_index("category")
    best = None
    for row in swaps[swaps["from_category"] == category].itertuples():
        if row.to_category not in cats.index or pd.isna(cats.at[row.to_category, "co2_kg_per_kg"]):
            continue
        saved = grams / 1000 * (float(foods.at[code, "co2_kg_per_kg"]) - float(cats.at[row.to_category, "co2_kg_per_kg"]))
        if saved > 0 and (best is None or saved > best["kg_co2e_saved"]):
            best = {"to": row.to_category, "kg_co2e_saved": saved, "reason": row.reason}
    return best
