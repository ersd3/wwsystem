"""Tests für „Neu ergänzen“: ein Vorschlag für ein vorhandenes Bauteil (drafts.create_for_part,
drafts.revise), Knopf und Seiten, API und CLI. Wunsch von Lukas vom 2026-12-25: ein Bauteil neu
verarbeiten lassen, wenn Bild, Titel oder Beschreibung nicht passen."""
import json

import pytest
import yaml
from typer.testing import CliRunner

from lager import assist, cli, drafts, images, indexer, parts, trash

JPEG = b"\xff\xd8\xff\xe0" + b"neues-produktbild"
PDF = b"%PDF-1.4 neues datenblatt"
MOUSER = {"kind": "api", "name": "Mouser", "url": "https://www.mouser.de/ProductDetail/IRLZ44NPBF"}


def part_yaml(root, *path) -> dict:
    return yaml.safe_load(root.joinpath(*path, "part.yaml").read_text(encoding="utf-8"))


def ready_revision(root, part="IRLZ44N", fields=None, files=None, text=""):
    """Vorschlag für ein vorhandenes Bauteil, fertig vorbereitet und mit den Werten und Dateien,
    die sonst Mouser, Recherche und KI liefern."""
    draft = drafts.create_for_part(root, part, text)
    assert drafts.process(root, draft.id)
    path = draft.folder / drafts.DRAFT_FILE
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    for name, (value, source) in (fields or {}).items():
        doc["fields"][name] = {"value": value, "source": source}
    for rel, content, source in files or []:
        target = draft.folder.joinpath(*rel.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        doc["files"].append({"path": rel, "source": source})
    path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return drafts.load(root, draft.id)


NEW = {
    "part": ("IRLZ44NPBF", MOUSER),
    "name": ("MOSFETs MOSFT 55V 47A 22mOhm", MOUSER),
    "manufacturer": ("Infineon Technologies", MOUSER),
    "aliases": (["IRLZ44N PBF"], {"kind": "ai"}),
    "notes": (f"{assist.NOTES_HEADER}\nLogikpegel-MOSFET", {"kind": "ai"}),
}


@pytest.fixture()
def run(lager_voll, monkeypatch):
    monkeypatch.setattr(cli, "_require_root", lambda: lager_voll)
    monkeypatch.setattr(cli, "load_config", lambda: {})
    indexer.rebuild(lager_voll, {})
    runner = CliRunner()
    return lambda *args: runner.invoke(cli.app, list(args))


# ------------------------------------------------------------------ Kern: anlegen


def test_vorschlag_fuer_ein_vorhandenes_bauteil(lager_voll):
    before = part_yaml(lager_voll, "mosfets", "IRLZ44N")
    draft = drafts.create_for_part(lager_voll, "irlz44n")
    # Gesucht wird mit der Bezeichnung; der Vorschlag weiß, zu welchem Bauteil er gehört.
    assert (draft.target, draft.input, draft.status) == ("IRLZ44N", "IRLZ44N", "queued")
    assert draft.as_dict(lager_voll)["target"] == "IRLZ44N"
    assert drafts.process(lager_voll, draft.id)
    # Am Bauteil ändert das Vorbereiten nichts.
    assert part_yaml(lager_voll, "mosfets", "IRLZ44N") == before

    other = drafts.create_for_part(lager_voll, "IRLZ44N", "  IRLZ44NPBF  ")
    assert (other.target, other.input) == ("IRLZ44N", "IRLZ44NPBF")
    assert drafts.create_for_part(lager_voll, "IRLZ44N", skip=["mouser"]).skip == ("mouser",)
    with pytest.raises(ValueError, match="Teil nicht gefunden: GIBTSNICHT"):
        drafts.create_for_part(lager_voll, "GIBTSNICHT")
    # Ein gewöhnlicher Vorschlag hat kein Ziel.
    assert drafts.create(lager_voll, "ne555").target == ""


def test_neuer_suchbegriff_und_neustart_behalten_das_ziel(lager_voll):
    draft = ready_revision(lager_voll)
    again = drafts.retry_with(lager_voll, draft.id, "IRLZ44NPBF")
    assert (again.target, again.input) == ("IRLZ44N", "IRLZ44NPBF")
    assert drafts.process(lager_voll, again.id)
    fresh = drafts.restart(lager_voll, again.id, ["mouser"])
    assert (fresh.target, fresh.skip) == ("IRLZ44N", ("mouser",))


# ------------------------------------------------------------------ Kern: übernehmen


def test_uebernehmen_aktualisiert_das_bauteil(lager_voll):
    draft = ready_revision(lager_voll, fields=NEW)
    part_dir, errors = drafts.revise(
        lager_voll, draft.id,
        {"name": "MOSFETs MOSFT 55V 47A 22mOhm", "manufacturer": "Infineon Technologies"},
    )
    assert errors == [] and part_dir == lager_voll / "mosfets" / "IRLZ44N"
    doc = part_yaml(lager_voll, "mosfets", "IRLZ44N")
    assert (doc["name"], doc["manufacturer"]) == ("MOSFETs MOSFT 55V 47A 22mOhm", "Infineon Technologies")
    # Was nicht genannt ist, bleibt: Lagerfach, Menge, Aliase, Tags.
    assert (doc["location"], doc["quantity"], doc["aliases"], doc["tags"]) == ("A-03-2", 5, ["IRLZ44NTR"], ["n-kanal", "to-220"])
    assert (part_dir / "datasheet.pdf").is_file()
    assert drafts.entries(lager_voll) == [] and trash.entries(lager_voll) == []  # der Vorschlag ist erledigt


def test_umbenennen_laesst_die_alte_bezeichnung_als_alias(lager_voll):
    draft = ready_revision(lager_voll, fields=NEW)
    part_dir, errors = drafts.revise(lager_voll, draft.id, {"aliases": ["IRLZ44NTR", "IRLZ44N PBF"]}, "IRLZ44NPBF")
    assert errors == [] and part_dir == lager_voll / "mosfets" / "IRLZ44NPBF"
    assert not (lager_voll / "mosfets" / "IRLZ44N").exists()
    doc = part_yaml(lager_voll, "mosfets", "IRLZ44NPBF")
    assert (doc["part"], doc["aliases"]) == ("IRLZ44NPBF", ["IRLZ44NTR", "IRLZ44N PBF", "IRLZ44N"])
    assert (part_dir / "datasheet.pdf").is_file()  # die Dateien wandern mit


def test_verschieben_in_eine_andere_kategorie(lager_voll):
    draft = ready_revision(lager_voll, "IRF540N")
    part_dir, _errors = drafts.revise(lager_voll, draft.id, {}, None, "mosfets", "n-kanal")
    assert part_dir == lager_voll / "mosfets" / "n-kanal" / "IRF540N"


def test_dateien_kommen_dazu_und_doppelte_nicht(lager_voll):
    same = (lager_voll / "mosfets" / "IRLZ44N" / "datasheet.pdf").read_bytes()
    draft = ready_revision(lager_voll, files=[
        ("irlz44n-datasheet.pdf", same, MOUSER),   # derselbe Inhalt unter anderem Namen
        ("datasheet.pdf", PDF, MOUSER),            # derselbe Name, anderer Inhalt
    ])
    part_dir, errors = drafts.revise(lager_voll, draft.id, {})
    assert errors == []
    assert not (part_dir / "irlz44n-datasheet.pdf").exists()  # liegt schon da, nicht noch einmal
    # Nichts wird überschrieben: Die neue Fassung bekommt eine Nummer.
    assert (part_dir / "datasheet.pdf").read_bytes() == same
    assert (part_dir / "datasheet-2.pdf").read_bytes() == PDF
    assert drafts.entries(lager_voll) == []


def test_neues_bild_wird_das_bauteilbild(lager_voll):
    part_dir = lager_voll / "mosfets" / "IRLZ44N"
    old = (part_dir / "images" / "foto.JPG").read_bytes()
    assert images.main_image(images.pictures_in(part_dir)) == "images/foto.JPG"
    draft = ready_revision(lager_voll, files=[("images/bild.jpg", JPEG, MOUSER)])
    assert draft.image == "images/bild.jpg"
    _dir, errors = drafts.revise(lager_voll, draft.id, {})
    assert errors == []
    assert images.pictures_in(part_dir) == ["images/bild.jpg", "images/foto.JPG"]
    assert (part_dir / "images" / "bild.jpg").read_bytes() == JPEG
    assert (part_dir / "images" / "foto.JPG").read_bytes() == old  # das bisherige bleibt

    # Hat das Bauteil schon ein bild.*, wird es nicht überschrieben, sondern heißt danach foto-<n>.
    again = ready_revision(lager_voll, files=[("images/bild.jpg", b"\xff\xd8\xff\xe0noch-ein-bild", MOUSER)])
    drafts.revise(lager_voll, again.id, {})
    assert (part_dir / "images" / "bild.jpg").read_bytes() == b"\xff\xd8\xff\xe0noch-ein-bild"
    assert (part_dir / "images" / "foto-1.jpg").read_bytes() == JPEG
    # Dasselbe Bild noch einmal ändert nichts.
    third = ready_revision(lager_voll, files=[("images/bild.jpg", b"\xff\xd8\xff\xe0noch-ein-bild", MOUSER)])
    drafts.revise(lager_voll, third.id, {})
    assert images.pictures_in(part_dir) == ["images/bild.jpg", "images/foto-1.jpg", "images/foto.JPG"]


def test_bild_nicht_uebernehmen(lager_voll):
    part_dir = lager_voll / "mosfets" / "IRLZ44N"
    draft = ready_revision(lager_voll, fields=NEW, files=[("images/bild.jpg", JPEG, MOUSER), ("neu.pdf", PDF, MOUSER)])
    _dir, errors = drafts.revise(lager_voll, draft.id, {"name": "Neu"}, take_image=False)
    assert errors == []
    assert images.pictures_in(part_dir) == ["images/foto.JPG"]  # das Bild bleibt, wie es war
    assert (part_dir / "neu.pdf").is_file() and part_yaml(lager_voll, "mosfets", "IRLZ44N")["name"] == "Neu"
    # Der Vorschlag liegt mit dem abgelehnten Bild im Papierkorb, zum Zurückholen.
    (entry,) = trash.entries(lager_voll)
    assert entry.kind == "draft" and drafts.entries(lager_voll) == []


def test_uebernehmen_mit_fehlern(lager_voll):
    plain = drafts.create(lager_voll, "ne555")
    assert drafts.process(lager_voll, plain.id)
    with pytest.raises(ValueError, match="gehört zu keinem vorhandenen Bauteil"):
        drafts.revise(lager_voll, plain.id, {})
    waiting = drafts.create_for_part(lager_voll, "IRLZ44N")
    with pytest.raises(ValueError, match="wird noch vorbereitet"):
        drafts.revise(lager_voll, waiting.id, {})
    # Die neue Bezeichnung gehört schon einem anderen Bauteil: nichts ändert sich.
    draft = ready_revision(lager_voll)
    with pytest.raises(ValueError, match="Teil existiert bereits"):
        drafts.revise(lager_voll, draft.id, {"name": "x"}, "IRF540N")
    assert part_yaml(lager_voll, "mosfets", "IRLZ44N")["name"] == "MOSFET N-Kanal 55 V / 47 A, TO-220"
    with pytest.raises(ValueError, match="lassen sich nicht ändern"):
        drafts.revise(lager_voll, draft.id, {"part": "x"})
    # Das Bauteil wurde inzwischen gelöscht.
    parts.delete_part(lager_voll, "IRLZ44N")
    with pytest.raises(ValueError, match="gibt es nicht mehr"):
        drafts.revise(lager_voll, draft.id, {})
    assert len(drafts.entries(lager_voll)) == 3  # alle Vorschläge sind noch da


# ------------------------------------------------------------------ Seiten


def test_knopf_und_seite_neu_ergaenzen(client, lager_voll):
    page = client.get("/p/IRLZ44N").text
    assert 'class="action" href="/p/IRLZ44N/neu-ergaenzen"' in page and "<span>Neu ergänzen</span>" in page
    page = client.get("/p/IRLZ44N/neu-ergaenzen").text
    assert "<h1>IRLZ44N neu ergänzen</h1>" in page
    assert 'name="eingabe" value="IRLZ44N"' in page  # Vorgabe ist die Bezeichnung
    assert "Am Bauteil ändert sich erst etwas, wenn du den Vorschlag speicherst." in page
    assert 'name="ohne_mouser"' not in page  # ohne eingerichtetes Mouser gibt es nichts zu überspringen
    assert client.get("/p/GIBTSNICHT/neu-ergaenzen").status_code == 404


def test_neu_ergaenzen_legt_einen_vorschlag_an(client, app, lager_voll):
    before = part_yaml(lager_voll, "mosfets", "IRLZ44N")
    started = client.post("/p/IRLZ44N/neu-ergaenzen", data={"eingabe": "IRLZ44NPBF"}, follow_redirects=False)
    (draft,) = drafts.entries(lager_voll)
    assert (started.status_code, started.headers["location"]) == (303, f"/vorschlag/{draft.id}")
    assert (draft.target, draft.input, draft.status) == ("IRLZ44N", "IRLZ44NPBF", "queued")
    assert part_yaml(lager_voll, "mosfets", "IRLZ44N") == before
    assert "Überarbeitung von IRLZ44N · erstellt am" in client.get("/neu").text
    # In der Liste gilt das Bauteil selbst nicht als „gibt es schon“.
    assert "gibt es schon:" not in client.get("/neu").text

    empty = client.post("/p/IRLZ44N/neu-ergaenzen", data={"eingabe": "x" * 201})
    assert empty.status_code == 400 and "Die Eingabe ist zu lang" in empty.text
    assert client.post("/p/GIBTSNICHT/neu-ergaenzen", data={"eingabe": "x"}).status_code == 404


def test_pruefseite_einer_ueberarbeitung(client, lager_voll):
    draft = ready_revision(lager_voll, fields=NEW, files=[("images/bild.jpg", JPEG, MOUSER)])
    page = client.get(f"/vorschlag/{draft.id}").text
    assert '<strong>Überarbeitung von <a href="/p/IRLZ44N">IRLZ44N</a>.</strong>' in page
    assert "<dt>Bezeichnung bisher</dt><dd>IRLZ44N</dd>" in page
    assert "<dt>Beschreibung bisher</dt><dd>MOSFET N-Kanal 55 V / 47 A, TO-220</dd>" in page
    assert "<dt>Hersteller bisher</dt><dd>Infineon</dd>" in page
    # Neue Werte stehen im Formular; Lagerfach, Menge und Ort kommen vom Bauteil.
    assert 'name="bezeichnung" value="IRLZ44NPBF"' in page and 'name="hersteller" value="Infineon Technologies"' in page
    assert 'name="lagerfach" value="A-03-2"' in page and 'name="menge" value="5"' in page
    assert '<option value="mosfets" selected>' in page
    # Aliase und Tags werden zusammengeführt, damit alte Bezeichnungen nicht verloren gehen.
    assert 'name="aliase" value="IRLZ44NTR, IRLZ44N PBF"' in page and 'name="tags" value="n-kanal, to-220"' in page
    assert 'class="act act-save" aria-label="Bauteil aktualisieren" title="Bauteil aktualisieren">' in page
    assert 'aria-label="Bauteil anlegen"' not in page
    assert 'name="bild_uebernehmen" value="1" checked' in page
    assert "Gibt es schon im Lager" not in page  # es ist dasselbe Bauteil


def test_eigene_notizen_bleiben_ki_notizen_werden_ersetzt(client, lager_voll):
    parts.update_part(lager_voll, "IRLZ44N", {"notes": "Aus der Bastelkiste von Opa."})
    client.post("/api/v1/index/rebuild")
    draft = ready_revision(lager_voll, fields=NEW)
    assert "Aus der Bastelkiste von Opa.</textarea>" in client.get(f"/vorschlag/{draft.id}").text
    drafts.discard(lager_voll, draft.id)

    parts.update_part(lager_voll, "IRLZ44N", {"notes": f"{assist.NOTES_HEADER}\nalte Zusammenfassung"})
    client.post("/api/v1/index/rebuild")
    draft = ready_revision(lager_voll, fields=NEW)
    page = client.get(f"/vorschlag/{draft.id}").text
    assert "Logikpegel-MOSFET</textarea>" in page and "alte Zusammenfassung" not in page


def test_speichern_aktualisiert_statt_anzulegen(client, lager_voll):
    draft = ready_revision(lager_voll, fields=NEW, files=[("images/bild.jpg", JPEG, MOUSER), ("neu.pdf", PDF, MOUSER)])
    form = {
        "bezeichnung": "IRLZ44N", "kategorie": "mosfets", "unterkategorie": "", "name": "MOSFET 55 V Logikpegel",
        "hersteller": "Infineon Technologies", "lagerfach": "A-03-2", "menge": "5",
        "tags": "n-kanal, to-220", "aliase": "IRLZ44NTR, IRLZ44N PBF", "notizen": "geprüft",
        "bild_gefragt": "1", "bild_uebernehmen": "1",
    }
    saved = client.post(f"/vorschlag/{draft.id}", data=form, follow_redirects=False)
    assert (saved.status_code, saved.headers["location"]) == (303, "/p/IRLZ44N?aktualisiert=1")
    page = client.get(saved.headers["location"]).text
    assert "Die Angaben aus dem Vorschlag sind übernommen." in page
    assert "MOSFET 55 V Logikpegel" in page and '<img src="/files/mosfets/IRLZ44N/images/bild.jpg"' in page
    # Es ist dasselbe Bauteil geblieben, kein zweites entstanden.
    body = client.get("/api/v1/parts", params={"q": "irlz44n"}).json()
    assert [t["part"] for t in body["treffer"]] == ["IRLZ44N"]
    assert body["treffer"][0]["quantity"] == 5 and body["treffer"][0]["notes"] == "geprüft"
    assert {"images/bild.jpg", "images/foto.JPG", "neu.pdf", "datasheet.pdf"} <= {f["path"] for f in body["treffer"][0]["files"]}
    assert drafts.entries(lager_voll) == []


def test_speichern_mit_neuer_bezeichnung_und_ohne_bild(client, lager_voll):
    draft = ready_revision(lager_voll, fields=NEW, files=[("images/bild.jpg", JPEG, MOUSER)])
    form = {
        "bezeichnung": "IRLZ44NPBF", "kategorie": "mosfets", "name": "MOSFET", "hersteller": "Infineon",
        "lagerfach": "B-01", "menge": "7", "tags": "", "aliase": "IRLZ44NTR", "notizen": "",
        "bild_gefragt": "1",  # Häkchen abgewählt
    }
    saved = client.post(f"/vorschlag/{draft.id}", data=form, follow_redirects=False)
    assert saved.headers["location"] == "/p/IRLZ44NPBF?aktualisiert=1"
    part = client.get("/api/v1/parts/IRLZ44NPBF").json()
    assert (part["location"], part["quantity"], part["image"]) == ("B-01", 7, "images/foto.JPG")
    assert part["aliases"] == ["IRLZ44N", "IRLZ44NTR"]
    # Die alte Adresse führt weiter zum Bauteil (z. B. von einem gedruckten QR-Etikett).
    assert client.get("/p/IRLZ44N", follow_redirects=False).status_code == 307


def test_speichern_mit_fehlern_aendert_nichts(client, lager_voll):
    draft = ready_revision(lager_voll, fields=NEW)
    base = {"kategorie": "mosfets", "name": "x", "menge": "5", "aliase": ""}
    taken = client.post(f"/vorschlag/{draft.id}", data=dict(base, bezeichnung="IRF540N"))
    assert taken.status_code == 400 and "gehören schon zu einem anderen Bauteil: „IRF540N“" in taken.text
    forced = client.post(f"/vorschlag/{draft.id}", data=dict(base, bezeichnung="IRF540N", trotzdem="1"))
    assert forced.status_code == 400 and "existiert bereits" in forced.text  # der Ordnername ist vergeben
    wrong = client.post(f"/vorschlag/{draft.id}", data=dict(base, bezeichnung="IRLZ44N", menge="viele"))
    assert wrong.status_code == 400 and "ganze Zahl" in wrong.text
    assert part_yaml(lager_voll, "mosfets", "IRLZ44N")["name"] == "MOSFET N-Kanal 55 V / 47 A, TO-220"
    assert [d.id for d in drafts.entries(lager_voll)] == [draft.id]


def test_bauteil_inzwischen_geloescht(client, lager_voll):
    draft = ready_revision(lager_voll, fields=NEW)
    parts.delete_part(lager_voll, "IRLZ44N")
    client.post("/api/v1/index/rebuild")
    page = client.get(f"/vorschlag/{draft.id}").text
    assert "gibt es nicht mehr" in page and "nur noch verwerfen" in page
    gone = client.post(f"/vorschlag/{draft.id}", data={"bezeichnung": "IRLZ44N", "kategorie": "mosfets", "menge": "1"})
    assert gone.status_code == 400 and "gibt es nicht mehr" in gone.text


def test_neu_ergaenzen_bei_schreibschutz(geschuetzt, lager_voll):
    assert "neu-ergaenzen" not in geschuetzt.get("/p/IRLZ44N").text
    assert geschuetzt.post("/p/IRLZ44N/neu-ergaenzen", data={"eingabe": "x"}).status_code == 403
    assert "Der Schreibschutz ist aktiv" in geschuetzt.get("/p/IRLZ44N/neu-ergaenzen").text
    assert drafts.entries(lager_voll) == []


# ------------------------------------------------------------------ API und CLI


def test_api_vorschlag_fuer_ein_bauteil(client, lager_voll):
    created = client.post("/api/v1/drafts", json={"part": "irlz44n"})
    assert created.status_code == 201
    assert (created.json()["target"], created.json()["input"]) == ("IRLZ44N", "IRLZ44N")
    other = client.post("/api/v1/drafts", json={"part": "IRLZ44N", "input": "IRLZ44NPBF"}).json()
    assert (other["target"], other["input"]) == ("IRLZ44N", "IRLZ44NPBF")
    assert client.post("/api/v1/drafts", json={"part": "GIBTSNICHT"}).status_code == 400
    assert client.post("/api/v1/drafts", json={"input": "ne555"}).json()["target"] == ""


def test_cli_neu_ergaenzen(run, lager_voll):
    shown = run("draft", "new", "--teil", "IRLZ44N")
    assert shown.exit_code == 0, shown.output
    assert "Überarbeitung von: IRLZ44N" in shown.output and "Prüfen und übernehmen: lager draft save" in shown.output
    assert "Gibt es schon im Lager" not in shown.output
    (draft,) = drafts.entries(lager_voll)
    saved = run("draft", "save", draft.id, "-n", "MOSFET neu beschrieben", "--json")
    assert saved.exit_code == 0, saved.output
    assert json.loads(saved.output)["aktualisiert"] is True
    doc = part_yaml(lager_voll, "mosfets", "IRLZ44N")
    # Nur die Beschreibung ist neu; Menge, Fach, Aliase und Tags bleiben.
    assert (doc["name"], doc["quantity"], doc["location"]) == ("MOSFET neu beschrieben", 5, "A-03-2")
    assert (doc["aliases"], doc["tags"]) == (["IRLZ44NTR"], ["n-kanal", "to-220"])

    assert run("draft", "new", "--teil", "GIBTSNICHT").exit_code == 1
    renamed = run("draft", "new", "--teil", "IRLZ44N", "IRLZ44NPBF", "--json")
    draft_id = json.loads(renamed.output)["id"]
    assert run("draft", "save", draft_id, "-p", "IRF540N").exit_code == 1  # gehört einem anderen Bauteil
    assert run("draft", "save", draft_id, "-p", "IRLZ44NPBF", "-q", "9").exit_code == 0
    doc = part_yaml(lager_voll, "mosfets", "IRLZ44NPBF")
    assert (doc["quantity"], doc["aliases"]) == (9, ["IRLZ44NTR", "IRLZ44N"])
