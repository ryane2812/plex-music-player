import unittest

from app.ranking import (Grade, Tier, TrackHistory, end_zone_start, grade_play,
                         learn_outro, rank, rank_group)


class GradePlay(unittest.TestCase):
    def test_early_skip_is_strong(self):
        self.assertEqual(grade_play(10, 240, False), Grade.STRONG)

    def test_mid_skip_is_mild(self):
        self.assertEqual(grade_play(100, 240, False), Grade.MILD)

    def test_late_skip_before_end_zone_is_neutral(self):
        self.assertEqual(grade_play(150, 240, False), Grade.NEUTRAL)

    def test_end_zone_skip_counts_as_finished(self):
        # 240 s track: end zone starts at 204 s (last 15 %)
        self.assertAlmostEqual(end_zone_start(240), 204)
        self.assertEqual(grade_play(210, 240, False), Grade.FINISHED)

    def test_short_track_uses_20_seconds(self):
        # 90 s track: 15 % is 13.5 s, so the 20 s zone wins
        self.assertAlmostEqual(end_zone_start(90), 70)

    def test_learned_outro_counts_as_finished(self):
        self.assertEqual(grade_play(180, 300, False, outro_s=185), Grade.FINISHED)
        self.assertEqual(grade_play(100, 300, False, outro_s=185), Grade.MILD)


class LearnOutro(unittest.TestCase):
    def test_learns_repeated_late_skip(self):
        self.assertEqual(learn_outro([228, 230, 229, 231], 5, 300), 229.5)

    def test_ignores_scattered_skips(self):
        self.assertIsNone(learn_outro([40, 120, 230, 90], 5, 300))

    def test_needs_enough_plays(self):
        self.assertIsNone(learn_outro([230, 230], 2, 300))

    def test_ignores_early_cluster(self):
        self.assertIsNone(learn_outro([20, 21, 22, 20], 4, 300))


class Ranking(unittest.TestCase):
    def test_loved_despite_skipping_the_outro(self):
        grades = [grade_play(230, 240, False) for _ in range(40)]
        self.assertEqual(rank(TrackHistory(grades)), Tier.LOVED)

    def test_many_plays_beat_few_with_same_early_skips(self):
        few = [Grade.STRONG] * 3
        many = [Grade.FINISHED] * 30 + [Grade.STRONG] * 3
        self.assertEqual(rank(TrackHistory(few)), Tier.AVOID)
        self.assertIn(rank(TrackHistory(many)), (Tier.LOVED, Tier.LIKED))

    def test_few_plays_is_neutral(self):
        self.assertEqual(rank(TrackHistory([Grade.STRONG, Grade.STRONG])), Tier.NEUTRAL)

    def test_mostly_skipped(self):
        grades = [Grade.MILD] * 6 + [Grade.FINISHED] * 2
        self.assertEqual(rank(TrackHistory(grades)), Tier.SKIPPED)

    def test_never_play_is_avoid(self):
        self.assertEqual(rank(TrackHistory([Grade.FINISHED] * 50, never_play=True)), Tier.AVOID)

    def test_really_like_lifts_a_new_track(self):
        self.assertEqual(rank(TrackHistory([], really_like=True)), Tier.LIKED)

    def test_album_follows_its_tracks(self):
        loved = TrackHistory([Grade.FINISHED] * 10)
        album = rank_group([loved, loved, TrackHistory([Grade.STRONG])])
        self.assertEqual(album, Tier.LOVED)


if __name__ == "__main__":
    unittest.main()
