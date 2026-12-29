"""Errores en español simple: qué pasó y qué hacer."""

from dataclasses import dataclass


@dataclass
class Problem(Exception):
    """Un fallo con código, explicación y consejo."""

    code: str
    text: str
    hint: str = ""

    def as_dict(self) -> dict:
        """Versión para la interfaz."""
        return {"code": self.code, "text": self.text, "hint": self.hint}


CATALOG = {
    "no_match": ("No encontré una versión que calce", "Toca «Elegir versión» para ver las opciones y decidir tú."),
    "age": ("YouTube pide iniciar sesión por edad", "Elige otra versión, o activa «Usar mi sesión» en Ajustes."),
    "bot": ("YouTube pidió comprobar que no eres un robot", "Espera unos minutos y reintenta. Bajar menos canciones a la vez ayuda."),
    "limit": ("YouTube está limitando las descargas", "Espera unos minutos y reintenta."),
    "network": ("Falló la conexión a internet", "Revisa tu conexión y reintenta."),
    "tools": ("Faltan herramientas de descarga", "Ábrelas en Ajustes y toca «Instalar»."),
    "js": ("YouTube no entregó el audio", "Actualiza las herramientas en Ajustes y reintenta."),
    "gone": ("El video ya no está disponible", "Elige otra versión."),
    "length": ("El audio que bajó no dura lo que debería", "Elige otra versión."),
    "disk": ("No hay espacio en el disco", "Libera espacio y reintenta."),
    "write": ("No pude guardar el archivo", "Revisa la carpeta de música en Ajustes. Quizás la canción está abierta en otro programa."),
    "cookies": ("No pude leer la sesión de tu navegador", "Cierra el navegador o usa Firefox, y reintenta."),
    "unknown": ("La descarga falló", "Reintenta en un momento."),
}

_PATTERNS = (
    ("limit", ("http error 429", "too many requests", "rate-limit", "rate limit")),
    ("age", ("confirm your age", "age-restricted", "inappropriate for some users")),
    ("bot", ("not a bot",)),
    ("cookies", ("could not copy", "cookies database", "failed to decrypt", "could not find firefox", "unsupported browser")),
    ("disk", ("no space left", "not enough space", "errno 28")),
    ("network", ("getaddrinfo", "timed out", "connection reset", "connection refused", "network is unreachable",
                 "unable to connect", "temporary failure in name resolution", "failed to resolve")),
    ("tools", ("ffmpeg not found", "ffprobe and ffmpeg not found")),
    ("gone", ("video unavailable", "private video", "has been removed", "not available in your country",
              "no longer available", "http error 404", "this video is not available", "drm protected")),
    ("js", ("no supported javascript runtime", "requested format is not available", "only images are available",
            "challenge solving failed", "http error 403", "nsig extraction failed", "signature solving failed")),
)

STOP_CODES = {"disk", "write", "tools", "network", "cookies"}  # Probar otra versión no lo arregla.
COOLDOWN_CODES = {"bot", "limit"}


def problem(code: str) -> Problem:
    """Problema del catálogo."""
    return Problem(code, *CATALOG[code])


def from_output(lines: list) -> Problem:
    """Reconoce el fallo a partir de lo que imprimió yt-dlp."""
    errors = [line for line in lines if "ERROR" in line] or lines
    for text in ("\n".join(errors).lower(), "\n".join(lines).lower()):
        for code, needles in _PATTERNS:
            if any(n in text for n in needles):
                return problem(code)
    return problem("unknown")
