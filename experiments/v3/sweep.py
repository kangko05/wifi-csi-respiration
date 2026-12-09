"""Fixed-tau sweep of the fused verdict (sensitivity only; the reported tau is the nested one).

    python -B sweep.py <scheme> <kind> <tag> [W]
"""
import collections
import os
import sys

import numpy as np

import data
import v3judge as J

scheme, kind, tag = sys.argv[1:4]
W = float(sys.argv[4]) if len(sys.argv) > 4 else 60.0
us = data.load_units(new=os.environ.get("V3_NEW", "1") == "1")
T, folds, links = data.tick_table(us)
z = np.load(J.OUT / f"pred_{scheme}_{kind}{tag}.npz")
print(f"W {int(W)} {kind}{tag}: tau | 39단위 B, FA, 참기 15~24 / 25+ | 새 10단위 B, FA | 미달 묶음(숨 창 30개 이상)")
for tau in ["nested", 0.5, 0.6, 0.7, 0.8, 0.9]:
    P, t = (z["call"].astype(float), 0.5) if tau == "nested" else (z["P"], tau)
    hb, judged = J.has_breath(us, T, P, t, W)
    acc = J.tally(us, hb, judged, (0, 1, 2))
    fail = [f"{g} {100 * c['clean_b'] / c['clean']:.0f}%/{c['clean_a']}/{c['clean_all']}" for g, c in acc.items() if g not in (J.TOTAL, J.TOTAL_NEW) and J.passed(c) == "미달"]
    a, b = acc[J.TOTAL], acc[J.TOTAL_NEW]
    print(f"{str(tau):<7}| {100 * a['clean_b'] / a['clean']:.1f}% {a['clean_a']}/{a['clean_all']} {a['s15-24']}/{a['n15-24']} {a['s>=25']}/{a['n>=25']} | "
          + (f"{100 * b['clean_b'] / b['clean']:.1f}% {b['clean_a']}/{b['clean_all']}" if b['clean'] else "-") + " | " + "; ".join(fail))
