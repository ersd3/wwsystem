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

from . import llm, lmstudio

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
