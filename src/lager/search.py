"""Suche und Abfragen auf dem Index.

Diese Funktionen liefern einfache dicts. CLI (`--json`) und REST-API geben
sie unverändert aus, damit beide Schnittstellen dieselben Daten zeigen.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any, Sequence

from . import images as imagesmod
from . import names as namesmod

MAX_LIMIT = 500
# Wert für „Bauteile ohne Lagerfach“ in Adressen, CLI und API (ein Fach heißt nie nur „-“).
NO_LOCATION = "-"

_PART_SELECT = """
    SELECT p.id, p.part, p.category_id, c.label AS category_label, p.subcategory,
           p.rel_path, p.name, p.manufacturer, p.quantity, p.unit, p.location, p.notes
    FROM parts p
    JOIN categories c ON c.id = p.category_id
"""


def _escape_like(term: str) -> str:
    """Macht %, _ und \\ in einem Suchbegriff zu normalen Zeichen."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _part_dict(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    part_id = row["id"]
    aliases = conn.execute(
        "SELECT alias FROM part_aliases WHERE part_id = ? ORDER BY alias", (part_id,)
    )
    tags = conn.execute("SELECT tag FROM part_tags WHERE part_id = ? ORDER BY tag", (part_id,))
    files = conn.execute(
        "SELECT rel_path, kind, ext, size, mtime FROM files WHERE part_id = ? "
        "ORDER BY CASE kind WHEN 'datasheet' THEN 0 ELSE 1 END, rel_path",
        (part_id,),
    )
    files = files.fetchall()
    return {
        "part": row["part"],
        "name": row["name"],
        "manufacturer": row["manufacturer"],
        "category": row["category_id"],
        "category_label": row["category_label"],
        "subcategory": row["subcategory"],
        "path": row["rel_path"],
        "quantity": row["quantity"],
        "unit": row["unit"],
        "location": row["location"],
        "notes": row["notes"],
        # Bauteilbild, relativ zum Bauteil-Ordner ("" = keines); Regel in images.py.
        "image": imagesmod.main_image(f["rel_path"] for f in files),
        "aliases": [r["alias"] for r in aliases],
        "tags": [r["tag"] for r in tags],
        "files": [
            {
                "path": f["rel_path"],
                "kind": f["kind"],
                "ext": f["ext"],
                "size": f["size"],
                "mtime": f["mtime"],
            }
            for f in files
        ],
    }


def location_matches(location: str, wanted: str) -> bool:
    """Liegt ein Bauteil mit dem Fach `location` im gesuchten Fach `wanted`?

    Ja, wenn das Fach genau so heißt oder darunter liegt: „A-03“ findet „A-03“ und
    „A-03-2“, aber nicht „A-031“ (nach dem gesuchten Namen muss ein Trennzeichen kommen).
    Groß/Klein und doppelte Leerzeichen sind egal. `NO_LOCATION` findet Bauteile ohne Fach.
    """
    have = " ".join(str(location or "").split()).casefold()
    want = " ".join(str(wanted or "").split()).casefold()
    if want == NO_LOCATION:
        return not have
    if not want or not have.startswith(want):
        return False
    return len(have) == len(want) or not have[len(want)].isalnum()


def _natural_key(text: str) -> list:
    """Sortiert „A-2“ vor „A-10“: Ziffernfolgen zählen als Zahl."""
    return [
        (0, int(piece), "") if piece.isdigit() else (1, 0, piece)
        for piece in re.split(r"(\d+)", str(text).casefold()) if piece
    ]


def list_locations(conn: sqlite3.Connection, query: str = "", names: int = 4) -> dict[str, Any]:
    """Alle Lagerfächer mit der Zahl ihrer Bauteile, sortiert wie beschriftet (A-2 vor A-10).

    Gibt {"faecher": [{location, parts, names}], "ohne_fach": Zahl} zurück; `names` sind
    die ersten Bezeichnungen im Fach. `query` lässt nur Fächer, in deren Namen der Text
    vorkommt. Fächer, die sich nur in Groß/Klein unterscheiden, zählen als eines; gezeigt wird
    die häufigste Schreibweise.
    """
    wanted = " ".join(str(query or "").split()).casefold()
    groups: dict[str, dict[str, Any]] = {}
    without = 0
    for row in conn.execute("SELECT part, location FROM parts ORDER BY part COLLATE NOCASE"):
        location = " ".join(str(row["location"] or "").split())
        if not location:
            without += 1
            continue
        if wanted and wanted not in location.casefold():
            continue
        group = groups.setdefault(
            location.casefold(), {"location": location, "parts": 0, "names": [], "spellings": {}}
        )
        group["parts"] += 1
        group["spellings"][location] = group["spellings"].get(location, 0) + 1
        if len(group["names"]) < names:
            group["names"].append(row["part"])
    for group in groups.values():
        spellings = group.pop("spellings")
        group["location"] = min(spellings, key=lambda name: (-spellings[name], name))
    found = sorted(groups.values(), key=lambda group: _natural_key(group["location"]))
    return {"faecher": found, "ohne_fach": without}


def search(
    conn: sqlite3.Connection,
    query: str = "",
    category: str | None = None,
    limit: int = 50,
    location: str | None = None,
) -> list[dict[str, Any]]:
    """Sucht Bauteile. Jeder Begriff muss vorkommen; Groß-/Kleinschreibung ist egal.

    `location` beschränkt auf ein Lagerfach und alles darunter (siehe `location_matches`):
    was an einem bestimmten Platz liegt.

    Durchsucht werden Bezeichnung, Name, Hersteller, Aliase, Tags, Kategorie,
    Unterkategorie, Lagerfach und die Dateinamen im Bauteil-Ordner. Ohne Begriff
    kommen alle Bauteile zurück.
    Treffer mit genau passender Bezeichnung stehen vorn.
    """
    terms = query.casefold().split()
    where: list[str] = []
    params: dict[str, Any] = {}
    for i, term in enumerate(terms):
        where.append(f"p.search_text LIKE :t{i} ESCAPE '\\'")
        params[f"t{i}"] = f"%{_escape_like(term)}%"
    if category:
        where.append("p.category_id = :category")
        params["category"] = category
    if location is not None and str(location).strip():
        # Im Programm verglichen (Umlaute, Trennzeichen); ein Lager hat höchstens einige
        # tausend Bauteile.
        ids = [
            row["id"] for row in conn.execute("SELECT id, location FROM parts")
            if location_matches(row["location"], location)
        ]
        if not ids:
            return []
        where.append(f"p.id IN ({', '.join(str(int(i)) for i in ids)})")
    # Bezeichnungen dürfen Leerzeichen enthalten: Für die Reihenfolge zählt deshalb
    # zuerst die ganze Eingabe ("arduino mega"), dann ihr erstes Wort.
    whole = " ".join(terms)
    params["whole"] = whole
    params["whole_prefix"] = f"{_escape_like(whole)}%"
    params["first"] = terms[0] if terms else ""
    params["first_prefix"] = f"{_escape_like(terms[0])}%" if terms else ""
    params["limit"] = max(1, min(int(limit), MAX_LIMIT))

    sql = (
        _PART_SELECT
        + (" WHERE " + " AND ".join(where) if where else "")
        + """
        ORDER BY CASE
                   WHEN :whole <> '' AND lower(p.part) = :whole THEN 0
                   WHEN :whole <> '' AND lower(p.part) LIKE :whole_prefix ESCAPE '\\' THEN 1
                   WHEN :first <> '' AND lower(p.part) = :first THEN 2
                   WHEN :first <> '' AND lower(p.part) LIKE :first_prefix ESCAPE '\\' THEN 3
                   ELSE 4
                 END,
                 p.part COLLATE NOCASE, p.rel_path
        LIMIT :limit
        """
    )
    return [_part_dict(conn, row) for row in conn.execute(sql, params).fetchall()]


def get_part(conn: sqlite3.Connection, part: str) -> dict[str, Any] | None:
    """Ein Bauteil über seine Bezeichnung (Groß-/Kleinschreibung egal)."""
    row = conn.execute(
        _PART_SELECT + " WHERE p.part = ? COLLATE NOCASE ORDER BY p.rel_path LIMIT 1",
        (part.strip(),),
    ).fetchone()
    return _part_dict(conn, row) if row is not None else None


def find_by_alias(conn: sqlite3.Connection, alias: str) -> dict[str, Any] | None:
    """Ein Bauteil über einen Alias, aber nur wenn genau eines diesen Alias trägt.

    Damit führt die alte Bezeichnung eines umbenannten Bauteils weiter zu ihm,
    zum Beispiel von einem schon gedruckten QR-Etikett aus.
    """
    rows = conn.execute(
        _PART_SELECT
        + " WHERE p.id IN (SELECT part_id FROM part_aliases WHERE alias = ? COLLATE NOCASE)"
        + " ORDER BY p.rel_path LIMIT 2",
        (alias.strip(),),
    ).fetchall()
    return _part_dict(conn, rows[0]) if len(rows) == 1 else None


def list_categories(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT c.id, c.label, c.listed, COUNT(p.id) AS parts
        FROM categories c
        LEFT JOIN parts p ON p.category_id = c.id
        GROUP BY c.id
        ORDER BY c.position
        """
    )
    return [
        {"id": r["id"], "label": r["label"], "listed": bool(r["listed"]), "parts": r["parts"]}
        for r in rows
    ]


def find_file(conn: sqlite3.Connection, rel_path: str) -> dict[str, Any] | None:
    """Eine indizierte Datei über ihren Pfad relativ zum Lager-Root.

    Nur Dateien, die im Index stehen, werden gefunden. Damit lässt sich über
    diesen Weg nichts außerhalb der Bauteil-Ordner abrufen.
    """
    row = conn.execute(
        """
        SELECT p.rel_path || '/' || f.rel_path AS path, f.kind, f.ext, f.size, f.mtime
        FROM files f
        JOIN parts p ON p.id = f.part_id
        WHERE p.rel_path || '/' || f.rel_path = ?
        """,
        (rel_path,),
    ).fetchone()
    return dict(row) if row is not None else None


# ------------------------------------------------------------------ schon vorhanden?

MIN_SIMILAR = 5  # ab so vielen Zeichen gilt „beginnt gleich“ als ähnlich


def name_key(text: str) -> str:
    """Zum Vergleichen von Bezeichnungen: nur Buchstaben und Ziffern, klein.

    „IRLZ 44N“, „irlz44n“ und „IRLZ-44N“ sind damit dasselbe.
    """
    return "".join(ch for ch in str(text or "").casefold() if ch.isalnum())


def find_existing(
    conn: sqlite3.Connection,
    names: list[str],
    similar_to: list[str] | None = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Bauteile im Lager, die es unter einem dieser Namen schon gibt (Wunsch von Lukas, 2026-12-23).

    Jeder Treffer ist das Bauteil wie bei `get_part`, dazu `match` und `matched` (der Name,
    der passte). Arten, in dieser Reihenfolge:

        part     die Bezeichnung ist dieselbe (ohne Rücksicht auf Groß/Klein, Leer- und Trennzeichen)
        alias    ein Alias des Bauteils ist derselbe
        similar  die Bezeichnung beginnt wie einer der Namen aus `similar_to` oder umgekehrt
                 (z. B. IRF540 und IRF540N); nur ein Hinweis, nie ein Hindernis

    Verglichen wird im Programm, nicht in SQL: Ein Lager hat höchstens einige tausend Bauteile.
    """
    wanted: dict[str, str] = {}
    for name in names:
        key = name_key(name)
        if len(key) >= 2 and key not in wanted:
            wanted[key] = " ".join(str(name).split())
    similar: dict[str, str] = {}
    for name in similar_to or []:
        key = name_key(name)
        if len(key) >= MIN_SIMILAR:
            similar[key] = " ".join(str(name).split())
    if not wanted and not similar:
        return []

    found: dict[int, tuple[int, str, str]] = {}  # id -> (Rang, Art, passender Name)

    def note(part_id: int, rank: int, match: str, matched: str) -> None:
        if part_id not in found or rank < found[part_id][0]:
            found[part_id] = (rank, match, matched)

    for row in conn.execute("SELECT id, part FROM parts"):
        key = name_key(row["part"])
        if key in wanted:
            note(row["id"], 0, "part", wanted[key])
            continue
        if len(key) < MIN_SIMILAR:
            continue
        for other, original in similar.items():
            if key.startswith(other) or other.startswith(key):
                note(row["id"], 2, "similar", original)
                break
    for row in conn.execute("SELECT part_id, alias FROM part_aliases"):
        key = name_key(row["alias"])
        if key in wanted:
            note(row["part_id"], 1, "alias", wanted[key])

    result = []
    for part_id, (rank, match, matched) in sorted(found.items(), key=lambda item: item[1][0]):
        row = conn.execute(_PART_SELECT + " WHERE p.id = ?", (part_id,)).fetchone()
        if row is not None:
            result.append(dict(_part_dict(conn, row), match=match, matched=matched))
    result.sort(key=lambda item: ({"part": 0, "alias": 1, "similar": 2}[item["match"]], item["part"].casefold()))
    return result[:limit]


def existing_for(
    conn: sqlite3.Connection, designation: str, aliases: Sequence[str] = (), text: str = ""
) -> list[dict[str, Any]]:
    """Bauteile, die es zu einem neuen Bauteil oder Vorschlag schon gibt (siehe find_existing).

    Geprüft werden die Bezeichnung, die Aliase und, bei einem Vorschlag, die Eingabe samt ihrer
    Wörter, die wie eine Bestellnummer aussehen. Ähnliche Bezeichnungen kommen als Hinweis dazu.
    """
    candidates = [designation, *aliases, text, *namesmod.number_words(text)]
    return find_existing(conn, [n for n in candidates if n and str(n).strip()], [designation, text])


def duplicates(found: Sequence[dict]) -> list[dict]:
    """Nur die sicheren Treffer (gleiche Bezeichnung oder Alias), ohne die ähnlichen."""
    return [item for item in found if item["match"] != "similar"]


def describe_existing(item: dict) -> str:
    """Ein Treffer als Text für CLI und Meldungen: „IRLZ44N (trägt den Alias „X“, Fach A-03-2, Menge 5)“."""
    how = {
        "part": "gleiche Bezeichnung",
        "alias": f"trägt den Alias „{item['matched']}“",
        "similar": "ähnliche Bezeichnung",
    }[item["match"]]
    place = f", Fach {item['location']}" if item["location"] else ""
    return f"{item['part']} ({how}{place}, Menge {item['quantity']})"
