"""Tests für das Bauteilbild (images.py): Regel, Festlegen, Trefferliste, Bauteilseite, API, CLI,
Bild aus einem Vorschlag. Wunsch von Lukas vom 2026-12-25: das Objekt schneller erkennen.

Die „Bilder“ sind wenige Bytes mit dem richtigen Dateianfang."""
import json

import pytest
from typer.testing import CliRunner

from lager import cli, db, drafts, images, indexer, search, websearch

JPEG = b"\xff\xd8\xff\xe0" + b"jpeg-daten"
PNG = b"\x89PNG\r\n\x1a\n" + b"png-daten"
WEBP = b"RIFF\x10\x00\x00\x00WEBP" + b"webp-daten"


def put(part_dir, rel, data=JPEG):
    path = part_dir.joinpath(*rel.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture()
def teil(lager_voll):
    """Der Ordner von IRF540N im Test-Lager: noch ohne Dateien. (IRLZ44N hat schon images/foto.JPG.)"""
    return lager_voll / "mosfets" / "IRF540N"


@pytest.fixture()
def run(lager_voll, monkeypatch):
    monkeypatch.setattr(cli, "_require_root", lambda: lager_voll)
    monkeypatch.setattr(cli, "load_config", lambda: {})
    indexer.rebuild(lager_voll, {})
    runner = CliRunner()
    return lambda *args: runner.invoke(cli.app, list(args))


def upload(client, part, name, data=JPEG):
    return client.post(f"/p/{part}/dateien", files=[("dateien", (name, data, "image/jpeg"))])


# ------------------------------------------------------------------ Regel


@pytest.mark.parametrize(
    "paths, expected",
    [
        ([], ""),
        (["datasheet.pdf", "kicad/TO-220.kicad_mod", "images/logo.svg"], ""),  # SVG zählt nicht
        (["images/foto-1.jpg"], "images/foto-1.jpg"),
        (["images/foto-10.jpg", "images/foto-2.jpg"], "images/foto-2.jpg"),  # sortiert wie beschriftet
        (["images/foto-1.jpg", "images/bild.png"], "images/bild.png"),  # bild.* geht vor
        (["images/foto-1.jpg", "images/Bild.JPG"], "images/Bild.JPG"),  # Groß/Klein egal
        (["bild.webp", "images/foto-1.jpg"], "bild.webp"),  # auch außerhalb von images/
        (["bild.webp", "images/bild.gif"], "images/bild.gif"),  # in images/ zuerst
        (["skizze.png", "images/foto-1.jpeg"], "images/foto-1.jpeg"),  # images/ vor dem Rest
        (["skizze.png", "datasheet.pdf"], "skizze.png"),
        (["images/bild-alt.jpg", "images/foto-1.jpg"], "images/bild-alt.jpg"),  # nur der Name „bild“ zählt besonders
    ],
)
def test_welches_bild_das_bauteilbild_ist(paths, expected):
    assert images.main_image(paths) == expected
    assert images.main_image(reversed(paths)) == expected  # die Reihenfolge der Liste ist egal


def test_bilder_eines_ordners(teil):
    put(teil, "images/foto-2.jpg")
    put(teil, "images/bild.png", PNG)
    put(teil, "skizze.gif", b"GIF89a")
    put(teil, "images/.versteckt.jpg")
    assert images.pictures_in(teil) == ["images/bild.png", "images/foto-2.jpg", "skizze.gif"]


# ------------------------------------------------------------------ Festlegen


def test_bild_festlegen_benennt_um(teil):
    put(teil, "images/foto-1.jpg", JPEG)
    put(teil, "images/foto-2.png", PNG)
    assert images.main_image(images.pictures_in(teil)) == "images/foto-1.jpg"

    assert images.set_main_image(teil, "images/foto-2.png") == "images/bild.png"
    assert images.pictures_in(teil) == ["images/bild.png", "images/foto-1.jpg"]
    assert (teil / "images" / "bild.png").read_bytes() == PNG

    # Ein anderes Bild festlegen: Das bisherige wird nicht überschrieben, es heißt dann foto-<n>.
    assert images.set_main_image(teil, "images/foto-1.jpg") == "images/bild.jpg"
    assert images.pictures_in(teil) == ["images/bild.jpg", "images/foto-1.png"]
    assert (teil / "images" / "foto-1.png").read_bytes() == PNG
    assert (teil / "images" / "bild.jpg").read_bytes() == JPEG
    # Schon das Bauteilbild: nichts ändert sich.
    assert images.set_main_image(teil, "images/bild.jpg") == "images/bild.jpg"
    assert images.pictures_in(teil) == ["images/bild.jpg", "images/foto-1.png"]


def test_bild_ausserhalb_von_images_wandert_dorthin(teil):
    put(teil, "skizze.webp", WEBP)
    assert images.set_main_image(teil, "skizze.webp") == "images/bild.webp"
    assert not (teil / "skizze.webp").exists() and (teil / "images" / "bild.webp").read_bytes() == WEBP


@pytest.mark.parametrize(
    "rel, expected",
    [
        ("", "Ungültiger Dateipfad"),
        ("../IRF540N/part.yaml", "Ungültiger Dateipfad"),
        ("/etc/passwd", "Ungültiger Dateipfad"),
        ("images/fehlt.jpg", "Datei nicht gefunden: images/fehlt.jpg"),
        ("datasheet.pdf", "datasheet.pdf ist kein Bild"),
        ("part.yaml", "part.yaml ist kein Bild"),
    ],
)
def test_bild_festlegen_mit_fehlern(teil, rel, expected):
    put(teil, "images/foto-1.jpg")
    put(teil, "datasheet.pdf", b"%PDF-1.4 test")
    with pytest.raises(ValueError, match=expected):
        images.set_main_image(teil, rel)
    assert images.pictures_in(teil) == ["images/foto-1.jpg"]


def test_index_nennt_das_bauteilbild(lager_voll, teil):
    put(teil, "images/foto-1.jpg")
    indexer.rebuild(lager_voll, {})
    conn = db.connect(lager_voll, create=False)
    try:
        assert search.get_part(conn, "IRF540N")["image"] == "images/foto-1.jpg"
        assert search.get_part(conn, "223-0.1W")["image"] == ""
        assert [hit["image"] for hit in search.search(conn, "irf540n")] == ["images/foto-1.jpg"]
    finally:
        conn.close()


# ------------------------------------------------------------------ Seiten


def test_trefferliste_ohne_bilder_bleibt_wie_sie_war(client, lager_voll):
    assert "card-thumb" not in client.get("/", params={"q": "irf540n"}).text
    assert "card-thumb" not in client.get("/", params={"kategorie": "widerstaende"}).text


def test_trefferliste_mit_bildern(client, lager_voll):
    # Im Test-Lager hat nur IRLZ44N ein Bild (images/foto.JPG).
    page = client.get("/").text
    assert '<img src="/files/mosfets/IRLZ44N/images/foto.JPG" alt="" loading="lazy" decoding="async">' in page
    # Jede Karte bekommt den Platz, damit die Texte untereinander stehen; ohne Bild bleibt er leer.
    assert page.count('class="card-thumb"') == page.count('class="card-main"') == 4
    assert page.count("<img ") == 1

    upload(client, "IRF540N", "foto.jpg")
    page = client.get("/", params={"q": "irf540n"}).text
    assert '<img src="/files/mosfets/IRF540N/images/foto.jpg"' in page
    # Auch die nachgeladene Liste (Suche beim Tippen) zeigt die Bilder.
    assert "/files/mosfets/IRF540N/images/foto.jpg" in client.get("/suche", params={"q": "irf5"}).text
    image = client.get("/files/mosfets/IRF540N/images/foto.jpg")
    assert (image.status_code, image.content, image.headers["content-type"]) == (200, JPEG, "image/jpeg")


def test_bauteilseite_zeigt_das_bild(client, lager_voll, teil):
    page = client.get("/p/IRF540N").text
    assert "part-image" not in page and "Als Bild" not in page
    assert 'data-pick="foto"' in page and "Foto aufnehmen" in page
    assert 'accept="image/*" capture="environment"' in page and "data-shrink" in page
    assert "Das erste Bild wird das Bauteilbild" in page

    upload(client, "IRF540N", "foto.jpg", JPEG)
    upload(client, "IRF540N", "tuete.png", PNG)
    page = client.get("/p/IRF540N").text
    assert '<img src="/files/mosfets/IRF540N/images/foto.jpg" alt="Bild von IRF540N">' in page
    assert "· Bauteilbild</span>" in page
    # Nur das andere Bild bekommt den Knopf.
    assert page.count(">Als Bild</button>") == 1
    assert 'aria-label="images/tuete.png als Bauteilbild festlegen"' in page

    chosen = client.post("/p/IRF540N/bild", data={"datei": "images/tuete.png"}, follow_redirects=False)
    assert (chosen.status_code, chosen.headers["location"]) == (303, "/p/IRF540N?bild=images%2Fbild.png")
    page = client.get(chosen.headers["location"]).text
    assert "Das Bauteilbild ist festgelegt." in page
    assert '<img src="/files/mosfets/IRF540N/images/bild.png" alt="Bild von IRF540N">' in page
    assert (teil / "images" / "bild.png").read_bytes() == PNG and (teil / "images" / "foto.jpg").is_file()
    # Die Meldung gilt nur, wenn es stimmt.
    assert "festgelegt" not in client.get("/p/IRF540N", params={"bild": "images/foto.jpg"}).text


def test_bild_festlegen_fehler_und_schreibschutz(client, geschuetzt, lager_voll):
    wrong = client.post("/p/IRLZ44N/bild", data={"datei": "datasheet.pdf"})
    assert wrong.status_code == 400 and "datasheet.pdf ist kein Bild" in wrong.text
    assert client.post("/p/GIBTSNICHT/bild", data={"datei": "x.jpg"}).status_code == 404
    assert geschuetzt.post("/p/IRF540N/bild", data={"datei": "images/foto.jpg"}).status_code == 403
    page = geschuetzt.get("/p/IRF540N").text
    assert "Foto aufnehmen" not in page and "Als Bild" not in page


# ------------------------------------------------------------------ API und CLI


def test_api_bauteilbild(client, lager_voll, teil):
    assert client.get("/api/v1/parts/IRF540N").json()["image"] == ""
    put(teil, "images/foto-1.jpg", JPEG)
    put(teil, "images/foto-2.png", PNG)
    client.post("/api/v1/index/rebuild")
    assert client.get("/api/v1/parts/IRF540N").json()["image"] == "images/foto-1.jpg"
    hits = client.get("/api/v1/parts", params={"q": "irf540n"}).json()["treffer"]
    assert hits[0]["image"] == "images/foto-1.jpg"

    changed = client.put("/api/v1/parts/IRF540N/image", json={"path": "images/foto-2.png"})
    assert changed.status_code == 200 and changed.json()["image"] == "images/bild.png"
    assert [f["path"] for f in changed.json()["files"] if f["kind"] == "image"] == [
        "images/bild.png", "images/foto-1.jpg",
    ]
    assert client.put("/api/v1/parts/IRLZ44N/image", json={"path": "datasheet.pdf"}).status_code == 400
    assert client.put("/api/v1/parts/GIBTSNICHT/image", json={"path": "x.jpg"}).status_code == 404


def test_cli_bauteilbild(run, lager_voll, teil):
    assert "hat noch kein Bild" in run("part", "image", "IRF540N").output
    put(teil, "images/foto-1.jpg", JPEG)
    put(teil, "images/foto-2.png", PNG)
    shown = run("part", "image", "irf540n")
    assert "Bauteilbild: images/foto-1.jpg" in shown.output and "weiteres Bild: images/foto-2.png" in shown.output
    assert json.loads(run("part", "show", "IRF540N", "--json").output)["bild"] == "images/foto-1.jpg"

    changed = json.loads(run("part", "image", "IRF540N", "images/foto-2.png", "--json").output)
    assert changed == {"teil": "IRF540N", "bild": "images/bild.png", "bilder": ["images/bild.png", "images/foto-1.jpg"]}
    # Der Index kennt das neue Bild gleich.
    conn = db.connect(lager_voll, create=False)
    try:
        assert search.get_part(conn, "IRF540N")["image"] == "images/bild.png"
    finally:
        conn.close()
    wrong = run("part", "image", "IRLZ44N", "datasheet.pdf")
    assert wrong.exit_code == 1 and "ist kein Bild" in wrong.output
    assert run("part", "image", "GIBTSNICHT").exit_code == 1


# ------------------------------------------------------------------ Bild aus einem Vorschlag


def test_foto_eines_vorschlags_wird_das_bauteilbild(client, lager_voll):
    draft = drafts.create_from_photos(lager_voll, [("a.jpg", JPEG), ("b.png", PNG)])
    assert drafts.process(lager_voll, draft.id)  # ohne KI: fertig, mit den Fotos
    ready = drafts.load(lager_voll, draft.id)
    assert ready.image == "images/foto-1.jpg" and ready.as_dict(lager_voll)["image"] == "images/foto-1.jpg"
    page = client.get(f"/vorschlag/{draft.id}").text
    assert "· wird das Bauteilbild</span>" in page
    assert f'<img src="/vorschlag/{draft.id}/datei/images/foto-1.jpg" alt="Bauteilbild"' in page

    saved = client.post(
        f"/vorschlag/{draft.id}", data={"bezeichnung": "NE555P", "kategorie": "mosfets", "menge": "0"},
        follow_redirects=False,
    )
    assert saved.status_code == 303
    assert client.get("/api/v1/parts/NE555P").json()["image"] == "images/foto-1.jpg"
    assert '<img src="/files/mosfets/NE555P/images/foto-1.jpg"' in client.get("/").text


def test_vorschlag_ohne_bild(lager_voll):
    draft = drafts.create(lager_voll, "ne555")
    assert drafts.process(lager_voll, draft.id)
    assert drafts.load(lager_voll, draft.id).image == ""


# ------------------------------------------------------------------ Bild aus dem Netz laden


class Antwort:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit):
        return self.data[:limit]


BILD_URL = "http://93.184.216.34/images/ne555.jpg"  # öffentliche Adresse als Zahl


def test_bild_laden_prueft_den_inhalt(monkeypatch):
    monkeypatch.setattr(websearch, "_open", lambda url, timeout, accept: Antwort(PNG))
    assert websearch.fetch_image(BILD_URL) == ("png", PNG)  # nach dem Inhalt, nicht nach dem Namen
    monkeypatch.setattr(websearch, "_open", lambda url, timeout, accept: Antwort(b"<html>kein Bild</html>"))
    with pytest.raises(websearch.WebError, match="kein Bild"):
        websearch.fetch_image(BILD_URL)
    big = JPEG + b"x" * websearch.MAX_IMAGE_BYTES
    monkeypatch.setattr(websearch, "_open", lambda url, timeout, accept: Antwort(big))
    with pytest.raises(websearch.WebError, match="größer als 5 MB"):
        websearch.fetch_image(BILD_URL)


@pytest.mark.parametrize("url", ["http://169.254.1.1/bild.jpg", "file:///c:/bild.jpg", "http://localhost/bild.jpg"])
def test_bild_laden_nur_von_oeffentlichen_adressen(url):
    with pytest.raises(websearch.WebError):
        websearch.fetch_image(url)
