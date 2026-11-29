"""LM Studio steuern: Modelle auflisten, laden und entladen, über sein Werkzeug `lms`.

Der Server lädt das gewählte Modell selbst, bevor er einen Vorschlag vorbereitet, und
entscheidet dabei nach dem freien Grafikspeicher, welcher Anteil des Modells auf die
Grafikkarte kommt (`gpu_ratio`). Zu viel Anteil ist schlechter als zu wenig: Passt das Modell
neben den anderen Programmen nicht mehr hinein, weicht es in langsamen Speicher aus (am
2026-11-27 bei Muse Glimmer mit 75 %: 3,4 statt 8,5 Tokens/s). Nach TTL_SECONDS ohne Anfrage
entlädt LM Studio das Modell selbst und gibt die Grafikkarte wieder frei.

Gesteuert wird nur ein LM Studio auf diesem Rechner (base_url mit 127.0.0.1 oder localhost)
und nur, wenn `llm.manage` nicht auf false steht. Alle Programmaufrufe laufen über `_run`;
die Tests ersetzen nur diese Funktion.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_MODEL = "meta/muse-glimmer"  # Standard, Wunsch von Lukas (2026-11-27)
CONTEXT_LENGTH = 8192
TTL_SECONDS = 1800
# Platz, der neben dem Modell auf der Grafikkarte frei bleiben muss (Kontext, Puffer).
# Gemessen am 2026-11-27: mit 1,0 GB Rest wich Muse Glimmer aus, mit 3,6 GB nicht.
DEFAULT_RESERVE_GB = 2.5
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


class LmStudioError(Exception):
    """LM Studio ließ sich nicht steuern. Text auf Deutsch."""

    for_user = True


@dataclass(frozen=True)
class Model:
    key: str  # z. B. "meta/muse-glimmer"
    name: str  # z. B. "Muse Glimmer"
    size_gb: float  # Größe der Datei in GiB (wie nvidia-smi rechnet)
    params: str  # z. B. "28B"
    quantization: str  # z. B. "Q4_K_M"
    vision: bool  # kann Bilder lesen

    def as_dict(self) -> dict:
        return {
            "key": self.key, "name": self.name, "size_gb": round(self.size_gb, 2),
            "params": self.params, "quantization": self.quantization, "vision": self.vision,
        }


def _run(args: list[str], timeout: float) -> str:
    """Die einzige Stelle, die ein Programm startet (lms, nvidia-smi). Gibt stdout zurück."""
    try:
        done = subprocess.run(
            args, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise LmStudioError(f"{Path(args[0]).name} ließ sich nicht ausführen ({e}).") from e
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip().splitlines()
        raise LmStudioError(
            f"{Path(args[0]).name} {' '.join(args[1:2])} ist fehlgeschlagen: "
            f"{detail[-1] if detail else 'ohne Meldung'}"
        )
    return done.stdout


def lms_path(cfg: dict | None = None) -> str | None:
    """Pfad zu `lms`: aus config.yaml (llm.lms_path), sonst die Stelle von LM Studio, sonst PATH."""
    section = (cfg or {}).get("llm") or {}
    explicit = str(section.get("lms_path") or "").strip() if isinstance(section, dict) else ""
    if explicit:
        return explicit if Path(explicit).is_file() else None
    name = "lms.exe" if os.name == "nt" else "lms"
    candidate = Path.home() / ".lmstudio" / "bin" / name
    if candidate.is_file():
        return str(candidate)
    return shutil.which("lms")


def manages(cfg: dict | None, base_url: str) -> bool:
    """Lädt der Server Modelle selbst? Nur bei LM Studio auf diesem Rechner und mit `lms`."""
    section = (cfg or {}).get("llm") or {}
    if isinstance(section, dict) and section.get("manage") is False:
        return False
    return (urlsplit(base_url).hostname or "") in LOCAL_HOSTS and lms_path(cfg) is not None


def models(exe: str) -> list[Model]:
    """Die Sprachmodelle in LM Studio (ohne Embedding-Modelle), nach Größe sortiert."""
    try:
        raw = json.loads(_run([exe, "ls", "--json"], 60) or "[]")
    except ValueError as e:
        raise LmStudioError("lms ls hat keine lesbare Liste geliefert.") from e
    found = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or item.get("type") != "llm" or not item.get("modelKey"):
            continue
        quant = item.get("quantization") if isinstance(item.get("quantization"), dict) else {}
        found.append(
            Model(
                key=str(item["modelKey"]),
                name=str(item.get("displayName") or item["modelKey"]),
                size_gb=float(item.get("sizeBytes") or 0) / 1024**3,
                params=str(item.get("paramsString") or ""),
                quantization=str(quant.get("name") or ""),
                vision=bool(item.get("vision")),
            )
        )
    return sorted(found, key=lambda m: m.size_gb)


def loaded(exe: str) -> list[str]:
    """Kennungen der gerade geladenen Modelle."""
    try:
        raw = json.loads(_run([exe, "ps", "--json"], 60) or "[]")
    except ValueError as e:
        raise LmStudioError("lms ps hat keine lesbare Liste geliefert.") from e
    keys = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict):
            for field in ("identifier", "modelKey"):
                if item.get(field) and item[field] not in keys:
                    keys.append(str(item[field]))
    return keys


def gpu_memory() -> tuple[float, float] | None:
    """(frei, gesamt) Grafikspeicher in GiB der ersten NVIDIA-Karte; None ohne nvidia-smi."""
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return None
    try:
        line = _run(
            [exe, "--query-gpu=memory.total,memory.used", "--format=csv,noheader,nounits"], 30
        ).strip().splitlines()[0]
        total, used = (float(x) for x in line.split(","))
    except (LmStudioError, ValueError, IndexError):
        return None
    return (total - used) / 1024, total / 1024


def gpu_ratio(size_gb: float, free_gb: float | None, reserve_gb: float = DEFAULT_RESERVE_GB) -> str:
    """Anteil des Modells auf der Grafikkarte für `lms load --gpu`.

    "max", wenn es mit Reserve ganz hineinpasst; sonst der Anteil, der in den freien Platz
    passt, in 5-%-Schritten abgerundet; "off" (nur Arbeitsspeicher), wenn kaum Platz ist.
    Ohne Angaben zur Grafikkarte entscheidet LM Studio ("max").
    """
    if free_gb is None or size_gb <= 0:
        return "max"
    usable = free_gb - reserve_gb
    if size_gb <= usable:
        return "max"
    ratio = math.floor(max(usable, 0) / size_gb * 20) / 20
    return "off" if ratio < 0.1 else f"{ratio:.2f}"


def describe_ratio(ratio: str) -> str:
    """'0.65' -> '65 % auf der Grafikkarte'."""
    if ratio == "max":
        return "ganz auf der Grafikkarte"
    if ratio == "off":
        return "nur im Arbeitsspeicher (Grafikkarte zu voll)"
    return f"{round(float(ratio) * 100)} % auf der Grafikkarte"


def reserve_gb(cfg: dict | None) -> float:
    """Platz, der neben dem Modell frei bleiben soll (llm.gpu_reserve_gb, sonst DEFAULT_RESERVE_GB)."""
    section = (cfg or {}).get("llm") or {}
    try:
        return float(section.get("gpu_reserve_gb", DEFAULT_RESERVE_GB))
    except (AttributeError, TypeError, ValueError):
        return DEFAULT_RESERVE_GB


# Was dieser Server-Prozess selbst geladen hat: Modell -> (Anteil, freier Grafikspeicher vorher).
# Damit lässt sich abschätzen, wie viel nach einem Wechsel frei wäre (das bisherige Modell wird
# dabei entladen). Gilt nur für diesen Prozess; die CLI rechnet mit dem jetzt freien Speicher.
_loaded_here: dict[str, tuple[str, float | None]] = {}


def overview(cfg: dict | None, selected: str) -> dict:
    """Modelle in LM Studio für Seite und CLI: geladen?, gewählt?, mit welchem Anteil.

    Für geladene Modelle steht dort der Anteil, mit dem dieser Server sie geladen hat (falls
    bekannt). Für die anderen der Anteil, den ein Wechsel jetzt bekäme: Hat dieser Server das
    gewählte Modell geladen, wird dafür mit dem Speicher gerechnet, der vor dem Laden frei war.
    Gibt {"models": [...], "gpu": (frei, gesamt) oder None, "problem": Text} zurück.
    """
    exe = lms_path(cfg)
    if exe is None:
        return {"models": [], "gpu": None, "problem": "LM Studio (das Werkzeug lms) wurde auf diesem Rechner nicht gefunden."}
    try:
        found, now_loaded = models(exe), loaded(exe)
    except LmStudioError as e:
        return {"models": [], "gpu": None, "problem": str(e)}
    memory = gpu_memory() if found else None
    free = memory[0] if memory else None
    before = _loaded_here.get(selected)
    if selected in now_loaded and before is not None and before[1] is not None:
        free = before[1]  # nach dem Wechsel ist das bisherige Modell entladen
    reserve = reserve_gb(cfg)
    rows = []
    for m in found:
        is_loaded = m.key in now_loaded
        known = _loaded_here.get(m.key) if is_loaded else None
        rows.append({
            **m.as_dict(),
            "selected": m.key == selected,
            "default": m.key == DEFAULT_MODEL,
            "loaded": is_loaded,
            "ratio": known[0] if known else ("" if is_loaded else gpu_ratio(m.size_gb, free, reserve)),
        })
    return {"models": rows, "gpu": memory, "problem": ""}


def ensure_loaded(model_key: str, base_url: str, cfg: dict | None = None, report=None) -> str:
    """Sorgt dafür, dass das Modell in LM Studio geladen ist; gibt aus, was getan wurde.

    Steuert der Server LM Studio nicht (siehe `manages`), passiert nichts. Sonst wird bei
    Bedarf der Server von LM Studio gestartet und das Modell mit passendem Anteil geladen.
    """
    if not manages(cfg, base_url):
        return ""
    exe = lms_path(cfg)
    if model_key in loaded(exe):
        return ""
    known = {m.key: m for m in models(exe)}
    model = known.get(model_key)
    if model is None:
        raise LmStudioError(
            f"Das Modell {model_key} ist in LM Studio nicht vorhanden. "
            "Bitte unter „KI und Websuche“ ein vorhandenes wählen."
        )
    memory = gpu_memory()
    free = memory[0] if memory else None
    ratio = gpu_ratio(model.size_gb, free, reserve_gb(cfg))
    text = f"Lade {model.name} ({describe_ratio(ratio)})"
    if report is not None:
        report(text + " …")
    port = urlsplit(base_url).port
    _run([exe, "server", "start", *(["--port", str(port)] if port else [])], 120)
    _run(
        [exe, "load", model_key, "-c", str(CONTEXT_LENGTH), "--gpu", ratio,
         "--ttl", str(TTL_SECONDS), "-y"],
        600,
    )
    _loaded_here[model_key] = (ratio, free)
    return text


def unload(model_key: str, cfg: dict | None = None) -> bool:
    """Entlädt ein Modell, falls es geladen ist (nach einem Wechsel des Modells)."""
    exe = lms_path(cfg)
    if exe is None or model_key not in loaded(exe):
        _loaded_here.pop(model_key, None)
        return False
    _run([exe, "unload", model_key], 120)
    _loaded_here.pop(model_key, None)
    return True
