"""Convierte un CSV de Exportify o un link en una lista de canciones."""

import csv
import io
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from app import sources
from app.errors import Problem

_COLUMNS = {
    "uri": ("track uri", "track id", "spotify id", "uri"),
    "title": ("track name", "track", "name", "title", "cancion", "canción", "nombre de la canción"),
    "artists": ("artist name(s)", "artist name", "artists", "artist", "artista", "nombre(s) del artista"),
    "album": ("album name", "album", "álbum", "nombre del álbum"),
    "date": ("release date", "album release date", "year"),
    "ms": ("duration (ms)", "track duration (ms)", "duration_ms", "duración (ms)"),
    "genre": ("genres", "genre"),
    "isrc": ("isrc",),
}

_LABELS = re.compile(r"\s*[\(\[][^\)\]]*\b(official|oficial|lyrics?|letra|video ?clip|visualizer|audio|hd|4k)\b[^\)\]]*[\)\]]", re.I)


def bad_input(text: str, hint: str = "") -> Problem:
    """Problema con lo que se importó."""
    return Problem("input", text, hint)


def decode(raw: bytes) -> str:
    """Texto del CSV, también si Excel lo guardó con la codificación de Windows."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def split_artists(raw: str) -> list:
    """Lista de artistas. Exportify separa con ";"; la coma puede ser parte del nombre (Earth, Wind & Fire)."""
    out = []
    for name in (raw or "").split(";"):
        name = name.strip()
        if name and name.casefold() not in (n.casefold() for n in out):
            out.append(name)
    return out


def _seconds(value):
    """Milisegundos como texto a segundos, o None."""
    try:
        ms = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return ms / 1000 if 1000 <= ms < 86_400_000 else None


def playlist_name(filename: str) -> str:
    """Nombre de la playlist según el archivo de Exportify, que cambia los espacios por "_".

    También quita el " (1)" que agrega el navegador al bajar dos veces el mismo archivo.
    """
    stem = re.sub(r" \(\d+\)$", "", Path(filename).stem)
    return re.sub(r"\s+", " ", stem.replace("_", " ")).strip() or "Playlist"


def parse_csv(text: str) -> list:
    """Canciones de un CSV, sin repetidas."""
    first = text.lstrip().splitlines()[0] if text.strip() else ""
    delimiter = max(",;\t", key=first.count)  # Excel en español guarda con ";"
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    header = [h.strip().casefold().lstrip("\ufeff") for h in next(reader, [])]
    index = {}
    for field, names in _COLUMNS.items():
        index[field] = next((header.index(n) for n in names if n in header), None)
    if index["title"] is None or index["artists"] is None:
        raise bad_input("Este CSV no parece de Exportify", "Debe tener las columnas «Track Name» y «Artist Name(s)».")

    tracks, seen = [], set()
    for row in reader:
        get = lambda field: row[index[field]].strip() if index[field] is not None and index[field] < len(row) else ""
        title, artists = get("title"), split_artists(get("artists"))
        if not title or not artists:
            continue
        uri = get("uri")
        key = uri if uri.startswith("spotify:track:") else (title.casefold(), artists[0].casefold())
        if key in seen:
            continue
        seen.add(key)
        tracks.append({
            "title": title, "artists": artists, "album": get("album"), "date": get("date"),
            "duration": _seconds(get("ms")), "genre": get("genre").split(",")[0].strip(),
            "isrc": get("isrc"), "uri": uri,
        })
    if not tracks:
        raise bad_input("El CSV no trae canciones")
    return tracks


def _spotify(kind: str, spotify_id: str) -> dict:
    """Lee una playlist, álbum o canción pública de Spotify."""
    from app.spotify import PublicSpotifyError, fetch_public_tracks

    try:
        name, items = fetch_public_tracks(kind, spotify_id)
    except PublicSpotifyError as e:
        raise bad_input("No pude abrir ese link de Spotify", "Revisa que la playlist sea pública, o usa el CSV de Exportify.") from e
    tracks = [{
        "title": t["track"], "artists": t["artists"],
        "album": name if kind == "album" else "", "date": "", "duration": _seconds(t.get("duration_ms")),
        "genre": "", "isrc": "", "uri": t.get("uri") or "",
    } for t in items]
    if not tracks:
        raise bad_input("Ese link no trae canciones disponibles")
    note = ""
    if kind == "playlist" and len(tracks) >= 100:
        note = "Spotify solo muestra las primeras 100 canciones por link. Si tu lista es más larga, usa el CSV de Exportify."
    return {"name": name if kind != "track" else "Canciones sueltas", "tracks": tracks, "note": note}


def _youtube(link: str) -> dict:
    """Lee un video o una lista de YouTube."""
    query = parse_qs(urlparse(link).query)
    if query.get("v"):  # Un video abierto desde una lista: solo ese video.
        link = f"https://www.youtube.com/watch?v={query['v'][0]}"
    data = sources.ytdlp_json(link, timeout=90)
    entries = data.get("entries") if data.get("_type") == "playlist" else [data]
    tracks = []
    for e in entries or []:
        if not e or not e.get("id") or e.get("title") in ("[Private video]", "[Deleted video]"):
            continue
        channel = re.sub(r" - Topic$", "", e.get("channel") or e.get("uploader") or "YouTube")
        title = e.get("track") or e.get("title") or e["id"]
        artist = (e.get("artists") or [channel])[0]
        head, dash, tail = title.partition(" - ")
        if dash and not e.get("track"):  # "Artista - Canción", el formato más común
            artist, title = head.strip(), tail.strip()
        title = _LABELS.sub("", title).strip() or title
        tracks.append({
            "title": title, "artists": [artist], "album": e.get("album") or "", "date": "", "duration": e.get("duration"),
            "genre": "", "isrc": "", "uri": "", "url": f"https://www.youtube.com/watch?v={e['id']}",
            "cover": f"https://i.ytimg.com/vi/{e['id']}/mqdefault.jpg",
        })
    if not tracks:
        raise bad_input("No encontré videos en ese link")
    name = data.get("title") if data.get("_type") == "playlist" else "Canciones sueltas"
    return {"name": name or "YouTube", "tracks": tracks, "note": ""}


def from_link(text: str) -> dict:
    """Importa un link de Spotify o YouTube."""
    from app.spotify import parse_spotify_link

    text = (text or "").strip()
    spotify = parse_spotify_link(text)
    if spotify:
        return _spotify(*spotify)
    host = (urlparse(text if "://" in text else "https://" + text).hostname or "").removeprefix("www.").removeprefix("m.")
    if host in ("youtube.com", "music.youtube.com", "youtu.be"):
        return _youtube(text if "://" in text else "https://" + text)
    raise bad_input("No reconozco ese link", "Pega uno de Spotify (playlist, álbum o canción) o de YouTube.")
