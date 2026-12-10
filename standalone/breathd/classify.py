"""CIR candidates of one link at one update -> a breath score per candidate.

Same arithmetic as experiments/v3 (cands.branches "cir", ticks.usable / cut / level_of, v3judge.prepare with options
clip, prev, ms, peer, and the W60 linear model of the cir branch fit on all units). Input columns of the model:
the 46 candidate values, 14 peer differences, 15 values of the same line on the last 20 s, 3 distances to earlier windows.
"""

import numpy as np

from breathd import candidates as cd
from breathd.model import MODEL

WINDOWS = (20.0, 60.0)
F = cd.FEATURES
CLIP = [F.index(n) for n in ("end1_med", "end1_top", "end2_med", "end2_top", "tail6_med", "tail6_top", "tail10_med", "tail10_top",
                             "cend20_med", "cend20_top", "cend30_med", "cend30_top")]
PEER = [F.index(n) for n in ("so_top", "so_med", "lock_top", "lock_med", "rep_top", "pat_end", "pat_half", "depth_top", "h2lock_top",
                             "frac", "coh", "cv_top", "jit_top", "run_top")]
MS = [F.index(n) for n in ("so_top", "so_med", "lock_top", "pat_end", "pat_half", "run_top", "duty_top", "cv_top", "share", "rank",
                           "end2_top", "tail10_top")]
DEPTH = F.index("depth_top")
MS_TOL = 3.0     # /min: how near the 20 s candidate must be to count as the same line
PREV_CAP = 6.0   # /min
PREV_STEPS = (12, 24, 36)  # updates back: the 60 s windows that share no packet with this one


def packets(blocks, lo, hi):
    """Blocks of one link -> arrays for host times in [lo, hi]; board time unwrapped per boot, in seconds. None when empty."""
    keep = [b for b in blocks if ((b.host >= lo) & (b.host <= hi)).any()]
    if not keep:
        return None
    m = [(b.host >= lo) & (b.host <= hi) for b in keep]
    p = {k: np.concatenate([getattr(b, k)[mi] for b, mi in zip(keep, m)]) for k in ("host", "board_us", "boot", "csi", "agc", "fft")}
    board = p.pop("board_us").copy()
    for boot in np.unique(p["boot"]):
        i = np.flatnonzero(p["boot"] == boot)
        wraps = np.r_[0, np.cumsum(np.diff(board[i]) < -(1 << 31))]
        board[i] = board[i] + wraps * (1 << 32)
    p["board"] = board / 1e6
    return p


def cut(pk, lo, hi):
    m = (pk["host"] > lo) & (pk["host"] <= hi)
    return {k: v[m] for k, v in pk.items()}


def usable(sel, seconds):
    """One boot, >= 25 packets/s, covers 0.9 of the length, no gap over 1 s."""
    n = len(sel["host"])
    if n < 25 * seconds or len(np.unique(sel["boot"])) > 1:
        return False
    d = np.diff(sel["board"])
    return bool((d > 0).all() and d.max() <= 1.0 and sel["board"][-1] - sel["board"][0] >= 0.9 * seconds)


def cir(csi):
    """Taps 0..3 (real, imag) of the HT20 channel with each packet's least-squares phase line removed. -> (n, 8)"""
    h = csi.astype(np.complex128)
    levels = np.abs(h).mean(axis=0)
    active = np.flatnonzero(levels > 0.05 * levels.max())
    active = active[active != 28]
    carriers = active - 28
    k = carriers - carriers.mean()
    ph = np.unwrap(np.angle(h[:, active]), axis=1)
    slope = ph @ k / np.dot(k, k)
    aligned = h[:, active] * np.exp(-1j * (ph.mean(axis=1, keepdims=True) + slope[:, None] * k))
    spectrum = np.zeros((len(aligned), 64), dtype=aligned.dtype)
    spectrum[:, carriers % 64] = aligned
    taps = np.fft.ifft(spectrum, axis=1)[:, :4]
    return np.c_[taps.real, taps.imag]


def rows(sel):
    """Usable window -> (n candidates, 46) values, float64."""
    x = cir(sel["csi"])
    w = cd.Window(sel["board"] - sel["board"][0], x)
    f, p, _ = cd.candidates(w)
    half = x.shape[1] // 2
    level = np.tile(np.sqrt((x[:, :half] ** 2 + x[:, half:] ** 2).mean(axis=0)), 2)
    return cd.features(w, f, p, level).astype(np.float64)


def inputs(x60, x20, past):
    """x60 (n, 46) of this update's 60 s window, x20 the 20 s window's rows or None, past = for each of PREV_STEPS the rates
    of that earlier 60 s window or None. -> (n, 78) model inputs."""
    n = len(x60)
    f = x60[:, 0]
    peer = np.full((n, len(PEER)), np.nan)
    if n >= 2:
        with np.errstate(all="ignore"):
            for i in range(n):
                peer[i] = x60[i, PEER] - np.nanmedian(np.delete(x60[:, PEER], i, axis=0), axis=0)
    ms = np.full((n, 3 + len(MS)), np.nan)
    if x20 is not None and len(x20):
        for i in range(n):
            j = int(np.argmin(np.abs(x20[:, 0] - f[i])))
            d = abs(x20[j, 0] - f[i])
            if d > MS_TOL:
                ms[i, 0], ms[i, 1] = 1.0, MS_TOL
            else:
                ms[i, 0], ms[i, 1], ms[i, 2] = 0.0, d, x20[j, DEPTH] - x60[i, DEPTH]
                ms[i, 3:] = x20[j, MS]
    prev = np.full((n, len(PREV_STEPS)), np.nan)
    for j, rates in enumerate(past):
        if rates is not None and len(rates):
            prev[:, j] = np.minimum(PREV_CAP, np.abs(f[:, None] - rates[None, :]).min(axis=1))
    base = x60.copy()
    base[:, CLIP] = np.minimum(base[:, CLIP], 0.0)
    return np.column_stack([base, peer, ms, prev])


class Model:
    def __init__(self):
        self.med, self.mu, self.sd, self.beta = (np.array(MODEL[k], np.float64) for k in ("med", "mu", "sd", "beta"))
        self.b0 = float(MODEL["b0"])

    def score(self, X):
        z = (np.where(np.isfinite(X), X, self.med) - self.mu) / self.sd
        return 1 / (1 + np.exp(-(z @ self.beta + self.b0)))
