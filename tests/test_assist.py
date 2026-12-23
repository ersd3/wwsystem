"""Tests für die KI-Hilfe bei Vorschlägen (llm.py, assist.py): Einstellungen, Anfrage, Fehler,
Stufe im Vorschlag, Seite, API und CLI. LM Studio wird nie wirklich gefragt (conftest.py)."""
import io
import json
import urllib.error

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from lager import assist, cli, config, drafts, llm
from lager.server.app import create_app

LLM_CFG = {"llm": {"base_url": "http://127.0.0.1:1235/v1/", "model": "meta/muse-glimmer"}}
ANSWER = {
    "suchbegriffe": ["IRLZ44N", "IRLZ44", "unbekannt", "irlz44n"],
    "art": "haendlerteil",
    "hauptchips": [],
    "hersteller": "Infineon",
    "gehaeuse": "TO-220",
    "beschreibung": "N-Kanal-MOSFET",
    "sicherheit": "hoch",
}


def fake_lm(monkeypatch, answer=None, *, content=None, finish="stop", error=None, calls=None):
    """Ersetzt LM Studio: antwortet mit `answer` (oder `content`) oder löst `error` aus."""

    def post(url, body, timeout):
        if calls is not None:
            calls.append((url, body, timeout))
        if error is not None:
            raise error
        text = content if content is not None else json.dumps(answer if answer is not None else ANSWER)
        return {
            "model": body["model"],
            "choices": [{"message": {"content": text}, "finish_reason": finish}],
            "usage": {"completion_tokens": 42},
        }

    monkeypatch.setattr(llm, "_post", post)


def settings() -> llm.LlmSettings:
    return llm.LlmSettings.from_config(LLM_CFG)


# ------------------------------------------------------------------ Einstellungen


def test_einstellungen_aus_config():
    s = settings()
    assert (s.base_url, s.model) == ("http://127.0.0.1:1235/v1", "meta/muse-glimmer")
    assert s.reasoning_effort == "low"  # Empfehlung aus dem Probelauf
    assert s.timeout == llm.DEFAULT_TIMEOUT
    custom = llm.LlmSettings.from_config(
        {"llm": {"base_url": "http://x/v1", "model": "m", "reasoning_effort": "", "timeout": "30"}}
    )
    assert (custom.reasoning_effort, custom.timeout) == ("", 30.0)
    for cfg in ({}, None, {"llm": None}, {"llm": "kaputt"}, {"llm": {"model": "m"}}):
        assert llm.LlmSettings.from_config(cfg) is None
    # Ohne Modell gilt Muse Glimmer (Standard, Wunsch von Lukas).
    default = llm.LlmSettings.from_config({"llm": {"base_url": "http://x/v1", "model": " "}})
    assert default.model == "meta/muse-glimmer"


def test_vorlage_richtet_die_ki_ein():
    cfg = config.load_config(config.PROJECT_DIR / config.EXAMPLE_NAME)
    s = llm.LlmSettings.from_config(cfg)
    assert (s.model, s.reasoning_effort, s.timeout) == ("meta/muse-glimmer", "low", llm.DEFAULT_TIMEOUT)
    assert cfg["mouser"]["api_key"] == ""  # Schlüssel nie in der Vorlage (sie ist öffentlich)


# ------------------------------------------------------------------ Anfrage


def test_anfrage_an_lm_studio(monkeypatch):
    calls = []
    fake_lm(monkeypatch, calls=calls)
    answer, info = llm.chat_json(settings(), "System", "irlz44", assist.SCHEMA, "einordnung")

    assert answer == ANSWER
    assert info["model"] == "meta/muse-glimmer" and info["tokens"] == 42
    ((url, body, timeout),) = calls
    assert url == "http://127.0.0.1:1235/v1/chat/completions"
    assert timeout == llm.DEFAULT_TIMEOUT
    assert body["messages"] == [
        {"role": "system", "content": "System"},
        {"role": "user", "content": "irlz44"},
    ]
    assert body["reasoning_effort"] == "low" and body["max_tokens"] == llm.MAX_TOKENS
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["response_format"]["json_schema"]["schema"] == assist.SCHEMA


def http_error(code: int, payload: bytes) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("http://x", code, "Fehler", {}, io.BytesIO(payload))


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({"error": urllib.error.URLError(ConnectionRefusedError("verweigert"))},
         "unter http://127.0.0.1:1235/v1 nicht erreichbar"),
        ({"error": TimeoutError("timed out")}, "nicht erreichbar"),
        ({"error": http_error(404, b'{"error": {"message": "Model not loaded"}}')},
         "LM Studio meldet einen Fehler (404): Model not loaded"),
        ({"error": http_error(500, b"kein json")}, "LM Studio meldet einen Fehler (500)"),
        ({"finish": "length"}, "abgeschnitten"),
        ({"content": "Gerne! Hier ist die Antwort."}, "kein gültiges JSON"),
        ({"content": "[1, 2]"}, "nicht die verlangte Form"),
    ],
)
def test_fehler_werden_verstaendlich(monkeypatch, kwargs, expected):
    fake_lm(monkeypatch, **kwargs)
    with pytest.raises(llm.LlmError, match=None) as caught:
        llm.chat_json(settings(), "System", "x", assist.SCHEMA)
    assert expected in str(caught.value)


def test_unerwartete_antwort(monkeypatch):
    monkeypatch.setattr(llm, "_post", lambda url, body, timeout: {"choices": []})
    with pytest.raises(llm.LlmError, match="unerwartete Antwort"):
        llm.chat_json(settings(), "System", "x", assist.SCHEMA)


def test_platzhalter_werden_leer():
    assert llm.clean_text("  Infineon  ") == "Infineon"
    for value in ("unbekannt", "N/A", "-", None, "Unknown"):
        assert llm.clean_text(value) == ""
    assert llm.clean_list(["IRLZ44N", "irlz44n", "unbekannt", 5, None, {"x": 1}, ""]) == ["IRLZ44N", "5"]
    assert llm.clean_list("kein Liste") == []


def test_ki_abschnitt_wird_bereinigt():
    cleaned = assist.clean({"kind": "erfunden", "seconds": "x", "search_terms": "IRLZ44N",
                            "confidence": "sehr hoch", "manufacturer": "n/a", "extra": 1})
    assert cleaned == assist.EMPTY
    assert assist.clean(None) == assist.EMPTY


# ------------------------------------------------------------------ Stufe im Vorschlag


def test_ki_stufe_schreibt_hinweise(lager_voll, monkeypatch):
    fake_lm(monkeypatch)
    draft = drafts.create(lager_voll, "irlz44 mosfet to220")
    assert drafts.process(lager_voll, draft.id, LLM_CFG) is True

    ready = drafts.load(lager_voll, draft.id)
    assert ready.status == "ready"
    ai = ready.ai
    assert ai["search_terms"] == ["IRLZ44N", "IRLZ44"]  # ohne Platzhalter und Doppelte
    assert (ai["kind"], ai["confidence"]) == ("part", "high")
    assert (ai["manufacturer"], ai["package"], ai["description"]) == ("Infineon", "TO-220", "N-Kanal-MOSFET")
    assert ai["model"] == "meta/muse-glimmer" and ai["note"] == ""
    # Seit D34 füllt die letzte Stufe vor (die Attrappe antwortet überall gleich): Herkunft
    # „Vorschlag der KI“. Ohne neue Bezeichnung bleibt die aus der Eingabe.
    assert ready.value("part") == "irlz44 mosfet to220"
    assert (ready.value("manufacturer"), ready.source("manufacturer")) == ("Infineon", {"kind": "ai"})
    assert (ready.value("name"), ready.source("name")) == ("N-Kanal-MOSFET", {"kind": "ai"})

    doc = yaml.safe_load((draft.folder / "draft.yaml").read_text(encoding="utf-8"))
    assert doc["ai"]["kind"] == "part" and doc["ai"]["search_terms"] == ["IRLZ44N", "IRLZ44"]


FILL = {
    "bezeichnung": "IRLZ44N", "kategorie": "MOSFETs", "unterkategorie": "n-kanal",
    "beschreibung": "MOSFET N-Kanal 55 V / 47 A, TO-220", "hersteller": "Infineon",
    "aliase": ["IRLZ44NPBF", "irlz44n", "IRLZ44N"], "notizen": "Logic-Level: schaltet ab 5 V Gate.\nVDS max 55 V",
}


def test_ki_fuellt_vor_nach_den_regeln_von_lukas(lager_voll):
    """D34: Bezeichnung, Kategorie, Unterkategorie, Beschreibung, Hersteller, Aliase vorausfüllen;
    Belegtes bleibt; Notizen frei, mit Vermerk."""
    doc = {
        "input": "irlz44 mosfet to220",
        "fields": {
            "part": {"value": "irlz44 mosfet to220", "source": {"kind": "input"}},
            "manufacturer": {"value": "Infineon Technologies", "source": {"kind": "web", "url": "https://x"}},
        },
    }
    filled = assist.fill(doc, FILL, assist.lager_categories(lager_voll))
    f = doc["fields"]
    assert f["part"] == {"value": "IRLZ44N", "source": {"kind": "ai"}}  # Eingabe ersetzt
    assert f["category"]["value"] == "mosfets"  # über den Anzeigenamen gefunden
    assert f["subcategory"]["value"] == "n-kanal"
    assert f["manufacturer"]["value"] == "Infineon Technologies"  # belegt: bleibt
    assert f["name"]["value"] == "MOSFET N-Kanal 55 V / 47 A, TO-220"
    # Aliase ohne die Bezeichnung selbst und ohne Doppelte; die Eingabe bleibt auffindbar.
    assert f["aliases"]["value"] == ["IRLZ44NPBF", "irlz44 mosfet to220"]
    assert f["notes"]["value"] == f"{assist.NOTES_HEADER}\nLogic-Level: schaltet ab 5 V Gate.\nVDS max 55 V"
    assert set(filled) == {"part", "category", "subcategory", "name", "aliases", "notes"}


def test_ki_ueberschreibt_nichts_von_lukas_oder_schnittstellen(lager_voll):
    doc = {"input": "x", "fields": {
        "part": {"value": "Mein Name", "source": {"kind": "api", "name": "Mouser"}},
        "notes": {"value": "eigene Notiz", "source": {"kind": "input"}},
        "category": {"value": "widerstaende", "source": {"kind": "api"}},
    }}
    assist.fill(doc, dict(FILL, kategorie="Sensoren"), assist.lager_categories(lager_voll))
    f = doc["fields"]
    assert f["part"]["value"] == "Mein Name" and f["category"]["value"] == "widerstaende"
    assert f["notes"]["value"] == "eigene Notiz"
    other = {"input": "y", "fields": {}}
    assist.fill(other, dict(FILL, kategorie="Sensoren"), [])
    assert other["fields"]["category"]["value"] == "Sensoren"  # keine passende: neuer Name


def test_vorausfuellen_mit_datenblatt_und_auf_der_seite(lager_voll, config_path, monkeypatch):
    calls = []

    def post(url, body, timeout):
        name = body["response_format"]["json_schema"]["name"]
        calls.append((name, body["messages"][1]["content"]))
        answer = FILL if name == "ausfuellen" else ANSWER
        return {"model": body["model"], "choices": [{"message": {"content": json.dumps(answer)}, "finish_reason": "stop"}]}

    monkeypatch.setattr(llm, "_post", post)
    app = create_app(lager_voll, {"write_token": "", **LLM_CFG}, config_path)
    browser = TestClient(app)
    browser.post("/neu/vorschlag", data={"eingabe": "irlz44 mosfet to220"})
    app.state.worker.run_once()
    (draft,) = drafts.entries(lager_voll)

    question = dict(calls)["ausfuellen"]
    assert "- mosfets: MOSFETs; p-kanal" in question  # Kategorien des Lagers
    page = browser.get(f"/vorschlag/{draft.id}").text
    assert 'name="bezeichnung" value="IRLZ44N"' in page
    assert '<option value="mosfets" selected>' in page
    assert 'name="neue_unterkategorie" value="n-kanal"' in page  # gibt es noch nicht
    assert assist.NOTES_HEADER in page
    assert page.count("source-ai") >= 6


def test_ohne_eingerichtete_ki(lager_voll):
    draft = drafts.create(lager_voll, "NE555")
    assert drafts.process(lager_voll, draft.id, {}) is True
    ready = drafts.load(lager_voll, draft.id)
    assert ready.status == "ready"
    assert ready.ai["note"] == assist.NOT_CONFIGURED


def test_tests_fragen_nie_ein_echtes_modell(lager_voll):
    """Die Sperre aus conftest.py greift: Ohne Attrappe scheitert die Stufe, statt ins Netz zu gehen."""
    draft = drafts.create(lager_voll, "NE555")
    drafts.process(lager_voll, draft.id, LLM_CFG)
    assert "echtes Sprachmodell" in drafts.load(lager_voll, draft.id).error


def test_ki_nicht_erreichbar_und_erneut_vorbereiten(lager_voll, monkeypatch):
    fake_lm(monkeypatch, error=urllib.error.URLError(ConnectionRefusedError("verweigert")))
    draft = drafts.create(lager_voll, "irlz44 mosfet to220")
    drafts.process(lager_voll, draft.id, LLM_CFG)
    failed = drafts.load(lager_voll, draft.id)
    assert failed.status == "failed" and failed.reviewable
    assert failed.error.startswith("Die KI ist unter http://127.0.0.1:1235/v1 nicht erreichbar")
    assert failed.value("part") == "irlz44 mosfet to220"  # Stufe 1 lief schon

    fake_lm(monkeypatch)  # LM Studio läuft jetzt
    assert drafts.requeue(lager_voll, draft.id).status == "queued"
    assert drafts.process_pending(lager_voll, LLM_CFG) == 1
    ready = drafts.load(lager_voll, draft.id)
    assert (ready.status, ready.error) == ("ready", "")
    assert ready.ai["search_terms"] == ["IRLZ44N", "IRLZ44"]


def test_erneut_vorbereiten_geht_nicht_waehrend_der_arbeit(lager_voll):
    draft = drafts.create(lager_voll, "NE555")
    (draft.folder / drafts.LOCK_FILE).touch()
    with pytest.raises(ValueError, match="gerade vorbereitet"):
        drafts.requeue(lager_voll, draft.id)
    (draft.folder / drafts.LOCK_FILE).unlink()
    assert drafts.requeue(lager_voll, draft.id).status == "queued"  # wartet schon: bleibt so
    with pytest.raises(drafts.DraftNotFound):
        drafts.requeue(lager_voll, "20261127T091500Z")


# ------------------------------------------------------------------ Seite, API, CLI


@pytest.fixture()
def ki_client(lager_voll, config_path):
    """Server mit eingerichteter KI (Attrappe statt LM Studio, siehe fake_lm)."""
    app = create_app(lager_voll, {"write_token": "", **LLM_CFG}, config_path)
    return app, TestClient(app)


def test_seite_zeigt_hinweise_der_ki(ki_client, lager_voll, monkeypatch):
    app, browser = ki_client
    fake_lm(monkeypatch)
    browser.post("/neu/vorschlag", data={"eingabe": "irlz44 mosfet to220"})
    assert app.state.worker.run_once() == 1
    (draft,) = drafts.entries(lager_voll)

    page = browser.get(f"/vorschlag/{draft.id}").text
    assert "Hinweise der KI" in page and "Ohne Beleg" in page
    assert 'data-fill="bezeichnung" data-value="IRLZ44N"' in page
    assert 'data-fill="hersteller" data-value="Infineon"' in page
    assert 'data-fill="name" data-value="N-Kanal-MOSFET"' in page
    assert "Händlerteil (bestimmtes Bauteil mit Hersteller-Teilenummer)" in page
    assert "Sicherheit der KI" in page and "meta/muse-glimmer" in page
    assert 'name="hersteller" value="Infineon"' in page and 'name="name" value="N-Kanal-MOSFET"' in page
    assert '<span class="source-badge source-ai">Vorschlag der KI, ohne Beleg – bitte prüfen</span>' in page
    assert f'action="/vorschlag/{draft.id}/erneut"' in page

    data = browser.get(f"/api/v1/drafts/{draft.id}").json()
    assert data["ai"]["search_terms"] == ["IRLZ44N", "IRLZ44"] and data["ai"]["kind"] == "part"


def test_seite_bei_fehler_und_erneut(ki_client, lager_voll, monkeypatch):
    app, browser = ki_client
    fake_lm(monkeypatch, error=urllib.error.URLError(ConnectionRefusedError("verweigert")))
    browser.post("/neu/vorschlag", data={"eingabe": "NE555"})
    app.state.worker.run_once()
    (draft,) = drafts.entries(lager_voll)

    page = browser.get(f"/vorschlag/{draft.id}").text
    assert "Beim Vorbereiten ist ein Fehler aufgetreten: Die KI ist unter" in page
    assert f'action="/vorschlag/{draft.id}/erneut"' in page
    assert 'name="bezeichnung" value="NE555"' in page  # von Hand weiter möglich
    assert "Fehler beim Vorbereiten" in browser.get("/neu").text

    fake_lm(monkeypatch)
    response = browser.post(f"/vorschlag/{draft.id}/erneut", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == f"/vorschlag/{draft.id}"
    assert "wird im Hintergrund vorbereitet" in browser.get(f"/vorschlag/{draft.id}").text
    assert app.state.worker.run_once() == 1
    assert drafts.load(lager_voll, draft.id).ai["search_terms"] == ["IRLZ44N", "IRLZ44"]
    assert browser.post("/vorschlag/20261127T091500Z/erneut").status_code == 404


def test_seite_ohne_eingerichtete_ki(client, app, lager_voll):
    client.post("/neu/vorschlag", data={"eingabe": "NE555"})
    app.state.worker.run_once()
    (draft,) = drafts.entries(lager_voll)
    page = client.get(f"/vorschlag/{draft.id}").text
    assert "Die KI ist nicht eingerichtet" in page and "data-fill" not in page


def test_erneut_bei_schreibschutz(geschuetzt, lager_voll):
    draft = drafts.create(lager_voll, "NE555")
    drafts.process(lager_voll, draft.id)
    assert geschuetzt.post(f"/vorschlag/{draft.id}/erneut").status_code == 403
    assert "/erneut" not in geschuetzt.get(f"/vorschlag/{draft.id}").text


def test_cli_vorbereiten_mit_ki(lager_voll, monkeypatch):
    monkeypatch.setattr(cli, "_require_root", lambda: lager_voll)
    monkeypatch.setattr(cli, "load_config", lambda: LLM_CFG)
    fake_lm(monkeypatch)
    runner = CliRunner()

    result = runner.invoke(cli.app, ["draft", "new", "irlz44 mosfet to220"])
    assert result.exit_code == 0, result.output
    assert "Hinweise der KI (ohne Beleg, nicht in den Feldern):" in result.output
    assert "Suchbegriffe: IRLZ44N, IRLZ44" in result.output
    assert "Hersteller: Infineon" in result.output
    (draft,) = drafts.entries(lager_voll)

    fake_lm(monkeypatch, answer=dict(ANSWER, suchbegriffe=["IRLZ44NPBF"]))
    result = runner.invoke(cli.app, ["draft", "prepare", draft.id, "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["ai"]["search_terms"] == ["IRLZ44NPBF"]
    assert runner.invoke(cli.app, ["draft", "prepare", "20261127T091500Z"]).exit_code == 1
