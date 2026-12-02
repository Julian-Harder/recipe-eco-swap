"""Read a product barcode (EAN-13, EAN-8, UPC-A, UPC-E) from a photo, for the Open Food Facts lookup in the app.

    codes = read_barcodes(photo_bytes)   # ["5000159484695"], [] when no barcode could be read

Uses OpenCV's barcode detector (opencv-python-headless, no system libraries needed, so it installs on Streamlit
Community Cloud). It is picky: it can miss a barcode in a perfectly sharp image and find it once the image is
slightly blurred, and phone photos come in many sizes and orientations. So each photo is tried in a few variants
(sizes, a light blur, turned a quarter) and the first ones that give a code are kept.

Only codes with a correct check digit are returned, so a misread does not look up somebody else's product.
"""
import io

import numpy as np

# Pillow and OpenCV are imported inside the functions that need them, so the check-digit helpers (and their tests)
# work without them.

PRODUCT_FORMATS = {"EAN_13", "EAN_8", "UPC_A", "UPC_E"}
MAX_SIDES = (1280, 800, 1920)  # a phone photo is ~4000 px wide; the detector works best around 1000 px
BLURS = (0, 1.0, 2.0)
ANGLES = (0, 90)

_detector = None


def _get_detector():
    global _detector
    if _detector is None:
        import cv2  # imported here so the rest of the app runs without OpenCV

        _detector = cv2.barcode.BarcodeDetector()
    return _detector


def valid_gtin(code: str) -> bool:
    """True for an 8, 12 or 13 digit product code (EAN-8, UPC-A, EAN-13) whose last digit is the right check digit."""
    if not code.isdigit() or len(code) not in (8, 12, 13):
        return False
    digits = [int(d) for d in code]
    body, check = digits[:-1], digits[-1]
    # Weights 3, 1, 3, 1... from the right of the body (the digit next to the check digit weighs 3).
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def upc_e_to_upc_a(code: str) -> str:
    """Expand an 8-digit UPC-E code to its 12-digit UPC-A form (what Open Food Facts uses)."""
    s, d, check = code[0], code[1:7], code[7]
    last = d[5]
    if last in "012":
        body = d[0:2] + last + "0000" + d[2:5]
    elif last == "3":
        body = d[0:3] + "00000" + d[3:5]
    elif last == "4":
        body = d[0:4] + "00000" + d[4]
    else:
        body = d[0:5] + "0000" + last
    return s + body + check


def _decode(rgb: np.ndarray) -> list[tuple[str, str]]:
    """One detector pass: [(code, format)]."""
    detector = _get_detector()
    bgr = np.ascontiguousarray(rgb[:, :, ::-1])
    if hasattr(detector, "detectAndDecodeWithType"):  # OpenCV >= 4.8
        ok, infos, types, _ = detector.detectAndDecodeWithType(bgr)
    else:  # older contrib builds
        ok, infos, types, _ = detector.detectAndDecode(bgr)
    if not ok:
        return []
    return [(str(i).strip(), str(t)) for i, t in zip(infos, types) if str(i).strip()]


def _clean(found: list[tuple[str, str]]) -> list[str]:
    codes = []
    for code, kind in found:
        kind = kind.upper().replace("-", "_")
        if kind not in PRODUCT_FORMATS and kind not in ("", "NONE"):
            continue
        if kind == "UPC_E" and len(code) == 8:
            code = upc_e_to_upc_a(code)
        if valid_gtin(code) and code not in codes:
            codes.append(code)
    return codes


def _variants(image):
    from PIL import ImageFilter

    for max_side in MAX_SIDES:
        scale = min(max_side / max(image.size), 3.0)  # shrink big photos, enlarge small crops (at most 3x)
        sized = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))))
        for blur in BLURS:
            blurred = sized.filter(ImageFilter.GaussianBlur(blur)) if blur else sized
            for angle in ANGLES:
                yield blurred.rotate(angle, expand=True, fillcolor="white") if angle else blurred


def read_barcodes(data) -> list[str]:
    """Product codes found in a photo (bytes, a file-like object or a PIL image), best first; [] if none.

    Raises ValueError when the data is not an image.
    """
    from PIL import Image, ImageOps

    if isinstance(data, Image.Image):
        image = data
    else:
        raw = data.getvalue() if hasattr(data, "getvalue") else data
        try:
            image = Image.open(io.BytesIO(raw))
            image.draft("RGB", (max(MAX_SIDES), max(MAX_SIDES)))  # JPEG: decode at reduced size, much faster
            image.load()
        except Exception as exc:
            raise ValueError("not an image") from exc
    image = ImageOps.exif_transpose(image).convert("RGB")  # phone photos are often stored sideways
    for variant in _variants(image):
        codes = _clean(_decode(np.asarray(variant)))
        if codes:
            return codes
    return []
