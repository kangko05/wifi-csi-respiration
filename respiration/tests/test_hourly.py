import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from hourly import measure, release_checks
from meeting_score import StopEvent


class HourlyTest(unittest.TestCase):
    def test_label_overlap_gaps_and_state_expiration(self):
        truth = [(0, 30, "숨"), (0, 15, "숨"), (8, 12, "움직임"), (30, 40, "멈춤")]
        times = np.array([0, 5, 10, 15, 24, 30, 35])
        states = np.array(["무호흡"] * 5 + ["호흡"] * 2)
        counts = measure(truth, times, states)
        self.assertEqual(counts["숨", "seconds"], 26)
        self.assertEqual(counts["숨", "episodes"], 3)
        self.assertEqual(counts["숨", "wrong"], 21)
        self.assertEqual(counts["숨", "alarms"], 2)
        self.assertEqual(counts["멈춤", "episodes"], 1)
        self.assertEqual(counts["멈춤", "wrong"], 10)

    def test_unmodified_output_across_label_edge_adds_error_time_only(self):
        counts = measure([(0, 10, "멈춤"), (10, 20, "숨")],
                         np.arange(0, 20, 5), np.array(["무호흡"] * 4))
        self.assertEqual(counts["숨", "episodes"], 1)
        self.assertEqual(counts["숨", "alarms"], 0)
        self.assertEqual(counts["숨", "wrong"], 10)

    def test_gate_requires_timely_detection_and_correct_state_time(self):
        truth = [(0, 10, "숨"), (10, 20, "멈춤"), (20, 30, "빈방")]
        ticks = np.arange(0, 30, 5)
        counts = measure(truth, ticks, np.array(["호흡", "호흡", "무호흡", "무호흡", "판정불가", "판정불가"]))
        events = [StopEvent(10, 20, 4, "검출")]
        self.assertEqual(release_checks(counts, events, counts, events, 1), [])
        quiet = measure(truth, ticks, np.repeat("판정불가", len(ticks)))
        failed = release_checks(quiet, [], counts, events, 1)
        self.assertIn("숨 정답 시간 감소", failed)
        self.assertIn("40초 안에 검출한 실제 멈춤 없음", failed)

    def test_switching_between_definite_states_in_empty_room_is_two_errors(self):
        counts = measure([(0, 15, "빈방")], np.array([0, 5, 10]), np.array(["호흡", "무호흡", "무호흡"]))
        self.assertEqual(counts["빈방", "alarms"], 2)
        self.assertEqual(counts["빈방", "무호흡", "alarms"], 1)
        self.assertEqual(counts["빈방", "wrong"], 15)

    def test_silent_detector_has_zero_coverage(self):
        counts = measure([(10, 20, "숨")], np.array([]), np.array([]))
        self.assertEqual(counts["숨", "seconds"], 10)
        self.assertEqual(counts["숨", "called"], 0)
        self.assertEqual(counts["숨", "episodes"], 0)
