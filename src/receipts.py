"""Read a Spanish supermarket receipt into food items with a weight, a price and a matched food.

The steps, each one testable without a photo:
1. read_receipt_photo(): Tesseract OCR of the photo (Spanish language data when installed).
2. parse_receipt(text): receipt lines -> items (quantity, description, price, weight when the till printed one),
   plus the store, the date and the receipt total. Header, payment and tax lines are skipped.
3. match_items(items, ...): each description -> an Agribalyse food through data/curated/receipt_terms_es.csv,
   our dictionary of Spanish receipt words and abbreviations ("PECH. POLLO", "TOMATE TRITURADO", "AOVE").
   Descriptions the dictionary does not know are passed to the ingredient matcher, and the user reviews them.
4. The weight comes from, in order: the weight printed on the receipt ("0,456 kg x 2,99 €/kg"), the pack size in
   the description ("1L", "500G", "6X1L"), the price divided by the food's typical €/kg (src/prices.py), or a
   typical pack weight. The app shows which one was used, because a wrong weight is the largest error here.
"""
import io
import os
import re
import subprocess
import unicodedata
from dataclasses import dataclass, field, replace
import datetime as dt
from functools import lru_cache
from pathlib import Path

import pandas as pd

TERMS = Path(__file__).resolve().parents[1] / "data" / "curated" / "receipt_terms_es.csv"

PRICE = r"-?\d{1,4}[.,]\d{2}"
TAIL = r"\s*(?:€|EUR|E)?\s*\*?\s*[A-D]?\s*$"
ITEM = re.compile(
    rf"^(?:(?P<qty>\d{{1,2}})\s*(?:[xX*]\s*)?(?=[A-Z]))?(?P<desc>.*?[A-Z].*?)"
    rf"(?:\s+(?P<unit>{PRICE}))?\s+(?P<price>{PRICE}){TAIL}"
)
WEIGHT = re.compile(
    rf"(?P<kg>\d{{1,2}}[.,]\d{{1,3}})\s*KG\s*[xX*]?\s*(?P<per_kg>\d{{1,3}}[.,]\d{{2}})\s*(?:€|EUR)?\s*/\s*KG"
    rf"(?:\s+(?P<price>{PRICE}))?{TAIL}"
)
DISCOUNT = re.compile(r"\b(?:DTO|DESC|DESCUENTO|AHORRO|PROMO|OFERTA|CUPON|REBAJA)\b")
SKIP = re.compile(
    r"\b(?:SUBTOTAL|TOTAL|IVA|I\.V\.A|BASE|CUOTA|TARJETA|VISA|MASTERCARD|MAESTRO|EFECTIVO|CAMBIO|ENTREGADO|"
    r"DEVOLUCION|DEVUELTO|NIF|N\.I\.F|CIF|C\.I\.F|TEL|TELF|TELEFONO|FACTURA|SIMPLIFICADA|TICKET|OPERACION|CAJA|"
    r"CAJERO|CAJERA|ATENDIDO|GRACIAS|WWW|HTTP|HORA|FECHA|IMPORTE|DESCRIPCION|ARTICULOS?|UNIDADES|PUNTOS|SALDO|"
    r"AUTORIZACION|AUT|TERMINAL|COMERCIO|CONTACTLESS|PAGO|CLUB|SOCIO|VALIDO|CAMBIOS|S\.A|S\.L|AVDA|CALLE)\b"
)
TOTAL = re.compile(rf"^\s*TOTAL(?:\s+A\s+PAGAR|\s+COMPRA|\s*\(?€\)?)?\s*:?\s*(?P<price>{PRICE})\b")
DATE = re.compile(r"\b(?P<d>[0-3]?\d)[/.-](?P<m>[01]?\d)[/.-](?P<y>(?:20)?\d{2})\b")
STORES = ("MERCADONA", "CARREFOUR", "LIDL", "ALDI", "ALCAMPO", "EROSKI", "CONSUM", "BONPREU", "CONDIS", "CAPRABO",
          "HIPERCOR", "EL CORTE INGLES", "AHORRAMAS", "GADIS", "SUPERCOR", "SPAR", "DIA")
SIZE = re.compile(r"(?:(?P<count>\d{1,2})\s*[X*]\s*)?(?P<amount>\d+(?:[.,]\d+)?)\s*(?P<unit>KG|GRS?|G|LTS?|L|ML|CL)\b")
UNIT_GRAMS = {"KG": 1000, "G": 1, "GR": 1, "GRS": 1, "L": 1000, "LT": 1000, "LTS": 1000, "ML": 1, "CL": 10}
# OCR often reads the G of "500G" as a 6 ("5006"); a pack size is a round number, so "5006" means 500 g.
OCR_GRAMS = re.compile(r"\b(?P<count>\d{1,2}X)?(?P<amount>\d{2,4})6\b")
EGG_COUNT = re.compile(r"\b(?P<n>\d{1,2})\s*(?:UDS?|UNID(?:ADES)?|U)\b")
BRANDS = re.compile(r"\b(?:HACENDADO|BOSQUE VERDE|DELIPLUS|CARREFOUR|EL MERCADO|CLASSIC|ALIPENDE|MILBONA|"
                    r"BELBAKE|CRUSTI CROC|AUCHAN|EROSKI|BASIC|DIA|ALDI|LIDL|NUESTRA ALACENA|SELECCION)\b")
EGG_GRAMS = 60
MAX_PRICE = 500.0


@dataclass
class ReceiptItem:
    raw: str
    description: str
    quantity: int = 1
    price: float | None = None
    weight_kg: float | None = None
    # Filled in by match_items:
    kind: str = "food"
    english: str | None = None
    food_code: str | None = None
    grams: float | None = None
    weight_source: str | None = None
    needs_review: bool = False


@dataclass
class ReceiptScan:
    items: list[ReceiptItem] = field(default_factory=list)
    store: str | None = None
    date: dt.date | None = None
    total: float | None = None
    text: str = ""


def plain(text: str) -> str:
    """Upper case without accents: receipts are inconsistent about both ("PLÁTANO", "PLATANO")."""
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).upper()


def _money(value: str | None) -> float | None:
    return None if value is None else float(value.replace(",", "."))


def _date(text: str) -> dt.date | None:
    for m in DATE.finditer(text):
        year = int(m["y"]) + (2000 if len(m["y"]) == 2 else 0)
        try:
            found = dt.date(year, int(m["m"]), int(m["d"]))
        except ValueError:
            continue
        if 2000 <= found.year <= 2100:
            return found
    return None


def parse_receipt(text: str) -> ReceiptScan:
    """Receipt text -> items. Works line by line, so it does not depend on one chain's layout."""
    scan = ReceiptScan(text=text)
    lines = [re.sub(r"\s+", " ", plain(line)).strip() for line in text.splitlines()]
    scan.date = _date("\n".join(lines))
    head = " ".join(lines[:8])
    scan.store = next((s.title() for s in STORES if re.search(rf"\b{s}\b", head)), None)
    items_done = False  # after SUBTOTAL, a discount is for the whole receipt, not the last item
    for line in lines:
        if not line:
            continue
        if re.match(r"SUBTOTAL\b", line):
            items_done = True
            continue
        if (total := TOTAL.match(line)) and scan.total is None:
            scan.total = _money(total["price"])
            continue
        weight = WEIGHT.search(line)
        if weight:
            kg, per_kg = _money(weight["kg"]), _money(weight["per_kg"])
            price = _money(weight["price"]) if weight["price"] else round(kg * per_kg, 2)
            before = line[:weight.start()].strip()
            if re.search(r"[A-Z]{3}", before):  # "PLATANO 1,084 KG X 1,99 €/KG 2,16" on one line
                scan.items.append(ReceiptItem(line, re.sub(r"^\d{1,2}\s+", "", before), 1, price, kg))
            elif scan.items and scan.items[-1].weight_kg is None:  # weight printed under the item
                scan.items[-1].weight_kg = kg
                scan.items[-1].price = price
            continue
        if DISCOUNT.search(line):
            m = re.search(rf"({PRICE}){TAIL}", line)
            if m and not items_done and scan.items and scan.items[-1].price is not None:
                scan.items[-1].price = round(scan.items[-1].price - abs(_money(m.group(1))), 2)
            continue
        if SKIP.search(line) or items_done:
            continue
        m = ITEM.match(line)
        if m:
            price = _money(m["price"])
            if price is None or price <= 0 or price > MAX_PRICE:
                continue
            desc = m["desc"].strip(" .:-")
            if len(re.sub(r"[^A-Z]", "", desc)) < 3:
                continue
            scan.items.append(ReceiptItem(line, desc, int(m["qty"] or 1), price))
        elif re.fullmatch(r"(?:\d{1,2}\s+)?[A-Z][A-Z .,'%/&-]{2,}", line) and not re.search(r"\d{5}", line):
            # A weighed item: the description now, its weight and price on the next line.
            qty = re.match(r"(\d{1,2})\s+", line)
            scan.items.append(ReceiptItem(line, line[qty.end():] if qty else line, 1, None))
    scan.items = [item for item in scan.items if item.price is not None]
    return scan


@lru_cache(maxsize=1)
def load_terms(path: Path = TERMS) -> tuple:
    terms = pd.read_csv(path, dtype=str, keep_default_na=False)
    return tuple(
        (re.compile(rf"\b(?:{plain(row.term)})"), row.english, row.agribalyse_code or None,
         float(row.unit_grams) if row.unit_grams else None, row.kind)
        for row in terms.itertuples()
    )


def lookup(description: str, terms: tuple | None = None):
    """(english, agribalyse_code, unit_grams, kind) of the first dictionary term found, or None."""
    terms = load_terms() if terms is None else terms
    text = BRANDS.sub(" ", plain(description))
    for pattern, english, code, unit_grams, kind in terms:
        if pattern.search(text):
            return english, code, unit_grams, kind
    return None


def pack_grams(description: str) -> float | None:
    """Pack size in grams (1 l of a drink is taken as 1 kg): "LECHE SEMI 6X1L" -> 6000."""
    text = plain(description)
    if not SIZE.search(text):
        text = OCR_GRAMS.sub(lambda m: f"{m['count'] or ''}{m['amount']}G"
                             if int(m["amount"]) % 5 == 0 else m.group(0), text)
    m = None
    for m in SIZE.finditer(text):
        pass  # the last size on the line is the pack size ("ATUN 3X80G" -> the 3x80 g)
    if m is None:
        return None
    grams = float(m["amount"].replace(",", ".")) * UNIT_GRAMS[m["unit"]]
    return grams * int(m["count"] or 1) if 0 < grams <= 25_000 else None


def _weigh(item: ReceiptItem, english: str | None, code: str | None, unit_grams: float | None,
           prices: pd.DataFrame | None) -> tuple[float | None, str | None]:
    if item.weight_kg:
        return item.weight_kg * 1000, "weighed at the till"
    if english == "eggs" and (n := EGG_COUNT.search(plain(item.description))):
        return int(n["n"]) * EGG_GRAMS * item.quantity, "egg count on the receipt"
    if (pack := pack_grams(item.description)) is not None:
        return pack * item.quantity, "pack size on the receipt"
    if code is not None and prices is not None and code in prices.index and item.price:
        grams = item.price / float(prices.at[code, "eur_per_kg"]) * 1000
        if unit_grams:  # a price far from the typical pack suggests a discount or a multipack
            grams = min(max(grams, unit_grams * item.quantity / 4), unit_grams * item.quantity * 4)
        return round(grams), "estimated from the price"
    if unit_grams:
        return unit_grams * item.quantity, "typical pack weight"
    return None, None


def match_items(items: list[ReceiptItem], foods: pd.DataFrame, prices: pd.DataFrame | None = None,
                matcher=None, terms: tuple | None = None) -> list[ReceiptItem]:
    """Attach a food, a weight and a kind (food / nonfood) to each item. Returns new items."""
    matched = []
    for item in items:
        found = lookup(item.description, terms)
        english, code, unit_grams, kind = found if found else (None, None, None, "food")
        review = found is None
        if kind == "food" and code is None and matcher is not None:
            query = (english or BRANDS.sub(" ", plain(item.description))).lower()
            query = SIZE.sub(" ", query.upper()).lower().strip()
            guess, score = matcher.match_food(query)
            code, review = guess, True
        if code is not None and code not in foods.index:
            code = None
        grams, source = _weigh(item, english, code, unit_grams, prices) if kind == "food" else (None, None)
        matched.append(replace(item, kind=kind, english=english, food_code=code, grams=grams,
                               weight_source=source, needs_review=review or (kind == "food" and code is None)))
    return matched


# --- OCR -------------------------------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _languages() -> frozenset[str]:
    try:
        out = subprocess.run(["tesseract", "--list-langs"], capture_output=True, check=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return frozenset()
    return frozenset(line.strip() for line in out.stdout.decode(errors="replace").splitlines()[1:])


def read_receipt_photo(data: bytes) -> str:
    """OCR text of a receipt photo. Spanish language data is used when installed (packages.txt)."""
    from PIL import ImageOps

    from scanners import ScanError, open_scan_photo

    image = ImageOps.autocontrast(open_scan_photo(data, max_dimension=3000).convert("L"))
    if image.width < 1200:  # small photos of narrow receipts read better enlarged
        scale = 1200 / image.width
        image = image.resize((1200, int(image.height * scale)))
    encoded = io.BytesIO()
    image.save(encoded, format="PNG")
    languages = _languages()
    if not languages:
        raise ScanError("Receipt reading requires Tesseract on the app server.")
    lang = "spa" if "spa" in languages else "eng"
    try:
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", lang, "--psm", "4"], input=encoded.getvalue(),
            capture_output=True, check=True, timeout=30, env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        )
    except subprocess.TimeoutExpired as exc:
        raise ScanError("Reading the receipt took too long. Crop it to the item lines and try again.") from exc
    except subprocess.CalledProcessError as exc:
        raise ScanError("The receipt could not be read. Try a flatter, sharper photo.") from exc
    return result.stdout.decode("utf-8", errors="replace")
