import unittest

import numpy as np

import waveform


class WaveformTest(unittest.TestCase):
    def test_known_delay_with_missing_subcarriers(self):
        carriers = np.setdiff1d(np.arange(-28, 29), [-22, -1, 0, 7, 12])
        gain = 0.25 + 0.75j
        delay = 3
        response = gain * np.exp(-2j * np.pi * carriers * delay / 64)
        taps = waveform._ht20_taps(response[None, :], carriers)[0]
        self.assertEqual(np.argmax(np.abs(taps)), delay)
        np.testing.assert_allclose(taps[delay], gain * len(carriers) / 64)
