"""Tests für die Recherche im Netz (websearch.py, research.py), Fortschritt und Abbrechen.

SearXNG, Webseiten und die KI sind Attrappen; nichts geht ins Netz (conftest.py)."""
import json
import urllib.error

import pytest
import yaml
from fastapi.testclient import TestClient

from lager import drafts, llm, research, websearch
from lager.server.app import create_app

CFG = {
    "llm": {"base_url": "http://127.0.0.1:1235/v1", "model": "meta/muse-glimmer"},
    "websearch": {"searxng_url": "http://127.0.0.1:8888"},
}
PAGE = "http://93.184.216.34/irlz44n"  # öffentliche Adresse als Zahl: keine Namensauflösung
PDF = "http://93.184.216.34/ds/irlz44npbf.pdf"
HTML = """<html><head><title>IRLZ44N | Infineon</title><style>.x{}</style></head>
<body><script>var a = 1;</script><h1>IRLZ44N</h1>
<p>Hersteller: Infineon Technologies</p><p>Logic-Level N-Channel Power MOSFET, 55 V, 47 A, TO-220AB</p>
</body></html>"""


class FakeResponse:
    def __init__(self, body: bytes, ctype: str = "text/html; charset=utf-8", url: str = PAGE):
        self._body = body
        self.headers = {"Content-Type": ctype}
        self._url = url

    def read(self, n: int = -1) -> bytes:
        return self._body if n < 0 else self._body[:n]

    def geturl(self) -> str:
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def fake_llm(monkeypatch, answers: dict, calls: list | None = None):
    """KI-Attrappe: antwortet je Aufgabe (Name des Schemas) mit der vorgegebenen Antwort."""

    def post(url, body, timeout):
        name = body["response_format"]["json_schema"]["name"]
        if calls is not None:
            calls.append((name, body))
        return {
            "model": body["model"],
            "choices": [{"message": {"content": json.dumps(answers[name])}, "finish_reason": "stop"}],
            "usage": {"completion_tokens": 10},
        }

    monkeypatch.setattr(llm, "_post", post)


ANSWERS = {
    "einordnung": {
        "suchbegriffe": ["IRLZ44N"], "art": "haendlerteil", "hauptchips": [], "hersteller": "",
        "gehaeuse": "TO-220", "beschreibung": "MOSFET", "sicherheit": "hoch",
    },
    "quellen": {"datenblatt": 1, "quellen": [0, 7, 0]},  # 7 gibt es nicht, 0 doppelt
    "angaben": {
        "passt": True,
        "hersteller": {"wert": "Infineon Technologies", "beleg": "Hersteller: Infineon Technologies"},
        "beschreibung": {"wert": "Logic-Level MOSFET", "beleg": "Logic-Level MOSFET für Arduino"},
    },
    # Letzte Stufe „KI füllt vor“: hier leer, damit die Tests die Recherche allein sehen.
    "ausfuellen": {
        "bezeichnung": "", "kategorie": "", "unterkategorie": "", "beschreibung": "",
        "hersteller": "", "aliase": [], "notizen": "",
    },
}


@pytest.fixture()
def web(monkeypatch):
    """SearXNG- und Seiten-Attrappe; merkt sich die Suchanfragen."""
    queries = []
    hits = [
        websearch.Hit(PAGE, "IRLZ44N | Infineon", "N-Channel MOSFET"),
        websearch.Hit(PDF, "IRLZ44NPbF Datenblatt", "PDF"),
        websearch.Hit("http://93.184.216.34/forum", "Forum", "Frage"),
    ]

    def search(base, query, limit=8):
        queries.append(query)
        return list(hits)

    def fetch(url):
        if url == PDF:
            return websearch.Page(url, "pdf", "", "", b"%PDF-1.4 datenblatt")
        title, text = websearch.html_to_text(HTML)
        return websearch.Page(url, "html", title, text, b"")

    monkeypatch.setattr(websearch, "search", search)
    monkeypatch.setattr(websearch, "fetch", fetch)
    return queries


# ------------------------------------------------------------------ SearXNG


def test_suche_ueber_searxng(monkeypatch):
    seen = []
    payload = {"results": [
        {"url": "https://www.infineon.com/irlz44n", "title": " IRLZ44N  Infineon ", "content": "MOSFET"},
        {"url": "https://www.infineon.com/irlz44n", "title": "doppelt"},
        {"url": "javascript:alert(1)", "title": "böse"},
        {"url": "https://www.ti.com/x.pdf", "title": "PDF"},
    ]}

    def opener(url, timeout, accept):
        seen.append(url)
        return FakeResponse(json.dumps(payload).encode(), "application/json")

    monkeypatch.setattr(websearch, "_open", opener)
    hits = websearch.search("http://127.0.0.1:8888", "IRLZ44N datasheet")
    assert [h.url for h in hits] == ["https://www.infineon.com/irlz44n", "https://www.ti.com/x.pdf"]
    assert hits[0].title == "IRLZ44N Infineon"
    assert seen == ["http://127.0.0.1:8888/search?q=IRLZ44N+datasheet&format=json"]
    assert websearch.check("http://127.0.0.1:8888") == ""


@pytest.mark.parametrize(
    "error, expected",
    [
        (urllib.error.HTTPError("u", 403, "Forbidden", {}, None), "formats: [html, json]"),
        (urllib.error.HTTPError("u", 500, "Fehler", {}, None), "Fehler (500)"),
        (urllib.error.URLError(ConnectionRefusedError("verweigert")), "nicht erreichbar"),
    ],
)
def test_suche_fehler_verstaendlich(monkeypatch, error, expected):
    def opener(url, timeout, accept):
        raise error

    monkeypatch.setattr(websearch, "_open", opener)
    with pytest.raises(websearch.WebError) as caught:
        websearch.search("http://127.0.0.1:8888", "x")
    assert expected in str(caught.value)
    assert expected in websearch.check("http://127.0.0.1:8888")


# ------------------------------------------------------------------ Seiten lesen


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1/x", "http://192.168.1.5/router", "http://10.0.0.1/", "http://[::1]/",
     "ftp://93.184.216.34/x", "file:///C:/Windows/win.ini"],
)
def test_keine_adressen_im_eigenen_netz(url):
    with pytest.raises(websearch.WebError):
        websearch.check_public_url(url)
    with pytest.raises(websearch.WebError):
        websearch.fetch(url)


def test_oeffentliche_adresse_erlaubt():
    websearch.check_public_url("http://93.184.216.34/x")  # keine Ausnahme


def test_html_wird_zu_text():
    title, text = websearch.html_to_text(HTML)
    assert title == "IRLZ44N | Infineon"
    assert "Hersteller: Infineon Technologies" in text
    assert "var a" not in text and ".x{}" not in text


def test_seite_und_pdf_laden(monkeypatch):
    bodies = {PAGE: FakeResponse(HTML.encode()), PDF: FakeResponse(b"%PDF-1.4 x", "application/pdf", PDF)}
    monkeypatch.setattr(websearch, "_open", lambda url, timeout, accept: bodies[url])
    page = websearch.fetch(PAGE)
    assert (page.kind, page.title) == ("html", "IRLZ44N | Infineon")
    assert "Infineon Technologies" in page.text
    pdf = websearch.fetch(PDF)
    assert (pdf.kind, pdf.data, pdf.text) == ("pdf", b"%PDF-1.4 x", "")


def test_zu_grosse_oder_falsche_dateien(monkeypatch):
    big = FakeResponse(b"<html>" + b"x" * (websearch.MAX_HTML_BYTES + 10))
    monkeypatch.setattr(websearch, "_open", lambda url, timeout, accept: big)
    with pytest.raises(websearch.WebError, match="größer"):
        websearch.fetch(PAGE)
    fake_pdf = FakeResponse(b"<html>kein pdf</html>", "application/pdf", PDF)
    monkeypatch.setattr(websearch, "_open", lambda url, timeout, accept: fake_pdf)
    with pytest.raises(websearch.WebError, match="kein PDF"):
        websearch.fetch(PDF)


def make_pdf(lines: list[str]) -> bytes:
    """Ein kleines, echtes PDF mit Textzeilen (nur ASCII), wie ein einfaches Datenblatt."""
    text = "BT /F1 12 Tf 72 720 Td 14 TL " + " ".join(
        "(" + line.replace("(", r"\(").replace(")", r"\)") + ") Tj T*" for line in lines
    ) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(text)} >>\nstream\n{text}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


DATASHEET = make_pdf(["IRLZ44NPbF", "Infineon Technologies", "HEXFET Power MOSFET", "VDSS = 55V"])


def test_pdf_wird_gelesen():
    title, text = websearch.pdf_to_text(DATASHEET)
    assert "Infineon Technologies" in text and "HEXFET Power MOSFET" in text
    assert websearch.pdf_to_text(b"%PDF-1.4 kaputt") == ("", "")


def test_pdf_mit_unlesbarer_schrift_zaehlt_als_leer():
    """Manche Datenblätter liefern nur Zeichennamen statt Buchstaben (bei Mouser gesehen)."""
    garbled = make_pdf(["/G72/G69/G88/G70/G69/G84/G174/G32/G80/G111/G119/G101/G114", "/G77/G79/G83/G70/G69/G84"])
    assert websearch.pdf_to_text(garbled) == ("", "")
    # Ein einzelner solcher Name in sonst lesbarem Text stört nicht.
    mixed = make_pdf(["IRLZ44NPbF HEXFET Power MOSFET", "Symbol /G72 siehe Seite 2"])
    assert "HEXFET Power MOSFET" in websearch.pdf_to_text(mixed)[1]


def test_pdf_laden_mit_text(monkeypatch):
    monkeypatch.setattr(websearch, "_open", lambda url, timeout, accept: FakeResponse(DATASHEET, "application/pdf", PDF))
    page = websearch.fetch(PDF)
    assert page.kind == "pdf" and page.data == DATASHEET
    assert "HEXFET Power MOSFET" in page.text


def test_recherche_belegt_aus_dem_datenblatt(lager_voll, monkeypatch, web):
    pdf_text = websearch.pdf_to_text(DATASHEET)[1]

    def fetch(url):
        if url == PDF:
            return websearch.Page(url, "pdf", "", pdf_text, DATASHEET)
        title, text = websearch.html_to_text(HTML)
        return websearch.Page(url, "html", title, text, b"")

    monkeypatch.setattr(websearch, "fetch", fetch)
    calls = []
    fake_llm(monkeypatch, dict(ANSWERS, angaben={
        "passt": True,
        "hersteller": {"wert": "Infineon Technologies", "beleg": "Infineon Technologies"},
        "beschreibung": {"wert": "HEXFET Power MOSFET", "beleg": "HEXFET Power MOSFET"},
    }), calls)
    draft = drafts.create(lager_voll, "irlz44 mosfet")
    drafts.process(lager_voll, draft.id, CFG)

    ready = drafts.load(lager_voll, draft.id)
    # Das Datenblatt wird zuerst gelesen; seine Belege gelten.
    assert ready.source("manufacturer") == {"kind": "web", "url": PDF, "quote": "Infineon Technologies"}
    assert (ready.value("name"), ready.source("name")["url"]) == ("HEXFET Power MOSFET", PDF)
    assert [r["url"] for r in ready.research["read"]] == [PDF, PAGE]
    assert ready.research["read"][0]["accepted"] == ["manufacturer", "name"]
    # Die Seite danach liefert keinen Beleg (steht dort nicht), überschreibt aber auch nichts.
    assert [name for name, _ in calls] == ["einordnung", "quellen", "angaben", "angaben", "ausfuellen"]


def test_eingescanntes_datenblatt(lager_voll, monkeypatch, web):
    fake_llm(monkeypatch, ANSWERS)
    draft = drafts.create(lager_voll, "irlz44 mosfet")
    drafts.process(lager_voll, draft.id, CFG)  # die Attrappe liefert ein PDF ohne Text
    ready = drafts.load(lager_voll, draft.id)
    assert ready.research["datasheet"]["file"] == "irlz44npbf.pdf"
    assert any("keinen lesbaren Text" in e["text"] for e in ready.log)


# ------------------------------------------------------------------ Belegprüfung


def test_belegpruefung():
    text = "Hersteller: Infineon Technologies\nN‑Channel Power MOSFET – 55 V"
    assert research.verify("Infineon Technologies", "Hersteller: Infineon Technologies", text) == ""
    assert research.verify("N-Channel Power MOSFET", "N-Channel Power MOSFET - 55 V", text) == ""  # Striche
    assert research.verify("Infineon", "Hersteller: Infineon AG", text) == "Textstelle steht nicht auf der Seite"
    assert research.verify("Vishay", "Hersteller: Infineon Technologies", text) == "Wert steht nicht in der Textstelle"
    assert research.verify("Infineon", "", text) == "ohne Textstelle"
    assert research.verify("", "x", text) == "kein Wert"


def test_suchanfragen():
    part = {"input": "irlz44 mosfet", "ai": {"search_terms": ["IRLZ44N"], "kind": "part"}}
    assert research.queries_for(part) == ["IRLZ44N datasheet", "irlz44 mosfet"]
    module = {"input": "HW-130 Motor Shield", "ai": {"search_terms": [], "kind": "module", "main_chips": ["L293D"]}}
    assert research.queries_for(module) == ["HW-130 Motor Shield datasheet", "HW-130 Motor Shield", "L293D datasheet"]
    assert research.queries_for({"input": "NE555"}) == ["NE555 datasheet", "NE555"]


# ------------------------------------------------------------------ Stufe


def test_recherche_fuellt_belegte_werte_und_laedt_datenblatt(lager_voll, monkeypatch, web):
    calls = []
    fake_llm(monkeypatch, ANSWERS, calls)
    draft = drafts.create(lager_voll, "irlz44 mosfet")
    assert drafts.process(lager_voll, draft.id, CFG) is True

    ready = drafts.load(lager_voll, draft.id)
    assert ready.status == "ready", ready.error
    assert web == ["IRLZ44N datasheet", "irlz44 mosfet"]
    # Hersteller ist belegt und kommt ins Feld, mit Link und Textstelle.
    assert ready.value("manufacturer") == "Infineon Technologies"
    assert ready.source("manufacturer") == {
        "kind": "web", "url": PAGE, "quote": "Hersteller: Infineon Technologies",
    }
    # Die Beschreibung hat keinen echten Beleg: nicht übernommen, aber sichtbar.
    assert ready.value("name") == ""
    rs = ready.research
    assert rs["rejected"] == [{
        "field": "name", "value": "Logic-Level MOSFET", "url": PAGE,
        "reason": "Textstelle steht nicht auf der Seite",
    }]
    # Das Datenblatt liegt im Vorschlag, mit Herkunft.
    assert rs["datasheet"] == {"url": PDF, "file": "irlz44npbf.pdf"}
    assert (draft.folder / "irlz44npbf.pdf").read_bytes() == b"%PDF-1.4 datenblatt"
    assert [(f.path, f.source) for f in ready.files] == [("irlz44npbf.pdf", {"kind": "web", "url": PDF})]
    # Nur gültige Nummern aus der Liste, jede einmal.
    assert [r["url"] for r in rs["read"]] == [PAGE]
    assert rs["read"][0]["accepted"] == ["manufacturer"]
    assert [name for name, _body in calls] == ["einordnung", "quellen", "angaben", "ausfuellen"]
    # Fortschritt steht im Protokoll.
    texts = [e["text"] for e in ready.log]
    assert texts[0].startswith("Die KI bildet Suchbegriffe")
    assert "Suche im Netz: IRLZ44N datasheet" in texts
    assert f"Lade Datenblatt: {PDF}" in texts and f"Die KI liest: {PAGE}" in texts

    # Beim Speichern kommt das Datenblatt ins Bauteil.
    part_dir, errors = drafts.save(lager_voll, draft.id, "mosfets", "IRLZ44N2", {"manufacturer": "Infineon Technologies"})
    assert errors == [] and (part_dir / "irlz44npbf.pdf").is_file()


def test_vorhandene_werte_bleiben(lager_voll, monkeypatch, web):
    fake_llm(monkeypatch, dict(ANSWERS, angaben={
        "passt": True,
        "hersteller": {"wert": "Infineon Technologies", "beleg": "Hersteller: Infineon Technologies"},
        "beschreibung": {"wert": "", "beleg": ""},
    }))
    draft = drafts.create(lager_voll, "irlz44 mosfet")
    with open(draft.folder / "draft.yaml", encoding="utf-8") as handle:
        doc = yaml.safe_load(handle)
    doc["fields"]["manufacturer"] = {"value": "IR", "source": {"kind": "api", "name": "Mouser"}}
    (draft.folder / "draft.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")
    drafts.process(lager_voll, draft.id, CFG)
    assert drafts.load(lager_voll, draft.id).value("manufacturer") == "IR"


def test_seite_passt_nicht_zum_bauteil(lager_voll, monkeypatch, web):
    fake_llm(monkeypatch, dict(ANSWERS, angaben=dict(ANSWERS["angaben"], passt=False)))
    draft = drafts.create(lager_voll, "irlz44 mosfet")
    drafts.process(lager_voll, draft.id, CFG)
    ready = drafts.load(lager_voll, draft.id)
    assert ready.value("manufacturer") == ""
    assert "anderen Bauteil" in ready.research["rejected"][0]["reason"]


def test_recherchen_teilen_keine_listen(lager_voll, monkeypatch, web):
    """Gefunden am 2026-11-27: Eine flache Kopie der leeren Vorlage ließ abgelehnte Werte eines
    Vorschlags im nächsten wieder auftauchen."""
    fake_llm(monkeypatch, ANSWERS)
    first, second = drafts.create(lager_voll, "irlz44 mosfet"), drafts.create(lager_voll, "irf540n")
    drafts.process_pending(lager_voll, CFG)
    assert research.EMPTY["rejected"] == [] and research.EMPTY["read"] == []
    for draft in (first, second):
        assert len(drafts.load(lager_voll, draft.id).research["rejected"]) == 1


def test_ohne_websuche_oder_ki(lager_voll, monkeypatch):
    fake_llm(monkeypatch, ANSWERS)
    draft = drafts.create(lager_voll, "NE555")
    drafts.process(lager_voll, draft.id, {"llm": CFG["llm"]})
    assert drafts.load(lager_voll, draft.id).research["note"] == research.NOT_CONFIGURED
    other = drafts.create(lager_voll, "LM317")
    drafts.process(lager_voll, other.id, {"websearch": CFG["websearch"]})
    assert drafts.load(lager_voll, other.id).research["note"] == research.NO_AI


def test_searxng_nicht_erreichbar(lager_voll, monkeypatch):
    fake_llm(monkeypatch, ANSWERS)

    def opener(url, timeout, accept):
        raise urllib.error.URLError(ConnectionRefusedError("verweigert"))

    monkeypatch.setattr(websearch, "_open", opener)
    draft = drafts.create(lager_voll, "NE555")
    drafts.process(lager_voll, draft.id, CFG)
    failed = drafts.load(lager_voll, draft.id)
    assert failed.status == "failed"
    assert failed.error.startswith("SearXNG ist unter http://127.0.0.1:8888 nicht erreichbar")
    assert failed.ai["search_terms"] == ["IRLZ44N"]  # die Stufe davor ist erhalten


def test_recherche_abschnitt_wird_bereinigt():
    cleaned = research.clean({
        "hits": [{"url": "javascript:x", "title": "böse"}, {"url": "https://a.example/x", "title": "ok"}],
        "datasheet": {"url": "file:///etc/passwd", "file": "x.pdf"},
        "rejected": [{"field": "erfunden", "value": "x"}, {"field": "name", "value": ""}],
        "read": [{"url": "https://a.example/x", "accepted": ["name", "geheim"]}],
    })
    assert cleaned["hits"] == [{"url": "https://a.example/x", "title": "ok"}]
    assert cleaned["datasheet"] is None and cleaned["rejected"] == []
    assert cleaned["read"] == [{"url": "https://a.example/x", "title": "", "accepted": ["name"]}]


# ------------------------------------------------------------------ Abbrechen


def test_abbrechen_waehrend_der_arbeit(lager_voll, monkeypatch):
    draft = drafts.create(lager_voll, "NE555")

    def slow_stage(root, doc, cfg, step):
        step("Erster Schritt")
        drafts.cancel(root, draft.id)  # Lukas tippt „abbrechen“, während es läuft
        step("Zweiter Schritt")  # hier hört es auf

    monkeypatch.setattr(drafts, "STAGES", (drafts._stage_input, slow_stage))
    drafts.process(lager_voll, draft.id)
    stopped = drafts.load(lager_voll, draft.id)
    assert (stopped.status, stopped.error) == ("failed", drafts.CANCELLED_TEXT)
    assert [e["text"] for e in stopped.log] == ["Erster Schritt"]
    assert not (draft.folder / drafts.CANCEL_FILE).exists()
    assert stopped.value("part") == "NE555"


def test_abbrechen_wenn_er_wartet(lager_voll):
    draft = drafts.create(lager_voll, "NE555")
    assert drafts.cancel(lager_voll, draft.id).status == "failed"
    assert drafts.process(lager_voll, draft.id) is False  # wird nicht mehr vorbereitet
    ready = drafts.create(lager_voll, "LM317")
    drafts.process(lager_voll, ready.id)
    assert drafts.cancel(lager_voll, ready.id).status == "ready"  # fertig: nichts zu tun


# ------------------------------------------------------------------ Seite


@pytest.fixture()
def browser(lager_voll, config_path):
    app = create_app(lager_voll, {"write_token": "", **CFG}, config_path)
    return app, TestClient(app)


def test_seite_zeigt_recherche_und_datenblatt(browser, lager_voll, monkeypatch, web):
    app, client = browser
    fake_llm(monkeypatch, ANSWERS)
    client.post("/neu/vorschlag", data={"eingabe": "irlz44 mosfet"})
    app.state.worker.run_once()
    (draft,) = drafts.entries(lager_voll)

    page = client.get(f"/vorschlag/{draft.id}").text
    assert "Recherche im Netz" in page and "Gesucht nach: IRLZ44N datasheet · irlz44 mosfet" in page
    assert f'href="/vorschlag/{draft.id}/datei/irlz44npbf.pdf"' in page
    assert "übernommen: Hersteller" in page
    assert "Beschreibung: „Logic-Level MOSFET“" in page and "Textstelle steht nicht auf der Seite" in page
    assert 'name="hersteller" value="Infineon Technologies"' in page
    assert "<q>Hersteller: Infineon Technologies</q>" in page  # Beleg unter dem Feld

    pdf = client.get(f"/vorschlag/{draft.id}/datei/irlz44npbf.pdf")
    assert pdf.status_code == 200 and pdf.content == b"%PDF-1.4 datenblatt"
    assert pdf.headers["content-disposition"].startswith("inline")
    assert client.get(f"/vorschlag/{draft.id}/datei/draft.yaml").status_code == 404
    assert client.get(f"/vorschlag/{draft.id}/datei/..%2F..%2Fcategories.yaml").status_code == 404


def test_seite_zeigt_fortschritt_und_abbrechen(browser, lager_voll):
    app, client = browser
    draft = drafts.create(lager_voll, "NE555")
    page = client.get(f"/vorschlag/{draft.id}").text
    assert f'action="/vorschlag/{draft.id}/abbrechen"' in page
    response = client.post(f"/vorschlag/{draft.id}/abbrechen", follow_redirects=False)
    assert response.status_code == 303
    page = client.get(f"/vorschlag/{draft.id}").text
    assert drafts.CANCELLED_TEXT in page and 'name="bezeichnung"' in page
    assert client.post("/vorschlag/20261127T091500Z/abbrechen").status_code == 404
