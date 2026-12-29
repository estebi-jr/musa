"""Musa elige la canción correcta."""

import unittest

from app.matching import ACCEPT_SCORE, Candidate, Track, core_title, rank, score, versions

VASOS = Track("Vasos Vacíos - Remasterizado 2008", ["Los Fabulosos Cadillacs"], 279.986, "El Ritmo Mundial")


def cand(title, duration, channel="Alguien", source="youtube", views=1000, **extra):
    return Candidate(id=title + str(duration), url="u", title=title, duration=duration, channel=channel, source=source, views=views, **extra)


class TestRealCase(unittest.TestCase):
    """Resultados reales de YouTube para la canción que bajó un video de una hora."""

    RESULTS = [
        cand("Los Fabulosos Cadillacs - Vasos Vacíos (1993) (Álbum Completo)", 3808, views=4694647),
        cand("Los Fabulosos Cadillacs - Vasos Vacíos - Festival de Viña del Mar 2017 - HD 1080p", 487, "FESTIVALDEVINACHILE", views=6800034),
        cand("Los Fabulosos Cadillacs - Vasos Vacíos (En Vivo)", 281, "Los Fabulosos Cadillacs", views=900000000),
        cand("Los Fabulosos Cadillacs - Vasos Vacios (Versión Karaoke)", 280, "PARTY TYME KARAOKE EN ESPAÑOL"),
        cand("Los Fabulosos Cadillacs - Vasos Vacíos (Official Audio)", 282, "Los Fabulosos Cadillacs", views=53045564),
        cand("Vasos Vacios (Los Fabulosos Cadillacs Reggae Cover)", 279, "Alvaro Alcocer", "soundcloud"),
    ]

    def test_only_the_studio_version_survives(self):
        ranked = rank(VASOS, self.RESULTS, 10)
        self.assertEqual([c.title for c in ranked], ["Los Fabulosos Cadillacs - Vasos Vacíos (Official Audio)"])

    def test_official_catalog_wins(self):
        official = cand("Vasos Vacíos (Remasterizado 2008)", 280, "Los Fabulosos Cadillacs", "ytmusic", 283000000, artists=["Los Fabulosos Cadillacs"])
        self.assertIs(rank(VASOS, [*self.RESULTS, official], 10)[0], official)


class TestRules(unittest.TestCase):
    def ok(self, track, candidate, tolerance=10):
        return score(track, candidate, tolerance).score >= ACCEPT_SCORE

    def test_live_is_fine_when_asked_for(self):
        t = Track("Andar Conmigo (En Vivo)", ["Julieta Venegas"], 239)
        self.assertTrue(self.ok(t, cand("Julieta Venegas - Andar Conmigo (En Vivo)", 239, "Julieta Venegas")))

    def test_live_as_part_of_the_name(self):
        t = Track("Live Forever", ["Oasis"], 276)
        self.assertTrue(self.ok(t, cand("Oasis - Live Forever (Official Video)", 277, "Oasis")))

    def test_radio_edit_is_not_a_remix(self):
        self.assertEqual(versions("World Hold On - Radio Edit"), set())
        self.assertEqual(versions("World Hold On (David Guetta Remix)"), {"remix"})

    def test_wrong_song_same_artist_and_length(self):
        t = Track("Estrechez De Corazón", ["Los Prisioneros"], 298)
        self.assertFalse(self.ok(t, cand("Por Qué Los Ricos", 297, "Los Prisioneros", "ytmusic", artists=["Los Prisioneros"])))

    def test_tribute_versions_are_covers(self):
        t = Track("Love Me Again", ["John Newman"], 239)
        self.assertFalse(self.ok(t, cand("Love Me Again (Originally Performed By John Newman)", 235, "A.C.T", "ytmusic", artists=["A.C.T"])))

    def test_same_title_other_artist(self):
        t = Track("Your Love", ["The Outfield"], 223)
        self.assertFalse(self.ok(t, cand("Your Love", 223, "Nicki Minaj", "ytmusic", artists=["Nicki Minaj"])))

    def test_unknown_length_still_rejects_long_videos(self):
        t = Track("Matador", ["Los Fabulosos Cadillacs"])
        self.assertFalse(self.ok(t, cand("Los Fabulosos Cadillacs - Matador", 3600)))
        self.assertTrue(self.ok(t, cand("Los Fabulosos Cadillacs - Matador", 275)))

    def test_broadcasts_and_missing_length_are_rejected(self):
        t = Track("Matador", ["Los Fabulosos Cadillacs"], 275)
        self.assertFalse(self.ok(t, cand("Los Fabulosos Cadillacs - Matador", None)))
        self.assertFalse(self.ok(t, cand("Los Fabulosos Cadillacs - Matador", 275, live_now=True)))

    def test_other_alphabets_and_punctuation(self):
        self.assertTrue(self.ok(Track("夜に駆ける", ["YOASOBI"], 261), cand("YOASOBI「夜に駆ける」 Official Music Video", 261, "YOASOBI")))
        self.assertTrue(self.ok(Track("Back In Black", ["AC/DC"], 255), cand("ACDC - Back in Black", 256)))

    def test_core_title(self):
        self.assertEqual(core_title("Dirty Harry (feat. Bootie Brown)"), "Dirty Harry")
        self.assertEqual(core_title("Matador - Remasterizado 2008"), "Matador")
        self.assertEqual(core_title("(What's The Story)"), "(What's The Story)")


if __name__ == "__main__":
    unittest.main()
