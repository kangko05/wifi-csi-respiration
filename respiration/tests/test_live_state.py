import unittest
from unittest.mock import patch

import numpy as np

import features
import judge2
import live2
import stream


class ConstantScore:
    def score(self, rows):
        return np.full(len(rows), 10.0)


class LiveStateTest(unittest.TestCase):
    def setUp(self):
        config = judge2.Config(routes=((1, 0),), min_breaths=0, switch=False)
        self.judge = judge2.Judge(ConstantScore(), config)
        self.quality = np.zeros(len(features.QUALITY))
        self.row = np.ones((1, len(features.CAND)))
        self.row[:, judge2.RATE] = 20

    def test_motion_prevents_entry_and_releases_track(self):
        self.quality[judge2.MOVE] = 1
        self.assertEqual(self.judge.decide(self.quality, self.row, 0).state, "움직임")
        self.quality[judge2.MOVE] = 0
        self.assertEqual(self.judge.decide(self.quality, self.row, 5).state, "호흡")
        self.quality[judge2.DISTURB] = 10
        self.assertEqual(self.judge.decide(self.quality, self.row, 10).state, "움직임")

    def test_gap_requires_new_evidence(self):
        self.judge.decide(self.quality, self.row, 0)
        self.row[:, judge2.TAIL] = 0
        self.judge.decide(self.quality, self.row, 5)
        self.judge.decide(None, self.row[:0], 10, skipped=True)
        self.assertEqual(self.judge.decide(self.quality, self.row, 605).state, "모름")

    def test_disabled_switch_preserves_rate(self):
        self.judge.decide(self.quality, self.row, 0)
        self.row[:, judge2.RATE] = 30
        tick = self.judge.decide(self.quality, self.row, 5)
        self.assertEqual(tick.rate_per_min, 20)

    def test_fusion_releases_missing_link(self):
        fuser = judge2.Fuser()
        fuser.feed(0, {"a": ("무호흡", ""), "b": ("모름", "")})
        self.assertEqual(fuser.feed(5, {"b": ("모름", "")}), ("모름", "b"))

    def test_late_first_link_does_not_hide_earlier_ticks(self):
        def batch(seconds):
            seconds = np.array(seconds, dtype=int)
            packets = np.ones(len(seconds), dtype=int)
            return stream.Batch(packets[:, None], seconds, packets, packets, packets, packets, 1, seconds * 10**9)
        sources = {"late": [batch([101])], "early": [batch([1, 6, 11])]}
        ticks = live2.windows(sources)
        time_s, windows = next(ticks)
        self.assertEqual(time_s, 6)
        self.assertIsNone(windows["late"])
        self.assertEqual(len(windows["early"].t_us), 1)

    def test_follow_reports_total_loss(self):
        ones = np.ones(1, dtype=int)
        batch = stream.Batch(ones.reshape(1, 1), ones, ones, ones, ones, ones, 1, ones * 10**9)
        sources = {"a": [batch, None, None, None]}
        with patch.object(live2.time, "monotonic_ns", side_effect=[0, 5*10**9, 10*10**9, 15*10**9]):
            ticks = list(live2.windows(sources, follow=True))
        self.assertEqual([time_s for time_s, _ in ticks], [6, 11, 16])
        self.assertIsNone(ticks[-1][1]["a"])


if __name__ == "__main__":
    unittest.main()
