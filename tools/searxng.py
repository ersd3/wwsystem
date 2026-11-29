"""Eigene SearXNG (Websuche für die Recherche) mit Docker starten, stoppen und prüfen.

Aufruf im Projektordner:

    .venv/Scripts/python.exe tools/searxng.py start    # starten, prüfen, in config.yaml eintragen
    .venv/Scripts/python.exe tools/searxng.py status   # läuft sie, sucht sie?
    .venv/Scripts/python.exe tools/searxng.py stop     # anhalten

Voraussetzung: Docker (unter Windows Docker Desktop mit WSL 2), gestartet. Beim ersten Start
legt das Skript tools/searxng/.env mit einem zufälligen geheimen Schlüssel an (nicht in Git)
und Docker lädt das Abbild searxng/searxng. Die Suche ist nur auf diesem Rechner unter
http://127.0.0.1:8888 erreichbar. Der Container startet mit Docker von selbst wieder
(restart: unless-stopped).
"""
from __future__ import annotations

import argparse
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from lager import websearch  # noqa: E402
from lager.config import CONFIG_PATH, load_config  # noqa: E402

FOLDER = Path(__file__).resolve().parent / "searxng"
ENV_FILE = FOLDER / ".env"
URL = "http://127.0.0.1:8888"


def say(text: str) -> None:
    print(text, flush=True)


def docker(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    exe = shutil.which("docker")
    if exe is None:
        raise SystemExit(
            "Docker wurde nicht gefunden. Bitte Docker Desktop installieren und starten "
            "(Anleitung: HANDOVER.md, „SearXNG einrichten“)."
        )
    done = subprocess.run(
        [exe, "compose", *args], cwd=FOLDER, capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    if check and done.returncode != 0:
        detail = (done.stderr or done.stdout).strip().splitlines()
        raise SystemExit(f"docker compose {args[0]} ist fehlgeschlagen: {detail[-1] if detail else '?'}")
    return done


def ensure_secret() -> None:
    if ENV_FILE.exists():
        return
    ENV_FILE.write_text(f"SEARXNG_SECRET={secrets.token_hex(32)}\n", encoding="utf-8")
    say(f"Geheimer Schlüssel angelegt: {ENV_FILE} (bleibt auf diesem Rechner).")


def wait_ready(seconds: int = 90) -> str:
    """Wartet, bis SearXNG sucht; gibt den letzten Grund zurück (leer = sucht)."""
    deadline = time.monotonic() + seconds
    problem = "noch nicht geprüft"
    while time.monotonic() < deadline:
        problem = websearch.check(URL)
        if not problem:
            return ""
        time.sleep(3)
    return problem


def cmd_start(_args) -> int:
    ensure_secret()
    say("Starte SearXNG (beim ersten Mal lädt Docker das Abbild, das dauert etwas) …")
    docker("up", "-d")
    problem = wait_ready()
    if problem:
        say(f"SearXNG läuft, sucht aber noch nicht: {problem}")
        return 1
    say(f"SearXNG sucht unter {URL}.")
    if websearch.searxng_url(load_config(CONFIG_PATH)) != URL:
        websearch.set_searxng_url(load_config(CONFIG_PATH), URL, CONFIG_PATH)
        say("In config.yaml eingetragen (websearch.searxng_url). Läuft der Lager-Server, ihn neu starten "
            "oder die Adresse unter „KI und Websuche“ speichern.")
    return 0


def cmd_status(_args) -> int:
    done = docker("ps", "--format", "{{.Name}} {{.State}}", check=False)
    say(done.stdout.strip() or "Kein Container gestartet.")
    problem = websearch.check(URL)
    say(f"Suche: {'bereit' if not problem else problem}")
    return 0 if not problem else 1


def cmd_stop(_args) -> int:
    docker("down")
    say("SearXNG ist angehalten.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Eigene SearXNG fürs Lager (Docker).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("start", help="starten, prüfen und in config.yaml eintragen").set_defaults(func=cmd_start)
    sub.add_parser("status", help="läuft sie, sucht sie?").set_defaults(func=cmd_status)
    sub.add_parser("stop", help="anhalten").set_defaults(func=cmd_stop)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
