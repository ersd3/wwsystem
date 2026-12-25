"""Tests für Fotos als Eingabe (photo.py): Prüfung der Bilder, Stufe, neu suchen, Seite, API, CLI.

Die KI ist eine Attrappe (conftest.py sperrt das echte Modell); die „Fotos“ sind wenige Bytes
mit dem richtigen Dateianfang."""
import base64
import json

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from lager import cli, drafts, llm, mouser, photo, trash
from lager.server.app import create_app

JPEG = b"\xff\xd8\xff\xe0" + b"jpeg-daten"
PNG = b"\x89PNG\r\n\x1a\n" + b"png-daten"
WEBP = b"RIFF\x10\x00\x00\x00WEBP" + b"webp-daten"
LLM_CFG = {"llm": {"base_url": "http://127.0.0.1:1235/v1", "model": "meta/muse-glimmer"}}

FOTO = {
    "gelesen": ["IRLZ44N", "IOR 543P", "unbekannt"],
    "suchbegriff": "IRLZ44N",
    "gesehen": "Transistor im TO-220-Gehäuse",
    "sicherheit": "hoch",
}
EINORDNUNG = {
    "suchbegriffe": ["IRLZ44N"], "art": "haendlerteil", "hauptchips": [], "hersteller": "",
    "gehaeuse": "TO-220", "beschreibung": "MOSFET", "sicherheit": "hoch",
}
AUSFUELLEN = {
    "bezeichnung": "", "kategorie": "", "unterkategorie": "", "beschreibung": "",
    "hersteller": "", "aliase": [], "notizen": "",
}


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


def answers(**changes) -> dict:
    return {"foto": dict(FOTO, **changes), "einordnung": EINORDNUNG, "ausfuellen": AUSFUELLEN}


def prepared(root, photos, cfg=LLM_CFG):
    draft = drafts.create_from_photos(root, photos)
    assert drafts.process(root, draft.id, cfg)
    return drafts.load(root, draft.id)


# ------------------------------------------------------------------ Bilder prüfen


def test_bildformat_nach_inhalt():
    assert photo.detect(JPEG) == ("jpg", "image/jpeg")
    assert photo.detect(PNG) == ("png", "image/png")
    assert photo.detect(WEBP) == ("webp", "image/webp")
    for data in (b"", b"%PDF-1.4", b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"RIFF\x10\x00\x00\x00WAVE"):
        assert photo.detect(data) is None


def test_fotos_bekommen_feste_namen():
    # Der Name vom Handy zählt nicht: Die Endung kommt aus dem Inhalt.
    named = photo.check([("IMG_0001.HEIC", JPEG), ("../../boese.exe", PNG), ("leer.jpg", b"")])
    assert named == [("foto-1.jpg", JPEG), ("foto-2.png", PNG)]


@pytest.mark.parametrize(
    "photos, expected",
    [
        ([], "mindestens ein Foto"),
        ([("leer.jpg", b"")], "mindestens ein Foto"),
        ([("a.jpg", JPEG)] * (photo.MAX_PHOTOS + 1), f"Höchstens {photo.MAX_PHOTOS} Fotos"),
        ([("datenblatt.pdf", b"%PDF-1.4 x")], "datenblatt.pdf ist kein Foto"),
        ([("gross.jpg", JPEG + b"x" * photo.MAX_BYTES)], "gross.jpg ist größer als 15 MB"),
    ],
)
def test_ungueltige_fotos(lager_voll, photos, expected):
    with pytest.raises(ValueError, match=expected):
        drafts.create_from_photos(lager_voll, photos)
    assert drafts.entries(lager_voll) == []
    assert not drafts.drafts_dir(lager_voll).exists() or not any(drafts.drafts_dir(lager_voll).iterdir())


# ------------------------------------------------------------------ Vorschlag aus Fotos


def test_vorschlag_aus_fotos_wartet(lager_voll):
    draft = drafts.create_from_photos(lager_voll, [("IMG_1.jpg", JPEG), ("IMG_2.png", PNG)])
    assert (draft.status, draft.input, draft.title) == ("queued", "", "Foto")
    assert draft.photo["files"] == ["images/foto-1.jpg", "images/foto-2.png"]
    assert [(f.path, f.source) for f in draft.files] == [
        ("images/foto-1.jpg", {"kind": "input"}), ("images/foto-2.png", {"kind": "input"}),
    ]
    assert (draft.folder / "images" / "foto-1.jpg").read_bytes() == JPEG
    body = draft.as_dict(lager_voll)
    assert (body["title"], body["photo"]["term"], body["photo"]["files"]) == ("Foto", "", draft.photo["files"])
    assert drafts.pending(lager_voll)[0].id == draft.id


def test_ki_liest_das_foto(lager_voll, monkeypatch):
    calls = []
    fake_llm(monkeypatch, answers(), calls)
    ready = prepared(lager_voll, [("a.jpg", JPEG), ("b.png", PNG)])

    assert (ready.status, ready.error) == ("ready", "")
    assert (ready.input, ready.title) == ("IRLZ44N", "IRLZ44N")
    section = ready.photo
    assert section["read"] == ["IRLZ44N", "IOR 543P"]  # Platzhalter fallen weg
    assert (section["term"], section["seen"], section["confidence"]) == (
        "IRLZ44N", "Transistor im TO-220-Gehäuse", "high",
    )
    assert (section["model"], section["note"]) == ("meta/muse-glimmer", "")
    # Die Bezeichnung kommt vom Foto, nicht von Lukas: eigene Herkunft, in Warnfarbe.
    assert (ready.value("part"), ready.source("part")) == ("IRLZ44N", {"kind": "photo"})
    assert drafts.describe_source(ready.source("part")) == {
        "text": "von der KI aus dem Foto gelesen – bitte prüfen", "url": "", "quote": "", "kind": "photo",
    }
    # Die Fotos gehen als Bilder an das Modell, in der Reihenfolge der Aufnahme.
    name, body = calls[0]
    assert name == "foto"
    text, first, second = body["messages"][1]["content"]
    assert text == {"type": "text", "text": photo.QUESTION}
    assert first["image_url"]["url"] == "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()
    assert second["image_url"]["url"].startswith("data:image/png;base64,")
    # Danach laufen die Stufen wie bei einer getippten Eingabe, mit dem gelesenen Suchbegriff.
    assert [name for name, _ in calls] == ["foto", "einordnung", "ausfuellen"]
    assert calls[1][1]["messages"][1]["content"] == "IRLZ44N"
    assert "Auf dem Foto des Bauteils gelesen: IRLZ44N | IOR 543P" in calls[2][1]["messages"][1]["content"]
    assert any("Die KI liest die 2 Fotos" in entry["text"] for entry in ready.log)


def test_ki_darf_die_gelesene_bezeichnung_ersetzen(lager_voll, monkeypatch):
    fake_llm(monkeypatch, {
        "foto": dict(FOTO, suchbegriff="IRLZ44N mosfet"), "einordnung": EINORDNUNG,
        "ausfuellen": dict(AUSFUELLEN, bezeichnung="IRLZ44N"),
    })
    ready = prepared(lager_voll, [("a.jpg", JPEG)])
    assert (ready.value("part"), ready.source("part")) == ("IRLZ44N", {"kind": "ai"})
    assert ready.value("aliases") == ["IRLZ44N mosfet"]


def test_nichts_zu_erkennen(lager_voll, monkeypatch):
    calls = []
    fake_llm(monkeypatch, answers(gelesen=[], suchbegriff="unbekannt", sicherheit="gering"), calls)
    ready = prepared(lager_voll, [("a.jpg", JPEG)])
    # Fertig, aber ohne Suchbegriff: Die übrigen Stufen laufen nicht, es gibt nichts zu suchen.
    assert (ready.status, ready.input, ready.title) == ("ready", "", "Foto")
    assert (ready.photo["term"], ready.photo["note"]) == ("", photo.NOTHING_READ)
    assert [name for name, _ in calls] == ["foto"]
    assert ready.value("part") == "" and ready.ai is None and ready.mouser is None
    assert [f.path for f in ready.files] == ["images/foto-1.jpg"]


def test_ohne_ki_bleibt_das_foto(lager_voll):
    ready = prepared(lager_voll, [("a.jpg", JPEG)], {})
    assert (ready.status, ready.input) == ("ready", "")
    assert ready.photo["note"] == photo.NO_AI


def test_ki_nicht_erreichbar(lager_voll, monkeypatch):
    def post(url, body, timeout):
        raise ConnectionRefusedError("verweigert")

    monkeypatch.setattr(llm, "_post", post)
    ready = prepared(lager_voll, [("a.jpg", JPEG)])
    assert ready.status == "failed" and "nicht erreichbar" in ready.error
    assert [f.path for f in ready.files] == ["images/foto-1.jpg"]  # das Foto bleibt

    # „Erneut vorbereiten“ liest das Foto noch einmal.
    fake_llm(monkeypatch, answers())
    drafts.requeue(lager_voll, ready.id)
    assert drafts.process(lager_voll, ready.id, LLM_CFG)
    assert drafts.load(lager_voll, ready.id).input == "IRLZ44N"


def test_erneut_vorbereiten_liest_nicht_noch_einmal(lager_voll, monkeypatch):
    calls = []
    fake_llm(monkeypatch, answers(), calls)
    ready = prepared(lager_voll, [("a.jpg", JPEG)])
    drafts.requeue(lager_voll, ready.id)
    assert drafts.process(lager_voll, ready.id, LLM_CFG)
    assert [name for name, _ in calls].count("foto") == 1  # der Suchbegriff steht schon da


def test_fehlende_fotos(lager_voll, monkeypatch):
    fake_llm(monkeypatch, answers())
    draft = drafts.create_from_photos(lager_voll, [("a.jpg", JPEG)])
    (draft.folder / "images" / "foto-1.jpg").unlink()
    assert drafts.process(lager_voll, draft.id, LLM_CFG)
    ready = drafts.load(lager_voll, draft.id)
    assert (ready.status, ready.photo["note"]) == ("ready", photo.MISSING)


def test_abschnitt_von_hand_geaendert_wird_bereinigt():
    cleaned = photo.clean({
        "files": ["images/foto-1.jpg", "../geheim.txt", "/etc/passwd", "images/foto-1.jpg", 7],
        "read": ["A", "a", "n/a"], "confidence": "sicher", "seconds": "viele", "fremd": 1,
    })
    assert cleaned["files"] == ["images/foto-1.jpg", "7"]
    assert (cleaned["read"], cleaned["confidence"], cleaned["seconds"]) == (["A"], "", 0.0)
    assert photo.clean(None) == photo.EMPTY


def test_speichern_legt_die_fotos_zum_bauteil(lager_voll, monkeypatch):
    fake_llm(monkeypatch, answers())
    ready = prepared(lager_voll, [("a.jpg", JPEG), ("b.png", PNG)])
    part_dir, errors = drafts.save(lager_voll, ready.id, "mosfets", "IRLZ44NX", {"name": "MOSFET"})
    assert errors == []
    assert (part_dir / "images" / "foto-1.jpg").read_bytes() == JPEG
    assert (part_dir / "images" / "foto-2.png").is_file()
    assert drafts.entries(lager_voll) == []


def test_verworfener_foto_vorschlag_im_papierkorb(lager_voll):
    draft = drafts.create_from_photos(lager_voll, [("a.jpg", JPEG)])
    drafts.discard(lager_voll, draft.id)
    (entry,) = trash.entries(lager_voll)
    assert (entry.kind, entry.name) == ("draft", "Foto")


# ------------------------------------------------------------------ Neu suchen


def test_neu_suchen_mit_anderem_suchbegriff(lager_voll, monkeypatch):
    fake_llm(monkeypatch, answers(suchbegriff="IRLZ44M"))  # falsch gelesen
    old = prepared(lager_voll, [("a.jpg", JPEG)])
    assert old.input == "IRLZ44M"

    new = drafts.retry_with(lager_voll, old.id, "  IRLZ44N ")
    assert new.id != old.id
    assert (new.status, new.input) == ("queued", "IRLZ44N")
    # Die Fotos kommen mit; der Suchbegriff ist jetzt von Lukas.
    assert (new.folder / "images" / "foto-1.jpg").read_bytes() == JPEG
    assert (new.photo["files"], new.photo["term"], new.photo["note"]) == (
        ["images/foto-1.jpg"], "", drafts.RETRY_NOTE,
    )
    # Der alte liegt vollständig im Papierkorb.
    assert [d.id for d in drafts.entries(lager_voll)] == [new.id]
    (entry,) = trash.entries(lager_voll)
    assert (entry.kind, entry.name) == ("draft", "IRLZ44M")

    calls = []
    fake_llm(monkeypatch, answers(), calls)
    assert drafts.process(lager_voll, new.id, LLM_CFG)
    ready = drafts.load(lager_voll, new.id)
    assert [name for name, _ in calls] == ["einordnung", "ausfuellen"]  # das Foto wird nicht neu gelesen
    assert (ready.value("part"), ready.source("part")) == ("IRLZ44N", {"kind": "input"})


def test_neu_suchen_ohne_fotos_und_mit_fehlern(lager_voll):
    old = drafts.create(lager_voll, "irlz44m")
    assert drafts.process(lager_voll, old.id)
    with pytest.raises(ValueError, match="Bitte einen Namen"):
        drafts.retry_with(lager_voll, old.id, "   ")
    assert [d.id for d in drafts.entries(lager_voll)] == [old.id]  # nichts geändert
    new = drafts.retry_with(lager_voll, old.id, "irlz44n")
    assert (new.input, new.photo, new.files) == ("irlz44n", None, [])
    with pytest.raises(drafts.DraftNotFound):
        drafts.retry_with(lager_voll, old.id, "irlz44n")


def test_neu_suchen_waehrend_der_vorbereitung(lager_voll):
    draft = drafts.create(lager_voll, "irlz44m")
    (draft.folder / drafts.LOCK_FILE).touch()
    with pytest.raises(ValueError, match="wird gerade vorbereitet"):
        drafts.retry_with(lager_voll, draft.id, "irlz44n")
    assert len(drafts.entries(lager_voll)) == 1


# ------------------------------------------------------------------ Seiten


@pytest.fixture()
def server(lager_voll, config_path):
    app = create_app(lager_voll, {"write_token": "", **LLM_CFG}, config_path)
    return app, TestClient(app, client=("127.0.0.1", 50000))


def test_foto_knopf_auf_neues_bauteil(client):
    page = client.get("/neu").text
    assert "data-photo-pick" in page and ">Foto</span>" in page
    assert 'action="/neu/foto"' in page and 'enctype="multipart/form-data"' in page
    assert 'name="fotos" accept="image/*" capture="environment" multiple' in page
    assert f'data-max="{photo.MAX_PHOTOS}"' in page
    # Kein Herunterzählen: Erstellt wird mit dem Knopf in der Ablage (Wunsch von Lukas).
    assert "data-photo-send>Vorschlag erstellen</button>" in page
    # Ohne JavaScript: ein normales Formular mit eigenem Knopf.
    assert "Vorschlag aus Fotos erstellen" in page


def test_fotos_hochladen_und_pruefen(server, lager_voll, monkeypatch):
    app, client = server
    sent = client.post(
        "/neu/foto",
        files=[("fotos", ("IMG_1.jpg", JPEG, "image/jpeg")), ("fotos", ("IMG_2.png", PNG, "image/png"))],
        follow_redirects=False,
    )
    assert sent.status_code == 303
    (draft,) = drafts.entries(lager_voll)
    assert sent.headers["location"] == f"/neu?hinweis=vorschlag&entwurf={draft.id}"
    page = client.get(sent.headers["location"]).text
    assert "Die 2 Fotos werden ausgewertet. Der Vorschlag steht gleich unten zum Prüfen." in page
    assert '<span class="draft-name">Foto</span>' in page
    assert " autofocus" not in page  # am Handy soll nach dem Foto keine Tastatur aufgehen

    # Solange er wartet, zeigt die Seite des Vorschlags schon die Fotos.
    waiting = client.get(f"/vorschlag/{draft.id}").text
    assert "Aus Fotos" in waiting and f'src="/vorschlag/{draft.id}/datei/images/foto-1.jpg"' in waiting
    image = client.get(f"/vorschlag/{draft.id}/datei/images/foto-2.png")
    assert (image.status_code, image.content, image.headers["content-type"]) == (200, PNG, "image/png")

    fake_llm(monkeypatch, answers(suchbegriff="NE555P", gelesen=["NE555P", "<b>TI</b>"]))
    app.state.worker.run_once()
    page = client.get(f"/vorschlag/{draft.id}").text
    assert "Eingabe: „NE555P“ (aus dem Foto gelesen)" in page
    assert '<h2 id="foto-titel">Fotos</h2>' in page
    assert "NE555P<br>&lt;b&gt;TI&lt;/b&gt;" in page  # gelesener Text wird sicher angezeigt
    assert "Transistor im TO-220-Gehäuse" in page and "Sicherheit der KI" in page
    assert 'name="bezeichnung" value="NE555P"' in page
    assert "von der KI aus dem Foto gelesen – bitte prüfen" in page and "source-photo" in page
    assert "Falscher Suchbegriff?" not in page and "/eingabe" not in page
    assert f'<form action="/vorschlag/{draft.id}/erneut" method="get">' in page
    step = client.get(f"/vorschlag/{draft.id}/erneut").text
    assert 'name="eingabe" value="NE555P"' in step and " required" not in step.split('name="eingabe"')[1].split(">")[0]

    saved = client.post(
        f"/vorschlag/{draft.id}",
        data={"bezeichnung": "NE555P", "kategorie": "mosfets", "menge": "1"},
        follow_redirects=False,
    )
    assert saved.status_code == 303
    assert (lager_voll / "mosfets" / "NE555P" / "images" / "foto-1.jpg").read_bytes() == JPEG


def test_foto_zu_vorhandenem_bauteil(server, lager_voll, monkeypatch):
    app, client = server
    client.post("/neu/foto", files=[("fotos", ("a.jpg", JPEG, "image/jpeg"))])
    fake_llm(monkeypatch, answers())  # die KI liest IRLZ44N, und das gibt es schon
    app.state.worker.run_once()
    (draft,) = drafts.entries(lager_voll)
    assert 'gibt es schon: <a href="/p/IRLZ44N">IRLZ44N</a>' in client.get("/neu").text
    page = client.get(f"/vorschlag/{draft.id}").text
    assert "Gibt es schon im Lager" in page and "verwirf den Vorschlag" in page


def test_foto_fehler_bleiben_auf_der_seite(client, lager_voll):
    empty = client.post("/neu/foto")
    assert empty.status_code == 400 and "mindestens ein Foto" in empty.text
    wrong = client.post("/neu/foto", files=[("fotos", ("x.pdf", b"%PDF-1.4", "application/pdf"))])
    assert wrong.status_code == 400 and "x.pdf ist kein Foto" in wrong.text
    assert 'role="alert"' in wrong.text  # static/app.js zeigt diese Meldung neben den Fotos
    assert drafts.entries(lager_voll) == []


def test_neu_suchen_auf_der_seite(server, lager_voll, monkeypatch):
    app, client = server
    client.post("/neu/foto", files=[("fotos", ("a.jpg", JPEG, "image/jpeg"))])
    fake_llm(monkeypatch, answers(gelesen=[], suchbegriff=""))
    app.state.worker.run_once()
    (old,) = drafts.entries(lager_voll)
    page = client.get(f"/vorschlag/{old.id}").text
    assert photo.NOTHING_READ in page and "unter „Erneut vorbereiten“ selbst eingeben" in page
    assert 'class="act act-retry" aria-label="Erneut vorbereiten" title="Erneut vorbereiten">' in page and "<details" not in page.split("<main")[1].split("</main>")[0]
    step = client.get(f"/vorschlag/{old.id}/erneut").text
    assert 'name="eingabe" value=""' in step
    assert "Bleibt der Suchbegriff leer, liest die KI das Foto noch einmal." in step

    again = client.post(f"/vorschlag/{old.id}/erneut", data={"eingabe": "IRF9530"}, follow_redirects=False)
    (new,) = drafts.entries(lager_voll)
    assert (again.status_code, again.headers["location"]) == (303, f"/vorschlag/{new.id}")
    assert (new.input, new.photo["files"]) == ("IRF9530", ["images/foto-1.jpg"])
    assert client.get(f"/vorschlag/{old.id}").status_code == 404
    # Ohne Suchbegriff bleibt es beim selben Vorschlag: Die Schritte laufen noch einmal.
    empty = client.post(f"/vorschlag/{new.id}/erneut", data={"eingabe": " "}, follow_redirects=False)
    assert (empty.status_code, empty.headers["location"]) == (303, f"/vorschlag/{new.id}")
    assert [d.id for d in drafts.entries(lager_voll)] == [new.id]
    assert client.post("/vorschlag/20261127T091500Z/erneut", data={"eingabe": "x"}).status_code == 404


def test_fotos_bei_schreibschutz(geschuetzt, lager_voll):
    page = geschuetzt.get("/neu").text
    assert "data-photo-pick" not in page
    assert geschuetzt.post("/neu/foto", files=[("fotos", ("a.jpg", JPEG, "image/jpeg"))]).status_code == 403
    assert geschuetzt.post("/api/v1/drafts/photo", files=[("photos", ("a.jpg", JPEG, "image/jpeg"))]).status_code == 403
    assert drafts.entries(lager_voll) == []


# ------------------------------------------------------------------ API und CLI


def test_api_fotos(server, lager_voll, monkeypatch):
    app, client = server
    created = client.post(
        "/api/v1/drafts/photo",
        files=[("photos", ("a.jpg", JPEG, "image/jpeg")), ("photos", ("b.webp", WEBP, "image/webp"))],
    )
    assert created.status_code == 201
    body = created.json()
    assert (body["status"], body["input"], body["title"]) == ("queued", "", "Foto")
    assert body["photo"]["files"] == ["images/foto-1.jpg", "images/foto-2.webp"]
    assert client.post("/api/v1/drafts/photo", files=[("photos", ("x.txt", b"text", "text/plain"))]).status_code == 400

    fake_llm(monkeypatch, answers(suchbegriff="IRLZ44M"))
    app.state.worker.run_once()
    ready = client.get(f"/api/v1/drafts/{body['id']}").json()
    assert (ready["input"], ready["title"], ready["photo"]["term"]) == ("IRLZ44M", "IRLZ44M", "IRLZ44M")
    assert ready["fields"]["part"] == {"value": "IRLZ44M", "source": {"kind": "photo"}}

    again = client.post(f"/api/v1/drafts/{body['id']}/retry", json={"input": "IRLZ44N"})
    assert again.status_code == 201
    assert (again.json()["input"], again.json()["status"]) == ("IRLZ44N", "queued")
    assert again.json()["photo"]["files"] == ["images/foto-1.jpg", "images/foto-2.webp"]
    assert client.get(f"/api/v1/drafts/{body['id']}").status_code == 404
    assert client.post(f"/api/v1/drafts/{again.json()['id']}/retry", json={"input": ""}).status_code == 400
    assert client.post("/api/v1/drafts/20261127T091500Z/retry", json={"input": "x"}).status_code == 404


def test_cli_fotos(lager_voll, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_require_root", lambda: lager_voll)
    monkeypatch.setattr(cli, "load_config", lambda: LLM_CFG)
    fake_llm(monkeypatch, answers(suchbegriff="IRLZ44M"))
    runner = CliRunner()
    first, second = tmp_path / "bauteil.jpg", tmp_path / "tuete.png"
    first.write_bytes(JPEG)
    second.write_bytes(PNG)

    result = runner.invoke(cli.app, ["draft", "new", "--foto", str(first), "--foto", str(second)])
    assert result.exit_code == 0, result.output
    assert "Fotos: images/foto-1.jpg, images/foto-2.png" in result.output
    assert "Von der KI gelesen (ohne Beleg): IRLZ44N | IOR 543P" in result.output
    assert "Suchbegriff daraus: IRLZ44M" in result.output
    assert "Bezeichnung: IRLZ44M  [von der KI aus dem Foto gelesen – bitte prüfen]" in result.output
    draft_id = drafts.entries(lager_voll)[0].id
    assert f"{draft_id}  IRLZ44M  (" in runner.invoke(cli.app, ["draft", "list"]).output

    again = runner.invoke(cli.app, ["draft", "retry", draft_id, "IRF9530"])
    assert again.exit_code == 0, again.output
    assert "Bezeichnung: IRF9530  [aus deiner Eingabe]" in again.output
    assert drafts.RETRY_NOTE in again.output
    assert [d.input for d in drafts.entries(lager_voll)] == ["IRF9530"]

    both = runner.invoke(cli.app, ["draft", "new", "irlz44n", "--foto", str(first)])
    assert both.exit_code == 1 and "nicht beides" in both.output
    missing = runner.invoke(cli.app, ["draft", "new", "--foto", str(tmp_path / "fehlt.jpg")])
    assert missing.exit_code == 1 and "lässt sich nicht lesen" in missing.output
    assert runner.invoke(cli.app, ["draft", "new"]).exit_code == 1


def test_eintrag_in_draft_yaml(lager_voll, monkeypatch):
    """draft.yaml bleibt sprachneutral: englische Schlüssel, Pfade mit „/“."""
    fake_llm(monkeypatch, answers())
    ready = prepared(lager_voll, [("a.jpg", JPEG)])
    doc = yaml.safe_load((ready.folder / drafts.DRAFT_FILE).read_text(encoding="utf-8"))
    assert doc["input"] == "IRLZ44N"
    assert set(doc["photo"]) == set(photo.EMPTY)
    assert doc["photo"]["files"] == ["images/foto-1.jpg"]
    assert doc["files"] == [{"path": "images/foto-1.jpg", "source": {"kind": "input"}}]


# ------------------------------------------------------------------ Lagerfach gleich mitgeben (D39)


def test_foto_mit_lagerfach(server, lager_voll, monkeypatch):
    app, client = server
    page = client.get("/neu").text
    # In der Ablage (mit JavaScript) und als einfaches Feld (ohne JavaScript).
    assert 'id="foto_fach" type="text" data-photo-place' in page
    assert 'id="foto_fach_einfach" class="nojs" type="text" name="lagerfach"' in page

    sent = client.post(
        "/neu/foto", files=[("fotos", ("a.jpg", JPEG, "image/jpeg"))], data={"lagerfach": " A-03-2 "},
        follow_redirects=False,
    )
    assert sent.status_code == 303
    (draft,) = drafts.entries(lager_voll)
    assert (draft.location, draft.input) == ("A-03-2", "")
    fake_llm(monkeypatch, answers(suchbegriff="IRLZ44M"))
    app.state.worker.run_once()
    assert 'name="lagerfach" value="A-03-2"' in client.get(f"/vorschlag/{draft.id}").text
    # Auch nach „neu suchen“ bleibt das Fach.
    client.post(f"/vorschlag/{draft.id}/erneut", data={"eingabe": "IRF9530"})
    (new,) = drafts.entries(lager_voll)
    assert (new.location, new.photo["files"]) == ("A-03-2", ["images/foto-1.jpg"])


def test_foto_mit_lagerfach_ueber_api_und_cli(server, lager_voll, tmp_path, monkeypatch):
    app, client = server
    created = client.post(
        "/api/v1/drafts/photo", files=[("photos", ("a.jpg", JPEG, "image/jpeg"))], data={"location": "B-07"}
    )
    assert created.status_code == 201 and created.json()["location"] == "B-07"
    too_long = client.post(
        "/api/v1/drafts/photo", files=[("photos", ("a.jpg", JPEG, "image/jpeg"))], data={"location": "x" * 81}
    )
    assert too_long.status_code == 400

    monkeypatch.setattr(cli, "_require_root", lambda: lager_voll)
    monkeypatch.setattr(cli, "load_config", lambda: LLM_CFG)
    fake_llm(monkeypatch, answers(suchbegriff="IRLZ44M"))
    photo_file = tmp_path / "bauteil.jpg"
    photo_file.write_bytes(JPEG)
    result = CliRunner().invoke(cli.app, ["draft", "new", "--foto", str(photo_file), "-l", "C-01"])
    assert result.exit_code == 0, result.output
    assert "Lagerfach: C-01  [von dir mitgegeben]" in result.output


# ------------------------------------------------------------------ Von vorn, ab dem Foto (D39)


def test_von_vorn_liest_das_foto_neu(lager_voll, monkeypatch):
    calls = []
    fake_llm(monkeypatch, answers(suchbegriff="IRLZ44M"), calls)  # falsch gelesen
    old = drafts.create_from_photos(lager_voll, [("a.jpg", JPEG)], "A-03-2")
    assert drafts.process(lager_voll, old.id, LLM_CFG)
    assert drafts.load(lager_voll, old.id).input == "IRLZ44M"

    new = drafts.restart(lager_voll, old.id, ["mouser"])
    assert new.id != old.id
    # Wie frisch fotografiert: ohne Suchbegriff, mit Fotos und Lagerfach, ohne Mouser.
    assert (new.input, new.title, new.status) == ("", "Foto", "queued")
    assert (new.skip, new.location) == (("mouser",), "A-03-2")
    assert (new.photo["files"], new.photo["term"], new.photo["note"]) == (["images/foto-1.jpg"], "", "")
    assert (new.folder / "images" / "foto-1.jpg").read_bytes() == JPEG
    (entry,) = trash.entries(lager_voll)
    assert (entry.kind, entry.name) == ("draft", "IRLZ44M")  # der alte liegt im Papierkorb

    fake_llm(monkeypatch, answers(suchbegriff="IRLZ44N"), calls)
    assert drafts.process(lager_voll, new.id, LLM_CFG)
    ready = drafts.load(lager_voll, new.id)
    assert [name for name, _ in calls].count("foto") == 2  # das Foto wurde noch einmal gelesen
    assert (ready.input, ready.source("part")) == ("IRLZ44N", {"kind": "photo"})
    assert ready.mouser["note"] == mouser.SKIPPED


def test_von_vorn_behaelt_einen_berichtigten_suchbegriff(lager_voll, monkeypatch):
    calls = []
    fake_llm(monkeypatch, answers(suchbegriff="IRLZ44M"), calls)
    old = prepared(lager_voll, [("a.jpg", JPEG)])
    fixed = drafts.retry_with(lager_voll, old.id, "IRF9530")  # von Lukas berichtigt
    assert drafts.process(lager_voll, fixed.id, LLM_CFG)
    again = drafts.restart(lager_voll, fixed.id)
    assert (again.input, again.skip, again.photo["note"]) == ("IRF9530", (), drafts.RETRY_NOTE)
    assert drafts.process(lager_voll, again.id, LLM_CFG)
    assert [name for name, _ in calls].count("foto") == 1  # nicht noch einmal gelesen

    # Ein getippter Vorschlag ohne Fotos fängt mit derselben Eingabe von vorn an.
    typed = drafts.create(lager_voll, "bc547", "Kiste 2")
    assert drafts.process(lager_voll, typed.id)
    fresh = drafts.restart(lager_voll, typed.id, ["mouser"])
    assert (fresh.input, fresh.photo, fresh.location, fresh.skip) == ("bc547", None, "Kiste 2", ("mouser",))
    with pytest.raises(ValueError, match="lässt sich nicht überspringen"):
        drafts.restart(lager_voll, fresh.id, ["ki"])
    (fresh.folder / drafts.LOCK_FILE).touch()
    with pytest.raises(ValueError, match="wird gerade vorbereitet"):
        drafts.restart(lager_voll, fresh.id)
    with pytest.raises(drafts.DraftNotFound):
        drafts.restart(lager_voll, typed.id)


def test_erneut_ohne_mouser_faengt_beim_foto_an(server, lager_voll, monkeypatch):
    app, client = server
    client.post("/neu/foto", files=[("fotos", ("a.jpg", JPEG, "image/jpeg"))], data={"lagerfach": "A-03-2"})
    calls = []
    fake_llm(monkeypatch, answers(suchbegriff="IRLZ44M"), calls)
    app.state.worker.run_once()
    (old,) = drafts.entries(lager_voll)

    again = client.post(f"/vorschlag/{old.id}/erneut", data={"mouser": "ohne"}, follow_redirects=False)
    (new,) = drafts.entries(lager_voll)
    assert new.id != old.id
    assert (again.status_code, again.headers["location"]) == (303, f"/vorschlag/{new.id}")
    assert (new.input, new.skip, new.location) == ("", ("mouser",), "A-03-2")
    app.state.worker.run_once()
    assert [name for name, _ in calls].count("foto") == 2
    page = client.get(f"/vorschlag/{new.id}").text
    assert 'class="act act-retry" aria-label="Erneut vorbereiten mit Mouser" title="Erneut vorbereiten mit Mouser">' in page and 'name="mouser" value="mit"' in page
    step = client.get(f"/vorschlag/{new.id}/erneut", params={"mouser": "mit"}).text
    assert "<h1>Erneut vorbereiten mit Mouser</h1>" in step
    assert "Bleibt der Suchbegriff, wie er ist, liest die KI das Foto noch einmal." in step
    assert client.post("/vorschlag/20261127T091500Z/erneut", data={"mouser": "ohne"}).status_code == 404
