"""Dónde se busca cada canción, en orden: YouTube Music, YouTube y SoundCloud."""

import json
import logging
import re
import subprocess
import threading
from typing import Iterator

from app import tools
from app.errors import Problem, from_output, problem
from app.matching import CONFIDENT_SCORE, Candidate, Track, artist_score, core_title, rank, title_score
from app.process import run

log = logging.getLogger("musa.sources")

NAMES = {"ytmusic": "YouTube Music", "youtube": "YouTube", "soundcloud": "SoundCloud"}
_local = threading.local()


def _ytmusic():
    """Cliente de YouTube Music, uno por hilo."""
    if not hasattr(_local, "client"):
        from ytmusicapi import YTMusic

        _local.client = YTMusic()
    return _local.client


def _views(text) -> int:
    """Convierte "283M" o "6.9K" en número."""
    found = re.match(r"([\d.,]+)\s*([KMB]?)", str(text or ""))
    if not found:
        return 0
    try:
        return int(float(found.group(1).replace(",", "")) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[found.group(2)])
    except ValueError:
        return 0


def search_ytmusic(query: str) -> list:
    """Canciones del catálogo oficial de YouTube Music: audio de estudio, sin videoclips."""
    out = []
    try:
        results = _ytmusic().search(query, filter="songs", limit=12)
    except Exception:  # A veces corta la conexión: se intenta una vez más con un cliente nuevo.
        _local.__dict__.pop("client", None)
        results = _ytmusic().search(query, filter="songs", limit=12)
    for r in results:
        if not r.get("videoId"):
            continue
        artists = [a["name"] for a in r.get("artists") or [] if a.get("name")]
        out.append(Candidate(
            id=r["videoId"], url=f"https://www.youtube.com/watch?v={r['videoId']}", title=r.get("title") or "",
            channel=", ".join(artists), artists=artists, duration=r.get("duration_seconds"),
            views=_views(r.get("views")), source="ytmusic", album=(r.get("album") or {}).get("name") or "",
        ))
    return out


def ytdlp_json(target: str, timeout: float = 45) -> dict:
    """Pide datos a yt-dlp sin descargar nada."""
    binary = tools.ytdlp()
    if not binary:
        raise problem("tools")
    try:
        done = run([binary, "--ignore-config", "--flat-playlist", "-J", "--no-warnings", "--socket-timeout", "15", "--", target], timeout)
    except subprocess.TimeoutExpired:
        raise problem("network") from None
    try:
        return json.loads(done.stdout)
    except ValueError:
        raise from_output(done.stderr.splitlines()) from None


def _flat(prefix: str, source: str, query: str) -> list:
    """Búsqueda con yt-dlp en YouTube o SoundCloud."""
    out = []
    for e in ytdlp_json(prefix + query).get("entries") or []:
        if not e or not e.get("url"):
            continue
        out.append(Candidate(
            id=f"{source}:{e['id']}" if source == "soundcloud" else e["id"], url=e.get("webpage_url") or e["url"],
            title=e.get("title") or "", channel=e.get("channel") or e.get("uploader") or "", duration=e.get("duration"),
            views=e.get("view_count") or 0, source=source, live_now=e.get("live_status") in ("is_live", "is_upcoming"),
        ))
    return out


def search_youtube(query: str) -> list:
    """Búsqueda normal de YouTube."""
    return _flat("ytsearch12:", "youtube", query)


def search_soundcloud(query: str) -> list:
    """Búsqueda en SoundCloud."""
    return _flat("scsearch8:", "soundcloud", query)


def plan(track: Track, settings) -> list:
    """Búsquedas a realizar, en orden."""
    artist, core = track.artists[0], core_title(track.title)
    steps = [("ytmusic", search_ytmusic, f"{artist} {core}")]
    if core.casefold() != track.title.casefold():
        steps.append(("ytmusic", search_ytmusic, f"{artist} {track.title}"))
    if settings["use_youtube"]:
        steps.append(("youtube", search_youtube, f"{artist} - {core} audio"))
    if settings["use_soundcloud"]:
        steps.append(("soundcloud", search_soundcloud, f"{artist} {core}"))
    return steps


def candidates(track: Track, settings, skip=lambda source: False) -> Iterator[Candidate]:
    """Entrega candidatos del mejor al peor.

    Si el catálogo oficial ya trae uno casi perfecto, se usa sin buscar más. Solo se consulta el
    siguiente sitio cuando hace falta, por falta de resultados o porque falló la descarga.
    """
    pool, used, error, answered = [], set(), None, False
    steps = [s for s in plan(track, settings) if not skip(s[0])]
    for n, (source, search, query) in enumerate(steps):
        try:
            pool += search(query)
            answered = True
        except Problem as p:
            error = p
            log.warning("%s: %s", source, p.text)
        except Exception as e:
            error = problem("network")
            log.warning("%s falló: %s", source, e)
        bar = CONFIDENT_SCORE if n < len(steps) - 1 else 0
        while True:
            ready = [c for c in rank(track, pool, settings["duration_tolerance"]) if c.id not in used and c.score >= bar]
            if not ready:
                break
            used.add(ready[0].id)
            yield ready[0]
    if not used and error and not answered:
        raise error


def all_options(track: Track, settings) -> list:
    """Todas las opciones encontradas, incluso las descartadas, para elegir a mano."""
    from concurrent.futures import ThreadPoolExecutor

    def attempt(step):
        try:
            return step[1](step[2])
        except Exception as e:
            log.warning("%s falló: %s", step[0], e)
            return None

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(attempt, plan(track, settings)))
    if all(r is None for r in results):
        raise problem("network")
    found = [c for r in results for c in r or []]
    good = rank(track, found, settings["duration_tolerance"])
    seen, rest = {c.id for c in good}, []
    for c in found:
        if c.id in seen or c.live_now or title_score(track, c) < 0.55:
            continue
        seen.add(c.id)
        rest.append(c)
    # Primero las del artista correcto y, entre ellas, las de largo más parecido. La oficial lleva ventaja.
    rest.sort(key=lambda c: (artist_score(track, c) < 0.5,
                             abs((c.duration or 1e9) - (track.duration or 0)) - (90 if c.source == "ytmusic" else 0)))
    return good + rest[:12]
