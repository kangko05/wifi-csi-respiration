"""v3 core (2026-12-09): one window of one input branch -> periodic candidates -> values per candidate.

Shapes
  window     tau (N,) seconds since the window's first packet (board clock), x (N, C) real channels of ONE branch
  candidate  a frequency in 6..30 /min; every window gives up to K_MAX of them, no strength threshold
  row        FEATURES values for one candidate, all without units (ratios, shares, counts), no channel index kept

Candidates: Hann-weighted spectrum per channel, summed over channels only to pick the frequency. Sequential fit: take
the highest local peak, refine its frequency, fit a sine + cosine per channel (weights = the Hann weights), subtract,
repeat. A later candidate must be at least SEP = 2 / L Hz (the Hann main lobe half width) from every earlier one, so
one line cannot split into neighbours. The only stop besides K_MAX is FLOOR: a residual peak 60 dB under the window's
first peak (numerical residue of a clean line; counted in real data by ticks.py, column n_floor).

Values are read on the packets as they are: no smoothing, no band pass, no resampling, no channel combining. Per-cycle
values come from projecting each cycle (counted back from the window end) on the candidate's sine and cosine.
"""
import numpy as np

BAND = (6.0, 30.0)  # /min
STEP = 0.25  # /min
FREQ = np.arange(BAND[0] - STEP, BAND[1] + STEP + 1e-9, STEP) / 60.0  # Hz, one cell beyond each end
K_MAX = 5
FLOOR = 1e-6
RING = np.r_[-8:-2, 3:9]  # cells of 1/L: where the local noise is read
NEAR = np.array([-0.5, 0.0, 0.5])  # cells around 2f, 3f, f/2
GRID_HZ = 100.0
LOG_CLIP = 6.0

BRANCHES = ("amp", "cir", "phase")
FEATURES = ("f_min", "rank", "share",
            "so_med", "so_top", "so_sum",
            "h2_med", "h2_top", "h3_top", "sub_med", "sub_top",
            "rep_med", "rep_top",
            "cv_med", "cv_top", "lock_med", "lock_top", "jit_med", "jit_top",
            "end1_med", "end1_top", "end2_med", "end2_top", "tail6_med", "tail6_top", "tail10_med", "tail10_top",
            "duty_top", "run_top", "pat_half", "pat_end",
            "h2lock_med", "h2lock_top", "asym_s", "asym_c", "rise_top",
            "depth_med", "depth_top",
            "part", "frac", "coh",
            "cend20_med", "cend20_top", "cend30_med", "cend30_top", "lock20_top")
FAMILY = {"주기(빠르기)": ("f_min",),
          "세기(그 자리 잡음 대비)": ("rank", "share", "so_med", "so_top", "so_sum"),
          "되풀이": ("rep_med", "rep_top", "lock_med", "lock_top"),
          "모양": ("h2_med", "h2_top", "h3_top", "sub_med", "sub_top", "h2lock_med", "h2lock_top", "asym_s", "asym_c", "rise_top"),
          "숨마다 흔들림": ("cv_med", "cv_top", "jit_med", "jit_top"),
          "움직이는 폭": ("depth_med", "depth_top"),
          "칸별 분포": ("part", "frac", "coh"),
          "연속성(창 끝까지)": ("end1_med", "end1_top", "end2_med", "end2_top", "tail6_med", "tail6_top", "tail10_med", "tail10_top",
                          "duty_top", "run_top", "pat_half", "pat_end", "cend20_med", "cend20_top", "cend30_med", "cend30_top", "lock20_top")}


def log10c(v):
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.clip(np.log10(v), -LOG_CLIP, LOG_CLIP)


class Window:
    def __init__(self, tau, x):
        self.tau, self.L = tau, float(tau[-1])
        w = 0.5 - 0.5 * np.cos(2 * np.pi * tau / self.L)
        self.w = w / w.sum()
        self.xc = x - self.w @ x
        self.wx = self.xc * self.w[:, None]
        self.sep = 2.0 / self.L

    def comp(self, hz, wx=None):
        """Hann-weighted complex amplitude of a sinusoid at each hz, per channel. -> (F, C)"""
        if hz is FREQ:
            if not hasattr(self, "_grid"):
                a = 2 * np.pi * np.outer(FREQ, self.tau)
                self._grid = np.cos(a), np.sin(a)
            c, s = self._grid
        else:
            a = 2 * np.pi * np.outer(np.atleast_1d(hz), self.tau)
            c, s = np.cos(a), np.sin(a)
        wx = self.wx if wx is None else wx
        return 2 * (c @ wx - 1j * (s @ wx))

    def power(self, hz):
        return 0.5 * np.abs(self.comp(hz)) ** 2


def candidates(win):
    """-> (freqs Hz in pick order, summed power at each when picked, number of picks stopped by FLOOR (0 or 1))"""
    spec = win.comp(FREQ)
    resid = win.xc.copy()
    found, powers, first, floored = [], [], None, 0
    i = np.arange(1, len(FREQ) - 1)
    for _ in range(K_MAX):
        g = (np.abs(spec) ** 2).sum(axis=1)
        peak = i[(g[i] >= g[i - 1]) & (g[i] > g[i + 1])]
        peak = [j for j in peak if all(abs(FREQ[j] - f) >= win.sep for f in found)]
        if not peak:
            break
        j = max(peak, key=lambda j: g[j])
        if first is not None and g[j] < FLOOR * first:
            floored = 1
            break
        wr = resid * win.w[:, None]
        f = _refine(win, wr, FREQ[j])
        ang = 2 * np.pi * f * win.tau
        d = np.stack([np.cos(ang), np.sin(ang)], axis=1)
        dw = d * win.w[:, None]
        coef = np.linalg.solve(dw.T @ d, dw.T @ resid)
        resid = resid - d @ coef
        spec = spec - win.comp(FREQ, dw) @ coef
        found.append(f), powers.append(0.5 * g[j])
        if first is None:
            first = g[j]
    return np.array(found), np.array(powers), floored


def _refine(win, wr, f0):
    """Golden-section maximum of the summed residual power within one grid step of f0, kept inside BAND."""
    lo, hi = max(f0 - STEP / 60, BAND[0] / 60), min(f0 + STEP / 60, BAND[1] / 60)

    def val(f):
        ang = 2 * np.pi * f * win.tau
        c, s = np.cos(ang) @ wr, np.sin(ang) @ wr
        return float((c * c + s * s).sum())

    r = 0.6180339887
    a, b = hi - r * (hi - lo), lo + r * (hi - lo)
    va, vb = val(a), val(b)
    for _ in range(12):
        if va < vb:
            lo, a, va = a, b, vb
            b = lo + r * (hi - lo)
            vb = val(b)
        else:
            hi, b, vb = b, a, va
            a = hi - r * (hi - lo)
            va = val(a)
    return 0.5 * (lo + hi)


def nearest_grid(tau, x):
    grid = np.arange(int(np.floor(tau[-1] * GRID_HZ)) + 1) / GRID_HZ
    r = np.clip(np.searchsorted(tau, grid), 1, len(tau) - 1)
    return x[np.where(grid - tau[r - 1] <= tau[r] - grid, r - 1, r)]


def lag_corr(z, e, lag):
    lo = int(np.floor(lag))
    if lo + 1 >= len(z) - 2:
        return np.full(z.shape[1], np.nan)
    a = np.einsum("ij,ij->j", z[lo:], z[:len(z) - lo]) / e
    b = np.einsum("ij,ij->j", z[lo + 1:], z[:len(z) - lo - 1]) / e
    return a + (lag - lo) * (b - a)


def cycles(win, f):
    """Per-cycle complex amplitude at f and 2f, cycles counted back from the window end. -> (c1 (n, C), c2 (n, C)) or None"""
    period = 1.0 / f
    n = int(np.floor(win.L / period))
    if n < 2:
        return None
    idx = np.searchsorted(win.tau, win.L - period * np.arange(n, 0, -1))
    if (np.diff(np.r_[idx, len(win.tau)]) <= 0).any():
        return None
    cnt = np.diff(np.r_[idx, len(win.tau)])[:, None]
    out = []
    for m in (1, 2):
        ang = 2 * np.pi * m * f * win.tau
        re = np.add.reduceat(win.xc * np.cos(ang)[:, None], idx, axis=0)
        im = np.add.reduceat(win.xc * -np.sin(ang)[:, None], idx, axis=0)
        out.append(2 * (re + 1j * im) / cnt)
    return out


def tail_ratio(win, f, last_s):
    """Amplitude of the sine + cosine + constant fit over the last last_s seconds / over the part before. -> (C,)"""
    cut = np.searchsorted(win.tau, win.L - last_s)
    if cut < 8 or len(win.tau) - cut < 8:
        return np.full(win.xc.shape[1], np.nan)
    ang = 2 * np.pi * f * win.tau
    d = np.stack([np.cos(ang), np.sin(ang), np.ones_like(ang)], axis=1)
    amp = []
    for s in (slice(cut, None), slice(0, cut)):
        coef = np.linalg.lstsq(d[s], win.xc[s], rcond=None)[0]
        amp.append(np.hypot(coef[0], coef[1]))
    with np.errstate(divide="ignore", invalid="ignore"):
        return amp[0] / amp[1]


def features(win, freqs, powers, level):
    """One row of FEATURES per candidate. level (C,): what one unit of the channel is measured against (움직이는 폭)."""
    n_ch = win.xc.shape[1]
    top_n = max(2, n_ch // 4)
    cell = 1.0 / win.L
    y = nearest_grid(win.tau, win.xc)
    z = y - y.mean(axis=0)
    e = np.where((z * z).sum(axis=0) > 0, (z * z).sum(axis=0), np.nan)
    band = (0.5 * np.abs(win.comp(FREQ)[1:-1]) ** 2).sum()
    rows = []
    for k, f in enumerate(freqs):
        ring = f + RING * cell
        ring = ring[ring > cell]
        hz = np.r_[f, ring, 2 * f + NEAR * cell, 3 * f + NEAR * cell, f / 2 + NEAR * cell]
        c = win.comp(hz)
        p = 0.5 * np.abs(c) ** 2
        p0, pr = p[0], p[1:1 + len(ring)]
        q = 1 + len(ring)
        with np.errstate(divide="ignore", invalid="ignore"):
            so = p0 / np.median(pr, axis=0)
            h2, h3, sub = p[q:q + 3].max(axis=0) / p0, p[q + 3:q + 6].max(axis=0) / p0, p[q + 6:q + 9].max(axis=0) / p0
            so_sum = p0.sum() / np.median(pr.sum(axis=1))
            depth = np.sqrt(2 * p0) / level
        order = np.argsort(-np.nan_to_num(so, nan=-1.0))
        top = order[:top_n]

        def mt(v, log=False):
            v = np.asarray(v, float)
            fin = v[np.isfinite(v)]
            m, t = (np.median(fin) if len(fin) else np.nan), (np.nanmean(v[top]) if np.isfinite(v[top]).any() else np.nan)
            return (float(log10c(m)), float(log10c(t))) if log else (float(m), float(t))

        period = 1.0 / f
        rep = lag_corr(z, e, period * GRID_HZ) - lag_corr(z, e, 0.5 * period * GRID_HZ)
        cyc = cycles(win, f)
        nan2 = (np.nan, np.nan)
        if cyc is None:
            cv = lock = jit = end1 = end2 = h2lock = nan2
            duty_top = run_top = pat_half = pat_end = asym_s = asym_c = lock20 = np.nan
            cend20 = cend30 = nan2
        else:
            c1, c2 = cyc
            a = np.abs(c1)
            n = len(a)
            with np.errstate(divide="ignore", invalid="ignore"):
                cv = mt(a.std(axis=0) / a.mean(axis=0))
                lock = mt(np.abs(c1.sum(axis=0)) / a.sum(axis=0))
                step = c1[1:] * np.conj(c1[:-1])
                jit = mt(1 - np.abs((step / np.abs(step)).mean(axis=0)))
                end1 = mt(a[-1] / np.median(a[:-1], axis=0), log=True)
                end2 = mt(a[-2:].mean(axis=0) / np.median(a[:-2], axis=0), log=True) if n >= 4 else end1
                on = a >= 0.5 * np.median(a, axis=0)
                duty_top = float(on[:, top].mean())
                run = np.where(on[::-1].all(axis=0), n, np.argmin(on[::-1], axis=0))
                run_top = float(run[top].mean() / n)
                half = n // 2
                pat_half = _kept(c1[:half].mean(axis=0), c1[half:].mean(axis=0))
                pat_end = _kept(c1[-2:].mean(axis=0), c1[:-2].mean(axis=0)) if n >= 4 else _kept(c1[-1], c1[:-1].mean(axis=0))
                lockv = c2 * np.conj(c1) ** 2
                unit = lockv / np.abs(lockv)
                wsum = np.abs(c2).sum(axis=0)
                h2lock = mt(np.abs((np.abs(c2) * unit).sum(axis=0)) / wsum)
                # the last 20 s / 30 s against the part before: amplitude of the cycles added with their phases
                cend20 = cend30 = nan2
                lock20 = np.nan
                for last_s in (20.0, 30.0):
                    m = int(round(last_s / period))
                    if 2 <= m <= n - 2:
                        ratio = (np.abs(c1[-m:].sum(axis=0)) / m) / (np.abs(c1[:-m].sum(axis=0)) / (n - m))
                        if last_s == 20.0:
                            cend20 = mt(ratio, log=True)
                            lock20 = float((np.abs(c1[-m:].sum(axis=0)) / a[-m:].sum(axis=0))[top].mean())
                        else:
                            cend30 = mt(ratio, log=True)
                psi = np.angle(lockv.sum(axis=0))
                asym_s, asym_c = float(np.abs(np.sin(psi[top])).mean()), float(np.abs(np.cos(psi[top])).mean())
        theta = np.linspace(0, 2 * np.pi, 32, endpoint=False)[:, None]
        wave = sum((c[i][top][None, :] * np.exp(1j * m * theta)).real for m, i in ((1, 0), (2, q + 1), (3, q + 4)))
        rise_top = float(np.abs((np.diff(np.r_[wave, wave[:1]], axis=0) > 0).mean(axis=0) - 0.5).mean())
        t6, t10 = mt(tail_ratio(win, f, 6.0), log=True), mt(tail_ratio(win, f, 10.0), log=True)
        sof = so[np.isfinite(so)]
        part = float(sof.sum() ** 2 / (len(sof) * (sof ** 2).sum())) if len(sof) and (sof ** 2).sum() > 0 else np.nan
        frac = float((p0 > pr.max(axis=0)).mean())
        den = (np.abs(c[0]) ** 2).sum()
        coh = float(np.abs((c[0] ** 2).sum()) / den) if den > 0 else np.nan
        rows.append((f * 60, k, float(p0.sum() / band) if band > 0 else np.nan,
                     *mt(so, log=True), float(log10c(so_sum)),
                     *mt(h2, log=True), mt(h3, log=True)[1], *mt(sub, log=True),
                     *mt(rep), *cv, *lock, *jit, *end1, *end2, *t6, *t10,
                     duty_top, run_top, pat_half, pat_end, *h2lock, asym_s, asym_c, rise_top,
                     *mt(depth, log=True), part, frac, coh, *cend20, *cend30, lock20))
    return np.array(rows, dtype=np.float32).reshape(len(rows), len(FEATURES))


def _kept(va, vb):
    na, nb = np.linalg.norm(va), np.linalg.norm(vb)
    return float(abs(np.vdot(va, vb)) / (na * nb)) if na > 0 and nb > 0 else np.nan
