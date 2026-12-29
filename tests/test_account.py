"""Conexión con Spotify, con respuestas simuladas."""

import io
import json
import socket
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

from app import account
from app.account import Account, AccountError


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipUnless(sys.platform == "win32", "la sesión se cifra con Windows")
class TestAccount(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "spotify.bin"

    def connected(self, expires_in=3600):
        a = Account("cliente", self.file)
        a._save({"access_token": "acceso", "refresh_token": "renovar", "expires_in": expires_in})
        return a

    def test_session_is_encrypted_and_belongs_to_one_app(self):
        self.connected()
        self.assertNotIn(b"renovar", self.file.read_bytes())
        self.assertTrue(Account("cliente", self.file).connected)
        self.assertFalse(Account("otro", self.file).connected)

    def test_disconnect_deletes_the_session(self):
        a = self.connected()
        a.disconnect()
        self.assertFalse(self.file.exists() or a.connected)

    def test_expired_session_is_renewed_and_keeps_the_old_refresh_token(self):
        a = self.connected(expires_in=0)
        with mock.patch.object(account, "_post", return_value={"access_token": "nuevo"}):
            self.assertEqual(a._token(), "nuevo")
        self.assertEqual(a._session["refresh_token"], "renovar")

    def test_waits_when_spotify_asks(self):
        busy = urllib.error.HTTPError("u", 429, "", {"Retry-After": "3"}, io.BytesIO())
        with mock.patch("urllib.request.urlopen", side_effect=[busy, io.BytesIO(b'{"id": "yo"}')]), mock.patch("app.account.time.sleep") as sleep:
            self.assertEqual(self.connected().get("me"), {"id": "yo"})
        sleep.assert_called_once_with(3)

    def test_reads_every_page_and_skips_repeated_songs_podcasts_and_local_files(self):
        song = {"type": "track", "name": "Lento", "artists": [{"name": "Julieta Venegas"}], "duration_ms": 239000, "uri": "spotify:track:1",
                "album": {"name": "Sí", "release_date": "2003"}, "external_ids": {"isrc": "X"}}
        pages = [{"items": [{"item": song}, {"item": {"type": "episode", "name": "Pódcast"}}, {"item": None}], "next": account.API + "/pagina2"},
                 {"items": [{"track": {**song, "uri": "spotify:track:2"}}, {"item": song}, {"item": song, "is_local": True}], "next": None}]
        a = self.connected()
        with mock.patch.object(a, "get", side_effect=pages):
            tracks = a.tracks("lista")
        self.assertEqual(len(tracks), 2)
        self.assertEqual((tracks[0]["title"], tracks[0]["duration"], tracks[0]["isrc"]), ("Lento", 239.0, "X"))

    def login(self, change_state=False, error=False):
        """Hace de navegador: acepta o rechaza en la dirección local."""
        asked = {}

        def browser(url):
            asked.update({k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(url).query).items()})
            reply = {"state": "falso" if change_state else asked["state"], **({"error": "access_denied"} if error else {"code": "codigo"})}

            def visit():
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/callback?" + urllib.parse.urlencode(reply)).read()
                except urllib.error.HTTPError:
                    pass
            threading.Thread(target=visit, daemon=True).start()

        port = free_port()
        a = Account("cliente", self.file)
        with mock.patch.object(account, "PORT", port), mock.patch("app.account.webbrowser.open", browser), \
             mock.patch.object(account, "_post", return_value={"access_token": "a", "refresh_token": "r"}) as post:
            a.connect(timeout=2)
        return a, asked, post.call_args[0][0]

    def test_login_only_asks_to_read_playlists_and_sends_no_secret(self):
        a, asked, sent = self.login()
        self.assertTrue(a.connected)
        self.assertEqual(asked["scope"], "playlist-read-private playlist-read-collaborative")
        self.assertEqual(asked["code_challenge_method"], "S256")
        self.assertNotIn("client_secret", sent)

    def test_foreign_answers_and_rejections_do_not_connect(self):
        for case in ({"change_state": True}, {"error": True}):
            with self.assertRaises(AccountError):
                self.login(**case)
            self.assertFalse(self.file.exists())


if __name__ == "__main__":
    unittest.main()
