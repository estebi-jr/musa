"""Ajustes de la app, guardados en ~/.musa/settings.json."""

import threading
from pathlib import Path

from app import paths
from app.jsonfile import read_json, write_json

DEFAULTS = {
    "music_dir": str(Path.home() / "Music" / "Musa"),
    "format": "mp3",
    "quality": "balanced",
    "duration_tolerance": 10,
    "workers": 3,
    "use_youtube": True,
    "use_soundcloud": True,
    "embed_cover": True,
    "normalize": False,
    "number_files": False,
    "cookies": "off",
    "auto_update": True,
    "theme": "auto",
}

CHOICES = {
    "format": ("mp3", "m4a", "flac", "ogg", "wav"),
    "quality": ("high", "balanced", "small"),
    "cookies": ("off", "firefox", "edge", "chrome"),
    "theme": ("auto", "light", "dark"),
    "duration_tolerance": (4, 10, 20),
    "workers": (1, 2, 3, 4),
}


class Settings:
    """Lee y guarda ajustes, ignorando valores que no corresponden."""

    def __init__(self):
        self._lock = threading.Lock()
        stored = read_json(paths.SETTINGS_FILE, {})
        self._data = dict(DEFAULTS)
        for key, value in stored.items():
            if self._valid(key, value):
                self._data[key] = value

    @staticmethod
    def _valid(key, value) -> bool:
        """Indica si el valor es aceptable para ese ajuste."""
        if key not in DEFAULTS:
            return False
        if key in CHOICES:
            return value in CHOICES[key] and not isinstance(value, bool)
        if key == "music_dir":
            return isinstance(value, str) and Path(value).is_absolute()
        return isinstance(value, type(DEFAULTS[key]))

    def __getitem__(self, key):
        return self._data[key]

    def all(self) -> dict:
        """Copia de todos los ajustes."""
        with self._lock:
            return dict(self._data)

    def set(self, key, value) -> None:
        """Cambia un ajuste y lo guarda al tiro."""
        if not self._valid(key, value):
            raise ValueError(f"Valor no válido para {key}")
        with self._lock:
            self._data[key] = value
            write_json(paths.SETTINGS_FILE, self._data)
