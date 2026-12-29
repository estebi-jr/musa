"""Musa: abre la ventana principal."""

import ctypes
import logging
import sys
from logging.handlers import RotatingFileHandler

from app import paths
from app.api import Api

TITLE = "Musa"
_mutex = None


def _setup_log() -> None:
    """Registro en ~/.musa/musa.log, que no crece más de 1 MB."""
    handler = RotatingFileHandler(paths.LOG_FILE, maxBytes=500_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("pywebview").setLevel(logging.WARNING)


def _already_open() -> bool:
    """Si ya hay una ventana abierta, la trae al frente. Dos a la vez se pisarían la cola."""
    global _mutex
    if sys.platform != "win32":
        return False
    kernel, user = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.windll.user32
    _mutex = kernel.CreateMutexW(None, False, f"Local\\Musa-{abs(hash_text(str(paths.HOME)))}")
    if ctypes.get_last_error() != 183:
        return False
    window = user.FindWindowW(None, TITLE)
    if window:
        user.ShowWindow(window, 9)
        user.SetForegroundWindow(window)
    return True


def hash_text(text: str) -> int:
    """Número estable para un texto."""
    import zlib

    return zlib.crc32(text.casefold().encode())


def _windows_is_dark() -> bool:
    """Indica si Windows usa el tema oscuro para las apps."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except (ImportError, OSError):
        return False


def is_dark(theme: str) -> bool:
    """Tema efectivo según el ajuste."""
    return _windows_is_dark() if theme == "auto" else theme == "dark"


def _paint_title_bar(window, theme: str) -> None:
    """Pinta la barra de título del mismo color que la ventana (Windows 11)."""
    if sys.platform != "win32":
        return
    try:
        handle, dark = ctypes.c_void_p(window.native.Handle.ToInt64()), is_dark(theme)
        for attribute, value in ((20, int(dark)), (35, 0x260B14 if dark else 0xFAEDF1)):  # el color va como BGR
            data = ctypes.c_int(value)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, attribute, ctypes.byref(data), 4)
    except Exception:
        logging.getLogger("musa").warning("No se pudo pintar la barra de título", exc_info=True)


class Bridge:
    """Único punto de entrada desde la interfaz."""

    def __init__(self, api: Api):
        self._api = api

    def call(self, method, args):
        """Ejecuta una acción de la interfaz."""
        return self._api.call(method, args or [])


def main() -> None:
    """Prepara todo y abre la ventana."""
    paths.ensure()
    _setup_log()
    if _already_open():
        return
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Musa.App")

    import webview

    api = Api()
    theme = api.settings["theme"]
    window = webview.create_window(
        TITLE, str(paths.WEB / "index.html"), js_api=Bridge(api), width=1120, height=780, min_size=(460, 560),
        background_color="#140B26" if is_dark(theme) else "#F1EDFA", text_select=True,
    )
    api.window = window
    api.on_theme = lambda value: _paint_title_bar(window, value)
    window.events.shown += lambda: _paint_title_bar(window, api.settings["theme"])
    api.start()
    try:
        webview.start(icon=str(paths.WEB.parent / "musa.ico"))
    finally:
        api.engine.close()


if __name__ == "__main__":
    main()
