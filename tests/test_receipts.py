"""Receipts: line parsing in three chains' layouts, the Spanish dictionary, weights, and (when installed) OCR."""
import datetime as dt
import shutil
from pathlib import Path

import pandas as pd
import pytest

from conftest import ROOT
from prices import price_table
from receipts import TERMS, load_terms, lookup, match_items, pack_grams, parse_receipt, plain

RECEIPTS = ROOT / "data" / "eval" / "receipts"


def read(name):
    return parse_receipt((RECEIPTS / f"{name}.txt").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def prices(foods):
    return price_table(foods)


def test_mercadona_layout_weight_on_next_line():
    scan = read("mercadona_style")
    assert scan.store == "Mercadona" and scan.date == dt.date(2026, 12, 18) and scan.total == 47.71
    assert len(scan.items) == 14
    eggs = next(i for i in scan.items if "HUEVOS" in i.description)
    assert eggs.quantity == 2 and eggs.price == 4.70          # quantity, unit price and line price
    banana = next(i for i in scan.items if i.description == "PLATANO")
    assert banana.weight_kg == pytest.approx(1.084) and banana.price == 2.16
    assert not any("TOTAL" in i.description or "TARJETA" in i.description for i in scan.items)


def test_lidl_layout_weight_on_same_line_tax_letters_and_item_discount():
    scan = read("lidl_style")
    assert scan.store == "Lidl" and scan.date == dt.date(2026, 12, 15) and scan.total == 30.30
    assert len(scan.items) == 14
    assert scan.items[0].description == "PLATANOS" and scan.items[0].weight_kg == pytest.approx(1.234)
    tomato = next(i for i in scan.items if "TOMATE FRITO" in i.description)
    assert tomato.quantity == 2 and tomato.price == 1.78
    butter = next(i for i in scan.items if "MANTEQUILLA" in i.description)
    assert butter.price == pytest.approx(2.09)                  # the discount line below it
    assert sum(i.price for i in scan.items) == pytest.approx(scan.total)


def test_carrefour_layout_receipt_discount_is_not_an_item_discount():
    scan = read("carrefour_style")
    assert scan.store == "Carrefour" and scan.date == dt.date(2026, 12, 11) and scan.total == 39.88
    hake = next(i for i in scan.items if "MERLUZA" in i.description)
    assert hake.weight_kg == pytest.approx(0.512)
    assert next(i for i in scan.items if "CAFE" in i.description).price == 2.85
    assert sum(i.price for i in scan.items) == pytest.approx(scan.total + 1.00)


def test_dictionary_codes_exist_and_terms_compile(foods):
    terms = pd.read_csv(TERMS, dtype=str, keep_default_na=False)
    assert set(terms["kind"]) == {"food", "nonfood"}
    assert all(code in foods.index for code in terms["agribalyse_code"] if code)
    assert len(load_terms()) == len(terms)


@pytest.mark.parametrize("text, english", [
    ("PECH. POLLO FILETES", "chicken breast"),
    ("PECHUGA PAVO LONCHAS", "cooked turkey slices"),
    ("CARNE PICADA VACUNO", "minced beef"),
    ("AOVE HACENDADO 1L", "olive oil"),
    ("PLÁTANO", "banana"),
    ("PASTA DIENTES", "personal care"),     # not dried pasta
    ("NATILLAS", None),                      # not cream
    ("SALMON AHUMADO", "smoked salmon"),
])
def test_lookup(text, english):
    found = lookup(text)
    assert (found[0] if found else None) == english


def test_pack_sizes():
    assert pack_grams("LECHE SEMI 6X1L") == 6000
    assert pack_grams("AGUA 6X1,5L") == 9000
    assert pack_grams("ATUN CLARO 3X80G") == 240
    assert pack_grams("CARNE PICADA 5006") == 500      # OCR read the G as a 6
    assert pack_grams("QUESO 2016") is None
    assert pack_grams("PIMIENTO ROJO") is None


def test_weights_and_kinds(foods, prices):
    items = {i.description: i for i in match_items(read("mercadona_style").items, foods, prices)}
    assert items["LECHE SEMI 6X1L"].grams == 6000 and items["LECHE SEMI 6X1L"].weight_source == "pack size on the receipt"
    assert items["HUEVOS FRESCOS L 12 UDS"].grams == 2 * 12 * 60
    assert items["PLATANO"].grams == pytest.approx(1084)
    salmon = items["SALMON FRESCO"]
    assert salmon.weight_source == "estimated from the price"
    assert salmon.grams == pytest.approx(7.80 / prices.at["26036", "eur_per_kg"] * 1000, rel=0.01)
    assert items["DETERGENTE LIQUIDO"].kind == "nonfood" and items["DETERGENTE LIQUIDO"].grams is None
    assert not items["PECHUGA POLLO FILETES"].needs_review


def test_unknown_line_goes_to_the_matcher_and_is_flagged(foods):
    class Matcher:
        def match_food(self, name):
            assert name == "kombucha jengibre"
            return "18430", 0.6

    item = match_items(parse_receipt("1 KOMBUCHA JENGIBRE HACENDADO 500G 1,80").items, foods, None, Matcher())[0]
    assert item.food_code == "18430" and item.needs_review and item.grams == 500


def test_evaluation_set_accuracy(foods):
    from evaluate_receipts import evaluate
    from match import KeywordMatcher

    with_dictionary = evaluate(KeywordMatcher(), foods, True)
    alone = evaluate(KeywordMatcher(), foods, False)
    assert with_dictionary["found"] == with_dictionary["lines"]
    assert with_dictionary["accuracy"] >= 0.9 > alone["accuracy"] + 0.5


def test_plain():
    assert plain("Plátano canario ñ") == "PLATANO CANARIO N"


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="needs Tesseract")
def test_receipt_photo_is_read(tmp_path):
    from PIL import Image, ImageDraw, ImageFont

    from receipts import read_receipt_photo

    font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf")
    if not font_path.exists():
        pytest.skip("needs the DejaVu Sans Mono font")
    lines = (RECEIPTS / "mercadona_style.txt").read_text(encoding="utf-8").splitlines()
    font = ImageFont.truetype(str(font_path), 22)
    image = Image.new("L", (620, 30 * len(lines) + 40), 250)
    draw = ImageDraw.Draw(image)
    for i, line in enumerate(lines):
        draw.text((20, 20 + 30 * i), line, fill=20, font=font)
    path = tmp_path / "receipt.png"
    image.rotate(1.0, expand=True, fillcolor=250).save(path)
    scan = parse_receipt(read_receipt_photo(path.read_bytes()))
    assert scan.total == 47.71 and len(scan.items) >= 12
