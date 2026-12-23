"""Anbindung an ein lokales Sprachmodell über LM Studio (OpenAI-kompatible Schnittstelle).

Nur Standardbibliothek. Einstellungen in config.yaml unter `llm` (Vorlage: config.example.yaml):

    base_url: "http://127.0.0.1:1234/v1"   # LM Studio; bei Lukas Port 1235
    model: "meta/muse-glimmer"
    reasoning_effort: "low"                 # Denkstufe; "" = Standard des Modells
    timeout: 600                            # Sekunden je Anfrage

Ohne base_url gilt die KI als nicht eingerichtet; ohne model gilt Muse Glimmer. Welches Modell
gilt, lässt sich auf der Seite „KI und Websuche“ für alle ändern. Die Denkstufe „low“ ist die
Empfehlung aus dem Probelauf (KONZEPT.md §6d): etwa viermal so schnell, gleich gute Antworten.
Alle Anfragen laufen über `_post`; die Tests ersetzen nur diese eine Funktion und kommen so
nie ins Netz.
"""
from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import lmstudio
from .config import set_section_value
from .lmstudio import DEFAULT_MODEL

DEFAULT_REASONING = "low"
DEFAULT_TIMEOUT = 600.0
# Denkende Modelle schreiben vor der Antwort oft über 1000 Tokens; zu wenig Platz schneidet die
# Antwort ab (im Probelauf mit 1500 passiert).
MAX_TOKENS = 4000
# Was Modelle statt „leer“ gern hinschreiben (im Probelauf: Gemma). Wird zu "".
PLACEHOLDERS = {"unbekannt", "unknown", "n/a", "na", "-", "–", "none", "keine", "kein", "?"}


class LlmError(Exception):
    """Die KI ist nicht erreichbar oder hat unbrauchbar geantwortet. Text auf Deutsch."""

    for_user = True  # drafts.process zeigt den Text so, wie er ist


@dataclass(frozen=True)
class LlmSettings:
    base_url: str
    model: str
    reasoning_effort: str = DEFAULT_REASONING
    timeout: float = DEFAULT_TIMEOUT

    @classmethod
    def from_config(cls, cfg: dict | None) -> "LlmSettings | None":
        """Einstellungen aus config.yaml; None, wenn die KI nicht eingerichtet ist."""
        section = (cfg or {}).get("llm") or {}
        if not isinstance(section, dict):
            return None
        base_url = str(section.get("base_url") or "").strip().rstrip("/")
        # Ohne Angabe gilt das Standardmodell (Muse Glimmer, Wunsch von Lukas).
        model = str(section.get("model") or "").strip() or DEFAULT_MODEL
        if not base_url:
            return None
        effort = section.get("reasoning_effort", DEFAULT_REASONING)
        try:
            timeout = float(section.get("timeout") or DEFAULT_TIMEOUT)
        except (TypeError, ValueError):
            timeout = DEFAULT_TIMEOUT
        return cls(base_url, model, str(effort or "").strip(), timeout)


def _post(url: str, body: dict, timeout: float) -> dict:
    """Die einzige Stelle, die ins Netz geht (zu LM Studio, meist auf diesem PC)."""
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _http_detail(error: urllib.error.HTTPError) -> str:
    try:
        data = json.loads(error.read().decode("utf-8", "replace"))
    except (ValueError, OSError):
        return error.reason or ""
    detail = data.get("error") if isinstance(data, dict) else None
    if isinstance(detail, dict):
        detail = detail.get("message")
    return str(detail or error.reason or "")


def chat_json(
    settings: LlmSettings,
    system: str,
    user: str,
    schema: dict,
    name: str = "antwort",
    images: list[tuple[str, bytes]] | None = None,
) -> tuple[dict, dict]:
    """Fragt das Modell und verlangt eine Antwort nach JSON-Schema.

    `images` sind Bilder zur Frage als (MIME-Typ, Inhalt); das Modell muss Bilder lesen
    können. Gibt (Antwort, Angaben) zurück; Angaben: model, seconds, tokens. Fehler als
    LlmError.
    """
    content: str | list = user
    if images:
        content = [{"type": "text", "text": user}]
        for mime, data in images:
            url = f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
            content.append({"type": "image_url", "image_url": {"url": url}})
    body = {
        "model": settings.model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
        "temperature": 0.2,
        "max_tokens": MAX_TOKENS,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": name, "strict": True, "schema": schema},
        },
    }
    if settings.reasoning_effort:
        body["reasoning_effort"] = settings.reasoning_effort
    started = time.perf_counter()
    try:
        data = _post(f"{settings.base_url}/chat/completions", body, settings.timeout)
    except urllib.error.HTTPError as e:
        raise LlmError(f"LM Studio meldet einen Fehler ({e.code}): {_http_detail(e)}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        reason = getattr(e, "reason", None) or e
        raise LlmError(
            f"Die KI ist unter {settings.base_url} nicht erreichbar ({reason}). Läuft der "
            f"Server von LM Studio und ist das Modell {settings.model} geladen?"
        ) from e
    except ValueError as e:
        raise LlmError(f"LM Studio hat keine lesbare Antwort geschickt ({e}).") from e
    seconds = time.perf_counter() - started
    try:
        choice = data["choices"][0]
        content = choice["message"].get("content") or ""
    except (KeyError, IndexError, TypeError, AttributeError) as e:
        raise LlmError("LM Studio hat eine unerwartete Antwort geschickt.") from e
    if choice.get("finish_reason") == "length":
        raise LlmError(
            "Die Antwort der KI wurde abgeschnitten (zu lang nachgedacht). "
            "Eine niedrigere Denkstufe hilft (llm.reasoning_effort: low)."
        )
    try:
        answer = json.loads(content)
    except ValueError as e:
        raise LlmError("Die Antwort der KI ist kein gültiges JSON.") from e
    if not isinstance(answer, dict):
        raise LlmError("Die Antwort der KI hat nicht die verlangte Form.")
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    info = {
        "model": str(data.get("model") or settings.model),
        "seconds": round(seconds, 1),
        "tokens": int(usage.get("completion_tokens") or 0),
    }
    return answer, info


DEFAULT_BASE_URL = "http://127.0.0.1:1234/v1"  # Standard von LM Studio
REASONING_LEVELS = ("low", "")  # niedrig (empfohlen) oder Standard des Modells


def choose_model(cfg: dict, key: str, reasoning: str, config_path: Path) -> str:
    """Wählt das Modell für alle: schreibt es in config.yaml und in die laufende Einstellung.

    `cfg` ist die Einstellung des laufenden Servers (gilt damit sofort, auch für den
    Arbeiter). ValueError, wenn LM Studio das Modell nicht kennt. Steuert der Server LM
    Studio, wird das bisher gewählte Modell entladen, damit der Grafikspeicher frei wird.
    Gibt das bisherige Modell zurück.
    """
    key = key.strip()
    if not key:
        raise ValueError("Bitte ein Modell wählen.")
    exe = lmstudio.lms_path(cfg)
    if exe is not None:
        try:
            known = {m.key for m in lmstudio.models(exe)}
        except lmstudio.LmStudioError:
            known = set()
        if known and key not in known:
            raise ValueError(f"Das Modell {key} ist in LM Studio nicht vorhanden.")
    if reasoning == "standard":  # so heißt "" im Formular und in der CLI (leere Felder gehen verloren)
        reasoning = ""
    if reasoning not in REASONING_LEVELS:
        reasoning = DEFAULT_REASONING
    section = dict(cfg["llm"]) if isinstance(cfg.get("llm"), dict) else {}
    previous = str(section.get("model") or "").strip() or DEFAULT_MODEL
    if not str(section.get("base_url") or "").strip():
        section["base_url"] = DEFAULT_BASE_URL
        set_section_value("llm", "base_url", DEFAULT_BASE_URL, config_path)
    set_section_value("llm", "model", key, config_path)
    set_section_value("llm", "reasoning_effort", reasoning, config_path)
    section.update({"model": key, "reasoning_effort": reasoning})
    cfg["llm"] = section
    if previous != key and lmstudio.manages(cfg, section["base_url"]):
        try:
            lmstudio.unload(previous, cfg)
        except lmstudio.LmStudioError:
            pass  # nicht schlimm: LM Studio entlädt es nach der Wartezeit selbst
    return previous


def clean_text(value) -> str:
    """Ein Textwert aus einer Antwort: Leerzeichen aufgeräumt, Platzhalter wie „unbekannt“ → ""."""
    text = " ".join(str(value or "").split())
    return "" if text.casefold() in PLACEHOLDERS else text


def clean_list(values, limit: int = 8) -> list[str]:
    """Eine Liste aus einer Antwort: nur Text, ohne Platzhalter und Doppelte."""
    items = values if isinstance(values, list) else []
    cleaned = (clean_text(item) for item in items if isinstance(item, (str, int, float)))
    unique: dict[str, str] = {}
    for item in cleaned:
        if item and item.casefold() not in unique:
            unique[item.casefold()] = item
    return list(unique.values())[:limit]
