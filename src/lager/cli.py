"""Lager-CLI — für Menschen und AI-Agenten.

Agentenvertrag: Jeder Befehl unterstützt --json und liefert dann ein
striktes JSON-Objekt. Fehler gehen mit Statuscode != 0 und deutscher
Meldung auf stderr.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

import typer

from . import __version__, categories as catmod
from . import assist as assistmod
from . import llm as llmmod
from . import lmstudio, websearch
from . import db as dbmod
from . import dialogs as dialogmod
from . import drafts as draftmod
from . import mouser as mousermod
from . import files as filesmod
from . import gemini as geminimod
from . import images as imagesmod
from . import indexer
from . import labels as labelmod
from . import parts as partmod
from . import root as rootmod
from . import search as searchmod
from . import trash as trashmod
from .config import (
    CONFIG_PATH,
    load_config,
    resolve_lager_root,
    save_config,
    set_lager_root,
    set_public_url,
)

app = typer.Typer(
    name="lager",
    help="Lager-CLI — Bauteile verwalten. Alle Befehle unterstützen --json.",
    no_args_is_help=True,
)
root_app = typer.Typer(help="Lager-Root verwalten (bewegbar).")
cat_app = typer.Typer(help="Kategorien verwalten (anlegbar, nichts hardcodiert).")
part_app = typer.Typer(help="Bauteile verwalten (part.yaml) und suchen.")
index_app = typer.Typer(help="Such-Index (SQLite) verwalten. Er wird aus den Ordnern aufgebaut.")
app.add_typer(root_app, name="root")
app.add_typer(cat_app, name="category")
app.add_typer(part_app, name="part")
loc_app = typer.Typer(help="Lagerfächer: was liegt wo.")
app.add_typer(loc_app, name="location")
qr_app = typer.Typer(help="QR-Codes für Etiketten: Adresse festlegen, Bilder erzeugen.")
app.add_typer(index_app, name="index")
app.add_typer(qr_app, name="qr")
trash_app = typer.Typer(help="Papierkorb des Lagers: Gelöschtes ansehen und zurückholen.")
app.add_typer(trash_app, name="trash")
draft_app = typer.Typer(
    help="Vorschläge für neue Bauteile („Automatisch ergänzen“): anlegen, prüfen, speichern."
)
app.add_typer(draft_app, name="draft")
ai_app = typer.Typer(help="KI und Websuche: Modell für alle wählen, Stand ansehen, SearXNG einstellen.")
app.add_typer(ai_app, name="ai")


def force_utf8_output() -> None:
    """Stellt stdout und stderr fest auf UTF-8.

    Bei umgeleiteter Ausgabe nimmt Python unter Windows sonst die lokale
    Codepage (z. B. Windows-1252). Umlaute kämen dann bei anderen Programmen
    kaputt an, und JSON muss laut Standard UTF-8 sein.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def main() -> None:
    """Einstiegspunkt für `lager` und `python -m lager`."""
    force_utf8_output()
    app()


def _print(data: dict, as_json: bool) -> None:
    if as_json:
        typer.echo(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    else:
        for k, v in data.items():
            typer.echo(f"{k}: {v}")


def _require_root() -> Path:
    """Aktiven Root liefern (config, sonst Auto-Erkennung), sonst Fehler."""
    cfg = load_config()
    explicit = resolve_lager_root(cfg)
    if explicit is not None and rootmod.check_root(explicit).valid:
        return explicit
    found, _ = rootmod.detect(cfg)
    if found is not None:
        return found.path
    typer.echo(
        "Fehler: Kein gültiger Lager-Root gefunden. "
        "Nutze `lager init <pfad>` oder `lager root set <pfad>`.",
        err=True,
    )
    raise typer.Exit(1)


def _fail(message: str) -> None:
    typer.echo(f"Fehler: {message}", err=True)
    raise typer.Exit(1)


def _existing(root: Path, designation: str, aliases=(), text: str = "") -> list[dict]:
    """Bauteile, die es dazu schon gibt (search.existing_for); ohne Index eine leere Liste.

    Ein fehlender Index wird hier nicht angelegt (die CLI legt ihn nur auf Wunsch an).
    """
    if not dbmod.db_path(root).exists():
        return []
    try:
        indexer.ensure_index(root, load_config())
        conn = dbmod.connect(root, create=False)
    except (dbmod.IndexDbError, sqlite3.Error, OSError):
        return []
    try:
        return searchmod.existing_for(conn, designation, aliases, text)
    finally:
        conn.close()


def _refuse_duplicate(
    root: Path, designation: str, aliases, anyway: bool, hints: bool = True, own: str = ""
) -> None:
    """Bricht ab, wenn es das Bauteil schon gibt (außer mit --trotzdem); Ähnliche nur als Hinweis.

    `own` ist das Bauteil, das gerade überarbeitet wird: Es zählt nicht als Doppel.
    """
    found = [item for item in _existing(root, designation, aliases) if item["part"].lower() != own.lower()]
    for item in found:
        if hints and item["match"] == "similar":
            typer.echo(f"Hinweis: ähnlich im Lager: {searchmod.describe_existing(item)}", err=True)
    known = searchmod.duplicates(found)
    if known and not anyway:
        listed = "; ".join(searchmod.describe_existing(item) for item in known)
        _fail(
            f"Das Bauteil gibt es schon im Lager: {listed}. Nichts wurde angelegt. "
            "Ist es ein anderes Bauteil: noch einmal mit --trotzdem."
        )


def _refresh_index(root: Path) -> None:
    """Hält einen vorhandenen Index nach einer Änderung über die CLI aktuell.

    Die Änderung an den Ordnern ist zu diesem Zeitpunkt schon erfolgt. Ein
    Fehler hier bricht den Befehl deshalb nicht ab, sondern gibt nur eine Warnung.
    """
    if not dbmod.db_path(root).exists():
        return
    try:
        indexer.rebuild(root, load_config())
    except (dbmod.IndexDbError, sqlite3.Error, OSError) as e:
        typer.echo(f"Warnung: Index nicht aktualisiert ({e}). Nachholen: lager index rebuild", err=True)


@app.command()
def version() -> None:
    """Zeigt die Version."""
    typer.echo(f"lager {__version__}")


@app.command()
def init(
    pfad: Path = typer.Argument(..., help="Zielordner für das Lager."),
    force: bool = typer.Option(
        False, "--force", help="Nicht leeren Zielordner ohne Prüfung übernehmen."
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Legt die Lager-Struktur an und setzt lager_root in config.yaml."""
    target = Path(pfad).expanduser().resolve()
    if target.exists() and any(target.iterdir()) and not force:
        typer.echo(
            f"Zielordner existiert und ist nicht leer: {target} (mit --force übernehmen)",
            err=True,
        )
        raise typer.Exit(1)
    rootmod.create_structure(target)
    set_lager_root(str(target))
    check = rootmod.check_root(target)
    _print(
        {
            "aktion": "init",
            "root": str(target),
            "config": str(CONFIG_PATH),
            "gueltig": check.valid,
            "grund": check.reason,
        },
        as_json,
    )


@app.command()
def status(as_json: bool = typer.Option(False, "--json")) -> None:
    """Zeigt Konfiguration, aktiven Root, Erkennung und Zählungen."""
    cfg = load_config()
    explicit = resolve_lager_root(cfg)
    found, checks = rootmod.detect(cfg)
    quelle = (
        "config"
        if found is not None and explicit is not None and found.path == explicit
        else "auto" if found is not None else "keine"
    )
    data: dict = {
        "config": str(CONFIG_PATH),
        "lager_root_config": str(explicit) if explicit else "",
        "lager_root_aktiv": str(found.path) if found else "",
        "quelle": quelle,
        "kandidaten": [
            {
                "pfad": str(c.path),
                "gueltig": c.valid,
                "grund": c.reason,
                "teile": c.parts,
                "kategorien": c.categories,
            }
            for c in checks
        ],
    }
    if found is not None:
        data["kategorien"] = len(catmod.load(found.path))
        data["teile"] = found.parts
    _print(data, as_json)
    if found is None and not as_json:
        typer.echo("Tipp: lager init <pfad>  oder  lager root set <pfad>")


# ---------------------------------------------------------------- root


@root_app.command("set")
def root_set(
    pfad: Path = typer.Argument(..., help="Neuer Lager-Root."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Setzt lager_root in config.yaml (relativ, wenn im Projektordner)."""
    target = Path(pfad).expanduser().resolve()
    check = rootmod.check_root(target)
    set_lager_root(str(target))
    _print(
        {"lager_root": str(target), "gueltig": check.valid, "grund": check.reason},
        as_json,
    )
    if not check.valid and not as_json:
        typer.echo("Warnung: Struktur nicht valid. Tipp: lager init <pfad>")


@root_app.command("unset")
def root_unset(as_json: bool = typer.Option(False, "--json")) -> None:
    """Entfernt lager_root aus config.yaml (Auto-Erkennung wird aktiv)."""
    cfg = load_config()
    cfg["lager_root"] = ""
    save_config(cfg)
    _print({"lager_root": ""}, as_json)


@root_app.command("detect")
def root_detect(as_json: bool = typer.Option(False, "--json")) -> None:
    """Zeigt alle Kandidaten und ob deren Struktur passt (Auto-Erkennung)."""
    found, checks = rootmod.detect()
    _print(
        {
            "erkannt": str(found.path) if found else "",
            "kandidaten": [
                {
                    "pfad": str(c.path),
                    "gueltig": c.valid,
                    "grund": c.reason,
                    "teile": c.parts,
                    "kategorien": c.categories,
                }
                for c in checks
            ],
        },
        as_json,
    )


# ------------------------------------------------------------- category


@cat_app.command("add")
def cat_add(
    kategorie: str = typer.Argument(
        ..., help="Kategorie-ID (wird normalisiert), z. B. mosfets"
    ),
    label: str = typer.Option("", "--label", help="Anzeigename, z. B. 'MOSFETs'"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Legt eine Kategorie an (Ordner + Eintrag in categories.yaml)."""
    root = _require_root()
    try:
        entry = catmod.add(root, kategorie, label)
    except ValueError as e:
        typer.echo(f"Fehler: {e}", err=True)
        raise typer.Exit(1)
    _refresh_index(root)
    _print({"kategorie": entry, "pfad": str(root / entry["id"])}, as_json)


@cat_app.command("list")
def cat_list(as_json: bool = typer.Option(False, "--json")) -> None:
    """Listet Kategorien mit Teil-Anzahl."""
    root = _require_root()
    cats = []
    for c in catmod.load(root):
        d = root / c["id"]
        cats.append(
            {
                "id": c["id"],
                "label": c.get("label", c["id"]),
                "teile": rootmod.count_parts(d) if d.is_dir() else 0,
                "unterkategorien": catmod.subcategories(root, c["id"]),
            }
        )
    _print({"kategorien": cats}, as_json)


@cat_app.command("remove")
def cat_remove(
    kategorie: str = typer.Argument(..., help="Kategorie-ID"),
    force: bool = typer.Option(
        False, "--force", help="Ordner auch dann löschen, wenn er nicht leer ist."
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Entfernt eine Kategorie (nur wenn der Ordner leer ist, sonst --force)."""
    root = _require_root()
    try:
        catmod.remove(root, kategorie, force=force)
    except (KeyError, ValueError) as e:
        typer.echo(f"Fehler: {e.args[0] if e.args else e}", err=True)
        raise typer.Exit(1)
    _refresh_index(root)
    _print({"entfernt": kategorie}, as_json)


# ----------------------------------------------------------------- part


@part_app.command("new")
def part_new(
    bezeichnung: str = typer.Argument(
        ..., help="Bauteil-Bezeichnung, z. B. IRLZ44N oder \"Arduino Mega 2560\""
    ),
    category: str = typer.Option(..., "--category", "-c", help="Kategorie-ID"),
    subcategory: str = typer.Option(
        "", "--subcategory", "-s",
        help="Unterkategorie (Ordner in der Kategorie), z. B. Shields; wird bei Bedarf angelegt",
    ),
    name: str = typer.Option("", "--name", "-n", help="Beschreibung"),
    manufacturer: str = typer.Option("", "--manufacturer", "-m", help="Hersteller"),
    quantity: int = typer.Option(0, "--quantity", "-q", help="Anfangsmenge"),
    location: str = typer.Option("", "--location", "-l", help="Lagerfach"),
    tags: str = typer.Option("", "--tags", help="Kommagetrennt, z. B. 'mosfet,55v'"),
    aliases: str = typer.Option("", "--aliases", help="Kommagetrennt"),
    anyway: bool = typer.Option(
        False, "--trotzdem", help="auch anlegen, wenn es das Bauteil unter einem Alias schon gibt"
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Legt ein neues Bauteil an (Ordner + part.yaml). Gibt es das Bauteil schon, wird nichts angelegt."""
    root = _require_root()
    _refuse_duplicate(
        root, bezeichnung, [a.strip() for a in aliases.split(",") if a.strip()], anyway, not as_json
    )
    data = {
        "name": name,
        "manufacturer": manufacturer,
        "quantity": quantity,
        "location": location,
        "tags": [t.strip() for t in tags.split(",") if t.strip()],
        "aliases": [a.strip() for a in aliases.split(",") if a.strip()],
    }
    try:
        pdir = partmod.create_part(root, category, bezeichnung, data, subcategory)
    except ValueError as e:
        typer.echo(f"Fehler: {e}", err=True)
        raise typer.Exit(1)
    _refresh_index(root)
    _print({"teil": str(pdir)}, as_json)


@part_app.command("show")
def part_show(
    bezeichnung: str = typer.Argument(
        ..., help="Bauteil-Bezeichnung (wird in allen Kategorien gesucht)."
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Zeigt part.yaml und vorhandene Dateien eines Bauteils."""
    root = _require_root()
    found = partmod.find_part(root, bezeichnung)
    if found is None:
        typer.echo(f"Fehler: Teil nicht gefunden: {bezeichnung}", err=True)
        raise typer.Exit(1)
    pdir, data = found
    files = [
        {
            "pfad": f.relative_to(pdir).as_posix(),
            "typ": f.suffix.lower().lstrip("."),
        }
        for f in sorted(pdir.rglob("*"))
        if f.is_file() and f.name != "part.yaml"
    ]
    image = imagesmod.main_image(f["pfad"] for f in files)
    _print({"ordner": str(pdir), "daten": data, "bild": image, "dateien": files}, as_json)


@part_app.command("image")
def part_image(
    bezeichnung: str = typer.Argument(..., help="Bauteil-Bezeichnung"),
    datei: str = typer.Argument(
        "", help="Bild im Bauteil-Ordner, z. B. images/foto-2.jpg; ohne Angabe wird nur angezeigt"
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Zeigt das Bauteilbild und die Bilder eines Bauteils oder legt ein Bild als Bauteilbild fest.

    Das Bauteilbild heißt images/bild.<Endung>; fehlt es, gilt das erste Bild in images/.
    """
    root = _require_root()
    found = partmod.find_part(root, bezeichnung)
    if found is None:
        _fail(f"Teil nicht gefunden: {bezeichnung}")
    pdir, _data = found
    if datei.strip():
        try:
            imagesmod.set_main_image(pdir, datei)
        except ValueError as e:
            _fail(str(e))
        _refresh_index(root)
    pictures = imagesmod.pictures_in(pdir)
    result = {"teil": pdir.name, "bild": pictures[0] if pictures else "", "bilder": pictures}
    if as_json:
        _print(result, True)
        return
    if not pictures:
        typer.echo(f"{pdir.name} hat noch kein Bild. Hinzufügen: lager part attach {pdir.name} <Bilddatei>")
        return
    typer.echo(f"Bauteilbild: {pictures[0]}")
    for other in pictures[1:]:
        typer.echo(f"  weiteres Bild: {other}")


@part_app.command("attach")
def part_attach(
    bezeichnung: str = typer.Argument(..., help="Bauteil-Bezeichnung, z. B. IRLZ44N"),
    dateien: List[Path] = typer.Argument(
        ..., help="Eine oder mehrere Dateien (Datenblatt, STEP, KiCad, Bild …)"
    ),
    move: bool = typer.Option(
        False, "--move", help="Dateien verschieben statt kopieren (Original wird gelöscht)."
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Nimmt Dateien in den Ordner eines Bauteils auf (PDF direkt, 3D/KiCad/Bilder in Unterordner)."""
    root = _require_root()
    pdir = partmod.find_part_dir(root, bezeichnung)
    if pdir is None:
        _fail(f"Teil nicht gefunden: {bezeichnung}")
    missing = [str(f) for f in dateien if not f.is_file()]
    if missing:
        _fail(f"Datei nicht gefunden: {', '.join(missing)}")
    cfg = load_config()
    added: list[str] = []
    try:
        for source in dateien:
            target = filesmod.add_file_from_path(pdir, source, cfg, move=move)
            added.append(target.relative_to(pdir).as_posix())
    except (ValueError, OSError) as e:
        if added:
            _refresh_index(root)
        _fail(f"{e} (bereits aufgenommen: {', '.join(added) or 'nichts'})")
    _refresh_index(root)
    _print({"teil": pdir.name, "ordner": str(pdir), "hinzugefuegt": added}, as_json)


def _open_with_default_app(path: Path) -> None:
    """Öffnet eine Datei oder einen Ordner mit dem Standardprogramm des Systems."""
    if sys.platform == "win32":
        os.startfile(str(path))
    elif sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=False)
    else:
        subprocess.run(["xdg-open", str(path)], check=False)


@part_app.command("open")
def part_open(
    bezeichnung: str = typer.Argument(..., help="Bauteil-Bezeichnung, z. B. IRLZ44N"),
    datei: str = typer.Option(
        "", "--file", "-f", help="Bestimmte Datei im Bauteil-Ordner, z. B. 3d/TO-220.step"
    ),
    folder: bool = typer.Option(False, "--folder", help="Den Bauteil-Ordner statt einer Datei öffnen."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Öffnet das Datenblatt eines Bauteils (oder eine andere Datei, oder den Ordner)."""
    root = _require_root()
    pdir = partmod.find_part_dir(root, bezeichnung)
    if pdir is None:
        _fail(f"Teil nicht gefunden: {bezeichnung}")
    if folder:
        target = pdir
    elif datei:
        target = (pdir / datei).resolve()
        if pdir.resolve() not in target.parents or not target.is_file():
            _fail(f"Datei nicht im Bauteil-Ordner gefunden: {datei}")
    else:
        found = indexer.scan_files(pdir, indexer.kind_by_ext_map(load_config()))
        sheets = [f for f in found if f.kind == indexer.DATASHEET_KIND]
        if not sheets:
            _fail(f"Kein Datenblatt im Ordner von {pdir.name}. Hinzufügen: lager part attach {pdir.name} <datei>")
        target = pdir / sheets[0].rel_path
    try:
        _open_with_default_app(target)
    except OSError as e:
        _fail(f"Konnte nicht geöffnet werden: {target} ({e})")
    _print({"teil": pdir.name, "geoeffnet": str(target)}, as_json)


@part_app.command("edit")
def part_edit(
    bezeichnung: str = typer.Argument(..., help="Bauteil-Bezeichnung, z. B. IRLZ44N"),
    name: Optional[str] = typer.Option(None, "--name", "-n", help="Beschreibung"),
    manufacturer: Optional[str] = typer.Option(None, "--manufacturer", "-m", help="Hersteller"),
    quantity: Optional[int] = typer.Option(None, "--quantity", "-q", help="Menge"),
    unit: Optional[str] = typer.Option(None, "--unit", help="Mengeneinheit, z. B. Stk"),
    location: Optional[str] = typer.Option(None, "--location", "-l", help="Lagerfach"),
    tags: Optional[str] = typer.Option(None, "--tags", help="Kommagetrennt; ersetzt die bisherigen"),
    aliases: Optional[str] = typer.Option(None, "--aliases", help="Kommagetrennt; ersetzt die bisherigen"),
    notes: Optional[str] = typer.Option(None, "--notes", help="Notizen"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Ändert Angaben eines Bauteils. Nur die genannten Felder werden gesetzt ("" leert ein Feld)."""
    root = _require_root()
    changes: dict = {}
    for key, value in (
        ("name", name), ("manufacturer", manufacturer), ("quantity", quantity),
        ("unit", unit), ("location", location), ("notes", notes),
    ):
        if value is not None:
            changes[key] = value
    if tags is not None:
        changes["tags"] = [t.strip() for t in tags.split(",")]
    if aliases is not None:
        changes["aliases"] = [a.strip() for a in aliases.split(",")]
    if not changes:
        _fail("Nichts zu ändern. Mindestens eine Option angeben, z. B. --name oder --location.")
    try:
        pdir = partmod.update_part(root, bezeichnung, changes)
    except ValueError as e:
        _fail(str(e))
    _refresh_index(root)
    _print({"teil": pdir.name, "ordner": str(pdir), "geaendert": sorted(changes)}, as_json)


@part_app.command("rename")
def part_rename(
    bezeichnung: str = typer.Argument(..., help="Bisherige Bezeichnung, z. B. ARDUINOMEGA"),
    neu: str = typer.Argument(..., help="Neue Bezeichnung, z. B. \"Arduino Mega 2560\""),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Benennt ein Bauteil um (Ordner und part.yaml). Die alte Bezeichnung bleibt als Alias."""
    root = _require_root()
    try:
        pdir = partmod.move_part(root, bezeichnung, new_id=neu)
    except ValueError as e:
        _fail(str(e))
    _refresh_index(root)
    _print({"teil": pdir.name, "ordner": str(pdir), "vorher": bezeichnung}, as_json)


@part_app.command("move")
def part_move(
    bezeichnung: str = typer.Argument(..., help="Bauteil-Bezeichnung, z. B. IRLZ44N"),
    category: Optional[str] = typer.Option(None, "--category", "-c", help="Neue Kategorie-ID"),
    subcategory: Optional[str] = typer.Option(
        None, "--subcategory", "-s",
        help="Unterkategorie (Ordner in der Kategorie); \"\" = direkt in die Kategorie",
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Verschiebt ein Bauteil in eine andere Kategorie oder Unterkategorie."""
    if category is None and subcategory is None:
        _fail("Nichts zu verschieben. --category und/oder --subcategory angeben.")
    root = _require_root()
    try:
        pdir = partmod.move_part(root, bezeichnung, category=category, subcategory=subcategory)
    except ValueError as e:
        _fail(str(e))
    _refresh_index(root)
    cat_id, sub = partmod.location_of(root, pdir)
    _print(
        {"teil": pdir.name, "ordner": str(pdir), "kategorie": cat_id, "unterkategorie": sub},
        as_json,
    )


@part_app.command("remove")
def part_remove(
    bezeichnung: str = typer.Argument(..., help="Bauteil-Bezeichnung, z. B. IRLZ44N"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Löscht ein Bauteil: Sein Ordner wandert in den Papierkorb des Lagers (_papierkorb)."""
    root = _require_root()
    pdir = partmod.find_part_dir(root, bezeichnung)
    if pdir is None:
        _fail(f"Teil nicht gefunden: {bezeichnung}")
    try:
        trashed = partmod.delete_part(root, pdir.name)
    except ValueError as e:
        _fail(str(e))
    _refresh_index(root)
    _print({"geloescht": pdir.name, "papierkorb": str(trashed)}, as_json)


@part_app.command("detach")
def part_detach(
    bezeichnung: str = typer.Argument(..., help="Bauteil-Bezeichnung, z. B. IRLZ44N"),
    dateien: List[str] = typer.Argument(
        ..., help="Dateien im Bauteil-Ordner, z. B. datasheet.pdf oder kicad/TO-220.kicad_mod"
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Löscht Dateien eines Bauteils: Sie wandern in den Papierkorb des Lagers (_papierkorb)."""
    root = _require_root()
    pdir = partmod.find_part_dir(root, bezeichnung)
    if pdir is None:
        _fail(f"Teil nicht gefunden: {bezeichnung}")
    removed: list[str] = []
    try:
        for name in dateien:
            filesmod.remove_file(root, pdir, name)
            removed.append(name)
    except ValueError as e:
        if removed:
            _refresh_index(root)
        _fail(f"{e} (bereits gelöscht: {', '.join(removed) or 'nichts'})")
    _refresh_index(root)
    _print(
        {"teil": pdir.name, "geloescht": removed, "papierkorb": str(trashmod.trash_dir(root))},
        as_json,
    )


@loc_app.command("list")
def location_list(
    begriff: str = typer.Argument("", help="Nur Fächer, in deren Namen dieser Text vorkommt"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Listet die Lagerfächer mit ihren Bauteilen. Ein Fach ansehen: lager part search -l <Fach>."""
    root = _require_root()
    try:
        indexer.ensure_index(root, load_config())
        conn = dbmod.connect(root, create=False)
    except dbmod.IndexDbError as e:
        _fail(str(e))
    try:
        found = searchmod.list_locations(conn, begriff)
    finally:
        conn.close()
    if as_json:
        _print({"anzahl": len(found["faecher"]), **found}, True)
        return
    if not found["faecher"]:
        typer.echo(f"Kein Lagerfach mit: {begriff}" if begriff else "Noch hat kein Bauteil ein Lagerfach.")
    for item in found["faecher"]:
        more = item["parts"] - len(item["names"])
        names = ", ".join(item["names"]) + (f" und {more} weitere" if more else "")
        typer.echo(f"{item['location']}  ({item['parts']})  {names}")
    if found["ohne_fach"] and not begriff:
        typer.echo(f"Ohne Lagerfach: {found['ohne_fach']}  (ansehen: lager part search -l -)")


@part_app.command("search")
def part_search(
    begriff: str = typer.Argument(
        "", help="Suchbegriffe (alle müssen vorkommen). Leer = alle Bauteile."
    ),
    category: str = typer.Option("", "--category", "-c", help="Nur in dieser Kategorie-ID"),
    location: str = typer.Option(
        "", "--location", "-l",
        help='Nur in diesem Lagerfach und darunter (A-03 findet auch A-03-2); "-" = ohne Fach',
    ),
    limit: int = typer.Option(50, "--limit", help="Höchstzahl der Treffer"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Sucht Bauteile im Index (Bezeichnung, Name, Hersteller, Aliase, Tags, Kategorie, Dateinamen).

    Mit --location: was in einem Lagerfach liegt (siehe auch `lager location list`).
    """
    root = _require_root()
    try:
        indexer.ensure_index(root, load_config())
        conn = dbmod.connect(root, create=False)
    except dbmod.IndexDbError as e:
        _fail(str(e))
    try:
        hits = searchmod.search(conn, begriff, category or None, limit, location or None)
    finally:
        conn.close()

    if as_json:
        _print(
            {
                "suche": begriff, "kategorie": category, "fach": location,
                "anzahl": len(hits), "treffer": hits,
            },
            True,
        )
        return
    if not hits:
        if location:
            where = "ohne Lagerfach" if location.strip() == searchmod.NO_LOCATION else f"in Fach {location}"
            typer.echo(f"Keine Treffer {where}" + (f" für: {begriff}" if begriff else "."))
        else:
            typer.echo(f"Keine Treffer für: {begriff}" if begriff else "Keine Bauteile im Index.")
        return
    for hit in hits:
        typer.echo(f"{hit['part']}  ·  {hit['category_label']}  ·  {hit['name']}")
        sheets = [f["path"] for f in hit["files"] if f["kind"] == "datasheet"]
        if sheets:
            typer.echo(f"    Datenblatt: {', '.join(sheets)}")
        typer.echo(f"    Ordner: {root / hit['path']}")


# ---------------------------------------------------------------- index


@index_app.command("rebuild")
def index_rebuild(as_json: bool = typer.Option(False, "--json")) -> None:
    """Baut den Such-Index aus der Ordnerstruktur neu auf (beliebig oft ausführbar)."""
    root = _require_root()
    try:
        result = indexer.rebuild(root, load_config())
    except dbmod.IndexDbError as e:
        _fail(str(e))
    if as_json:
        _print(result, True)
        return
    typer.echo(
        f"Index aufgebaut: {result['teile']} Bauteile, {result['kategorien']} Kategorien, "
        f"{result['dateien']} Dateien ({result['dauer_ms']} ms)"
    )
    typer.echo(f"Datei: {result['db']}")
    for warning in result["warnungen"]:
        typer.echo(f"Warnung: {warning['pfad']}: {warning['grund']}")


@index_app.command("status")
def index_status(as_json: bool = typer.Option(False, "--json")) -> None:
    """Zeigt, ob es einen Index gibt, wann er aufgebaut wurde und was er enthält."""
    root = _require_root()
    try:
        result = indexer.status(root)
    except dbmod.IndexDbError as e:
        _fail(str(e))
    _print(result, as_json)
    if not result["vorhanden"] and not as_json:
        typer.echo("Tipp: lager index rebuild")


# ------------------------------------------------------------------- qr


def _saved_public_url(cfg: dict) -> str:
    return str((cfg.get("server") or {}).get("public_url") or "").strip()


@qr_app.command("url")
def qr_url(
    adresse: Optional[str] = typer.Argument(
        None, help="Neue Adresse, z. B. http://lager.fritz.box:8080. Ohne Angabe: nur anzeigen."
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Zeigt oder speichert die Adresse, die in den QR-Codes steht (server.public_url)."""
    cfg = load_config()
    if adresse is not None:
        try:
            url = labelmod.normalize_base_url(adresse)
        except ValueError as e:
            _fail(str(e))
        set_public_url(url)
        _print(
            {"adresse": url, "gespeichert": True, "hinweise": labelmod.check_base_url(url)}, as_json
        )
        return
    saved = _saved_public_url(cfg)
    result = {
        "adresse": saved,
        "gespeichert": bool(saved),
        "vorschlag": labelmod.suggest_base_url(int(cfg["server"]["port"])),
        "hinweise": labelmod.check_base_url(saved) if saved else [],
    }
    _print(result, as_json)
    if not saved and not as_json:
        typer.echo("Tipp: lager qr url <adresse> speichert die Adresse für alle QR-Codes.")


@qr_app.command("make")
def qr_make(
    teile: List[str] = typer.Argument(..., help="Eine oder mehrere Bauteil-Bezeichnungen"),
    fmt: str = typer.Option("svg", "--format", "-f", help="Bildformat: svg oder png"),
    out: Path = typer.Option(Path("."), "--out", "-o", help="Zielordner für die Bilder"),
    url: Optional[str] = typer.Option(
        None, "--url", help="Adresse für diesen Aufruf statt der gespeicherten"
    ),
    scale: int = typer.Option(10, "--scale", help="Bildpunkte je QR-Punkt (nur png), 1 bis 50"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Schreibt je Bauteil ein QR-Bild (<BEZEICHNUNG>.svg oder .png) mit der Adresse seiner Seite.

    Ganze Etiketten-Seiten zum Drucken gibt es im Web unter /etiketten.
    """
    root = _require_root()
    cfg = load_config()
    try:
        base = labelmod.normalize_base_url(url if url is not None else _saved_public_url(cfg))
    except ValueError as e:
        _fail(f"{e} Speichern mit: lager qr url <adresse>, oder --url angeben.")
    fmt = fmt.strip().lower()
    folders = []
    for name in teile:
        pdir = partmod.find_part_dir(root, name)
        if pdir is None:
            _fail(f"Teil nicht gefunden: {name}")
        folders.append(pdir)
    codes = []
    try:
        out.mkdir(parents=True, exist_ok=True)
        for pdir in folders:
            link = labelmod.part_url(base, pdir.name)
            target = out / f"{pdir.name}.{fmt}"
            target.write_bytes(labelmod.qr_image(link, fmt, scale))
            codes.append({"part": pdir.name, "url": link, "datei": str(target)})
    except (ValueError, OSError) as e:
        _fail(str(e))
    _print({"adresse": base, "codes": codes}, as_json)


# ---------------------------------------------------------------- trash


@trash_app.command("list")
def trash_list(as_json: bool = typer.Option(False, "--json")) -> None:
    """Zeigt, was im Papierkorb des Lagers liegt, das Neueste zuerst."""
    root = _require_root()
    found = trashmod.entries(root)
    folder = trashmod.trash_dir(root)
    if as_json:
        _print(
            {
                "papierkorb": str(folder),
                "anzahl": len(found),
                "eintraege": [entry.as_dict(root) for entry in found],
            },
            True,
        )
        return
    if not found:
        typer.echo("Der Papierkorb ist leer.")
        return
    typer.echo(f"Papierkorb: {folder}")
    for entry in found:
        what = {"part": "Bauteil", "draft": "Vorschlag"}.get(entry.kind, f"Datei von {entry.part}")
        typer.echo(
            f"{entry.id}  {entry.name}  ({what}, gelöscht am "
            f"{trashmod.local_time(entry.deleted_at)})"
        )
        typer.echo(f"    alter Platz: {entry.path}")
        problem = trashmod.restore_problem(root, entry)
        if problem:
            typer.echo(f"    lässt sich nicht zurückholen: {problem}")
    typer.echo("Zurückholen: lager trash restore <ID>")


@trash_app.command("restore")
def trash_restore(
    eintrag: str = typer.Argument(..., help="ID aus `lager trash list`, z. B. 20261126T205502Z"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Holt einen Eintrag aus dem Papierkorb an seinen alten Platz im Lager zurück."""
    root = _require_root()
    try:
        described = trashmod.find_entry(root, eintrag).as_dict(root)
        target = trashmod.restore(root, eintrag)
    except ValueError as e:
        _fail(str(e))
    _refresh_index(root)
    _print({"wiederhergestellt": str(target), "eintrag": described}, as_json)


@trash_app.command("open")
def trash_open(as_json: bool = typer.Option(False, "--json")) -> None:
    """Öffnet den Ordner des Papierkorbs im Explorer."""
    root = _require_root()
    folder = trashmod.trash_dir(root)
    if not folder.is_dir():
        _fail("Der Papierkorb ist leer; es gibt noch keinen Ordner dafür.")
    try:
        dialogmod.reveal(folder)
    except dialogmod.DialogUnavailable as e:
        _fail(str(e))
    _print({"geoeffnet": str(folder)}, as_json)


# ---------------------------------------------------------------- draft

# Anzeigenamen der Felder eines Vorschlags (wie auf der Seite „Vorschlag prüfen“).
DRAFT_LABELS = {
    "part": "Bezeichnung",
    "category": "Kategorie",
    "subcategory": "Unterkategorie",
    "name": "Beschreibung",
    "manufacturer": "Hersteller",
    "aliases": "Aliase",
    "tags": "Tags",
    "notes": "Notizen",
}


def _load_draft(root: Path, draft_id: str) -> draftmod.Draft:
    try:
        return draftmod.load(root, draft_id)
    except ValueError as e:
        _fail(str(e))


def _echo_draft(draft: draftmod.Draft) -> None:
    """Ein Vorschlag als Text: jeder Wert mit seiner Herkunft, leere Werte ausgelassen."""
    typer.echo(
        f"Vorschlag {draft.id} (Eingabe: „{draft.title}“, erstellt am "
        f"{trashmod.local_time(draft.created)})"
    )
    typer.echo(f"  Stand: {draftmod.STATUS_LABELS[draft.status]}")
    if draft.target:
        typer.echo(f"  Überarbeitung von: {draft.target}")
    if draft.location:
        typer.echo(f"  Lagerfach: {draft.location}  [von dir mitgegeben]")
    if draft.error:
        typer.echo(f"  Fehler: {draft.error}")
    for name in draftmod.FIELDS:
        value = draft.value(name)
        shown = ", ".join(value) if isinstance(value, list) else value
        if not shown:
            continue
        source = draftmod.describe_source(draft.source(name))
        origin = f"  [{source['text']}{', ' + source['url'] if source['url'] else ''}]" if source else ""
        typer.echo(f"  {DRAFT_LABELS[name]}: {shown}{origin}")
        if source.get("quote"):
            typer.echo(f"      Beleg: „{source['quote']}“")
    for item in draft.files:
        source = draftmod.describe_source(item.source)
        origin = f"  [{source['text']}]" if source else ""
        typer.echo(f"  Datei: {item.path} ({item.size} B){origin}")
    for item in _existing(draft.folder.parent.parent, draft.value("part"), draft.value("aliases"), draft.input):
        if item["part"].lower() == draft.target.lower():
            continue  # das Bauteil, das überarbeitet wird, ist kein Doppel
        label = "Ähnlich im Lager" if item["match"] == "similar" else "Gibt es schon im Lager"
        typer.echo(f"  {label}: {searchmod.describe_existing(item)}")
    ph = draft.photo
    if ph is not None:
        typer.echo(f"  Fotos: {', '.join(ph['files'])}")
        if ph["note"]:
            typer.echo(f"    {ph['note']}")
        if ph["read"]:
            typer.echo(f"    Von der KI gelesen (ohne Beleg): {' | '.join(ph['read'])}")
        if ph["term"]:
            typer.echo(f"    Suchbegriff daraus: {ph['term']}")
    ms = draft.mouser
    if ms is not None and (ms["candidates"] or ms["note"]):
        states = {
            "exact": "genau ein Teil mit dieser Bestellnummer, übernommen",
            "chosen": "Treffer gewählt, übernommen",
            "choice": f"Auswahlliste; übernehmen mit: lager draft pick {draft.id} <Nummer>",
        }
        typer.echo(f"  Mouser: {states.get(ms['match'], ms['note'])}")
        for c in ms["candidates"]:
            mark = "*" if ms["match"] in ("exact", "chosen") and c["mouser_number"] == ms["selected"] else " "
            typer.echo(
                f"   {mark} {c['mouser_number'] or c['number']}  {c['number']}, {c['manufacturer']}: "
                f"{c['description']}"
            )
    ai = draft.ai
    if ai is None:
        return
    typer.echo("  Hinweise der KI (ohne Beleg, nicht in den Feldern):")
    if ai["note"]:
        typer.echo(f"    {ai['note']}")
        return
    rows = [
        ("Suchbegriffe", ", ".join(ai["search_terms"])),
        ("Einordnung", assistmod.KIND_LABELS.get(ai["kind"], "")),
        ("Chips darauf", ", ".join(ai["main_chips"])),
        ("Beschreibung", ai["description"]),
        ("Hersteller", ai["manufacturer"]),
        ("Gehäuse", ai["package"]),
        ("Sicherheit der KI", assistmod.CONFIDENCE_LABELS.get(ai["confidence"], "")),
    ]
    for label, value in rows:
        if value:
            typer.echo(f"    {label}: {value}")
    typer.echo(f"    ({ai['model']}, {ai['seconds']} s)")


@draft_app.command("new")
def draft_new(
    eingabe: str = typer.Argument(
        "", help='Name, Bestellnummer oder Suchbegriff, z. B. "irlz44 mosfet to220"'
    ),
    fotos: List[Path] = typer.Option(
        [], "--foto", help="Foto des Bauteils oder seines Etiketts statt einer Eingabe (mehrfach möglich)"
    ),
    location: str = typer.Option(
        "", "--location", "-l", help="Lagerfach gleich mitgeben; `lager draft save` übernimmt es"
    ),
    target: str = typer.Option(
        "", "--teil", help="vorhandenes Bauteil neu ergänzen lassen; die Eingabe ist dann der Suchbegriff"
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Legt einen Vorschlag an und bereitet ihn gleich vor. Gespeichert wird erst mit `lager draft save`.

    Statt einer Eingabe gehen Fotos (--foto): Die KI liest daraus den Suchbegriff. Mit --teil
    entsteht ein Vorschlag für ein vorhandenes Bauteil; `lager draft save` aktualisiert es dann.
    Anders als auf der Seite (dort im Hintergrund) wartet die CLI, bis er fertig ist.
    """
    root = _require_root()
    if fotos and eingabe.strip():
        _fail("Bitte entweder eine Eingabe oder Fotos angeben, nicht beides.")
    if target and fotos:
        _fail("--teil und --foto gehen nicht zusammen.")
    try:
        if target:
            draft = draftmod.create_for_part(root, target, eingabe)
        elif fotos:
            try:
                photos = [(path.name, path.read_bytes()) for path in fotos]
            except OSError as e:
                _fail(f"Das Foto lässt sich nicht lesen: {e}")
            draft = draftmod.create_from_photos(root, photos, location)
        else:
            draft = draftmod.create(root, eingabe, location)
        draftmod.process(root, draft.id, load_config())  # False: ein laufender Server war schneller
        draft = draftmod.load(root, draft.id)
    except ValueError as e:
        _fail(str(e))
    if as_json:
        _print(draft.as_dict(root), True)
        return
    _echo_draft(draft)
    if draft.target:
        typer.echo(f"Prüfen und übernehmen: lager draft save {draft.id}")
    else:
        typer.echo(f"Prüfen und speichern: lager draft save {draft.id} --category <Kategorie-ID>")


@draft_app.command("list")
def draft_list(as_json: bool = typer.Option(False, "--json")) -> None:
    """Zeigt die offenen Vorschläge, den neuesten zuerst."""
    root = _require_root()
    found = draftmod.entries(root)
    if as_json:
        _print(
            {
                "ordner": str(draftmod.drafts_dir(root)),
                "anzahl": len(found),
                "eintraege": [draft.as_dict(root) for draft in found],
            },
            True,
        )
        return
    if not found:
        typer.echo("Keine offenen Vorschläge.")
        return
    for draft in found:
        typer.echo(
            f"{draft.id}  {draft.title}  ({draftmod.STATUS_LABELS[draft.status]}, "
            f"erstellt am {trashmod.local_time(draft.created)})"
        )
    typer.echo("Ansehen: lager draft show <ID>")


@draft_app.command("show")
def draft_show(
    entwurf: str = typer.Argument(..., help="ID aus `lager draft list`, z. B. 20261127T091500Z"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Zeigt einen Vorschlag: jeden Wert mit seiner Herkunft."""
    root = _require_root()
    draft = _load_draft(root, entwurf)
    if as_json:
        _print(draft.as_dict(root), True)
    else:
        _echo_draft(draft)


@draft_app.command("prepare")
def draft_prepare(
    entwurf: str = typer.Argument(..., help="ID aus `lager draft list`"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Bereitet einen Vorschlag (noch einmal) vor, z. B. nachdem LM Studio gestartet wurde."""
    root = _require_root()
    try:
        draftmod.requeue(root, entwurf)
        draftmod.process(root, entwurf, load_config())
        draft = draftmod.load(root, entwurf)
    except ValueError as e:
        _fail(str(e))
    if as_json:
        _print(draft.as_dict(root), True)
    else:
        _echo_draft(draft)


@draft_app.command("save")
def draft_save(
    entwurf: str = typer.Argument(..., help="ID aus `lager draft list`"),
    category: str = typer.Option("", "--category", "-c", help="Kategorie-ID; ohne Angabe die vorgeschlagene"),
    subcategory: Optional[str] = typer.Option(None, "--subcategory", "-s", help="Unterkategorie"),
    part: Optional[str] = typer.Option(None, "--part", "-p", help="Bezeichnung; ohne Angabe die vorgeschlagene"),
    name: Optional[str] = typer.Option(None, "--name", "-n", help="Beschreibung"),
    manufacturer: Optional[str] = typer.Option(None, "--manufacturer", "-m", help="Hersteller"),
    quantity: Optional[int] = typer.Option(
        None, "--quantity", "-q", help="Menge; ohne Angabe 0 (bei einer Überarbeitung: bleibt)"
    ),
    location: Optional[str] = typer.Option(
        None, "--location", "-l", help="Lagerfach; ohne Angabe das beim Erstellen mitgegebene"
    ),
    tags: Optional[str] = typer.Option(None, "--tags", help="Kommagetrennt"),
    aliases: Optional[str] = typer.Option(None, "--aliases", help="Kommagetrennt"),
    notes: Optional[str] = typer.Option(None, "--notes", help="Notizen"),
    anyway: bool = typer.Option(
        False, "--trotzdem", help="auch anlegen, wenn es das Bauteil unter einem Alias schon gibt"
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Legt aus einem Vorschlag das Bauteil an. Nicht angegebene Werte kommen aus dem Vorschlag.

    Gehört der Vorschlag zu einem vorhandenen Bauteil (`lager draft new --teil`), wird dieses
    aktualisiert: Was weder angegeben noch vorgeschlagen ist, bleibt, wie es ist.
    """
    root = _require_root()
    draft = _load_draft(root, entwurf)
    if draft.target:
        _save_revision(
            root, draft, category, subcategory, part, name, manufacturer, quantity, location,
            tags, aliases, notes, anyway, as_json,
        )
        return

    def chosen(value: Optional[str], field: str):
        return draft.value(field) if value is None else value

    def chosen_list(value: Optional[str], field: str) -> list:
        if value is None:
            return draft.value(field)
        return [item.strip() for item in value.split(",") if item.strip()]

    category = category or draft.value("category")
    if not category:
        _fail("Bitte eine Kategorie angeben: --category <Kategorie-ID> (siehe lager category list).")
    data = {
        "name": chosen(name, "name"),
        "manufacturer": chosen(manufacturer, "manufacturer"),
        "quantity": quantity or 0,
        "location": draft.location if location is None else location,
        "tags": chosen_list(tags, "tags"),
        "aliases": chosen_list(aliases, "aliases"),
        "notes": chosen(notes, "notes"),
    }
    _refuse_duplicate(root, chosen(part, "part"), data["aliases"], anyway, not as_json)
    try:
        part_dir, errors = draftmod.save(
            root, entwurf, category, chosen(part, "part"), data,
            chosen(subcategory, "subcategory"), load_config(),
        )
    except ValueError as e:
        _fail(str(e))
    _refresh_index(root)
    for error in errors:
        typer.echo(f"Warnung: nicht übernommen: {error}", err=True)
    _print({"teil": str(part_dir), "fehler": errors}, as_json)


def _save_revision(
    root: Path, draft, category, subcategory, part, name, manufacturer, quantity, location,
    tags, aliases, notes, anyway: bool, as_json: bool,
) -> None:
    """`lager draft save` für einen Vorschlag zu einem vorhandenen Bauteil (drafts.revise)."""
    found = partmod.find_part(root, draft.target)
    if found is None:
        _fail(f"Das Bauteil „{draft.target}“ gibt es nicht mehr. Der Vorschlag lässt sich nur noch verwerfen.")
    _pdir, current = found

    def split(value: str) -> list:
        return [item.strip() for item in value.split(",") if item.strip()]

    def merged(given: Optional[str], field: str) -> list:
        if given is not None:
            return split(given)
        both = [str(item) for item in current.get(field) or []] + list(draft.value(field))
        return list({item.lower(): item for item in both}.values())

    data = {"aliases": merged(aliases, "aliases"), "tags": merged(tags, "tags")}
    for key, given in (("name", name), ("manufacturer", manufacturer), ("notes", notes)):
        value = draft.value(key) if given is None else given
        own_notes = key == "notes" and given is None and current.get("notes") and not str(
            current["notes"]
        ).startswith(assistmod.NOTES_HEADER)
        if value and not own_notes:  # eigene Notizen bleiben; leere Vorschläge ändern nichts
            data[key] = value
    if quantity is not None:
        data["quantity"] = quantity
    if location is not None:
        data["location"] = location
    new_id = part if part is not None else (draft.value("part") or draft.target)
    _refuse_duplicate(root, new_id, data["aliases"], anyway, not as_json, own=draft.target)
    try:
        part_dir, errors = draftmod.revise(
            root, draft.id, data, new_id, category or None, subcategory, load_config()
        )
    except ValueError as e:
        _fail(str(e))
    _refresh_index(root)
    for error in errors:
        typer.echo(f"Warnung: nicht übernommen: {error}", err=True)
    _print({"teil": str(part_dir), "aktualisiert": True, "fehler": errors}, as_json)


@draft_app.command("retry")
def draft_retry(
    entwurf: str = typer.Argument(..., help="ID aus `lager draft list`"),
    eingabe: str = typer.Argument(
        "", help="der berichtigte Suchbegriff; ohne Angabe von vorn (Fotos werden neu gelesen)"
    ),
    without_mouser: bool = typer.Option(
        False, "--ohne-mouser", help="Mouser überspringen: Recherche und KI füllen alle Felder"
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Fängt einen Vorschlag von vorn an, wahlweise mit anderem Suchbegriff oder ohne Mouser:
    neuer Vorschlag (Fotos und Lagerfach kommen mit), der alte in den Papierkorb."""
    root = _require_root()
    try:
        skip = [mousermod.SKIP_KEY] if without_mouser else []
        if eingabe.strip():
            draft = draftmod.retry_with(root, entwurf, eingabe, skip)
        else:
            draft = draftmod.restart(root, entwurf, skip)
        draftmod.process(root, draft.id, load_config())
        draft = draftmod.load(root, draft.id)
    except ValueError as e:
        _fail(str(e))
    if as_json:
        _print(draft.as_dict(root), True)
    else:
        _echo_draft(draft)


@draft_app.command("pick")
def draft_pick(
    entwurf: str = typer.Argument(..., help="ID aus `lager draft list`"),
    nummer: str = typer.Argument(..., help="Mouser-Nummer aus `lager draft show`, z. B. 942-IRLZ44NPBF"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Übernimmt einen Treffer aus der Auswahlliste von Mouser in den Vorschlag (speichert nichts)."""
    root = _require_root()
    try:
        draft = draftmod.choose_candidate(root, entwurf, nummer)
    except ValueError as e:
        _fail(str(e))
    if as_json:
        _print(draft.as_dict(root), True)
    else:
        _echo_draft(draft)


@draft_app.command("cancel")
def draft_cancel(
    entwurf: str = typer.Argument(..., help="ID aus `lager draft list`"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Bricht das Vorbereiten ab; danach lässt sich der Vorschlag von Hand ergänzen."""
    root = _require_root()
    try:
        draft = draftmod.cancel(root, entwurf)
    except ValueError as e:
        _fail(str(e))
    _print({"vorschlag": draft.id, "stand": draft.status}, as_json)


@draft_app.command("discard")
def draft_discard(
    entwurf: str = typer.Argument(..., help="ID aus `lager draft list`"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Verwirft einen Vorschlag: Er wandert in den Papierkorb des Lagers."""
    root = _require_root()
    try:
        trashed = draftmod.discard(root, entwurf)
    except ValueError as e:
        _fail(str(e))
    _print({"verworfen": entwurf, "papierkorb": str(trashed)}, as_json)


# ---------------------------------------------------------------- ai


def _ai_models(cfg: dict) -> list[dict]:
    """Modelle in LM Studio (lmstudio.overview): Auswahl, Standard, geladen, Anteil beim Laden."""
    section = cfg.get("llm") if isinstance(cfg.get("llm"), dict) else {}
    selected = str(section.get("model") or "").strip() or lmstudio.DEFAULT_MODEL
    info = lmstudio.overview(cfg, selected)
    if info["problem"] and lmstudio.lms_path(cfg) is not None:
        _fail(info["problem"])
    return info["models"]


@ai_app.command("status")
def ai_status(as_json: bool = typer.Option(False, "--json")) -> None:
    """Zeigt, welches Modell gilt, ob LM Studio gesteuert wird, ob SearXNG sucht und ob Mouser eingerichtet ist."""
    cfg = load_config()
    settings = llmmod.LlmSettings.from_config(cfg)
    searx = websearch.searxng_url(cfg)
    data = {
        "ki_eingerichtet": settings is not None,
        "modell": settings.model if settings else "",
        "adresse": settings.base_url if settings else "",
        "denkstufe": settings.reasoning_effort if settings else "",
        "server_laedt_modelle": bool(settings and lmstudio.manages(cfg, settings.base_url)),
        "searxng": searx,
        "searxng_problem": websearch.check(searx) if searx else "nicht eingerichtet",
        "mouser_eingerichtet": mousermod.configured(cfg),
        "anbieter": llmmod.provider_of(cfg),
        "gemini": geminimod.overview(cfg),
    }
    _print(data, as_json)


@ai_app.command("provider")
def ai_provider(
    anbieter: str = typer.Argument(..., help="lmstudio (lokal) oder gemini (Google, kostenlos mit Tageslimit)"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Wählt, welche KI Vorschläge vorbereitet. Ein laufender Server liest es erst nach einem Neustart."""
    cfg = load_config()
    try:
        llmmod.choose_provider(cfg, anbieter, CONFIG_PATH)
    except ValueError as e:
        _fail(str(e))
    _print({"anbieter": llmmod.provider_of(cfg), "gemini": geminimod.overview(cfg)}, as_json)


@ai_app.command("gemini")
def ai_gemini(
    model: Optional[str] = typer.Option(None, "--modell", help="Kennung von Google, z. B. gemini-3.5-flash-lite"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Zeigt Gemini (Schlüssel eingetragen?, Modell); mit --modell: das Modell ändern."""
    cfg = load_config()
    if model is not None:
        try:
            geminimod.save_model(cfg, model, CONFIG_PATH)
        except ValueError as e:
            _fail(str(e))
    info = geminimod.overview(cfg)
    if as_json:
        _print(info, True)
        return
    typer.echo(f"Gemini: {'Schlüssel eingetragen' if info['eingerichtet'] else 'nicht eingerichtet'}"
               f"{', bereitet Vorschläge vor' if info['aktiv'] else ''}")
    typer.echo(f"Modell: {info['modell']}")
    typer.echo(
        "Lokale KI zum Ausweichen: " + ("eingerichtet" if info["lokale_ki"] else "nicht eingerichtet")
    )
    typer.echo(f"Grenzen des kostenlosen Tarifs: {geminimod.LIMITS_URL}")


@ai_app.command("models")
def ai_models(as_json: bool = typer.Option(False, "--json")) -> None:
    """Listet die Modelle in LM Studio; * = gewählt, mit Anteil auf der Grafikkarte, falls jetzt geladen."""
    cfg = load_config()
    rows = _ai_models(cfg)
    if as_json:
        _print({"modelle": rows}, True)
        return
    if not rows:
        typer.echo("LM Studio (lms) wurde nicht gefunden oder kennt keine Modelle.")
        return
    for row in rows:
        mark = "*" if row["selected"] else " "
        extra = " (Standard)" if row["default"] else ""
        if row["loaded"]:
            state = "geladen" + (f", {lmstudio.describe_ratio(row['ratio'])}" if row["ratio"] else "")
        else:
            state = f"jetzt {lmstudio.describe_ratio(row['ratio'])}"
        typer.echo(
            f"{mark} {row['key']}  {row['name']}{extra}, {row['params']}, {row['size_gb']} GB, {state}"
        )
    typer.echo("Wählen: lager ai use <Modell>")


@ai_app.command("use")
def ai_use(
    modell: str = typer.Argument(..., help="Kennung aus `lager ai models`, z. B. meta/muse-glimmer"),
    denkstufe: str = typer.Option("low", "--denkstufe", help='low (empfohlen) oder standard (Standard des Modells)'),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Wählt das Modell für alle (steht danach in config.yaml). Ein laufender Server liest es erst nach einem Neustart."""
    cfg = load_config()
    try:
        previous = llmmod.choose_model(cfg, modell, denkstufe, CONFIG_PATH)
    except ValueError as e:
        _fail(str(e))
    _print({"modell": cfg["llm"]["model"], "vorher": previous}, as_json)


@ai_app.command("searxng")
def ai_searxng(
    adresse: str = typer.Argument(..., help='z. B. http://127.0.0.1:8888; "" schaltet die Recherche ab'),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Stellt die Adresse der eigenen SearXNG ein und prüft, ob sie sucht."""
    cfg = load_config()
    try:
        url = websearch.set_searxng_url(cfg, adresse, CONFIG_PATH)
    except ValueError as e:
        _fail(str(e))
    _print({"searxng": url, "problem": websearch.check(url) if url else ""}, as_json)


# ---------------------------------------------------------------- serve


@app.command()
def serve(
    host: str = typer.Option("", "--host", help="Adresse (Standard: server.host aus config.yaml)"),
    port: int = typer.Option(0, "--port", help="Port (Standard: server.port aus config.yaml)"),
) -> None:
    """Startet den Web-Server (REST-API und Handy-Seiten)."""
    root = _require_root()
    cfg = load_config()
    try:
        import uvicorn

        from .server.app import create_app
    except ImportError as e:
        _fail(f"Server-Pakete fehlen ({e.name}). Installieren: pip install -r requirements.txt")
    bind_host = host or str(cfg["server"]["host"])
    bind_port = port or int(cfg["server"]["port"])
    typer.echo(f"Lager-Server: http://{bind_host}:{bind_port}  (Beenden mit Strg+C)")
    uvicorn.run(
        create_app(root, cfg, bind_host=bind_host), host=bind_host, port=bind_port, log_level="info"
    )
