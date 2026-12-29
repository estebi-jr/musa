"""Servidor local solo para desarrollo: permite ver la interfaz en un navegador.

La app instalada no lo usa. Escucha únicamente en 127.0.0.1.
"""

import json
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from app import paths
from app.api import Api

PORT = 8765


def serve() -> None:
    """Levanta la interfaz en http://127.0.0.1:8765."""
    api = Api()
    api.start()

    class Handler(SimpleHTTPRequestHandler):
        """Sirve la carpeta web y /api."""

        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(paths.WEB), **kwargs)

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def do_POST(self):
            """Llama a una acción. Exige JSON y el mismo origen, para que otra web no pueda usarlo."""
            local = {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}
            if self.headers.get("Origin") not in local or self.headers.get("Content-Type") != "application/json":
                self.send_error(403)
                return
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
            data = json.dumps(api.call(body["method"], body["args"])).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            """Sin registro por cada pedido."""

    print(f"http://127.0.0.1:{PORT}", flush=True)
    try:
        ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
    finally:
        api.engine.close()


if __name__ == "__main__":
    sys.exit(serve())
