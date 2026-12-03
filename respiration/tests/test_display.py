import unittest

from display import ApneaWait


def shown(wait_s, states, step_s=5.0):
    display = ApneaWait(wait_s)
    return [display.update(i * step_s, s) for i, s in enumerate(states)]


class ApneaWaitTest(unittest.TestCase):
    def test_short_apnea_is_never_shown(self):
        self.assertEqual(shown(10, ["호흡", "무호흡", "무호흡", "호흡"]), ["호흡", "호흡", "호흡", "호흡"])

    def test_apnea_is_shown_once_it_has_lasted_the_wait(self):
        self.assertEqual(shown(10, ["호흡", "무호흡", "무호흡", "무호흡", "무호흡"]), ["호흡", "호흡", "호흡", "무호흡", "무호흡"])

    def test_return_to_breathing_is_not_delayed(self):
        self.assertEqual(shown(10, ["무호흡", "무호흡", "무호흡", "호흡"])[-1], "호흡")

    def test_interrupted_apnea_starts_the_wait_again(self):
        self.assertEqual(shown(10, ["호흡", "무호흡", "무호흡", "판정불가", "무호흡", "무호흡"]),
                         ["호흡", "호흡", "호흡", "판정불가", "판정불가", "판정불가"])

    def test_zero_wait_shows_the_detector_state(self):
        states = ["호흡", "무호흡", "호흡", "무호흡"]
        self.assertEqual(shown(0, states), states)

    def test_apnea_before_any_other_state_is_shown_at_once(self):
        self.assertEqual(shown(10, ["무호흡"]), ["무호흡"])


if __name__ == "__main__":
    unittest.main()
