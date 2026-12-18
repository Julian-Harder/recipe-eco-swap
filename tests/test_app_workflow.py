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
    assert any(metric.label == "Estimated subtotal" and "kg CO₂e" in metric.value for metric in app.metric)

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

    import additive_ui
    import off_api
    import recall_ui
    import scan_ui

    looked_up = []
    camera_event = {"code": "3017620422004", "at": 100, "format": "ean_13"}

    def get_product(code):
        looked_up.append(code)
        product = {"code": code, "product_name": f"Test product {code}"}
        if code == "3017620422003":
            product.update(additives_tags=["en:e951", "en:e951"], ingredients_text="Sweetener (aspartame)")
        return product

    def taxonomy(tags):
        assert tags == ("en:e951",)
        return {"en:e951": {"name": {"en": "E951 - Aspartame"}, "additives_classes": {"en": "en:sweetener"}}}

    monkeypatch.setattr(additive_ui, "get_additive_taxonomy", taxonomy)
    monkeypatch.setattr(recall_ui, "_barcode_notices", lambda _barcode: [])
    monkeypatch.setattr(recall_ui, "_spanish_notices", lambda: ([], 0))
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
    assert [row.value for row in app.text if "Aspartame" in row.value] == ["E951 — Aspartame · Sweetener"]
    assert any("efsa.europa.eu/en/topics/topic/aspartame" in row.value for row in app.markdown)

    app.text_input(key="product_scan_manual").set_value("96385074")
    next(button for button in app.button if button.label == "Look up product").click().run()
    app.run()
    assert not app.exception and looked_up[-1] == "96385074"
    assert any("No additive data available" in row.value for row in app.caption)
    assert app.text_input(key="product_scan_manual").value == "96385074"

    camera_event.update(code="3017620422003", at=102)
    app.run()
    assert not app.exception and looked_up[-1] == "3017620422003"
    assert app.text_input(key="product_scan_manual").value == "3017620422003"


def test_carbonara_chart_has_separate_ranked_rows_and_labels_partial_total(monkeypatch):
    pytest.importorskip("streamlit")
    pytest.importorskip("altair")
    from streamlit.testing.v1 import AppTest

    import match
    from recipe_search import flatten, recipe_lines
    from recipe_workspace import new_recipe

    def offline_matcher(_foods):
        raise OSError("Model is covered by the dedicated AI pipeline tests")

    monkeypatch.setattr(match, "AIMatcher", offline_matcher)
    app = AppTest.from_file(str(ROOT / "src" / "app.py"), default_timeout=15).run()
    fixture = json.loads((Path(__file__).parent / "fixtures" / "mealdb_spaghetti.json").read_text())
    meal = flatten(next(meal for meal in fixture["meals"] if meal["idMeal"] == "52982"))
    recipe = new_recipe(meal["name"], recipe_lines(meal), servings=4)
    manual_matches = {"320 g spaghetti": "9810", "6 egg yolks": "22002", "150 g bacon": "28727"}
    for row in recipe["rows"]:
        if food_code := manual_matches.get(row["line"]):
            row.update(food_code=food_code, match_confirmed=True)
    app.session_state["recipe"] = recipe
    app.session_state["recipe_revision"] += 1
    app.run()
    assert not app.exception

    chart = json.loads(app.get("vega_lite_chart")[0].proto.spec)
    assert chart["height"] == {"step": 32}
    assert chart["autosize"]["type"] == "fit-x"
    assert chart["encoding"]["y"]["sort"] == ["150 g bacon", "320 g spaghetti", "6 egg yolks"]
    assert app.metric[0].label == "Estimated subtotal" and app.metric[0].value == "2.10 kg CO₂e"

    cheese_id = next(row["id"] for row in recipe["rows"] if row["line"] == "50 g pecorino")
    cheese = app.selectbox(key=f"food_1_{cheese_id}")
    assert cheese.value is None
    assert any("(Pecorino proxy)" in option for option in cheese.options)
    cheese.set_value("12827").run()
    assert not app.exception and app.metric[0].value == "2.38 kg CO₂e"


def test_browse_plan_and_track(monkeypatch):
    """The three new pages: open a catalogue recipe, plan a week, add a receipt that is saved in the browser."""
    pytest.importorskip("streamlit")
    pytest.importorskip("altair")
    from streamlit.testing.v1 import AppTest

    import catalog
    import match
    import tracker_store

    if not catalog.CATALOG.exists():
        pytest.skip("data/index/catalog.csv not built")

    def offline_matcher(_foods):
        raise OSError("Model is covered by the dedicated AI pipeline tests")

    browser = {tracker_store.STORAGE_KEY: json.dumps({"format": "ecoswap-tracker", "version": 1, "household": 2,
                                                       "goal": 20.0, "entries": []})}

    def fake_store(mode, storage_key, nonce, value=None, **_kwargs):
        # The browser component: answers a load with the stored text, writes on save.
        if mode == "save":
            browser[storage_key] = value
            return None
        return {"nonce": nonce, "value": browser.get(storage_key)}

    monkeypatch.setattr(match, "AIMatcher", offline_matcher)
    monkeypatch.setattr(tracker_store, "_store", fake_store)
    app = AppTest.from_file(str(ROOT / "src" / "app.py"), default_timeout=30).run()

    def navigate(page):
        app.session_state["next_page"] = page
        app.run()
        assert not app.exception

    def click(label):
        next(button for button in app.button if button.label == label).click().run()
        assert not app.exception

    navigate("Browse")
    app.toggle(key="browse_veg").set_value(True).run()
    app.slider(key="browse_protein").set_value(20).run()
    assert not app.exception
    first = next(button for button in app.button if button.label == "Open in My Recipe")
    meal_id = first.key.removeprefix("browse-open-")
    first.click().run()
    assert not app.exception and app.session_state.recipe["source"]["id"] == meal_id
    assert app.session_state.current_page == "My Recipe"

    navigate("Planner")
    app.number_input(key="plan_budget").set_value(30.0)
    app.number_input(key="plan_co2").set_value(10.0)
    app.number_input(key="plan_protein").set_value(25.0)
    click("Plan my week")
    metrics = {metric.label: metric.value for metric in app.metric}
    assert float(metrics["Estimated cost"].lstrip("€")) <= 30
    assert float(metrics["Footprint for the week"].split()[0]) <= 10
    replace = next(button for button in app.button if button.label == "Replace")
    skipped = replace.key.removeprefix("plan-skip-")
    replace.click().run()
    assert not app.exception and skipped not in {b.key.removeprefix("plan-open-") for b in app.button if b.label == "Open"}

    navigate("Tracker")
    app.run()  # the stored history arrives from the browser
    assert app.session_state.tracker_history["household"] == 2
    app.radio(key="receipt_mode").set_value("Paste text").run()
    receipt = (ROOT / "data" / "eval" / "receipts" / "lidl_style.txt").read_text(encoding="utf-8")
    app.text_area(key="receipt_text").set_value(receipt).run()
    click("Read receipt")
    click("Add to my tracker")
    assert any("Added 13 foods" in message.value for message in app.success)
    saved = json.loads(browser[tracker_store.STORAGE_KEY])
    assert len(saved["entries"]) == 1 and saved["entries"][0]["store"] == "Lidl" and saved["goal"] == 20.0
    assert any(metric.label == "Footprint per person" for metric in app.metric)
