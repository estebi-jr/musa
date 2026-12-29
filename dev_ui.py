"""Abre la interfaz en un navegador para desarrollarla: http://127.0.0.1:8765

Usa .dev-home como carpeta de datos, para no mezclar pruebas con la app real.
"""

import logging
import os
from pathlib import Path

if __name__ == "__main__":
    os.environ.setdefault("MUSA_HOME", str(Path(__file__).resolve().parent / ".dev-home"))
    logging.basicConfig(level=logging.INFO)

    from app.server import serve

    serve()
