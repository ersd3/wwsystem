"""Entwürfe für „Automatisch ergänzen“ (KONZEPT.md §6d, D25).

Ein Entwurf ist ein Vorschlag für ein neues Bauteil. Er liegt unter
<lager_root>/_entwuerfe/<Zeitpunkt>/draft.yaml; Dateien, die eine Suche findet
(Datenblatt, KiCad, 3D-Modell), liegen daneben. Ordner mit `_` am Anfang überspringt das
Lager, ein Entwurf taucht deshalb nicht in der Suche auf.

Ablauf: `create` legt einen Entwurf mit dem Stand `queued` (wartet) an und kehrt sofort
zurück. Vorbereitet wird er im Hintergrund (`process`, im Server vom Arbeiter in
server/worker.py): Stand `running`, danach `ready` (bereit zum Prüfen) oder `failed` (Fehler,
lässt sich trotzdem von Hand ergänzen). So kann Lukas viele Bauteile hintereinander eingeben.
Eine Sperrdatei im Ordner sorgt dafür, dass nie zwei Prozesse denselben Entwurf bearbeiten.

Zum Bauteil wird ein Entwurf erst, wenn Lukas ihn prüft und speichert: Das Bauteil wird
mit den geprüften Werten angelegt, `finish` räumt die Dateien des Entwurfs hinein und
entfernt den Entwurf. `discard` schiebt einen Entwurf in den Papierkorb des Lagers.

Jeder Wert trägt seine Herkunft (`source`), ein leerer Wert keine:

    kind: input    aus der Eingabe
          api      von einer Schnittstelle   (name, z. B. "Mouser"; url: Seite des Bauteils)
          library  aus einer Bibliothek      (name, z. B. "KiCad")
          web      aus einer Quelle im Netz  (url; quote: wörtliche Textstelle als Beleg)
          ai       von der KI vorausgefüllt, ohne Beleg (D34)
          photo    von der KI aus einem Foto gelesen (D36)

Ein Vorschlag kann statt aus einer getippten Eingabe aus Fotos entstehen
(`create_from_photos`, photo.py): Die erste Stufe liest daraus den Suchbegriff.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import yaml

from . import assist
from . import files as filesmod
from . import images, mouser, names, photo, research, trash
from . import parts as partmod

DRAFT_DIR = "_entwuerfe"
DRAFT_FILE = "draft.yaml"
SCHEMA_VERSION = 1
MAX_INPUT_LENGTH = 200
MAX_LOCATION_LENGTH = 80
# Stufen, die Lukas bei einem neuen Versuch auslassen kann (`skip` in draft.yaml, D39).
SKIPPABLE = (mouser.SKIP_KEY,)
# Felder eines Vorschlags, wie in part.yaml (dazu Kategorie und Unterkategorie, die beim
# Bauteil aus dem Pfad kommen). Menge und Lagerfach trägt nur Lukas ein, nie eine Suche.
FIELDS = ("part", "category", "subcategory", "name", "manufacturer", "aliases", "tags", "notes")
LIST_FIELDS = ("aliases", "tags")
# ai = von der KI vorausgefüllt, ohne Beleg (D34): Lukas prüft es vor dem Speichern.
# photo = von der KI aus einem Foto gelesen (D36): ebenfalls ohne Beleg.
SOURCE_KINDS = ("input", "api", "library", "web", "ai", "photo")
SOURCE_KEYS = ("kind", "name", "url", "quote")
# Stand eines Entwurfs. Prüfen und speichern lässt er sich, sobald er fertig ist (auch nach
# einem Fehler: dann ergänzt Lukas von Hand).
STATUSES = ("queued", "running", "ready", "failed")
STATUS_LABELS = {
    "queued": "wartet",
    "running": "in Arbeit",
    "ready": "bereit zum Prüfen",
    "failed": "Fehler beim Vorbereiten",
}
REVIEWABLE = ("ready", "failed")
# Sperrdatei während der Bearbeitung (Punkt am Anfang: gehört nicht zu den Dateien des
# Vorschlags). Ist sie älter als STALE_SECONDS, gilt die Bearbeitung als abgebrochen
# (z. B. Server beendet) und der Entwurf wird neu vorbereitet.
LOCK_FILE = ".in-arbeit"
# Liegt diese Datei im Ordner, hört das Vorbereiten nach dem laufenden Schritt auf (cancel).
CANCEL_FILE = ".abbrechen"
STALE_SECONDS = 30 * 60
_TEMP_FILE = ".draft.yaml.neu"
PHOTO_TITLE = "Foto"  # Name eines Vorschlags aus Fotos, solange kein Suchbegriff da ist
HEADER = """# draft.yaml — Vorschlag für ein neues Bauteil („Automatisch ergänzen“, KONZEPT.md §6d)
# Wird erst durch „Speichern“ zum Bauteil. Jeder Wert nennt seine Herkunft (source):
# input = aus der Eingabe, api = Schnittstelle, library = Bibliothek, web = Quelle im Netz
# (url, quote = wörtliche Textstelle als Beleg), ai = von der KI vorausgefüllt, photo = von
# der KI aus einem Foto gelesen. Ein leerer Wert hat keine Herkunft.
"""
# Dateien, die Windows selbst in Ordnern ablegt; sie gehören nicht zum Vorschlag.
_IGNORED_FILES = {"thumbs.db", "desktop.ini"}


class DraftNotFound(ValueError):
    """Den Entwurf gibt es nicht (mehr), z. B. weil er schon gespeichert wurde."""


@dataclass(frozen=True)
class DraftFile:
    path: str  # relativ zum Ordner des Entwurfs, z. B. "datasheet.pdf"
    size: int
    source: dict  # Herkunft wie bei den Werten; leer = unbekannt (z. B. von Hand dazugelegt)


@dataclass(frozen=True)
class Draft:
    id: str  # Name des Ordners, z. B. "20261127T091500Z"
    created: str  # ISO 8601 in UTC
    input: str  # was eingegeben wurde
    fields: dict  # Feld -> {"value": Text oder Liste, "source": Herkunft}
    files: list  # DraftFile
    folder: Path
    status: str = "ready"  # queued | running | ready | failed
    error: str = ""  # Grund bei failed
    updated: str = ""  # letzte Änderung des Stands, ISO 8601 in UTC
    ai: dict | None = None  # Hinweise der KI ohne Beleg (assist.py); None = noch keine
    location: str = ""  # Lagerfach, das Lukas beim Erstellen mitgegeben hat (kein Vorschlag)
    target: str = ""  # Bezeichnung des vorhandenen Bauteils, das dieser Vorschlag überarbeitet (D42)
    skip: tuple = ()  # Stufen, die ausgelassen werden, z. B. ("mouser",)
    photo: dict | None = None  # Fotos als Eingabe (photo.py); None = getippte Eingabe
    mouser: dict | None = None  # Suche bei Mouser (mouser.py); None = noch keine
    research: dict | None = None  # Recherche im Netz (research.py); None = noch keine
    log: tuple = ()  # Schritte beim Vorbereiten: ({"at": …, "text": …}, …)

    @property
    def reviewable(self) -> bool:
        """Fertig vorbereitet (oder gescheitert): Lukas kann prüfen und speichern."""
        return self.status in REVIEWABLE

    @property
    def title(self) -> str:
        """Name für Listen und Meldungen: die Eingabe; bei Fotos ohne Suchbegriff „Foto“."""
        if self.input:
            return self.input
        return PHOTO_TITLE if self.photo else self.id

    @property
    def image(self) -> str:
        """Das Bild, das beim Speichern das Bauteilbild wird (Regel in images.py); "" = keines."""
        return images.main_image(item.path for item in self.files)

    def value(self, name: str):
        return self.fields[name]["value"]

    def source(self, name: str) -> dict:
        return self.fields[name]["source"]

    def as_dict(self, root: Path) -> dict:
        """Für CLI (`--json`) und API: Felder auf Englisch, Pfade relativ zum Lager."""
        return {
            "id": self.id,
            "created": self.created,
            "updated": self.updated,
            "status": self.status,
            "error": self.error,
            "input": self.input,
            "location": self.location,
            "target": self.target,
            "skip": list(self.skip),
            "path": self.folder.relative_to(root).as_posix(),
            "fields": {
                name: {"value": self.value(name), "source": dict(self.source(name))}
                for name in FIELDS
            },
            "files": [
                {"path": item.path, "size": item.size, "source": dict(item.source)}
                for item in self.files
            ],
            "title": self.title,
            "image": self.image,
            "photo": dict(self.photo) if self.photo is not None else None,
            "ai": dict(self.ai) if self.ai is not None else None,
            "mouser": dict(self.mouser) if self.mouser is not None else None,
            "research": dict(self.research) if self.research is not None else None,
            "log": [dict(entry) for entry in self.log],
        }


def drafts_dir(root: Path) -> Path:
    return root / DRAFT_DIR


# ------------------------------------------------------------ Lesen


def _clean_source(raw) -> dict:
    """Herkunft aus der Datei: nur bekannte Schlüssel als Text; unbekannte Art = keine."""
    if not isinstance(raw, dict):
        return {}
    source = {key: str(raw.get(key) or "").strip() for key in SOURCE_KEYS}
    if source["kind"] not in SOURCE_KINDS:
        return {}
    return {key: value for key, value in source.items() if value}


def _clean_value(name: str, raw):
    if name in LIST_FIELDS:
        items = raw if isinstance(raw, list) else ([] if raw in (None, "") else [raw])
        cleaned = (names.clean(str(item)) for item in items if item is not None)
        return list(dict.fromkeys(item for item in cleaned if item))
    return "" if raw is None else str(raw).strip()


def _field(name: str, raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    value = _clean_value(name, raw.get("value"))
    return {"value": value, "source": _clean_source(raw.get("source")) if value else {}}


def _files(folder: Path, raw) -> list[DraftFile]:
    """Die Dateien im Ordner des Entwurfs, mit ihrer Herkunft aus draft.yaml."""
    sources = {}
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and item.get("path"):
            sources[str(item["path"])] = _clean_source(item.get("source"))
    found = []
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if (
            not path.is_file()
            or rel.as_posix() == DRAFT_FILE
            or path.name.lower() in _IGNORED_FILES
            or any(piece.startswith(".") for piece in rel.parts)
        ):
            continue
        found.append(DraftFile(rel.as_posix(), path.stat().st_size, sources.get(rel.as_posix(), {})))
    return found


def _folder(root: Path, draft_id: str) -> Path:
    """Ordner eines vorhandenen Entwurfs; sonst DraftNotFound."""
    if not trash.is_stamp(draft_id):
        raise DraftNotFound(f"Ungültiger Vorschlag: {draft_id!r}")
    folder = drafts_dir(root) / draft_id
    if not (folder / DRAFT_FILE).is_file():
        raise DraftNotFound(
            f"Den Vorschlag {draft_id} gibt es nicht (mehr). "
            "Vielleicht ist er schon gespeichert oder verworfen."
        )
    return folder


def _read_doc(folder: Path) -> dict:
    """Inhalt von draft.yaml als dict (ValueError, wenn die Datei nicht lesbar ist)."""
    try:
        doc = yaml.safe_load((folder / DRAFT_FILE).read_text(encoding="utf-8-sig")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise ValueError(f"Der Vorschlag {folder.name} ist nicht lesbar: {e}") from e
    if not isinstance(doc, dict):
        raise ValueError(f"Der Vorschlag {folder.name} enthält keine Felder.")
    return doc


def load(root: Path, draft_id: str) -> Draft:
    """Liest einen Entwurf. Fehlt er: DraftNotFound; ist er kaputt: ValueError."""
    folder = _folder(root, draft_id)
    doc = _read_doc(folder)
    raw_fields = doc.get("fields") if isinstance(doc.get("fields"), dict) else {}
    created = str(doc.get("created") or trash.stamp_iso(draft_id))
    # Ohne Stand (von Hand angelegt): als fertig behandeln, damit er sich prüfen lässt.
    status = doc.get("status") if doc.get("status") in STATUSES else "ready"
    return Draft(
        id=draft_id,
        created=created,
        input=names.clean(str(doc.get("input") or "")),
        location=names.clean(str(doc.get("location") or ""))[:MAX_LOCATION_LENGTH],
        skip=_clean_skip(doc.get("skip")),
        target=names.clean(str(doc.get("target") or "")),
        fields={name: _field(name, raw_fields.get(name)) for name in FIELDS},
        files=_files(folder, doc.get("files")),
        folder=folder,
        status=status,
        error=str(doc.get("error") or "") if status == "failed" else "",
        updated=str(doc.get("updated") or created),
        photo=photo.clean(doc["photo"]) if isinstance(doc.get("photo"), dict) else None,
        ai=assist.clean(doc["ai"]) if isinstance(doc.get("ai"), dict) else None,
        mouser=mouser.clean(doc["mouser"]) if isinstance(doc.get("mouser"), dict) else None,
        research=research.clean(doc["research"]) if isinstance(doc.get("research"), dict) else None,
        log=_clean_log(doc.get("log")),
    )


def _clean_log(raw) -> tuple:
    entries_ = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and item.get("text"):
            entries_.append({"at": str(item.get("at") or ""), "text": " ".join(str(item["text"]).split())})
    return tuple(entries_[-MAX_LOG:])


def entries(root: Path) -> list[Draft]:
    """Alle offenen Entwürfe, der neueste zuerst. Unlesbare werden übersprungen."""
    base = drafts_dir(root)
    if not base.is_dir():
        return []
    found = []
    for folder in base.iterdir():
        if not folder.is_dir() or not trash.is_stamp(folder.name):
            continue
        try:
            found.append(load(root, folder.name))
        except ValueError:
            continue
    found.sort(key=lambda draft: trash.stamp_key(draft.id), reverse=True)
    return found


def title_of(folder: Path) -> str:
    """Eingabe eines Entwurfs für Anzeigen (Papierkorb); ohne lesbare Datei der Ordnername."""
    try:
        doc = yaml.safe_load((folder / DRAFT_FILE).read_text(encoding="utf-8-sig")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        doc = {}
    text = names.clean(str(doc.get("input") or "")) if isinstance(doc, dict) else ""
    if not text and isinstance(doc, dict) and isinstance(doc.get("photo"), dict):
        return PHOTO_TITLE
    return text or folder.name


def describe_source(source: dict) -> dict:
    """Herkunft eines Werts für Seite und CLI: Text, Link (nur http/https) und Zitat."""
    kind, name = source.get("kind", ""), source.get("name", "")
    if kind == "input":
        text = "aus deiner Eingabe"
    elif kind == "api":
        text = f"von {name}" if name else "von einer Schnittstelle"
    elif kind == "library":
        text = f"aus {name}" if name else "aus einer Bibliothek"
    elif kind == "web":
        text = "aus einer Quelle im Netz"
    elif kind == "ai":
        text = "Vorschlag der KI, ohne Beleg – bitte prüfen"
    elif kind == "photo":
        text = "von der KI aus dem Foto gelesen – bitte prüfen"
    else:
        return {}
    url = source.get("url", "")
    if not url.lower().startswith(("http://", "https://")):
        url = ""
    return {"text": text, "url": url, "quote": source.get("quote", ""), "kind": kind}


# ------------------------------------------------------------ Anlegen


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write(folder: Path, doc: dict) -> None:
    """Schreibt draft.yaml in einem Schritt (erst eine neue Datei, dann austauschen).

    Die Seite liest einen Entwurf, während der Arbeiter ihn schreibt; sie soll nie eine halb
    geschriebene Datei sehen. Windows lässt das Austauschen kurz nicht zu, solange gerade
    jemand liest; dann wird es nach einer Pause wiederholt.
    """
    temp = folder / _TEMP_FILE
    temp.write_text(
        HEADER + yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    for _attempt in range(40):
        try:
            os.replace(temp, folder / DRAFT_FILE)
            return
        except PermissionError:
            time.sleep(0.05)
    os.replace(temp, folder / DRAFT_FILE)


def _checked_input(text: str) -> str:
    raw = names.clean(text)
    if not raw:
        raise ValueError("Bitte einen Namen, eine Bestellnummer oder einen Suchbegriff eingeben.")
    if len(raw) > MAX_INPUT_LENGTH:
        raise ValueError(f"Die Eingabe ist zu lang (höchstens {MAX_INPUT_LENGTH} Zeichen).")
    return raw


def _checked_location(text: str) -> str:
    """Das mitgegebene Lagerfach, aufgeräumt; leer ist erlaubt."""
    location = names.clean(text)
    if len(location) > MAX_LOCATION_LENGTH:
        raise ValueError(f"Das Lagerfach ist zu lang (höchstens {MAX_LOCATION_LENGTH} Zeichen).")
    return location


def _clean_skip(raw) -> tuple:
    """`skip` aus draft.yaml: nur bekannte Stufen, jede einmal."""
    items = raw if isinstance(raw, (list, tuple)) else []
    return tuple(name for name in SKIPPABLE if name in items)


def create(root: Path, text: str, location: str = "") -> Draft:
    """Legt einen Entwurf aus einer Eingabe an (Name, Bestellnummer oder Suchbegriff).

    `location` ist das Lagerfach, wenn Lukas es gleich mitgibt; es steht beim Prüfen schon
    im Formular. Kehrt sofort zurück: Der Entwurf wartet (`queued`), bis `process` ihn
    vorbereitet.
    """
    return _create(root, _checked_input(text), [], location=_checked_location(location))


def create_from_photos(root: Path, photos: list[tuple[str, bytes]], location: str = "") -> Draft:
    """Legt einen Entwurf aus Fotos an: `photos` sind (Dateiname, Inhalt), bis zu vier.

    Die Fotos liegen danach im Ordner des Vorschlags unter images/. Den Suchbegriff liest
    die KI beim Vorbereiten aus den Fotos (photo.stage). ValueError, wenn kein Foto dabei
    ist, eines zu groß ist oder kein Bild.
    """
    return _create(root, "", photo.check(photos), location=_checked_location(location))


def create_for_part(root: Path, part_id: str, text: str = "", skip=()) -> Draft:
    """Legt einen Vorschlag für ein vorhandenes Bauteil an („Neu ergänzen“, D42).

    Der Vorschlag wird wie jeder andere vorbereitet; gesucht wird mit `text` oder, ohne
    Angabe, mit der Bezeichnung des Bauteils. Am Bauteil ändert sich dabei nichts: Erst
    `revise` übernimmt die geprüften Werte. ValueError, wenn es das Bauteil nicht gibt.
    """
    pdir = partmod.find_part_dir(root, part_id)
    if pdir is None:
        raise ValueError(f"Teil nicht gefunden: {part_id}")
    raw = _checked_input(text) if names.clean(text) else pdir.name
    return _create(root, raw, [], skip=_checked_skip(skip), target=pdir.name)


def _create(
    root: Path,
    raw: str,
    photos: list[tuple[str, bytes]],
    note: str = "",
    location: str = "",
    skip: tuple = (),
    target: str = "",
) -> Draft:
    # skip: bereits geprüfte Stufen (siehe _checked_skip); target: vorhandenes Bauteil (create_for_part)
    """Legt den Ordner an, zuerst die Fotos, zuletzt draft.yaml: Erst damit gibt es den Entwurf."""
    base = drafts_dir(root)
    base.mkdir(parents=True, exist_ok=True)
    folder = trash.claim_stamp_folder(base)
    created = trash.stamp_iso(folder.name)
    doc = {
        "schema": SCHEMA_VERSION,
        "id": folder.name,
        "created": created,
        "updated": created,
        "status": "queued",
        "error": "",
        "input": raw,
        "location": location,
        "fields": {
            name: {"value": [] if name in LIST_FIELDS else "", "source": {}} for name in FIELDS
        },
        "files": [],
    }
    if skip:
        doc["skip"] = list(skip)
    if target:
        doc["target"] = target
    try:
        if photos:
            (folder / photo.PHOTO_DIR).mkdir()
            paths = []
            for name, data in photos:
                (folder / photo.PHOTO_DIR / name).write_bytes(data)
                paths.append(f"{photo.PHOTO_DIR}/{name}")
            doc["files"] = [{"path": path, "source": {"kind": "input"}} for path in paths]
            doc["photo"] = dict(photo.clean({"files": paths}), note=note)
        _write(folder, doc)
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)  # eben erst angelegt, enthält nur diese Fotos
        _remove_folder(folder, base)
        raise
    return load(root, folder.name)


# ------------------------------------------------------------ Vorbereiten


class Cancelled(Exception):
    """Lukas hat das Vorbereiten abgebrochen."""

    for_user = True


CANCELLED_TEXT = "Das Vorbereiten wurde abgebrochen. Die Werte lassen sich von Hand ergänzen."
RETRY_NOTE = "Der Suchbegriff wurde von Hand eingegeben."
MAX_LOG = 50


class Progress:
    """Wird jeder Stufe mitgegeben: `step("Suche im Netz …")` schreibt den Schritt in
    draft.yaml (die Seite zeigt ihn, während sie wartet) und prüft vorher, ob Lukas
    abgebrochen hat (dann Cancelled). `step.folder` ist der Ordner des Vorschlags."""

    def __init__(self, folder: Path, doc: dict):
        self.folder = folder
        self.doc = doc

    def __call__(self, text: str) -> None:
        if (self.folder / CANCEL_FILE).exists():
            raise Cancelled(CANCELLED_TEXT)
        log = self.doc.setdefault("log", [])
        log.append({"at": _now(), "text": " ".join(str(text).split())})
        del log[:-MAX_LOG]
        _write(self.folder, self.doc)


def _stage_input(root: Path, doc: dict, cfg: dict, step: Progress) -> None:
    """Stufe 1: die Eingabe als Bezeichnung vorschlagen (nur Leerzeichen aufgeräumt)."""
    part = doc["fields"].setdefault("part", {})
    if not _clean_value("part", part.get("value")):
        text = names.clean(doc.get("input"))
        # Hat die KI die Eingabe aus einem Foto gelesen, ist sie nicht von Lukas getippt.
        section = doc.get("photo") if isinstance(doc.get("photo"), dict) else {}
        from_photo = bool(text) and names.clean(section.get("term")) == text
        doc["fields"]["part"] = {"value": text, "source": {"kind": "photo" if from_photo else "input"}}


# Die Stufen eines Vorschlags, in dieser Reihenfolge (KONZEPT.md §6d). Jede bekommt das Lager,
# den Inhalt von draft.yaml (zum Ergänzen), die Einstellungen und `step` für den Fortschritt.
# Ganz vorn steht das Foto (photo.py): Es macht aus Fotos die Eingabe. Bleibt die Eingabe
# danach leer (nichts zu erkennen, keine KI), enden die Stufen dort: Ohne Suchbegriff gibt es
# nichts zu suchen.
# Stufe 2 ist die KI (Suchbegriffe und Einordnung, assist.py), dann Mouser (mouser.py), die
# Recherche im Netz für die Lücken (research.py) und das Vorausfüllen durch die KI. Weitere
# Händler und KiCad kommen später dazu.
STAGES: tuple[Callable[[Path, dict, dict, Progress], None], ...] = (
    photo.stage,
    _stage_input,
    assist.stage,
    mouser.stage,
    research.stage,
    assist.fill_stage,
)


def _lock_is_stale(lock: Path) -> bool:
    try:
        return time.time() - lock.stat().st_mtime > STALE_SECONDS
    except OSError:
        return True  # gerade freigegeben


def _abandoned(draft: Draft) -> bool:
    """In Arbeit, aber niemand arbeitet mehr daran (Sperre fehlt oder ist zu alt)."""
    return draft.status == "running" and _lock_is_stale(draft.folder / LOCK_FILE)


def pending(root: Path) -> list[Draft]:
    """Vorschläge, die auf das Vorbereiten warten (auch liegengebliebene), der älteste zuerst."""
    waiting = [d for d in entries(root) if d.status == "queued" or _abandoned(d)]
    return list(reversed(waiting))


def process(root: Path, draft_id: str, cfg: dict | None = None) -> bool:
    """Bereitet einen wartenden Entwurf vor: alle Stufen, danach `ready` oder `failed`.

    Gibt False zurück, wenn er nicht (mehr) wartet, weg ist oder gerade ein anderer Prozess
    daran arbeitet. Ein Fehler in einer Stufe hält nichts an: Der Entwurf bekommt den Stand
    `failed` mit dem Grund und lässt sich trotzdem von Hand ergänzen.
    """
    try:
        folder = _folder(root, draft_id)
    except DraftNotFound:
        return False
    lock = folder / LOCK_FILE
    try:
        lock.touch(exist_ok=False)  # belegt den Entwurf in einem Schritt
    except FileExistsError:
        if not _lock_is_stale(lock):
            return False
        lock.unlink(missing_ok=True)
        try:
            lock.touch(exist_ok=False)
        except OSError:
            return False
    except OSError:
        return False
    try:
        doc = _read_doc(folder)
        if doc.get("status") not in ("queued", "running"):
            return False
        doc["fields"] = doc.get("fields") if isinstance(doc.get("fields"), dict) else {}
        (folder / CANCEL_FILE).unlink(missing_ok=True)  # ein alter Abbruch gilt nicht mehr
        doc.update({"status": "running", "error": "", "updated": _now(), "log": []})
        _write(folder, doc)
        step = Progress(folder, doc)
        try:
            for number, stage in enumerate(STAGES):
                if (folder / CANCEL_FILE).exists():
                    raise Cancelled(CANCELLED_TEXT)
                if number and not names.clean(doc.get("input")):
                    break  # Foto ohne lesbare Bezeichnung: nichts zu suchen
                stage(root, doc, cfg or {}, step)
        except Exception as e:  # noqa: BLE001 - eine Stufe darf den Arbeiter nicht anhalten
            # Fehler mit einem Grund für Lukas (z. B. „KI nicht erreichbar“) so, wie sie sind;
            # alles andere mit der Art des Fehlers, damit es sich nachvollziehen lässt.
            reason = str(e) if getattr(e, "for_user", False) else f"{type(e).__name__}: {e}"
            doc.update({"status": "failed", "error": reason})
        else:
            doc["status"] = "ready"
        doc["updated"] = _now()
        _write(folder, doc)
        return True
    except (FileNotFoundError, ValueError):
        return False  # inzwischen verworfen oder unlesbar
    finally:
        (folder / CANCEL_FILE).unlink(missing_ok=True)
        lock.unlink(missing_ok=True)


def cancel(root: Path, draft_id: str) -> Draft:
    """Bricht das Vorbereiten ab; danach lässt sich der Vorschlag von Hand ergänzen.

    Wird er gerade vorbereitet, hört der Arbeiter nach dem laufenden Schritt auf (eine
    Anfrage an die KI läuft zu Ende). Wartet er noch, wird er gar nicht erst vorbereitet.
    """
    folder = _folder(root, draft_id)
    doc = _read_doc(folder)
    if doc.get("status") not in ("queued", "running"):
        return load(root, draft_id)
    lock = folder / LOCK_FILE
    if lock.exists() and not _lock_is_stale(lock):
        (folder / CANCEL_FILE).touch()
    else:
        doc.update({"status": "failed", "error": CANCELLED_TEXT, "updated": _now()})
        _write(folder, doc)
    return load(root, draft_id)


def requeue(root: Path, draft_id: str) -> Draft:
    """Stellt einen fertigen oder gescheiterten Vorschlag wieder in die Warteschlange.

    Zum Beispiel, nachdem LM Studio gestartet wurde. Die Stufen laufen dann noch einmal;
    was Lukas auf der Seite eingetragen, aber nicht gespeichert hat, gehört nicht dazu.
    """
    folder = _folder(root, draft_id)
    if (folder / LOCK_FILE).exists() and not _lock_is_stale(folder / LOCK_FILE):
        raise ValueError("Der Vorschlag wird gerade vorbereitet.")
    doc = _read_doc(folder)
    if doc.get("status") not in ("queued", "running"):
        doc.update({"status": "queued", "error": "", "updated": _now()})
        _write(folder, doc)
    return load(root, draft_id)


def retry_with(root: Path, draft_id: str, text: str, skip=()) -> Draft:
    """Bereitet einen Vorschlag mit einem anderen Suchbegriff neu vor; gibt den neuen zurück.

    Zum Beispiel, wenn die KI das Foto falsch gelesen hat oder nichts erkennen konnte. Es
    entsteht ein neuer Vorschlag mit dieser Eingabe; die Fotos kommen als Kopie mit, das
    Lagerfach bleibt. Der alte wandert in den Papierkorb (wie bei `discard`), samt allem,
    was für ihn geladen wurde. `skip` nennt Stufen, die der neue Versuch auslässt (aus
    SKIPPABLE, z. B. ["mouser"]: dann füllen Recherche und KI alle Felder).
    ValueError, wenn die Eingabe fehlt, eine Stufe unbekannt ist oder der alte gerade
    vorbereitet wird.
    """
    skip = _checked_skip(skip)
    old = _idle(root, draft_id)
    raw = _checked_input(text)
    photos = _photo_copies(old)
    new = _create(root, raw, photos, RETRY_NOTE if photos else "", old.location, skip, old.target)
    discard(root, draft_id)
    return new


def restart(root: Path, draft_id: str, skip=()) -> Draft:
    """Fängt einen Vorschlag von vorn an; gibt den neuen zurück („Erneut vorbereiten ohne Mouser“).

    Anders als `requeue` bleibt nichts vom ersten Versuch stehen: Es entsteht ein neuer
    Vorschlag, der alte wandert samt allem Geladenen in den Papierkorb. Fotos und Lagerfach
    kommen mit. Hat die KI den Suchbegriff aus den Fotos gelesen, liest sie die Fotos noch
    einmal; ein getippter oder von Hand berichtigter Suchbegriff bleibt. `skip` nennt die
    Stufen, die der neue Versuch auslässt (aus SKIPPABLE, z. B. ["mouser"]: dann füllen
    Recherche und KI alle Felder).
    """
    skip = _checked_skip(skip)
    old = _idle(root, draft_id)
    photos = _photo_copies(old)
    read = names.clean((old.photo or {}).get("term"))
    if photos and (not old.input or read == old.input):
        raw, note = "", ""  # die erste Stufe liest die Fotos neu
    elif old.input:
        raw, note = old.input, RETRY_NOTE if photos else ""
    else:
        raise ValueError(photo.MISSING + " Bitte den Suchbegriff unten selbst eingeben.")
    new = _create(root, raw, photos, note, old.location, skip, old.target)
    discard(root, draft_id)
    return new


def _checked_skip(skip) -> tuple:
    unknown = sorted(set(skip) - set(SKIPPABLE))
    if unknown:
        raise ValueError(
            f"Diese Stufe lässt sich nicht überspringen: {', '.join(unknown)} "
            f"(möglich: {', '.join(SKIPPABLE)})."
        )
    return _clean_skip(list(skip))


def _idle(root: Path, draft_id: str) -> Draft:
    """Der Vorschlag, wenn gerade niemand daran arbeitet; sonst ValueError."""
    old = load(root, draft_id)
    if (old.folder / LOCK_FILE).exists() and not _lock_is_stale(old.folder / LOCK_FILE):
        raise ValueError("Der Vorschlag wird gerade vorbereitet. Bitte gleich noch einmal versuchen.")
    return old


def _photo_copies(old: Draft) -> list[tuple[str, bytes]]:
    """Die Fotos eines Vorschlags als (Dateiname, Inhalt), für den neuen Versuch."""
    photos = []
    for rel in (old.photo or {}).get("files", []):
        try:
            photos.append((Path(rel).name, old.folder.joinpath(*rel.split("/")).read_bytes()))
        except OSError:
            continue  # ein fehlendes Foto hält den neuen Versuch nicht auf
    return photos


def choose_candidate(root: Path, draft_id: str, number: str) -> Draft:
    """Übernimmt einen Treffer aus der Auswahlliste von Mouser in den Vorschlag (mouser.choose).

    Gespeichert wird damit noch nichts: Das Bauteil entsteht erst durch `save`. ValueError,
    wenn der Vorschlag noch vorbereitet wird oder es den Treffer nicht gibt.
    """
    folder = _folder(root, draft_id)
    if (folder / LOCK_FILE).exists() and not _lock_is_stale(folder / LOCK_FILE):
        raise ValueError("Der Vorschlag wird gerade vorbereitet.")
    ensure_reviewable(load(root, draft_id))
    doc = _read_doc(folder)
    doc["fields"] = doc.get("fields") if isinstance(doc.get("fields"), dict) else {}
    mouser.choose(doc, number, folder)
    doc["updated"] = _now()
    _write(folder, doc)
    return load(root, draft_id)


def process_pending(
    root: Path, cfg: dict | None = None, should_stop: Callable[[], bool] | None = None
) -> int:
    """Bereitet alle wartenden Entwürfe vor, den ältesten zuerst; gibt ihre Anzahl zurück."""
    done = 0
    for draft in pending(root):
        if should_stop is not None and should_stop():
            break
        if process(root, draft.id, cfg):
            done += 1
    return done


# ------------------------------------------------------------ Abschließen


def _remove_folder(folder: Path, base: Path) -> None:
    """Entfernt den Ordner eines Entwurfs, sobald darin nichts Wichtiges mehr liegt.

    Weg kommen nur leere Ordner und die Dateien, die Windows selbst anlegt. Bleibt etwas
    anderes übrig, bleibt der Ordner (ohne draft.yaml taucht er nirgends mehr auf).
    Danach verschwindet auch `_entwuerfe`, wenn es leer ist.
    """
    for path in folder.rglob("*"):
        if path.is_file() and path.name.lower() in _IGNORED_FILES:
            try:
                path.unlink()
            except OSError:
                pass
    subfolders = sorted(
        (path for path in folder.rglob("*") if path.is_dir()),
        key=lambda path: len(path.parts),
        reverse=True,
    )
    for path in [*subfolders, folder, base]:
        try:
            path.rmdir()  # gelingt nur bei einem leeren Ordner
        except OSError:
            if path in (folder, base):
                return


def finish(root: Path, draft_id: str, part_dir: Path, cfg: dict | None = None) -> list[str]:
    """Räumt die Dateien eines gespeicherten Entwurfs in das neue Bauteil und entfernt ihn.

    Gibt Fehlermeldungen zurück (leer = alles übernommen). Bleibt eine Datei zurück, zum
    Beispiel weil sie gerade geöffnet ist, bleibt auch der Entwurf mit ihr liegen.
    """
    draft = load(root, draft_id)
    errors = []
    for item in draft.files:
        source = draft.folder.joinpath(*item.path.split("/"))
        try:
            filesmod.add_file_from_path(part_dir, source, cfg, move=True)
        except (ValueError, OSError) as e:
            errors.append(f"{item.path}: {e}")
    if errors:
        return errors
    (draft.folder / DRAFT_FILE).unlink()
    _remove_folder(draft.folder, drafts_dir(root))
    return []


def _digest(path: Path) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def revise(
    root: Path,
    draft_id: str,
    data: dict,
    part_id: str | None = None,
    category: str | None = None,
    subcategory: str | None = None,
    cfg: dict | None = None,
    take_image: bool = True,
) -> tuple[Path, list[str]]:
    """Übernimmt einen geprüften Vorschlag in sein vorhandenes Bauteil; gibt (Ordner, Fehler) zurück.

    `data` sind die Felder wie bei parts.update_part, so wie Lukas sie bestätigt hat; nicht
    genannte Felder bleiben, wie sie sind. `part_id`, `category` und `subcategory` benennen
    um oder verschieben (None = bleibt); nach einem Umbenennen bleibt die alte Bezeichnung
    als Alias. Dateien des Vorschlags kommen dazu, außer es gibt sie im Bauteil schon mit
    demselben Inhalt. Ein neues Bild wird das Bauteilbild (`take_image`); das bisherige
    bleibt als foto-<n> erhalten. Nichts im Bauteil wird überschrieben oder gelöscht.
    ValueError, wenn der Vorschlag nicht fertig ist, kein Bauteil überarbeitet oder es das
    Bauteil nicht mehr gibt.
    """
    draft = load(root, draft_id)
    ensure_reviewable(draft)
    if not draft.target:
        raise ValueError("Dieser Vorschlag gehört zu keinem vorhandenen Bauteil.")
    pdir = partmod.find_part_dir(root, draft.target)
    if pdir is None:
        raise ValueError(
            f"Das Bauteil „{draft.target}“ gibt es nicht mehr. Der Vorschlag lässt sich nur noch "
            "verwerfen."
        )
    old_id = pdir.name
    new_id = names.clean(part_id) if part_id is not None else None
    pdir = partmod.move_part(root, old_id, new_id or None, category, subcategory)
    changes = dict(data)
    if pdir.name.lower() != old_id.lower() and "aliases" in changes:
        # move_part hat die alte Bezeichnung als Alias eingetragen; sie soll bleiben.
        aliases = [str(item).strip() for item in changes["aliases"] or []]
        if old_id.lower() not in (item.lower() for item in aliases):
            aliases.append(old_id)
        changes["aliases"] = [item for item in aliases if item.lower() != pdir.name.lower()]
    pdir = partmod.update_part(root, pdir.name, changes)

    present = {
        _digest(path) for path in pdir.rglob("*")
        if path.is_file() and path.name != "part.yaml"
    }
    errors, declined, new_image = [], False, ""
    for item in draft.files:
        source = draft.folder.joinpath(*item.path.split("/"))
        is_image = item.path == draft.image
        try:
            if _digest(source) in present:
                source.unlink()  # dieselbe Datei liegt schon im Bauteil
                continue
            if is_image and not take_image:
                declined = True  # bleibt im Vorschlag, der in den Papierkorb wandert
                continue
            added = filesmod.add_file_from_path(pdir, source, cfg, move=True)
            if is_image:
                new_image = added.relative_to(pdir).as_posix()
        except (ValueError, OSError) as e:
            errors.append(f"{item.path}: {e}")
    if new_image:
        try:
            images.set_main_image(pdir, new_image)
        except ValueError as e:
            errors.append(str(e))
    if errors:
        return pdir, errors
    if declined:
        discard(root, draft_id)  # mit dem nicht übernommenen Bild, zum Zurückholen
    else:
        (draft.folder / DRAFT_FILE).unlink()
        _remove_folder(draft.folder, drafts_dir(root))
    return pdir, []


def ensure_reviewable(draft: Draft) -> None:
    """ValueError, solange ein Entwurf noch wartet oder vorbereitet wird."""
    if not draft.reviewable:
        raise ValueError(
            f"Der Vorschlag „{draft.title}“ wird noch vorbereitet ({STATUS_LABELS[draft.status]}). "
            "Gespeichert werden kann er, sobald er fertig ist."
        )


def save(
    root: Path,
    draft_id: str,
    category: str,
    part_id: str,
    data: dict,
    subcategory: str = "",
    cfg: dict | None = None,
) -> tuple[Path, list[str]]:
    """Legt aus einem geprüften Entwurf das Bauteil an und gibt (Ordner, Fehler) zurück.

    `data` sind die Felder wie bei parts.create_part, so wie Lukas sie bestätigt hat.
    Gibt es den Entwurf nicht mehr oder ist er noch nicht fertig, wird nichts angelegt.
    """
    ensure_reviewable(load(root, draft_id))
    part_dir = partmod.create_part(root, category, part_id, data, subcategory)
    return part_dir, finish(root, draft_id, part_dir, cfg)


def discard(root: Path, draft_id: str) -> Path:
    """Schiebt einen Entwurf in den Papierkorb des Lagers und gibt den Ort dort zurück.

    Während er gerade vorbereitet wird, geht das nicht (ValueError); wartende lassen sich
    verwerfen.
    """
    folder = _folder(root, draft_id)
    if (folder / LOCK_FILE).exists() and not _lock_is_stale(folder / LOCK_FILE):
        raise ValueError(
            "Der Vorschlag wird gerade vorbereitet und lässt sich erst danach verwerfen. "
            "Bitte gleich noch einmal versuchen."
        )
    try:
        target = trash.move_to_trash(root, folder)
    except OSError as e:
        raise ValueError(
            f"Der Vorschlag lässt sich nicht verwerfen. Ist eine Datei daraus geöffnet? ({e})"
        ) from e
    try:
        drafts_dir(root).rmdir()  # nur, wenn kein Entwurf mehr übrig ist
    except OSError:
        pass
    return target
