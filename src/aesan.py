"""Read product details from the public Spanish AESAN alert pages."""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit

import requests

from recalls import GTIN


SITE = "https://www.aesan.gob.es"
INDEX = f"{SITE}/alertas/buscador-alertas"
RECENT_LIMIT = 20
NOTICE_PATH = re.compile(r"/(?:es/)?alertas/[0-9]{4}_[0-9]+(?:_[a-z0-9_-]+)?/?", re.I)
LINE_TAGS = {"br", "p", "li", "div", "h1", "h2", "h3", "tr", "ul"}
PRODUCT_FIELDS = (
    ("product", r"(?:nombre|denominaci[oó]n) (?:del producto|comercial)|producto"),
    ("brand", r"marcas?(?: comercial(?:es)?)?(?: del producto)?|nombre de la marca"),
    ("supplier", r"fabricad[oa]s? para|distribuid[oa]s? por|fabricante|operador"),
    ("batch", r"n[uú]meros? de lotes?|lotes?(?: afectados?)?|identificaci[oó]n del lote"),
    ("date", r"fechas? de (?:caducidad|consumo preferente)"),
    ("barcode", r"GTIN\s*/\s*EAN|EAN\s*/\s*GTIN|GTIN(?:-1[234])?|EAN(?:-1[34])?|c[oó]digos? de barras"),
)
FIELD_PATTERN = re.compile(
    r"^(?:" + "|".join(f"(?P<{key}>{pattern})" for key, pattern in PRODUCT_FIELDS) +
    r")\s*:\s*(?P<value>.*)$",
    re.I,
)
SUPPLIER_LINE = re.compile(r"^(?:fabricad[oa]s? para|distribuid[oa]s? por)\s+(.+)$", re.I)


class AlertPage(HTMLParser):
    def __init__(self, html: str):
        super().__init__(convert_charrefs=True)
        self.main = False
        self.heading = False
        self.skip = False
        self.links = []
        self.title = []
        self.content = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == "main":
            self.main = True
        if not self.main:
            return
        if tag in {"script", "style"}:
            self.skip = True
        if tag in LINE_TAGS:
            self.content.append("\n")
        if tag == "h1":
            self.heading = True
        if tag == "a":
            self.links.append(dict(attrs).get("href") or "")

    def handle_endtag(self, tag):
        if tag in LINE_TAGS:
            self.content.append("\n")
        if tag == "h1":
            self.heading = False
        if tag in {"script", "style"}:
            self.skip = False
        if tag == "main":
            self.main = False

    def handle_data(self, data):
        if self.main and not self.skip:
            self.content.append(data)
            if self.heading:
                self.title.append(data)


def _read(url: str) -> str:
    response = requests.get(url, headers={"User-Agent": "EcoSwap/1.0 (food recall lookup)"}, timeout=6)
    response.raise_for_status()
    return response.content.decode("utf-8-sig")


def _barcode_ids(value: str) -> list[str]:
    # Accept only explicitly labelled, standalone GTINs. Dates and lot identifiers are not barcodes.
    codes = []
    for token in re.split(r"[,;/\s]+", value):
        code = token.strip(".()")
        if GTIN.fullmatch(code) and int(code):
            codes.append(code)
        elif code.casefold() not in {"", "y", "o", "e"}:
            break
    return list(dict.fromkeys(codes))


def parse_notice(html: str, url: str) -> dict:
    page = AlertPage(html)
    title = " ".join("".join(page.title).split())
    text = "".join(page.content)
    date = re.search(r"calendar_today\s*(\d{2}/\d{2}/\d{4})\b", text)
    if not title or not date:
        raise ValueError("AESAN notice layout not recognised")
    published = datetime.strptime(date[1], "%d/%m/%Y").date().isoformat()

    # Each labelled product starts a new block for its brands, lots and barcodes.
    products = []
    current = None
    for raw_line in text.splitlines():
        line = " ".join(raw_line.split()).lstrip("•·- ")
        field = FIELD_PATTERN.match(line)
        supplier = SUPPLIER_LINE.match(line)
        if field:
            kind = next(key for key, _ in PRODUCT_FIELDS if field[key])
            value = field["value"].strip()
        elif supplier:
            kind, value = "supplier", supplier[1].strip()
        else:
            continue
        if not value:
            continue
        if kind == "product":
            current = {"product": value, "brand": "", "supplier": "", "batches": [], "barcodes": []}
            products.append(current)
        elif current is None:
            continue
        elif kind == "barcode":
            current["barcodes"].extend(_barcode_ids(value))
        elif kind in {"brand", "supplier"}:
            current[kind] = value
        else:
            current["batches"].append(f"Date ({field[kind]}): {value}" if kind == "date" else value)

    return {"title": title, "published": published, "url": url, "products": products}


def recent_notices() -> tuple[list[dict], int]:
    page = AlertPage(_read(INDEX))
    paths = []
    for href in page.links:
        link = urlsplit(href)
        if link.netloc in {"", "aesan.gob.es", "www.aesan.gob.es"} and NOTICE_PATH.fullmatch(link.path):
            paths.append(link.path.removeprefix("/es").rstrip("/"))
    urls = [SITE + path for path in list(dict.fromkeys(paths))[:RECENT_LIMIT]]
    if not urls:
        raise ValueError("AESAN alert index layout not recognised")

    notices = []
    failures = 0
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(_read, url) for url in urls]
        for url, future in zip(urls, futures):
            try:
                notices.append(parse_notice(future.result(), url))
            except (requests.RequestException, OSError, ValueError):
                failures += 1
    if not notices:
        raise ValueError("AESAN alert details unavailable")
    return notices, failures


def barcode_matches(notices: list[dict], barcode: str) -> list[dict]:
    if not GTIN.fullmatch(barcode) or not int(barcode):
        return []
    return [
        {**notice, "products": matched}
        for notice in notices
        if (matched := [product for product in notice["products"]
                        if any(int(code) == int(barcode) for code in product["barcodes"])])
    ]
