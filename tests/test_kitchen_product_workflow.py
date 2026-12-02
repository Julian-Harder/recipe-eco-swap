"""Exercise the two-product shopping comparison through Streamlit."""
from datetime import date

import pytest
import requests

from shopping_products import PriceObservation


FIRST = "3017620422003"
SECOND = "5601009974516"


def shopping_page():
    from kitchen_ui import render_shopping

    row = {"id": "ingredient-1", "line": "2 tbsp olive oil", "name": "olive oil", "quantity": 2.0, "unit": "tbsp"}
    render_shopping([row], [row], 4)


def test_two_product_comparison_keeps_available_price_when_one_lookup_fails(monkeypatch):
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    import kitchen_ui

    products = {
        FIRST: {"code": FIRST, "product_name": "Olive oil A", "product_quantity": 500, "product_quantity_unit": "ml"},
        SECOND: {"code": SECOND, "product_name": "Olive oil B", "eco_grade": "b", "co2_total_kg_per_kg": 2.5},
    }
    calls = []

    def search(query, *, page_size):
        calls.append(("search", query, page_size))
        return list(products.values())

    def details(code):
        calls.append(("details", code))
        return products[code]

    def prices(code):
        calls.append(("prices", code))
        if code == SECOND:
            raise requests.Timeout("unavailable")
        return [PriceObservation(700, 5.2, "EUR", date(2026, 9, 1), "Barcelona, Spain", False)]

    monkeypatch.setattr(kitchen_ui, "search_products", search)
    monkeypatch.setattr(kitchen_ui, "get_product", details)
    monkeypatch.setattr(kitchen_ui, "_prices", prices)
    app = AppTest.from_function(shopping_page).run()
    assert not app.exception and not calls

    next(button for button in app.button if button.label == "Find products").click().run()
    assert not app.exception
    assert calls == [("search", "olive oil", 5)]
    app.multiselect[0].set_value([FIRST, SECOND])
    next(button for button in app.button if button.label == "Show recorded prices").click().run()
    assert not app.exception
    assert calls == [("search", "olive oil", 5), ("details", FIRST), ("prices", FIRST),
                     ("details", SECOND), ("prices", SECOND)]
    assert any("5.20 EUR" in block.value and "2026-09-01" in block.value and "Barcelona" in block.value
               for block in app.markdown)
    assert any("Pack size: 500 ml" == line.value for line in app.text)
    assert any("Green-Score B" in line.value and "2.50 kg CO₂e/kg" in line.value for line in app.caption)
    assert any("temporarily unavailable" in notice.value for notice in app.info)

    app.number_input[0].set_value(8).run()
    assert not app.exception
    assert len(calls) == 5
    assert any("5.20 EUR" in block.value for block in app.markdown)

    app.multiselect[0].set_value([])
    next(button for button in app.button if button.label == "Show recorded prices").click().run()
    assert not app.exception
    assert len(calls) == 5
    assert not any("5.20 EUR" in block.value for block in app.markdown)
