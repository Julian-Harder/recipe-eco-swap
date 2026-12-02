"""Build data/index/nutrients.csv: nutrition per 100 g for every food in data/index/foods.csv.

The values come from CIQUAL (ANSES), the French food composition table, joined on each food's CIQUAL code,
like the calories in foods.csv. CIQUAL 2025 first; for a value it lacks, CIQUAL 2020.
foods.csv and the matcher are not touched: this is a separate table, read by src/health.py.

Needs the CIQUAL downloads listed in the README (data/raw/ciqual/). The output is committed, so the app
runs without them. Run from the project root:
    python src/build_nutrients.py
"""
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
FOODS = ROOT / "data" / "index" / "foods.csv"
OUT = ROOT / "data" / "index" / "nutrients.csv"
CIQUAL_FILES = [  # newest first; older tables only fill values the newer one lacks
    ROOT / "data" / "raw" / "ciqual" / "CIQUAL2025_ENG_2025_11_03.csv",
    ROOT / "data" / "raw" / "ciqual" / "CIQUAL2020_ENG_2020_07_07.csv",
]

# Our column -> how to find the CIQUAL column (its name, with "/" and spaces normalised).
COLUMNS = {
    "kcal": r"^Energy, Regulation EU No 1169 2011 \(kcal 100g\)$",
    "fat_g": r"^Fat \(g 100g\)$",
    "satfat_g": r"^FA saturated \(g 100g\)$",
    "sugars_g": r"^Sugars \(g 100g\)$",
    "salt_g": r"^Salt \(g 100g\)$",
    "fibre_g": r"^Fibres \(g 100g\)$",
    "protein_g": r"^Protein \(g 100g\)$",
}


def number(value) -> float | None:
    """CIQUAL values look like '12,3', '< 0,5', 'traces' or '-'.

    '< x' is read as x (an upper bound: for fat, sugar and salt it errs on the side of caution);
    'traces' is 0; '-' (not measured) is missing.
    """
    if pd.isna(value):
        return None
    value = str(value).strip().lower()
    if value.startswith("trace"):
        return 0.0
    value = value.replace(",", ".").lstrip("<").strip()
    try:
        return float(value)
    except ValueError:
        return None


def load_ciqual(path: Path) -> pd.DataFrame:
    """One row per CIQUAL code, our column names, numbers as floats."""
    df = pd.read_csv(path, sep="\t", dtype=str)
    df.columns = [re.sub(r"\s+", " ", c.replace("/", " ")).strip() for c in df.columns]
    out = pd.DataFrame({"ciqual_code": df["alim_code"].str.strip()})
    for ours, pattern in COLUMNS.items():
        col = next(c for c in df.columns if re.match(pattern, c))
        out[ours] = df[col].map(number)
    return out.drop_duplicates("ciqual_code").set_index("ciqual_code")


def build() -> pd.DataFrame:
    foods = pd.read_csv(FOODS, dtype={"code": str, "ciqual_code": str})
    table = None
    for path in CIQUAL_FILES:
        if not path.exists():
            print(f"warning: {path.name} missing, skipping")
            continue
        ciqual = load_ciqual(path)
        table = ciqual if table is None else table.combine_first(ciqual)  # newer values win
    if table is None:
        raise SystemExit("No CIQUAL file found in data/raw/ciqual/ (see the README).")
    out = foods[["code", "ciqual_code"]].join(table, on="ciqual_code")
    out = out.drop(columns="ciqual_code")
    print(f"foods: {len(out)}")
    for col in COLUMNS:
        print(f"  {col:10} known for {int(out[col].notna().sum())}")
    return out


if __name__ == "__main__":
    table = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(OUT, index=False, float_format="%.4g")
    print(f"wrote {OUT.relative_to(ROOT)}")
