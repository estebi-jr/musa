"""Carpetas de datos de la app.

Todo vive en ~/.musa (no junto al .exe), así actualizar o mover el programa no borra nada.
MUSA_HOME permite usar otra carpeta, por ejemplo en los tests.
"""

import os
from pathlib import Path

HOME = Path(os.environ.get("MUSA_HOME") or Path.home() / ".musa")
BIN = HOME / "bin"
TMP = HOME / "tmp"
SETTINGS_FILE = HOME / "settings.json"
QUEUE_FILE = HOME / "queue.json"
PLAYLISTS_FILE = HOME / "playlists.json"
COVERS_FILE = HOME / "covers.json"
DURATIONS_FILE = HOME / "durations.json"
SPOTIFY_FILE = HOME / "spotify.bin"
LOG_FILE = HOME / "musa.log"
WEB = Path(__file__).resolve().parent / "web"


def ensure() -> None:
    """Crea las carpetas de datos si faltan."""
    for folder in (HOME, BIN, TMP):
        folder.mkdir(parents=True, exist_ok=True)
