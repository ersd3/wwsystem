"""Recherche im Netz für Vorschläge (Stufe 5 in KONZEPT.md §6d), mit Belegprüfung.

Ablauf je Vorschlag:
1. Suchanfragen aus der Eingabe und den Suchbegriffen der KI (assist.py), über SearXNG.
2. Die KI wählt aus der nummerierten Trefferliste das Datenblatt und bis zu drei Seiten zum
   Lesen. Sie nennt nur Nummern; Adressen erfinden kann sie so nicht.
3. Das Datenblatt (PDF) wird in den Ordner des Vorschlags geladen, mit Herkunft (Link).
4. Die KI liest die Seiten und nennt je Feld einen Wert und die wörtliche Textstelle.
5. Belegprüfung ohne KI: Übernommen wird ein Wert nur, wenn die Textstelle in der geladenen
   Seite vorkommt und der Wert in der Textstelle. Sonst steht er unter „nicht übernommen“.
   Felder, die schon einen Wert haben (etwa aus der Eingabe), bleiben, wie sie sind.

Gefüllt werden bisher Hersteller und Beschreibung. Das Datenblatt (PDF, erste Seiten über
pypdf) wird zuerst gelesen; eingescannte PDFs ohne Text bringen keine Belege.
"""
from __future__ import annotations

import copy
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

from . import files as filesmod
from . import llm, websearch

MAX_HITS = 12
MAX_SOURCES = 3
MAX_TEXT_CHARS = 6000
NOT_CONFIGURED = "Die Websuche ist nicht eingerichtet (config.yaml: websearch.searxng_url)."
NO_AI = "Ohne KI gibt es keine Recherche (config.yaml, Abschnitt llm)."
NOT_NEEDED = "Nicht nötig: Hersteller, Beschreibung und Datenblatt kommen von einer Schnittstelle."

SYSTEM_PICK = """Du hilfst, zu einem elektronischen Bauteil verlässliche Quellen zu finden.
Du bekommst das gesuchte Bauteil und eine nummerierte Liste von Suchtreffern (Titel, Adresse,
Auszug). Wähle:
- datenblatt: die Nummer des Treffers, der am wahrscheinlichsten das Datenblatt genau dieses
  Bauteils als PDF ist, bevorzugt vom Hersteller; -1, wenn keiner passt.
- quellen: bis zu drei Nummern von Seiten mit Angaben zu genau diesem Bauteil (Hersteller,
  Händler, Produktseite). Keine Foren, keine Seiten zu anderen Bauteilen.
Wähle nur Nummern aus der Liste."""

SCHEMA_PICK = {
    "type": "object",
    "properties": {
        "datenblatt": {"type": "integer"},
        "quellen": {"type": "array", "items": {"type": "integer"}, "maxItems": MAX_SOURCES},
    },
    "required": ["datenblatt", "quellen"],
    "additionalProperties": False,
}

SYSTEM_READ = """Du liest Angaben zu einem elektronischen Bauteil aus dem Text einer Webseite.
Für jedes Feld gibst du den Wert und als beleg die wörtliche Stelle aus dem Text, auf der er
beruht, genau so geschrieben wie im Text. Steht ein Wert nicht im Text oder gehört der Text zu
einem anderen Bauteil, bleiben wert und beleg leer. Nichts schätzen, nichts ergänzen.
Felder:
- hersteller: die Firma, die das Bauteil herstellt.
- beschreibung: die Art des Bauteils in wenigen Worten, wie sie im Text steht (z. B.
  „N-Channel Power MOSFET“ oder „Lithium-Ionen-Lademodul“)."""

_FIELD = {
    "type": "object",
    "properties": {"wert": {"type": "string"}, "beleg": {"type": "string"}},
    "required": ["wert", "beleg"],
    "additionalProperties": False,
}
SCHEMA_READ = {
    "type": "object",
    "properties": {"passt": {"type": "boolean"}, "hersteller": _FIELD, "beschreibung": _FIELD},
    "required": ["passt", "hersteller", "beschreibung"],
    "additionalProperties": False,
}
# Feld der Antwort -> Feld im Vorschlag
FIELDS = {"hersteller": "manufacturer", "beschreibung": "name"}
FIELD_LABELS = {"manufacturer": "Hersteller", "name": "Beschreibung"}

EMPTY = {
    "at": "",
    "queries": [],
    "hits": [],  # [{url, title}]
    "datasheet": None,  # {url, file} oder None
    "read": [],  # [{url, title, accepted: [Feld, …]}]
    "rejected": [],  # [{field, value, url, reason}]
    "note": "",
}


# ------------------------------------------------------------------ Hilfen


def normalize(text: str) -> str:
    """Für die Belegprüfung: Groß/Klein, Leerzeichen, Anführungszeichen und Striche angeglichen."""
    text = unicodedata.normalize("NFKC", str(text or "")).casefold()
    text = re.sub(r"[‐-―−]", "-", text)
    text = re.sub(r"[‘’‚‛′]", "'", text)
    text = re.sub(r"[“”„‟″«»]", '"', text)
    return " ".join(text.split())


def verify(value: str, quote: str, source_text: str) -> str:
    """Belegprüfung: leer, wenn der Wert belegt ist; sonst der Grund auf Deutsch."""
    value_n, quote_n = normalize(value), normalize(quote)
    if not value_n:
        return "kein Wert"
    if len(quote_n) < 3:
        return "ohne Textstelle"
    if quote_n not in normalize(source_text):
        return "Textstelle steht nicht auf der Seite"
    if value_n not in quote_n:
        return "Wert steht nicht in der Textstelle"
    return ""


def _safe_url(url) -> str:
    url = str(url or "").strip()
    return url if url.lower().startswith(("http://", "https://")) else ""


def clean(raw) -> dict:
    """Abschnitt `research` aus draft.yaml: nur bekannte Schlüssel mit passender Art."""
    raw = raw if isinstance(raw, dict) else {}
    result = copy.deepcopy(EMPTY)
    result["at"] = llm.clean_text(raw.get("at"))
    result["note"] = llm.clean_text(raw.get("note"))
    result["queries"] = llm.clean_list(raw.get("queries"))
    result["hits"] = [
        {"url": _safe_url(h.get("url")), "title": llm.clean_text(h.get("title"))}
        for h in raw.get("hits") or [] if isinstance(h, dict) and _safe_url(h.get("url"))
    ][:MAX_HITS]
    ds = raw.get("datasheet")
    if isinstance(ds, dict) and _safe_url(ds.get("url")):
        result["datasheet"] = {"url": _safe_url(ds["url"]), "file": llm.clean_text(ds.get("file"))}
    result["read"] = [
        {
            "url": _safe_url(r.get("url")),
            "title": llm.clean_text(r.get("title")),
            "accepted": [f for f in r.get("accepted") or [] if f in FIELD_LABELS],
        }
        for r in raw.get("read") or [] if isinstance(r, dict) and _safe_url(r.get("url"))
    ]
    result["rejected"] = [
        {
            "field": r.get("field"),
            "value": llm.clean_text(r.get("value")),
            "url": _safe_url(r.get("url")),
            "reason": llm.clean_text(r.get("reason")),
        }
        for r in raw.get("rejected") or []
        if isinstance(r, dict) and r.get("field") in FIELD_LABELS and llm.clean_text(r.get("value"))
    ]
    return result


def _filled(field) -> bool:
    return isinstance(field, dict) and bool(str(field.get("value") or "").strip())


def _has_api_datasheet(doc: dict) -> bool:
    """Hat eine Schnittstelle (z. B. Mouser) schon ein Datenblatt in den Vorschlag gelegt?"""
    for item in doc.get("files") if isinstance(doc.get("files"), list) else []:
        source = item.get("source") if isinstance(item, dict) else None
        if (
            isinstance(source, dict)
            and source.get("kind") == "api"
            and str(item.get("path") or "").lower().endswith(".pdf")
        ):
            return True
    return False


def queries_for(doc: dict) -> list[str]:
    """Suchanfragen: Datenblatt zum ersten Suchbegriff, dazu Eingabe und Hauptchip."""
    text = " ".join(str(doc.get("input") or "").split())
    ai = doc.get("ai") if isinstance(doc.get("ai"), dict) else {}
    terms = [t for t in ai.get("search_terms") or [] if isinstance(t, str) and t.strip()]
    first = terms[0] if terms else text
    wanted = [f"{first} datasheet", text]
    chips = [c for c in ai.get("main_chips") or [] if isinstance(c, str) and c.strip()]
    if ai.get("kind") == "module" and chips:
        wanted.append(f"{chips[0]} datasheet")
    unique: dict[str, str] = {}
    for query in wanted:
        if query.strip() and query.casefold() not in unique:
            unique[query.casefold()] = query.strip()
    return list(unique.values())[:3]


def _datasheet_name(url: str, folder: Path) -> str:
    """Dateiname für das geladene Datenblatt: aus der Adresse, sonst „datenblatt.pdf“."""
    name = unquote(PurePosixPath(urlsplit(url).path).name)
    if not name.lower().endswith(".pdf"):
        name = "datenblatt.pdf"
    try:
        name = filesmod.safe_filename(name)
    except ValueError:
        name = "datenblatt.pdf"
    stem, number = Path(name).stem, 2
    while (folder / name).exists():
        name = f"{stem}-{number}.pdf"
        number += 1
    return name


# ------------------------------------------------------------------ Stufe


def _pick(settings, doc: dict, hits: list[websearch.Hit]) -> tuple[int, list[int]]:
    listing = "\n".join(
        f"{number}. {hit.title}\n   {hit.url}\n   {hit.snippet}" for number, hit in enumerate(hits)
    )
    ai = doc.get("ai") if isinstance(doc.get("ai"), dict) else {}
    terms = ", ".join(ai.get("search_terms") or [])
    question = f"Gesuchtes Bauteil: {doc.get('input')}"
    if terms:
        question += f" (Suchbegriffe: {terms})"
    answer, _info = llm.chat_json(settings, SYSTEM_PICK, f"{question}\n\nSuchtreffer:\n{listing}", SCHEMA_PICK, "quellen")
    datasheet = answer.get("datenblatt")
    datasheet = datasheet if isinstance(datasheet, int) and 0 <= datasheet < len(hits) else -1
    sources = []
    for number in answer.get("quellen") or []:
        if isinstance(number, int) and 0 <= number < len(hits) and number not in sources:
            sources.append(number)
    return datasheet, sources[:MAX_SOURCES]


def _read(settings, doc: dict, page: websearch.Page) -> dict:
    question = (
        f"Gesuchtes Bauteil: {doc.get('input')}\n\nText der Seite {page.url}"
        f"{f' ({page.title})' if page.title else ''}:\n{page.text[:MAX_TEXT_CHARS]}"
    )
    answer, _info = llm.chat_json(settings, SYSTEM_READ, question, SCHEMA_READ, "angaben")
    return answer


def stage(root: Path, doc: dict, cfg: dict, step) -> None:
    """Stufe für drafts.STAGES: sucht, lädt das Datenblatt, liest Quellen mit Belegprüfung."""
    settings = llm.LlmSettings.from_config(cfg)
    base = websearch.searxng_url(cfg)
    if settings is None or not base:
        doc["research"] = dict(copy.deepcopy(EMPTY), note=NO_AI if settings is None else NOT_CONFIGURED)
        return
    folder = step.folder  # Ordner des Vorschlags (drafts.Progress)
    fields = doc.setdefault("fields", {})
    # Was eine Schnittstelle (Mouser) schon geliefert hat, sucht die Recherche nicht noch
    # einmal: Sie füllt nur die Lücken (Grundsatz 3).
    missing = [f for f in FIELDS.values() if not _filled(fields.get(f))]
    have_sheet = _has_api_datasheet(doc)
    if not missing and have_sheet:
        doc["research"] = dict(copy.deepcopy(EMPTY), note=NOT_NEEDED)
        return
    result = dict(copy.deepcopy(EMPTY), at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    result["queries"] = queries_for(doc)

    hits: list[websearch.Hit] = []
    for query in result["queries"]:
        step(f"Suche im Netz: {query}")
        for hit in websearch.search(base, query):
            if all(hit.url != h.url for h in hits):
                hits.append(hit)
    hits = hits[:MAX_HITS]
    result["hits"] = [{"url": h.url, "title": h.title} for h in hits]
    if not hits:
        result["note"] = "Die Suche hat nichts gefunden."
        doc["research"] = result
        return

    step(f"Die KI wählt aus {len(hits)} Treffern Datenblatt und Quellen …")
    datasheet, sources = _pick(settings, doc, hits)
    if have_sheet:
        datasheet = -1  # das Datenblatt der Schnittstelle bleibt das einzige
    to_read = [hits[n] for n in sources] if missing else []
    loaded: dict[str, websearch.Page] = {}  # schon geladene Seiten (das Datenblatt)

    if datasheet >= 0:
        hit = hits[datasheet]
        step(f"Lade Datenblatt: {hit.url}")
        try:
            page = websearch.fetch(hit.url)
        except websearch.WebError as e:
            step(f"Nicht geladen: {hit.url} ({e})")
            page = None
        if page is not None and page.kind == "pdf":
            name = _datasheet_name(page.url, folder)
            (folder / name).write_bytes(page.data)
            files = doc.setdefault("files", [])
            files.append({"path": name, "source": {"kind": "web", "url": hit.url}})
            result["datasheet"] = {"url": hit.url, "file": name}
        if page is not None:
            # Das Datenblatt (oder die Seite an seiner Stelle) wird zuerst gelesen: Es ist die
            # verlässlichste Quelle. Ein PDF ohne Text (eingescannt) bringt keine Belege.
            loaded[hit.url] = page
            if missing:
                to_read = [hit] + [h for h in to_read if h.url != hit.url]
            if page.kind == "pdf" and not page.text.strip():
                step("Das Datenblatt enthält keinen lesbaren Text (vermutlich eingescannt).")

    for hit in to_read[: MAX_SOURCES + 1]:
        step(f"Die KI liest: {hit.url}")
        page = loaded.get(hit.url)
        if page is None:
            try:
                page = websearch.fetch(hit.url)
            except websearch.WebError as e:
                step(f"Nicht geladen: {hit.url} ({e})")
                continue
        if not page.text.strip():
            continue
        answer = _read(settings, doc, page)
        accepted = []
        for key, field in FIELDS.items():
            item = answer.get(key) if isinstance(answer.get(key), dict) else {}
            value = llm.clean_text(item.get("wert"))
            if not value:
                continue
            reason = verify(value, item.get("beleg", ""), page.text)
            if not reason and answer.get("passt") is False:
                reason = "die Seite gehört laut KI zu einem anderen Bauteil"
            current = fields.get(field) if isinstance(fields.get(field), dict) else {}
            if reason:
                result["rejected"].append({"field": field, "value": value, "url": hit.url, "reason": reason})
            elif not str(current.get("value") or "").strip():
                quote = " ".join(str(item.get("beleg")).split())
                fields[field] = {"value": value, "source": {"kind": "web", "url": hit.url, "quote": quote}}
                accepted.append(field)
        result["read"].append({"url": hit.url, "title": page.title or hit.title, "accepted": accepted})
    doc["research"] = result
