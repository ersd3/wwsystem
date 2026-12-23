"""Fotos als Eingabe für Vorschläge (Schritt 6 in KONZEPT.md §6d, D36).

Lukas fotografiert das Bauteil, seine Verpackung oder das Etikett der Händlertüte. Die Fotos
liegen im Ordner des Vorschlags unter images/. Diese Stufe läuft als erste: Die KI liest, was
auf den Fotos steht, und bildet daraus den Suchbegriff. Er wird zur Eingabe des Vorschlags;
danach laufen die übrigen Stufen wie bei einer getippten Eingabe.

Ergebnis im Abschnitt `photo` von draft.yaml:

    files       Fotos, relativ zum Ordner des Vorschlags (z. B. images/foto-1.jpg)
    read        was die KI gelesen hat, wörtlich, Zeile für Zeile
    term        der Suchbegriff daraus (leer, wenn nichts zu erkennen war)
    seen        was auf dem Foto zu sehen ist, in wenigen Worten
    confidence  high | medium | low (Selbsteinschätzung der KI)
    note        z. B. „Auf den Fotos war keine Beschriftung zu erkennen.“

Was die KI liest, ist nicht belegt: Die Bezeichnung trägt die Herkunft „von der KI aus dem
Foto gelesen“ (kind photo), und die Prüfseite zeigt Foto und gelesenen Text nebeneinander.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
from pathlib import Path

from . import llm, lmstudio

PHOTO_DIR = "images"
MAX_PHOTOS = 4
MAX_BYTES = 15 * 1024 * 1024
MAX_TERM_LENGTH = 200  # wie drafts.MAX_INPUT_LENGTH
NO_AI = "Ohne KI lässt sich das Foto nicht auswerten (config.yaml, Abschnitt llm)."
NOTHING_READ = "Auf den Fotos war keine Bezeichnung zu erkennen. Du kannst den Suchbegriff unten selbst eingeben."
MISSING = "Die Fotos des Vorschlags fehlen."

SYSTEM = """Du hilfst, elektronische Bauteile in einem privaten Lager zu erfassen.
Du bekommst ein oder mehrere Fotos desselben Bauteils: das Bauteil selbst, seine Verpackung
oder das Etikett einer Händlertüte.
- gelesen: jede Beschriftung, die auf den Fotos zu lesen ist, wörtlich, eine Zeile je Eintrag
  (Aufdruck auf dem Bauteil, Text auf der Platine, Etikett). Nichts ergänzen, nichts raten;
  was unleserlich ist, weglassen.
- suchbegriff: womit sich das Bauteil bei einem Händler oder im Netz suchen lässt. Bevorzugt
  die Hersteller-Teilenummer oder Bestellnummer vom Etikett oder Aufdruck; bei Modulen die
  Bezeichnung auf der Platine. Steht keine Bezeichnung da, eine kurze Benennung, aber nur
  wenn du das Bauteil sicher erkennst (z. B. "Raspberry Pi Pico"). Sonst leer.
- gesehen: in wenigen Worten auf Deutsch, was zu sehen ist (z. B. "Transistor im
  TO-220-Gehäuse", "Etikett einer Händlertüte").
- sicherheit: wie sicher du dir beim Suchbegriff bist."""

QUESTION = "Was steht auf den Fotos, und mit welchem Suchbegriff findet man dieses Bauteil?"

SCHEMA = {
    "type": "object",
    "properties": {
        "gelesen": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
        "suchbegriff": {"type": "string"},
        "gesehen": {"type": "string"},
        "sicherheit": {"type": "string", "enum": ["hoch", "mittel", "gering"]},
    },
    "required": ["gelesen", "suchbegriff", "gesehen", "sicherheit"],
    "additionalProperties": False,
}
CONFIDENCES = {"hoch": "high", "mittel": "medium", "gering": "low"}

# Abschnitt `photo` in draft.yaml: Schlüssel und leere Werte.
EMPTY = {
    "files": [],
    "read": [],
    "term": "",
    "seen": "",
    "confidence": "",
    "model": "",
    "at": "",
    "seconds": 0.0,
    "note": "",
}

# Bildformate, die die Modelle lesen: erkannt am Anfang der Datei, nicht am Namen.
_FORMATS = (
    (b"\xff\xd8\xff", "jpg", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "png", "image/png"),
)


def detect(data: bytes) -> tuple[str, str] | None:
    """(Endung, MIME-Typ) eines Bildes nach seinem Inhalt; None, wenn es kein lesbares Format ist."""
    for magic, ext, mime in _FORMATS:
        if data.startswith(magic):
            return ext, mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    return None


def check(photos: list[tuple[str, bytes]]) -> list[tuple[str, bytes]]:
    """Prüft hochgeladene Fotos und gibt sie als (Dateiname im Vorschlag, Inhalt) zurück.

    ValueError mit einem Grund für Lukas: kein Foto, zu viele, zu groß oder kein Bild.
    """
    photos = [(name, data) for name, data in photos if data]
    if not photos:
        raise ValueError("Bitte mindestens ein Foto aufnehmen oder auswählen.")
    if len(photos) > MAX_PHOTOS:
        raise ValueError(f"Höchstens {MAX_PHOTOS} Fotos je Vorschlag.")
    named = []
    for number, (name, data) in enumerate(photos, start=1):
        shown = name or f"Foto {number}"
        if len(data) > MAX_BYTES:
            raise ValueError(f"{shown} ist größer als {MAX_BYTES // (1024 * 1024)} MB.")
        kind = detect(data)
        if kind is None:
            raise ValueError(
                f"{shown} ist kein Foto, das sich auswerten lässt (möglich sind JPEG, PNG und WebP)."
            )
        named.append((f"foto-{number}.{kind[0]}", data))
    return named


def clean(raw) -> dict:
    """Abschnitt `photo` aus draft.yaml: nur bekannte Schlüssel mit passender Art."""
    raw = raw if isinstance(raw, dict) else {}
    result = copy.deepcopy(EMPTY)
    for item in raw.get("files") if isinstance(raw.get("files"), list) else []:
        path = str(item or "").replace("\\", "/")
        pieces = path.split("/")
        if path and ".." not in pieces and not path.startswith("/") and path not in result["files"]:
            result["files"].append(path)
    del result["files"][MAX_PHOTOS:]
    result["read"] = llm.clean_list(raw.get("read"), 20)
    for key in ("term", "seen", "model", "at", "note"):
        result[key] = llm.clean_text(raw.get(key))
    result["confidence"] = raw.get("confidence") if raw.get("confidence") in CONFIDENCES.values() else ""
    try:
        result["seconds"] = round(float(raw.get("seconds") or 0), 1)
    except (TypeError, ValueError):
        result["seconds"] = 0.0
    return result


def read(settings: llm.LlmSettings, images: list[tuple[str, bytes]]) -> dict:
    """Fragt die KI, was auf den Fotos steht; `images` sind (MIME-Typ, Inhalt)."""
    answer, info = llm.chat_json(settings, SYSTEM, QUESTION, SCHEMA, "foto", images=images)
    return {
        "read": llm.clean_list(answer.get("gelesen"), 20),
        "term": llm.clean_text(answer.get("suchbegriff"))[:MAX_TERM_LENGTH].strip(),
        "seen": llm.clean_text(answer.get("gesehen")),
        "confidence": CONFIDENCES.get(answer.get("sicherheit"), ""),
        "model": info["model"],
        "seconds": info["seconds"],
        "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def stage(root: Path, doc: dict, cfg: dict, step) -> None:
    """Erste Stufe für drafts.STAGES: aus den Fotos den Suchbegriff bilden.

    Hat der Vorschlag keine Fotos oder schon eine Eingabe (getippt oder beim letzten Mal
    gelesen), passiert nichts. Ohne eingerichtete KI bleibt die Eingabe leer; der Vorschlag ist
    dann trotzdem fertig, mit den Fotos und einem Hinweis.
    """
    section = doc.get("photo") if isinstance(doc.get("photo"), dict) else None
    if not section or not section.get("files") or str(doc.get("input") or "").strip():
        return
    section = clean(section)
    doc["photo"] = section
    settings = llm.LlmSettings.from_config(cfg)
    if settings is None:
        section["note"] = NO_AI
        return
    folder = getattr(step, "folder", None)
    images = []
    for rel in section["files"]:
        try:
            data = folder.joinpath(*rel.split("/")).read_bytes()
        except (OSError, AttributeError):
            continue
        kind = detect(data)
        if kind is not None:
            images.append((kind[1], data))
    if not images:
        section["note"] = MISSING
        return
    lmstudio.ensure_loaded(settings.model, settings.base_url, cfg, step)
    step("Die KI liest das Foto …" if len(images) == 1 else f"Die KI liest die {len(images)} Fotos …")
    section.update(read(settings, images))
    if section["term"]:
        doc["input"] = section["term"]
        section["note"] = ""
    else:
        section["note"] = NOTHING_READ
