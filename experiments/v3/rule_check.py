"""Score verdict rules on the 49 existing units from the held-out candidate scores (each place group scored by models fit without it)."""
import collections
import sys

import cands  # first
import numpy as np

import data
import v3judge as J

TAG = "clip-ended-prev-ms-peer-hard-all-t2"


def run(combo, tau, rate_max, wait, us, T, P):
    Pm = np.where(T["X"][:, 0] <= rate_max, P, 0.0)
    hb, judged = J.has_breath(us, T, Pm, tau, 60.0)
    acc = collections.defaultdict(collections.Counter)
    for ui, u in enumerate(us):
        raw = J.shown_of(u, hb[ui][list(combo)].any(axis=0), judged[ui])
        shown = raw.copy()
        if wait > 1:
            ap = raw == "무호흡"
            ok = ap.copy()
            for k in range(1, wait):
                ok[k:] &= ap[:-k]
                ok[:k] = False
            shown[ap & ~ok] = "호흡"
        J.add(acc, u, dict(time=u.t, shown=shown, why=u.base["why"]))
    return acc


if __name__ == "__main__":
    us = data.load_units(new=True)
    T, groups, links = data.tick_table(us)
    P = np.load(J.OUT / f"pred_rel_lin{TAG}.npz")["P"]
    assert len(P) == len(T["W"])
    base = J.base_tally(us)
    rules = [("CIR, 24 이하, 2번 연속 (지금 화면)", (1,), 0.6, 24.0, 2), ("CIR, 24 이하, 바로", (1,), 0.6, 24.0, 1), ("CIR, 30 이하, 2번 연속", (1,), 0.6, 30.0, 2),
             ("CIR, 24 이하, 3번 연속", (1,), 0.6, 24.0, 3), ("진폭+CIR, 24 이하, 2번 연속", (0, 1), 0.6, 24.0, 2)]
    res = {n: run(c, tau, rm, w, us, T, P) for n, c, tau, rm, w in rules}
    names = [g for g in list(dict.fromkeys(u.group for u in us if not u.new)) + [J.TOTAL] + list(dict.fromkeys(u.group for u in us if u.new)) + [J.TOTAL_NEW]]
    for g in names:
        if base[g]["clean_all"] == 0:
            continue
        print(g)
        print(f"    {'지금 판정기':<32} {J.cell(base[g])} | {J.passed(base[g])}")
        for n in res:
            print(f"    {n:<32} {J.cell(res[n][g])} | {J.passed(res[n][g])}")
