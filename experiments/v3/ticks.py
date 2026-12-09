"""v3 extraction: every 5 s update of every people unit, per link, per window length, per input branch -> candidates
and their values (v3lib). Also the breath -> hold pairs used for the candidate truth (step A).

Update times are the present judge's own (base.py output), so the two are scored on the same updates. A window is the
packets whose host time is in (t - W, t]; only those packets are used (branch processing included), nothing later.
A window is not used when it spans a reboot, covers < 0.9 W, has a gap > 1 s or fewer than 25 packets per second.

Pair (hold >= 15 s, [a, b], L = b - a - 3): hold segment [a + 3, b], pre segment [a - 3 - L, a - 3]; dropped when the
pre segment overlaps another hold or starts before the unit. Branch processing runs once over the pair span so the two
segments share one scale. For each pre candidate at f, with p = Hann-weighted power per channel:
  ratio_sum  sum_ch p_hold / sum_ch p_pre                                   (the 12-09 morning way)
  ratio_top  median over the candidate's carrier channels of p_hold / p_pre  (carriers = top quarter by stand-out)
  rel        ratio_top / the same median ratio at the other grid frequencies (>= SEP away), their median

    H4_OUT=... H4_PT=... python -B ticks.py all | <unit id> <link>   -> $H4_OUT/v3/ticks/<unit>.<link>.npz
"""
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cands  # first: paths, thread env, readers of the earlier step
import numpy as np

import base
import units
import v3lib

OUT = Path(os.environ["H4_OUT"]) / "v3" / os.environ.get("V3_TICKS", "ticks")
WINDOWS = (20.0, 60.0)
MIN_HOLD_S, SETTLE_S = 15.0, 3.0
META = ("tick", "t", "W", "branch", "k", "power")
WIN = ("tick", "t", "W", "ok", "n", "ms_amp", "ms_cir", "ms_phase", "n_floor")
PMETA = ("hold", "hold_s", "a", "seg", "branch", "k", "f_min", "power", "ratio_sum", "ratio_top", "rel")


def level_of(branch, x):
    if branch == "amp":
        return x.mean(axis=0)
    if branch == "cir":
        half = x.shape[1] // 2
        return np.tile(np.sqrt((x[:, :half] ** 2 + x[:, half:] ** 2).mean(axis=0)), 2)
    return np.ones(x.shape[1])


def usable(sel, seconds):
    n = len(sel["host"])
    if n < 25 * seconds or len(np.unique(sel["boot"])) > 1:
        return False
    d = np.diff(sel["board"])
    return bool((d > 0).all() and d.max() <= 1.0 and sel["board"][-1] - sel["board"][0] >= 0.9 * seconds)


def cut(pk, lo, hi):
    m = (pk["host"] > lo) & (pk["host"] <= hi)
    return {k: v[m] for k, v in pk.items()}


def jobs():
    return [(uid, link) for uid, _, links, _, _ in units.specs() for link in links]


def run(job):
    uid, link = job
    OUT.mkdir(parents=True, exist_ok=True)
    done = OUT / f"{uid}.{link}.npz"
    if done.exists():
        return uid, link, "skip"
    _, group, links, holds, spans = next(u for u in units.specs() if u[0] == uid)
    ticks = base.load(uid)["time"]
    todo = cands.pairs(holds, spans[0][0] if spans[0] else -np.inf)
    lo = min([ticks[0] - 61] + [p[3] - 2 for p in todo])
    pk = cands.packets(units.batches(uid, link, lo, ticks[-1] + 2), lo, ticks[-1] + 2)
    meta, rows, win = [], [], []
    for i, t in enumerate(ticks):
        for W in WINDOWS:
            sel = cut(pk, t - W, t)
            ok = usable(sel, W)
            ms, floored = dict.fromkeys(v3lib.BRANCHES, np.nan), 0
            if ok:
                tau = sel["board"] - sel["board"][0]
                t0 = time.perf_counter()
                chans = cands.branches(sel)
                shared = (time.perf_counter() - t0) * 1e3 / 3
                for b, name in enumerate(v3lib.BRANCHES):
                    t0 = time.perf_counter()
                    w = v3lib.Window(tau, chans[name])
                    f, p, fl = v3lib.candidates(w)
                    x = v3lib.features(w, f, p, level_of(name, chans[name]))
                    ms[name] = (time.perf_counter() - t0) * 1e3 + shared
                    floored += fl
                    rows.append(x)
                    meta.extend((i, t, W, b, k, p[k]) for k in range(len(f)))
            win.append((i, t, W, int(ok), len(sel["host"]), ms["amp"], ms["cir"], ms["phase"], floored))
    pmeta, prows, plog = [], [], []
    for h, a, b, plo, phi, why in todo:
        sel = cut(pk, plo, b) if not why else None
        if not why and not (usable(cut(pk, plo, phi), phi - plo) and usable(cut(pk, a + SETTLE_S, b), b - a - SETTLE_S)):
            why = "구간 패킷 불량(재부팅, 끊김, 부족)"
        plog.append((uid, group, link, h, round(b - a, 2), int(not why), why))
        if why:
            continue
        chans = cands.branches(sel)
        seg_mask = {0: sel["host"] <= phi, 1: sel["host"] > a + SETTLE_S}
        for bi, name in enumerate(v3lib.BRANCHES):
            x = chans[name]
            ws = {}
            for s, m in seg_mask.items():
                tau = sel["board"][m] - sel["board"][m][0]
                ws[s] = v3lib.Window(tau, x[m])
            grid = {s: w.power(v3lib.FREQ[1:-1]) for s, w in ws.items()}
            for s, w in ws.items():
                f, p, _ = v3lib.candidates(w)
                feats = v3lib.features(w, f, p, level_of(name, x[seg_mask[s]]))
                for k in range(len(f)):
                    r_sum = r_top = rel = np.nan
                    if s == 0:
                        cell = 1.0 / w.L
                        ring = f[k] + v3lib.RING * cell
                        pp = w.power(np.r_[f[k], ring[ring > cell]])
                        ph = ws[1].power(f[k])[0]
                        with np.errstate(divide="ignore", invalid="ignore"):
                            so = pp[0] / np.median(pp[1:], axis=0)
                            top = np.argsort(-np.nan_to_num(so, nan=-1.0))[:max(2, x.shape[1] // 4)]
                            r_sum = ph.sum() / pp[0].sum()
                            r_top = float(np.median(ph[top] / pp[0][top]))
                            far = np.abs(v3lib.FREQ[1:-1] - f[k]) >= w.sep
                            bg = np.median(grid[1][far][:, top] / grid[0][far][:, top], axis=1)
                            rel = r_top / float(np.median(bg)) if far.any() else np.nan
                    pmeta.append((h, b - a, a, s, bi, k, f[k] * 60, p[k], r_sum, r_top, rel))
                prows.append(feats)
    nf = len(v3lib.FEATURES)
    tmp = done.with_suffix(".part.npz")
    np.savez(tmp, meta=np.array(meta, float).reshape(-1, len(META)), X=np.concatenate(rows) if rows else np.empty((0, nf), np.float32),
             win=np.array(win, float).reshape(-1, len(WIN)), pmeta=np.array(pmeta, float).reshape(-1, len(PMETA)),
             pX=np.concatenate(prows) if prows else np.empty((0, nf), np.float32), plog=np.array(plog, dtype=str).reshape(-1, 7))
    tmp.rename(done)
    w = np.array(win, float).reshape(-1, len(WIN))
    return uid, link, f"ticks {len(ticks)} windows ok {int(w[:, 3].sum())}/{len(w)} cands {len(meta)} pairs {sum(int(p[5]) for p in plog)}/{len(plog)}"


if __name__ == "__main__":
    if sys.argv[1] == "all":
        todo = sorted(jobs(), key=lambda j: -len(base.load(j[0])["time"]))
        with ProcessPoolExecutor(int(os.environ.get("V3_PROCS", "8"))) as pool:
            for r in pool.map(run, todo):
                print(*r, flush=True)
    else:
        print(*run((sys.argv[1], sys.argv[2])), flush=True)
