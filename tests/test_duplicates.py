"""Tests für den Hinweis „gibt es schon im Lager“ (search.find_existing): Kern, Seiten, API, CLI,
dazu die Höhe des Notizen-Felds. Wunsch von Lukas vom 2026-12-23: Bauteile sollen sich nicht doppeln."""
import json

import pytest
import yaml
from typer.testing import CliRunner

from lager import cli, db, drafts, indexer, search
from lager.server import app as appmod


@pytest.fixture()
def conn(lager_voll):
    """Der Index des Test-Lagers: IRLZ44N (Alias IRLZ44NTR), IRF540N, 223-0.1W, IRF9540N."""
    indexer.rebuild(lager_voll, {})
    connection = db.connect(lager_voll, create=False)
    yield connection
    connection.close()


@pytest.fixture()
def run(lager_voll, monkeypatch):
    monkeypatch.setattr(cli, "_require_root", lambda: lager_voll)
    monkeypatch.setattr(cli, "load_config", lambda: {})
    indexer.rebuild(lager_voll, {})
    runner = CliRunner()
    return lambda *args: runner.invoke(cli.app, list(args))


def matches(found):
    return [(item["part"], item["match"]) for item in found]


# ------------------------------------------------------------------ Kern


@pytest.mark.parametrize("name", ["IRLZ44N", "irlz44n", "IRLZ 44N", "irlz-44n", "  IRLZ44N  "])
def test_gleiche_bezeichnung_trotz_schreibweise(conn, name):
    (found,) = search.find_existing(conn, [name])
    assert (found["part"], found["match"], found["location"]) == ("IRLZ44N", "part", "A-03-2")
    assert found["matched"] == " ".join(name.split())


def test_alias_zaehlt(conn):
    (found,) = search.find_existing(conn, ["irlz44ntr"])
    assert (found["part"], found["match"], found["matched"]) == ("IRLZ44N", "alias", "irlz44ntr")
    # Passt ein Bauteil als Bezeichnung und als Alias, zählt die Bezeichnung.
    assert matches(search.find_existing(conn, ["IRLZ44NTR", "IRLZ44N"])) == [("IRLZ44N", "part")]


def test_aehnliche_bezeichnung_nur_als_hinweis(conn):
    # IRF540 und IRF540N beginnen gleich; IRF9540N hat damit nichts zu tun.
    found = search.find_existing(conn, ["IRF540"], ["IRF540"])
    assert matches(found) == [("IRF540N", "similar")]
    assert search.duplicates(found) == []
    assert matches(search.find_existing(conn, ["IRF540NPBF"], ["IRF540NPBF"])) == [("IRF540N", "similar")]
    # Ohne `similar_to` gibt es keine ähnlichen, und kurze Namen gelten nie als ähnlich.
    assert search.find_existing(conn, ["IRF540"]) == []
    assert search.find_existing(conn, ["IRF"], ["IRF"]) == []


def test_nichts_gefunden(conn):
    assert search.find_existing(conn, ["NE555", "", "  ", "x"]) == []
    assert search.find_existing(conn, []) == []


def test_pruefung_fuer_ein_neues_bauteil(conn):
    # Die Eingabe eines Vorschlags zählt mit, auch ihr Wort, das wie eine Bestellnummer aussieht.
    assert matches(search.existing_for(conn, "", (), "irlz44n mosfet to220")) == [("IRLZ44N", "part")]
    # Ein Alias des neuen Bauteils, der die Bezeichnung eines vorhandenen ist, zählt genauso.
    assert matches(search.existing_for(conn, "Neuer MOSFET", ["irf540n"])) == [("IRF540N", "part")]
    assert search.existing_for(conn, "NE555") == []
    (item,) = search.existing_for(conn, "IRLZ44NTR")
    assert search.describe_existing(item) == "IRLZ44N (trägt den Alias „IRLZ44NTR“, Fach A-03-2, Menge 5)"


# ------------------------------------------------------------------ Von Hand anlegen


def test_hinweis_beim_tippen(client, lager_voll):
    page = client.get("/neu/vorhanden", params={"bezeichnung": "irlz 44n"}).text
    assert "Gibt es schon im Lager" in page and 'href="/p/IRLZ44N"' in page
    assert "gleiche Bezeichnung, Fach A-03-2, Menge 5" in page
    assert 'name="trotzdem"' in page

    page = client.get("/neu/vorhanden", params={"bezeichnung": "IRF540"}).text
    assert "Ähnlich im Lager" in page and 'href="/p/IRF540N"' in page
    assert 'name="trotzdem"' not in page  # nur ein Hinweis, kein Hindernis

    page = client.get("/neu/vorhanden", params={"bezeichnung": "Neu", "aliase": "x, IRLZ44NTR"}).text
    assert "trägt den Alias „IRLZ44NTR“" in page
    assert client.get("/neu/vorhanden", params={"bezeichnung": "NE555"}).text.strip() == ""
    assert client.get("/neu/vorhanden").text.strip() == ""


def test_anlegen_unter_einem_alias_braucht_das_haekchen(client, lager_voll):
    data = {"bezeichnung": "IRLZ44NTR", "kategorie": "mosfets", "name": "Mein Text"}
    blocked = client.post("/neu", data=data)
    assert blocked.status_code == 400
    assert "Das Bauteil gibt es schon im Lager: „IRLZ44N“" in blocked.text
    assert 'value="Mein Text"' in blocked.text  # das Formular bleibt ausgefüllt
    assert 'href="/p/IRLZ44N"' in blocked.text and 'name="trotzdem"' in blocked.text
    assert not (lager_voll / "mosfets" / "IRLZ44NTR").exists()

    created = client.post("/neu", data=dict(data, trotzdem="1"), follow_redirects=False)
    assert created.status_code == 303
    assert (lager_voll / "mosfets" / "IRLZ44NTR" / "part.yaml").is_file()


def test_aehnliches_bauteil_laesst_sich_anlegen(client, lager_voll):
    created = client.post("/neu", data={"bezeichnung": "IRF540", "kategorie": "mosfets"}, follow_redirects=False)
    assert created.status_code == 303
    assert (lager_voll / "mosfets" / "IRF540").is_dir()


# ------------------------------------------------------------------ Vorschläge


def test_vorschlag_zu_vorhandenem_bauteil(client, app, lager_voll):
    created = client.post("/neu/vorschlag", data={"eingabe": "irlz44n mosfet"}, follow_redirects=False)
    page = client.get(created.headers["location"]).text
    assert "Achtung: Zu „irlz44n mosfet“ gibt es schon ein Bauteil im Lager: „IRLZ44N“" in page
    assert 'gibt es schon: <a href="/p/IRLZ44N">IRLZ44N</a>' in page  # in der Liste der Vorschläge
    assert 'gibt es schon: <a href="/p/IRLZ44N">IRLZ44N</a>' in client.get("/neu/vorschlaege").text

    app.state.worker.run_once()
    draft = drafts.entries(lager_voll)[0]
    page = client.get(f"/vorschlag/{draft.id}").text
    assert "Gibt es schon im Lager" in page and "verwirf den Vorschlag" in page
    assert 'data-eingabe="irlz44n mosfet"' in page
    # Auch wenn die Bezeichnung im Formular geändert wird, zählt die Eingabe weiter.
    live = client.get("/neu/vorhanden", params={"bezeichnung": "Anders", "eingabe": "irlz44n mosfet"}).text
    assert 'href="/p/IRLZ44N"' in live and "verwirf den Vorschlag" in live


def test_vorschlag_zu_neuem_bauteil_ohne_hinweis(client, lager_voll):
    created = client.post("/neu/vorschlag", data={"eingabe": "NE555"}, follow_redirects=False)
    page = client.get(created.headers["location"]).text
    assert "Achtung" not in page and "gibt es schon:" not in page


def test_vorschlag_speichern_braucht_das_haekchen(client, lager_voll):
    draft = drafts.create(lager_voll, "irlz44ntr")
    assert drafts.process(lager_voll, draft.id)
    form = {"bezeichnung": "irlz44ntr", "kategorie": "mosfets", "menge": "0"}
    blocked = client.post(f"/vorschlag/{draft.id}", data=form)
    assert blocked.status_code == 400 and "Das Bauteil gibt es schon im Lager" in blocked.text
    assert drafts.load(lager_voll, draft.id).status == "ready"  # der Vorschlag bleibt
    saved = client.post(f"/vorschlag/{draft.id}", data=dict(form, trotzdem="1"), follow_redirects=False)
    assert saved.status_code == 303
    assert (lager_voll / "mosfets" / "irlz44ntr").is_dir()


# ------------------------------------------------------------------ API und CLI


def test_api_vorhanden(client, lager_voll):
    body = client.get("/api/v1/existing", params={"part": "irlz44n"}).json()
    assert body["anzahl"] == 1
    assert (body["treffer"][0]["part"], body["treffer"][0]["match"]) == ("IRLZ44N", "part")
    body = client.get("/api/v1/existing", params={"part": "Neu", "alias": ["a", "IRLZ44NTR"]}).json()
    assert [(t["part"], t["match"], t["matched"]) for t in body["treffer"]] == [("IRLZ44N", "alias", "IRLZ44NTR")]
    body = client.get("/api/v1/existing", params={"input": "irf540n to220"}).json()
    assert [t["part"] for t in body["treffer"]] == ["IRF540N"]
    assert client.get("/api/v1/existing", params={"part": "NE555"}).json() == {"anzahl": 0, "treffer": []}


def test_cli_legt_kein_doppeltes_bauteil_an(run, lager_voll):
    blocked = run("part", "new", "IRLZ44NTR", "-c", "mosfets")
    assert blocked.exit_code == 1
    assert "Das Bauteil gibt es schon im Lager: IRLZ44N (trägt den Alias „IRLZ44NTR“" in blocked.output
    assert not (lager_voll / "mosfets" / "IRLZ44NTR").exists()
    assert run("part", "new", "IRLZ44NTR", "-c", "mosfets", "--trotzdem").exit_code == 0

    similar = run("part", "new", "IRF540", "-c", "mosfets")
    assert similar.exit_code == 0
    assert "Hinweis: ähnlich im Lager: IRF540N" in similar.output
    as_json = run("part", "new", "IRF9540", "-c", "mosfets", "--json")
    assert "teil" in json.loads(as_json.output)  # im JSON-Modus kein Hinweis davor


def test_cli_vorschlag_zeigt_und_prueft(run, lager_voll):
    shown = run("draft", "new", "irlz44n mosfet")
    assert "Gibt es schon im Lager: IRLZ44N (gleiche Bezeichnung, Fach A-03-2, Menge 5)" in shown.output
    draft_id = drafts.entries(lager_voll)[0].id
    blocked = run("draft", "save", draft_id, "-c", "mosfets", "-p", "IRLZ44NTR")
    assert blocked.exit_code == 1 and "Nichts wurde angelegt" in blocked.output
    assert run("draft", "save", draft_id, "-c", "mosfets", "-p", "IRLZ44NTR", "--trotzdem").exit_code == 0


# ------------------------------------------------------------------ Notizen-Feld


@pytest.mark.parametrize(
    "text, rows",
    [
        ("", 6), (None, 6), ("kurz", 6),
        ("\n".join(f"Zeile {n}" for n in range(12)), 13),
        ("x" * 400, 11),  # eine lange Zeile bricht am Handy um
        ("\n".join("Zeile" for _ in range(80)), 30),  # nie höher als 30 Zeilen
    ],
)
def test_hoehe_des_notizen_felds(text, rows):
    assert appmod._notes_rows(text) == rows


def test_notizen_feld_waechst_mit_dem_inhalt(client, lager_voll):
    assert '<textarea id="notizen" name="notizen" rows="6">' in client.get("/neu").text
    draft = drafts.create(lager_voll, "NE555")
    assert drafts.process(lager_voll, draft.id)
    notes = "KI-Zusammenfassung, ohne Gewähr:\n" + "\n".join(f"Wert {n}" for n in range(14))
    path = draft.folder / drafts.DRAFT_FILE
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    doc["fields"]["notes"] = {"value": notes, "source": {"kind": "ai"}}
    path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    assert 'name="notizen" rows="16">' in client.get(f"/vorschlag/{draft.id}").text

    saved = client.post(
        f"/vorschlag/{draft.id}",
        data={"bezeichnung": "NE555", "kategorie": "mosfets", "menge": "0", "notizen": notes},
        follow_redirects=False,
    )
    assert saved.status_code == 303
    # Auf der Bauteilseite bleiben die Zeilen der Notizen erhalten.
    assert '<dd class="notes">KI-Zusammenfassung, ohne Gewähr:\nWert 0\n' in client.get("/p/NE555").text
    assert 'name="notizen" rows="16">' in client.get("/p/NE555/bearbeiten").text
