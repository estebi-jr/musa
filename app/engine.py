"""Cola de descargas: varias a la vez, con pausa, reintentos y memoria entre sesiones."""

import logging
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from app import library, paths, sources, tagging, tools
from app.errors import COOLDOWN_CODES, STOP_CODES, Problem, from_output, problem
from app.jsonfile import read_json, write_json
from app.matching import Track, duration_ok
from app.process import kill_tree, popen

log = logging.getLogger("musa.engine")

ACTIVE = ("searching", "downloading", "converting")
MAX_VERSIONS = 5          # Cuántas versiones distintas probar antes de rendirse.
COOLDOWN = 90             # Segundos sin tocar YouTube cuando pide calma.
_PROGRESS = re.compile(r"^PROG\s+([\d.]+)%")
_QUALITY = {"high": "0", "balanced": "192K", "small": "128K"}


class Cancelled(Exception):
    """La canción se canceló o la app se está cerrando."""


class Engine:
    """Administra la cola. La interfaz pregunta por cambios con snapshot()."""

    def __init__(self, settings):
        self.settings = settings
        self._lock = threading.RLock()
        self._wake = threading.Condition(self._lock)
        self._items: list = []
        self._by_id: dict = {}
        self._rev = 0
        self._epoch = uuid.uuid4().hex[:8]
        self._procs: dict = {}
        self._running: set = set()
        self._dirty = False
        self._closing = False
        self.paused = False
        self.hold = lambda: False  # La app lo usa para esperar mientras se instalan las herramientas.
        self._cool_until = 0.0
        self._refresh_tried = 0.0
        self._load()
        self._threads = [threading.Thread(target=self._worker, args=(n,), daemon=True) for n in range(4)]
        self._saver = threading.Thread(target=self._save_loop, daemon=True)

    def start(self) -> None:
        """Enciende los trabajadores."""
        for t in [*self._threads, self._saver]:
            t.start()

    # ---- cola ----

    def _load(self) -> None:
        """Recupera la cola de la sesión anterior, en pausa si quedaba algo pendiente."""
        for item in read_json(paths.QUEUE_FILE, []):
            if not isinstance(item, dict) or not item.get("track", {}).get("artists"):
                continue
            if item["status"] in ACTIVE:
                item["status"] = "pending"
            item["progress"] = 0
            self._append(item)
        self.paused = any(i["status"] == "pending" for i in self._items)

    def _append(self, item: dict) -> None:
        """Agrega un elemento y marca el cambio."""
        self._items.append(item)
        self._by_id[item["id"]] = item
        self._touch(item)

    def _touch(self, item: dict) -> None:
        """Marca un elemento como cambiado."""
        self._rev += 1
        item["rev"] = self._rev
        self._dirty = True

    def _update(self, item: dict, **values) -> None:
        """Cambia campos de un elemento."""
        with self._lock:
            if any(item.get(k) != v for k, v in values.items()):
                item.update(values)
                self._touch(item)

    def add(self, tracks: list, folder: str, replace: bool = False) -> int:
        """Suma canciones a la cola, sin repetir las que ya esperan. Devuelve cuántas entraron."""
        added = 0
        with self._lock:
            waiting = {(i["folder"], library.track_key(i["track"])): i for i in self._items if i["status"] != "done"}
            for track in tracks:
                spot = (folder, library.track_key(track))
                old = waiting.get(spot)
                if old:
                    if old["status"] in ("pending", *ACTIVE):
                        continue
                    self._items.remove(old)
                    del self._by_id[old["id"]]
                item = {"id": uuid.uuid4().hex[:12], "track": track, "folder": folder, "status": "pending", "progress": 0,
                        "error": None, "match": None, "path": "", "replace": replace, "number": track.get("number") or 0}
                waiting[spot] = item
                self._append(item)
                added += 1
            self.paused = False
            self._rev += 1
            self._wake.notify_all()
        return added

    def snapshot(self, since: int = 0, epoch: str = "") -> dict:
        """Cambios desde una revisión, más los totales."""
        with self._lock:
            if epoch != self._epoch:
                since = 0
            counts = {}
            for i in self._items:
                counts[i["status"]] = counts.get(i["status"], 0) + 1
            return {
                "epoch": self._epoch, "rev": self._rev, "paused": self.paused, "counts": counts,
                "cooldown": max(0, round(self._cool_until - time.time())),
                "order": [i["id"] for i in self._items] if self._rev != since else None,
                "items": [self._public(i) for i in self._items if i["rev"] > since],
            }

    @staticmethod
    def _public(item: dict) -> dict:
        """Lo que la interfaz necesita de un elemento."""
        t = item["track"]
        return {
            "id": item["id"], "title": t["title"], "artist": ", ".join(t["artists"]), "duration": t.get("duration"),
            "uri": t.get("uri") or "", "cover": t.get("cover") or "", "folder": item["folder"], "status": item["status"],
            "progress": item["progress"], "error": item["error"], "match": item["match"], "path": item["path"],
        }

    def pause(self) -> None:
        """Deja terminar las que van en curso y no empieza nuevas."""
        with self._lock:
            self.paused = True
            self._rev += 1

    def resume(self) -> None:
        """Sigue con la cola."""
        with self._lock:
            self.paused = False
            self._rev += 1
            self._wake.notify_all()

    def retry(self, ids: list = None) -> int:
        """Vuelve a intentar las fallidas o canceladas."""
        with self._lock:
            chosen = [i for i in self._items if i["status"] in ("failed", "cancelled") and (ids is None or i["id"] in ids)]
            for i in chosen:
                i.update(status="pending", progress=0, error=None)
                self._touch(i)
            self.paused = False
            self._rev += 1
            self._wake.notify_all()
            return len(chosen)

    def choose(self, item_id: str, option: dict) -> None:
        """Descarga una versión elegida a mano."""
        with self._lock:
            item = self._by_id.get(item_id)
            if not item or item["status"] in ACTIVE:
                return
            item["track"] = {**item["track"], "url": option["url"], "chosen": option.get("duration"), "source": option.get("source", "")}
            item.update(status="pending", progress=0, error=None, replace=True)
            self._touch(item)
            self.paused = False
            self._wake.notify_all()

    def cancel(self, ids: list = None) -> None:
        """Cancela canciones pendientes o en curso. Sin ids, todas."""
        with self._lock:
            procs = []
            for i in self._items:
                if (ids is None or i["id"] in ids) and i["status"] in ("pending", *ACTIVE):
                    procs.append(self._procs.get(i["id"]))
                    i.update(status="cancelled", progress=0, error=None)
                    self._touch(i)
        for proc in filter(None, procs):
            kill_tree(proc)

    def clear(self) -> None:
        """Saca de la lista lo que ya terminó. No borra archivos."""
        with self._lock:
            self._items = [i for i in self._items if i["status"] in ("pending", "failed", *ACTIVE)]
            self._by_id = {i["id"]: i for i in self._items}
            self._rev += 1
            self._dirty = True

    def remove(self, item_id: str) -> None:
        """Saca una canción de la lista, sin borrar su archivo."""
        self.cancel([item_id])
        with self._lock:
            item = self._by_id.pop(item_id, None)
            if item:
                self._items.remove(item)
                self._rev += 1
                self._dirty = True

    def get(self, item_id: str) -> dict:
        """Elemento por id."""
        with self._lock:
            return self._by_id.get(item_id)

    def busy(self) -> bool:
        """Indica si hay descargas en curso."""
        with self._lock:
            return any(i["status"] in ACTIVE for i in self._items)

    def close(self) -> None:
        """Detiene todo y guarda la cola para la próxima vez."""
        with self._lock:
            self._closing = True
            procs = list(self._procs.values())
            self._wake.notify_all()
        for proc in procs:
            kill_tree(proc)
        self._save()
        library.save_cache()
        tagging.save_covers()

    def _save(self) -> None:
        """Guarda la cola en disco."""
        with self._lock:
            self._dirty = False
            data = [{k: v for k, v in i.items() if k != "rev"} for i in self._items]
        write_json(paths.QUEUE_FILE, data)

    def _save_loop(self) -> None:
        """Guarda cada pocos segundos si algo cambió."""
        while not self._closing:
            time.sleep(3)
            if self._dirty and not self._closing:
                try:
                    self._save()
                    tagging.save_covers()
                except OSError as e:
                    log.warning("No se pudo guardar la cola: %s", e)

    # ---- trabajo ----

    def _next(self, number: int):
        """Espera hasta que haya algo que hacer. None al cerrar."""
        with self._lock:
            while not self._closing:
                if not self.paused and number < self.settings["workers"] and not self.hold():
                    for item in self._items:
                        # Si se canceló y reintentó al tiro, espera a que el intento anterior termine de cerrarse.
                        if item["status"] == "pending" and item["id"] not in self._running:
                            self._running.add(item["id"])
                            item.update(status="searching", progress=0, error=None)
                            self._touch(item)
                            return item
                self._wake.wait(timeout=2)
        return None

    def _worker(self, number: int) -> None:
        """Procesa canciones hasta que se cierre la app."""
        while (item := self._next(number)) is not None:
            work = paths.TMP / item["id"]
            try:
                self._process(item, work)
            except Cancelled:
                pass
            except Problem as p:
                self._fail(item, p)
            except OSError as e:
                log.exception("Error de disco")
                self._fail(item, problem("disk" if e.errno == 28 else "write"))
            except Exception:
                log.exception("Error inesperado con %s", item["track"]["title"])
                self._fail(item, problem("unknown"))
            finally:
                shutil.rmtree(work, ignore_errors=True)
                with self._lock:
                    self._running.discard(item["id"])
                    self._wake.notify_all()

    def _fail(self, item: dict, p: Problem) -> None:
        """Marca un fallo, salvo que ya estuviera cancelada."""
        if item["status"] in ACTIVE:
            log.warning("Falló %s: %s", item["track"]["title"], p.code)
            self._update(item, status="failed", progress=0, error=p.as_dict())

    def _check(self, item: dict) -> None:
        """Corta si la canción fue cancelada."""
        if self._closing or item["status"] not in ACTIVE:
            raise Cancelled

    def _process(self, item: dict, work: Path) -> None:
        """Busca, descarga, comprueba, etiqueta y guarda una canción."""
        if any(t in tools.missing() for t in ("ytdlp", "ffmpeg")):
            raise problem("tools")
        track, tolerance = item["track"], self.settings["duration_tolerance"]
        folder = Path(self.settings["music_dir"]) / item["folder"]
        old = library.scan(folder).get(library.track_key(track))
        if old and not item["replace"]:
            length = library.audio_length(old)
            if length and (not track.get("duration") or abs(length - track["duration"]) <= tolerance + 2):
                self._update(item, status="done", progress=100, path=str(old), match={"skipped": True, "duration": length})
                return

        audio = self._from_url(item, work) if track.get("url") else self._from_search(item, work)
        self._check(item)
        self._update(item, status="converting", progress=100)
        image = tagging.cover_bytes(track) if self.settings["embed_cover"] else None
        try:
            tagging.write_tags(audio, track, image, item["number"])
        except Exception as e:
            log.warning("Sin etiquetas en %s: %s", track["title"], e)
        self._check(item)
        self._update(item, status="done", progress=100, path=str(self._store(item, audio, folder, old)))

    def _store(self, item: dict, audio: Path, folder: Path, old) -> Path:
        """Mueve el archivo a su carpeta. La versión anterior va a la papelera."""
        folder.mkdir(parents=True, exist_ok=True)
        stem = library.file_stem(item["track"])
        if self.settings["number_files"] and item["number"]:
            stem = f"{item['number']:02d} - {stem}"
        target = folder / (stem + audio.suffix)
        partial = folder / f".{item['id']}{audio.suffix}.parte"
        try:
            shutil.move(audio, partial)
            for previous in {p for p in (old, target) if p and Path(p).exists()}:
                from send2trash import send2trash

                send2trash(str(previous))
            os.replace(partial, target)
        finally:
            partial.unlink(missing_ok=True)
        return target

    def _from_url(self, item: dict, work: Path) -> Path:
        """Descarga una versión puntual, elegida a mano o pegada como link."""
        track = item["track"]
        wanted = track.get("chosen") or track.get("duration")
        self._update(item, match={"title": track["title"], "source": track.get("source") or "youtube", "url": track["url"], "duration": wanted, "manual": True})
        audio = self._download_healing(item, track["url"], work)
        return audio

    def _from_search(self, item: dict, work: Path) -> Path:
        """Prueba versiones de la mejor a la peor hasta que una resulte."""
        data, tolerance = item["track"], self.settings["duration_tolerance"]
        track = Track(data["title"], data["artists"], data.get("duration"), data.get("album") or "")
        error, tried = None, 0
        for cand in sources.candidates(track, self.settings):
            self._check(item)
            if cand.source != "soundcloud" and time.time() < self._cool_until:
                error = error or problem("limit")
                continue
            tried += 1
            self._update(item, status="searching", progress=0, match={
                "title": cand.title, "channel": cand.channel, "source": cand.source, "url": cand.url,
                "duration": cand.duration, "score": cand.score})
            try:
                audio = self._download_healing(item, cand.url, work / str(tried))
                real = library.audio_length(audio)
                if duration_ok(track.duration, real, tolerance + 2):
                    self._update(item, match={**item["match"], "duration": real})
                    return audio
                error = problem("length")  # Pasa con vistas previas de 30 segundos
            except Problem as p:
                log.info("Versión descartada (%s): %s", p.code, cand.url)
                if p.code in STOP_CODES:
                    raise
                if p.code in COOLDOWN_CODES:
                    self._cool_until = time.time() + COOLDOWN
                error = p if not error or p.code != "gone" else error
            if tried >= MAX_VERSIONS:
                break
        self._check(item)
        self._update(item, match=None)
        raise error or problem("no_match")

    def _download_healing(self, item: dict, url: str, work: Path) -> Path:
        """Descarga; si YouTube cambió algo, actualiza yt-dlp una vez y reintenta."""
        try:
            return self._download(item, url, work)
        except Problem as p:
            if p.code != "js":
                raise
            with self._lock:
                due = time.time() - self._refresh_tried > 1800
                if due:
                    self._refresh_tried = time.time()
            changed = False
            if due:
                for tool in ("ytdlp", "js"):
                    try:
                        changed = tools.install(tool) or changed
                    except Exception as e:
                        log.warning("No se pudo actualizar %s: %s", tool, e)
            if not changed:
                raise
            self._check(item)
            return self._download(item, url, work)

    def _command(self, url: str, work: Path) -> list:
        """Línea de comando de yt-dlp."""
        fmt = self.settings["format"]
        cmd = [
            tools.ytdlp(), "--ignore-config", "--no-playlist", "--newline", "--no-mtime",
            "--progress-template", "download:PROG %(progress._percent_str)s",
            "--socket-timeout", "20", "--retries", "3", "--fragment-retries", "5", "-N", "3",
            "-f", "ba[ext=m4a]/ba/b" if fmt == "m4a" else "ba/b",
            "-x", "--audio-format", {"ogg": "vorbis"}.get(fmt, fmt), "--audio-quality", _QUALITY[self.settings["quality"]],
            "--ffmpeg-location", str(Path(tools.ffmpeg()).parent), "-o", str(work / "audio.%(ext)s"),
        ]
        runtime = tools.js_runtime()
        if runtime:
            cmd += ["--no-js-runtimes", "--js-runtimes", f"{runtime[0]}:{runtime[1]}"]
        if self.settings["normalize"]:
            cmd += ["--postprocessor-args", "ExtractAudio:-af loudnorm=I=-14:TP=-1.5:LRA=11 -ar 44100"]
        if self.settings["cookies"] != "off" and "soundcloud" not in url:
            cmd += ["--cookies-from-browser", self.settings["cookies"]]
        return [*cmd, "--", url]

    def _download(self, item: dict, url: str, work: Path) -> Path:
        """Ejecuta yt-dlp y devuelve el archivo de audio."""
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        with self._lock:
            self._check(item)
            proc = popen(self._command(url, work))
            self._procs[item["id"]] = proc
        lines = []
        try:
            for raw in proc.stdout:
                line = raw.rstrip()
                found = _PROGRESS.match(line)
                if item["status"] not in ACTIVE:
                    continue
                if found:
                    self._update(item, status="downloading", progress=min(99, int(float(found.group(1)))))
                elif line.startswith("[ExtractAudio]"):
                    self._update(item, status="converting", progress=100)
                else:
                    lines.append(line)
            code = proc.wait()
        finally:
            with self._lock:
                self._procs.pop(item["id"], None)
        self._check(item)
        audio = next((p for p in work.iterdir() if p.suffix.lower() in library.AUDIO and p.stem == "audio"), None)
        if code == 0 and audio:
            return audio
        log.warning("yt-dlp (%s) %s: %s", code, url, " | ".join(lines[-4:]))
        raise from_output(lines)
