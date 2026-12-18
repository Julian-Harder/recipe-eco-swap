import pytest

import recalls
from conftest import ROOT


MELON_BARCODE = "3439496513829"
NOTICE = {
    "numero_fiche": "2024-06-0038",
    "libelle": "melon jaune charentais",
    "marque_produit": "metro chef",
    "date_publication": "2024-06-10T11:08:49+02:00",
    "motif_rappel": "dépassement de la limite maximale de résidus de pesticides.",
    "lien_vers_la_fiche_rappel": "https://rappel.conso.gouv.fr/fiche-rappel/14740/interne",
}


@pytest.fixture
def official_api(monkeypatch):
    calls = []

    def get(url, *, params, timeout):
        calls.append((url, params))
        indexed = "gtin-trie" in url
        batches = [f"{MELON_BARCODE}$lot : 144$non concerné$$", "3439496525587$lot : 266$non concerné$$"]
        row = dict(NOTICE, identification_produits="|".join(batches) if indexed else batches)

        class Response:
            def raise_for_status(self):
                pass

            def json(self):
                return {"total_count": 1, "results": [row]}

        return Response()

    monkeypatch.setattr(recalls.requests, "get", get)
    return calls


def test_barcode_recall_uses_only_batch_details_for_the_scanned_product(official_api):
    notice, = recalls.recalls_for_barcode("0" + MELON_BARCODE)
    assert notice["brand"] == "metro chef"
    assert notice["batches"] == ["lot : 144"]
    assert f"gtin = {MELON_BARCODE}" in official_api[0][1]["where"]


def test_food_recall_browsing_includes_all_batch_details(official_api):
    notice, = recalls.pesticide_recalls_for_food("Melons")
    assert notice["batches"] == ["lot : 144", "lot : 266"]
    assert 'search(risques_encourus, "pesticides")' in official_api[0][1]["where"]
    assert 'search(libelle, "melon")' in official_api[0][1]["where"]


def test_scan_displays_recall_even_if_off_has_no_product(monkeypatch, official_api):
    pytest.importorskip("streamlit")
    pytest.importorskip("altair")
    from streamlit.testing.v1 import AppTest

    import off_api
    import recall_ui

    monkeypatch.setattr(off_api, "get_product", lambda _code: None)
    monkeypatch.setattr(recall_ui, "_spanish_notices", lambda: ([], 0))
    recall_ui._barcode_notices.clear()
    app = AppTest.from_file(str(ROOT / "src" / "app.py"), default_timeout=15)
    app.session_state["next_page"] = "Find & Scan"
    app.run()
    app.radio(key="find_mode").set_value("Product barcode").run()
    app.text_input(key="product_scan_manual").set_value(MELON_BARCODE)
    next(button for button in app.button if button.label == "Look up product").click().run()
    assert not app.exception
    assert any("French recall notice found" in element.value for element in app.warning)
    assert any("lot : 144" in element.value for element in app.text)
    assert not any("lot : 266" in element.value for element in app.text)
    recall_ui._barcode_notices.clear()
