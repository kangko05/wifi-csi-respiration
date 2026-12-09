"""Open the misses: per long hold, what each branch said at each update; per false no-breath update, the same.

    H4_OUT=... H4_PT=... python -B open_case.py <scheme> <kind> <tau> <W> [tag]
"""
import collections
import sys

import numpy as np

import data
import v3judge as judge
import v3lib

scheme, kind, tau, W = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
tag = sys.argv[5] if len(sys.argv) > 5 else ""
import os
us = data.load_units(new=os.environ.get("V3_NEW", "1") == "1")
T, folds, links = data.tick_table(us)
z = np.load(judge.OUT / f"pred_{scheme}_{kind}{tag}.npz")
P = z["P"]
if tau == "nested":  # show p against the fold's own tau: p - tau + 0.5, so 0.5 is the line everywhere
    fold_tau = {(float(w), g): float(t) for w, g, t in z["taus"]}
    P = P - np.array([fold_tau[(W, folds[g])] for g in T["fold"]]) + 0.5
    tau = 0.5
tau = float(tau)
sel = T["W"] == W
F = v3lib.FEATURES
col = {n: F.index(n) for n in ("f_min", "so_top", "tail10_top", "end2_top", "lock_top", "pat_end")}


def best(ui, tick):
    """per branch: (max p, its f, so_top, tail10_top, lock_top) over links"""
    out = []
    for b in range(3):
        r = np.flatnonzero(sel & (T["unit"] == ui) & (T["tick"] == tick) & (T["branch"] == b))
        if not len(r):
            out.append(None)
            continue
        j = r[np.argmax(P[r])]
        out.append((P[j], T["X"][j, col["f_min"]], T["X"][j, col["so_top"]], T["X"][j, col["tail10_top"]], T["X"][j, col["lock_top"]]))
    return out


blocker = collections.Counter()
print(f"## 15초 이상 참기, W {int(W)} s, tau {tau}: 갱신마다 갈래별 최고 점수 후보 (p / 분당 / 솟음 log10 / 끝 10초 크기 비 log10). 대문자 = 숨 후보 있음")
for ui, u in enumerate(us):
    for h, (a, b, note) in enumerate(u.holds):
        if b - a < 15 or "제외" in note:
            continue
        ticks = np.flatnonzero((u.t > a) & (u.t <= b + 20))
        rows, caught, block = [], False, set()
        for i in ticks:
            bs = best(ui, i)
            any_b = [x is not None and x[0] >= tau for x in bs]
            ok = not any(any_b) and not u.marked[i] and any(x is not None for x in bs)
            caught |= ok
            if u.t[i] <= b and u.t[i] >= a + 8:
                block |= {k for k in range(3) if any_b[k]}
            rows.append(f"    t-a {u.t[i] - a:5.1f} {'표시' if u.marked[i] else '무호흡' if ok else '호흡  '} " + " | ".join(
                "-" if x is None else f"{'AMP CIR PHA'.split()[k] if any_b[k] else 'amp cir pha'.split()[k]} {x[0]:.2f} {x[1]:4.1f}/분 so {x[2]:+.1f} tail {x[3]:+.1f} lock {x[4]:.2f}" for k, x in enumerate(bs)))
        print(f"{u.group} {u.uid[:28]} 참기 {h} {b - a:.0f}초 {'잡음' if caught else '놓침'} {note}")
        if not caught:
            blocker[tuple(sorted(block))] += 1
            print("\n".join(rows))
print("놓친 참기에서 a+8 ~ b 갱신에 숨 후보를 낸 갈래(0 진폭, 1 CIR, 2 위상):", dict(blocker))

print(f"\n## 숨 창(표시 없음)인데 숨 후보가 없는 갱신: 단위별 수와 예 3개")
hb, judged = judge.has_breath(us, T, P, tau, W)
for ui, u in enumerate(us):
    m = u.clean & ~u.marked & judged[ui] & ~hb[ui].any(axis=0)
    if m.sum() == 0:
        continue
    print(f"{u.group} {u.uid[:28]} {int(m.sum())}/{int((u.clean & ~u.marked).sum())}")
    for i in np.flatnonzero(m)[:3]:
        bs = best(ui, i)
        print(f"    t {u.t[i] - u.t[0]:6.0f} " + " | ".join("-" if x is None else f"{'amp cir pha'.split()[k]} {x[0]:.2f} {x[1]:4.1f}/분 so {x[2]:+.1f} tail {x[3]:+.1f} lock {x[4]:.2f}" for k, x in enumerate(bs)))
