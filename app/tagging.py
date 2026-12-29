"""Etiquetas y carátula. Usa los formatos más compatibles con reproductores simples."""

import io
import json
import logging
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from app import paths
from app.jsonfile import read_json, write_json

log = logging.getLogger("musa.tags")
_covers = None


def cover_url(track: dict) -> str:
    """Carátula del álbum según Spotify, sin iniciar sesión."""
    global _covers
    if track.get("cover"):
        return track["cover"]
    uri = track.get("uri") or ""
    if not uri.startswith("spotify:track:"):
        return ""
    if _covers is None:
        _covers = read_json(paths.COVERS_FILE, {})
    if uri not in _covers:
        link = urllib.parse.quote(f"https://open.spotify.com/track/{uri.rsplit(':', 1)[1]}", safe="")
        request = urllib.request.Request(f"https://open.spotify.com/oembed?url={link}", headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(request, timeout=10) as r:
                _covers[uri] = json.load(r).get("thumbnail_url") or ""
        except (OSError, ValueError):
            return ""
    return _covers[uri]


def save_covers() -> None:
    """Guarda las direcciones de carátulas ya conocidas."""
    if _covers is not None:
        write_json(paths.COVERS_FILE, dict(_covers))


def cover_bytes(track: dict) -> Optional[bytes]:
    """Imagen JPEG normal de hasta 500 px: los reproductores chicos no leen imágenes enormes ni progresivas."""
    url = cover_url(track)
    if not url:
        return None
    try:
        from PIL import Image

        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=15) as r:
            image = Image.open(io.BytesIO(r.read(8_000_000))).convert("RGB")
        side = min(image.size)
        left, top = (image.width - side) // 2, (image.height - side) // 2
        image = image.crop((left, top, left + side, top + side))
        image.thumbnail((500, 500))
        out = io.BytesIO()
        image.save(out, "JPEG", quality=88, progressive=False)
        return out.getvalue()
    except Exception as e:
        log.warning("Sin carátula: %s", e)
        return None


def _id3(tags, track: dict, image: Optional[bytes], number: int) -> None:
    """Llena etiquetas ID3."""
    from mutagen.id3 import APIC, TALB, TCON, TDRC, TIT2, TPE1, TPE2, TRCK, TSRC

    tags.clear()
    tags.add(TIT2(3, track["title"]))
    tags.add(TPE1(3, ", ".join(track["artists"])))
    tags.add(TPE2(3, track["artists"][0]))
    for frame, value in ((TALB, track.get("album")), (TDRC, track.get("date")), (TCON, track.get("genre")), (TSRC, track.get("isrc"))):
        if value:
            tags.add(frame(3, value))
    if number:
        tags.add(TRCK(3, str(number)))
    if image:
        tags.add(APIC(3, "image/jpeg", 3, "", image))


def write_tags(path: Path, track: dict, image: Optional[bytes], number: int = 0) -> None:
    """Escribe título, artista, álbum y carátula."""
    ext = path.suffix.lower()
    if ext == ".mp3":
        from mutagen.mp3 import MP3

        audio = MP3(path)
        if audio.tags is None:
            audio.add_tags()
        _id3(audio.tags, track, image, number)
        audio.tags.update_to_v23()
        audio.save(v2_version=3)  # 2.3 es la versión que leen casi todos los reproductores
        return
    if ext == ".wav":
        from mutagen.wave import WAVE

        audio = WAVE(path)
        if audio.tags is None:
            audio.add_tags()
        _id3(audio.tags, track, image, number)
        audio.save()
        return
    if ext == ".m4a":
        from mutagen.mp4 import MP4, MP4Cover

        audio = MP4(path)
        names = {"\xa9nam": track["title"], "\xa9ART": ", ".join(track["artists"]), "aART": track["artists"][0],
                 "\xa9alb": track.get("album"), "\xa9day": track.get("date"), "\xa9gen": track.get("genre")}
        for tag, value in names.items():
            if value:
                audio[tag] = [value]
        if number:
            audio["trkn"] = [(number, 0)]
        if image:
            audio["covr"] = [MP4Cover(image, MP4Cover.FORMAT_JPEG)]
        audio.save()
        return

    from mutagen import File
    from mutagen.flac import FLAC, Picture

    audio = File(path)
    if audio is None:
        return
    names = {"title": track["title"], "artist": ", ".join(track["artists"]), "albumartist": track["artists"][0],
             "album": track.get("album"), "date": track.get("date"), "genre": track.get("genre"), "isrc": track.get("isrc")}
    for tag, value in names.items():
        if value:
            audio[tag] = value
    if number:
        audio["tracknumber"] = str(number)
    if image:
        picture = Picture()
        picture.type, picture.mime, picture.data = 3, "image/jpeg", image
        if isinstance(audio, FLAC):
            audio.clear_pictures()
            audio.add_picture(picture)
        else:
            import base64

            audio["metadata_block_picture"] = base64.b64encode(picture.write()).decode()
    audio.save()
