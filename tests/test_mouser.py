"""Tests für Mouser als Datenquelle (mouser.py): Suche, Stufe im Vorschlag, Auswahlliste,
Seite, API und CLI. Mouser, die KI und das Netz sind Attrappen (conftest.py)."""
import json
import urllib.error

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from lager import cli, drafts, llm, mouser, research, websearch
from lager.server.app import create_app

KEY = "test-schluessel"
CFG = {"mouser": {"api_key": KEY}}
SHEET = "http://93.184.216.34/ds/irlz44npbf.pdf"  # öffentliche Adresse als Zahl


def part(number, maker="Infineon Technologies", description="MOSFETs 55V 47A", **extra):
    """Ein Teil, wie Mouser es liefert (nur die Angaben, die das Lager liest)."""
    raw = {
        "ManufacturerPartNumber": number,
        "MouserPartNumber": f"942-{number}",
        "Manufacturer": maker,
        "Description": description,
        "Category": "MOSFETs",
        "ProductDetailUrl": f"https://www.mouser.de/ProductDetail/{number}",
        "DataSheetUrl": "",
        "PriceBreaks": [{"Quantity": 1, "Price": "1,23 €"}],  # wird nicht gelesen
    }
    raw.update(extra)
    return raw


IRLZ44NPBF = part("IRLZ44NPBF", DataSheetUrl=SHEET)
IRLZ44PBF = part("IRLZ44PBF", "Vishay", "MOSFETs N-Chan 60V 50 Amp")
RELAIS = part("G5V-2", "Omron", "Signalrelais")


@pytest.fixture()
def shop(monkeypatch):
    """Mouser-Attrappe. `shop.exact` und `shop.keyword` sind die Antworten je Suchbegriff
    (klein geschrieben); `shop.calls` merkt sich die Anfragen."""

    class Shop:
        exact: dict = {}
        keyword: dict = {}
        calls: list = []
        error = None

    state = Shop()
    state.exact, state.keyword, state.calls = {}, {}, []

    def post(path, body, key, timeout):
        assert key == KEY
        if state.error is not None:
            raise state.error
        if path == "partnumber":
            term = body["SearchByPartRequest"]["mouserPartNumber"]
            assert body["SearchByPartRequest"]["partSearchOptions"] == "Exact"
            found = state.exact.get(term.lower(), [])
            total = len(found)
        else:
            term = body["SearchByKeywordRequest"]["keyword"]
            total, found = state.keyword.get(term.lower(), (0, []))
        state.calls.append((path, term))
        return {"Errors": [], "SearchResults": {"NumberOfResult": total, "Parts": found}}

    monkeypatch.setattr(mouser, "_post", post)
    monkeypatch.setattr(
        websearch, "fetch", lambda url: websearch.Page(url, "pdf", "", "", b"%PDF-1.4 mouser")
    )
    return state


def prepared(root, text, cfg=CFG):
    draft = drafts.create(root, text)
    assert drafts.process(root, draft.id, cfg)
    return drafts.load(root, draft.id)


# ------------------------------------------------------------------ Suche


def test_schluessel_aus_config():
    assert mouser.api_key(CFG) == KEY and mouser.configured(CFG)
    for cfg in (None, {}, {"mouser": None}, {"mouser": "x"}, {"mouser": {"api_key": "  "}}):
        assert mouser.api_key(cfg) == "" and not mouser.configured(cfg)


def test_genaue_suche_nimmt_nur_die_genaue_nummer(shop):
    shop.exact["irlz44npbf"] = [IRLZ44NPBF, part("IRLZ44NPBF-X")]
    (found,) = mouser.search_exact(KEY, "irlz44npbf")
    assert found == {
        "number": "IRLZ44NPBF",
        "mouser_number": "942-IRLZ44NPBF",
        "manufacturer": "Infineon Technologies",
        "description": "MOSFETs 55V 47A",
        "category": "MOSFETs",
        "url": "https://www.mouser.de/ProductDetail/IRLZ44NPBF",
        "datasheet_url": SHEET,
        "image_url": "",
        "exact": True,
    }
    # Auch die Mouser-Nummer zählt als genaue Bestellnummer.
    shop.exact["942-irlz44npbf"] = [IRLZ44NPBF]
    assert len(mouser.search_exact(KEY, "942-IRLZ44NPBF")) == 1


def test_stichwortsuche(shop):
    shop.keyword["irlz44"] = (83, [IRLZ44NPBF, {"ManufacturerPartNumber": ""}, "kaputt",
                                   part("X1", ProductDetailUrl="javascript:alert(1)")])
    total, found = mouser.search_keyword(KEY, "irlz44")
    assert total == 83
    assert [p["number"] for p in found] == ["IRLZ44NPBF", "X1"]
    assert found[1]["url"] == "" and found[0]["exact"] is False


@pytest.mark.parametrize(
    "error, expected",
    [
        (urllib.error.HTTPError("u", 403, "Forbidden", {}, None), "lehnt den Schlüssel ab"),
        (urllib.error.HTTPError("u", 429, "Too Many", {}, None), "zu viele Anfragen"),
        (urllib.error.HTTPError("u", 500, "Fehler", {}, None), "HTTP 500"),
        (urllib.error.URLError(ConnectionResetError("getrennt")), "nicht erreichbar"),
    ],
)
def test_fehler_verstaendlich_und_ohne_schluessel(shop, error, expected):
    shop.error = error
    with pytest.raises(mouser.MouserError) as caught:
        mouser.search_exact(KEY, "NE555P")
    assert expected in str(caught.value)
    assert KEY not in str(caught.value) and "apiKey" not in str(caught.value)


def test_fehlermeldung_von_mouser(monkeypatch):
    answer = {"Errors": [{"Message": "Invalid unique identifier."}], "SearchResults": None}
    monkeypatch.setattr(mouser, "_post", lambda path, body, key, timeout: answer)
    with pytest.raises(mouser.MouserError, match="Mouser meldet: Invalid unique identifier."):
        mouser.search_keyword(KEY, "x")


def test_abgebrochene_verbindung_wird_einmal_wiederholt(monkeypatch):
    attempts = []

    def post(path, body, key, timeout):
        attempts.append(path)
        if len(attempts) == 1:
            raise ConnectionResetError("getrennt")
        return {"Errors": [], "SearchResults": {"NumberOfResult": 1, "Parts": [IRLZ44NPBF]}}

    monkeypatch.setattr(mouser, "_post", post)
    assert len(mouser.search_exact(KEY, "IRLZ44NPBF")) == 1
    assert len(attempts) == 2


def test_eigene_suchbegriffe():
    assert mouser.own_terms("  NE555P   dip8 ") == ["NE555P dip8", "NE555P", "dip8"]
    assert mouser.own_terms("pico h") == ["pico h"]
    assert mouser.own_terms("IRLZ44NPBF") == ["IRLZ44NPBF"]
    assert mouser.own_terms("") == []


# ------------------------------------------------------------------ Stufe


def test_ohne_schluessel_wird_mouser_uebersprungen(lager_voll):
    ready = prepared(lager_voll, "IRLZ44NPBF", {})
    assert ready.status == "ready"
    assert ready.mouser["note"] == mouser.NOT_CONFIGURED and ready.mouser["match"] == ""
    assert ready.source("part") == {"kind": "input"}


def test_genauer_treffer_wird_uebernommen(lager_voll, shop):
    shop.exact["irlz44npbf"] = [IRLZ44NPBF]
    ready = prepared(lager_voll, "irlz44npbf")

    source = {"kind": "api", "name": "Mouser", "url": "https://www.mouser.de/ProductDetail/IRLZ44NPBF"}
    assert (ready.value("part"), ready.source("part")) == ("IRLZ44NPBF", source)
    assert (ready.value("manufacturer"), ready.source("manufacturer")) == ("Infineon Technologies", source)
    assert (ready.value("name"), ready.source("name")) == ("MOSFETs 55V 47A", source)
    assert ready.value("aliases") == []  # nur anders geschrieben, kein eigener Alias
    assert drafts.describe_source(ready.source("part"))["text"] == "von Mouser"

    ms = ready.mouser
    assert (ms["match"], ms["selected"], ms["terms"]) == ("exact", "942-IRLZ44NPBF", ["irlz44npbf"])
    assert [c["number"] for c in ms["candidates"]] == ["IRLZ44NPBF"]
    # Das Datenblatt liegt im Vorschlag, mit Herkunft.
    (sheet,) = ready.files
    assert sheet.path == "irlz44npbf.pdf"
    assert sheet.source == {"kind": "api", "name": "Mouser", "url": SHEET}
    assert ms["datasheet"] == {"url": SHEET, "file": "irlz44npbf.pdf"}
    assert (ready.folder / "irlz44npbf.pdf").read_bytes() == b"%PDF-1.4 mouser"
    # Die Stichwortsuche läuft trotzdem: für ähnliche Treffer zum Umentscheiden.
    assert shop.calls == [("partnumber", "irlz44npbf"), ("keyword", "irlz44npbf")]
    assert any("Mouser: genaue Suche nach irlz44npbf" in e["text"] for e in ready.log)


def test_genauer_treffer_mit_aehnlichen_zum_umentscheiden(lager_voll, shop):
    """Echter Fall: „irlz44“ ist bei Mouser genau ein (altes) Teil von Vishay."""
    vishay = part("IRLZ44", "Vishay / Siliconix", "MOSFETs RECOMMENDED ALT")
    shop.exact["irlz44"] = [vishay]
    shop.keyword["irlz44"] = (8, [IRLZ44NPBF, vishay, RELAIS])
    ready = prepared(lager_voll, "irlz44")
    ms = ready.mouser
    assert (ms["match"], ms["selected"]) == ("exact", "942-IRLZ44")
    assert [c["number"] for c in ms["candidates"]] == ["IRLZ44", "IRLZ44NPBF"]
    assert ready.value("manufacturer") == "Vishay / Siliconix"

    other = drafts.choose_candidate(lager_voll, ready.id, "942-IRLZ44NPBF")
    assert (other.value("part"), other.value("manufacturer")) == ("IRLZ44NPBF", "Infineon Technologies")
    assert other.value("aliases") == ["IRLZ44"]


def test_stichwortsuche_scheitert_nach_genauem_treffer(lager_voll, shop, monkeypatch):
    shop.exact["ne555p"] = [part("NE555P", "Texas Instruments", "Zeitgeber")]
    real = mouser.search_keyword

    def broken(key, term, records=20):
        raise mouser.MouserError("Mouser meldet zu viele Anfragen; bitte später noch einmal.")

    monkeypatch.setattr(mouser, "search_keyword", broken)
    ready = prepared(lager_voll, "NE555P")
    assert (ready.mouser["match"], ready.mouser["note"]) == ("exact", "")
    assert ready.value("manufacturer") == "Texas Instruments"
    assert real is not broken


@pytest.mark.parametrize(
    "number, description, terms, expected",
    [
        ("IRLZ44NPBF", "MOSFETs 55V", ["irlz44"], True),
        ("LM317T", "Spannungsregler", ["lm 317"], True),
        ("SC0917", "Einzelkartencomputer Raspberry Pi Pico H", ["pico h"], True),
        ("DFR0667", "Lademodul mit TP4056, Micro USB", ["TP4056"], True),
        ("SN74HC595N", "Schieberegister", ["74hc595"], True),  # Vorsilbe des Herstellers
        # Echte Fehltreffer der Stichwortsuche (Test vom 2026-12-04):
        ("3SBC5251K1", "Kleinsignal-Relais", ["bc525"], False),
        ("TOBC5-25-BLK", "Mehrleiterkabel Cat5e", ["bc525"], False),
        ("HW-13-08-G-D-250", "Steckverbinder", ["HW-130"], False),
        ("BC5470", "Transistor", ["bc547"], False),  # die Zahl geht weiter: ein anderes Teil
        ("G5V-2", "Signalrelais", ["ab"], False),  # zu kurze Begriffe zählen nicht
    ],
)
def test_nur_treffer_die_zum_suchbegriff_passen(number, description, terms, expected):
    assert mouser._relevant({"number": number, "description": description}, terms) is expected


def test_bestellnummer_in_der_eingabe(lager_voll, shop):
    shop.exact["ne555p"] = [part("NE555P", "Texas Instruments", "Zeitgeber")]
    ready = prepared(lager_voll, "NE555P dip8")
    assert (ready.value("part"), ready.mouser["match"]) == ("NE555P", "exact")
    # Die ursprüngliche Eingabe bleibt als Alias auffindbar.
    assert (ready.value("aliases"), ready.source("aliases")) == (["NE555P dip8"], {"kind": "input"})
    assert ready.files == []  # Mouser hatte kein Datenblatt


def test_dasselbe_teil_in_zwei_verpackungen_zaehlt_einmal(lager_voll, shop):
    reel = dict(IRLZ44NPBF, MouserPartNumber="942-IRLZ44NPBF-R")
    shop.exact["irlz44npbf"] = [IRLZ44NPBF, reel]
    ready = prepared(lager_voll, "IRLZ44NPBF")
    assert (ready.mouser["match"], len(ready.mouser["candidates"])) == ("exact", 1)


def test_ungenaue_eingabe_ergibt_auswahlliste(lager_voll, shop):
    shop.keyword["irlz44"] = (8, [IRLZ44NPBF, IRLZ44PBF, RELAIS])
    ready = prepared(lager_voll, "irlz44")

    ms = ready.mouser
    assert (ms["match"], ms["selected"], ms["total"]) == ("choice", "", 8)
    # Das Relais passt zu keinem Suchbegriff und fällt weg.
    assert [c["number"] for c in ms["candidates"]] == ["IRLZ44NPBF", "IRLZ44PBF"]
    # Übernommen ist nichts: Die Felder kommen weiter nur aus der Eingabe.
    assert (ready.value("part"), ready.source("part")) == ("irlz44", {"kind": "input"})
    assert ready.value("manufacturer") == "" and ready.files == []
    assert shop.calls == [("partnumber", "irlz44"), ("keyword", "irlz44")]


def test_nichts_gefunden(lager_voll, shop):
    shop.keyword["bc525"] = (2, [RELAIS])
    ready = prepared(lager_voll, "bc525")
    assert (ready.mouser["match"], ready.mouser["candidates"]) == ("none", [])
    assert ready.mouser["note"] == mouser.NOTHING_FOUND
    assert ready.status == "ready"


def test_mehrere_genaue_treffer_werden_nicht_geraten(lager_voll, shop):
    shop.exact["lm317t"] = [part("LM317T", "STMicroelectronics"), part("LM317T", "onsemi")]
    ready = prepared(lager_voll, "LM317T")
    assert ready.mouser["match"] == "choice"
    assert [c["manufacturer"] for c in ready.mouser["candidates"]] == ["STMicroelectronics", "onsemi"]
    assert all(c["exact"] for c in ready.mouser["candidates"])
    assert ready.source("part") == {"kind": "input"}


def test_mouser_nicht_erreichbar_haelt_nichts_auf(lager_voll, shop):
    shop.error = urllib.error.URLError(TimeoutError("zu langsam"))
    ready = prepared(lager_voll, "IRLZ44NPBF")
    assert ready.status == "ready" and ready.error == ""
    assert "nicht erreichbar" in ready.mouser["note"] and ready.mouser["candidates"] == []
    assert ready.source("part") == {"kind": "input"}


def test_datenblatt_nicht_ladbar(lager_voll, shop, monkeypatch):
    def fetch(url):
        raise websearch.WebError("Die Seite antwortet mit Fehler 403.")

    monkeypatch.setattr(websearch, "fetch", fetch)
    shop.exact["irlz44npbf"] = [IRLZ44NPBF]
    ready = prepared(lager_voll, "IRLZ44NPBF")
    assert ready.status == "ready" and ready.files == []
    assert ready.mouser["match"] == "exact" and ready.mouser["datasheet"] is None
    assert ready.mouser["candidates"][0]["datasheet_url"] == SHEET  # der Link bleibt sichtbar
    assert any("Datenblatt von Mouser nicht geladen" in e["text"] for e in ready.log)


def test_abschnitt_von_hand_geaendert_wird_bereinigt():
    cleaned = mouser.clean({
        "match": "erfunden", "total": "viele", "selected": " 942-X ",
        "candidates": [
            {"number": "X", "url": "javascript:alert(1)", "exact": "ja", "fremd": 1},
            {"number": ""}, "kaputt",
        ],
        "datasheet": {"url": "file:///c:/x.pdf", "file": "x.pdf"},
    })
    assert (cleaned["match"], cleaned["total"], cleaned["selected"]) == ("", 0, "942-X")
    assert cleaned["candidates"] == [{
        "number": "X", "mouser_number": "", "manufacturer": "", "description": "", "category": "",
        "url": "", "datasheet_url": "", "image_url": "", "exact": False,
    }]
    assert cleaned["datasheet"] is None
    assert mouser.clean(None) == mouser.EMPTY


# ------------------------------------------------------------------ mit KI und Recherche


LLM_CFG = dict(
    CFG,
    llm={"base_url": "http://127.0.0.1:1235/v1", "model": "meta/muse-glimmer"},
    websearch={"searxng_url": "http://127.0.0.1:8888"},
)
EINORDNUNG = {
    "suchbegriffe": ["IRLZ44N", "IRLZ44NPBF"], "art": "haendlerteil", "hauptchips": [],
    "hersteller": "", "gehaeuse": "TO-220", "beschreibung": "MOSFET", "sicherheit": "hoch",
}
AUSFUELLEN = {
    "bezeichnung": "IRLZ44N", "kategorie": "mosfets", "unterkategorie": "", "beschreibung": "MOSFET N-Kanal",
    "hersteller": "International Rectifier", "aliase": ["IRLZ44N"], "notizen": "Logic-Level-MOSFET.",
}


def fake_llm(monkeypatch, answers: dict, calls: list):
    def post(url, body, timeout):
        name = body["response_format"]["json_schema"]["name"]
        calls.append((name, body))
        return {
            "model": body["model"],
            "choices": [{"message": {"content": json.dumps(answers[name])}, "finish_reason": "stop"}],
            "usage": {"completion_tokens": 10},
        }

    monkeypatch.setattr(llm, "_post", post)


def test_suchbegriff_der_ki_waehlt_nicht_von_selbst(lager_voll, shop, monkeypatch):
    """Die KI nennt IRLZ44NPBF; das ist ein genauer Treffer, aber nur ein Angebot."""
    calls = []
    fake_llm(monkeypatch, {"einordnung": EINORDNUNG, "ausfuellen": AUSFUELLEN,
                           "quellen": {"datenblatt": -1, "quellen": []}}, calls)
    monkeypatch.setattr(websearch, "search", lambda base, query, limit=8: [])
    shop.exact["irlz44npbf"] = [IRLZ44NPBF]
    shop.keyword["irlz44n"] = (83, [IRLZ44NPBF, part("IRLZ44NSPBF"), IRLZ44PBF])
    ready = prepared(lager_voll, "irlz44n", LLM_CFG)

    ms = ready.mouser
    assert (ms["match"], ms["selected"]) == ("choice", "")
    assert ms["terms"] == ["irlz44n", "IRLZ44NPBF"]  # „IRLZ44N“ ist dieselbe Eingabe
    # Der genaue Treffer zuerst; IRLZ44PBF (ohne N) passt zu keinem Suchbegriff und fällt weg.
    assert [(c["number"], c["exact"]) for c in ms["candidates"]] == [("IRLZ44NPBF", True), ("IRLZ44NSPBF", False)]
    # Die Felder füllt in diesem Fall die KI, gekennzeichnet als ihr Vorschlag.
    assert (ready.value("part"), ready.source("part")) == ("IRLZ44N", {"kind": "ai"})
    assert ready.source("manufacturer") == {"kind": "ai"}


def test_module_werden_nur_genau_gesucht(lager_voll, shop, monkeypatch):
    calls = []
    modul = dict(EINORDNUNG, suchbegriffe=["HW-130", "L293D"], art="modul", hauptchips=["L293D"])
    leer = dict.fromkeys(AUSFUELLEN, "") | {"aliase": []}
    fake_llm(monkeypatch, {"einordnung": modul, "ausfuellen": leer,
                           "quellen": {"datenblatt": -1, "quellen": []}}, calls)
    monkeypatch.setattr(websearch, "search", lambda base, query, limit=8: [])
    shop.exact["l293d"] = [part("L293D", "STMicroelectronics")]
    shop.keyword["hw-130"] = (130, [part("HW-13-08", "Samtec")])
    ready = prepared(lager_voll, "HW-130", LLM_CFG)
    assert shop.calls == [("partnumber", "HW-130")]  # weder der Chip noch die Stichwortsuche
    assert (ready.mouser["match"], ready.mouser["note"]) == ("none", mouser.ONLY_EXACT)


def test_recherche_fuellt_nur_die_luecken(lager_voll, shop, monkeypatch):
    """Mouser hat alles geliefert: Die Recherche sucht nicht, die KI überschreibt nichts."""
    calls = []
    fake_llm(monkeypatch, {"einordnung": EINORDNUNG, "ausfuellen": AUSFUELLEN}, calls)

    def no_search(base, query, limit=8):
        raise AssertionError("Die Recherche sollte nicht suchen.")

    monkeypatch.setattr(websearch, "search", no_search)
    shop.exact["irlz44npbf"] = [IRLZ44NPBF]
    ready = prepared(lager_voll, "IRLZ44NPBF", LLM_CFG)

    assert ready.status == "ready", ready.error
    assert ready.research["note"] == research.NOT_NEEDED
    assert [name for name, _ in calls] == ["einordnung", "ausfuellen"]
    # Werte von Mouser bleiben; die KI ergänzt Kategorie, Aliase und Notizen.
    assert (ready.value("part"), ready.source("part")["kind"]) == ("IRLZ44NPBF", "api")
    assert (ready.value("manufacturer"), ready.source("manufacturer")["kind"]) == ("Infineon Technologies", "api")
    assert (ready.value("category"), ready.source("category")) == ("mosfets", {"kind": "ai"})
    assert ready.value("aliases") == ["IRLZ44N"]
    # Die KI erfährt, was von Mouser kommt.
    question = calls[-1][1]["messages"][-1]["content"]
    assert "Vom Händler (Mouser) – Hersteller: Infineon Technologies" in question
    assert "Kategorie beim Händler: MOSFETs" in question


def test_recherche_sucht_das_fehlende_datenblatt(lager_voll, shop, monkeypatch):
    """Mouser kennt das Teil, hat aber kein Datenblatt: Die Recherche lädt eines, liest aber nichts."""
    calls = []
    fake_llm(monkeypatch, {"einordnung": EINORDNUNG, "ausfuellen": AUSFUELLEN,
                           "quellen": {"datenblatt": 0, "quellen": [0]}}, calls)
    hit = websearch.Hit(SHEET, "IRLZ44NPbF Datenblatt", "PDF")
    monkeypatch.setattr(websearch, "search", lambda base, query, limit=8: [hit])
    shop.exact["irlz44npbf"] = [dict(IRLZ44NPBF, DataSheetUrl="")]
    ready = prepared(lager_voll, "IRLZ44NPBF", LLM_CFG)

    assert ready.status == "ready", ready.error
    assert ready.research["datasheet"] == {"url": SHEET, "file": "irlz44npbf.pdf"}
    assert ready.research["read"] == []  # Hersteller und Beschreibung sind schon da
    assert [name for name, _ in calls] == ["einordnung", "quellen", "ausfuellen"]
    assert ready.files[0].source == {"kind": "web", "url": SHEET}


# ------------------------------------------------------------------ Auswahl


def test_treffer_auswaehlen(lager_voll, shop):
    shop.keyword["irlz44"] = (8, [IRLZ44NPBF, IRLZ44PBF])
    draft = prepared(lager_voll, "irlz44")

    chosen = drafts.choose_candidate(lager_voll, draft.id, "942-IRLZ44NPBF")
    assert (chosen.mouser["match"], chosen.mouser["selected"]) == ("chosen", "942-IRLZ44NPBF")
    assert len(chosen.mouser["candidates"]) == 2  # die Liste bleibt, zum Umentscheiden
    assert (chosen.value("part"), chosen.source("part")["name"]) == ("IRLZ44NPBF", "Mouser")
    assert chosen.value("manufacturer") == "Infineon Technologies"
    assert (chosen.value("aliases"), chosen.source("aliases")) == (["irlz44"], {"kind": "input"})
    assert [f.path for f in chosen.files] == ["irlz44npbf.pdf"]
    assert chosen.status == "ready"

    # Umentscheiden: der andere Treffer; der Alias bleibt, ein zweites Datenblatt kommt nicht.
    other = drafts.choose_candidate(lager_voll, draft.id, "IRLZ44PBF")
    assert (other.value("part"), other.value("manufacturer")) == ("IRLZ44PBF", "Vishay")
    assert other.value("aliases") == ["irlz44", "IRLZ44NPBF"]
    assert [f.path for f in other.files] == ["irlz44npbf.pdf"]

    with pytest.raises(ValueError, match="steht nicht in der Auswahlliste"):
        drafts.choose_candidate(lager_voll, draft.id, "942-ERFUNDEN")
    with pytest.raises(drafts.DraftNotFound):
        drafts.choose_candidate(lager_voll, "20261127T091500Z", "942-IRLZ44NPBF")


def test_auswahl_ersetzt_den_vorschlag_der_ki(lager_voll, shop):
    shop.keyword["irlz44"] = (8, [IRLZ44NPBF])
    draft = prepared(lager_voll, "irlz44")
    path = draft.folder / drafts.DRAFT_FILE
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    doc["fields"]["part"] = {"value": "IRLZ44N", "source": {"kind": "ai"}}
    doc["fields"]["manufacturer"] = {"value": "International Rectifier", "source": {"kind": "ai"}}
    doc["fields"]["aliases"] = {"value": ["irlz44"], "source": {"kind": "ai"}}
    doc["fields"]["notes"] = {"value": "Notiz der KI", "source": {"kind": "ai"}}
    path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")

    chosen = drafts.choose_candidate(lager_voll, draft.id, "942-IRLZ44NPBF")
    assert (chosen.value("manufacturer"), chosen.source("manufacturer")["kind"]) == ("Infineon Technologies", "api")
    assert chosen.value("aliases") == ["irlz44", "IRLZ44N"]
    assert chosen.source("aliases") == {"kind": "ai"}
    assert chosen.value("notes") == "Notiz der KI"  # was Mouser nicht liefert, bleibt


def test_auswaehlen_erst_wenn_fertig(lager_voll, shop):
    draft = drafts.create(lager_voll, "irlz44")
    with pytest.raises(ValueError, match="wird noch vorbereitet"):
        drafts.choose_candidate(lager_voll, draft.id, "942-IRLZ44NPBF")


# ------------------------------------------------------------------ Seite, API, CLI


@pytest.fixture()
def server(lager_voll, config_path):
    app = create_app(lager_voll, dict(CFG, write_token=""), config_path)
    return app, TestClient(app, client=("127.0.0.1", 50000))


def test_auswahlliste_auf_der_seite(server, lager_voll, shop):
    app, client = server
    shop.keyword["irlz44"] = (8, [IRLZ44NPBF, part("IRLZ44<b>", "Vishay & Co", ProductDetailUrl="javascript:alert(1)")])
    draft = drafts.create(lager_voll, "irlz44")
    app.state.worker.run_once()

    page = client.get(f"/vorschlag/{draft.id}").text
    assert '<h2 id="mouser-titel">Mouser</h2>' in page
    assert "mehrere mögliche Treffer" in page and "Übernommen ist davon nichts" in page
    assert page.count(f'action="/vorschlag/{draft.id}/mouser"') == 2
    assert 'name="nummer" value="942-IRLZ44NPBF"' in page
    assert f'href="{SHEET}"' in page  # Link zum Datenblatt bei Mouser
    # Angaben von Mouser werden sicher angezeigt.
    assert "IRLZ44&lt;b&gt;" in page and "Vishay &amp; Co" in page
    assert "javascript:alert" not in page
    assert 'name="bezeichnung" value="irlz44"' in page

    chosen = client.post(f"/vorschlag/{draft.id}/mouser", data={"nummer": "942-IRLZ44NPBF"}, follow_redirects=False)
    assert (chosen.status_code, chosen.headers["location"]) == (303, f"/vorschlag/{draft.id}?hinweis=mouser")
    page = client.get(chosen.headers["location"]).text
    assert "Die Angaben von Mouser stehen jetzt in den Feldern" in page
    assert 'name="bezeichnung" value="IRLZ44NPBF"' in page
    assert 'name="hersteller" value="Infineon Technologies"' in page
    assert "von Mouser" in page and "übernommen</span>" in page
    assert page.count(f'action="/vorschlag/{draft.id}/mouser"') == 1  # der andere bleibt wählbar
    assert "irlz44npbf.pdf" in page

    wrong = client.post(f"/vorschlag/{draft.id}/mouser", data={"nummer": "erfunden"})
    assert wrong.status_code == 400 and "steht nicht in der Auswahlliste" in wrong.text
    assert client.post("/vorschlag/20261127T091500Z/mouser", data={"nummer": "x"}).status_code == 404


def test_genauer_treffer_auf_der_seite(server, lager_voll, shop):
    app, client = server
    shop.exact["irlz44npbf"] = [IRLZ44NPBF]
    draft = drafts.create(lager_voll, "IRLZ44NPBF")
    app.state.worker.run_once()
    page = client.get(f"/vorschlag/{draft.id}").text
    assert "Genau ein Teil hat diese Bestellnummer" in page
    assert f'action="/vorschlag/{draft.id}/mouser"' not in page
    assert "Meintest du ein anderes" not in page
    assert page.count("von Mouser") == 4  # Bezeichnung, Hersteller, Beschreibung, Datenblatt

    saved = client.post(
        f"/vorschlag/{draft.id}",
        data={"bezeichnung": "IRLZ44NPBF", "kategorie": "mosfets", "name": "MOSFETs 55V 47A",
              "hersteller": "Infineon Technologies", "menge": "2"},
        follow_redirects=False,
    )
    assert saved.status_code == 303
    assert (lager_voll / "mosfets" / "IRLZ44NPBF" / "irlz44npbf.pdf").is_file()


def test_seite_ohne_mouser_zeigt_keinen_kasten(client, lager_voll):
    draft = prepared(lager_voll, "NE555", {})
    assert "mouser-titel" in client.get(f"/vorschlag/{draft.id}").text  # Hinweis „nicht eingerichtet“
    assert mouser.NOT_CONFIGURED in client.get(f"/vorschlag/{draft.id}").text


def test_auswahl_bei_schreibschutz(lager_voll, config_path, shop):
    app = create_app(lager_voll, dict(CFG, write_token="geheim"), config_path)
    client = TestClient(app, client=("127.0.0.1", 50000))
    shop.keyword["irlz44"] = (8, [IRLZ44NPBF])
    draft = prepared(lager_voll, "irlz44")
    page = client.get(f"/vorschlag/{draft.id}").text
    assert "IRLZ44NPBF" in page and f'action="/vorschlag/{draft.id}/mouser"' not in page
    assert client.post(f"/vorschlag/{draft.id}/mouser", data={"nummer": "942-IRLZ44NPBF"}).status_code == 403
    assert client.post(f"/api/v1/drafts/{draft.id}/mouser", json={"number": "942-IRLZ44NPBF"}).status_code == 403
    assert drafts.load(lager_voll, draft.id).mouser["match"] == "choice"


def test_einstellungen_zeigen_mouser_ohne_schluessel(server, client):
    _app, with_key = server
    page = with_key.get("/einstellungen/ki").text
    assert "Schlüssel eingetragen" in page and KEY not in page
    page = client.get("/einstellungen/ki").text
    assert '<h2 id="mouser-titel">Mouser</h2>' in page and "Schlüssel eingetragen" not in page


def test_api_auswahl(server, lager_voll, shop):
    app, client = server
    shop.keyword["irlz44"] = (8, [IRLZ44NPBF, IRLZ44PBF])
    draft_id = client.post("/api/v1/drafts", json={"input": "irlz44"}).json()["id"]
    assert client.get(f"/api/v1/drafts/{draft_id}").json()["mouser"] is None
    app.state.worker.run_once()

    body = client.get(f"/api/v1/drafts/{draft_id}").json()
    assert body["mouser"]["match"] == "choice"
    assert [c["mouser_number"] for c in body["mouser"]["candidates"]] == ["942-IRLZ44NPBF", "942-IRLZ44PBF"]
    assert KEY not in json.dumps(body)

    chosen = client.post(f"/api/v1/drafts/{draft_id}/mouser", json={"number": "942-IRLZ44PBF"})
    assert chosen.status_code == 200
    assert chosen.json()["fields"]["manufacturer"]["value"] == "Vishay"
    assert chosen.json()["mouser"]["match"] == "chosen"
    assert client.post(f"/api/v1/drafts/{draft_id}/mouser", json={"number": "nix"}).status_code == 400
    assert client.post("/api/v1/drafts/20261127T091500Z/mouser", json={"number": "x"}).status_code == 404


def test_cli_auswahl(lager_voll, shop, monkeypatch):
    monkeypatch.setattr(cli, "_require_root", lambda: lager_voll)
    monkeypatch.setattr(cli, "load_config", lambda: CFG)
    runner = CliRunner()
    shop.keyword["irlz44"] = (8, [IRLZ44NPBF, IRLZ44PBF])

    result = runner.invoke(cli.app, ["draft", "new", "irlz44"])
    assert result.exit_code == 0, result.output
    draft_id = drafts.entries(lager_voll)[0].id
    assert f"Mouser: Auswahlliste; übernehmen mit: lager draft pick {draft_id} <Nummer>" in result.output
    assert "942-IRLZ44NPBF  IRLZ44NPBF, Infineon Technologies: MOSFETs 55V 47A" in result.output

    picked = runner.invoke(cli.app, ["draft", "pick", draft_id, "942-IRLZ44NPBF"])
    assert picked.exit_code == 0, picked.output
    assert "Bezeichnung: IRLZ44NPBF  [von Mouser, https://www.mouser.de/ProductDetail/IRLZ44NPBF]" in picked.output
    assert "Mouser: Treffer gewählt, übernommen" in picked.output
    assert "* 942-IRLZ44NPBF" in picked.output
    as_json = runner.invoke(cli.app, ["draft", "pick", draft_id, "942-IRLZ44PBF", "--json"])
    assert json.loads(as_json.output)["fields"]["part"]["value"] == "IRLZ44PBF"
    assert runner.invoke(cli.app, ["draft", "pick", draft_id, "nix"]).exit_code == 1

    status = runner.invoke(cli.app, ["ai", "status", "--json"])
    assert json.loads(status.output)["mouser_eingerichtet"] is True
    assert KEY not in status.output


# ------------------------------------------------------------------ Zweiter Versuch ohne Mouser (D39)


def test_zweiter_versuch_ohne_mouser(lager_voll, shop):
    shop.exact["irlz44npbf"] = [IRLZ44NPBF]
    first = prepared(lager_voll, "IRLZ44NPBF")
    assert (first.mouser["match"], first.skip) == ("exact", ())
    asked = len(shop.calls)

    again = drafts.retry_with(lager_voll, first.id, "IRLZ44NPBF", ["mouser"])
    assert again.skip == ("mouser",) and again.as_dict(lager_voll)["skip"] == ["mouser"]
    assert drafts.process(lager_voll, again.id, CFG)
    ready = drafts.load(lager_voll, again.id)
    assert len(shop.calls) == asked  # Mouser wurde nicht gefragt
    assert (ready.mouser["candidates"], ready.mouser["selected"], ready.mouser["note"]) == ([], "", mouser.SKIPPED)
    assert ready.mouser["match"] != "exact"
    # Nichts kommt von Mouser: weder Werte noch das Datenblatt.
    assert ready.source("part") == {"kind": "input"} and ready.value("manufacturer") == ""
    assert ready.files == []

    # „Erneut vorbereiten“ bleibt dabei; erst ein neuer Versuch ohne Häkchen fragt Mouser wieder.
    drafts.requeue(lager_voll, ready.id)
    assert drafts.process(lager_voll, ready.id, CFG)
    assert len(shop.calls) == asked
    third = drafts.retry_with(lager_voll, ready.id, "IRLZ44NPBF")
    assert third.skip == ()
    assert drafts.process(lager_voll, third.id, CFG)
    assert drafts.load(lager_voll, third.id).mouser["match"] == "exact"


def test_ohne_mouser_fuellt_die_ki_alles(lager_voll, shop, monkeypatch):
    calls = []
    fake_llm(monkeypatch, {"einordnung": EINORDNUNG, "ausfuellen": AUSFUELLEN,
                           "quellen": {"datenblatt": -1, "quellen": []}}, calls)
    searches = []
    monkeypatch.setattr(websearch, "search", lambda base, query, limit=8: searches.append(query) or [])
    shop.exact["irlz44npbf"] = [IRLZ44NPBF]
    first = prepared(lager_voll, "IRLZ44NPBF", LLM_CFG)
    assert first.source("manufacturer")["kind"] == "api" and searches == []  # Recherche war nicht nötig

    again = drafts.retry_with(lager_voll, first.id, "IRLZ44NPBF", ["mouser"])
    assert drafts.process(lager_voll, again.id, LLM_CFG)
    ready = drafts.load(lager_voll, again.id)
    assert searches  # jetzt sucht die Recherche im Netz
    assert (ready.value("part"), ready.source("part")) == ("IRLZ44N", {"kind": "ai"})
    assert (ready.value("manufacturer"), ready.source("manufacturer")) == ("International Rectifier", {"kind": "ai"})
    assert ready.value("category") == "mosfets" and ready.value("notes")
    # Die KI erfährt beim Vorausfüllen nichts von Mouser.
    fill = [body for name, body in calls if name == "ausfuellen"][-1]
    assert "Mouser" not in fill["messages"][1]["content"]


def test_nur_bekannte_stufen_lassen_sich_ueberspringen(lager_voll, shop):
    first = prepared(lager_voll, "IRLZ44NPBF")
    with pytest.raises(ValueError, match="lässt sich nicht überspringen: research"):
        drafts.retry_with(lager_voll, first.id, "IRLZ44NPBF", ["research"])
    assert [d.id for d in drafts.entries(lager_voll)] == [first.id]  # nichts geändert
    # In draft.yaml von Hand eingetragene fremde Stufen zählen nicht.
    path = first.folder / drafts.DRAFT_FILE
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    doc["skip"] = ["research", "mouser", "mouser", 7]
    path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    assert drafts.load(lager_voll, first.id).skip == ("mouser",)


def test_erneut_vorbereiten_ohne_mouser_auf_der_seite(server, lager_voll, shop):
    app, client = server
    shop.exact["irlz44npbf"] = [IRLZ44NPBF]
    client.post("/neu/vorschlag", data={"eingabe": "IRLZ44NPBF", "lagerfach": "A-03-2"})
    app.state.worker.run_once()
    (old,) = drafts.entries(lager_voll)
    page = client.get(f"/vorschlag/{old.id}").text
    # Zwei Knöpfe nebeneinander; beide führen erst zur Seite mit dem Suchbegriff.
    assert 'class="act act-retry" aria-label="Erneut vorbereiten" title="Erneut vorbereiten">' in page
    assert 'class="act act-retry" aria-label="Erneut vorbereiten ohne Mouser" title="Erneut vorbereiten ohne Mouser">' in page
    assert '<input type="hidden" name="mouser" value="ohne">' in page
    assert 'name="ohne_mouser"' not in page
    assert "Falscher Suchbegriff?" not in page and "Neu suchen" not in page
    assert f'<form action="/vorschlag/{old.id}/erneut" method="post">' not in page

    step = client.get(f"/vorschlag/{old.id}/erneut", params={"mouser": "ohne"}).text
    assert "<h1>Erneut vorbereiten ohne Mouser</h1>" in step
    assert 'name="eingabe" value="IRLZ44NPBF"' in step and '<input type="hidden" name="mouser" value="ohne">' in step
    assert "Mouser wird nicht gefragt" in step and "Das Lagerfach „A-03-2“ bleibt." in step
    assert f'href="/vorschlag/{old.id}">Abbrechen</a>' in step
    plain = client.get(f"/vorschlag/{old.id}/erneut").text
    assert "<h1>Erneut vorbereiten</h1>" in plain and '<input type="hidden" name="mouser" value="">' in plain
    assert "laufen die Schritte am selben Vorschlag noch einmal" in plain
    assert drafts.entries(lager_voll)[0].id == old.id  # Ansehen ändert nichts

    again = client.post(f"/vorschlag/{old.id}/erneut", data={"mouser": "ohne", "eingabe": "IRLZ44NPBF"}, follow_redirects=False)
    (new,) = drafts.entries(lager_voll)
    assert new.id != old.id
    assert (again.status_code, again.headers["location"]) == (303, f"/vorschlag/{new.id}")
    assert (new.input, new.skip, new.location, new.status) == ("IRLZ44NPBF", ("mouser",), "A-03-2", "queued")
    asked = len(shop.calls)
    app.state.worker.run_once()
    assert len(shop.calls) == asked  # Mouser wurde nicht gefragt
    page = client.get(f"/vorschlag/{new.id}").text
    assert mouser.SKIPPED in page and 'name="lagerfach" value="A-03-2"' in page
    assert drafts.load(lager_voll, new.id).source("part") == {"kind": "input"}  # nichts von Mouser
    assert 'class="act act-retry" aria-label="Erneut vorbereiten mit Mouser" title="Erneut vorbereiten mit Mouser">' in page and 'name="mouser" value="mit"' in page

    # Zurück: „mit Mouser“ fängt wieder von vorn an und fragt Mouser.
    client.post(f"/vorschlag/{new.id}/erneut", data={"mouser": "mit"})
    (third,) = drafts.entries(lager_voll)
    assert third.id != new.id and third.skip == ()
    app.state.worker.run_once()
    assert drafts.load(lager_voll, third.id).mouser["match"] == "exact"
    # Der einfache Knopf bleibt beim selben Vorschlag, solange der Suchbegriff derselbe ist.
    same = client.post(f"/vorschlag/{third.id}/erneut", data={"eingabe": " IRLZ44NPBF "}, follow_redirects=False)
    assert same.headers["location"] == f"/vorschlag/{third.id}"
    assert [d.id for d in drafts.entries(lager_voll)] == [third.id]


def test_erneut_vorbereiten_mit_anderem_suchbegriff(server, lager_voll, shop):
    app, client = server
    shop.exact["irlz44npbf"] = [IRLZ44NPBF]
    client.post("/neu/vorschlag", data={"eingabe": "IRLZ44", "lagerfach": "A-03-2"})
    app.state.worker.run_once()
    (old,) = drafts.entries(lager_voll)

    # Einfacher Knopf, anderer Suchbegriff: neuer Vorschlag mit dieser Eingabe.
    again = client.post(f"/vorschlag/{old.id}/erneut", data={"eingabe": "IRLZ44NPBF"}, follow_redirects=False)
    (new,) = drafts.entries(lager_voll)
    assert new.id != old.id
    assert (again.status_code, again.headers["location"]) == (303, f"/vorschlag/{new.id}")
    assert (new.input, new.skip, new.location, new.status) == ("IRLZ44NPBF", (), "A-03-2", "queued")
    assert client.get(f"/vorschlag/{old.id}").status_code == 404  # der alte liegt im Papierkorb
    app.state.worker.run_once()
    assert drafts.load(lager_voll, new.id).mouser["match"] == "exact"

    # „ohne Mouser“ mit anderem Suchbegriff: neuer Vorschlag, Mouser wird nicht gefragt.
    asked = len(shop.calls)
    client.post(f"/vorschlag/{new.id}/erneut", data={"mouser": "ohne", "eingabe": "IRLZ44N"})
    (third,) = drafts.entries(lager_voll)
    assert (third.input, third.skip, third.location) == ("IRLZ44N", ("mouser",), "A-03-2")
    app.state.worker.run_once()
    assert len(shop.calls) == asked
    # Ein Vorschlag ohne Mouser bleibt ohne Mouser, wenn nur der Suchbegriff wechselt.
    client.post(f"/vorschlag/{third.id}/erneut", data={"eingabe": "IRLZ44"})
    (fourth,) = drafts.entries(lager_voll)
    assert (fourth.input, fourth.skip) == ("IRLZ44", ("mouser",))
    app.state.worker.run_once()

    # Eine zu lange Eingabe: zurück zur Seite, nichts ändert sich.
    long = client.post(f"/vorschlag/{fourth.id}/erneut", data={"eingabe": "x" * 201})
    assert long.status_code == 400 and "Die Eingabe ist zu lang" in long.text
    assert "<h1>Erneut vorbereiten</h1>" in long.text
    assert [d.id for d in drafts.entries(lager_voll)] == [fourth.id]
    assert client.get("/vorschlag/20261127T091500Z/erneut").status_code == 404


def test_erneut_vorbereiten_waehrend_der_vorbereitung(client, lager_voll):
    client.post("/neu/vorschlag", data={"eingabe": "NE555"})
    (draft,) = drafts.entries(lager_voll)
    # Solange der Vorschlag wartet oder läuft, gibt es nichts zu wiederholen.
    waiting = client.get(f"/vorschlag/{draft.id}/erneut", follow_redirects=False)
    assert (waiting.status_code, waiting.headers["location"]) == (303, f"/vorschlag/{draft.id}")


def test_ohne_schluessel_kein_knopf_ohne_mouser(client, app, lager_voll):
    client.post("/neu/vorschlag", data={"eingabe": "NE555"})
    app.state.worker.run_once()
    (draft,) = drafts.entries(lager_voll)
    page = client.get(f"/vorschlag/{draft.id}").text
    # Den einfachen Knopf gibt es immer: Über ihn lässt sich der Suchbegriff ändern.
    assert "ohne Mouser" not in page and 'class="act act-retry" aria-label="Erneut vorbereiten" title="Erneut vorbereiten">' in page


def test_api_und_cli_ohne_mouser(server, lager_voll, shop, monkeypatch):
    app, client = server
    shop.exact["irlz44npbf"] = [IRLZ44NPBF]
    first = client.post("/api/v1/drafts", json={"input": "IRLZ44NPBF"}).json()
    assert first["skip"] == []
    app.state.worker.run_once()
    again = client.post(f"/api/v1/drafts/{first['id']}/retry", json={"input": "IRLZ44NPBF", "skip": ["mouser"]})
    assert again.status_code == 201 and again.json()["skip"] == ["mouser"]
    wrong = client.post(f"/api/v1/drafts/{again.json()['id']}/retry", json={"input": "x", "skip": ["ki"]})
    assert wrong.status_code == 400 and "lässt sich nicht überspringen" in wrong.json()["detail"]
    # Von vorn, ohne neuen Suchbegriff: wie der Knopf „Erneut vorbereiten ohne Mouser“.
    fresh = client.post(f"/api/v1/drafts/{again.json()['id']}/restart", json={"skip": ["mouser"]})
    assert fresh.status_code == 201
    assert (fresh.json()["input"], fresh.json()["skip"], fresh.json()["status"]) == ("IRLZ44NPBF", ["mouser"], "queued")
    assert client.get(f"/api/v1/drafts/{again.json()['id']}").status_code == 404  # der alte ist im Papierkorb
    assert client.post(f"/api/v1/drafts/{fresh.json()['id']}/restart", json={"skip": ["ki"]}).status_code == 400
    assert client.post("/api/v1/drafts/20261127T091500Z/restart", json={}).status_code == 404
    again = fresh

    monkeypatch.setattr(cli, "_require_root", lambda: lager_voll)
    monkeypatch.setattr(cli, "load_config", lambda: CFG)
    runner = CliRunner()
    asked = len(shop.calls)
    # Ohne Suchbegriff bleibt es beim bisherigen; mit --ohne-mouser wird Mouser nicht gefragt.
    result = runner.invoke(cli.app, ["draft", "retry", again.json()["id"], "--ohne-mouser"])
    assert result.exit_code == 0, result.output
    assert len(shop.calls) == asked
    assert "Eingabe: „IRLZ44NPBF“" in result.output and mouser.SKIPPED in result.output
    (draft,) = drafts.entries(lager_voll)
    with_mouser = runner.invoke(cli.app, ["draft", "retry", draft.id, "--json"])
    assert json.loads(with_mouser.output)["mouser"]["match"] == "exact"


# ------------------------------------------------------------------ Produktbild als Bauteilbild (D40)

BILD = "http://93.184.216.34/images/irlz44npbf.jpg"  # öffentliche Adresse als Zahl
BILD_ANDERES = "http://93.184.216.34/images/irlz44pbf.png"
JPEG = b"\xff\xd8\xff\xe0" + b"produktbild"
PNG = b"\x89PNG\r\n\x1a\n" + b"anderes-produktbild"


@pytest.fixture()
def bilder(monkeypatch):
    """Attrappe für das Laden von Bildern: Adresse -> (Endung, Inhalt); merkt sich die Abrufe."""
    store = {BILD: ("jpg", JPEG), BILD_ANDERES: ("png", PNG)}
    calls = []

    def fetch_image(url):
        calls.append(url)
        if url not in store:
            raise websearch.WebError("Die Seite antwortet mit Fehler 404.")
        return store[url]

    monkeypatch.setattr(websearch, "fetch_image", fetch_image)
    return calls


def test_produktbild_wird_das_bauteilbild(lager_voll, shop, bilder):
    shop.exact["irlz44npbf"] = [dict(IRLZ44NPBF, ImagePath=BILD)]
    ready = prepared(lager_voll, "IRLZ44NPBF")
    assert bilder == [BILD]
    assert ready.mouser["candidates"][0]["image_url"] == BILD
    assert ready.mouser["image"] == {"url": BILD, "file": "images/bild.jpg"}
    assert ready.image == "images/bild.jpg"
    (picture,) = [f for f in ready.files if f.path == "images/bild.jpg"]
    assert picture.source == {"kind": "api", "name": "Mouser", "url": BILD}
    assert (ready.folder / "images" / "bild.jpg").read_bytes() == JPEG

    part_dir, errors = drafts.save(lager_voll, ready.id, "mosfets", "IRLZ44NPBF", {})
    assert errors == []
    assert (part_dir / "images" / "bild.jpg").read_bytes() == JPEG


def test_produktbild_geht_vor_dem_eigenen_foto(lager_voll, shop, bilder, monkeypatch):
    """Das Foto zeigt oft nur das Etikett der Tüte; das Bild von Mouser zeigt das Bauteil."""
    calls = []
    fake_llm(monkeypatch, {
        "foto": {"gelesen": ["IRLZ44NPBF"], "suchbegriff": "IRLZ44NPBF", "gesehen": "Etikett", "sicherheit": "hoch"},
        "einordnung": EINORDNUNG, "ausfuellen": AUSFUELLEN, "quellen": {"datenblatt": -1, "quellen": []},
    }, calls)
    monkeypatch.setattr(websearch, "search", lambda base, query, limit=8: [])
    shop.exact["irlz44npbf"] = [dict(IRLZ44NPBF, ImagePath=BILD)]
    draft = drafts.create_from_photos(lager_voll, [("a.jpg", JPEG)])
    assert drafts.process(lager_voll, draft.id, LLM_CFG)
    ready = drafts.load(lager_voll, draft.id)
    assert sorted(f.path for f in ready.files if f.path.startswith("images/")) == ["images/bild.jpg", "images/foto-1.jpg"]
    assert ready.image == "images/bild.jpg"


def test_anderer_treffer_ersetzt_das_produktbild(lager_voll, shop, bilder):
    shop.keyword["irlz44"] = (8, [dict(IRLZ44NPBF, ImagePath=BILD), dict(IRLZ44PBF, ImagePath=BILD_ANDERES)])
    ready = prepared(lager_voll, "irlz44")
    assert ready.mouser["match"] == "choice" and ready.image == "" and bilder == []  # noch nichts übernommen

    first = drafts.choose_candidate(lager_voll, ready.id, "942-IRLZ44NPBF")
    assert first.image == "images/bild.jpg"
    second = drafts.choose_candidate(lager_voll, ready.id, "942-IRLZ44PBF")
    assert second.image == "images/bild.png" and second.mouser["image"]["url"] == BILD_ANDERES
    assert [f.path for f in second.files if f.path.startswith("images/")] == ["images/bild.png"]
    assert not (second.folder / "images" / "bild.jpg").exists()
    assert (second.folder / "images" / "bild.png").read_bytes() == PNG
    # Denselben Treffer noch einmal wählen lädt nicht noch einmal.
    drafts.choose_candidate(lager_voll, ready.id, "942-IRLZ44PBF")
    assert bilder == [BILD, BILD_ANDERES]


def test_produktbild_fehlt_oder_laedt_nicht(lager_voll, shop, bilder):
    shop.exact["irlz44npbf"] = [dict(IRLZ44NPBF, ImagePath="http://93.184.216.34/images/fehlt.jpg")]
    ready = prepared(lager_voll, "IRLZ44NPBF")
    # Der Vorschlag ist trotzdem fertig, nur ohne Bild.
    assert (ready.status, ready.mouser["match"], ready.mouser["image"], ready.image) == ("ready", "exact", None, "")
    assert any("Produktbild von Mouser nicht geladen" in entry["text"] for entry in ready.log)
    # Unsichere Adressen kommen gar nicht erst in den Vorschlag.
    shop.exact["ne555p"] = [part("NE555P", ImagePath="javascript:alert(1)")]
    assert prepared(lager_voll, "NE555P").mouser["candidates"][0]["image_url"] == ""


def test_eigenes_bauteilbild_im_vorschlag_bleibt(lager_voll, shop, bilder):
    shop.keyword["irlz44"] = (8, [dict(IRLZ44NPBF, ImagePath=BILD)])
    ready = prepared(lager_voll, "irlz44")
    # Lukas hat von Hand ein Bild dazugelegt (ohne Herkunft von Mouser).
    (ready.folder / "images").mkdir()
    (ready.folder / "images" / "bild.png").write_bytes(PNG)
    path = ready.folder / drafts.DRAFT_FILE
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    doc["files"].append({"path": "images/bild.png", "source": {}})
    path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")

    chosen = drafts.choose_candidate(lager_voll, ready.id, "942-IRLZ44NPBF")
    assert bilder == [] and chosen.mouser["image"] is None
    assert (chosen.folder / "images" / "bild.png").read_bytes() == PNG
