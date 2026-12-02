"""Exercise the EcoSwap Streamlit entry point with a deterministic recipe response."""
import json
from pathlib import Path

import pytest

from conftest import ROOT


def test_discover_import_edit_and_reopen(monkeypatch, tmp_path):
    pytest.importorskip("streamlit")
    pytest.importorskip("altair")
    from streamlit.testing.v1 import AppTest

    import discovery_ui
    import match
    import recipe_search

    fixture = json.loads((Path(__file__).parent / "fixtures" / "mealdb_spaghetti.json").read_text())
    monkeypatch.setattr(recipe_search, "CACHE", tmp_path)

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"meals": fixture["meals"] if self.term in {"s", "spaghetti"} else None}

    def get(_url, params, **_kwargs):
        response = Response()
        response.term = next(iter(params.values()))
        return response

    def offline_matcher(_foods):
        raise OSError("Model is covered by the dedicated AI pipeline tests")

    def discover(query, **_kwargs):
        return recipe_search.discover_dishes(query, get=get)

    monkeypatch.setattr(match, "AIMatcher", offline_matcher)
    monkeypatch.setattr(discovery_ui, "discover_dishes", discover)
    app = AppTest.from_file(str(ROOT / "src" / "app.py"), default_timeout=15).run()
    assert not app.exception

    def click(label):
        next(button for button in app.button if button.label == label).click().run()
        assert not app.exception

    def navigate(page):
        app.session_state["next_page"] = page
        app.run()
        assert not app.exception

    click("Find a recipe")
    app.text_input(key=discovery_ui.QUERY_KEY).set_value("spegetthi")
    click("Find recipes")
    assert any("spaghetti" in message.value.lower() for message in app.info)
    app.button(key="use-meal-52770").click().run()
    assert not app.exception
    assert app.session_state.recipe["source"]["id"] == "52770"
    assert app.session_state.recipe["servings"] is None
    imported = app.session_state.recipe["rows"]
    assert len(imported) > 5
    assert any("bolognese" in widget.value.lower() for widget in app.text_input if widget.label == "Recipe name")

    first_grams = next(widget for widget in app.number_input if widget.label == "Grams")
    first_grams.set_value(800.0).run()
    assert not app.exception and app.session_state.recipe["rows"][0]["grams"] == 800.0
    assert any(metric.label == "Whole recipe" and "kg CO₂e" in metric.value for metric in app.metric)

    navigate("Shopping List")
    assert any("Shopping List" == header.value for header in app.header)
    navigate("My Cookbook")
    click("Save current recipe")
    click("Open recipe")
    assert app.session_state.recipe["rows"][0]["grams"] == 800.0
    assert any(widget.value == 800.0 for widget in app.number_input if widget.label == "Grams")


def test_live_barcode_preserves_manual_lookup_on_reruns(monkeypatch):
    pytest.importorskip("streamlit")
    pytest.importorskip("altair")
    from streamlit.testing.v1 import AppTest

    import off_api
    import scan_ui

    looked_up = []
    camera_event = {"code": "3017620422004", "at": 100, "format": "ean_13"}

    def get_product(code):
        looked_up.append(code)
        return {"code": code, "product_name": f"Test product {code}"}

    monkeypatch.setattr(scan_ui, "_live_scanner", lambda **kwargs: camera_event)
    monkeypatch.setattr(off_api, "get_product", get_product)
    app = AppTest.from_file(str(ROOT / "src" / "app.py"), default_timeout=15)
    app.session_state["next_page"] = "Find & Scan"
    app.run()
    app.radio(key="find_mode").set_value("Product barcode").run()
    source = next(widget for widget in app.radio if widget.label == "Barcode source")
    source.set_value("Live camera").run()
    assert not app.exception and not looked_up

    camera_event.update(code="3017620422003", at=101)
    app.run()
    assert not app.exception and looked_up[-1] == "3017620422003"
    assert app.text_input(key="product_scan_manual").value == "3017620422003"

    app.text_input(key="product_scan_manual").set_value("96385074")
    next(button for button in app.button if button.label == "Look up product").click().run()
    app.run()
    assert not app.exception and looked_up[-1] == "96385074"
    assert app.text_input(key="product_scan_manual").value == "96385074"

    camera_event.update(code="3017620422003", at=102)
    app.run()
    assert not app.exception and looked_up[-1] == "3017620422003"
    assert app.text_input(key="product_scan_manual").value == "3017620422003"
