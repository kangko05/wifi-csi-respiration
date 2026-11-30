import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
import meeting_score
import score


class MeetingScoreTest(unittest.TestCase):
    def test_last_tick_before_marker_and_no_credit_after_end(self):
        truth = [(0, 101, "숨", 15), (101, 121, "멈춤", None)]
        grid = np.arange(95, 131, 5)
        labels = np.where(grid < 101, "숨", "멈춤")
        t = np.array([95., 100., 105., 121.])
        states = np.array(["모름", "호흡", "호흡", "무호흡"])
        counts, events = meeting_score.score_output(grid, labels, truth, t, states)
        self.assertEqual(sum(counts.values()), len(grid))
        self.assertGreater(counts["멈춤", meeting_score.MISSING], 0)
        self.assertEqual(events[0].reason, "구간 내 무호흡 없음")
        t[-1] = 120
        _, events = meeting_score.score_output(grid, labels, truth, t, states)
        self.assertEqual(events[0].delay, 19)

    def test_continuous_breath_output_is_not_a_recovery(self):
        truth = [(0, 60, "멈춤", None, "", ""), (60, 120, "숨", 15, "", "")]
        _, _, starts = score.score(truth, np.array([55, 60]), np.array(["호흡", "호흡"]), np.array([15, 15]))
        self.assertEqual(starts, [])

    def test_unobservable_stop_remains_in_denominator(self):
        truth = [(0, 60, "숨", 15), (60, 70, "멈춤", None)]
        grid = np.array([60., 65.])
        _, events = meeting_score.score_output(grid, ["멈춤", "멈춤"], truth,
                                               np.array([55., 60.]), np.array(["판정불가", "무호흡"]))
        self.assertEqual(len(events), 1)
        self.assertTrue(np.isnan(events[0].delay))


if __name__ == "__main__":
    unittest.main()
