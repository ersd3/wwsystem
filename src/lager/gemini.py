"""Gemini (Google) als KI für Vorschläge, mit Wechsel auf die lokale KI (KONZEPT.md D41).

Gemini ist eine zweite, wählbare KI neben dem lokalen Modell in LM Studio. Benutzt wird der
kostenlose Tarif der Gemini API; er hat Grenzen je Minute und je Tag. Ist eine Grenze erreicht
(Antwort 429), Gemini überlastet (503) oder kommt keine Antwort, macht Gemini Pause und die
lokale KI übernimmt
(llm.chat_json). Nach der Pause wird Gemini von selbst wieder gefragt:

    Grenze je Minute   kurz warten und einmal wiederholen; klappt das nicht, 15 Minuten Pause
    Grenze je Tag      Pause bis zum nächsten Tageswechsel bei Google (Mitternacht Pazifikzeit)
    unklar             15 Minuten Pause
    überlastet, keine Antwort, nicht erreichbar: 2 Minuten Pause

Der Stand (Pause, Anfragen heute) steht nur im Arbeitsspeicher des Servers: Nach einem
Neustart wird Gemini wieder gefragt und macht bei erreichter Grenze sofort wieder Pause.

Nur Standardbibliothek. Einstellungen in config.yaml (Vorlage: config.example.yaml):

    llm:
      provider: "gemini"         # "lmstudio" (Standard) oder "gemini"
    gemini:
      api_key: ""                # aus Google AI Studio; nur in der lokalen config.yaml
      model: "gemini-3.5-flash-lite"

Alle Anfragen laufen über `_post`; die Tests ersetzen nur diese eine Funktion und kommen so
nie ins Netz. Der Schlüssel geht im Kopf der Anfrage mit, nie in der Adresse.
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import llm
from .config import set_section_value

PROVIDER = "gemini"
SECTION = "gemini"
NAME = "Gemini"
API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
# Vorgabe ist das schnelle Modell: Im echten Lauf am 2026-12-25 beantwortete es jede der fünf
# Aufgaben in unter 2,5 Sekunden; 3.8 Flash und Helium waren überlastet oder antworteten nicht.
DEFAULT_MODEL = "gemini-3.5-flash-lite"
# Vorschläge für die Auswahl; jede andere Kennung von Google lässt sich eintragen.
SUGGESTED = {
    "gemini-3.5-flash-lite": "Gemini 3.5 Flash-Lite (Vorgabe, am schnellsten)",
    "gemini-3.6-flash": "Gemini 3.6 Flash (gründlicher, langsamer)",
    "gemini-3.8-flash": "Gemini 3.8 Flash",
    "gemini-helium": "Gemini Helium",
}
MODEL_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,80}$")
# Das Nachdenken des Modells zählt zur Ausgabe; die Antworten selbst sind kurz.
MAX_TOKENS = 8000
DEFAULT_TIMEOUT = 60.0
SHORT_WAIT = 60  # so lange wartet eine Anfrage höchstens auf die Grenze je Minute (Sekunden)
PAUSE_UNKNOWN = 15 * 60
PAUSE_OVERLOADED = 2 * 60
# Tageswechsel bei Google: Mitternacht Pazifikzeit, das ist 08:00 UTC (im Sommer 07:00).
# Mit etwas Abstand danach wird Gemini wieder gefragt.
RESET_UTC = (8, 5)
LIMITS_URL = "https://aistudio.google.com/rate-limit"

DAY_LIMIT = "Tageslimit erreicht"
MINUTE_LIMIT = "Limit je Minute erreicht"
SOME_LIMIT = "Limit erreicht"
OVERLOADED = "Gemini ist überlastet"
NO_ANSWER = "Gemini antwortet nicht"
UNREACHABLE = "Gemini ist nicht erreichbar"


class LimitReached(Exception):
    """Gemini nimmt gerade keine Anfrage an (Grenze erreicht oder überlastet): Pause bis `until`."""

    def __init__(self, reason: str, until: float):
        super().__init__(reason)
        self.reason = reason
        self.until = until


@dataclass(frozen=True)
class GeminiSettings:
    api_key: str
    model: str
    timeout: float = DEFAULT_TIMEOUT

    @classmethod
    def from_config(cls, cfg: dict | None) -> "GeminiSettings | None":
        """Einstellungen aus config.yaml; None, wenn kein Schlüssel eingetragen ist."""
        key = api_key(cfg)
        if not key:
            return None
        section = _section(cfg)
        try:
            timeout = float(section.get("timeout") or DEFAULT_TIMEOUT)
        except (TypeError, ValueError):
            timeout = DEFAULT_TIMEOUT
        model = str(section.get("model") or "").strip()
        return cls(key, model if MODEL_PATTERN.match(model) else DEFAULT_MODEL, timeout)


def _section(cfg: dict | None) -> dict:
    section = (cfg or {}).get(SECTION)
    return section if isinstance(section, dict) else {}


def api_key(cfg: dict | None) -> str:
    """Der Schlüssel aus config.yaml (gemini.api_key), sonst aus der Umgebung (GEMINI_API_KEY)."""
    return str(_section(cfg).get("api_key") or "").strip() or os.environ.get("GEMINI_API_KEY", "").strip()


def configured(cfg: dict | None) -> bool:
    return bool(api_key(cfg))


# ------------------------------------------------------------------ Stand: Pause und Zähler

_state = {"paused_until": 0.0, "reason": "", "day": "", "requests": 0, "fallbacks": 0}


def reset_state() -> None:
    """Vergisst Pause und Zähler (Tests; im Betrieb genügt ein Neustart des Servers)."""
    _state.update({"paused_until": 0.0, "reason": "", "day": "", "requests": 0, "fallbacks": 0})


def _now() -> float:
    return time.time()


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _today() -> None:
    """Die Zähler gelten für den laufenden Tag (Ortszeit des Servers)."""
    day = datetime.fromtimestamp(_now()).strftime("%Y-%m-%d")
    if _state["day"] != day:
        _state.update({"day": day, "requests": 0, "fallbacks": 0})


def paused() -> bool:
    """Macht Gemini gerade Pause? Ist die Pause vorbei, wird sie hier aufgehoben."""
    if _state["paused_until"] and _now() >= _state["paused_until"]:
        _state.update({"paused_until": 0.0, "reason": ""})
    return bool(_state["paused_until"])


def pause(reason: str, until: float) -> None:
    _state.update({"paused_until": float(until), "reason": reason})


def resume() -> None:
    """Hebt die Pause auf: Die nächste Anfrage geht wieder an Gemini."""
    _state.update({"paused_until": 0.0, "reason": ""})


def count_fallback() -> None:
    _today()
    _state["fallbacks"] += 1


def pause_text() -> str:
    """„Gemini macht Pause bis 09:05 Uhr (Tageslimit erreicht)“ oder "" ohne Pause."""
    if not paused():
        return ""
    until = datetime.fromtimestamp(_state["paused_until"])
    same_day = until.date() == datetime.fromtimestamp(_now()).date()
    when = until.strftime("%H:%M Uhr") if same_day else until.strftime("%d.%m., %H:%M Uhr")
    return f"Gemini macht Pause bis {when} ({_state['reason']})"


def next_reset(now: float) -> float:
    """Der nächste Tageswechsel bei Google nach `now` (Zeitpunkt in Sekunden seit 1970)."""
    moment = datetime.fromtimestamp(now, timezone.utc)
    reset = moment.replace(hour=RESET_UTC[0], minute=RESET_UTC[1], second=0, microsecond=0)
    if reset <= moment:
        reset += timedelta(days=1)
    return reset.timestamp()


def overview(cfg: dict | None) -> dict:
    """Stand für die Seite „KI und Websuche“ und `lager ai status`. Der Schlüssel ist nie dabei."""
    _today()
    section = _section(cfg)
    llm_section = (cfg or {}).get("llm") if isinstance((cfg or {}).get("llm"), dict) else {}
    model = str(section.get("model") or "").strip()
    is_paused = paused()
    return {
        "eingerichtet": configured(cfg),
        "aktiv": llm_section.get("provider") == PROVIDER and configured(cfg),
        "modell": model if MODEL_PATTERN.match(model) else DEFAULT_MODEL,
        "anfragen_heute": _state["requests"],
        "ausgewichen_heute": _state["fallbacks"],
        "pause": pause_text(),
        "pause_bis": (
            datetime.fromtimestamp(_state["paused_until"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            if is_paused else ""
        ),
        "lokale_ki": llm.local_settings(cfg) is not None,
    }


def save_model(cfg: dict, model: str, config_path: Path) -> None:
    """Das Modell für Gemini festlegen (config.yaml und laufende Einstellung)."""
    model = str(model or "").strip()
    if not MODEL_PATTERN.match(model):
        raise ValueError(
            "Bitte eine Modell-Kennung von Google eintragen, z. B. "
            f"{DEFAULT_MODEL} (Buchstaben, Ziffern, Punkt und Bindestrich)."
        )
    set_section_value(SECTION, "model", model, config_path)
    cfg[SECTION] = {**_section(cfg), "model": model}


# ------------------------------------------------------------------ Anfrage


def _post(url: str, body: dict, key: str, timeout: float) -> dict:
    """Die einzige Stelle, die zu Google geht. Der Schlüssel steht im Kopf, nicht in der Adresse."""
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _error_text(error: urllib.error.HTTPError) -> tuple[str, str]:
    """(Meldung von Google, ganzer Fehlertext in Kleinbuchstaben) aus einer Fehlerantwort."""
    try:
        raw = error.read().decode("utf-8", "replace")
    except (OSError, ValueError):
        raw = ""
    message = ""
    try:
        data = json.loads(raw)
        if isinstance(data, list) and data:
            data = data[0]
        detail = data.get("error") if isinstance(data, dict) else None
        if isinstance(detail, dict):
            message = str(detail.get("message") or "")
    except ValueError:
        pass
    return " ".join(message.split())[:300], raw.casefold()


def _limit(raw: str, now: float) -> tuple[str, float, float]:
    """Deutet eine Antwort 429: (Grund, Pause bis, kurze Wartezeit in Sekunden oder 0).

    Google nennt die Art der Grenze nicht verlässlich. Ein Hinweis auf den Tag („PerDay“) gilt
    als Tageslimit; eine genannte Wartezeit bis SHORT_WAIT als Grenze je Minute.
    """
    if "perday" in raw.replace(" ", "").replace("_", "") or "daily" in raw:
        return DAY_LIMIT, next_reset(now), 0.0
    delay = re.search(r'"retrydelay"\s*:\s*"(\d+(?:\.\d+)?)s"', raw)
    if delay:
        seconds = float(delay.group(1))
        if seconds <= SHORT_WAIT:
            return MINUTE_LIMIT, now + PAUSE_UNKNOWN, seconds + 1
        return SOME_LIMIT, now + seconds + 1, 0.0
    return SOME_LIMIT, now + PAUSE_UNKNOWN, 0.0


def _call(settings: GeminiSettings, body: dict, retry: bool = True) -> dict:
    url = API.format(model=settings.model)
    _today()
    _state["requests"] += 1
    try:
        return _post(url, body, settings.api_key, settings.timeout)
    except urllib.error.HTTPError as e:
        message, raw = _error_text(e)
        if e.code == 429:
            reason, until, wait = _limit(raw, _now())
            if wait and retry:
                _sleep(wait)  # Grenze je Minute: kurz warten und einmal wiederholen
                return _call(settings, body, retry=False)
            raise LimitReached(reason, until) from e
        if e.code == 503:
            raise LimitReached(OVERLOADED, _now() + PAUSE_OVERLOADED) from e
        if e.code in (401, 403) or "api key" in raw or "api_key" in raw:
            if "verification" in raw:
                raise llm.LlmError(
                    "Google verlangt für dieses Projekt erst eine Bestätigung (in Google AI Studio)."
                ) from e
            raise llm.LlmError(
                "Google lehnt den Schlüssel für Gemini ab (gemini.api_key in config.yaml)."
            ) from e
        if e.code == 404:
            raise llm.LlmError(f"Google kennt das Modell {settings.model} nicht.") from e
        raise llm.LlmError(f"Gemini meldet einen Fehler ({e.code}): {message}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        # Keine Antwort in der Zeit (bei hoher Nachfrage hängen Anfragen) oder kein Netz: wie
        # „überlastet“ behandeln, damit die lokale KI übernimmt.
        reason = getattr(e, "reason", None) or e
        timed_out = isinstance(e, TimeoutError) or isinstance(reason, TimeoutError) or "timed out" in str(reason)
        raise LimitReached(NO_ANSWER if timed_out else UNREACHABLE, _now() + PAUSE_OVERLOADED) from e
    except ValueError as e:
        raise llm.LlmError("Gemini hat keine lesbare Antwort geschickt.") from e


_STOPS = {
    "MAX_TOKENS": "Die Antwort von Gemini wurde abgeschnitten.",
    "SAFETY": "Gemini hat die Antwort aus Sicherheitsgründen zurückgehalten.",
    "RECITATION": "Gemini hat die Antwort zurückgehalten (Wiedergabe fremder Texte).",
}


def chat_json(
    settings: GeminiSettings,
    system: str,
    user: str,
    schema: dict,
    name: str = "antwort",
    images: list[tuple[str, bytes]] | None = None,
) -> tuple[dict, dict]:
    """Fragt Gemini und verlangt eine Antwort nach JSON-Schema (wie llm.chat_json).

    `LimitReached`, wenn Gemini gerade keine Anfrage annimmt; llm.LlmError bei allem anderen.
    Gibt (Antwort, Angaben) zurück; Angaben: model, seconds, tokens.
    """
    parts: list[dict] = [
        {"inlineData": {"mimeType": mime, "data": base64.standard_b64encode(data).decode("ascii")}}
        for mime, data in images or []
    ]
    parts.append({"text": user})
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseJsonSchema": schema,
            "maxOutputTokens": MAX_TOKENS,
            "temperature": 0.2,
        },
    }
    started = time.perf_counter()
    data = _call(settings, body)
    seconds = time.perf_counter() - started
    if not isinstance(data, dict):
        raise llm.LlmError("Gemini hat eine unerwartete Antwort geschickt.")
    feedback = data.get("promptFeedback") if isinstance(data.get("promptFeedback"), dict) else {}
    if feedback.get("blockReason"):
        raise llm.LlmError(f"Gemini hat die Anfrage abgelehnt ({feedback['blockReason']}).")
    try:
        candidate = data["candidates"][0]
        answer_parts = candidate["content"]["parts"]
    except (KeyError, IndexError, TypeError) as e:
        raise llm.LlmError("Gemini hat eine unerwartete Antwort geschickt.") from e
    finish = candidate.get("finishReason")
    if finish not in (None, "STOP"):
        raise llm.LlmError(_STOPS.get(finish, f"Gemini hat die Antwort nicht beendet ({finish})."))
    text = "".join(
        str(part.get("text") or "") for part in answer_parts
        if isinstance(part, dict) and not part.get("thought")
    )
    try:
        answer = json.loads(text)
    except ValueError as e:
        raise llm.LlmError("Die Antwort von Gemini ist kein gültiges JSON.") from e
    if not isinstance(answer, dict):
        raise llm.LlmError("Die Antwort von Gemini hat nicht die verlangte Form.")
    usage = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else {}
    info = {
        "model": str(data.get("modelVersion") or settings.model),
        "seconds": round(seconds, 1),
        "tokens": int(usage.get("candidatesTokenCount") or 0),
    }
    return answer, info
