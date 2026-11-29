"""Konfiguration: Laden, Speichern, Pfade auflösen."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import yaml

# Projekt-Root: zwei Ebenen über src/lager/config.py
PROJECT_DIR = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_DIR / "config.yaml"
# Vorlage neben der config.yaml. Sie steht in Git, die config.yaml jedes Rechners nicht.
EXAMPLE_NAME = "config.example.yaml"

# Die Zeile `lager_root: ...` auf oberster Ebene (ein Text in doppelten
# Anführungszeichen ist in JSON und YAML gleich, auch mit Windows-Pfaden).
_LAGER_ROOT_LINE = re.compile(r"^lager_root:.*$", re.MULTILINE)
# Die eingerückte Zeile `public_url: ...` unterhalb von `server:`.
_PUBLIC_URL_LINE = re.compile(r"^(?P<indent>[ \t]+)public_url:.*$", re.MULTILINE)

DEFAULTS: dict[str, Any] = {
    "lager_root": "",
    "server": {"host": "127.0.0.1", "port": 8080, "public_url": ""},
    "write_token": "",
}


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """Lädt config.yaml; eine fehlende Datei liefert die Defaults."""
    data: dict[str, Any] = {}
    if path.exists():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    merged = dict(DEFAULTS)
    merged.update(data)
    server = dict(DEFAULTS["server"])
    server.update(data.get("server") or {})
    merged["server"] = server
    return merged


def ensure_config_file(config_path: Path = CONFIG_PATH) -> None:
    """Legt eine fehlende config.yaml als Kopie der Vorlage daneben an.

    So behält eine neue config.yaml die erklärenden Kommentare der Vorlage. Gibt es
    keine Vorlage, passiert nichts; dann schreibt `save_config` eine Datei ohne Kommentare.
    """
    if config_path.exists():
        return
    example = config_path.with_name(EXAMPLE_NAME)
    if example.is_file():
        config_path.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")


def save_config(cfg: dict[str, Any], path: Path = CONFIG_PATH) -> None:
    path.write_text(
        yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def resolve_lager_root(cfg: dict[str, Any], config_path: Path = CONFIG_PATH) -> Path | None:
    """Gibt den konfigurierten Lager-Root zurück (None, wenn leer).

    Relative Pfade werden relativ zum Ordner der config.yaml aufgelöst.
    """
    raw = str(cfg.get("lager_root") or "").strip()
    if not raw:
        return None
    p = Path(os.path.expanduser(raw))
    if not p.is_absolute():
        p = config_path.resolve().parent / p
    return p


def set_lager_root(value: str, config_path: Path = CONFIG_PATH) -> Path:
    """Schreibt lager_root in die config.yaml.

    Pfade innerhalb des Projektordners werden relativ gespeichert, damit
    Projekt und Lager gemeinsam verschoben werden können.
    """
    target = Path(os.path.expanduser(value)).resolve()
    try:
        stored = target.relative_to(config_path.resolve().parent).as_posix()
    except ValueError:
        stored = str(target)

    # Nur die eine Zeile ersetzen, damit Kommentare und übrige Einträge erhalten bleiben.
    ensure_config_file(config_path)
    if config_path.exists():
        text = config_path.read_text(encoding="utf-8")
        line = f"lager_root: {json.dumps(stored, ensure_ascii=False)}"
        new_text, count = _LAGER_ROOT_LINE.subn(lambda _match: line, text, count=1)
        if count == 1:
            config_path.write_text(new_text, encoding="utf-8")
            return target

    cfg = load_config(config_path)
    cfg["lager_root"] = stored
    save_config(cfg, config_path)
    return target


def set_public_url(value: str, config_path: Path = CONFIG_PATH) -> None:
    """Schreibt server.public_url in die config.yaml (die Adresse in den QR-Codes).

    Wie bei set_lager_root wird nur die eine Zeile ersetzt, damit Kommentare bleiben.
    """
    ensure_config_file(config_path)
    if config_path.exists():
        text = config_path.read_text(encoding="utf-8")
        new_text, count = _PUBLIC_URL_LINE.subn(
            lambda match: f"{match.group('indent')}public_url: {json.dumps(value, ensure_ascii=False)}",
            text,
            count=1,
        )
        if count == 1 and _public_url_in(new_text) == value:
            config_path.write_text(new_text, encoding="utf-8")
            return

    cfg = load_config(config_path)
    cfg["server"]["public_url"] = value
    save_config(cfg, config_path)


def set_section_value(section: str, key: str, value: str, config_path: Path = CONFIG_PATH) -> None:
    """Schreibt `<section>.<key>` in die config.yaml, z. B. llm.model oder websearch.searxng_url.

    Ersetzt nur die eine Zeile (ein Kommentar dahinter bleibt), damit die übrigen Einträge
    und Kommentare erhalten bleiben. Fehlt der Schlüssel, kommt er an den Anfang des
    Abschnitts; fehlt der Abschnitt, wird er angehängt. Ergibt das kein gültiges YAML mit
    dem neuen Wert, wird die Datei als Ganzes geschrieben (ohne Kommentare).
    """
    ensure_config_file(config_path)
    text = config_path.read_text(encoding="utf-8") if config_path.exists() else ""
    stored = json.dumps(value, ensure_ascii=False)
    lines = text.splitlines(keepends=True)
    head = re.compile(rf"^{re.escape(section)}:\s*(#.*)?$")
    item = re.compile(rf"^(?P<indent>[ \t]+){re.escape(key)}:[ \t]*(?P<value>[^#\n]*?)(?P<rest>[ \t]+#.*)?$")
    start = next((i for i, line in enumerate(lines) if head.match(line.rstrip("\r\n"))), None)
    if start is None:
        sep = "" if not text or text.endswith("\n") else "\n"
        new_text = f"{text}{sep}\n{section}:\n  {key}: {stored}\n"
    else:
        end = start + 1
        while end < len(lines) and (not lines[end].strip() or lines[end][:1] in " \t#"):
            end += 1
        for i in range(start + 1, end):
            match = item.match(lines[i].rstrip("\r\n"))
            if match:
                newline = lines[i][len(lines[i].rstrip("\r\n")):] or "\n"
                lines[i] = f"{match['indent']}{key}: {stored}{match['rest'] or ''}{newline}"
                break
        else:
            lines.insert(start + 1, f"  {key}: {stored}\n")
        new_text = "".join(lines)
    try:
        data = yaml.safe_load(new_text) or {}
        written = (data.get(section) or {}).get(key) if isinstance(data, dict) else None
    except (yaml.YAMLError, AttributeError):
        written = None
    if written == value:
        config_path.write_text(new_text, encoding="utf-8")
        return
    cfg = load_config(config_path)
    part = cfg.get(section) if isinstance(cfg.get(section), dict) else {}
    cfg[section] = {**part, key: value}
    save_config(cfg, config_path)


def _public_url_in(text: str) -> Any:
    """server.public_url aus einem YAML-Text, oder None (auch bei ungültigem YAML)."""
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return None
    server = data.get("server") if isinstance(data, dict) else None
    return server.get("public_url") if isinstance(server, dict) else None
