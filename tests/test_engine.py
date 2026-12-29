"""Musa: importar, guardar y administrar la cola, sin internet."""

import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from app import engine as engine_module
from app import account, importer, library, paths, sources, tools
from app.api import Api
from app.errors import Problem, from_output, problem
from app.matching import Candidate
from app.settings import Settings

SONG = {"title": "Vasos Vacíos", "artists": ["Los Fabulosos Cadillacs"], "duration": 5.0, "album": "", "date": "", "genre": "", "isrc": "", "uri": ""}


def make_wav(path, seconds):
    """Archivo de audio en silencio."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(1), w.setframerate(8000)
        w.writeframes(b"\x80" * int(8000 * seconds))
    return Path(path)


class Base(unittest.TestCase):
    """Usa una carpeta de datos temporal."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        for name, value in {"HOME": self.dir, "BIN": self.dir / "bin", "TMP": self.dir / "tmp", "SETTINGS_FILE": self.dir / "settings.json",
                            "QUEUE_FILE": self.dir / "queue.json", "DURATIONS_FILE": self.dir / "durations.json", "COVERS_FILE": self.dir / "covers.json", "PLAYLISTS_FILE": self.dir / "playlists.json", "SPOTIFY_FILE": self.dir / "spotify.bin"}.items():
            p = mock.patch.object(paths, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(library, "_durations", None)
        p.start()
        self.addCleanup(p.stop)
        paths.ensure()
        self.settings = Settings()
        self.settings.set("music_dir", str(self.dir / "music"))


class TestImporter(unittest.TestCase):
    ROW = 'Track URI,Track Name,Artist Name(s),Duration (ms)\nspotify:track:1,Fantasy,"Earth, Wind & Fire;Otro",227000\n'

    def test_exportify(self):
        t = importer.parse_csv(importer.decode(b"\xef\xbb\xbf" + self.ROW.encode()))[0]
        self.assertEqual((t["title"], t["artists"], t["duration"]), ("Fantasy", ["Earth, Wind & Fire", "Otro"], 227.0))

    def test_saved_from_spanish_excel(self):
        raw = "Track Name;Artist Name(s);Duration (ms)\r\nCorazón;Los Prisioneros;298226\r\n".encode("cp1252")
        t = importer.parse_csv(importer.decode(raw))[0]
        self.assertEqual((t["title"], t["duration"]), ("Corazón", 298.226))

    def test_repeated_songs_enter_once(self):
        self.assertEqual(len(importer.parse_csv(self.ROW + self.ROW.splitlines()[1])), 1)

    def test_other_csv_explains_itself(self):
        for text in ("a,b\n1,2\n", "", "Track Name,Artist Name(s)\n"):
            with self.assertRaises(Problem):
                importer.parse_csv(text)

    def test_unknown_link(self):
        for link in ("https://y2mate.com/x", "hola", "https://evilyoutube.com/watch?v=1"):
            with self.assertRaises(Problem):
                importer.from_link(link)


class TestLibrary(Base):
    def test_names_are_valid_on_any_player(self):
        self.assertEqual(library.safe_name('AC/DC: "Vivo"?'), "AC - DC - Vivo")
        self.assertEqual(library.safe_name("..\\..\\x"), "- .. - x")
        self.assertEqual(library.safe_name("Feel Good Inc."), "Feel Good Inc")
        self.assertEqual(library.safe_name("CON"), "CON_")

    def test_names_never_escape_the_folder(self):
        for bad in ("../../x", "..", "C:\\Windows", "/etc", "a/../../b"):
            target = (self.dir / library.safe_name(bad)).resolve()
            self.assertEqual(target.parent, self.dir.resolve(), bad)

    def test_wrong_length_is_detected(self):
        folder = self.dir / "music" / "277"
        make_wav(folder / "Los Fabulosos Cadillacs - Vasos Vacíos.wav", 60)
        self.assertEqual(library.compare(folder, [SONG], 10)[0]["state"], "wrong")
        self.assertEqual(library.compare(folder, [{**SONG, "chosen": 60}], 10)[0]["state"], "ok")
        self.assertEqual(library.compare(folder, [{**SONG, "title": "Matador"}], 10)[0]["state"], "new")

    def test_copy_only_what_is_missing_and_never_deletes(self):
        src, dest = self.dir / "music" / "277", self.dir / "usb"
        make_wav(src / "a.wav", 1), make_wav(src / "b.wav", 1), make_wav(dest / "277" / "mia.wav", 1)
        run = lambda: library.copy_folder(src, dest, lambda *_: None, lambda: False)["copied"]
        self.assertEqual((run(), run()), (2, 0))
        self.assertEqual(sorted(p.name for p in (dest / "277").iterdir()), ["a.wav", "b.wav", "mia.wav"])


class TestPlaylistFolder(Base):
    """Cada CSV va a una carpeta con el nombre de su playlist."""

    def csv(self, *titles):
        return ("Track Name,Artist Name(s),Duration (ms)\n" + "".join(f"{t},Virus,5000\n" for t in titles)).encode()

    def folder(self, filename, *titles, api=None):
        api = api or Api()
        return api._import_bytes(filename, self.csv(*(titles or "abcdefgh")))["folder"]

    def test_same_name_as_the_playlist(self):
        for file, folder in {"277.csv": "277", "Jamiroquai_Complete_.csv": "Jamiroquai Complete", "Mexa🇲🇽📈.csv": "Mexa🇲🇽📈",
                             "🧉🤍🍃.csv": "🧉🤍🍃", "277 (1).csv": "277"}.items():
            self.assertEqual(self.folder(file), folder)

    def test_never_goes_to_another_playlist_with_the_same_songs(self):
        for t in "abcdefgh":
            make_wav(self.dir / "music" / "277" / f"Virus - {t}.wav", 1)
        self.assertEqual(self.folder("Gringuito.csv"), "Gringuito")

    def test_recognizes_a_folder_made_by_hand(self):
        make_wav(self.dir / "music" / "Mexa MX" / "Virus - a.wav", 1)
        self.assertEqual(self.folder("Mexa🇲🇽📈.csv"), "Mexa MX")
        self.assertEqual(self.folder("Mexa🇲🇽📈.csv", "x", "y"), "Mexa🇲🇽📈")

    def test_songs_are_saved_inside_it(self):
        api = Api()
        p = api._import_bytes("🧉🤍🍃.csv", self.csv("a"))
        api.do_enqueue(p["id"], [0], p["folder"])
        item = api.engine._items[0]
        target = api.engine._store(item, make_wav(self.dir / "tmp" / "audio.wav", 1), self.dir / "music" / item["folder"], None)
        self.assertEqual(target.relative_to(self.dir / "music").parts, ("🧉🤍🍃", "Virus - a.wav"))
        self.assertEqual(self.folder("🧉🤍🍃.csv", api=api), "🧉🤍🍃")


class TestEngine(Base):
    """La cola completa, con búsqueda y descarga simuladas."""

    def run_queue(self, lengths, replace=False, tracks=(SONG,)):
        """Corre la cola. lengths dice cuánto dura cada versión, o qué problema da."""
        options = [Candidate(id=str(i), url=f"u{i}", title=SONG["title"], duration=5, source="ytmusic", score=1) for i in range(len(lengths))]

        def download(engine, item, url, work):
            engine._update(item, status="downloading")
            result = lengths[int(url[1:])]
            if isinstance(result, str):
                raise problem(result)
            return make_wav(work / "audio.wav", result)

        self.trashed = []
        with mock.patch.object(tools, "missing", return_value=[]), mock.patch.object(sources, "candidates", lambda *a: iter(options)), \
             mock.patch.object(engine_module.Engine, "_download", download), mock.patch.object(engine_module.tools, "install", return_value=False), \
             mock.patch("send2trash.send2trash", lambda p: (self.trashed.append(Path(p).name), os.remove(p))):
            engine = engine_module.Engine(self.settings)
            engine.start()
            engine.add([dict(t) for t in tracks], "277", replace)
            limit = time.time() + 15
            while time.time() < limit and any(i["status"] in ("pending", *engine_module.ACTIVE) for i in engine._items):
                time.sleep(0.02)
            engine.close()
        return engine._items

    def test_saves_the_song_and_cleans_up(self):
        item = self.run_queue([5])[0]
        self.assertEqual((item["status"], Path(item["path"]).name), ("done", "Los Fabulosos Cadillacs - Vasos Vacíos.wav"))
        self.assertEqual(list(paths.TMP.iterdir()), [])

    def test_moves_on_after_age_limit_and_wrong_length(self):
        item = self.run_queue(["age", 3600, 5.5])[0]
        self.assertEqual((item["status"], item["match"]["url"]), ("done", "u2"))

    def test_hour_long_audio_never_reaches_the_library(self):
        item = self.run_queue([3600])[0]
        self.assertEqual((item["status"], item["error"]["code"]), ("failed", "length"))
        self.assertFalse((self.dir / "music" / "277").exists())

    def test_without_internet_it_does_not_try_every_version(self):
        self.assertEqual(self.run_queue(["network", 5])[0]["error"]["code"], "network")

    def test_replaced_file_goes_to_the_trash_only_after_success(self):
        old = make_wav(self.dir / "music" / "277" / "Los Fabulosos Cadillacs - Vasos Vacios.wav", 60)
        self.run_queue(["gone"], replace=True)
        self.assertTrue(old.exists())
        self.assertEqual(self.trashed, [])
        self.run_queue([5], replace=True)
        self.assertEqual(self.trashed, [old.name])
        self.assertEqual(len(list(old.parent.iterdir())), 1)

    def test_good_file_is_not_downloaded_again(self):
        make_wav(self.dir / "music" / "277" / "Los Fabulosos Cadillacs - Vasos Vacíos.wav", 5)
        self.assertTrue(self.run_queue(["gone"])[0]["match"]["skipped"])

    def test_queue_survives_a_restart(self):
        engine = engine_module.Engine(self.settings)
        engine.add([dict(SONG), dict(SONG)], "277")
        engine._items[0]["status"] = "downloading"
        engine._save()
        again = engine_module.Engine(self.settings)
        self.assertEqual([i["status"] for i in again._items], ["pending"])
        self.assertTrue(again.paused)

    def test_cancel_and_retry(self):
        engine = engine_module.Engine(self.settings)
        engine.add([dict(SONG)], "277")
        engine.cancel()
        self.assertEqual(engine._items[0]["status"], "cancelled")
        self.assertEqual(engine.retry(), 1)
        self.assertEqual(engine._items[0]["status"], "pending")


class TestFirstRun(Base):
    """Primer uso: las herramientas todavía se están instalando."""

    def install(self, *results):
        """Instala yt-dlp simulando el resultado de cada intento."""
        api = Api()
        with mock.patch.object(tools, "install", side_effect=results) as fake, mock.patch("app.api.time.sleep"), \
             mock.patch.object(tools, "missing", return_value=["ytdlp"]):
            api._run_install(["ytdlp"])
        return fake.call_count, api._install["error"]

    def test_connection_drops_are_retried(self):
        self.assertEqual(self.install(TimeoutError("cortada"), True), (2, None))

    def test_gives_up_with_a_clear_problem(self):
        calls, error = self.install(*[TimeoutError("cortada")] * 3)
        self.assertEqual((calls, error["code"]), (3, "tools"))

    def test_bad_checksum_is_not_retried(self):
        self.assertEqual(self.install(tools.ToolError("huella"), True)[0], 1)

    def download(self, data, ranges=True):
        """Baja de un servidor local que se cuelga a la mitad de la primera conexión."""
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.headers.get("Range"))
                start = int(seen[-1][6:-1]) if seen[-1] and ranges else 0
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(data) - start))
                self.end_headers()
                if len(seen) == 1:
                    self.wfile.write(data[: len(data) // 2])
                    self.wfile.flush()
                    time.sleep(0.8)
                else:
                    self.wfile.write(data[start:])

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        dest = self.dir / "archivo.zip"
        try:
            with mock.patch.object(tools, "STALL", 0.3):
                tools._download(f"http://127.0.0.1:{server.server_port}/", dest, hashlib.sha256(data).hexdigest(), lambda _: None)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(dest.read_bytes(), data)
        return seen

    def test_stalled_download_continues_where_it_was(self):
        self.assertEqual(self.download(os.urandom(200_000)), [None, "bytes=100000-"])

    def test_stalled_download_restarts_if_the_server_cannot_resume(self):
        self.assertEqual(len(self.download(os.urandom(200_000), ranges=False)), 2)

    def test_ffmpeg_comes_from_github_with_its_checksum(self):
        release = {"assets": [{"name": "ffmpeg-9.1-essentials_build.zip", "digest": "sha256:" + "a" * 64}]}
        with mock.patch.object(tools, "_latest_tag", return_value="9.1"), mock.patch.object(tools, "_get_text", return_value=json.dumps(release)):
            _, version, url, sha = tools._source("ffmpeg")
            self.assertEqual((version, sha()), ("9.1", "a" * 64))
        self.assertTrue(url.startswith("https://github.com/GyanD/"))

    def test_ffmpeg_has_a_backup_source(self):
        with mock.patch.object(tools, "_latest_tag", side_effect=TimeoutError), mock.patch.object(tools, "_get_text", return_value="9.1"):
            self.assertIn("gyan.dev", tools._source("ffmpeg")[2])

    def test_songs_wait_for_the_tools(self):
        api = Api()
        api._install["running"] = True
        with mock.patch.object(tools, "missing", return_value=["ytdlp"]):
            api.engine.add([dict(SONG)], "277")
            api.engine.start()
            time.sleep(0.3)
            self.assertEqual(api.engine._items[0]["status"], "pending")
            api.engine.close()


class TestSpotifyPlaylists(Base):
    """Playlists de la cuenta conectada."""

    def api(self, **tracks):
        """Una cuenta con estas playlists. El valor son sus canciones, o un error."""
        api = Api()
        api.settings.set("music_dir", str(self.dir / "music"))
        api.account = mock.Mock(connected=True)
        api.account.playlists.return_value = [{"id": k, "name": "Rock" if k.startswith("rock") else k, "total": 1} for k in tracks]
        api.account.tracks.side_effect = lambda i, watch=None: tracks[i]
        api.do_spotify_playlists()
        return api

    def read(self, api, *ids):
        api._read_playlists([api._lists[i] for i in ids])
        return api._spotify["result"], [(i["folder"], i["track"]["title"]) for i in api.engine._items]

    def test_each_playlist_goes_to_its_own_folder(self):
        api = self.api(Viaje=([dict(SONG)], 0), Asado=([dict(SONG, title="Matador")], 2))
        result, items = self.read(api, "Viaje", "Asado")
        self.assertEqual(items, [("Viaje", "Vasos Vacíos"), ("Asado", "Matador")])
        self.assertEqual((result["added"], result["gone"]), (2, 2))
        self.assertTrue(all(p["saved"] for p in api.do_spotify_playlists()))

    def test_two_playlists_with_the_same_name_do_not_mix(self):
        api = self.api(rock1=([dict(SONG)], 0), rock2=([dict(SONG, title="Matador")], 0))
        self.assertEqual([f for f, _ in self.read(api, "rock1", "rock2")[1]], ["Rock", "Rock (2)"])
        self.assertEqual(api._guess_folder("Otro nombre", [], "rock1"), "Rock")

    def test_only_missing_songs_are_queued(self):
        make_wav(self.dir / "music" / "Viaje" / "Los Fabulosos Cadillacs - Vasos Vacíos.wav", 5)
        result, items = self.read(self.api(Viaje=([dict(SONG), dict(SONG, title="Matador")], 0)), "Viaje")
        self.assertEqual((items, result["have"]), ([("Viaje", "Matador")], 1))

    def test_one_failure_does_not_stop_the_rest(self):
        api = self.api(Mala=None, Viaje=([dict(SONG)], 0))
        good = api.account.tracks.side_effect
        api.account.tracks.side_effect = lambda i, watch=None: good(i) if i != "Mala" else (_ for _ in ()).throw(TimeoutError())
        result, items = self.read(api, "Mala", "Viaje")
        self.assertEqual((result["failed"], len(items)), (["Mala"], 1))

    def test_cancel_stops_reading(self):
        api = self.api(Viaje=([dict(SONG)], 0))
        api.do_cancel()
        result, items = self.read(api, "Viaje")
        self.assertEqual((items, result["stopped"]), ([], True))

    def test_a_rejected_connection_is_not_announced_as_connected(self):
        """Aunque ya hubiera una cuenta conectada."""
        api = self.api()
        api.account.connect.side_effect = account.AccountError("No se dio permiso en Spotify")
        api._connect("id")
        self.assertEqual((api._spotify["accepted"], api._spotify["error"]["text"]), (False, "No se dio permiso en Spotify"))

    def test_client_id_is_checked(self):
        with self.assertRaises(Problem):
            Api().do_spotify_connect("no es un id")


class TestErrorsAndTools(Base):
    def test_known_messages(self):
        cases = {
            "ERROR: [youtube] x: Sign in to confirm your age. This video may be inappropriate": "age",
            "ERROR: [youtube] x: Sign in to confirm you’re not a bot": "bot",
            "ERROR: unable to download: HTTP Error 429: Too Many Requests": "limit",
            "ERROR: [youtube] x: Video unavailable": "gone",
            "ERROR: [youtube] x: Requested format is not available": "js",
            "ERROR: algo nuevo": "unknown",
        }
        for line, code in cases.items():
            self.assertEqual(from_output(["WARNING: otra cosa", line]).code, code, line)

    def test_newest_version_wins(self):
        for v in ("2026.9.30", "2026.12.12", "2026.10.1"):
            (paths.BIN / f"yt-dlp-{v}").mkdir()
            (paths.BIN / f"yt-dlp-{v}" / "yt-dlp.exe").touch()
        self.assertIn("2026.12.12", str(tools._installed("yt-dlp", "yt-dlp.exe")))
        tools.clean_old_versions()
        self.assertEqual(len(list(paths.BIN.iterdir())), 1)

    def test_checksum_lookup(self):
        good = "a" * 64
        self.assertEqual(tools._sha_from(f"{'b' * 64}  otro.zip\n{good}  yt-dlp_win.zip", "yt-dlp_win.zip"), good)
        with self.assertRaises(tools.ToolError):
            tools._sha_from("nada", "yt-dlp_win.zip")

    def test_bad_settings_are_ignored(self):
        for key, value in (("format", "exe"), ("workers", 99), ("workers", True), ("music_dir", "relativa"), ("nada", 1)):
            with self.assertRaises(ValueError):
                self.settings.set(key, value)


if __name__ == "__main__":
    unittest.main()
