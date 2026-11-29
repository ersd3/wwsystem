"""Tests für Modellauswahl und LM-Studio-Steuerung (lmstudio.py), config.set_section_value,
die Seite „KI und Websuche“ und `lager ai`. `lms` und nvidia-smi sind Attrappen."""
import json
import urllib.error

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from lager import cli, config, drafts, llm, lmstudio, websearch
from lager.server.app import create_app

GIB = 1024**3
LMS = "C:/fake/lms.exe"
MODELS = [
    {"type": "llm", "modelKey": "google/gemma-4-12b", "displayName": "Gemma 4 12B",
     "sizeBytes": int(7.04 * GIB), "paramsString": "12B", "quantization": {"name": "Q4_K_M"}, "vision": True},
    {"type": "llm", "modelKey": "meta/muse-glimmer", "displayName": "Muse Glimmer",
     "sizeBytes": int(16.91 * GIB), "paramsString": "28B", "quantization": {"name": "Q4_K_M"}, "vision": True},
    {"type": "embedding", "modelKey": "nomic-embed"},
]
LLM_CFG = {"llm": {"base_url": "http://127.0.0.1:1235/v1", "model": "meta/muse-glimmer"}}


@pytest.fixture()
def lms(monkeypatch):
    """Attrappe für `lms` (und nvidia-smi): merkt sich die Aufrufe, kennt geladene Modelle."""
    state = {"loaded": [], "calls": [], "free": 13.68}

    def run(args, timeout):
        state["calls"].append(args[1:])
        if args[1:] == ["ls", "--json"]:
            return json.dumps(MODELS)
        if args[1:] == ["ps", "--json"]:
            return json.dumps([{"identifier": key, "modelKey": key} for key in state["loaded"]])
        if args[1] == "load":
            state["loaded"].append(args[2])
        if args[1] == "unload":
            state["loaded"].remove(args[2])
        return ""

    monkeypatch.setattr(lmstudio, "lms_path", lambda cfg=None: LMS)
    monkeypatch.setattr(lmstudio, "_run", run)
    monkeypatch.setattr(lmstudio, "gpu_memory", lambda: (state["free"], 15.92))
    monkeypatch.setattr(lmstudio, "_loaded_here", {})  # was „dieser Server“ geladen hat
    return state


# ------------------------------------------------------------------ GPU-Anteil


@pytest.mark.parametrize(
    "size, free, expected",
    [
        (16.91, 13.68, "0.65"),  # Lukas' PC am 27.11.: 2,3 GB von anderen belegt
        (16.91, 15.36, "0.75"),  # in der Nacht: kaum etwas belegt
        (7.04, 13.68, "max"),  # Gemma passt ganz hinein
        (16.91, None, "max"),  # ohne nvidia-smi entscheidet LM Studio
        (16.91, 3.0, "off"),  # Grafikkarte fast voll
    ],
)
def test_gpu_anteil(size, free, expected):
    assert lmstudio.gpu_ratio(size, free) == expected


def test_gpu_anteil_beschrieben():
    assert lmstudio.describe_ratio("0.65") == "65 % auf der Grafikkarte"
    assert lmstudio.describe_ratio("max") == "ganz auf der Grafikkarte"
    assert "Arbeitsspeicher" in lmstudio.describe_ratio("off")
    assert lmstudio.reserve_gb({"llm": {"gpu_reserve_gb": 4}}) == 4.0
    assert lmstudio.reserve_gb({}) == lmstudio.DEFAULT_RESERVE_GB


def test_grafikspeicher_lesen(monkeypatch):
    monkeypatch.setattr(lmstudio.shutil, "which", lambda name: "nvidia-smi")
    monkeypatch.setattr(lmstudio, "_run", lambda args, timeout: "16303, 2297\n")
    free, total = lmstudio.gpu_memory()
    assert round(free, 2) == 13.68 and round(total, 2) == 15.92


def test_modelle_aus_lm_studio(lms):
    found = lmstudio.models(LMS)
    assert [m.key for m in found] == ["google/gemma-4-12b", "meta/muse-glimmer"]  # ohne Embedding
    assert (found[1].name, found[1].params, round(found[1].size_gb, 2)) == ("Muse Glimmer", "28B", 16.91)


# ------------------------------------------------------------------ Laden


def test_server_laedt_modell_mit_passendem_anteil(lms):
    steps = []
    text = lmstudio.ensure_loaded("meta/muse-glimmer", "http://127.0.0.1:1235/v1", LLM_CFG, steps.append)
    assert text == "Lade Muse Glimmer (65 % auf der Grafikkarte)"
    assert steps == [text + " …"]
    assert ["server", "start", "--port", "1235"] in lms["calls"]
    assert ["load", "meta/muse-glimmer", "-c", "8192", "--gpu", "0.65", "--ttl", "1800", "-y"] in lms["calls"]
    # Schon geladen: nichts zu tun.
    lms["calls"].clear()
    assert lmstudio.ensure_loaded("meta/muse-glimmer", "http://127.0.0.1:1235/v1", LLM_CFG) == ""
    assert lms["calls"] == [["ps", "--json"]]


def test_kein_laden_wenn_nicht_gewuenscht_oder_entfernt(lms):
    assert lmstudio.ensure_loaded("meta/muse-glimmer", "http://192.168.0.20:1234/v1", LLM_CFG) == ""
    off = {"llm": dict(LLM_CFG["llm"], manage=False)}
    assert lmstudio.ensure_loaded("meta/muse-glimmer", "http://127.0.0.1:1235/v1", off) == ""
    assert lms["calls"] == []


def test_unbekanntes_modell(lms):
    with pytest.raises(lmstudio.LmStudioError, match="nicht vorhanden"):
        lmstudio.ensure_loaded("x/gibtesnicht", "http://127.0.0.1:1235/v1", LLM_CFG)


def test_lms_fehler_wird_verstaendlich(monkeypatch):
    def failing(args, timeout):
        raise lmstudio.LmStudioError("lms.exe load ist fehlgeschlagen: Not enough memory")

    monkeypatch.setattr(lmstudio, "lms_path", lambda cfg=None: LMS)
    monkeypatch.setattr(lmstudio, "_run", failing)
    with pytest.raises(lmstudio.LmStudioError, match="Not enough memory"):
        lmstudio.loaded(LMS)


def test_vorschlag_laedt_modell_vorher(lager_voll, lms, monkeypatch):
    def post(url, body, timeout):
        answer = {"suchbegriffe": ["NE555"], "art": "haendlerteil", "hauptchips": [], "hersteller": "",
                  "gehaeuse": "", "beschreibung": "", "sicherheit": "hoch"}
        return {"model": body["model"], "choices": [{"message": {"content": json.dumps(answer)}, "finish_reason": "stop"}]}

    monkeypatch.setattr(llm, "_post", post)
    draft = drafts.create(lager_voll, "NE555")
    drafts.process(lager_voll, draft.id, LLM_CFG)
    ready = drafts.load(lager_voll, draft.id)
    assert ready.status == "ready", ready.error
    assert ready.log[0]["text"] == "Lade Muse Glimmer (65 % auf der Grafikkarte) …"
    assert lms["loaded"] == ["meta/muse-glimmer"]


# ------------------------------------------------------------------ config.yaml


CONFIG_TEXT = """# Konfiguration
lager_root: "lager"

llm:
  base_url: "http://127.0.0.1:1235/v1"
  # das Modell für alle
  model: "meta/muse-glimmer"
  reasoning_effort: "low"   # Denkstufe

server:
  port: 8080
"""


def test_einstellung_ersetzt_nur_eine_zeile(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG_TEXT, encoding="utf-8")
    config.set_section_value("llm", "model", "google/gemma-4-12b", path)
    config.set_section_value("llm", "reasoning_effort", "", path)
    text = path.read_text(encoding="utf-8")
    assert '  model: "google/gemma-4-12b"\n' in text
    assert '  reasoning_effort: ""   # Denkstufe\n' in text
    assert "  # das Modell für alle\n" in text and text.startswith("# Konfiguration")
    data = yaml.safe_load(text)
    assert data["llm"]["base_url"] == "http://127.0.0.1:1235/v1" and data["server"]["port"] == 8080


def test_einstellung_ergaenzt_schluessel_und_abschnitt(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG_TEXT, encoding="utf-8")
    config.set_section_value("llm", "timeout", "300", path)
    config.set_section_value("websearch", "searxng_url", "http://127.0.0.1:8888", path)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data["llm"]["timeout"] == "300" and data["llm"]["model"] == "meta/muse-glimmer"
    assert data["websearch"] == {"searxng_url": "http://127.0.0.1:8888"}
    assert "# das Modell für alle" in path.read_text(encoding="utf-8")


def test_einstellung_in_der_vorlage(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text((config.PROJECT_DIR / config.EXAMPLE_NAME).read_text(encoding="utf-8"), encoding="utf-8")
    config.set_section_value("llm", "model", "qwen/qwen3.8-27b", path)
    config.set_section_value("websearch", "searxng_url", "http://127.0.0.1:8888", path)
    data = config.load_config(path)
    assert data["llm"]["model"] == "qwen/qwen3.8-27b" and data["llm"]["manage"] is True
    assert data["websearch"]["searxng_url"] == "http://127.0.0.1:8888"
    assert data["mouser"]["api_key"] == ""


# ------------------------------------------------------------------ Seite


@pytest.fixture()
def ki_app(lager_voll, config_path):
    config_path.write_text(CONFIG_TEXT.replace('lager_root: "lager"', 'lager_root: "x"'), encoding="utf-8")
    cfg = config.load_config(config_path)
    cfg["write_token"] = ""
    return create_app(lager_voll, cfg, config_path)


def test_seite_zeigt_modelle(ki_app, lms):
    lms["loaded"].append("meta/muse-glimmer")
    page = TestClient(ki_app).get("/einstellungen/ki").text
    assert "KI und Websuche" in page and "13,7 von 15,9 GB frei" in page
    assert 'value="meta/muse-glimmer" checked' in page and "(Standard)" in page
    assert "Würde jetzt ganz auf der Grafikkarte geladen" in page  # Gemma
    assert "<strong>ist geladen</strong></span>" in page  # von jemand anderem geladen: Anteil unbekannt
    assert '<option value="low" selected>' in page
    assert 'href="/einstellungen/ki"' in TestClient(ki_app).get("/").text  # Link im Fußbereich


def test_seite_rechnet_mit_dem_speicher_vor_dem_laden(ki_app, lms):
    """Gefunden im echten Lauf am 2026-11-27: Mit geladenem Muse Glimmer (1,9 GB frei) zeigte
    die Seite für jedes Modell „nur im Arbeitsspeicher“. Beim Wechsel wird es aber entladen."""
    lmstudio.ensure_loaded("meta/muse-glimmer", "http://127.0.0.1:1235/v1", LLM_CFG)
    lms["free"] = 1.9  # jetzt belegt Muse Glimmer die Grafikkarte
    page = TestClient(ki_app).get("/einstellungen/ki").text
    assert "<strong>ist geladen</strong>, 65 % auf der Grafikkarte" in page
    assert "Würde jetzt ganz auf der Grafikkarte geladen" in page  # Gemma, nach dem Entladen
    assert "nur im Arbeitsspeicher" not in page


def test_modell_wechseln_gilt_fuer_alle(ki_app, config_path, lms):
    lms["loaded"].append("meta/muse-glimmer")
    phone = TestClient(ki_app, client=("192.168.1.77", 50000))  # auch vom Handy
    response = phone.post(
        "/einstellungen/ki", data={"modell": "google/gemma-4-12b", "denkstufe": "standard"}, follow_redirects=False
    )
    assert response.status_code == 303
    data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert (data["llm"]["model"], data["llm"]["reasoning_effort"]) == ("google/gemma-4-12b", "")
    assert ki_app.state.cfg["llm"]["model"] == "google/gemma-4-12b"  # sofort, auch für den Arbeiter
    assert lms["loaded"] == []  # das bisherige Modell ist entladen
    assert "Gespeichert" in phone.get(response.headers["location"]).text

    bad = phone.post("/einstellungen/ki", data={"modell": "x/gibtesnicht"})
    assert bad.status_code == 400 and "nicht vorhanden" in bad.text


def test_seite_ohne_lm_studio(ki_app):
    page = TestClient(ki_app).get("/einstellungen/ki").text
    assert "wurde auf diesem Rechner nicht gefunden" in page
    assert 'name="modell" value="meta/muse-glimmer"' in page  # von Hand eintragen


def test_searxng_einstellen_und_pruefen(ki_app, config_path, monkeypatch):
    client = TestClient(ki_app)
    page = client.get("/einstellungen/ki").text
    assert "nicht eingerichtet" in page

    response = client.post("/einstellungen/ki/websuche", data={"searxng_url": "http://127.0.0.1:8888/"}, follow_redirects=False)
    assert response.status_code == 303
    assert yaml.safe_load(config_path.read_text(encoding="utf-8"))["websearch"]["searxng_url"] == "http://127.0.0.1:8888"
    assert websearch.searxng_url(ki_app.state.cfg) == "http://127.0.0.1:8888"

    def refused(url, timeout, accept):
        raise urllib.error.URLError(ConnectionRefusedError("verweigert"))

    monkeypatch.setattr(websearch, "_open", refused)
    page = client.get("/einstellungen/ki").text
    assert "nicht bereit" in page and "nicht erreichbar" in page

    class Ok:
        headers = {}

        def read(self, n=-1):
            return b'{"results": []}'

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(websearch, "_open", lambda url, timeout, accept: Ok())
    assert 'status-ready">sucht<' in client.get("/einstellungen/ki").text

    bad = client.post("/einstellungen/ki/websuche", data={"searxng_url": "ftp://x"})
    assert bad.status_code == 400


def test_einstellungen_bei_schreibschutz(lager_voll, config_path, lms):
    client = TestClient(create_app(lager_voll, {"write_token": "geheim", **LLM_CFG}, config_path))
    page = client.get("/einstellungen/ki").text
    assert "Der Schreibschutz ist aktiv" in page and " disabled" in page
    assert client.post("/einstellungen/ki", data={"modell": "google/gemma-4-12b"}).status_code == 403
    assert client.post("/einstellungen/ki/websuche", data={"searxng_url": ""}).status_code == 403


# ------------------------------------------------------------------ CLI


def test_cli_ai(tmp_path, monkeypatch, lms):
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG_TEXT, encoding="utf-8")
    monkeypatch.setattr(cli, "CONFIG_PATH", path)
    monkeypatch.setattr(cli, "load_config", lambda: config.load_config(path))
    runner = CliRunner()

    listing = runner.invoke(cli.app, ["ai", "models"])
    assert listing.exit_code == 0, listing.output
    assert "* meta/muse-glimmer  Muse Glimmer (Standard), 28B, 16.91 GB, jetzt 65 % auf der Grafikkarte" in listing.output
    data = json.loads(runner.invoke(cli.app, ["ai", "models", "--json"]).output)
    assert [m["key"] for m in data["modelle"] if m["selected"]] == ["meta/muse-glimmer"]

    used = runner.invoke(cli.app, ["ai", "use", "google/gemma-4-12b", "--json"])
    assert used.exit_code == 0, used.output
    assert json.loads(used.output) == {"modell": "google/gemma-4-12b", "vorher": "meta/muse-glimmer"}
    assert yaml.safe_load(path.read_text(encoding="utf-8"))["llm"]["model"] == "google/gemma-4-12b"
    assert runner.invoke(cli.app, ["ai", "use", "x/gibtesnicht"]).exit_code == 1

    status = json.loads(runner.invoke(cli.app, ["ai", "status", "--json"]).output)
    assert status["modell"] == "google/gemma-4-12b" and status["server_laedt_modelle"] is True
    assert status["searxng_problem"] == "nicht eingerichtet"
    assert runner.invoke(cli.app, ["ai", "searxng", "ftp://x"]).exit_code == 1
