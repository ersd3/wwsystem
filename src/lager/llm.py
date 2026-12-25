"""Anbindung an die KI: ein lokales Sprachmodell über LM Studio (OpenAI-kompatible
Schnittstelle) oder, wenn so gewählt, Gemini von Google (gemini.py).

Welche KI gilt, steht in `llm.provider`: "lmstudio" (Standard) oder "gemini". Nimmt Gemini
gerade keine Anfrage an (Tageslimit erreicht), übernimmt die lokale KI (chat_json).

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


PROVIDER_LOCAL = "lmstudio"
PROVIDERS = {
    PROVIDER_LOCAL: "LM Studio (lokal)",
    "gemini": "Gemini (Google, kostenlos mit Tageslimit)",
}


@dataclass(frozen=True)
class LlmSettings:
    base_url: str
    model: str
    reasoning_effort: str = DEFAULT_REASONING
    timeout: float = DEFAULT_TIMEOUT
    provider: str = PROVIDER_LOCAL
    remote: object | None = None  # gemini.GeminiSettings, wenn provider == "gemini"
    fallback: "LlmSettings | None" = None  # die lokale KI, die bei erreichtem Limit übernimmt
    cfg: dict | None = None  # Einstellungen des Servers, um das lokale Modell zu laden

    @classmethod
    def from_config(cls, cfg: dict | None) -> "LlmSettings | None":
        """Einstellungen aus config.yaml; None, wenn die KI nicht eingerichtet ist.

        Ist Gemini gewählt und ein Schlüssel eingetragen, gelten die Einstellungen für Gemini,
        mit der lokalen KI als Ausweichmöglichkeit (`fallback`). Fehlt der Schlüssel, gilt
        die lokale KI.
        """
        local = local_settings(cfg)
        if provider_of(cfg) != PROVIDER_LOCAL:
            from . import gemini

            remote = gemini.GeminiSettings.from_config(cfg)
            if remote is not None:
                return cls(
                    local.base_url if local else "", remote.model, "", remote.timeout,
                    gemini.PROVIDER, remote, local, cfg,
                )
        return local

    @classmethod
    def _local(cls, cfg: dict | None) -> "LlmSettings | None":
        """Die lokale KI (LM Studio) aus config.yaml; None, wenn sie nicht eingerichtet ist."""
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


def local_settings(cfg: dict | None) -> LlmSettings | None:
    """Die lokale KI (LM Studio), auch wenn eine andere gewählt ist; None, wenn nicht eingerichtet."""
    return LlmSettings._local(cfg)


def provider_of(cfg: dict | None) -> str:
    """Welche KI gewählt ist: "lmstudio" (auch ohne Angabe oder bei einer unbekannten) oder "gemini"."""
    section = (cfg or {}).get("llm")
    value = str(section.get("provider") or "").strip() if isinstance(section, dict) else ""
    return value if value in PROVIDERS else PROVIDER_LOCAL


def choose_provider(cfg: dict, provider: str, config_path: Path) -> None:
    """Wählt die KI für alle (config.yaml und laufende Einstellung). „lokal“ meint LM Studio.

    Gemini lässt sich nur wählen, wenn ein Schlüssel eingetragen ist (ValueError sonst).
    """
    from . import gemini

    provider = {"lokal": PROVIDER_LOCAL}.get(provider, provider)
    if provider not in PROVIDERS:
        raise ValueError(f"Unbekannte KI „{provider}“. Möglich: {', '.join(PROVIDERS)}.")
    if provider == gemini.PROVIDER and not gemini.configured(cfg):
        raise ValueError(
            "Für Gemini ist kein Schlüssel eingetragen (config.yaml: gemini.api_key, nur auf "
            "dem Server-PC)."
        )
    set_section_value("llm", "provider", provider, config_path)
    section = dict(cfg["llm"]) if isinstance(cfg.get("llm"), dict) else {}
    section["provider"] = provider
    cfg["llm"] = section


def prepare(settings: LlmSettings, cfg: dict | None, step=None) -> None:
    """Vor der ersten Anfrage einer Stufe: das lokale Modell laden, falls es gebraucht wird.

    Gebraucht wird es, wenn LM Studio gewählt ist oder Gemini gerade Pause macht (dann sagt
    ein Schritt im Fortschritt, dass die lokale KI übernimmt).
    """
    if settings.provider == PROVIDER_LOCAL:
        lmstudio.ensure_loaded(settings.model, settings.base_url, cfg, step)
        return
    from . import gemini

    if gemini.paused() and settings.fallback is not None:
        if step is not None:
            step(f"{gemini.pause_text()}: die lokale KI übernimmt")
        lmstudio.ensure_loaded(settings.fallback.model, settings.fallback.base_url, cfg, step)


def _via_gemini(settings: LlmSettings, system, user, schema, name, images) -> tuple[dict, dict]:
    """Fragt Gemini; nimmt es gerade keine Anfrage an, antwortet die lokale KI.

    Ist keine lokale KI eingerichtet, scheitert die Anfrage mit dem Grund (LlmError).
    """
    from . import gemini

    if not gemini.paused():
        try:
            return gemini.chat_json(settings.remote, system, user, schema, name, images)
        except gemini.LimitReached as e:
            gemini.pause(e.reason, e.until)
    local = settings.fallback
    if local is None:
        raise LlmError(
            f"{gemini.pause_text()}. Eine lokale KI zum Ausweichen ist nicht eingerichtet "
            "(config.yaml, llm.base_url)."
        )
    lmstudio.ensure_loaded(local.model, local.base_url, settings.cfg, None)
    answer, info = chat_json(local, system, user, schema, name, images)
    gemini.count_fallback()
    return answer, dict(info, note=f"{gemini.pause_text()}: Die lokale KI hat geantwortet.")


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
    if settings.provider != PROVIDER_LOCAL:
        return _via_gemini(settings, system, user, schema, name, images)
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
