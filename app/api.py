"""Lo que la interfaz puede pedirle al programa. Cada método público es una acción de la ventana."""

import base64
import logging
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from http.client import HTTPException
from pathlib import Path

from app import __version__, account, importer, library, paths, sources, tagging, tools
from app.engine import Engine
from app.errors import Problem
from app.jsonfile import read_json, write_json
from app.matching import Track, duration_ok
from app.process import hidden_subprocess_kwargs
from app.settings import Settings

log = logging.getLogger("musa.api")

MAX_CSV = 20_000_000
TRUSTED = ("https://www.youtube.com/", "https://soundcloud.com/", "https://api.soundcloud.com/")


class Api:
    """Acciones de la interfaz. Se llaman por nombre con call()."""

    def __init__(self):
        paths.ensure()
        self.settings = Settings()
        self.engine = Engine(self.settings)
        self.window = None
        self.on_theme = lambda theme: None
        self._previews: dict = {}
        self._n = 0
        self._lock = threading.Lock()
        self._playlists = read_json(paths.PLAYLISTS_FILE, {})
        self._install = {"running": False, "tool": "", "progress": 0, "error": None}
        self.engine.hold = lambda: self._install["running"] and bool(tools.missing())
        self._copy = {"running": False, "done": 0, "total": 0, "name": "", "error": None, "result": None}
        self._copy_cancel = threading.Event()
        self.account = account.Account()
        self._spotify = {"connecting": False, "accepted": False, "reading": False, "done": 0, "total": 0, "name": "", "read": 0, "size": 0, "error": None, "result": None}
        self._spotify_cancel = threading.Event()
        self._lists: dict = {}  # Playlists de la cuenta, por id.

    def start(self) -> None:
        """Arranca la cola y busca actualizaciones de herramientas en segundo plano."""
        self.engine.start()
        threading.Thread(target=self._prepare, daemon=True).start()

    def _prepare(self) -> None:
        """Instala lo que falte. Una vez al día, busca versiones nuevas."""
        gone = tools.missing()
        if gone:
            self._run_install(gone)
            return
        stamp = paths.BIN / "revisado.txt"
        fresh = stamp.exists() and time.time() - stamp.stat().st_mtime < 86400
        if self.settings["auto_update"] and not fresh:
            self._run_install(["ytdlp", "js"])
            if not self._install["error"]:
                stamp.write_text("ok")
        if not self.engine.busy():
            tools.clean_old_versions()

    def call(self, method: str, args: list) -> dict:
        """Ejecuta una acción y devuelve {ok, data} o {ok: false, error}."""
        action = getattr(self, "do_" + str(method), None)
        if action is None:
            return {"ok": False, "error": Problem("unknown", "Acción desconocida").as_dict()}
        try:
            return {"ok": True, "data": action(*args)}
        except Problem as p:
            return {"ok": False, "error": p.as_dict()}
        except Exception:
            log.exception("Falló %s", method)
            return {"ok": False, "error": Problem("unknown", "Algo salió mal", f"El detalle quedó en {paths.LOG_FILE}").as_dict()}

    # ---- general ----

    def do_boot(self) -> dict:
        """Todo lo que la ventana necesita al abrir."""
        return {"version": __version__, "settings": self.settings.all(), "tools": tools.status(), "found": self.do_found(), "spotify": self._spotify_state()}

    def do_state(self, since: int = 0, epoch: str = "") -> dict:
        """Cambios en la cola, instalación y copia."""
        return {**self.engine.snapshot(since, epoch), "install": dict(self._install), "copy": dict(self._copy), "spotify": self._spotify_state()}

    def do_set(self, key: str, value) -> dict:
        """Cambia un ajuste."""
        try:
            self.settings.set(key, value)
        except ValueError as e:
            raise Problem("input", str(e)) from e
        if key == "theme":
            self.on_theme(value)
        return self.settings.all()

    def do_pick_music_dir(self) -> dict:
        """Elige la carpeta de música."""
        folder = self._pick_folder(self.settings["music_dir"])
        if folder:
            self.settings.set("music_dir", folder)
        return self.settings.all()

    def _pick_folder(self, start: str) -> str:
        """Diálogo de Windows para elegir carpeta."""
        if not self.window:
            return ""
        import webview

        start = start if os.path.isdir(start) else str(Path.home())
        kind = webview.FileDialog.FOLDER if hasattr(webview, "FileDialog") else webview.FOLDER_DIALOG
        chosen = self.window.create_file_dialog(kind, directory=start)
        return str(Path(chosen[0])) if chosen else ""

    def do_cover(self, uri: str) -> str:
        """Carátula de una canción de Spotify."""
        return tagging.cover_url({"uri": str(uri)})

    # ---- importar ----

    def do_found(self) -> list:
        """CSV de Exportify que ya están en Descargas, del más nuevo al más viejo."""
        out = []
        try:
            files = sorted((Path.home() / "Downloads").glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            return out
        for f in files[:40]:
            try:
                with open(f, "rb") as h:
                    head = h.read(600)
            except OSError:
                continue
            if b"Track Name" in head and b"Artist Name(s)" in head:
                name = importer.playlist_name(f.name)
                if name not in {o["name"] for o in out}:  # De "277.csv" y "277 (1).csv" queda el más nuevo.
                    out.append({"file": f.name, "name": name})
        return out[:8]

    def do_import_found(self, name: str) -> dict:
        """Abre uno de los CSV encontrados en Descargas."""
        if name not in {f["file"] for f in self.do_found()}:
            raise Problem("input", "Ese archivo ya no está en Descargas")
        return self._import_bytes(name, (Path.home() / "Downloads" / name).read_bytes())

    def do_import_csv(self, name: str, content: str) -> dict:
        """Abre un CSV arrastrado a la ventana."""
        return self._import_bytes(name, base64.b64decode(content))

    def _import_bytes(self, name: str, raw: bytes) -> dict:
        """Lee el contenido de un CSV."""
        if len(raw) > MAX_CSV:
            raise Problem("input", "El archivo es demasiado grande")
        if raw[:2] == b"PK":
            raise Problem("input", "Ese es un archivo de Excel (.xlsx)", "En Excel usa «Guardar como» y elige CSV, o sube el CSV original de Exportify.")
        return self._preview(importer.playlist_name(name), importer.parse_csv(importer.decode(raw)))

    def do_import_link(self, link: str) -> dict:
        """Abre un link de Spotify o YouTube."""
        found = importer.from_link(link)
        return self._preview(found["name"], found["tracks"], found["note"])

    def _guess_folder(self, title: str, tracks: list, spotify: str = "") -> str:
        """Carpeta con el nombre de la playlist.

        Solo usa otra si esa misma lista ya se guardó ahí, o si existe una carpeta hecha a mano con
        el mismo nombre sin emojis ni signos y alguna de estas canciones.
        """
        exact = library.folder_name(title)
        lists = list(self._playlists.items())
        for folder, saved in lists:
            if spotify and saved.get("spotify") == spotify:
                return folder  # La misma playlist, aunque le hayan cambiado el nombre.
        for folder, saved in lists:
            if saved["title"] == title and not (spotify and saved.get("spotify")):
                return folder
        taken = {folder.casefold() for folder, saved in lists if spotify and saved.get("spotify")}
        if exact.casefold() in taken:  # Otra playlist de la cuenta que se llama igual.
            return next(name for n in range(2, 1000) if (name := f"{exact[:74]} ({n})").casefold() not in taken)
        root, loose = Path(self.settings["music_dir"]), library.loose_name(title)
        if not loose or (root / exact).is_dir():
            return exact
        keys = {library.track_key(t) for t in tracks}
        try:
            for d in root.iterdir():
                if d.is_dir() and library.loose_name(d.name) == loose and keys & set(library.scan(d)):
                    return d.name
        except OSError:
            pass
        return exact

    def _preview(self, title: str, tracks: list, note: str = "", folder: str = "", spotify: str = "") -> dict:
        """Prepara la pantalla de revisión de una lista."""
        for n, t in enumerate(tracks, 1):
            t["number"] = n
        with self._lock:
            self._n += 1
            pid = str(self._n)
            self._previews[pid] = {"title": title, "tracks": tracks, "note": note, "spotify": spotify}
            for old in list(self._previews)[:-10]:
                del self._previews[old]
        return self.do_preview(pid, folder or self._guess_folder(title, tracks, spotify))

    def do_preview(self, pid: str, folder: str) -> dict:
        """Estado de cada canción de la lista en una carpeta."""
        p = self._previews.get(pid)
        if not p:
            raise Problem("input", "Vuelve a abrir la lista")
        folder = library.safe_name(folder, 80)
        states = library.compare(Path(self.settings["music_dir"]) / folder, p["tracks"], self.settings["duration_tolerance"])
        return {
            "id": pid, "title": p["title"], "folder": folder, "note": p["note"],
            "tracks": [{
                "title": t["title"], "artist": ", ".join(t["artists"]), "album": t["album"], "duration": t["duration"],
                "uri": t["uri"], "cover": t.get("cover", ""), "state": s["state"], "length": s.get("length"),
            } for t, s in zip(p["tracks"], states)],
        }

    def do_enqueue(self, pid: str, picks: list, folder: str) -> int:
        """Manda a la cola las canciones elegidas y recuerda la lista en la biblioteca."""
        p = self._previews.get(pid)
        if not p:
            raise Problem("input", "Vuelve a abrir la lista")
        folder = library.safe_name(folder, 80)
        self._remember(folder, p)
        chosen = [p["tracks"][int(i)] for i in picks if 0 <= int(i) < len(p["tracks"])]
        return self.engine.add(chosen, folder, replace=True)

    def _remember(self, folder: str, preview: dict) -> None:
        """Guarda una lista importada. En "Canciones sueltas" se van sumando."""
        with self._lock:
            tracks = preview["tracks"]
            saved = self._playlists.get(folder)
            if saved:
                known = {library.track_key(t): t for t in saved["tracks"]}
                for t in tracks:
                    old = known.get(library.track_key(t), {})
                    if old.get("chosen") and not t.get("chosen"):
                        t["chosen"] = old["chosen"]
                if folder == "Canciones sueltas":
                    fresh = {library.track_key(t) for t in tracks}
                    tracks = [t for t in saved["tracks"] if library.track_key(t) not in fresh] + tracks
            self._playlists[folder] = {"title": preview["title"], "tracks": tracks}
            source = preview.get("spotify") or (saved or {}).get("spotify")
            if source:
                self._playlists[folder]["spotify"] = source
            write_json(paths.PLAYLISTS_FILE, self._playlists)

    # ---- cuenta de Spotify ----

    def _spotify_state(self) -> dict:
        """Estado de la cuenta para la interfaz."""
        return {**self._spotify, "connected": self.account.connected, "user": self.account.name, "client_id": self.account.client_id, "redirect": account.REDIRECT}

    @staticmethod
    def _account_problem(e: Exception) -> Problem:
        """Explica por qué no se pudo usar la cuenta."""
        code = getattr(e, "code", 0)
        if code == 401:
            return Problem("spotify", "Tu sesión de Spotify venció", "Vuelve a conectar tu cuenta.")
        if code == 403:
            return Problem("spotify", "Spotify no autorizó esta cuenta", "El dueño de la app debe agregarla en «User Management» y tener Premium.")
        if code == 429:
            return Problem("spotify", "Spotify pidió una pausa", "Espera unos minutos y vuelve a intentar.")
        if isinstance(e, account.AccountError):
            return Problem("spotify", str(e))
        return Problem("network", "No pude conectarme a Spotify", "Revisa tu conexión y reintenta.")

    def do_spotify_connect(self, client_id: str) -> bool:
        """Abre Spotify en el navegador. El resultado llega por el estado."""
        client_id = str(client_id).strip().lower()
        if not re.fullmatch(r"[0-9a-f]{32}", client_id):
            raise Problem("input", "Ese Client ID no parece correcto", "Son 32 letras y números. Cópialo desde tu app en Spotify.")
        if self._spotify["connecting"]:
            return False
        self._spotify_cancel.clear()
        self._spotify.update(connecting=True, accepted=False, error=None)
        threading.Thread(target=self._connect, args=(client_id,), daemon=True).start()
        return True

    def _connect(self, client_id: str) -> None:
        """Espera a que la persona acepte en el navegador."""
        try:
            self.account.connect(client_id, cancelled=self._spotify_cancel.is_set)
            self._spotify["accepted"] = True
        except Exception as e:
            log.info("No se conectó Spotify: %s", e)
            if not self._spotify_cancel.is_set():
                self._spotify["error"] = self._account_problem(e).as_dict()
        finally:
            self._spotify["connecting"] = False

    def do_spotify_stop(self) -> None:
        """Deja de esperar al navegador, o de leer playlists."""
        self._spotify_cancel.set()

    def do_spotify_disconnect(self) -> None:
        """Olvida la sesión. No toca la música ni la biblioteca."""
        self._spotify_cancel.set()
        self._lists = {}
        self.account.disconnect()

    def do_spotify_playlists(self) -> list:
        """Playlists de la cuenta, con las que ya están en la biblioteca marcadas."""
        try:
            lists = self.account.playlists()
        except (account.AccountError, OSError, HTTPException) as e:
            raise self._account_problem(e) from e
        self._lists = {p["id"]: p for p in lists}
        ids, titles = {s.get("spotify") for s in self._playlists.values()}, {s["title"] for s in self._playlists.values() if not s.get("spotify")}
        return [{**p, "saved": p["id"] in ids or p["name"] in titles} for p in lists]

    def do_spotify_open(self, playlist_id: str) -> dict:
        """Abre una playlist para elegir canción por canción."""
        p = self._lists.get(playlist_id)
        if not p:
            raise Problem("input", "Vuelve a cargar tus playlists")
        try:
            tracks, gone = self.account.tracks(playlist_id)
        except (account.AccountError, OSError, HTTPException) as e:
            raise self._account_problem(e) from e
        if not tracks:
            raise Problem("input", "Esa playlist no tiene canciones")
        note = f"{gone} {'canción ya no está' if gone == 1 else 'canciones ya no están'} en Spotify." if gone else ""
        return self._preview(p["name"], tracks, note, spotify=playlist_id)

    def do_spotify_download(self, ids: list) -> bool:
        """Lee varias playlists y manda a la cola las canciones que falten de cada una."""
        chosen = [self._lists[i] for i in ids if i in self._lists]
        if self._spotify["reading"] or not chosen:
            return False
        self._spotify_cancel.clear()
        self._spotify.update(reading=True, done=0, total=len(chosen), name="", error=None, result=None)
        threading.Thread(target=self._read_playlists, args=(chosen,), daemon=True).start()
        return True

    def _watch_reading(self, count: int) -> bool:
        """Anota el avance. Devuelve False si la persona tocó Detener."""
        self._spotify["read"] = count
        return not self._spotify_cancel.is_set()

    def _read_playlists(self, chosen: list) -> None:
        """Lee en segundo plano. Las canciones con otro largo no se reemplazan sin preguntar: quedan avisadas en la Biblioteca."""
        result = {"added": 0, "have": 0, "gone": 0, "failed": []}
        try:
            for n, p in enumerate(chosen):
                if self._spotify_cancel.is_set():
                    break
                self._spotify.update(done=n, name=p["name"], read=0, size=p["total"] or 0)
                try:
                    tracks, gone = self.account.tracks(p["id"], self._watch_reading)
                except (account.AccountError, OSError, HTTPException) as e:
                    log.warning("No se leyó una playlist: %s", e)
                    result["failed"].append(p["name"])
                    self._spotify["error"] = self._account_problem(e).as_dict()
                    if not self.account.connected:
                        break
                    continue
                result["gone"] += gone
                if not tracks or self._spotify_cancel.is_set():
                    continue
                paused = self.engine.paused
                view = self._preview(p["name"], tracks, spotify=p["id"])
                picks = [i for i, t in enumerate(view["tracks"]) if t["state"] == "new"]
                result["added"] += self.do_enqueue(view["id"], picks, view["folder"])
                result["have"] += len(tracks) - len(picks)
                if paused and n:  # La cola se activa sola al sumar; si la pausaron mientras tanto, sigue en pausa.
                    self.engine.pause()
        except Exception:
            log.exception("Falló la lectura de playlists")
            self._spotify["error"] = Problem("unknown", "No pude leer todas las playlists", "Vuelve a intentar.").as_dict()
        finally:
            result["stopped"] = self._spotify_cancel.is_set()
            self._spotify.update(reading=False, result=result)

    # ---- cola ----

    def do_pause(self) -> None:
        """Pausa."""
        self.engine.pause()

    def do_resume(self) -> None:
        """Continúa."""
        self.engine.resume()

    def do_retry(self, ids: list = None) -> int:
        """Reintenta fallidas."""
        return self.engine.retry(ids)

    def do_cancel(self, ids: list = None) -> None:
        """Cancela. Sin ids cancela todo, también las playlists que faltan por leer."""
        if ids is None:
            self._spotify_cancel.set()
        self.engine.cancel(ids)

    def do_clear(self) -> None:
        """Limpia las terminadas."""
        self.engine.clear()

    def do_remove(self, item_id: str) -> None:
        """Quita una de la lista."""
        self.engine.remove(item_id)

    def do_options(self, item_id: str) -> list:
        """Versiones disponibles de una canción para elegir a mano."""
        item = self.engine.get(item_id)
        if not item:
            raise Problem("input", "Esa canción ya no está en la lista")
        t = item["track"]
        track = Track(t["title"], t["artists"], t.get("duration"), t.get("album") or "")
        return [{
            "title": c.title, "channel": c.channel, "duration": c.duration, "views": c.views, "source": c.source,
            "source_name": sources.NAMES[c.source], "url": c.url, "good": c.score > 0,
            "same_length": duration_ok(track.duration, c.duration, 3), "reason": c.reason,
        } for c in sources.all_options(track, self.settings)]

    def do_choose(self, item_id: str, option: dict) -> None:
        """Baja la versión elegida y recuerda que ese largo está bien."""
        url = str(option.get("url") or "")
        if not url.startswith(TRUSTED):
            raise Problem("input", "Versión no válida")
        item = self.engine.get(item_id)
        if not item:
            return
        with self._lock:
            for t in self._playlists.get(item["folder"], {}).get("tracks", []):
                if library.track_key(t) == library.track_key(item["track"]):
                    t["chosen"] = option.get("duration")
            write_json(paths.PLAYLISTS_FILE, self._playlists)
        self.engine.choose(item_id, {"url": url, "duration": option.get("duration"), "source": option.get("source", "")})

    # ---- biblioteca ----

    def do_library(self) -> dict:
        """Listas y carpetas de la biblioteca, con lo que falta o está mal."""
        root = Path(self.settings["music_dir"])
        out, disk = [], {f["name"]: f for f in library.folders(root)}
        for name in sorted({*disk, *self._playlists}, key=str.casefold):
            saved, on_disk = self._playlists.get(name), disk.get(name, {"count": 0, "size": 0})
            entry = {"name": name, "count": on_disk["count"], "size": on_disk["size"], "known": bool(saved)}
            if saved:
                states = [s["state"] for s in library.compare(root / name, saved["tracks"], self.settings["duration_tolerance"])]
                entry.update(total=len(states), ok=states.count("ok"), wrong=states.count("wrong"), new=states.count("new"),
                             covers=[t["uri"] for t in saved["tracks"][:4] if t.get("uri")])
            out.append(entry)
        return {"root": str(root), "folders": out}

    def do_open_saved(self, name: str) -> dict:
        """Abre una lista ya importada para revisarla."""
        saved = self._playlists.get(name)
        if not saved:
            raise Problem("input", "No tengo la lista de esa carpeta", "Importa su CSV para poder revisarla.")
        return self._preview(saved["title"], saved["tracks"], folder=name)

    def do_forget(self, name: str) -> None:
        """Olvida una lista. No borra música."""
        with self._lock:
            self._playlists.pop(name, None)
            write_json(paths.PLAYLISTS_FILE, self._playlists)

    def do_open(self, what: str, value: str = "") -> None:
        """Abre algo fuera de la app: una carpeta, un archivo de la cola o una versión para escucharla."""
        if what == "exportify":
            webbrowser.open("https://exportify.net")
        elif what == "author":
            webbrowser.open("https://estebi-jr.github.io/")
        elif what == "spotify":
            webbrowser.open("https://developer.spotify.com/dashboard")
        elif what == "url" and value.startswith(TRUSTED):
            webbrowser.open(value)
        elif what == "item":
            path = (self.engine.get(value) or {}).get("path", "")
            if not path or not os.path.isfile(path):
                raise Problem("input", "Ese archivo ya no está ahí")
            if sys.platform == "win32":
                subprocess.Popen(f'explorer /select,"{path}"', **hidden_subprocess_kwargs())
        elif what == "folder":
            root = Path(self.settings["music_dir"])
            target = root / library.safe_name(value, 80) if value else root
            if not target.is_dir():
                raise Problem("input", "Esa carpeta todavía no existe")
            if sys.platform == "win32":
                os.startfile(target)
        elif what == "log" and paths.LOG_FILE.exists() and sys.platform == "win32":
            os.startfile(paths.LOG_FILE)

    # ---- copiar a audífonos ----

    def do_devices(self) -> list:
        """Dispositivos conectados."""
        return library.devices()

    def do_copy(self, names: list, dest: str) -> bool:
        """Copia carpetas a un dispositivo, o a una carpeta que se elige si dest viene vacío."""
        if self._copy["running"]:
            return False
        if not dest:
            dest = self._pick_folder(str(Path.home()))
            if not dest:
                return False
        elif dest not in {d["path"] for d in library.devices()}:
            raise Problem("input", "Ese dispositivo ya no está conectado")
        root = Path(self.settings["music_dir"])
        if Path(dest).resolve() == root.resolve():
            raise Problem("input", "Esa es la carpeta donde ya está tu música")
        known = {f["name"] for f in library.folders(root)}
        chosen = [n for n in names if n in known]
        self._copy_cancel.clear()
        self._copy.update(running=True, done=0, total=0, name="", error=None, result=None)
        threading.Thread(target=self._run_copy, args=(root, chosen, Path(dest)), daemon=True).start()
        return True

    def _run_copy(self, root: Path, names: list, dest: Path) -> None:
        """Copia en segundo plano."""
        copied, cancelled = 0, False
        try:
            for name in names:
                self._copy.update(name=name, done=0, total=0)
                result = library.copy_folder(root / name, dest, lambda d, t: self._copy.update(done=d, total=t), self._copy_cancel.is_set)
                copied += result["copied"]
                cancelled = result["cancelled"]
                if cancelled:
                    break
            self._copy["result"] = {"copied": copied, "cancelled": cancelled}
        except Problem as p:
            self._copy["error"] = p.as_dict()
        except OSError as e:
            log.warning("Copia interrumpida: %s", e)
            self._copy["error"] = Problem("copy", "Se interrumpió la copia", "Revisa que el dispositivo siga conectado y vuelve a copiar: seguirá donde quedó.").as_dict()
        finally:
            self._copy["running"] = False

    def do_cancel_copy(self) -> None:
        """Detiene la copia."""
        self._copy_cancel.set()

    # ---- herramientas ----

    def do_tools(self) -> list:
        """Estado de las herramientas."""
        return tools.status()

    def do_install(self) -> bool:
        """Instala lo que falte y actualiza el resto."""
        if self._install["running"]:
            return False
        self._install.update(running=True, error=None, progress=0, tool="")
        threading.Thread(target=self._run_install, args=(["ytdlp", "js", "ffmpeg"],), daemon=True).start()
        return True

    def _install_one(self, name: str, tries: int = 3) -> None:
        """Instala una herramienta. Si se corta la conexión, vuelve a intentar."""
        for left in reversed(range(tries)):
            try:
                tools.install(name, lambda f: self._install.update(progress=round(f * 100)))
                return
            except (OSError, HTTPException) as e:
                if not left:
                    raise
                log.info("Reintento con %s: %s", name, e)
                time.sleep(2)

    def _run_install(self, names: list) -> None:
        """Instala una lista de herramientas."""
        self._install.update(running=True, error=None)
        for name in names:
            self._install.update(tool=tools.NAMES[name], progress=0)
            try:
                self._install_one(name)
            except Exception as e:
                log.warning("No se instaló %s: %s", name, e)
                if name in tools.missing():
                    self._install["error"] = Problem("tools", f"No se pudo descargar {tools.NAMES[name]}", "Revisa tu conexión y toca «Actualizar».").as_dict()
                elif isinstance(e, tools.ToolError):
                    self._install["error"] = Problem("tools", str(e)).as_dict()
        self._install.update(running=False)
