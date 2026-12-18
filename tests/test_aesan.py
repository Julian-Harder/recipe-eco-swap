import pytest

import aesan
from conftest import ROOT


BARCODE = "8436611291827"
OTHER_BARCODE = "3439496513829"
HTML = f"""
<main>
<h1>AESAN recall for multiple products</h1>
<span>calendar_today</span><span>18/12/2026</span>
<p>• Nombre del producto: pollo a las 5 Pimientas<br>
• Fabricado para Centros Comerciales Carrefour S.A.<br>
• Número de lote: hasta L26349 incluido<br>
• GTIN/EAN: {BARCODE}</p>
<ul><li>Nombre del producto: Otro producto</li>
<li><strong>Marca comercial:</strong> Otra marca</li>
<li>Números de lotes: L144</li><li>Código de barras: {OTHER_BARCODE}</li></ul>
<ul><li>Nombre del producto: Caja</li><li>Código impreso en la cáscara: 2ES4803810</li></ul>
</main>
"""


def test_aesan_matches_only_a_products_explicit_gtin_and_batches():
    notice = aesan.parse_notice(HTML, f"{aesan.SITE}/alertas/2026_91")
    assert notice["published"] == "2026-12-18"
    assert notice["products"][1]["brand"] == "Otra marca"
    assert not notice["products"][2]["barcodes"]
    matched, = aesan.barcode_matches([notice], BARCODE)
    product, = matched["products"]
    assert product["product"] == "pollo a las 5 Pimientas"
    assert product["supplier"] == "Centros Comerciales Carrefour S.A."
    assert product["batches"] == ["hasta L26349 incluido"]
    assert aesan.barcode_matches([notice], "00000000") == []


def test_recent_alerts_skip_broken_pages_and_deduplicate_links(monkeypatch):
    index = """
    <main>
    <a href="/alertas/2026_91">One</a><a href="/es/alertas/2026_91">Duplicate</a>
    <a href="/alertas/2026_90">Two</a>
    <a href="https://example.com/alertas/2026_94">External</a>
    </main>
    """
    pages = {
        aesan.INDEX: index, f"{aesan.SITE}/alertas/2026_91": HTML,
        f"{aesan.SITE}/alertas/2026_90": "<main>Unexpected layout</main>",
    }
    monkeypatch.setattr(aesan, "_read", pages.__getitem__)
    notices, failures = aesan.recent_notices()
    assert len(notices) == failures == 1


def test_aesan_alert_is_visible_in_both_entry_points(monkeypatch):
    pytest.importorskip("streamlit")
    pytest.importorskip("altair")
    from streamlit.testing.v1 import AppTest

    import off_api
    import recall_ui

    notice = aesan.parse_notice(HTML, f"{aesan.SITE}/alertas/2026_91")
    monkeypatch.setattr(recall_ui, "_spanish_notices", lambda: ([notice], 0))
    monkeypatch.setattr(recall_ui, "_barcode_notices", lambda _barcode: [])
    monkeypatch.setattr(off_api, "get_product", lambda _barcode: None)
    app = AppTest.from_file(str(ROOT / "src" / "app.py"), default_timeout=15)
    app.session_state["next_page"] = "Find & Scan"
    app.run()
    app.radio(key="find_mode").set_value("Spain recalls").run()
    assert not app.exception
    assert any("Brand: Otra marca" in row.value for row in app.text)

    app.radio(key="find_mode").set_value("Product barcode").run()
    app.text_input(key="product_scan_manual").set_value(BARCODE)
    next(button for button in app.button if button.label == "Look up product").click().run()
    assert not app.exception
    assert any("Spanish AESAN notice found" in row.value for row in app.warning)
    assert any("L26349" in row.value for row in app.text)
    assert not any("L144" in row.value for row in app.text)
