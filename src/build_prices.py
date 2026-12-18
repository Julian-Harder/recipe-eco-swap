"""Refresh the prices in data/curated/prices_es.csv from the Ministry of Agriculture household panel.

    python src/build_prices.py data/raw/mapa_panel_2025.xlsx

The panel ("Panel de consumo alimentario en hogares", MAPA) records what a sample of Spanish households pays for
each food. Its yearly Excel file has a PRECIO sheet with the average price per kg or litre for about 700 foods,
nationally (T.ESPAÑA) and by region. Download it from
https://www.mapa.gob.es/es/alimentacion/temas/consumo-tendencias/panel-de-consumo-alimentario/series-anuales
("Datos anuales", base censo INE 2021) into data/raw/ (not in git).

Each rule in prices_es.csv names its panel food in `mapa_product` (and which occurrence, because a few names such
as PIMIENTOS appear for fresh, canned and frozen). This script copies the national price into `eur_per_kg`, so
the numbers come from the file, not from typing. Rules without a panel food keep the team's estimate.
"""
import csv
import sys
from pathlib import Path

import pandas as pd

RULES = Path(__file__).resolve().parents[1] / "data" / "curated" / "prices_es.csv"


def panel_prices(path: Path) -> list[tuple[str, float]]:
    """(food, national €/kg) in sheet order. The national column is headed T.ESPAÑA."""
    sheet = pd.read_excel(path, sheet_name="PRECIO", header=None)
    header_row = next(i for i in range(10) if "T.ESPAÑA" in sheet.iloc[i].astype(str).str.strip().tolist())
    column = sheet.iloc[header_row].astype(str).str.strip().tolist().index("T.ESPAÑA")
    rows = sheet.iloc[header_row + 1:, [0, column]].dropna()
    return [(str(name).strip(), float(value)) for name, value in rows.itertuples(index=False)]


def lookup(prices: list[tuple[str, float]], product: str, occurrence: int) -> float:
    found = [value for name, value in prices if name == product]
    if len(found) < occurrence:
        raise KeyError(f"{product} (occurrence {occurrence}) is not in the panel file")
    return found[occurrence - 1]


def update(rules_path: Path, panel_path: Path) -> int:
    prices = panel_prices(panel_path)
    with rules_path.open(encoding="utf-8") as fh:
        rules = list(csv.DictReader(fh))
    changed = 0
    for rule in rules:
        if rule["mapa_product"]:
            value = round(lookup(prices, rule["mapa_product"], int(rule["mapa_occurrence"] or 1)), 2)
            changed += str(value) != rule["eur_per_kg"]
            rule.update(eur_per_kg=value, source="mapa")
    with rules_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rules[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rules)
    return changed


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(f"{update(RULES, Path(sys.argv[1]))} prices updated in {RULES}")
