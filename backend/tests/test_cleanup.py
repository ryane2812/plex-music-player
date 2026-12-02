import unittest

from app.cleanup import guess_from_path, is_suspicious, name_reasons


class NameReasons(unittest.TestCase):
    def test_track_titles_as_artists(self):
        for n in ["1. Intro", "2. Rare Chandeliers", "03 Greedo", "04Starwars", "12. Blood Of The Goat"]:
            self.assertTrue(name_reasons(n), n)

    def test_numbers_only_and_handles(self):
        self.assertTrue(name_reasons("9"))
        self.assertTrue(name_reasons("65"))
        self.assertTrue(name_reasons("@joerogan TEACHES ACTION BRONSON HIS GO"))

    def test_real_artists_pass(self):
        for n in ["50 Cent", "88-Keys", "Mara Lind", "The Quiet Engines"]:
            self.assertEqual(name_reasons(n), [], n)

    def test_matches_own_track(self):
        self.assertIn("name matches one of its own track titles",
                      is_suspicious("Intro", 5, ["Intro", "Other"]))

    def test_lone_track_is_weak_hint(self):
        self.assertEqual(is_suspicious("Some Band", 1), ["only one track"])
        self.assertEqual(is_suspicious("Some Band", 12), [])


class PathGuess(unittest.TestCase):
    def test_posix(self):
        self.assertEqual(guess_from_path("/music/Mara Lind/Glass Harbor/01 - Low Tide Signal.mp3"),
                         ("Glass Harbor".replace("Glass Harbor", "Mara Lind"), "Glass Harbor"))

    def test_windows(self):
        self.assertEqual(guess_from_path("D:\\Music\\Dana\\Salt\\01 x.mp3"), ("Dana", "Salt"))


if __name__ == "__main__":
    unittest.main()
