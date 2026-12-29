"""Decide qué resultado de búsqueda es realmente la canción pedida.

La app original bajaba el primer resultado. Aquí cada candidato se compara con los datos de Spotify
(título, artistas y duración) y recibe un puntaje de 0 a 1. Lo que no calza se descarta.
"""

import math
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Optional

ACCEPT_SCORE = 0.62      # Bajo esto no se descarga nada.
CONFIDENT_SCORE = 0.84   # Sobre esto no hace falta buscar en más sitios.
MAX_SECONDS_UNKNOWN = 10 * 60  # Tope cuando no sabemos cuánto dura la canción.

# Palabras que delatan otra versión. Solo restan si la canción pedida no las lleva.
_VERSION_PATTERNS = {
    "live": r"\b(live|en vivo|ao vivo|en directo|directo|unplugged|concierto|concert|festival|tour|tiny desk|sessions?)\b",
    "remix": r"\b(remix|rmx|mashup|bootleg|vip mix|club mix|extended|edit|rework|lo ?fi)\b",
    "cover": r"\b(cover|tribute|tributo|karaoke|instrumental|tutorial|lesson|reaction|reaccion|parodia|parody|in the style of|originally performed|made famous|backing track)\b",
    "altered": r"\b(8d|slowed|sped up|speed up|nightcore|reverb|bass boosted|chipmunk|432 ?hz|daycore)\b",
    "acoustic": r"\b(acoustic|acustico|acustica|demo|piano version)\b",
    "long": r"\b(full album|album completo|disco completo|full concert|1 hour|1 hora|one hour|10 hours|loop|megamix|compilation|grandes exitos|greatest hits|playlist)\b",
}
_VERSION_PENALTY = {"live": 0.40, "remix": 0.40, "cover": 0.45, "altered": 0.45, "acoustic": 0.40, "long": 0.45}
_VERSION_RE = {name: re.compile(p) for name, p in _VERSION_PATTERNS.items()}

# "Radio edit" es la versión normal de la radio, no un remix.
_NEUTRAL_EDIT = re.compile(r"\b(radio|single|album|original|video) (edit|mix|version)\b")

_NOISE = set(
    "official oficial video videoclip audio lyric lyrics letra letras hd hq 4k uhd 1080p 720p music visualizer clip mv "
    "remaster remastered remasterizado remasterizada remastering digital version single album explicit clean topic "
    "ft feat featuring con with prod by y and the el la los las de del a en from soundtrack original recording vevo".split()
)
_FEAT = re.compile(r"[\(\[]\s*(feat|ft|featuring|with|con)\b[^\)\]]*[\)\]]|\s(feat|ft|featuring)\.?\s.*$", re.I)
_BRACKETS = re.compile(r"[\(\[\{][^\)\]\}]*[\)\]\}]")


@dataclass
class Track:
    """Canción pedida, con los datos que trae Spotify."""

    title: str
    artists: list
    duration: Optional[float] = None
    album: str = ""


@dataclass
class Candidate:
    """Resultado de búsqueda en una de las fuentes."""

    id: str
    url: str
    title: str
    channel: str = ""
    artists: list = field(default_factory=list)
    duration: Optional[float] = None
    views: int = 0
    source: str = "youtube"
    album: str = ""
    live_now: bool = False
    score: float = 0.0
    reason: str = ""


def norm(text: str) -> str:
    """Minúsculas, sin tildes ni signos: "Vasos Vacíos!" pasa a "vasos vacios"."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    text = re.sub(r"[’'`´]", "", text).replace("&", " and ")
    return re.sub(r"[\W_]+", " ", text).strip()


def core_title(title: str) -> str:
    """Título sin "feat.", paréntesis ni sufijos como " - Remasterizado 2008"."""
    base = _FEAT.sub(" ", title or "")
    base = re.split(r"\s[-–]\s", base, maxsplit=1)[0]
    stripped = re.sub(r"\s+", " ", _BRACKETS.sub(" ", base)).strip()
    return stripped or (title or "").strip()


def versions(text: str) -> set:
    """Tipos de versión especial que menciona un texto: en vivo, remix, cover, etc."""
    clean = _NEUTRAL_EDIT.sub(" ", norm(text))
    return {name for name, rx in _VERSION_RE.items() if rx.search(clean)}


def _token_hit(token: str, pool: set) -> bool:
    """Indica si una palabra está en el conjunto, tolerando errores de tipeo en palabras largas."""
    if token in pool:
        return True
    return len(token) >= 4 and any(
        abs(len(token) - len(p)) <= 2 and SequenceMatcher(None, token, p).ratio() >= 0.84 for p in pool if len(p) >= 4
    )


def _coverage(wanted: str, text: str) -> float:
    """Fracción de las palabras de wanted presentes en text."""
    tokens = norm(wanted).split()
    if not tokens:
        return 0.0
    pool = set(norm(text).split())
    hits = sum(_token_hit(t, pool) for t in tokens) / len(tokens)
    joined, joined_text = "".join(tokens), "".join(norm(text).split())
    if len(joined) >= 4 and joined in joined_text:  # "AC/DC" y "ACDC", o idiomas sin espacios
        return 1.0
    return hits


def title_score(track: Track, cand: Candidate) -> float:
    """Parecido entre títulos. Las palabras de más en el candidato restan un poco."""
    core = core_title(track.title)
    coverage = _coverage(core, cand.title)
    known = set(norm(" ".join([track.title, track.album, *track.artists, *cand.artists, cand.channel])).split()) | _NOISE
    extra = [t for t in norm(cand.title).split() if t not in known and not t.isdigit() and not _token_hit(t, known)]
    allowed = max(3, len(norm(core).split()) + 1)
    return coverage * (1 - 0.45 * min(1.0, len(extra) / allowed))


def artist_score(track: Track, cand: Candidate) -> float:
    """1 si aparece el artista principal, algo menos si solo aparece un invitado."""
    where = " ".join([*cand.artists, cand.channel, cand.title])
    best = 0.0
    for i, name in enumerate(track.artists):
        value = _coverage(name, where)
        best = max(best, value if i == 0 else value * 0.85)
    return best


def duration_ok(wanted: Optional[float], actual: Optional[float], tolerance: float) -> bool:
    """Indica si una duración es aceptable para la canción pedida."""
    if not actual:
        return False
    if not wanted:
        return actual <= MAX_SECONDS_UNKNOWN
    return abs(actual - wanted) <= tolerance


def _duration_score(track: Track, cand: Candidate, tolerance: float) -> float:
    """1 si dura lo mismo, bajando a 0.3 en el límite de tolerancia."""
    if not track.duration:
        return 0.6
    diff = abs((cand.duration or 0) - track.duration)
    if diff <= 2:
        return 1.0
    return 1.0 - 0.7 * (diff - 2) / max(1.0, tolerance - 2)


def _authority(track: Track, cand: Candidate) -> float:
    """Qué tan oficial es la fuente. Las visitas desempatan."""
    channel = norm(cand.channel)
    own_channel = any(norm(a) and "".join(norm(a).split()) in "".join(channel.split()) for a in track.artists)
    if cand.source == "ytmusic":
        base = 1.0
    elif channel.endswith(" topic"):
        base = 0.95
    elif own_channel:
        base = 0.85
    else:
        base = 0.45 if cand.source == "youtube" else 0.3
    title = norm(cand.title)
    if "audio" in title.split():
        base += 0.08
    elif re.search(r"\b(official|oficial) (music )?video\b|\bvideoclip\b", title):
        base -= 0.12  # Los videoclips suelen traer intros y diálogos.
    popularity = min(1.0, math.log10(cand.views + 1) / 9)
    return max(0.0, min(1.0, 0.75 * base + 0.25 * popularity))


def score(track: Track, cand: Candidate, tolerance: float) -> Candidate:
    """Pone puntaje a un candidato. Queda en 0, con el motivo, cuando no sirve."""
    cand.score, cand.reason = 0.0, ""
    if cand.live_now:
        cand.reason = "transmisión en vivo"
        return cand
    if not duration_ok(track.duration, cand.duration, tolerance):
        cand.reason = "duración distinta"
        return cand
    t, a = title_score(track, cand), artist_score(track, cand)
    if t < 0.55:
        cand.reason = "título distinto"
        return cand
    if a < 0.5:
        cand.reason = "artista distinto"
        return cand

    asked = versions(track.title)
    hinted = asked | versions(track.album) | versions(" ".join(track.artists))
    found = versions(cand.title) | versions(cand.album if cand.source == "ytmusic" else "")
    penalty = sum(_VERSION_PENALTY[v] for v in found - hinted)
    penalty += sum(_VERSION_PENALTY[v] * 0.6 for v in asked - found)

    total = 0.40 * t + 0.22 * a + 0.24 * _duration_score(track, cand, tolerance) + 0.14 * _authority(track, cand)
    cand.score = round(max(0.0, total - penalty), 4)
    if penalty and cand.score < ACCEPT_SCORE:
        cand.reason = "es otra versión"
    elif cand.score < ACCEPT_SCORE:
        cand.reason = "se parece poco"
    return cand


def rank(track: Track, candidates: list, tolerance: float) -> list:
    """Candidatos aceptables, del mejor al peor y sin repetir."""
    best = {}
    for cand in candidates:
        score(track, cand, tolerance)
        if cand.score >= ACCEPT_SCORE and cand.score > getattr(best.get(cand.id), "score", 0):
            best[cand.id] = cand
    return sorted(best.values(), key=lambda c: c.score, reverse=True)
