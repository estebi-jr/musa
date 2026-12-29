"""La música en disco: qué ya está, qué quedó con el largo equivocado y copia a otros dispositivos."""

import os
import re
import shutil
import string
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app import paths
from app.jsonfile import read_json, write_json
from app.matching import norm

AUDIO = {".mp3", ".m4a", ".flac", ".ogg", ".wav", ".aac", ".opus", ".webm"}
_durations = None
_lock = threading.Lock()


def safe_name(text: str, limit: int = 120) -> str:
    """Nombre válido en Windows y en memorias FAT32 de reproductores."""
    text = re.sub(r'\s*[:/\\|]\s*', " - ", text or "")
    text = re.sub(r'[<>"?*\x00-\x1f]', "", text)
    text = re.sub(r"\s+", " ", text).strip(" .")[:limit].strip(" .")
    if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)", text, re.I):
        text += "_"
    return text or "Sin nombre"


def folder_name(text: str) -> str:
    """Nombre de carpeta igual al de la playlist, emojis incluidos."""
    return safe_name(text, 80)


def loose_name(text: str) -> str:
    """Nombre sin emojis, tildes ni signos, para reconocer una carpeta hecha a mano. Las banderas valen por sus letras."""
    plain = "".join(chr(ord(c) - 0x1F1E6 + 65) if 0x1F1E6 <= ord(c) <= 0x1F1FF else c for c in text or "")
    return norm(plain).replace(" ", "")


def file_stem(track: dict) -> str:
    """Nombre del archivo, "Artista - Canción"."""
    return safe_name(f"{track['artists'][0]} - {track['title']}", 150)


def key(text: str) -> str:
    """Clave para comparar nombres sin importar signos, tildes ni numeración."""
    return norm(re.sub(r"^\d{1,3}\s*[-.]\s+", "", text)).replace(" ", "")


def track_key(track: dict) -> str:
    """Clave del archivo que corresponde a una canción."""
    return key(f"{track['artists'][0]} - {track['title']}")


def audio_length(path: Path):
    """Duración real en segundos, recordada mientras el archivo no cambie."""
    global _durations
    with _lock:
        if _durations is None:
            _durations = read_json(paths.DURATIONS_FILE, {})
    try:
        info = path.stat()
    except OSError:
        return None
    stamp = [info.st_size, int(info.st_mtime)]
    saved = _durations.get(str(path))
    if saved and saved[:2] == stamp:
        return saved[2]
    try:
        from mutagen import File

        length = round(File(path).info.length, 1)
    except Exception:
        length = None
    with _lock:
        _durations[str(path)] = [*stamp, length]
    return length


def save_cache() -> None:
    """Guarda las duraciones ya leídas."""
    with _lock:
        if _durations is not None:
            write_json(paths.DURATIONS_FILE, _durations)


def scan(folder: Path) -> dict:
    """Archivos de audio de una carpeta, por clave."""
    try:
        return {key(p.stem): p for p in folder.iterdir() if p.suffix.lower() in AUDIO and p.is_file()}
    except OSError:
        return {}


def compare(folder: Path, tracks: list, tolerance: float) -> list:
    """Estado de cada canción: "new", "ok" o "wrong" (el archivo existe pero dura otra cosa)."""
    files = scan(folder)

    def check(track):
        path = files.get(track_key(track))
        if not path:
            return {"state": "new"}
        length = audio_length(path)
        wanted = track.get("chosen") or track.get("duration")
        wrong = length is None or (wanted and abs(length - wanted) > tolerance + 2)
        return {"state": "wrong" if wrong else "ok", "path": str(path), "length": length}

    with ThreadPoolExecutor(8) as pool:
        result = list(pool.map(check, tracks))
    save_cache()
    return result


def folders(root: Path) -> list:
    """Subcarpetas con música, con cantidad y tamaño."""
    out = []
    try:
        dirs = sorted((d for d in root.iterdir() if d.is_dir()), key=lambda d: d.name.casefold())
    except OSError:
        return out
    for d in dirs:
        try:
            files = [f for f in d.iterdir() if f.suffix.lower() in AUDIO]
            size = sum(f.stat().st_size for f in files)
        except OSError:
            continue
        if files:
            out.append({"name": d.name, "count": len(files), "size": size})
    return out


def devices() -> list:
    """Memorias USB y reproductores que Windows muestra con letra de unidad."""
    if sys.platform != "win32":
        return []
    import ctypes

    kernel = ctypes.windll.kernel32
    mask, found = kernel.GetLogicalDrives(), []
    old = kernel.SetErrorMode(1)  # Sin avisos de Windows por lectores de tarjetas vacíos
    try:
        for i, letter in enumerate(string.ascii_uppercase):
            root = f"{letter}:\\"
            if not mask >> i & 1 or kernel.GetDriveTypeW(root) != 2:
                continue
            label = ctypes.create_unicode_buffer(261)
            if not kernel.GetVolumeInformationW(root, label, 261, None, None, None, None, 0):
                continue
            found.append({"path": root, "name": label.value or f"Dispositivo {letter}:", "free": shutil.disk_usage(root).free})
    finally:
        kernel.SetErrorMode(old)
    return found


def copy_folder(source: Path, dest_root: Path, progress, cancelled) -> dict:
    """Copia solo lo que falta o cambió. Nunca borra nada en el destino."""
    dest = dest_root / source.name
    todo = []
    for f in sorted(p for p in source.iterdir() if p.suffix.lower() in AUDIO):
        target = dest / f.name
        if not target.exists() or target.stat().st_size != f.stat().st_size:
            todo.append((f, target))
    need = sum(f.stat().st_size for f, _ in todo)
    if need > shutil.disk_usage(dest_root).free:
        from app.errors import problem

        raise problem("disk")
    if todo:
        dest.mkdir(parents=True, exist_ok=True)
    for i, (f, target) in enumerate(todo):
        if cancelled():
            return {"copied": i, "total": len(todo), "cancelled": True}
        progress(i, len(todo))
        partial = target.with_name(target.name + ".parte")
        try:
            shutil.copyfile(f, partial)
            os.replace(partial, target)
        finally:
            partial.unlink(missing_ok=True)
    progress(len(todo), len(todo))
    return {"copied": len(todo), "total": len(todo), "cancelled": False}
