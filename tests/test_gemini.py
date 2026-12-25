"""Tests für Gemini als KI (gemini.py): Zugang, Anfrage, Grenzen und Pause, Wechsel auf die lokale
KI, ganzer Vorschlag, Einstellungsseite und CLI. Google wird nie wirklich gefragt (conftest.py
sperrt gemini._post und lässt gemini._sleep nicht warten)."""
import io
import json
import urllib.error
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from lager import cli, config, drafts, gemini, llm
from lager.server.app import create_app

KEY = "test-schluessel-fuer-gemini"
JPEG = b"\xff\xd8\xff\xe0" + b"jpeg-daten"
LOCAL_URL = "http://127.0.0.1:1235/v1"
SCHEMA = {
    "type": "object",
    "properties": {"name": {"type": "string"}, "liste": {"type": "array", "items": {"type": "string"}, "maxItems": 3}},
    "required": ["name", "liste"],
    "additionalProperties": False,
}
# 2026-12-25 12:00:00 UTC
NOON = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc).timestamp()


def cfg_with(local=True, provider="gemini", model="gemini-3.8-flash") -> dict:
    cfg = {"llm": {"provider": provider}, "gemini": {"api_key": KEY, "model": model}}
    if local:
        cfg["llm"].update({"base_url": LOCAL_URL, "model": "meta/muse-glimmer"})
    return cfg


def http_error(code: int, body) -> urllib.error.HTTPError:
    raw = body if isinstance(body, str) else json.dumps(body)
    return urllib.error.HTTPError("https://example.invalid", code, "Fehler", {}, io.BytesIO(raw.encode("utf-8")))


def quota(text="Quota exceeded", details=None) -> dict:
    return {"error": {"code": 429, "message": text, "status": "RESOURCE_EXHAUSTED", "details": details or []}}


DAY = quota(details=[{"@type": "type.googleapis.com/google.rpc.QuotaFailure",
                      "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}])
MINUTE = quota(details=[{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "20s"}])


def by_task(schema: dict) -> dict:
    """Antwort je Aufgabe, erkannt an den Feldern des verlangten Schemas."""
    fields = set(schema["properties"])
    if "gelesen" in fields:
        return {"gelesen": ["NE555P"], "suchbegriff": "NE555P", "gesehen": "Etikett", "sicherheit": "hoch"}
    if "suchbegriffe" in fields:
        return {"suchbegriffe": ["NE555P"], "art": "haendlerteil", "hauptchips": [], "hersteller": "",
                "gehaeuse": "DIP-8", "beschreibung": "Timer", "sicherheit": "hoch"}
    if "bezeichnung" in fields:
        return {"bezeichnung": "NE555P", "kategorie": "mosfets", "unterkategorie": "", "beschreibung": "Timer-IC",
                "hersteller": "Texas Instruments", "aliase": [], "notizen": "Zeitgeber."}
    return {"name": "NE555P", "liste": ["a"]}


@pytest.fixture()
def clock(monkeypatch):
    """Die Uhr von gemini.py steht auf 2026-12-25 12:00 UTC und lässt sich stellen (`clock.now`)."""
    state = SimpleNamespace(now=NOON, slept=[])
    monkeypatch.setattr(gemini, "_now", lambda: state.now)
    monkeypatch.setattr(gemini, "_sleep", lambda seconds: state.slept.append(seconds))
    return state


@pytest.fixture()
def google(monkeypatch, clock):
    """Attrappe für Gemini: `google.errors` sind Fehler für die nächsten Anfragen, sonst kommt
    eine Antwort nach Schema. Anfragen stehen in `google.calls`."""
    state = SimpleNamespace(calls=[], errors=[], answer=None, finish="STOP")

    def post(url, body, key, timeout):
        state.calls.append((url, body, key))
        if state.errors:
            raise state.errors.pop(0)
        schema = body["generationConfig"]["responseJsonSchema"]
        answer = state.answer if state.answer is not None else by_task(schema)
        return {
            "candidates": [{
                "content": {"parts": [{"text": "Ich überlege …", "thought": True}, {"text": json.dumps(answer)}]},
                "finishReason": state.finish,
            }],
            "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 45, "thoughtsTokenCount": 300},
            "modelVersion": "gemini-3.8-flash",
        }

    monkeypatch.setattr(gemini, "_post", post)
    return state


@pytest.fixture()
def local(monkeypatch):
    """Attrappe für die lokale KI in LM Studio; Anfragen stehen in `local.calls`."""
    state = SimpleNamespace(calls=[])

    def post(url, body, timeout):
        state.calls.append((url, body))
        answer = by_task(body["response_format"]["json_schema"]["schema"])
        return {"model": body["model"], "choices": [{"message": {"content": json.dumps(answer)}, "finish_reason": "stop"}],
                "usage": {"completion_tokens": 9}}

    monkeypatch.setattr(llm, "_post", post)
    return state


def settings_for(**kwargs) -> gemini.GeminiSettings:
    return gemini.GeminiSettings.from_config(cfg_with(**kwargs))


# ------------------------------------------------------------------ Zugang und Auswahl


def test_schluessel_aus_config_oder_umgebung(monkeypatch):
    assert not gemini.configured(None) and gemini.GeminiSettings.from_config({"gemini": {"api_key": "  "}}) is None
    settings = gemini.GeminiSettings.from_config({"gemini": {"api_key": f" {KEY} ", "model": "../boese"}})
    assert (settings.api_key, settings.model) == (KEY, "gemini-3.5-flash-lite")  # eine unbrauchbare Kennung zählt nicht
    monkeypatch.setenv("GEMINI_API_KEY", "aus-der-umgebung")
    assert gemini.api_key({}) == "aus-der-umgebung" and gemini.api_key({"gemini": {"api_key": KEY}}) == KEY


def test_welche_ki_gilt():
    assert llm.provider_of(None) == llm.provider_of({"llm": {"provider": "irgendwas"}}) == "lmstudio"
    # Lokal bleibt alles, wie es war.
    plain = llm.LlmSettings.from_config({"llm": {"base_url": LOCAL_URL}})
    assert (plain.provider, plain.remote, plain.fallback) == ("lmstudio", None, None)
    # Gemini gewählt: Einstellungen für Gemini, die lokale KI als Ausweichmöglichkeit.
    chosen = llm.LlmSettings.from_config(cfg_with())
    assert (chosen.provider, chosen.model, chosen.remote.api_key) == ("gemini", "gemini-3.8-flash", KEY)
    assert (chosen.fallback.provider, chosen.fallback.model, chosen.fallback.base_url) == ("lmstudio", "meta/muse-glimmer", LOCAL_URL)
    assert llm.LlmSettings.from_config(cfg_with(local=False)).fallback is None
    # Gemini gewählt, aber kein Schlüssel: Es gilt die lokale KI (oder keine).
    no_key = {"llm": {"provider": "gemini", "base_url": LOCAL_URL}}
    assert llm.LlmSettings.from_config(no_key).provider == "lmstudio"
    assert llm.LlmSettings.from_config({"llm": {"provider": "gemini"}}) is None


def test_ki_waehlen(config_path):
    cfg = config.load_config(config_path)
    with pytest.raises(ValueError, match="kein Schlüssel eingetragen"):
        llm.choose_provider(cfg, "gemini", config_path)
    with pytest.raises(ValueError, match="Unbekannte KI"):
        llm.choose_provider(cfg, "claude", config_path)
    cfg["gemini"] = {"api_key": KEY}
    llm.choose_provider(cfg, "gemini", config_path)
    assert llm.provider_of(cfg) == "gemini"
    assert yaml.safe_load(config_path.read_text(encoding="utf-8"))["llm"]["provider"] == "gemini"
    llm.choose_provider(cfg, "lokal", config_path)
    assert yaml.safe_load(config_path.read_text(encoding="utf-8"))["llm"]["provider"] == "lmstudio"
    assert KEY not in config_path.read_text(encoding="utf-8")


def test_modell_speichern(config_path):
    cfg = config.load_config(config_path)
    cfg["gemini"] = {"api_key": KEY}
    gemini.save_model(cfg, " gemini-helium ", config_path)
    assert cfg["gemini"] == {"api_key": KEY, "model": "gemini-helium"}
    assert yaml.safe_load(config_path.read_text(encoding="utf-8"))["gemini"] == {"model": "gemini-helium"}
    for bad in ("", "modell mit leerzeichen", "../x", "a/b:generateContent?key=1"):
        with pytest.raises(ValueError, match="Modell-Kennung von Google"):
            gemini.save_model(cfg, bad, config_path)


# ------------------------------------------------------------------ Anfrage


def test_anfrage_an_gemini(google):
    answer, info = gemini.chat_json(settings_for(), "System", "Frage", SCHEMA, "einordnung")
    assert answer == {"name": "NE555P", "liste": ["a"]}  # der Gedankengang des Modells zählt nicht zur Antwort
    assert (info["model"], info["tokens"]) == ("gemini-3.8-flash", 45)

    (url, body, key), = google.calls
    assert url == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent"
    assert key == KEY and KEY not in url and KEY not in json.dumps(body)  # der Schlüssel geht im Kopf mit
    assert body["systemInstruction"] == {"parts": [{"text": "System"}]}
    assert body["contents"] == [{"role": "user", "parts": [{"text": "Frage"}]}]
    config_part = body["generationConfig"]
    assert config_part["responseMimeType"] == "application/json" and config_part["responseJsonSchema"] == SCHEMA
    assert config_part["maxOutputTokens"] == gemini.MAX_TOKENS
    assert gemini.overview(cfg_with())["anfragen_heute"] == 1


def test_bilder_gehen_als_daten_mit(google):
    gemini.chat_json(settings_for(), "System", "Was steht da?", SCHEMA, "foto", images=[("image/jpeg", JPEG)])
    image, text = google.calls[0][1]["contents"][0]["parts"]
    assert image["inlineData"]["mimeType"] == "image/jpeg" and "\n" not in image["inlineData"]["data"]
    assert text == {"text": "Was steht da?"}


@pytest.mark.parametrize(
    "response, expected",
    [
        ({"promptFeedback": {"blockReason": "SAFETY"}}, r"Anfrage abgelehnt \(SAFETY\)"),
        ({"candidates": []}, "unerwartete Antwort"),
        ({"candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "MAX_TOKENS"}]}, "abgeschnitten"),
        ({"candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "OTHER"}]}, r"nicht beendet \(OTHER\)"),
        ({"candidates": [{"content": {"parts": [{"text": "kein json"}]}, "finishReason": "STOP"}]}, "kein gültiges JSON"),
        ({"candidates": [{"content": {"parts": [{"text": "[1]"}]}, "finishReason": "STOP"}]}, "verlangte Form"),
        ("nur text", "unerwartete Antwort"),
    ],
)
def test_unbrauchbare_antworten(monkeypatch, clock, response, expected):
    monkeypatch.setattr(gemini, "_post", lambda url, body, key, timeout: response)
    with pytest.raises(llm.LlmError, match=expected):
        gemini.chat_json(settings_for(), "S", "F", SCHEMA)


@pytest.mark.parametrize(
    "error, expected",
    [
        (http_error(400, {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}}),
         "lehnt den Schlüssel für Gemini ab"),
        (http_error(403, {"error": {"code": 403, "message": "Permission denied", "status": "PERMISSION_DENIED"}}), "lehnt den Schlüssel"),
        (http_error(403, {"error": {"code": 403, "message": "x", "details": [{"reason": "FREE_TIER_VERIFICATION_REQUIRED"}]}}), "Bestätigung"),
        (http_error(404, {"error": {"code": 404, "message": "models/x is not found"}}), "kennt das Modell gemini-3.8-flash nicht"),
        (http_error(400, {"error": {"code": 400, "message": "Schema too deep", "status": "INVALID_ARGUMENT"}}), r"Fehler \(400\): Schema too deep"),
        (http_error(500, "kein json"), r"Fehler \(500\)"),
    ],
)
def test_fehler_verstaendlich_und_ohne_schluessel(google, error, expected):
    google.errors = [error]
    with pytest.raises(llm.LlmError, match=expected) as caught:
        gemini.chat_json(settings_for(), "S", "F", SCHEMA)
    assert KEY not in str(caught.value) and not gemini.paused()


# ------------------------------------------------------------------ Grenzen und Pause


def test_tageswechsel_bei_google():
    reset = gemini.next_reset(NOON)  # 12:00 UTC → am nächsten Tag kurz nach 08:00 UTC
    assert datetime.fromtimestamp(reset, timezone.utc).strftime("%Y-%m-%d %H:%M") == "2026-12-26 08:05"
    early = datetime(2026, 12, 25, 6, 0, tzinfo=timezone.utc).timestamp()
    assert datetime.fromtimestamp(gemini.next_reset(early), timezone.utc).strftime("%Y-%m-%d %H:%M") == "2026-12-25 08:05"


def test_tageslimit_meldet_pause_bis_zum_tageswechsel(google, clock):
    google.errors = [http_error(429, DAY)]
    with pytest.raises(gemini.LimitReached) as caught:
        gemini.chat_json(settings_for(), "S", "F", SCHEMA)
    assert (caught.value.reason, caught.value.until) == (gemini.DAY_LIMIT, gemini.next_reset(NOON))
    assert clock.slept == [] and len(google.calls) == 1  # nicht warten, nicht wiederholen


def test_limit_je_minute_wartet_und_wiederholt_einmal(google, clock):
    google.errors = [http_error(429, MINUTE)]
    answer, _info = gemini.chat_json(settings_for(), "S", "F", SCHEMA)
    assert answer["name"] == "NE555P" and clock.slept == [21.0] and len(google.calls) == 2
    # Hilft das Warten nicht, macht Gemini eine Viertelstunde Pause.
    google.errors = [http_error(429, MINUTE), http_error(429, MINUTE)]
    with pytest.raises(gemini.LimitReached) as caught:
        gemini.chat_json(settings_for(), "S", "F", SCHEMA)
    assert (caught.value.reason, caught.value.until) == (gemini.MINUTE_LIMIT, NOON + gemini.PAUSE_UNKNOWN)
    assert clock.slept == [21.0, 21.0]


@pytest.mark.parametrize(
    "error, reason, pause",
    [
        (http_error(429, quota()), gemini.SOME_LIMIT, gemini.PAUSE_UNKNOWN),  # Art der Grenze unklar
        (http_error(429, "kein json"), gemini.SOME_LIMIT, gemini.PAUSE_UNKNOWN),
        (http_error(429, quota(details=[{"retryDelay": "3600s"}])), gemini.SOME_LIMIT, 3601),  # lange Wartezeit: Pause
        (http_error(503, {"error": {"code": 503, "message": "The model is overloaded.", "status": "UNAVAILABLE"}}),
         gemini.OVERLOADED, gemini.PAUSE_OVERLOADED),
        # Keine Antwort in der Zeit (im echten Lauf bei hoher Nachfrage gesehen) oder kein Netz.
        (TimeoutError("The read operation timed out"), gemini.NO_ANSWER, gemini.PAUSE_OVERLOADED),
        (urllib.error.URLError(TimeoutError("timed out")), gemini.NO_ANSWER, gemini.PAUSE_OVERLOADED),
        (urllib.error.URLError("Name or service not known"), gemini.UNREACHABLE, gemini.PAUSE_OVERLOADED),
    ],
)
def test_andere_grenzen_und_ueberlastung(google, clock, error, reason, pause):
    google.errors = [error]
    with pytest.raises(gemini.LimitReached) as caught:
        gemini.chat_json(settings_for(), "S", "F", SCHEMA)
    assert (caught.value.reason, caught.value.until) == (reason, NOON + pause)
    assert clock.slept == []


def test_pause_endet_von_selbst(clock):
    assert not gemini.paused() and gemini.pause_text() == ""
    gemini.pause(gemini.DAY_LIMIT, NOON + 3600)
    assert gemini.paused()
    assert gemini.pause_text().startswith("Gemini macht Pause bis ") and gemini.pause_text().endswith("Uhr (Tageslimit erreicht)")
    clock.now = NOON + 3599
    assert gemini.paused()
    clock.now = NOON + 3600
    assert not gemini.paused() and gemini.pause_text() == ""
    gemini.pause(gemini.DAY_LIMIT, NOON + 99999)
    gemini.resume()
    assert not gemini.paused()


# ------------------------------------------------------------------ Wechsel auf die lokale KI


def test_gemini_antwortet_solange_das_limit_reicht(google, local):
    settings = llm.LlmSettings.from_config(cfg_with())
    answer, info = llm.chat_json(settings, "S", "F", SCHEMA)
    assert answer["name"] == "NE555P" and info["model"] == "gemini-3.8-flash" and "note" not in info
    assert len(google.calls) == 1 and local.calls == []


def test_tageslimit_erreicht_lokale_ki_uebernimmt(google, local, clock):
    settings = llm.LlmSettings.from_config(cfg_with())
    google.errors = [http_error(429, DAY)]
    answer, info = llm.chat_json(settings, "S", "F", SCHEMA)
    # Dieselbe Anfrage beantwortet die lokale KI; der Vorschlag merkt davon nur den Hinweis.
    assert answer["name"] == "NE555P" and info["model"] == "meta/muse-glimmer"
    assert "Tageslimit erreicht" in info["note"] and "lokale KI hat geantwortet" in info["note"]
    assert len(google.calls) == 1 and len(local.calls) == 1
    assert local.calls[0][0] == f"{LOCAL_URL}/chat/completions"

    # Solange die Pause läuft, wird Gemini gar nicht erst gefragt.
    for _ in range(3):
        llm.chat_json(settings, "S", "F", SCHEMA)
    assert len(google.calls) == 1 and len(local.calls) == 4
    state = gemini.overview(cfg_with())
    assert (state["anfragen_heute"], state["ausgewichen_heute"]) == (1, 4)
    assert "Tageslimit erreicht" in state["pause"] and state["pause_bis"] == "2026-12-26T08:05:00Z"

    # Nach dem Tageswechsel bei Google geht es von selbst wieder an Gemini.
    clock.now = gemini.next_reset(NOON) + 1
    _answer, info = llm.chat_json(settings, "S", "F", SCHEMA)
    assert info["model"] == "gemini-3.8-flash" and len(google.calls) == 2 and len(local.calls) == 4
    assert gemini.overview(cfg_with())["pause"] == ""


def test_ueberlastung_wechselt_nur_kurz(google, local, clock):
    settings = llm.LlmSettings.from_config(cfg_with())
    google.errors = [http_error(503, {"error": {"code": 503, "message": "overloaded"}})]
    _answer, info = llm.chat_json(settings, "S", "F", SCHEMA)
    assert info["model"] == "meta/muse-glimmer" and "überlastet" in info["note"]
    clock.now = NOON + gemini.PAUSE_OVERLOADED
    _answer, info = llm.chat_json(settings, "S", "F", SCHEMA)
    assert info["model"] == "gemini-3.8-flash"


def test_ohne_lokale_ki_scheitert_die_anfrage_mit_grund(google, local):
    settings = llm.LlmSettings.from_config(cfg_with(local=False))
    google.errors = [http_error(429, DAY)]
    with pytest.raises(llm.LlmError, match="Tageslimit erreicht.*lokale KI zum Ausweichen ist nicht eingerichtet"):
        llm.chat_json(settings, "S", "F", SCHEMA)
    assert local.calls == []


def test_keine_antwort_lokale_ki_uebernimmt(google, local, clock):
    settings = llm.LlmSettings.from_config(cfg_with())
    google.errors = [TimeoutError("The read operation timed out")]
    _answer, info = llm.chat_json(settings, "S", "F", SCHEMA)
    assert info["model"] == "meta/muse-glimmer" and "antwortet nicht" in info["note"]
    assert len(local.calls) == 1 and gemini.paused()


def test_andere_fehler_wechseln_nicht(google, local):
    """Ein falscher Schlüssel soll auffallen und nicht still von der lokalen KI überdeckt werden."""
    settings = llm.LlmSettings.from_config(cfg_with())
    google.errors = [http_error(400, {"error": {"code": 400, "message": "API key not valid."}})]
    with pytest.raises(llm.LlmError, match="lehnt den Schlüssel"):
        llm.chat_json(settings, "S", "F", SCHEMA)
    assert local.calls == [] and not gemini.paused()


def test_vor_einer_stufe_steht_die_pause_im_fortschritt(clock):
    settings = llm.LlmSettings.from_config(cfg_with())
    steps = []
    llm.prepare(settings, cfg_with(), steps.append)
    assert steps == []  # ohne Pause gibt es nichts zu laden und nichts zu sagen
    gemini.pause(gemini.DAY_LIMIT, NOON + 3600)
    llm.prepare(settings, cfg_with(), steps.append)
    assert len(steps) == 1 and "Tageslimit erreicht" in steps[0] and steps[0].endswith("die lokale KI übernimmt")


# ------------------------------------------------------------------ Ein ganzer Vorschlag


def test_vorschlag_aus_foto_mit_gemini(lager_voll, google, local):
    draft = drafts.create_from_photos(lager_voll, [("a.jpg", JPEG)])
    assert drafts.process(lager_voll, draft.id, cfg_with())
    ready = drafts.load(lager_voll, draft.id)
    assert (ready.status, ready.error, ready.input) == ("ready", "", "NE555P")
    assert ready.photo["model"] == "gemini-3.8-flash" and ready.ai["model"] == "gemini-3.8-flash"
    assert (ready.value("manufacturer"), ready.source("manufacturer")) == ("Texas Instruments", {"kind": "ai"})
    assert len(google.calls) == 3 and local.calls == []  # Foto, Einordnung, Vorausfüllen


def test_limit_mitten_im_vorschlag(lager_voll, google, local):
    """Das Foto liest noch Gemini; dann ist das Tageslimit erreicht und die lokale KI macht weiter."""
    real_post = gemini._post  # die Attrappe `google`

    def post(url, body, key, timeout):
        if google.calls:  # ab der zweiten Anfrage ist das Tageslimit erreicht
            google.calls.append((url, body, key))
            raise http_error(429, DAY)
        return real_post(url, body, key, timeout)

    gemini._post = post
    try:
        draft = drafts.create_from_photos(lager_voll, [("a.jpg", JPEG)])
        assert drafts.process(lager_voll, draft.id, cfg_with())
    finally:
        gemini._post = real_post
    ready = drafts.load(lager_voll, draft.id)
    assert (ready.status, ready.error, ready.input) == ("ready", "", "NE555P")
    assert ready.photo["model"] == "gemini-3.8-flash" and ready.ai["model"] == "meta/muse-glimmer"
    assert ready.value("manufacturer") == "Texas Instruments"
    assert len(google.calls) == 2 and len(local.calls) == 2  # Einordnung und Vorausfüllen lokal
    # Der nächste Vorschlag sagt im Fortschritt, dass die lokale KI übernimmt.
    second = drafts.create(lager_voll, "ne555p")
    assert drafts.process(lager_voll, second.id, cfg_with())
    log = [entry["text"] for entry in drafts.load(lager_voll, second.id).log]
    assert any("Tageslimit erreicht" in text and "lokale KI übernimmt" in text for text in log)
    assert len(google.calls) == 2


def test_lokale_ki_bleibt_unberuehrt(lager_voll, google, local):
    """Mit LM Studio als KI geht keine Anfrage an Gemini, auch wenn ein Schlüssel eingetragen ist."""
    draft = drafts.create(lager_voll, "ne555p")
    assert drafts.process(lager_voll, draft.id, cfg_with(provider="lmstudio"))
    assert local.calls and google.calls == []


# ------------------------------------------------------------------ Seite „KI und Websuche“


@pytest.fixture()
def server(lager_voll, config_path):
    cfg = config.load_config(config_path)
    cfg.update({"write_token": "", "gemini": {"api_key": KEY}, "llm": {"base_url": LOCAL_URL}})
    app = create_app(lager_voll, cfg, config_path)
    return app, TestClient(app, client=("127.0.0.1", 50000))


def test_seite_zeigt_gemini(server):
    app, client = server
    page = client.get("/einstellungen/ki").text
    assert '<h2 id="anbieter-titel">Welche KI</h2>' in page and '<h2 id="gemini-titel">Gemini (Google)</h2>' in page
    assert 'name="anbieter" value="lmstudio" checked' in page and 'name="anbieter" value="gemini">' in page
    assert "Schlüssel eingetragen" in page and "Heute 0 Anfragen an Gemini" in page
    assert "aistudio.google.com/rate-limit" in page and "macht Pause" not in page
    assert '<option value="gemini-3.5-flash-lite" selected>' in page
    assert KEY not in page  # der Schlüssel erscheint nie


def test_gemini_waehlen_und_modell_setzen(server, config_path):
    app, client = server
    chosen = client.post("/einstellungen/ki/anbieter", data={"anbieter": "gemini"}, follow_redirects=False)
    assert (chosen.status_code, chosen.headers["location"]) == (303, "/einstellungen/ki?hinweis=anbieter")
    assert llm.LlmSettings.from_config(app.state.cfg).provider == "gemini"  # gilt sofort, auch für den Arbeiter
    page = client.get(chosen.headers["location"]).text
    assert "Diese KI bereitet ab dem nächsten Vorschlag vor" in page and "bereitet Vorschläge vor" in page
    assert 'name="anbieter" value="gemini" checked' in page
    assert "das lokale Modell, das bei erreichtem Limit übernimmt" in page

    saved = client.post("/einstellungen/ki/gemini", data={"modell": "gemini-helium", "eigenes": ""}, follow_redirects=False)
    assert saved.headers["location"] == "/einstellungen/ki?hinweis=gemini"
    assert app.state.cfg["gemini"] == {"api_key": KEY, "model": "gemini-helium"}
    # Eine eingetippte Kennung geht vor und steht danach in der Auswahl.
    client.post("/einstellungen/ki/gemini", data={"modell": "gemini-helium", "eigenes": "gemini-4-neon"})
    assert '<option value="gemini-4-neon" selected>gemini-4-neon</option>' in client.get("/einstellungen/ki").text
    stored = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert stored["gemini"] == {"model": "gemini-4-neon"} and KEY not in config_path.read_text(encoding="utf-8")

    wrong = client.post("/einstellungen/ki/gemini", data={"modell": "", "eigenes": "kein modell!"})
    assert wrong.status_code == 400 and "Modell-Kennung von Google" in wrong.text
    wrong = client.post("/einstellungen/ki/anbieter", data={"anbieter": "gpt"})
    assert wrong.status_code == 400 and "Unbekannte KI" in wrong.text


def test_seite_zeigt_die_pause_und_hebt_sie_auf(server, clock):
    app, client = server
    gemini.pause(gemini.DAY_LIMIT, NOON + 3600)
    page = client.get("/einstellungen/ki").text
    assert "macht Pause" in page and "(Tageslimit erreicht). Solange übernimmt die lokale KI." in page
    assert 'action="/einstellungen/ki/gemini/weiter"' in page
    done = client.post("/einstellungen/ki/gemini/weiter", follow_redirects=False)
    assert done.headers["location"] == "/einstellungen/ki?hinweis=gemini_weiter"
    assert not gemini.paused()
    assert "Die Pause ist aufgehoben" in client.get(done.headers["location"]).text


def test_ohne_schluessel_laesst_sich_gemini_nicht_waehlen(client):
    page = client.get("/einstellungen/ki").text
    assert 'name="anbieter" value="gemini" disabled' in page and "nicht eingerichtet: Schlüssel fehlt" in page
    refused = client.post("/einstellungen/ki/anbieter", data={"anbieter": "gemini"})
    assert refused.status_code == 400 and "kein Schlüssel eingetragen" in refused.text


def test_hinweis_wenn_keine_lokale_ki_einspringen_kann(lager_voll, config_path, clock):
    cfg = config.load_config(config_path)
    cfg.update({"write_token": "", "gemini": {"api_key": KEY}, "llm": {"provider": "gemini"}})
    client = TestClient(create_app(lager_voll, cfg, config_path), client=("127.0.0.1", 50000))
    assert "Es ist keine lokale KI eingerichtet." in client.get("/einstellungen/ki").text
    gemini.pause(gemini.DAY_LIMIT, NOON + 3600)
    assert "Vorschläge scheitern bis dahin" in client.get("/einstellungen/ki").text


def test_gemini_einstellungen_bei_schreibschutz(geschuetzt):
    for path, data in (
        ("/einstellungen/ki/anbieter", {"anbieter": "gemini"}),
        ("/einstellungen/ki/gemini", {"modell": "gemini-helium"}),
        ("/einstellungen/ki/gemini/weiter", {}),
    ):
        assert geschuetzt.post(path, data=data).status_code == 403


# ------------------------------------------------------------------ CLI


def test_cli_gemini(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    path.write_text(f'lager_root: "lager"\ngemini:\n  api_key: "{KEY}"\n', encoding="utf-8")
    monkeypatch.setattr(cli, "CONFIG_PATH", path)
    monkeypatch.setattr(cli, "load_config", lambda: config.load_config(path))
    runner = CliRunner()

    shown = runner.invoke(cli.app, ["ai", "gemini"])
    assert shown.exit_code == 0, shown.output
    assert "Gemini: Schlüssel eingetragen" in shown.output and "Modell: gemini-3.5-flash-lite" in shown.output
    assert "Lokale KI zum Ausweichen: nicht eingerichtet" in shown.output

    changed = runner.invoke(cli.app, ["ai", "gemini", "--modell", "gemini-helium", "--json"])
    assert json.loads(changed.output)["modell"] == "gemini-helium"
    assert runner.invoke(cli.app, ["ai", "gemini", "--modell", "nicht gut"]).exit_code == 1

    used = runner.invoke(cli.app, ["ai", "provider", "gemini", "--json"])
    assert used.exit_code == 0, used.output
    assert json.loads(used.output)["anbieter"] == "gemini"
    status = json.loads(runner.invoke(cli.app, ["ai", "status", "--json"]).output)
    assert (status["anbieter"], status["ki_eingerichtet"], status["modell"]) == ("gemini", True, "gemini-helium")
    assert status["gemini"]["aktiv"] is True
    assert runner.invoke(cli.app, ["ai", "provider", "claude"]).exit_code == 1
    assert runner.invoke(cli.app, ["ai", "provider", "lmstudio"]).exit_code == 0
    for output in (shown.output, changed.output, used.output):
        assert KEY not in output
