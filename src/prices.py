"""Price per kg for every Agribalyse food, for the week planner, the catalogue and the receipt tracker.

Prices come from data/curated/prices_es.csv, a list of rules in order. A rule applies to one Agribalyse sub-group
(blank = any) and, when it has a pattern, only to foods whose English name matches it; the first matching rule
wins, so specific rules ("chicken breast") come before the sub-group average.

source = "mapa": the national average price paid by Spanish households in 2025, from the Ministry of Agriculture's
household consumption panel (MAPA, "Panel de consumo alimentario en hogares"), copied from the panel's Excel file
by src/build_prices.py. source = "estimate": the team's estimate, only where the panel has no matching food
(tofu, quinoa, fresh herbs...). Every price keeps its source, so the app can say which figures are estimates.
"""
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "data" / "curated" / "prices_es.csv"
FALLBACK_EUR_PER_KG = 3.29  # MAPA panel, all food and drink, 2025
MAPA_PERIOD = "2025 national averages"
SOURCE_LABELS = {
    "mapa": f"Ministry of Agriculture household panel ({MAPA_PERIOD})",
    "estimate": "EcoSwap estimate (no matching panel food)",
}


def load_rules(path: Path = RULES) -> pd.DataFrame:
    rules = pd.read_csv(path, dtype=str, keep_default_na=False)
    rules["eur_per_kg"] = rules["eur_per_kg"].astype(float)
    rules["regex"] = [re.compile(p, re.I) if p else None for p in rules["pattern"]]
    return rules


def _rule_for(name: str, subgroup: str, rules: pd.DataFrame):
    for rule in rules.itertuples():
        if rule.subgroup and rule.subgroup != subgroup:
            continue
        if rule.regex is not None and not rule.regex.search(name):
            continue
        return rule
    return None


def price_table(foods: pd.DataFrame, rules: pd.DataFrame | None = None) -> pd.DataFrame:
    """eur_per_kg, price_item and price_source for each food (indexed like foods)."""
    rules = load_rules() if rules is None else rules
    records = []
    for code, food in foods.iterrows():
        rule = _rule_for(str(food["name"]), str(food["subgroup"]), rules)
        if rule is None:
            records.append((code, FALLBACK_EUR_PER_KG, "all food (average)", "mapa"))
        else:
            records.append((code, rule.eur_per_kg, rule.item, rule.source))
    return pd.DataFrame(records, columns=["code", "eur_per_kg", "price_item", "price_source"]).set_index("code")


def cost(grams: float | None, code: str | None, prices: pd.DataFrame) -> float | None:
    """Estimated € for `grams` of the food, or None when either is unknown."""
    if grams is None or code is None or code not in prices.index or pd.isna(grams):
        return None
    return float(grams) / 1000 * float(prices.at[code, "eur_per_kg"])
