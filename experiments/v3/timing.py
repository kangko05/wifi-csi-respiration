"""One update's computing time per input branch, one process on an otherwise idle machine (benchmark, not a result).

    H4_OUT=... H4_PT=... python -B timing.py [unit] [link] [n]   -> median / p90 ms per branch for W = 20 s and 60 s
"""
import sys
import time

import cands
import numpy as np

import base
import ticks as tk
import units
import v3lib

uid = sys.argv[1] if len(sys.argv) > 1 else "20261019_144829_meeting"
link = sys.argv[2] if len(sys.argv) > 2 else "r1n2"
n = int(sys.argv[3]) if len(sys.argv) > 3 else 60
t = base.load(uid)["time"]
t = t[20:20 + n]
pk = cands.packets(units.batches(uid, link, t[0] - 61, t[-1] + 2), t[0] - 61, t[-1] + 2)
for W in tk.WINDOWS:
    ms = {k: [] for k in ("갈래 변환(셋 합)",) + v3lib.BRANCHES}
    for x in t:
        sel = tk.cut(pk, x - W, x)
        if not tk.usable(sel, W):
            continue
        tau = sel["board"] - sel["board"][0]
        t0 = time.perf_counter()
        chans = cands.branches(sel)
        ms["갈래 변환(셋 합)"].append((time.perf_counter() - t0) * 1e3)
        for name in v3lib.BRANCHES:
            t0 = time.perf_counter()
            w = v3lib.Window(tau, chans[name])
            f, p, _ = v3lib.candidates(w)
            v3lib.features(w, f, p, tk.level_of(name, chans[name]))
            ms[name].append((time.perf_counter() - t0) * 1e3)
    total = np.sum([np.median(v) for v in ms.values()])
    print(f"W {int(W)} s, {len(ms['amp'])} updates, packets/window {len(sel['host'])}: " + ", ".join(f"{k} {np.median(v):.0f} ms (p90 {np.quantile(v, 0.9):.0f})" for k, v in ms.items()) + f" | 합 {total:.0f} ms")
