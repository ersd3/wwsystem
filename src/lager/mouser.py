"""Mouser als Datenquelle für Vorschläge (Stufe 3 in KONZEPT.md §6d, D35).

Einstellung in config.yaml: `mouser.api_key` (Search API, kostenlos; nur in der eigenen
config.yaml, nie in Git). Ohne Schlüssel überspringt die Stufe Mouser mit einem Hinweis.

Was die Stufe tut (Ergebnis im Abschnitt `mouser` von draft.yaml):

1. Genaue Suche nach der Bestellnummer: mit der Eingabe und ihren Wörtern, die wie eine
   Bestellnummer aussehen. Passt genau ein Teil, wird es übernommen (`match: exact`):
   Bezeichnung, Hersteller, Beschreibung mit der Herkunft „von Mouser“, dazu das Datenblatt.
   Ähnliche Treffer der Stichwortsuche stehen darunter, falls Lukas ein anderes meinte.
2. Sonst eine Auswahlliste (`match: choice`): genaue Treffer zu den Suchbegriffen der KI
   zuerst, dahinter Treffer der Stichwortsuche. Übernommen wird davon nichts, bis Lukas einen
   Treffer antippt (`choose`). Die Stichwortsuche von Mouser ist unscharf (Test vom
   2026-12-04); deshalb bleiben nur Treffer, in deren Bestellnummer oder Beschreibung ein
   Suchbegriff als Ganzes vorkommt (`_relevant`).
3. Module, No-Name-Ware und Standardbauteile (Einordnung der KI) sucht die Stufe nur genau:
   Mouser führt sie meist nicht und liefert sonst fremde Treffer. Sie gehen an die Recherche.

Ein Suchbegriff der KI wählt nie von selbst ein Teil aus: Die KI könnte eine andere Variante
genannt haben. Ist Mouser nicht erreichbar, steht das als Hinweis im Vorschlag; die übrigen
Stufen laufen weiter.

Alle Anfragen laufen über `_post`; die Tests ersetzen nur diese Funktion. Der Schlüssel steht
in der Adresse der Anfrage, deshalb nennt keine Fehlermeldung die Adresse.
"""
from __future__ import annotations

import copy
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import images, llm, names, research, websearch

NAME = "Mouser"
API = "https://api.mouser.com/api/v1/search"
TIMEOUT = 30
MAX_CANDIDATES = 8
MAX_OWN_TERMS = 3  # genaue Suchen mit der Eingabe
MAX_AI_TERMS = 4  # genaue Suchen mit den Suchbegriffen der KI
MATCHES = ("exact", "choice", "chosen", "none")
NOT_CONFIGURED = "Mouser ist nicht eingerichtet (config.yaml: mouser.api_key)."
NOTHING_FOUND = "Mouser kennt dazu kein passendes Teil."
SKIP_KEY = "mouser"  # Eintrag in `skip` von draft.yaml: diese Stufe auslassen (D39)
SKIPPED = "Mouser wurde bei diesem Vorschlag auf deinen Wunsch übersprungen."
ONLY_EXACT = (
    "Module, No-Name-Ware und Standardbauteile führt Mouser meist nicht; gesucht wurde nur "
    "die genaue Bestellnummer."
)

# Abschnitt `mouser` in draft.yaml: Schlüssel und leere Werte.
EMPTY = {
    "at": "",
    "terms": [],  # womit genau gesucht wurde
    "match": "",  # exact = übernommen | choice = Auswahlliste | chosen = von Lukas gewählt | none
    "selected": "",  # Mouser-Nummer des übernommenen Treffers
    "candidates": [],  # [{number, mouser_number, manufacturer, description, category, url, datasheet_url, exact}]
    "total": 0,  # Treffer der Stichwortsuche insgesamt
    "datasheet": None,  # {url, file}, wenn das Datenblatt geladen wurde
    "image": None,  # {url, file}, wenn das Produktbild von Mouser geladen wurde
    "note": "",
}
_CANDIDATE_TEXT = ("number", "mouser_number", "manufacturer", "description", "category")


class MouserError(Exception):
    """Mouser ist nicht erreichbar oder lehnt die Anfrage ab. Text auf Deutsch."""

    for_user = True


def api_key(cfg: dict | None) -> str:
    section = (cfg or {}).get("mouser") or {}
    if not isinstance(section, dict):
        return ""
    return str(section.get("api_key") or "").strip()


def configured(cfg: dict | None) -> bool:
    return bool(api_key(cfg))


# ------------------------------------------------------------------ Netz


def _post(path: str, body: dict, key: str, timeout: float) -> dict:
    """Die einzige Stelle, die zu Mouser geht."""
    request = urllib.request.Request(
        f"{API}/{path}?apiKey={urllib.parse.quote(key)}",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _call(path: str, body: dict, key: str) -> dict:
    """Fragt Mouser und gibt den Abschnitt SearchResults zurück; MouserError mit einem Grund für Lukas.

    Eine abgebrochene Verbindung wird einmal wiederholt (kam im Test vor).
    """
    data = None
    for attempt in (1, 2):
        try:
            data = _post(path, body, key, TIMEOUT)
            break
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise MouserError("Mouser lehnt den Schlüssel ab.") from None
            if e.code == 429:
                raise MouserError("Mouser meldet zu viele Anfragen; bitte später noch einmal.") from None
            raise MouserError(f"Mouser antwortet mit einem Fehler (HTTP {e.code}).") from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            if attempt == 2:
                reason = getattr(e, "reason", None) or type(e).__name__
                raise MouserError(f"Mouser ist nicht erreichbar ({reason}).") from None
    errors = (data or {}).get("Errors") if isinstance(data, dict) else None
    if errors:
        first = errors[0] if isinstance(errors[0], dict) else {}
        message = llm.clean_text(first.get("Message")) or "unbekannter Fehler"
        raise MouserError(f"Mouser meldet: {message}")
    results = data.get("SearchResults") if isinstance(data, dict) else None
    return results if isinstance(results, dict) else {}


def _safe_url(url) -> str:
    url = str(url or "").strip()
    return url if url.lower().startswith(("http://", "https://")) else ""


def _candidate(raw) -> dict | None:
    """Ein Teil aus der Antwort von Mouser, nur die Angaben, die der Vorschlag braucht."""
    if not isinstance(raw, dict):
        return None
    number = llm.clean_text(raw.get("ManufacturerPartNumber"))
    if not number:
        return None
    return {
        "number": number,
        "mouser_number": llm.clean_text(raw.get("MouserPartNumber")),
        "manufacturer": llm.clean_text(raw.get("Manufacturer")),
        "description": llm.clean_text(raw.get("Description")),
        "category": llm.clean_text(raw.get("Category")),
        "url": _safe_url(raw.get("ProductDetailUrl")),
        "datasheet_url": _safe_url(raw.get("DataSheetUrl")),
        "image_url": _safe_url(raw.get("ImagePath")),  # Produktbild
        "exact": False,
    }


def _parts(results: dict) -> list[dict]:
    found = (_candidate(raw) for raw in results.get("Parts") or [])
    return [part for part in found if part is not None]


def search_exact(key: str, number: str) -> list[dict]:
    """Teile, deren Bestellnummer genau so lautet (Hersteller- oder Mouser-Nummer)."""
    body = {"SearchByPartRequest": {"mouserPartNumber": number, "partSearchOptions": "Exact"}}
    wanted = _compact(number)
    return [
        dict(part, exact=True)
        for part in _parts(_call("partnumber", body, key))
        if wanted in (_compact(part["number"]), _compact(part["mouser_number"]))
    ]


def search_keyword(key: str, term: str, records: int = 20) -> tuple[int, list[dict]]:
    """Stichwortsuche (unscharf): Trefferzahl insgesamt und die ersten Teile."""
    body = {
        "SearchByKeywordRequest": {
            "keyword": term,
            "records": records,
            "startingRecord": 0,
            "searchOptions": "",
            "searchWithYourSignUpLanguage": "",
        }
    }
    results = _call("keyword", body, key)
    try:
        total = int(results.get("NumberOfResult") or 0)
    except (TypeError, ValueError):
        total = 0
    return total, _parts(results)


# ------------------------------------------------------------------ Hilfen


def _compact(text) -> str:
    """Zum Vergleichen von Bestellnummern: Groß/Klein und Leerzeichen egal."""
    return "".join(str(text or "").split()).casefold()


def _alnum(text) -> str:
    """Nur Buchstaben und Ziffern, klein: „HW-130“ und „hw 130“ gelten als gleich."""
    return re.sub(r"[^0-9a-z]", "", str(text or "").casefold())


def own_terms(text: str) -> list[str]:
    """Die Eingabe und ihre Wörter, die wie eine Bestellnummer aussehen (mit Ziffer, ab 4 Zeichen)."""
    text = " ".join(str(text or "").split())
    wanted = [text, *names.number_words(text)]
    unique: dict[str, str] = {}
    for term in wanted:
        if term and _compact(term) not in unique:
            unique[_compact(term)] = term
    return list(unique.values())[:MAX_OWN_TERMS]


def _contains(text: str, needle: str) -> bool:
    """Steht `needle` in `text`, ohne mitten in einer Zahl oder einem Wort zu beginnen oder zu enden?

    „bc525“ steht so nicht in „3sbc5251k1“ (dort geht die Zahl weiter), „lm317“ aber in
    „lm317t“ und „irlz44“ in „irlz44npbf“: Nach der Nummer darf ein Buchstabe folgen. Vor
    einer Ziffer dürfen Buchstaben stehen („74hc595“ in „sn74hc595n“).
    """
    start = text.find(needle)
    while start >= 0:
        before = text[start - 1] if start else ""
        after = text[start + len(needle) : start + len(needle) + 1]
        inside_start = (before.isdigit() and needle[0].isdigit()) or (before.isalpha() and needle[0].isalpha())
        inside_end = after.isdigit() and needle[-1].isdigit()
        if not inside_start and not inside_end:
            return True
        start = text.find(needle, start + 1)
    return False


def _relevant(part: dict, terms: list[str]) -> bool:
    """Kommt ein Suchbegriff als Ganzes in Bestellnummer oder Beschreibung des Treffers vor?

    Die Stichwortsuche von Mouser liefert auch Teile, in deren Nummer die Zeichen nur
    zufällig stehen (für „bc525“ ein Relais 3SBC5251K1 und ein Kabel TOBC5-25-BLK). Trenn-
    zeichen in der Nummer bleiben deshalb stehen; verglichen wird der Begriff, wie er ist,
    und ohne seine Leer- und Trennzeichen („lm 317“ findet LM317T).
    """
    number = _compact(part["number"])
    description = " ".join(str(part["description"]).casefold().split())
    for term in terms:
        spaced = " ".join(str(term).casefold().split())
        for needle in {spaced, _compact(term), _alnum(term)}:
            if len(needle) >= 3 and (_contains(number, needle) or _contains(description, needle)):
                return True
    return False


def _same_part(a: dict, b: dict) -> bool:
    return _compact(a["number"]) == _compact(b["number"]) and _compact(a["manufacturer"]) == _compact(b["manufacturer"])


def _add(found: list[dict], parts: list[dict]) -> None:
    """Hängt neue Teile an; dasselbe Teil in anderer Verpackung zählt nur einmal."""
    for part in parts:
        if not any(_same_part(part, other) for other in found):
            found.append(part)


def clean(raw) -> dict:
    """Abschnitt `mouser` aus draft.yaml: nur bekannte Schlüssel mit passender Art."""
    raw = raw if isinstance(raw, dict) else {}
    result = copy.deepcopy(EMPTY)
    result["at"] = llm.clean_text(raw.get("at"))
    result["note"] = llm.clean_text(raw.get("note"))
    result["terms"] = llm.clean_list(raw.get("terms"), MAX_OWN_TERMS + MAX_AI_TERMS)
    result["match"] = raw.get("match") if raw.get("match") in MATCHES else ""
    result["selected"] = llm.clean_text(raw.get("selected"))
    try:
        result["total"] = max(0, int(raw.get("total") or 0))
    except (TypeError, ValueError):
        result["total"] = 0
    for item in raw.get("candidates") or []:
        if not isinstance(item, dict) or not llm.clean_text(item.get("number")):
            continue
        candidate = {key: llm.clean_text(item.get(key)) for key in _CANDIDATE_TEXT}
        candidate["url"] = _safe_url(item.get("url"))
        candidate["datasheet_url"] = _safe_url(item.get("datasheet_url"))
        candidate["image_url"] = _safe_url(item.get("image_url"))
        candidate["exact"] = item.get("exact") is True
        result["candidates"].append(candidate)
    del result["candidates"][MAX_CANDIDATES:]
    sheet = raw.get("datasheet")
    if isinstance(sheet, dict) and _safe_url(sheet.get("url")) and llm.clean_text(sheet.get("file")):
        result["datasheet"] = {"url": _safe_url(sheet["url"]), "file": llm.clean_text(sheet["file"])}
    picture = raw.get("image")
    if isinstance(picture, dict) and _safe_url(picture.get("url")) and llm.clean_text(picture.get("file")):
        result["image"] = {"url": _safe_url(picture["url"]), "file": llm.clean_text(picture["file"])}
    return result


def selected(section: dict | None) -> dict | None:
    """Der übernommene Treffer eines Abschnitts `mouser`, sonst None."""
    section = section if isinstance(section, dict) else {}
    if section.get("match") not in ("exact", "chosen"):
        return None
    for candidate in section.get("candidates") or []:
        if isinstance(candidate, dict) and candidate.get("mouser_number") == section.get("selected"):
            return candidate
    return None


# ------------------------------------------------------------------ Übernehmen


def _value(field) -> object:
    return field.get("value") if isinstance(field, dict) else None


def _has_pdf(doc: dict) -> bool:
    files = doc.get("files") if isinstance(doc.get("files"), list) else []
    return any(isinstance(f, dict) and str(f.get("path") or "").lower().endswith(".pdf") for f in files)


def apply(doc: dict, part: dict, folder: Path | None, step=None) -> None:
    """Übernimmt einen Treffer in die Felder: Bezeichnung, Hersteller, Beschreibung.

    Herkunft „von Mouser“ mit dem Link zur Produktseite. Die bisherige Bezeichnung (aus der
    Eingabe oder von der KI) bleibt als Alias auffindbar. Das Datenblatt wird geladen, wenn
    der Vorschlag noch kein PDF hat, dazu das Produktbild als Bauteilbild (images/bild.*).
    """
    fields = doc.setdefault("fields", {})
    source = {"kind": "api", "name": NAME}
    if part.get("url"):
        source["url"] = part["url"]

    old = fields.get("part") if isinstance(fields.get("part"), dict) else {}
    old_part = str(_value(old) or "").strip()
    old_kind = str((old.get("source") or {}).get("kind") or "") if isinstance(old.get("source"), dict) else ""
    for field, value in (("part", part["number"]), ("manufacturer", part["manufacturer"]), ("name", part["description"])):
        if value:
            fields[field] = {"value": value, "source": dict(source)}

    current = fields.get("aliases") if isinstance(fields.get("aliases"), dict) else {}
    aliases = [a for a in _value(current) or [] if isinstance(a, str)]
    kept = [a for a in aliases if _compact(a) != _compact(part["number"])]
    if old_part and _compact(old_part) != _compact(part["number"]):
        if all(_compact(old_part) != _compact(a) for a in kept):
            kept.append(old_part)
    if kept != aliases:
        alias_source = current.get("source") if aliases and isinstance(current.get("source"), dict) else {}
        if not aliases and old_kind in ("input", "ai", "photo"):
            alias_source = {"kind": old_kind}
        fields["aliases"] = {"value": kept, "source": alias_source if kept else {}}

    section = doc.get("mouser") if isinstance(doc.get("mouser"), dict) else {}
    _load_image(doc, part, folder, step, section)
    _load_datasheet(doc, part, folder, step, section)


def _load_image(doc: dict, part: dict, folder: Path | None, step, section: dict) -> None:
    """Lädt das Produktbild von Mouser als Bauteilbild in den Vorschlag (images/bild.<Endung>).

    Ein Bauteilbild, das nicht von Mouser stammt (von Hand dazugelegt), bleibt. Das Bild eines
    früher gewählten Treffers wird ersetzt. Ein Fehler hält nichts auf.
    """
    url = part.get("image_url")
    if not url or folder is None:
        return
    files = doc.setdefault("files", [])
    main = f"{images.IMAGE_DIR}/{images.MAIN_STEM}."
    present = [f for f in files if isinstance(f, dict) and str(f.get("path") or "").startswith(main)]
    ours = [f for f in present if isinstance(f.get("source"), dict) and f["source"].get("name") == NAME]
    if len(ours) != len(present):
        return
    if any(f["source"].get("url") == url for f in ours):
        return  # dasselbe Bild liegt schon da
    try:
        ext, data = websearch.fetch_image(url)
    except websearch.WebError as e:
        if step is not None:
            step(f"Produktbild von Mouser nicht geladen ({e})")
        return
    for old in ours:
        folder.joinpath(*str(old["path"]).split("/")).unlink(missing_ok=True)
        files.remove(old)
    name = f"{main}{ext}"
    (folder / images.IMAGE_DIR).mkdir(exist_ok=True)
    folder.joinpath(*name.split("/")).write_bytes(data)
    files.append({"path": name, "source": {"kind": "api", "name": NAME, "url": url}})
    section["image"] = {"url": url, "file": name}


def _load_datasheet(doc: dict, part: dict, folder: Path | None, step, section: dict) -> None:
    url = part.get("datasheet_url")
    if not url or folder is None or _has_pdf(doc):
        return
    if step is not None:
        step(f"Lade Datenblatt von Mouser: {url}")
    try:
        page = websearch.fetch(url)
    except websearch.WebError as e:
        if step is not None:
            step(f"Datenblatt von Mouser nicht geladen ({e})")
        return
    if page.kind != "pdf":
        if step is not None:
            step("Der Datenblatt-Link von Mouser führt nicht zu einem PDF.")
        return
    name = research._datasheet_name(page.url, folder)
    (folder / name).write_bytes(page.data)
    doc.setdefault("files", []).append({"path": name, "source": {"kind": "api", "name": NAME, "url": url}})
    section["datasheet"] = {"url": url, "file": name}


def choose(doc: dict, number: str, folder: Path | None) -> dict:
    """Lukas hat einen Treffer der Auswahlliste gewählt: übernehmen. ValueError, wenn es ihn nicht gibt."""
    section = doc.get("mouser") if isinstance(doc.get("mouser"), dict) else {}
    wanted = _compact(number)
    for candidate in section.get("candidates") or []:
        if isinstance(candidate, dict) and wanted and wanted in (
            _compact(candidate.get("mouser_number")), _compact(candidate.get("number"))
        ):
            section.update({"match": "chosen", "selected": candidate.get("mouser_number") or ""})
            doc["mouser"] = section
            apply(doc, clean({"candidates": [candidate]})["candidates"][0], folder)
            return candidate
    raise ValueError(f"Der Treffer „{number}“ steht nicht in der Auswahlliste von Mouser.")


# ------------------------------------------------------------------ Stufe


def _search(doc: dict, key: str, result: dict, step) -> None:
    text = " ".join(str(doc.get("input") or "").split())
    ai = doc.get("ai") if isinstance(doc.get("ai"), dict) else {}
    kind = ai.get("kind") or ""
    own = own_terms(text)
    known = {_compact(term) for term in own}
    ai_terms = []
    for term in ai.get("search_terms") or []:
        if isinstance(term, str) and term.strip() and _compact(term) not in known:
            known.add(_compact(term))
            ai_terms.append(" ".join(term.split()))
    only_exact = kind in ("module", "generic")
    ai_terms = [] if only_exact else ai_terms[:MAX_AI_TERMS]
    result["terms"] = own + ai_terms

    exact_own: list[dict] = []
    for term in own:
        step(f"Mouser: genaue Suche nach {term}")
        _add(exact_own, search_exact(key, term))
    candidates = list(exact_own)
    if len(exact_own) == 1:
        # Übernommen; ähnliche Treffer kommen trotzdem dazu, falls Lukas ein anderes meinte.
        result.update({"match": "exact", "selected": exact_own[0]["mouser_number"], "candidates": candidates})
        ai_terms = []
    for term in ai_terms:
        step(f"Mouser: genaue Suche nach {term} (Suchbegriff der KI)")
        _add(candidates, search_exact(key, term))
    if not only_exact:
        step(f"Mouser: Stichwortsuche nach {text}")
        try:
            total, parts = search_keyword(key, text)
            if not parts and ai_terms:
                step(f"Mouser: Stichwortsuche nach {ai_terms[0]}")
                total, parts = search_keyword(key, ai_terms[0])
        except MouserError:
            if result["match"] != "exact":
                raise
            total, parts = 0, []  # der genaue Treffer gilt auch ohne die Stichwortsuche
        result["total"] = total
        _add(candidates, [part for part in parts if _relevant(part, own + ai_terms)])
    result["candidates"] = candidates[:MAX_CANDIDATES]
    if result["match"] == "exact":
        return
    if result["candidates"]:
        result["match"] = "choice"
    else:
        result.update({"match": "none", "note": ONLY_EXACT if only_exact else NOTHING_FOUND})


def stage(root: Path, doc: dict, cfg: dict, step) -> None:
    """Stufe für drafts.STAGES: sucht bei Mouser; ein genauer Treffer wird übernommen.

    Steht `mouser` in `skip` des Vorschlags (Lukas hat „ohne Mouser“ gewählt), wird nicht
    gesucht: Recherche und KI füllen dann alle Felder.
    """
    skip = doc.get("skip") if isinstance(doc.get("skip"), list) else []
    if SKIP_KEY in skip:
        doc["mouser"] = dict(copy.deepcopy(EMPTY), note=SKIPPED)
        return
    key = api_key(cfg)
    if not key:
        doc["mouser"] = dict(copy.deepcopy(EMPTY), note=NOT_CONFIGURED)
        return
    result = dict(copy.deepcopy(EMPTY), at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    doc["mouser"] = result
    try:
        _search(doc, key, result, step)
    except MouserError as e:
        # Mouser hält einen Vorschlag nicht auf: Recherche und KI laufen weiter.
        result.update({"match": "", "selected": "", "candidates": [], "note": str(e)})
        step(str(e))
        return
    if result["match"] == "exact":
        apply(doc, result["candidates"][0], getattr(step, "folder", None), step)
