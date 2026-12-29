# -*- mode: python ; coding: utf-8 -*-
# Construye dist/Musa/Musa.exe. Va en carpeta y no en un solo archivo: así abre al instante.
from PyInstaller.utils.hooks import collect_data_files

a = Analysis(
    ['musa.py'],
    datas=[('app/web', 'app/web'), ('app/musa.ico', 'app'), ('LICENSE', '.'), *collect_data_files('ytmusicapi')],
    hiddenimports=['send2trash', 'webview.platforms.edgechromium', 'webview.platforms.winforms'],
    # yt-dlp se descarga aparte para poder actualizarlo.
    excludes=['yt_dlp', 'yt_dlp_ejs', 'tkinter', 'numpy', 'PyInstaller', 'setuptools'],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='Musa', console=False, upx=False, icon='app/musa.ico')
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name='Musa')
