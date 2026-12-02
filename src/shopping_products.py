"""Dated price observations for packaged products identified by Open Food Facts."""

import math
import re
from dataclasses import dataclass
from datetime import date

import requests

from off_api import HEADERS


PRICES_HOME = "https://prices.openfoodfacts.org"
PRICES_API = f"{PRICES_HOME}/api/v1/prices"
BARCODE = re.compile(r"[0-9]{8,14}")


@dataclass(frozen=True)
class PriceObservation:
    record_id: int
    amount: float
    currency: str
    observed_on: date
    location: str
    discounted: bool

    @property
    def source_url(self) -> str:
        return f"{PRICES_HOME}/prices/{self.record_id}"


def _observation(item: dict, barcode: str) -> PriceObservation | None:
    if not isinstance(item, dict) or item.get("product_code") != barcode or item.get("type") != "PRODUCT":
        return None
    record_id, currency = item.get("id"), item.get("currency")
    if type(record_id) is not int or record_id <= 0 or not re.fullmatch(r"[A-Z]{3}", str(currency)):
        return None
    try:
        amount = float(item["price"])
        observed_on = date.fromisoformat(item["date"])
    except (ValueError, TypeError, KeyError, OverflowError):
        return None
    if not math.isfinite(amount) or amount < 0:
        return None
    location = item.get("location") or {}
    if not isinstance(location, dict):
        location = {}
    parts = dict.fromkeys(str(location[key]).strip() for key in
                         ("osm_name", "osm_address_city", "osm_address_country") if location.get(key))
    return PriceObservation(
        record_id, amount, currency, observed_on, ", ".join(parts) or "Location unavailable",
        item.get("price_is_discounted") is True,
    )


def get_recorded_prices(barcode: str, *, get=None) -> list[PriceObservation]:
    """Fetch a small number of dated observations for this exact barcode."""
    if not BARCODE.fullmatch(barcode):
        return []
    response = (get or requests.get)(
        PRICES_API, params={"product_code": barcode, "order_by": "-date", "size": 5},
        headers=HEADERS, timeout=8,
    )
    response.raise_for_status()
    payload = response.json()
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise ValueError("Open Prices returned an unexpected response.")
    observations = []
    for item in items:
        observation = _observation(item, barcode)
        if observation is not None:
            observations.append(observation)
    return sorted(observations, key=lambda observation: observation.observed_on, reverse=True)[:3]
