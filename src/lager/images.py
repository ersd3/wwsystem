"""Bauteilbild: das Bild, an dem man ein Bauteil auf einen Blick erkennt (KONZEPT.md D40).

Welches Bild das ist, steht in keiner Datei, sondern ergibt sich aus den Dateinamen im
Bauteil-Ordner (der Ordner ist die Wahrheit, wie bei der Bezeichnung):

    1. ein Bild mit dem Namen bild.<jpg|jpeg|png|webp|gif>, zuerst in images/
    2. sonst das erste Bild in images/ (sortiert wie beschriftet: foto-2 vor foto-10)
    3. sonst das erste Bild irgendwo im Bauteil-Ordner

Damit lässt sich das Bauteilbild auch im Explorer festlegen: die Datei bild.jpg nennen.
`set_main_image` macht dasselbe für Seite, CLI und API.
"""
from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from typing import Iterable

IMAGE_DIR = "images"
MAIN_STEM = "bild"
# Bilder, die jeder Browser zeigt. SVG gehört nicht dazu (kann Skripte enthalten).
PICTURE_EXTS = ("jpg", "jpeg", "png", "webp", "gif")

# Bildformate, erkannt am Anfang der Datei, nicht am Namen.
_FORMATS = (
    (b"\xff\xd8\xff", "jpg", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "png", "image/png"),
)


def detect(data: bytes) -> tuple[str, str] | None:
    """(Endung, MIME-Typ) eines Bildes nach seinem Inhalt; None, wenn es kein lesbares Format ist."""
    for magic, ext, mime in _FORMATS:
        if data.startswith(magic):
            return ext, mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    return None


def is_picture(rel_path: str) -> bool:
    """Ist das der Pfad eines Bildes, das sich als Bauteilbild eignet?"""
    return PurePosixPath(str(rel_path or "")).suffix.lower().lstrip(".") in PICTURE_EXTS


def _natural(text: str) -> list:
    return [
        (0, int(piece), "") if piece.isdigit() else (1, 0, piece)
        for piece in re.split(r"(\d+)", str(text).casefold()) if piece
    ]


def _rank(rel_path: str) -> tuple:
    pure = PurePosixPath(rel_path)
    named = pure.stem.casefold() == MAIN_STEM
    in_images = len(pure.parts) == 2 and pure.parts[0].casefold() == IMAGE_DIR
    return (0 if named else 1, 0 if in_images else 1, _natural(rel_path))


def main_image(paths: Iterable[str]) -> str:
    """Das Bauteilbild unter diesen Dateien (Pfade relativ zum Bauteil-Ordner); "" = keines."""
    pictures = [str(path) for path in paths if is_picture(path)]
    return min(pictures, key=_rank) if pictures else ""


def pictures_in(part_dir: Path) -> list[str]:
    """Alle Bilder eines Bauteil-Ordners, relativ und mit „/“, das Bauteilbild zuerst."""
    found = []
    for path in part_dir.rglob("*"):
        rel = path.relative_to(part_dir)
        if path.is_file() and not any(piece.startswith(".") for piece in rel.parts):
            if is_picture(rel.as_posix()):
                found.append(rel.as_posix())
    return sorted(found, key=_rank)


def _free_photo_name(folder: Path, ext: str) -> Path:
    number = 1
    while (folder / f"foto-{number}.{ext}").exists():
        number += 1
    return folder / f"foto-{number}.{ext}"


def set_main_image(part_dir: Path, rel_path: str) -> str:
    """Macht ein Bild des Bauteils zum Bauteilbild und gibt seinen neuen Pfad zurück.

    Das Bild heißt danach images/bild.<Endung>. Ein bisheriges images/bild.* wird nicht
    überschrieben, sondern bekommt den nächsten freien Namen foto-<n>.<Endung>. Ist das Bild
    schon das Bauteilbild, ändert sich nichts. ValueError mit Grund, wenn es nicht geht.
    """
    rel = PurePosixPath(str(rel_path or "").replace("\\", "/"))
    if not rel.parts or rel.is_absolute() or any(piece in ("..", ".") for piece in rel.parts):
        raise ValueError("Ungültiger Dateipfad.")
    source = part_dir.joinpath(*rel.parts)
    if not source.is_file():
        raise ValueError(f"Datei nicht gefunden: {rel.as_posix()}")
    try:
        source.resolve().relative_to(part_dir.resolve())
    except ValueError:
        raise ValueError("Ungültiger Dateipfad.") from None
    if not is_picture(rel.as_posix()):
        raise ValueError(
            f"{rel.name} ist kein Bild, das sich als Bauteilbild eignet "
            f"(möglich: {', '.join(PICTURE_EXTS)})."
        )
    folder = part_dir / IMAGE_DIR
    ext = source.suffix.lower().lstrip(".")
    target = folder / f"{MAIN_STEM}.{ext}"
    if source.resolve() == target.resolve():
        return f"{IMAGE_DIR}/{target.name}"
    try:
        folder.mkdir(exist_ok=True)
        for other_ext in PICTURE_EXTS:
            old = folder / f"{MAIN_STEM}.{other_ext}"
            if old.is_file() and old.resolve() != source.resolve():
                old.rename(_free_photo_name(folder, other_ext))
        source.rename(target)
    except OSError as e:
        raise ValueError(
            f"{rel.name} lässt sich nicht umbenennen. Ist die Datei gerade geöffnet? ({e})"
        ) from e
    return f"{IMAGE_DIR}/{target.name}"
