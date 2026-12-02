import io
import shutil

import pytest

from scanners import (IngredientLine, ScanError, TextLine, _read_tsv, _review_recipe, ingredient_fields,
                      normalize_barcode, open_scan_photo, scan_recipe)


def test_tesseract_words_are_grouped_without_losing_low_confidence():
    tsv = ("level\tpage_num\tblock_num\tpar_num\tline_num\tconf\ttext\n"
           "4\t1\t1\t1\t1\t-1\t\n"
           "5\t1\t1\t1\t1\t96\t200\n"
           "5\t1\t1\t1\t1\t97\tg\n"
           "5\t1\t1\t1\t1\t33\tpasta\n"
           "5\t1\t2\t1\t1\t91\tGarlic\n")
    assert _read_tsv(tsv) == [TextLine("200 g pasta", low_confidence=True), TextLine("Garlic")]


def test_ingredients_section_sets_servings_and_keeps_unmeasured_items_for_review():
    result = _review_recipe([
        TextLine("Tomato Pasta"), TextLine("Serves 3"), TextLine("Ingredients:"),
        TextLine("• 200 g spaghetti"), TextLine("2 tbsp olive oil", True), TextLine("Salt to taste"),
        TextLine("Directions: Boil water"), TextLine("Cook for 10 minutes."),
    ])
    assert result.servings == 3
    assert result.ingredients == (IngredientLine("200 g spaghetti", False), IngredientLine("2 tbsp olive oil", True),
                                  IngredientLine("Salt to taste", True))
    assert "Directions: Boil water" in result.text


def test_cropped_recipe_uses_amounts_and_preserves_uncertain_servings_in_transcript():
    result = _review_recipe([TextLine("Serves 8", True), TextLine("2 eggs"), TextLine("1/2 cup milk")])
    assert result.servings is None
    assert result.ingredients == (IngredientLine("2 eggs", False), IngredientLine("1/2 cup milk", False))
    assert result.text.startswith("Serves 8")


def test_missing_quantity_is_never_filled_in_and_broken_quantity_has_a_message():
    result = _review_recipe([TextLine("Ingredients"), TextLine("1/0 cup milk"), TextLine("Water")])
    assert result.ingredients == (IngredientLine("1/0 cup milk", True), IngredientLine("Water", True))
    with pytest.raises(ScanError, match="Check the quantity"):
        ingredient_fields("1/0 cup milk")
    assert ingredient_fields("Water")["quantity"] is None


def test_measured_range_requires_confirmation_and_cook_time_is_not_preselected():
    result = _review_recipe([TextLine("15 mins"), TextLine("2–3 cloves garlic")])
    assert result.ingredients == (IngredientLine("2–3 cloves garlic", True),)
    with pytest.raises(ScanError, match="Choose one amount"):
        ingredient_fields("2–3 cloves garlic")


@pytest.mark.parametrize("code, expected", [(" 03600-0291452 ", "036000291452"), ("04252614", "04252614"),
                                            ("3017620422003", "3017620422003"), ("3017xy", None), ("1", None)])
def test_manual_barcode_keeps_leading_zeros_and_checks_length(code, expected):
    assert normalize_barcode(code) == expected


def test_photo_loader_rejects_non_image():
    pytest.importorskip("PIL.Image")
    with pytest.raises(ScanError, match="photo could not be opened"):
        open_scan_photo(b"not a photo", 2400)


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract is a system dependency")
def test_ocr_extracts_ingredients_from_a_printed_recipe_photo():
    Image = pytest.importorskip("PIL.Image")
    ImageDraw = pytest.importorskip("PIL.ImageDraw")
    ImageFont = pytest.importorskip("PIL.ImageFont")
    image = Image.new("RGB", (850, 420), "white")
    drawing = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=38)
    drawing.multiline_text((35, 20), "Serves 4\nIngredients\n200 g pasta\n2 eggs\nInstructions\nBoil water",
                           fill="black", font=font, spacing=10)
    data = io.BytesIO()
    image.save(data, format="JPEG")
    result = scan_recipe(data.getvalue())
    assert result.servings == 4
    assert [line.text for line in result.ingredients] == ["200 g pasta", "2 eggs"]
