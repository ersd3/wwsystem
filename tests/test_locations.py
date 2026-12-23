"""Tests für die Suche nach Lagerfach: Kern, Startseite, Seite „Lagerfächer“, API, CLI.

Wunsch von Lukas vom 2026-12-23: sehen, was an einem bestimmten Platz liegt."""
import json

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from lager import cli, db, indexer, parts, search
from lager.server.app import create_app


@pytest.fixture()
def lager(lager_voll):
    """Das Test-Lager mit Fächern: IRLZ44N liegt schon in A-03-2, drei Bauteile haben keines."""
    parts.update_part(lager_voll, "IRF540N", {"location": "A-03-10"})
    parts.create_part(lager_voll, "mosfets", "BS170", {"location": "a-03-2", "name": "MOSFET klein"})
    parts.create_part(lager_voll, "mosfets", "BS250", {"location": "A-031"})
    parts.create_part(lager_voll, "widerstaende", "R-10K", {"location": "Kiste 2 / Fach 4"})
    parts.create_part(lager_voll, "widerstaende", "R-22K", {"location": "A-03"})
    indexer.rebuild(lager_voll, {})
    return lager_voll


@pytest.fixture()
def conn(lager):
    connection = db.connect(lager, create=False)
    yield connection
    connection.close()


@pytest.fixture()
def run(lager, monkeypatch):
    monkeypatch.setattr(cli, "_require_root", lambda: lager)
    monkeypatch.setattr(cli, "load_config", lambda: {})
    runner = CliRunner()
    return lambda *args: runner.invoke(cli.app, list(args))


def names(hits):
    return sorted(hit["part"] for hit in hits)


# ------------------------------------------------------------------ Kern


@pytest.mark.parametrize(
    "location, wanted, expected",
    [
        ("A-03-2", "A-03-2", True),
        ("A-03-2", "a-03-2", True),  # Groß/Klein egal
        ("A-03-2", "A-03", True),  # liegt darunter
        ("A-03-2", "A", True),
        ("A-03", "A-03", True),
        ("A-031", "A-03", False),  # ein anderes Fach, kein Unterfach
        ("A-03-10", "A-03-1", False),
        ("A-03", "A-03-2", False),  # das Fach darüber gehört nicht dazu
        ("Kiste 2 / Fach 4", "kiste  2", True),
        ("Kiste 2 / Fach 4", "Fach 4", False),  # nur von vorn
        ("", "A-03", False),
        ("A-03", "", False),
        ("", "-", True),  # ohne Fach
        ("A-03", "-", False),
    ],
)
def test_fach_und_alles_darunter(location, wanted, expected):
    assert search.location_matches(location, wanted) is expected


def test_suche_in_einem_fach(conn):
    assert names(search.search(conn, location="A-03-2")) == ["BS170", "IRLZ44N"]
    assert names(search.search(conn, location="A-03")) == ["BS170", "IRF540N", "IRLZ44N", "R-22K"]
    assert names(search.search(conn, location="kiste 2")) == ["R-10K"]
    assert search.search(conn, location="Z-99") == []
    # Mit Suchbegriff und Kategorie zusammen.
    assert names(search.search(conn, "mosfet", location="A-03")) == ["BS170", "IRF540N", "IRLZ44N"]
    assert names(search.search(conn, "", "widerstaende", location="A-03")) == ["R-22K"]
    # Ohne Fach: die drei Bauteile, die keines haben.
    assert names(search.search(conn, location="-")) == ["223-0.1W", "IRF9540N"]
    # Ohne Angabe (oder leer) ändert sich nichts.
    assert len(search.search(conn)) == len(search.search(conn, location="")) == 8


def test_liste_der_faecher(conn):
    found = search.list_locations(conn)
    assert found["ohne_fach"] == 2
    # Sortiert wie beschriftet: A-03-2 vor A-03-10; Groß/Klein zählt als ein Fach.
    assert [(f["location"], f["parts"]) for f in found["faecher"]] == [
        ("A-03", 1), ("A-03-2", 2), ("A-03-10", 1), ("A-031", 1), ("Kiste 2 / Fach 4", 1),
    ]
    assert found["faecher"][1]["names"] == ["BS170", "IRLZ44N"]
    assert [f["location"] for f in search.list_locations(conn, "kiste")["faecher"]] == ["Kiste 2 / Fach 4"]
    assert search.list_locations(conn, "gibtsnicht") == {"faecher": [], "ohne_fach": 2}
    assert len(search.list_locations(conn, names=1)["faecher"][1]["names"]) == 1


# ------------------------------------------------------------------ Seiten


def test_startseite_mit_fach(client, lager):
    page = client.get("/", params={"fach": "A-03"}).text
    assert "4 Bauteile in Fach „A-03“" in page
    assert 'href="/p/IRLZ44N"' in page and 'href="/p/R-22K"' in page
    assert 'href="/p/BS250"' not in page  # A-031 ist ein anderes Fach
    assert "Lagerfach: <strong>A-03</strong>" in page
    assert '<a href="/">Filter aufheben</a>' in page
    # Die Suche oben und die Kategorien bleiben im Fach.
    assert '<input type="hidden" name="fach" value="A-03">' in page
    assert 'href="/?kategorie=mosfets&amp;fach=A-03"' in page
    assert 'href="/?fach=A-03">Alle</a>' in page
    # Etiketten für genau diese Bauteile.
    assert 'href="/etiketten?teil=BS170&amp;teil=IRF540N&amp;teil=IRLZ44N&amp;teil=R-22K"' in page


def test_fach_mit_suche_und_kategorie(client, lager):
    page = client.get("/", params={"fach": "A-03", "q": "mosfet", "kategorie": "mosfets"}).text
    assert "3 Bauteile für „mosfet“ in Fach „A-03“" in page
    assert '<a href="/?kategorie=mosfets&amp;q=mosfet">Filter aufheben</a>' in page
    # Beim Tippen lädt static/app.js nur die Liste nach, mit demselben Fach.
    live = client.get("/suche", params={"fach": "A-03", "q": "bs"}).text
    assert 'href="/p/BS170"' in live and 'href="/p/BS250"' not in live and "<html" not in live


def test_leeres_fach_und_ohne_fach(client, lager):
    page = client.get("/", params={"fach": "Z-99"}).text
    assert "In Fach „Z-99“ liegt kein Bauteil." in page
    page = client.get("/", params={"fach": "A-03", "q": "gibtsnicht"}).text
    assert "Keine Treffer für „gibtsnicht“ in Fach „A-03“." in page
    page = client.get("/", params={"fach": "-"}).text
    assert "2 Bauteile ohne Lagerfach" in page and "Lagerfach: <strong>ohne</strong>" in page
    assert 'href="/p/IRF9540N"' in page and 'href="/p/IRLZ44N"' not in page


def test_startseite_ohne_fach_bleibt_wie_sie_war(client, lager):
    page = client.get("/").text
    assert "place-filter" not in page and 'name="fach"' not in page
    assert '<a class="chip chip-place" href="/faecher">Fächer</a>' in page
    assert 'href="/etiketten?"' in page


def test_seite_lagerfaecher(client, lager):
    page = client.get("/faecher").text
    assert "<h1>Lagerfächer</h1>" in page and "5 Fächer mit Bauteilen" in page
    assert 'href="/?fach=A-03-2"' in page and "BS170, IRLZ44N" in page and "2 Bauteile" in page
    assert 'href="/?fach=Kiste%202%20/%20Fach%204"' in page
    assert page.index("/?fach=A-03-2") < page.index("/?fach=A-03-10")
    assert '<a href="/?fach=-">2 Bauteile ohne Lagerfach</a>' in page
    assert 'action="/" method="get"' in page and 'name="fach"' in page  # „Fach öffnen“


def test_seite_lagerfaecher_im_leeren_lager(lager_voll, config_path):
    parts.update_part(lager_voll, "IRLZ44N", {"location": ""})
    client = TestClient(create_app(lager_voll, {"write_token": ""}, config_path), client=("127.0.0.1", 50000))
    page = client.get("/faecher").text
    assert "Noch hat kein Bauteil ein Lagerfach." in page
    assert "4 Bauteile ohne Lagerfach" in page


def test_bauteilseite_fuehrt_zum_fach(client, lager):
    page = client.get("/p/IRLZ44N").text
    assert '<a href="/?fach=A-03-2" title="Zeigen, was in diesem Fach liegt">A-03-2</a>' in page
    assert "/?fach=" not in client.get("/p/IRF9540N").text  # ohne Fach kein Link


def test_fach_wird_sicher_angezeigt(client, lager):
    parts.create_part(lager, "mosfets", "X1", {"location": '<b>"A"&B</b>'})
    indexer.rebuild(lager, {})
    page = client.get("/faecher").text
    assert "&lt;b&gt;&#34;A&#34;&amp;B&lt;/b&gt;" in page
    page = client.get("/", params={"fach": '<b>"A"'}).text
    assert '<strong>&lt;b&gt;&#34;A&#34;</strong>' in page and '<b>"A"' not in page


# ------------------------------------------------------------------ API und CLI


def test_api_fach(client, lager):
    body = client.get("/api/v1/parts", params={"location": "A-03-2"}).json()
    assert (body["fach"], body["anzahl"]) == ("A-03-2", 2)
    assert names(body["treffer"]) == ["BS170", "IRLZ44N"]
    assert client.get("/api/v1/parts", params={"location": "-"}).json()["anzahl"] == 2
    assert client.get("/api/v1/parts").json()["fach"] == ""

    listing = client.get("/api/v1/locations").json()
    assert (listing["anzahl"], listing["ohne_fach"]) == (5, 2)
    assert listing["faecher"][1] == {"location": "A-03-2", "parts": 2, "names": ["BS170", "IRLZ44N"]}
    assert client.get("/api/v1/locations", params={"q": "kiste"}).json()["anzahl"] == 1


def test_cli_fach(run, lager):
    listing = run("location", "list")
    assert listing.exit_code == 0, listing.output
    assert "A-03-2  (2)  BS170, IRLZ44N" in listing.output
    assert listing.output.index("A-03-2 ") < listing.output.index("A-03-10 ")
    assert "Ohne Lagerfach: 2  (ansehen: lager part search -l -)" in listing.output
    assert json.loads(run("location", "list", "--json").output)["anzahl"] == 5
    assert "Kein Lagerfach mit: gibtsnicht" in run("location", "list", "gibtsnicht").output

    hits = run("part", "search", "-l", "A-03")
    assert all(name in hits.output for name in ("BS170", "IRF540N", "IRLZ44N", "R-22K"))
    assert "BS250" not in hits.output
    data = json.loads(run("part", "search", "--location", "A-03-2", "--json").output)
    assert (data["fach"], data["anzahl"]) == ("A-03-2", 2)
    assert "Keine Treffer in Fach Z-99." in run("part", "search", "-l", "Z-99").output
    assert "Keine Treffer in Fach A-03 für: gibtsnicht" in run("part", "search", "gibtsnicht", "-l", "A-03").output
