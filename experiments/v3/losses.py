"""What is left: per missed hold (>= 15 s), which candidates were called breath at the updates a + 8 .. b, split into the
ended breath's own line (at the pair's breath frequency) and other candidates, per branch.

    python -B losses.py <scheme> <kind> <tag> <tau|nested> [W]
"""
import collections
import os
import sys

import numpy as np

import data
import v3judge as J
import v3lib

scheme, kind, tag, tau = sys.argv[1:5]
W = float(sys.argv[5]) if len(sys.argv) > 5 else 60.0
us = data.load_units(new=os.environ.get("V3_NEW", "1") == "1")
T, folds, links = data.tick_table(us)
z = np.load(J.OUT / f"pred_{scheme}_{kind}{tag}.npz")
call = z["call"] if tau == "nested" else z["P"] >= float(tau)
dkind = z["dkind"]
hb, judged = J.has_breath(us, T, call.astype(float), 0.5, W)
sel = (T["W"] == W) & call
by_group = collections.defaultdict(collections.Counter)
print(f"W {int(W)} {kind}{tag} tau {tau}: 놓친 참기마다, a+8 ~ b 갱신 가운데 숨 후보가 가장 적었던 갱신에서 숨으로 불린 후보")
for ui, u in enumerate(us):
    for h, (a, b, note) in enumerate(u.holds):
        if b - a < 15 or "제외" in note or not ((u.t <= a) & u.full).any():
            continue
        win = np.flatnonzero((u.t > a) & (u.t <= b + 20))
        caught = any(judged[ui][i] and not u.marked[i] and not hb[ui][:, i].any() for i in win)
        g = by_group[u.group]
        g["참기"] += 1
        g["잡음"] += caught
        if caught:
            continue
        inside = [i for i in np.flatnonzero((u.t >= a + 8) & (u.t <= b)) if not u.marked[i]]
        if not inside:
            g["a+8~b 갱신이 모두 창 검사 표시"] += 1
            print(f"  {u.group} {u.uid[:24]} 참기 {h} {b - a:.0f}초: a+8~b 갱신이 모두 창 검사 표시(움직임·창 불량)")
            continue
        best = None
        for i in inside:
            r = np.flatnonzero(sel & (T["unit"] == ui) & (T["tick"] == i))
            if best is None or len(r) < len(best[1]):
                best = (i, r)
        i, r = best
        ended = {v3lib.BRANCHES[x] for x in T["branch"][r[dkind[r] == 4]]}
        other = {v3lib.BRANCHES[x] for x in T["branch"][r[dkind[r] != 4]]}
        key = ("끝난 숨 줄" if ended else "") + ("+" if ended and other else "") + ("다른 후보" if other else "")
        g[key] += 1
        detail = ", ".join(f"{v3lib.BRANCHES[T['branch'][q]]}@{links[T['link'][q]]} {T['X'][q, 0]:.1f}/분{'(끝난 숨 줄)' if dkind[q] == 4 else ''}" for q in r)
        print(f"  {u.group} {u.uid[:24]} 참기 {h} {b - a:.0f}초 t-a {u.t[i] - a:.0f}: {detail}")
print("\n묶음별: 참기 수, 잡은 수, 놓친 것의 내역")
for g, c in by_group.items():
    print(f"  {g}: {dict(c)}")
