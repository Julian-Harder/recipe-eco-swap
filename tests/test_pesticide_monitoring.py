import pytest

from conftest import ROOT


def test_pesticide_panel_matches_raw_food_codes_and_browses_the_efsa_snapshot(monkeypatch, foods):
    pytest.importorskip("streamlit")
    pytest.importorskip("altair")
    from streamlit.testing.v1 import AppTest

    import match
    from pesticide_ui import FOOD_GROUP_BY_CODE, monitoring_snapshot
    from recipe_workspace import new_recipe

    def offline_matcher(_foods):
        raise OSError("Model is covered by the dedicated AI pipeline tests")

    monkeypatch.setattr(match, "AIMatcher", offline_matcher)
    monitoring = monitoring_snapshot()
    assert set(FOOD_GROUP_BY_CODE) <= set(foods.index)
    assert set(FOOD_GROUP_BY_CODE.values()) <= monitoring.keys()
    assert sum(group["samples"] for group in monitoring.values()) == 9_842
    app = AppTest.from_file(str(ROOT / "src" / "app.py"), default_timeout=15).run()
    recipe = new_recipe("Roasted peppers", ["200 g red bell pepper", "100 g tinned red pepper"])
    for row, code in zip(recipe["rows"], ("20087", "20275")):
        row.update(food_code=code, match_confirmed=True)
    app.session_state["recipe"] = recipe
    app.session_state["recipe_revision"] += 1
    app.run()
    assert not app.exception

    group = next(widget for widget in app.selectbox if widget.label == "Monitored food group")
    assert len(group.options) == 12
    assert group.value == "Sweet/bell peppers"
    assert any("1,180 samples tested" in element.value and "55 above" in element.value for element in app.markdown)
    assert any("39 were judged non-compliant" in element.value for element in app.caption)
    assert FOOD_GROUP_BY_CODE.get("20275") is None

    group.set_value("Broccoli").run()
    assert not app.exception
    assert any("772 samples tested" in element.value and "17 above" in element.value for element in app.markdown)
