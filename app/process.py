"""Ejecuta programas externos sin abrir ventanas negras y los cierra por completo."""

import subprocess
import sys

import psutil


def hidden_subprocess_kwargs() -> dict:
    """Argumentos para que Windows no abra una consola al lanzar un programa."""
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


def popen(cmd: list) -> subprocess.Popen:
    """Abre un proceso con salida de texto UTF-8 y stderr mezclado."""
    return subprocess.Popen(
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", **hidden_subprocess_kwargs(),
    )


def run(cmd: list, timeout: float) -> subprocess.CompletedProcess:
    """Ejecuta y espera, con stdout y stderr separados. Si se pasa del tiempo, mata el árbol completo."""
    proc = subprocess.Popen(
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", **hidden_subprocess_kwargs(),
    )
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(proc)
        proc.communicate()
        raise
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def kill_tree(proc: subprocess.Popen) -> None:
    """Mata un proceso y sus hijos.

    yt-dlp lanza ffmpeg y deno; si solo se cierra yt-dlp, los otros siguen corriendo.
    """
    try:
        parent = psutil.Process(proc.pid)
        family = [*parent.children(recursive=True), parent]
    except psutil.Error:
        return
    for p in family:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(family, timeout=5)
