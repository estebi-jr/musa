"""Herramientas externas: yt-dlp, un motor de JavaScript y FFmpeg.

Se descargan solas desde sus publicaciones oficiales y se verifica su huella SHA-256 antes de usarlas.
Cada versión va en su propia carpeta, así actualizar nunca pisa un programa en uso.
"""

import hashlib
import json
import logging
import os
import re
import shutil
import sys
import threading
import time
import urllib.request
import zipfile
from http.client import HTTPException
from pathlib import Path
from typing import Callable, Optional

from app import paths
from app.process import run

log = logging.getLogger("musa.tools")
STALL = 10  # Segundos sin avanzar antes de reconectar.
MIN_SPEED = 20_000  # Bytes por segundo. Más lento que esto cuenta como estancada.

UA = {"User-Agent": "Musa/1"}
MIN_NODE = 22
EXE = ".exe" if os.name == "nt" else ""
NAMES = {"ytdlp": "yt-dlp", "js": "Deno", "ffmpeg": "FFmpeg"}

_install_lock = threading.Lock()
_cache: dict = {}


class ToolError(RuntimeError):
    """No se pudo descargar o verificar una herramienta."""


def _version_key(folder: Path) -> tuple:
    """Clave para ordenar carpetas como yt-dlp-2026.12.12 por versión."""
    return tuple(int(n) for n in re.findall(r"\d+", folder.name))


def _installed(prefix: str, exe: str) -> Optional[Path]:
    """Ejecutable de la versión más nueva instalada por la app."""
    folders = [p for p in paths.BIN.glob(f"{prefix}-*") if (p / exe).is_file()]
    return max(folders, key=_version_key) / exe if folders else None


def ytdlp() -> Optional[str]:
    """Ruta de yt-dlp. Nunca usa una del sistema, que podría estar vieja."""
    found = _installed("yt-dlp", "yt-dlp" + EXE)
    if found:
        return str(found)
    return shutil.which("yt-dlp") if os.name != "nt" else None


def _node_ok(path: str) -> bool:
    """Indica si ese Node.js es lo bastante nuevo."""
    if path not in _cache:
        try:
            out = run([path, "--version"], 10).stdout
            _cache[path] = int(out.strip().lstrip("v").split(".")[0]) >= MIN_NODE
        except Exception:
            _cache[path] = False
    return _cache[path]


def js_runtime() -> Optional[tuple]:
    """(nombre, ruta) del motor de JavaScript que YouTube exige. Prefiere Deno, que corre aislado."""
    deno = _installed("deno", "deno" + EXE) or shutil.which("deno")
    if deno:
        return "deno", str(deno)
    node = shutil.which("node")
    return ("node", node) if node and _node_ok(node) else None


def ffmpeg() -> Optional[str]:
    """Ruta de ffmpeg, siempre acompañado de ffprobe."""
    found = _installed("ffmpeg", "ffmpeg" + EXE)
    if found:
        return str(found)
    system = shutil.which("ffmpeg")
    if system and Path(system).with_name("ffprobe" + EXE).is_file():
        return system
    return None


def _label(path: Optional[str], prefix: str) -> str:
    """Versión legible sacada del nombre de carpeta."""
    if not path:
        return ""
    folder = Path(path).parent.name
    return folder[len(prefix) + 1:] if folder.startswith(prefix + "-") else "del sistema"


def status() -> list:
    """Estado de cada herramienta para mostrar en Ajustes."""
    js = js_runtime()
    js_name = {"deno": "Deno", "node": "Node.js"}.get(js[0] if js else "", "Motor de JavaScript")
    return [
        {"id": "ytdlp", "name": "yt-dlp", "what": "Baja el audio", "ok": bool(ytdlp()), "version": _label(ytdlp(), "yt-dlp")},
        {"id": "js", "name": js_name, "what": "YouTube lo exige para entregar el audio", "ok": bool(js),
         "version": _label(js[1], "deno") if js else ""},
        {"id": "ffmpeg", "name": "FFmpeg", "what": "Convierte a MP3", "ok": bool(ffmpeg()), "version": _label(ffmpeg(), "ffmpeg")},
    ]


def missing() -> list:
    """Ids de las herramientas que faltan."""
    return [t["id"] for t in status() if not t["ok"]]


def _get_text(url: str) -> str:
    """Descarga un texto corto."""
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=STALL) as r:
        return r.read(2_000_000).decode("utf-8", "replace")


def _latest_tag(repo: str) -> str:
    """Última versión publicada en GitHub, leída de la redirección para no gastar cuota de la API."""
    request = urllib.request.Request(f"https://github.com/{repo}/releases/latest", headers=UA, method="HEAD")
    with urllib.request.urlopen(request, timeout=STALL) as r:
        tag = r.url.rstrip("/").rsplit("/", 1)[-1]
    if not re.fullmatch(r"v?[\d.]+", tag):
        raise ToolError(f"Versión inesperada de {repo}")
    return tag


def _sha_from(text: str, filename: str) -> str:
    """Huella SHA-256 publicada para un archivo."""
    for line in text.splitlines():
        found = re.search(r"\b[0-9a-fA-F]{64}\b", line)
        if found and line.strip().endswith(filename):
            return found.group(0).lower()
    only = re.findall(r"\b[0-9a-fA-F]{64}\b", text)
    if len(only) == 1:
        return only[0].lower()
    raise ToolError(f"No se encontró la huella de {filename}")


def _github_sha(repo: str, tag: str, filename: str) -> str:
    """Huella SHA-256 que GitHub calcula para un archivo publicado."""
    release = json.loads(_get_text(f"https://api.github.com/repos/{repo}/releases/tags/{tag}"))
    digest = next((a.get("digest") or "" for a in release.get("assets", []) if a.get("name") == filename), "")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ToolError(f"No se encontró la huella de {filename}")
    return digest.removeprefix("sha256:")


def _source(tool: str) -> tuple:
    """(prefijo, versión, url, huella) de la última versión de una herramienta."""
    if tool == "ytdlp":
        tag = _latest_tag("yt-dlp/yt-dlp")
        base = f"https://github.com/yt-dlp/yt-dlp/releases/download/{tag}"
        return "yt-dlp", tag, f"{base}/yt-dlp_win.zip", lambda: _sha_from(_get_text(f"{base}/SHA2-256SUMS"), "yt-dlp_win.zip")
    if tool == "js":
        tag = _latest_tag("denoland/deno")
        name = "deno-x86_64-pc-windows-msvc.zip"
        url = f"https://github.com/denoland/deno/releases/download/{tag}/{name}"
        return "deno", tag.lstrip("v"), url, lambda: _sha_from(_get_text(url + ".sha256sum"), name)
    try:
        # El mismo autor publica en GitHub y en gyan.dev. GitHub es mucho más rápido.
        version = _latest_tag("GyanD/codexffmpeg")
        name = f"ffmpeg-{version}-essentials_build.zip"
        return "ffmpeg", version, f"https://github.com/GyanD/codexffmpeg/releases/download/{version}/{name}", lambda: _github_sha("GyanD/codexffmpeg", version, name)
    except (OSError, ToolError) as e:
        log.info("FFmpeg desde gyan.dev: %s", e)
    base = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
    version = _get_text(base + ".ver").strip()
    if not re.fullmatch(r"[\d.]+", version):
        raise ToolError("Versión inesperada de FFmpeg")
    return "ffmpeg", version, base, lambda: _sha_from(_get_text(base + ".sha256"), "ffmpeg-release-essentials.zip")


def _download(url: str, dest: Path, sha: str, progress: Callable[[float], None], tries: int = 6) -> None:
    """Descarga un archivo y comprueba su huella. Si la conexión se corta o se estanca, sigue desde donde iba."""
    dest.write_bytes(b"")
    for left in reversed(range(tries)):
        try:
            _fetch(url, dest, progress)
            break
        except (OSError, HTTPException) as e:
            if not left:
                raise
            log.info("Reconectando: %s", e)
            time.sleep(1)
    with open(dest, "rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != sha:
            raise ToolError("La descarga no pasó la verificación de seguridad (SHA-256)")


def _fetch(url: str, dest: Path, progress: Callable[[float], None]) -> None:
    """Baja lo que falte del archivo por una sola conexión."""
    done = dest.stat().st_size
    request = urllib.request.Request(url, headers={**UA, **({"Range": f"bytes={done}-"} if done else {})})
    with urllib.request.urlopen(request, timeout=STALL) as r, open(dest, "ab") as f:
        if done and r.status != 206:  # El servidor manda todo de nuevo.
            f.truncate(0)
            done = 0
        total = done + int(r.headers.get("content-length") or 0)
        mark, since = done, time.monotonic()
        while block := r.read1(512 * 1024):
            f.write(block)
            done += len(block)
            if total:
                progress(done / total)
            if time.monotonic() - since > STALL:
                if done - mark < STALL * MIN_SPEED:
                    raise TimeoutError("descarga estancada")
                mark, since = done, time.monotonic()
    if done < total:
        raise TimeoutError("descarga incompleta")


def _extract(archive: Path, dest: Path, tool: str) -> None:
    """Descomprime. De FFmpeg solo interesan ffmpeg y ffprobe."""
    with zipfile.ZipFile(archive) as z:
        if tool != "ffmpeg":
            z.extractall(dest)  # zipfile ya limpia rutas con ".."
            return
        for info in z.infolist():
            name = Path(info.filename).name
            if name in ("ffmpeg.exe", "ffprobe.exe"):
                with z.open(info) as src, open(dest / name, "wb") as out:
                    shutil.copyfileobj(src, out)


def install(tool: str, progress: Callable[[float], None] = lambda _: None) -> bool:
    """Instala la última versión. Devuelve False si ya estaba al día."""
    if sys.platform != "win32":
        raise ToolError(f"Instala {NAMES[tool]} con el gestor de paquetes de tu sistema")
    with _install_lock:
        prefix, version, url, get_sha = _source(tool)
        target = paths.BIN / f"{prefix}-{version}"
        exe = {"ytdlp": "yt-dlp.exe", "js": "deno.exe", "ffmpeg": "ffmpeg.exe"}[tool]
        if (target / exe).is_file():
            return False
        work = paths.TMP / f"install-{tool}-{os.getpid()}-{int(time.time())}"
        work.mkdir(parents=True)
        try:
            archive = work / "archivo.zip"
            _download(url, archive, get_sha(), progress)
            unpacked = work / "contenido"
            unpacked.mkdir()
            _extract(archive, unpacked, tool)
            if not (unpacked / exe).is_file():
                raise ToolError(f"El paquete de {NAMES[tool]} no trae {exe}")
            shutil.rmtree(target, ignore_errors=True)
            shutil.move(unpacked, target)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        log.info("%s %s instalado", NAMES[tool], version)
        return True


def clean_old_versions() -> None:
    """Borra versiones anteriores instaladas por la app. Si alguna está en uso, queda para la próxima."""
    for prefix in ("yt-dlp", "deno", "ffmpeg"):
        folders = sorted(paths.BIN.glob(f"{prefix}-*"), key=_version_key)
        for old in folders[:-1]:
            shutil.rmtree(old, ignore_errors=True)
