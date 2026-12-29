"""Conexión con la cuenta de Spotify, solo para leer playlists.

Usa OAuth con PKCE: la contraseña se escribe en la página de Spotify y la app no guarda ninguna clave secreta.
La sesión queda cifrada con Windows y solo la puede abrir este usuario en este PC.
"""

import base64
import ctypes
import hashlib
import json
import logging
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Callable, Iterator, Optional

from app import paths

log = logging.getLogger("musa.account")

PORT = 8888
REDIRECT = f"http://127.0.0.1:{PORT}/callback"
SCOPES = "playlist-read-private playlist-read-collaborative"
AUTHORIZE = "https://accounts.spotify.com/authorize"
TOKEN = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
FIELDS = "next,items(is_local,item(type,is_local,uri,name,duration_ms,external_ids,artists(name),album(name,release_date)))"
PAGE = """<!doctype html><html lang="es"><meta charset="utf-8"><title>Musa</title>
<body style="margin:0;min-height:100vh;display:grid;place-items:center;background:#5B21D6;color:#fff;font:600 28px system-ui">%s</body></html>"""


class AccountError(RuntimeError):
    """No se pudo usar la cuenta de Spotify. code es la respuesta de Spotify, si la hubo."""

    def __init__(self, text: str, code: int = 0):
        super().__init__(text)
        self.code = code


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    """Cifra o descifra con la clave del usuario de Windows."""
    if sys.platform != "win32":
        raise AccountError("La sesión solo se puede guardar en Windows")
    crypt, kernel = ctypes.windll.crypt32, ctypes.windll.kernel32
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    source, result = _Blob(len(data), ctypes.create_string_buffer(data, len(data))), _Blob()
    work = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    if not work(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise AccountError("Windows no pudo abrir la sesión guardada")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel.LocalFree(result.data)


def _post(form: dict) -> dict:
    """Pide o renueva la sesión."""
    request = urllib.request.Request(TOKEN, data=urllib.parse.urlencode(form).encode())
    try:
        with urllib.request.urlopen(request, timeout=20) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read()).get("error", "")
        except (ValueError, AttributeError):
            detail = ""
        raise AccountError(f"Spotify rechazó la sesión ({detail or e.code})", e.code) from e


def _wait_for_code(state: str, url: str, timeout: float, cancelled: Callable[[], bool]) -> str:
    """Abre el navegador y espera la respuesta de Spotify en este PC."""
    answer = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parts = urllib.parse.urlparse(self.path)
            query = {k: v[0] for k, v in urllib.parse.parse_qs(parts.query).items()}
            # Sin el mismo "state" la respuesta no viene de este inicio de sesión.
            valid = parts.path == "/callback" and secrets.compare_digest(query.get("state", ""), state)
            if valid:
                answer.update(query)
            text = "Listo. Ya puedes volver a Musa." if valid and "code" in query else "No se conectó la cuenta." if valid else "Página no encontrada."
            self.send_response(200 if valid else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write((PAGE % text).encode())

        def log_message(self, *args):
            pass

    try:
        server = HTTPServer(("127.0.0.1", PORT), Handler)
    except OSError as e:
        raise AccountError(f"Otro programa está usando el puerto {PORT}") from e
    with server:
        server.timeout = 0.5
        webbrowser.open(url)
        limit = time.monotonic() + timeout
        while not answer and time.monotonic() < limit and not cancelled():
            server.handle_request()
    if "code" not in answer:
        raise AccountError("No se dio permiso en Spotify" if answer else "Se acabó el tiempo para aceptar en Spotify")
    return answer["code"]


def _small_image(images: list) -> str:
    """La portada más chica que se ve bien en una lista. Las que no dicen su tamaño son la única que hay."""
    known = sorted((i for i in images if (i.get("width") or 0) >= 100), key=lambda i: i["width"])
    return ((known or images or [{}])[0]).get("url", "")


class Account:
    """Una cuenta conectada. Guarda la sesión cifrada y la renueva sola."""

    def __init__(self, file: Optional[Path] = None):
        self.file = file or paths.SPOTIFY_FILE
        self._lock = threading.Lock()
        self._session = self._load()

    @property
    def connected(self) -> bool:
        return bool(self._session.get("refresh_token"))

    @property
    def client_id(self) -> str:
        return self._session.get("client_id", "")

    @property
    def name(self) -> str:
        return self._session.get("name", "")

    def _load(self) -> dict:
        try:
            return json.loads(_dpapi(self.file.read_bytes(), False))
        except (OSError, ValueError, AccountError):
            return {}

    def _store(self, session: dict) -> None:
        self._session = session
        self.file.write_bytes(_dpapi(json.dumps(session).encode(), True))

    def _save(self, token: dict) -> None:
        """Spotify puede no mandar un refresh_token nuevo; en ese caso sigue sirviendo el anterior."""
        self._store({
            **self._session, "access_token": token["access_token"], "expires": time.time() + token.get("expires_in", 3600) - 60,
            "refresh_token": token.get("refresh_token") or self._session.get("refresh_token", ""),
        })

    def connect(self, client_id: str, timeout: float = 300, cancelled: Callable[[], bool] = lambda: False) -> None:
        """Abre Spotify en el navegador y espera a que la persona acepte."""
        verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(24)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        url = AUTHORIZE + "?" + urllib.parse.urlencode({
            "client_id": client_id, "response_type": "code", "redirect_uri": REDIRECT, "scope": SCOPES,
            "state": state, "code_challenge_method": "S256", "code_challenge": challenge,
        })
        code = _wait_for_code(state, url, timeout, cancelled)
        token = _post({"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "client_id": client_id, "code_verifier": verifier})
        self._session = {"client_id": client_id}
        self._save(token)
        try:
            me = self.get("me")
        except (AccountError, OSError):
            self.disconnect()
            raise
        self._store({**self._session, "user": me["id"], "name": me.get("display_name") or me["id"]})

    def disconnect(self) -> None:
        """Borra la sesión de este PC. Solo recuerda el Client ID, que no es secreto."""
        self._store({"client_id": self.client_id})

    def _token(self, renew: bool = False) -> str:
        with self._lock:
            if not self.connected:
                raise AccountError("No hay una cuenta conectada")
            if renew or time.time() >= self._session["expires"]:
                try:
                    self._save(_post({"grant_type": "refresh_token", "refresh_token": self._session["refresh_token"], "client_id": self.client_id}))
                except AccountError as e:
                    if e.code in (400, 401):  # La sesión venció o la persona le quitó el acceso a Musa.
                        self.disconnect()
                        raise AccountError("La sesión venció", 401) from e
                    raise
            return self._session["access_token"]

    def get(self, path: str, **query) -> dict:
        """Lee de la API. Renueva la sesión si venció, respeta las pausas que pida Spotify y reintenta si se corta la conexión."""
        url = path if path.startswith(API + "/") else f"{API}/{path}"
        if query:
            url += "?" + urllib.parse.urlencode(query)
        renew, cuts = False, 0
        for _ in range(6):
            request = urllib.request.Request(url, headers={"Authorization": f"Bearer {self._token(renew)}"})
            try:
                with urllib.request.urlopen(request, timeout=20) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                wait = int(e.headers.get("Retry-After") or 1)
                if e.code == 401 and not renew:
                    renew = True
                elif (e.code == 429 or e.code >= 500) and wait <= 30:
                    time.sleep(wait)
                else:
                    raise AccountError(f"Spotify respondió {e.code}", e.code) from e
            except (OSError, HTTPException):
                cuts += 1
                if cuts == 3:
                    raise
                time.sleep(cuts)
        raise AccountError("Spotify pidió demasiadas pausas", 429)

    def _pages(self, path: str, **query) -> Iterator[dict]:
        """Recorre todas las páginas de una lista."""
        page = self.get(path, **query)
        while True:
            yield from (i for i in page.get("items") or [] if i)
            if not page.get("next"):
                return
            page = self.get(page["next"])

    def playlists(self) -> list:
        """Playlists propias y seguidas."""
        me = self._session.get("user") or self.get("me")["id"]
        return [{
            "id": p["id"], "name": p.get("name") or "Sin nombre", "mine": (p.get("owner") or {}).get("id") == me,
            "owner": (p.get("owner") or {}).get("display_name") or "", "public": p.get("public"), "collaborative": bool(p.get("collaborative")),
            "total": (p.get("items") or p.get("tracks") or {}).get("total"), "image": _small_image(p.get("images") or []),
        } for p in self._pages("me/playlists", limit=50)]

    def tracks(self, playlist_id: str, watch: Callable[[int], bool] = lambda count: True) -> tuple:
        """(canciones, cuántas ya no están en Spotify), en el mismo formato que entrega un CSV.

        Omite repetidas, pódcasts y archivos locales. watch recibe cuántas van leídas; si devuelve False, deja de leer.
        """
        found, seen, gone = [], set(), 0
        for count, entry in enumerate(self._pages(f"playlists/{playlist_id}/items", limit=100, fields=FIELDS)):
            if count % 50 == 0 and not watch(count):
                break
            t = entry.get("item") or entry.get("track")
            if not t:
                gone += 1
                continue
            if t.get("type") != "track" or t.get("is_local") or entry.get("is_local") or t.get("uri") in seen:
                continue
            seen.add(t.get("uri"))
            artists = [a["name"] for a in t.get("artists") or [] if a.get("name")]
            if not t.get("name") or not artists:  # Borradas que Spotify deja en la lista, pero vacías.
                gone += 1
                continue
            album = t.get("album") or {}
            found.append({
                "title": t["name"], "artists": artists,
                "album": album.get("name") or "", "date": album.get("release_date") or "", "duration": (t.get("duration_ms") or 0) / 1000,
                "genre": "", "isrc": (t.get("external_ids") or {}).get("isrc") or "", "uri": t.get("uri") or "",
            })
        return found, gone
