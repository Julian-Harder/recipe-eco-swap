"""Read and review printed recipe text from JPEG, PNG, or WebP photos."""

import csv
import io
import os
import re
import subprocess
from dataclasses import dataclass

from parse import parse_line

IMAGE_EXTENSIONS = ("jpg", "jpeg", "png", "webp")
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 24_000_000
MIN_WORD_CONFIDENCE = 75

INGREDIENTS = re.compile(r"ingredients(?:\s*\([^)]*\))?\s*[:.]?", re.I)
END_SECTION = re.compile(r"(?:directions|method|preparation|instructions|how to make|nutrition(?: facts)?|equipment)"
                         r"(?:\s*[:.]\s*.*)?", re.I)
RECIPE_NOTE = re.compile(r"(?:for the\s+.+|(?:prep time|cook time|total time)\s*:.*"
                         r"|\d+\s*(?:min(?:ute)?s?|hours?|hrs?)\s*\.?)", re.I)
SERVINGS = re.compile(r"(?:(?:serves|servings)\s*:?\s*(\d+)(?:\s+(?:servings|people|portions))?"
                      r"|(\d+)\s+(?:servings|portions))\s*\.?", re.I)
BULLET = re.compile(r"^\s*[-–—•●◦*]\s+")
AMOUNT_RANGE = re.compile(r"^\d+(?:[.,]\d+)?\s*(?:to\s+|[-–—]\s*)\d", re.I)
BARCODE = re.compile(r"(?:[0-9]{8}|[0-9]{12,14})")


class ScanError(ValueError):
    """The scan could not be completed. The message is suitable for the user."""


@dataclass(frozen=True)
class TextLine:
    text: str
    low_confidence: bool = False


@dataclass(frozen=True)
class IngredientLine:
    text: str
    needs_review: bool


@dataclass(frozen=True)
class RecipeScan:
    ingredients: tuple[IngredientLine, ...]
    servings: int | None
    text: str


def open_scan_photo(data: bytes, max_dimension: int):
    """Prepare a bounded, upright RGB photo for OCR or barcode scanning."""
    from PIL import Image, ImageOps

    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ScanError("Choose a photo under 10 MB.")
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ScanError("The photo is over 24 megapixels. Crop it and try again.")
            image.draft("RGB", (max_dimension, max_dimension))
            oriented = ImageOps.exif_transpose(image)
            oriented.thumbnail((max_dimension, max_dimension))
            if "A" in oriented.getbands() or "transparency" in oriented.info:
                foreground = oriented.convert("RGBA")
                background = Image.new("RGBA", foreground.size, "white")
                oriented = Image.alpha_composite(background, foreground)
            return oriented.convert("RGB")
    except (OSError, Image.DecompressionBombError) as exc:
        raise ScanError("That photo could not be opened. Try a clear JPEG, PNG, or WebP.") from exc


def _read_tsv(output: str) -> list[TextLine]:
    """Merge Tesseract words into lines and retain their weakest word confidence."""
    groups = {}
    rows = csv.DictReader(io.StringIO(output), delimiter="\t", quoting=csv.QUOTE_NONE)
    for row in rows:
        if row.get("level") != "5" or not (word := (row.get("text") or "").strip()):
            continue
        line = tuple(row[key] for key in ("page_num", "block_num", "par_num", "line_num"))
        groups.setdefault(line, []).append((word, float(row["conf"])))
    return [TextLine(" ".join(word for word, _ in words),
                     any(score < MIN_WORD_CONFIDENCE for _, score in words))
            for words in groups.values()]


def _read_printed_text(data: bytes) -> list[TextLine]:
    image = open_scan_photo(data, max_dimension=2400).convert("L")
    encoded = io.BytesIO()
    image.save(encoded, format="PNG")
    try:
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6", "tsv"],
            input=encoded.getvalue(), capture_output=True, check=True, timeout=15,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        )
    except FileNotFoundError as exc:
        raise ScanError("Recipe photo reading requires Tesseract and its English language data.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ScanError("Reading the photo took too long. Crop it to the ingredients and try again.") from exc
    except subprocess.CalledProcessError as exc:
        if b"Failed loading language" in exc.stderr:
            raise ScanError("The recipe reader requires Tesseract’s English language data.") from exc
        raise ScanError("The recipe reader could not process this photo. Try a sharper crop.") from exc
    return _read_tsv(result.stdout.decode("utf-8", errors="replace"))


def ingredient_fields(line: str) -> dict:
    """Check OCR text with the calculator's parser before handing any lines to it."""
    if AMOUNT_RANGE.match(line):
        raise ScanError(f"Choose one amount from the range in “{line}”.")
    try:
        return parse_line(line)
    except (ValueError, TypeError, ArithmeticError) as exc:
        raise ScanError(f"Check the quantity in “{line}”.") from exc


def _review_recipe(lines: list[TextLine]) -> RecipeScan:
    ingredients = []
    servings = None
    has_heading = any(INGREDIENTS.fullmatch(line.text) for line in lines)
    in_ingredients = not has_heading
    for line in lines:
        if match := SERVINGS.fullmatch(line.text):
            count = int(match.group(1) or match.group(2))
            if not line.low_confidence and 1 <= count <= 50:
                servings = count
            continue
        if INGREDIENTS.fullmatch(line.text):
            in_ingredients = True
            continue
        if END_SECTION.fullmatch(line.text):
            in_ingredients = False
        if not in_ingredients or RECIPE_NOTE.fullmatch(line.text):
            continue
        text = BULLET.sub("", line.text)
        try:
            fields = ingredient_fields(text)
        except ScanError:
            fields = {"name": text, "grams": None}
        if has_heading or BULLET.match(line.text) or fields["grams"] is not None or text[:1].isdigit():
            missing_measure = fields["grams"] is None or not fields["name"]
            ingredients.append(IngredientLine(text, line.low_confidence or missing_measure))
    return RecipeScan(tuple(ingredients), servings, "\n".join(line.text for line in lines))


def scan_recipe(data: bytes) -> RecipeScan:
    """Extract candidate ingredient lines from a printed photo for human review."""
    return _review_recipe(_read_printed_text(data))


def normalize_barcode(value: str) -> str | None:
    """Allow spaces or hyphens when entering a retail code and preserve leading zeros."""
    digits = re.sub(r"[\s-]", "", value)
    return digits if BARCODE.fullmatch(digits) else None
