import unittest
from unittest.mock import Mock

import numpy as np

import features
import judge2
import meeting_judge


class MeetingStateTest(unittest.TestCase):
    def test_conflicting_rate_needs_waveform_support_after_observed_stop(self):
        def evidence(feature):
            candidate = meeting_judge.Regression([feature], [0], [1], [1], 0)
            endpoint = meeting_judge.Regression(["A_end"], [0], [1], [1], 0)
            return meeting_judge.Evidence(candidate, endpoint, 2, 0)

        model = meeting_judge.Model(evidence("cv"), evidence("A_rep"), [])
        system = meeting_judge.System(model, iter(["link"]))
        cols = meeting_judge.COLUMNS
        cands = np.zeros((2, len(cols)))
        cands[:, cols.index("rate")] = [10, 20]
        cands[:, cols.index("cv")] = [3, -3]
        cands[:, cols.index("A_rep")] = [-3, 3]
        cands[:, cols.index("A_end")] = 1
        cands[:, cols.index("tail")] = 1
        cands[:, cols.index("c_max")] = .8
        quality = np.zeros(len(features.QUALITY))

        def decide(t):
            return system.decide({"link": (quality, cands.copy(), False)}, t)[0]

        for t in range(0, 30, 5):
            state = decide(t)
        self.assertEqual(state, "호흡")
        cands[1, cols.index("tail")] = 0
        self.assertEqual(decide(30), "호흡")
        self.assertEqual(decide(35), "무호흡")
        cands[:, cols.index("A_rep")] = [3, -3]
        self.assertEqual(decide(40), "호흡")

    def test_confirmed_stop_and_uncertain_expire_separately(self):
        evidence = meeting_judge.Evidence(
            meeting_judge.Regression(["cv"], [0], [1], [1], 0),
            meeting_judge.Regression(["A_end"], [0], [1], [1], 0), 2, 0)
        tracker = meeting_judge.Tracking(evidence, ["link"])
        judge = tracker.judges["link"]
        q = np.zeros(len(features.QUALITY))
        candidates = np.zeros((1, len(meeting_judge.COLUMNS)))
        candidates[:, judge2.RATE] = 20
        judge._enter(0, "무호흡", "또렷함 숨이 창 끝에서 끊김")
        self.assertEqual(judge.decide(q, candidates, 300).state, "무호흡")
        self.assertEqual(judge.decide(q, candidates, 600).state, "모름")
        judge._enter(605, "무호흡", "또렷함 숨이 창 끝에서 끊김")
        self.assertEqual(judge.decide(None, candidates[:0], 610, skipped=True).state, "판정불가")
        self.assertEqual(judge.decide(q, candidates, 910).state, "모름")

        # 재진입 점수는 넘지만 창 끝 파형이 끊긴 경쟁 후보도 무호흡 연장을 중단한다.
        judge._enter(915, "무호흡", "또렷함 숨이 창 끝에서 끊김")
        candidates[:, meeting_judge.COLUMNS.index("cv")] = 10
        for t in range(1190, 1215, 5):
            self.assertEqual(judge.decide(q, candidates, t).state, "무호흡")
        self.assertEqual(judge.decide(q, candidates, 1215).state, "모름")

    def test_recent_apnea_requires_current_waveform_evidence_for_reentry(self):
        config = judge2.Config(routes=((2, 2.),), recent_entry_line=2., min_breaths=0)
        quality = np.zeros(len(features.QUALITY))
        candidate = np.zeros((1, len(features.CAND)))
        candidate[:, judge2.RATE] = 15
        candidate[:, judge2.TAIL] = 1
        for elapsed, strength, expected in [(5, 1., "무호흡"), (5, 2., "호흡"),
                                            (60, -1., "무호흡"), (60, 1., "호흡")]:
            with self.subTest(elapsed=elapsed, strength=strength):
                judge = judge2.Judge(None, config)
                judge._enter(0, "무호흡", "멈춤")
                judge.past.append((elapsed - 5, np.array([15]), np.array([9.])))
                tick = judge.decide(quality, candidate, elapsed, candidate_scores=np.array([strength]))
                self.assertEqual(tick.state, expected)

    def test_continuation_needs_fresh_output_and_measured_endpoint(self):
        positive = meeting_judge.Regression(["A_end"], [0], [1], [1], 1)
        evidence = meeting_judge.Evidence(positive, positive, 2, 0)
        model = meeting_judge.Model(evidence, evidence, [])
        for elapsed, endpoint, new_rate, expected in [(5, 1., 15., "호흡"), (10, 1., 15., "무호흡"),
                                                      (5, np.nan, 15., "무호흡"), (5, -2., 15., "무호흡"),
                                                      (5, 1., 5.5, "무호흡")]:
            with self.subTest(elapsed=elapsed, endpoint=endpoint, rate=new_rate):
                system = meeting_judge.System(model, ["a", "b"])
                cands = np.zeros((1, len(meeting_judge.COLUMNS)))
                cands[0, judge2.RATE] = new_rate
                cands[0, meeting_judge.COLUMNS.index("A_end")] = endpoint
                obs = {n: (np.zeros(len(features.QUALITY)), cands, False) for n in ("a", "b")}

                def output(state, link, time, rate):
                    return state, link, {link: judge2.Tick(time, state, "", rate, 1.)}

                system.full.decide = Mock(side_effect=[output("호흡", "a", 0, 15.), output("무호흡", "a", elapsed, np.nan)])
                system.wave.decide = Mock(side_effect=[output("호흡", "b", 0, 15.), output("호흡", "b", elapsed, new_rate)])
                system.decide(obs, 0)
                state, link, ticks = system.decide(obs, elapsed)
                self.assertEqual((state, ticks[link].state), (expected, expected))

    def test_weak_track_loses_breath_when_endpoint_stops(self):
        config = judge2.Config(routes=((1, 2.),), min_breaths=0, switch=False)
        judge = judge2.Judge(None, config)
        quality = np.zeros(len(features.QUALITY))
        candidate = np.zeros((1, len(features.CAND)))
        candidate[0, judge2.RATE] = 15
        candidate[0, judge2.TAIL] = 1
        candidate[0, judge2.C_MAX] = 0.1

        tick = judge.decide(quality, candidate, 0, candidate_scores=np.array([3.]), end_visible=np.array([True]))
        self.assertEqual(tick.state, "호흡")
        for t in (5, 10):
            tick = judge.decide(quality, candidate, t, candidate_scores=np.array([0.5]), end_visible=np.array([False]))
        self.assertEqual(tick.state, "판정불가")
        self.assertEqual(tick.why, "신호가 약해짐")


if __name__ == "__main__":
    unittest.main()
