"""Checks of v3lib.candidates on synthetic windows: one sine -> one candidate, two sines -> two, a line that wanders
in rate and depth does not split inside its main lobe.

    python -B test_cands.py
"""
import numpy as np

import v3lib


def window(seconds, rates, noise, seed=0, wander=0.0):
    rng = np.random.default_rng(seed)
    tau = np.arange(int(seconds * 100)) / 100.0 + rng.uniform(0, 0.004, int(seconds * 100))
    tau -= tau[0]
    x = np.zeros((len(tau), 6))
    for r in rates:
        f = r / 60.0
        phase = 2 * np.pi * f * tau + wander * np.sin(2 * np.pi * tau / 23.0)
        depth = 1 + 0.5 * wander * np.sin(2 * np.pi * tau / 17.0)
        x += depth[:, None] * np.sin(phase[:, None] + rng.uniform(0, 6.28, 6))
    return v3lib.Window(tau, x + noise * rng.standard_normal(x.shape) + 5.0)


def near(found, rate, win):
    return int((np.abs(found - rate / 60.0) < 0.9 * win.sep).sum())


for seconds in (20.0, 60.0):
    w = window(seconds, [14.0], 0.0)
    f, p, fl = v3lib.candidates(w)
    assert len(f) == 1 and abs(f[0] * 60 - 14.0) < 0.05, (seconds, f * 60)
    w = window(seconds, [10.0, 22.0], 0.0)
    f, p, fl = v3lib.candidates(w)
    assert len(f) == 2 and sorted(np.round(f * 60).tolist()) == [10.0, 22.0], (seconds, f * 60)
    for seed in range(20):
        w = window(seconds, [14.0], 1.0, seed)
        f, _, _ = v3lib.candidates(w)
        assert near(f, 14.0, w) == 1, (seconds, seed, f * 60)
        w = window(seconds, [10.0, 22.0], 1.0, seed)
        f, _, _ = v3lib.candidates(w)
        assert near(f, 10.0, w) == 1 and near(f, 22.0, w) == 1, (seconds, seed, f * 60)
        w = window(seconds, [14.0], 1.0, seed, wander=1.0)
        f, _, _ = v3lib.candidates(w)
        assert near(f, 14.0, w) == 1, ("wander", seconds, seed, f * 60)
    rows = v3lib.features(w, f, _, np.ones(6))
    assert rows.shape == (len(f), len(v3lib.FEATURES))
print("ok: 사인 1개 -> 후보 1개, 사인 2개 -> 후보 2개, 흔들리는 한 줄 -> 주엽 안 후보 1개 (20 s, 60 s, 잡음 20가지)")
