"""KI-Hilfe für Vorschläge (Stufe 2 in KONZEPT.md §6d): Suchbegriffe bilden und einordnen.

Die KI entscheidet nicht, welches Bauteil es ist, und füllt keine Felder. Ihre Antwort steht
im Vorschlag als Hinweis ohne Beleg (Abschnitt `ai` in draft.yaml). Auf der Seite „Vorschlag
prüfen“ kann Lukas einen Hinweis per Knopf in ein Feld übernehmen; dann ist es seine
Entscheidung. Die Suchbegriffe nutzen später die Suchen bei Händlern und im Netz; die Eingabe
selbst wird dort immer mitgesucht (Grundsatz 3).

Prompt und Schema stammen aus dem Probelauf (tools/probelauf.py, Aufgabe A), in dem alle
getesteten Modelle 10 bis 11 von 12 Eingaben richtig eingeordnet haben.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
from pathlib import Path

from . import categories as catmod
from . import llm, lmstudio, websearch
from . import root as rootmod

SYSTEM ="""Du hilfst, elektronische Bauteile in einem privaten Lager zu erfassen.
Aus der Eingabe bildest du Suchbegriffe für die Suche bei Bauteile-Händlern.
Regeln:
- Erfinde nichts. Behalte die Bezeichnung aus der Eingabe bei und ergänze höchstens übliche
  Schreibweisen derselben Hersteller-Teilenummer.
- Ändere nie eine Bezeichnung in ein anderes, ähnliches Bauteil.
- art: "haendlerteil" = ein bestimmtes Bauteil oder Board mit Hersteller-Teilenummer, das ein
  Händler führt; "modul" = Platine oder No-Name-Ware (z. B. Amazon, AliExpress); nenne dann
  unter hauptchips die Chips darauf, wenn du sie sicher kennst; "generisch" = Standardbauteil,
  das nur über seinen Wert bestimmt ist (z. B. Widerstand 10 kOhm).
- Unbekanntes bleibt leer. sicherheit sagt, wie sicher du dir bei der Einordnung bist."""

SCHEMA = {
    "type": "object",
    "properties": {
        "suchbegriffe": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
        "art": {"type": "string", "enum": ["haendlerteil", "modul", "generisch"]},
        "hauptchips": {"type": "array", "items": {"type": "string"}},
        "hersteller": {"type": "string"},
        "gehaeuse": {"type": "string"},
        "beschreibung": {"type": "string"},
        "sicherheit": {"type": "string", "enum": ["hoch", "mittel", "gering"]},
    },
    "required": ["suchbegriffe", "art", "hauptchips", "hersteller", "gehaeuse", "beschreibung", "sicherheit"],
    "additionalProperties": False,
}

# Antwort der KI (deutsch, wie im Probelauf) -> Werte in draft.yaml (englisch, D6).
KINDS = {"haendlerteil": "part", "modul": "module", "generisch": "generic"}
CONFIDENCES = {"hoch": "high", "mittel": "medium", "gering": "low"}
KIND_LABELS = {
    "part": "Händlerteil (bestimmtes Bauteil mit Hersteller-Teilenummer)",
    "module": "Modul oder No-Name-Ware",
    "generic": "Standardbauteil, nur über seinen Wert bestimmt",
}
CONFIDENCE_LABELS = {"high": "hoch", "medium": "mittel", "low": "gering"}
NOT_CONFIGURED = "Die KI ist nicht eingerichtet (config.yaml, Abschnitt llm)."

# Abschnitt `ai` in draft.yaml: Schlüssel und leere Werte.
EMPTY = {
    "model": "",
    "at": "",
    "seconds": 0.0,
    "search_terms": [],
    "kind": "",
    "main_chips": [],
    "manufacturer": "",
    "package": "",
    "description": "",
    "confidence": "",
    "note": "",
}


def clean(raw) -> dict:
    """Abschnitt `ai` aus draft.yaml: nur bekannte Schlüssel mit passender Art (von Hand änderbar)."""
    raw = raw if isinstance(raw, dict) else {}
    result = copy.deepcopy(EMPTY)
    for key in ("model", "at", "manufacturer", "package", "description", "note"):
        result[key] = llm.clean_text(raw.get(key))
    for key in ("search_terms", "main_chips"):
        result[key] = llm.clean_list(raw.get(key))
    try:
        result["seconds"] = round(float(raw.get("seconds") or 0), 1)
    except (TypeError, ValueError):
        result["seconds"] = 0.0
    result["kind"] = raw.get("kind") if raw.get("kind") in KIND_LABELS else ""
    result["confidence"] = raw.get("confidence") if raw.get("confidence") in CONFIDENCE_LABELS else ""
    return result


def classify(settings: llm.LlmSettings, text: str) -> dict:
    """Fragt die KI nach Suchbegriffen und Einordnung; gibt den Abschnitt `ai` zurück."""
    answer, info = llm.chat_json(settings, SYSTEM, text, SCHEMA, "einordnung")
    return clean(
        {
            "model": info["model"],
            "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "seconds": info["seconds"],
            "search_terms": answer.get("suchbegriffe"),
            "kind": KINDS.get(answer.get("art"), ""),
            "main_chips": answer.get("hauptchips"),
            "manufacturer": answer.get("hersteller"),
            "package": answer.get("gehaeuse"),
            "description": answer.get("beschreibung"),
            "confidence": CONFIDENCES.get(answer.get("sicherheit"), ""),
        }
    )


def stage(root: Path, doc: dict, cfg: dict, step) -> None:
    """Stufe für drafts.STAGES. Ohne eingerichtete KI nur ein Hinweis; ist sie nicht
    erreichbar, scheitert die Stufe mit einem verständlichen Grund (LlmError).

    Vorher lädt der Server das gewählte Modell, falls nötig (lmstudio.ensure_loaded).
    """
    settings = llm.LlmSettings.from_config(cfg)
    if settings is None:
        doc["ai"] = dict(copy.deepcopy(EMPTY), note=NOT_CONFIGURED)
        return
    lmstudio.ensure_loaded(settings.model, settings.base_url, cfg, step)
    step("Die KI bildet Suchbegriffe und ordnet das Bauteil ein …")
    doc["ai"] = classify(settings, str(doc.get("input") or ""))


# ------------------------------------------------------------------ Vorausfüllen (D34)
#
# Lukas, 2026-11-29: Die KI darf Bezeichnung, Kategorie, Unterkategorie, Beschreibung,
# Hersteller und Aliase vorausfüllen; Herkunft „Vorschlag der KI“ (kind ai), ohne Beleg.
# Belegte Werte (Recherche) und Werte von Schnittstellen haben Vorrang und bleiben. Die
# Notizen darf die KI frei formulieren (technische Daten, Funktionsweise): Sie sind das
# einzige Feld, für das „Nichts erfinden“ nicht gilt; sie tragen den Vermerk NOTES_HEADER.

NOTES_HEADER = "KI-Zusammenfassung, ohne Gewähr:"
MAX_DATASHEET_CHARS = 5000

SYSTEM_FILL = """Du füllst den Vorschlag für ein Bauteil in einem privaten Elektronik-Lager vor.
Lukas prüft alles, bevor es gespeichert wird.
Felder:
- bezeichnung: die übliche Bezeichnung; bei Händlerteilen die Hersteller-Teilenummer
  (z. B. "IRLZ44N"), bei Modulen die gängige Modulbezeichnung (z. B. "HW-130 Motor Shield").
  Ohne Zusätze wie Gehäuse oder Shop. Nie in ein anderes Bauteil ändern.
- kategorie: die id einer vorhandenen Kategorie aus der Liste; nur wenn keine passt, ein kurzer
  neuer Name.
- unterkategorie: eine vorhandene Unterkategorie dieser Kategorie aus der Liste, sonst leer;
  einen neuen Namen nur bei einer klaren Gruppe.
- beschreibung: kurz auf Deutsch, z. B. "MOSFET N-Kanal 55 V / 47 A, TO-220".
- hersteller: nur wenn sicher, sonst leer.
- aliase: weitere übliche Schreibweisen oder Bestellnummern desselben Bauteils, keine anderen.
Für diese Felder gilt: Nichts erfinden. Was du nicht sicher weißt, bleibt leer.
- notizen: frei formuliert auf Deutsch, in kurzen Zeilen: wichtige technische Daten
  (Spannungen, Ströme, Gehäuse, Pinbelegung), Funktionsweise, Hinweise zur Verwendung. Nutze
  vor allem den Text des Datenblatts, wenn er mitgegeben ist. Hier darfst du dein Wissen
  nutzen; Lukas weiß, dass es ohne Gewähr ist. Höchstens etwa 15 Zeilen."""

SCHEMA_FILL = {
    "type": "object",
    "properties": {
        "bezeichnung": {"type": "string"},
        "kategorie": {"type": "string"},
        "unterkategorie": {"type": "string"},
        "beschreibung": {"type": "string"},
        "hersteller": {"type": "string"},
        "aliase": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
        "notizen": {"type": "string"},
    },
    "required": ["bezeichnung", "kategorie", "unterkategorie", "beschreibung", "hersteller", "aliase", "notizen"],
    "additionalProperties": False,
}


def lager_categories(root: Path) -> list[dict]:
    """Kategorien des Lagers mit Anzeigename und Unterkategorien (aus Ordnern und categories.yaml)."""
    labels = {c["id"]: str(c.get("label") or c["id"]) for c in catmod.load(root)}
    found = []
    for folder in rootmod.visible_dirs(root):
        if rootmod.is_part_dir(folder):
            continue
        found.append({
            "id": folder.name,
            "label": labels.get(folder.name, folder.name),
            "subs": catmod.subcategories(root, folder.name),
        })
    return found


def _value(field: dict | None):
    return (field or {}).get("value") if isinstance(field, dict) else None


def _kind(field: dict | None) -> str:
    source = (field or {}).get("source") if isinstance(field, dict) else None
    return str((source or {}).get("kind") or "")


def _datasheet_text(doc: dict, folder: Path | None) -> str:
    sheet = None
    for section in ("mouser", "research"):  # das Datenblatt der Schnittstelle zuerst
        found = doc.get(section) if isinstance(doc.get(section), dict) else {}
        if isinstance(found.get("datasheet"), dict) and found["datasheet"].get("file"):
            sheet = found["datasheet"]
            break
    if not sheet or folder is None:
        return ""
    path = folder / str(sheet["file"])
    try:
        return websearch.pdf_to_text(path.read_bytes())[1][:MAX_DATASHEET_CHARS]
    except OSError:
        return ""


def _question(doc: dict, cats: list[dict], sheet: str) -> str:
    ai = doc.get("ai") if isinstance(doc.get("ai"), dict) else {}
    fields = doc.get("fields") if isinstance(doc.get("fields"), dict) else {}
    lines = [f"Eingabe: {doc.get('input')}"]
    photo = doc.get("photo") if isinstance(doc.get("photo"), dict) else {}
    if photo.get("read"):
        lines.append("Auf dem Foto des Bauteils gelesen: " + " | ".join(photo["read"]))
    if photo.get("seen"):
        lines.append(f"Auf dem Foto zu sehen: {photo['seen']}")
    if ai.get("search_terms"):
        lines.append(f"Suchbegriffe: {', '.join(ai['search_terms'])}")
    if ai.get("kind"):
        lines.append(f"Einordnung: {KIND_LABELS.get(ai['kind'], ai['kind'])}")
    origins = {"web": "Belegt aus dem Netz", "api": "Vom Händler (Mouser)"}
    for key, label in (("part", "Bezeichnung"), ("manufacturer", "Hersteller"), ("name", "Beschreibung")):
        if _kind(fields.get(key)) in origins and _value(fields.get(key)):
            lines.append(f"{origins[_kind(fields[key])]} – {label}: {_value(fields[key])}")
    mouser = doc.get("mouser") if isinstance(doc.get("mouser"), dict) else {}
    for candidate in mouser.get("candidates") or []:
        if (
            isinstance(candidate, dict)
            and mouser.get("match") in ("exact", "chosen")
            and candidate.get("mouser_number") == mouser.get("selected")
            and candidate.get("category")
        ):
            lines.append(f"Kategorie beim Händler: {candidate['category']}")
    lines.append("Vorhandene Kategorien (id: Name; Unterkategorien):")
    for c in cats:
        subs = ", ".join(c["subs"]) or "keine"
        lines.append(f"- {c['id']}: {c['label']}; {subs}")
    if sheet:
        lines.append(f"\nText aus dem Datenblatt (Anfang):\n{sheet}")
    return "\n".join(lines)


def _category_id(value: str, cats: list[dict]) -> str:
    """Eine vorhandene Kategorie über id oder Namen (Groß/Klein egal); sonst der neue Name."""
    wanted = value.strip().casefold()
    for c in cats:
        if wanted in (c["id"].casefold(), c["label"].casefold()):
            return c["id"]
    return value.strip()


def fill(doc: dict, answer: dict, cats: list[dict]) -> list[str]:
    """Übernimmt die Antwort in die Felder, ohne Belegtes oder Vorhandenes zu überschreiben.

    Gibt die gefüllten Felder zurück. Die Bezeichnung aus der Eingabe darf die KI ersetzen;
    die Eingabe kommt dann zu den Aliasen.
    """
    fields = doc.setdefault("fields", {})
    filled = []

    def put(field: str, value, replace_input: bool = False) -> None:
        current = fields.get(field)
        has_value = bool(_value(current))
        # Die Bezeichnung aus der Eingabe (getippt oder vom Foto gelesen) darf die KI ersetzen.
        if not value or (has_value and not (replace_input and _kind(current) in ("input", "photo"))):
            return
        fields[field] = {"value": value, "source": {"kind": "ai"}}
        filled.append(field)

    old_part = str(_value(fields.get("part")) or "")
    new_part = llm.clean_text(answer.get("bezeichnung"))
    put("part", new_part, replace_input=True)
    category = llm.clean_text(answer.get("kategorie"))
    put("category", _category_id(category, cats) if category else "")
    put("subcategory", llm.clean_text(answer.get("unterkategorie")))
    put("name", llm.clean_text(answer.get("beschreibung")))
    put("manufacturer", llm.clean_text(answer.get("hersteller")))

    part_now = str(_value(fields.get("part")) or "")
    current_aliases = _value(fields.get("aliases")) or []
    wanted = list(current_aliases) + llm.clean_list(answer.get("aliase"), 6)
    if old_part and old_part.casefold() != part_now.casefold():
        wanted.append(old_part)  # die ursprüngliche Eingabe bleibt auffindbar
    aliases = []
    for alias in wanted:
        if alias.casefold() != part_now.casefold() and alias.casefold() not in (a.casefold() for a in aliases):
            aliases.append(alias)
    if aliases != list(current_aliases):
        fields["aliases"] = {"value": aliases, "source": {"kind": "ai"}}
        filled.append("aliases")

    notes = str(answer.get("notizen") or "").strip()
    if notes and not _value(fields.get("notes")):
        fields["notes"] = {"value": f"{NOTES_HEADER}\n{notes}", "source": {"kind": "ai"}}
        filled.append("notes")
    return filled


def fill_stage(root: Path, doc: dict, cfg: dict, step) -> None:
    """Letzte Stufe: Die KI füllt die Felder vor (D34). Ohne eingerichtete KI: nichts."""
    settings = llm.LlmSettings.from_config(cfg)
    if settings is None:
        return
    cats = lager_categories(root)
    sheet = _datasheet_text(doc, getattr(step, "folder", None))
    step("Die KI füllt die Felder vor …")
    answer, _info = llm.chat_json(settings, SYSTEM_FILL, _question(doc, cats, sheet), SCHEMA_FILL, "ausfuellen")
    fill(doc, answer, cats)
