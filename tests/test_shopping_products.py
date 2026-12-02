from datetime import date

import pytest
import requests

from shopping_products import PRICES_API, get_recorded_prices


CODE = "3017620422003"


def observation(**changes):
    record = {
        "id": 123, "type": "PRODUCT", "product_code": CODE, "price": 4.05, "currency": "EUR",
        "date": "2026-10-19", "price_is_discounted": True,
        "location": {"osm_name": "Carrefour City", "osm_address_city": "Nancy", "osm_address_country": "France"},
    }
    record.update(changes)
    return record


class Response:
    def __init__(self, data, error=None):
        self.data = data
        self.error = error

    def raise_for_status(self):
        if self.error is not None:
            raise self.error

    def json(self):
        return self.data


def test_prices_are_dated_and_bound_to_the_exact_barcode():
    payload = {"items": [
        observation(id=122, date="2026-08-19", location=None),
        observation(product_code="1111111111111"),
        observation(type="RAW"),
        observation(date="unknown"),
        observation(price=float("nan")),
        observation(currency=None),
        observation(),
    ]}

    def get(url, *, params, headers, timeout):
        assert url == PRICES_API
        assert params["product_code"] == CODE and params["order_by"] == "-date"
        assert headers["User-Agent"] and timeout < 10
        return Response(payload)

    recent, older = get_recorded_prices(CODE, get=get)
    assert recent.amount == 4.05
    assert recent.currency == "EUR"
    assert recent.observed_on == date(2026, 10, 19)
    assert recent.discounted
    assert recent.location == "Carrefour City, Nancy, France"
    assert recent.source_url == "https://prices.openfoodfacts.org/prices/123"
    assert older.location == "Location unavailable"


def test_price_unavailable_distinguishes_empty_coverage_and_network_failure():
    assert get_recorded_prices(CODE, get=lambda *a, **k: Response({"items": []})) == []
    with pytest.raises(requests.HTTPError):
        get_recorded_prices(CODE, get=lambda *a, **k: Response({}, error=requests.HTTPError("503")))
    with pytest.raises(ValueError, match="unexpected"):
        get_recorded_prices(CODE, get=lambda *a, **k: Response({}))
