"""Websuche über eine eigene SearXNG-Instanz (JSON-Schnittstelle) und Lesen von Webseiten.

Einstellung in config.yaml: `websearch.searxng_url`, z. B. "http://127.0.0.1:8888". In der
settings.yml von SearXNG muss das Format json freigeschaltet sein (`search: formats: [html,
json]`), sonst antwortet sie mit 403. Öffentliche SearXNG-Instanzen sind dafür nicht gedacht.

Seiten aus Suchtreffern werden nur über http und https geladen und nie von Adressen im
eigenen Netz (z. B. 192.168.x.x, 127.0.0.1), auch nicht nach einer Weiterleitung: Ein
Suchtreffer soll den Server nicht dazu bringen, Geräte im Heimnetz abzurufen.

Alle Netzwerkzugriffe laufen über `_open`; die Tests ersetzen nur diese Funktion.
"""
from __future__ import annotations

import io
import ipaddress
import json
import logging
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser

from pypdf import PdfReader

from . import __version__
from .config import set_section_value

USER_AGENT = f"Lager/{__version__} (privates Bauteile-Lager)"
# pypdf meldet bei vielen Datenblättern Warnungen zu Schriften; sie helfen niemandem.
logging.getLogger("pypdf").setLevel(logging.ERROR)
SEARCH_TIMEOUT = 30
FETCH_TIMEOUT = 25
MAX_HTML_BYTES = 3 * 1024 * 1024
MAX_PDF_BYTES = 30 * 1024 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024


class WebError(Exception):
    """Suche oder Seite nicht erreichbar. Text auf Deutsch."""

    for_user = True


@dataclass(frozen=True)
class Hit:
    url: str
    title: str
    snippet: str


@dataclass(frozen=True)
class Page:
    url: str  # nach Weiterleitungen
    kind: str  # "html", "pdf" oder "text"
    title: str
    text: str  # lesbarer Text (bei PDF die ersten Seiten, siehe pdf_to_text)
    data: bytes  # Inhalt (für PDF zum Speichern)


def searxng_url(cfg: dict | None) -> str:
    section = (cfg or {}).get("websearch") or {}
    if not isinstance(section, dict):
        return ""
    return str(section.get("searxng_url") or "").strip().rstrip("/")


def set_searxng_url(cfg: dict, url: str, config_path) -> str:
    """Speichert die Adresse der SearXNG für alle (config.yaml und laufende Einstellung).

    Leer schaltet die Recherche ab. ValueError bei einer Adresse ohne http(s)://.
    """
    url = url.strip().rstrip("/")
    if url and not url.lower().startswith(("http://", "https://")):
        raise ValueError("Bitte eine Adresse mit http:// oder https:// eintragen.")
    set_section_value("websearch", "searxng_url", url, config_path)
    section = dict(cfg["websearch"]) if isinstance(cfg.get("websearch"), dict) else {}
    section["searxng_url"] = url
    cfg["websearch"] = section
    return url


# ------------------------------------------------------------------ Netz


class _SafeRedirects(urllib.request.HTTPRedirectHandler):
    """Folgt Weiterleitungen nur zu öffentlichen http(s)-Adressen."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_SafeRedirects)


def _open(url: str, timeout: float, accept: str):
    """Die einzige Stelle, die ins Netz geht. Gibt die geöffnete Antwort zurück."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    return _opener.open(request, timeout=timeout)


def check_public_url(url: str) -> None:
    """WebError, wenn die Adresse nicht http(s) ist oder ins eigene Netz zeigt."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise WebError(f"Nur http- und https-Adressen werden geladen: {url}")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except OSError as e:
        raise WebError(f"{parts.hostname} ist nicht auffindbar ({e}).") from e
    for info in infos:
        address = ipaddress.ip_address(info[4][0].split("%")[0])
        if not address.is_global:
            raise WebError(f"{parts.hostname} liegt im eigenen Netz und wird nicht geladen.")


# ------------------------------------------------------------------ Suchen


def search(base_url: str, query: str, limit: int = 8) -> list[Hit]:
    """Sucht über SearXNG; gibt die Treffer in ihrer Reihenfolge zurück (ohne Doppelte)."""
    url = f"{base_url}/search?" + urllib.parse.urlencode({"q": query, "format": "json"})
    try:
        with _open(url, SEARCH_TIMEOUT, "application/json") as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise WebError(
                "SearXNG lehnt die Suche ab (403). In ihrer settings.yml muss das Format json "
                "freigeschaltet sein: search: formats: [html, json]."
            ) from e
        raise WebError(f"SearXNG meldet einen Fehler ({e.code}).") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        reason = getattr(e, "reason", None) or e
        raise WebError(
            f"SearXNG ist unter {base_url} nicht erreichbar ({reason}). Läuft sie?"
        ) from e
    except ValueError as e:
        raise WebError("SearXNG hat keine lesbare Antwort geschickt.") from e
    hits, seen = [], set()
    for item in data.get("results", []) if isinstance(data, dict) else []:
        if not isinstance(item, dict):
            continue
        link = str(item.get("url") or "")
        if not link.startswith(("http://", "https://")) or link in seen:
            continue
        seen.add(link)
        hits.append(
            Hit(link, " ".join(str(item.get("title") or "").split()),
                " ".join(str(item.get("content") or "").split())[:400])
        )
        if len(hits) >= limit:
            break
    return hits


def check(base_url: str) -> str:
    """Für die Einstellungsseite: leer, wenn SearXNG sucht; sonst der Grund auf Deutsch."""
    try:
        search(base_url, "NE555 datasheet", limit=1)
    except WebError as e:
        return str(e)
    return ""


# ------------------------------------------------------------------ Lesen


class _TextParser(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head", "template"}
    BLOCK = {"p", "div", "br", "li", "tr", "td", "th", "h1", "h2", "h3", "h4", "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title: list[str] = []
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        if tag == "title":
            self._in_title = True
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title.append(data)
        elif not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> tuple[str, str]:
    """(Titel, lesbarer Text) einer HTML-Seite; Skripte und Stile fallen weg."""
    parser = _TextParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # noqa: BLE001 - kaputtes HTML: lesen, was bis dahin da war
        pass
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    text = "\n".join(line for line in lines if line)
    return " ".join("".join(parser.title).split()), text


PDF_PAGES = 6  # Hersteller und Art stehen auf den ersten Seiten eines Datenblatts


def pdf_to_text(data: bytes, max_pages: int = PDF_PAGES) -> tuple[str, str]:
    """(Titel, Text der ersten Seiten) eines PDF; leer, wenn es sich nicht lesen lässt.

    Manche Datenblätter sind eingescannte Bilder ohne Text; dann bleibt der Text leer und es
    gibt nichts zu belegen (eine Texterkennung gibt es nicht).
    """
    try:
        reader = PdfReader(io.BytesIO(data))
        title = str((reader.metadata or {}).get("/Title") or "") if reader.metadata else ""
        parts = []
        for page in reader.pages[:max_pages]:
            try:
                parts.append(page.extract_text() or "")
            except Exception:  # noqa: BLE001 - eine kaputte Seite: die anderen trotzdem lesen
                continue
    except Exception:  # noqa: BLE001 - verschlüsselt, kaputt oder kein echtes PDF
        return "", ""
    lines = (" ".join(line.split()) for line in "\n".join(parts).splitlines())
    text = "\n".join(line for line in lines if line)
    # Manche PDFs liefern statt Buchstaben nur Zeichennamen („/G72/G69/G88 …“): Die Schrift
    # lässt sich nicht übersetzen. So ein Text ist nicht lesbar und zählt als leer.
    glyphs = sum(len(m) for m in re.findall(r"/G\d+", text))
    if text and glyphs > len(text) / 3:
        text = ""
    return " ".join(title.split()), text


def fetch_image(url: str) -> tuple[str, bytes]:
    """Lädt ein Bild (JPEG, PNG oder WebP) und gibt (Endung, Inhalt) zurück; WebError bei Problemen.

    Was geladen wurde, wird am Inhalt geprüft, nicht am Namen oder an der Angabe des Servers.
    """
    from . import images  # hier, damit websearch ohne das Lager-Paket lesbar bleibt

    check_public_url(url)
    try:
        with _open(url, FETCH_TIMEOUT, "image/jpeg,image/png,image/webp;q=0.9,*/*;q=0.1") as response:
            data = response.read(MAX_IMAGE_BYTES + 1)
    except urllib.error.HTTPError as e:
        raise WebError(f"Die Seite antwortet mit Fehler {e.code}.") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise WebError(f"Die Seite ist nicht erreichbar ({getattr(e, 'reason', None) or e}).") from e
    if len(data) > MAX_IMAGE_BYTES:
        raise WebError(f"Das Bild ist größer als {MAX_IMAGE_BYTES // (1024 * 1024)} MB.")
    kind = images.detect(data)
    if kind is None:
        raise WebError("Die Datei ist kein Bild (JPEG, PNG oder WebP).")
    return kind[0], data


def fetch(url: str) -> Page:
    """Lädt eine Seite oder ein PDF (mit Größengrenze); WebError bei Problemen."""
    check_public_url(url)
    try:
        with _open(url, FETCH_TIMEOUT, "text/html,application/pdf;q=0.9,*/*;q=0.5") as response:
            final_url = response.geturl() if hasattr(response, "geturl") else url
            ctype = (response.headers.get("Content-Type") or "").lower()
            is_pdf = "pdf" in ctype or final_url.lower().split("?")[0].endswith(".pdf")
            limit = MAX_PDF_BYTES if is_pdf else MAX_HTML_BYTES
            data = response.read(limit + 1)
    except urllib.error.HTTPError as e:
        raise WebError(f"Die Seite antwortet mit Fehler {e.code}.") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise WebError(f"Die Seite ist nicht erreichbar ({getattr(e, 'reason', None) or e}).") from e
    if len(data) > limit:
        raise WebError(f"Die Datei ist größer als {limit // (1024 * 1024)} MB.")
    if is_pdf or data[:5] == b"%PDF-":
        if data[:5] != b"%PDF-":
            raise WebError("Die Datei ist kein PDF.")
        title, text = pdf_to_text(data)
        return Page(final_url, "pdf", title, text, data)
    charset = re.search(r"charset=([\w-]+)", ctype)
    try:
        text = data.decode(charset.group(1) if charset else "utf-8", "replace")
    except LookupError:
        text = data.decode("utf-8", "replace")
    if "html" in ctype or "<html" in text[:2000].lower():
        title, body = html_to_text(text)
        return Page(final_url, "html", title, body, b"")
    return Page(final_url, "text", "", text, b"")
