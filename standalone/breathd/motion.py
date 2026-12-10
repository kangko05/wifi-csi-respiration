"""Is the 60 s window of a link a moving window? The same two values and limits as the judge of 2026-12-07
(respiration/features.py `disturb`, `move`; judge2 move_max 0.25, disturb_max 4.0), on the same amplitude processing
(respiration/pipeline.py: gain steps removed, 100 Hz grid, Savitzky-Golay 1 s order 3, 2 Hz low pass to 10 Hz,
0.04 Hz high pass).
"""
import numpy as np
from scipy import signal

GRID_HZ, OUT_HZ = 100.0, 10.0
SG_N, SG_ORDER = 101, 3
LOWPASS = signal.butter(4, 2.0, btype="lowpass", fs=GRID_HZ, output="sos")
TREND = signal.butter(2, 0.04, btype="highpass", fs=OUT_HZ, output="sos")
MOVE_MAX, DISTURB_MAX = 0.25, 4.0
TAIL_BLOCKS = 10


def _gain_correct(amp, agc, fft):
    level = amp.mean(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        d = 20 * np.log10(level[1:] / level[:-1])
    d_agc, d_fft = np.diff(agc), np.diff(fft)
    ok = np.isfinite(d)
    m = ok & (d_agc == 0) & (d_fft != 0)
    fft_db = float(np.median(d[m] / d_fft[m])) if m.any() else 0.0
    m = ok & (d_agc != 0)
    agc_db = float(np.median((d[m] - fft_db * d_fft[m]) / d_agc[m])) if m.any() else 0.0
    pairs, counts = np.unique(np.stack([agc, fft], axis=1), axis=0, return_counts=True)
    ref_agc, ref_fft = pairs[np.argmax(counts)]
    db = agc_db * (agc - ref_agc) + fft_db * (fft - ref_fft)
    return amp / 10 ** (db / 20)[:, None]


def values(tau, csi, agc, fft):
    """-> (move, disturb). tau (n,) seconds from the window's first packet."""
    amp = np.abs(csi).astype(np.float64)
    amp = amp[:, (amp != 0).any(axis=0)]
    if amp.shape[1] == 0:
        return np.nan, np.nan
    amp = _gain_correct(amp, agc, fft)
    grid = np.arange(int(np.floor(tau[-1] * GRID_HZ)) + 1) / GRID_HZ
    x = np.stack([np.interp(grid, tau, amp[:, b]) for b in range(amp.shape[1])], axis=1)
    x = signal.savgol_filter(x, SG_N, SG_ORDER, axis=0, mode="nearest")
    x = signal.sosfiltfilt(LOWPASS, x, axis=0)[::int(round(GRID_HZ / OUT_HZ))]
    x = signal.sosfiltfilt(TREND, x, axis=0, padlen=len(x) - 1)
    step = int(round(OUT_HZ))
    n = len(x) // step
    if n < 2:
        return np.nan, np.nan

    def block_rms(z):
        return np.sqrt((z[len(z) - n * step:].reshape(n, step, -1) ** 2).mean(axis=(1, 2)))

    rms = block_rms((x - x.mean(axis=0)) / (x.std(axis=0) + 1e-12))
    med = np.median(rms)
    disturb = float(rms[-TAIL_BLOCKS:].max() / med) if med > 0 else np.nan
    sd = x.std(axis=0)
    rms = block_rms(np.divide(x - x.mean(axis=0), sd, out=np.zeros_like(x), where=sd > 0))
    return float((rms > 2.0 * np.median(rms)).mean()), disturb


def moving(tau, csi, agc, fft) -> bool:
    move, disturb = values(tau, csi, agc, fft)
    return bool(np.isfinite(move) and np.isfinite(disturb) and (move >= MOVE_MAX or disturb >= DISTURB_MAX))
