"""Read published French food recalls from the official RappelConso API."""

import re
from urllib.parse import urlsplit

import requests


API = "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets"
REGISTRY = "https://rappel.conso.gouv.fr/"
GTIN = re.compile(r"(?:[0-9]{8}|[0-9]{12,14})")
FOOD_TERMS = {
    "Aubergines": ("aubergine",),
    "Bananas": ("banane",),
    "Bovine fat": ("graisse bovine",),
    "Broccoli": ("brocoli",),
    "Chicken eggs": ("œuf", "oeuf"),
    "Cultivated fungi": ("champignon",),
    "Grapefruits": ("pamplemousse", "pomelo"),
    "Melons": ("melon",),
    "Sweet/bell peppers": ("poivron",),
    "Table grapes": ("raisin",),
    "Virgin olive oil": ("huile d'olive",),
    "Wheat": ("blé",),
}
FIELDS = ",".join((
    "numero_fiche", "date_publication", "libelle", "marque_produit",
    "modeles_ou_references", "identification_produits", "motif_rappel",
    "date_de_fin_de_la_procedure_de_rappel", "lien_vers_la_fiche_rappel",
))
DATE_LABELS = {
    "date limite de consommation": "Use by",
    "date de durabilité minimale": "Best before",
    "date de consommation recommandée": "Recommended use date",
}


def _batches(value, barcode: str | None) -> list[str]:
    # RappelConso documents GTIN$lot$date type$first date$last date.
    # The barcode index emits a pipe-delimited string. The notice index emits an array.
    lines = value.split("|") if isinstance(value, str) else value or []
    batches = []
    for line in lines:
        if not isinstance(line, str):
            continue
        code, lot, date_type, first, last = (line.split("$") + [""] * 5)[:5]
        if barcode and (not GTIN.fullmatch(code.strip()) or int(code) != int(barcode)):
            continue
        lot = lot.strip()
        dates = " to ".join(dict.fromkeys(value.strip() for value in (first, last) if value.strip()))
        if dates:
            dates = f"{DATE_LABELS.get(date_type, 'Date')}: {dates}"
        details = " · ".join(filter(None, (lot, dates)))
        if details:
            batches.append(details)
    return list(dict.fromkeys(batches))


def _records(dataset: str, where: str, limit: int, barcode: str | None = None) -> list[dict]:
    response = requests.get(f"{API}/{dataset}/records", params={
        "select": FIELDS,
        "where": f'categorie_produit = "alimentation" and ({where})',
        "order_by": "date_publication desc, numero_version desc",
        "limit": limit,
    }, timeout=5)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise ValueError("Invalid RappelConso response")

    recalls = {}
    for row in payload["results"]:
        if not isinstance(row, dict):
            raise ValueError("Invalid RappelConso record")
        url = row.get("lien_vers_la_fiche_rappel") or ""
        link = urlsplit(url)
        if link.scheme != "https" or link.netloc != "rappel.conso.gouv.fr" or not re.fullmatch(
            r"/fiche-rappel/[0-9]+/(?:interne|externe)/?", link.path, re.IGNORECASE
        ):
            continue
        reference = row.get("numero_fiche") or url
        recalls.setdefault(reference, {
            "product": (row.get("libelle") or row.get("modeles_ou_references") or "Food recall").replace("¤", " "),
            "brand": row.get("marque_produit") or "",
            "published": (row.get("date_publication") or "")[:10],
            "procedure_end": row.get("date_de_fin_de_la_procedure_de_rappel") or "",
            "reason": (row.get("motif_rappel") or "").replace("¤", " "),
            "batches": _batches(row.get("identification_produits"), barcode),
            "url": f"https://rappel.conso.gouv.fr{link.path}",
        })
    return list(recalls.values())


def recalls_for_barcode(barcode: str) -> list[dict]:
    if not GTIN.fullmatch(barcode) or int(barcode) == 0:
        return []
    # GTIN is a numeric index in RappelConso. The lot field may preserve leading zeros.
    return _records("rappelconso-v2-gtin-trie", f"gtin = {int(barcode)}", 100, barcode)


def pesticide_recalls_for_food(food_group: str) -> list[dict]:
    terms = FOOD_TERMS.get(food_group)
    if not terms:
        return []
    search = " or ".join(f'search(libelle, "{term}")' for term in terms)
    return _records("rappelconso-v2-gtin-espaces",
                    f'search(risques_encourus, "pesticides") and ({search})', 20)
