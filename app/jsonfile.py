"""Lectura y escritura segura de JSON: si se corta la luz a mitad, queda la versión anterior."""

import json
import os
import threading
from pathlib import Path


def read_json(path: Path, default):
    """Devuelve el contenido, o default si falta, está dañado o es de otro tipo."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def write_json(path: Path, data) -> None:
    """Escribe a un archivo temporal y lo cambia de una vez."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
