"""Draw product barcodes and fake phone photos of them, so the scanner tests need no stored images.

The bar patterns follow the EAN/UPC standard (GS1): left-hand odd (L) and even (G) parity, right-hand (R) codes,
guard bars. A "photo" puts the barcode on a label against a background, tilts it, blurs it, adds noise and saves it
as a JPEG at phone size, which is closer to what users upload than a clean drawing.
"""
import io
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

L = {"0": "0001101", "1": "0011001", "2": "0010011", "3": "0111101", "4": "0100011",
     "5": "0110001", "6": "0101111", "7": "0111011", "8": "0110111", "9": "0001011"}
R = {k: "".join("1" if c == "0" else "0" for c in v) for k, v in L.items()}
G = {k: v[::-1] for k, v in R.items()}
PARITY = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"]


def bars(code: str) -> str:
    """The module pattern (1 = black) of an EAN-13 (13 digits), UPC-A (12) or EAN-8 (8) code."""
    if len(code) == 12:  # UPC-A is EAN-13 with a leading 0
        code = "0" + code
    if len(code) == 13:
        parity = PARITY[int(code[0])]
        left = "".join((L if parity[i] == "L" else G)[d] for i, d in enumerate(code[1:7]))
        right = "".join(R[d] for d in code[7:])
    elif len(code) == 8:
        left = "".join(L[d] for d in code[:4])
        right = "".join(R[d] for d in code[4:])
    else:
        raise ValueError(code)
    return "101" + left + "01010" + right + "101"


def draw(code: str, module: int = 3, height: int = 120) -> Image.Image:
    """A clean barcode with quiet zones."""
    pattern = bars(code)
    quiet = 11 * module
    img = Image.new("L", (len(pattern) * module + 2 * quiet, height + 20), 255)
    d = ImageDraw.Draw(img)
    for i, b in enumerate(pattern):
        if b == "1":
            d.rectangle([quiet + i * module, 10, quiet + (i + 1) * module - 1, 10 + height], fill=0)
    return img


def photo(code: str, seed: int = 0, size=(3024, 4032), tilt: float = 6.0, background=(120, 140, 110)) -> bytes:
    """A JPEG that looks roughly like a phone photo of a product with the barcode on it."""
    rnd = random.Random(seed)
    label = draw(code, module=rnd.choice([3, 4, 5])).convert("RGB")
    label = label.resize((label.width * 3, label.height * 3), Image.NEAREST)  # the barcode fills part of the frame
    label = label.rotate(rnd.uniform(-tilt, tilt), expand=True, fillcolor=(255, 255, 255))
    canvas = Image.new("RGB", size, background)
    canvas.paste(label, (rnd.randint(0, max(0, size[0] - label.width)), rnd.randint(0, max(0, size[1] - label.height))))
    canvas = canvas.filter(ImageFilter.GaussianBlur(rnd.uniform(1.0, 3.0)))
    arr = np.asarray(canvas).astype(np.int16) + np.random.default_rng(seed).normal(0, 6, (size[1], size[0], 3)).astype(np.int16)
    canvas = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    out = io.BytesIO()
    canvas.save(out, "JPEG", quality=80)
    return out.getvalue()
