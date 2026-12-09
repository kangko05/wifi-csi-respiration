"""Per-feature AUC on the update rows (direct truth): breath before a hold against (a) the other candidates inside holds
(noise), (b) the candidate at the ended breath's frequency inside holds. Pooled / desk / night groups.

    python -B feat_auc.py [W]
"""
import os
import sys

import numpy as np

import data
import v3judge as J
import v3lib

W = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0
us = data.load_units(new=False)
T, folds, links = data.tick_table(us)
lab, kind = J.direct_truth(us, T, links, "rel")
desk, night = folds.index("10-10·11 책상"), folds.index("10-19 밤  누움")
print(f"W {int(W)}: 칸 = 전체 / 책상 / 10-19 밤. 왼쪽 = 숨 대 참는 구간의 다른 후보(잡음), 오른쪽 = 숨 대 끝난 숨 자리")
print("특징".ljust(12) + "".join(f"{b + ' 잡음':<22}{b + ' 끝난 숨':<22}" for b in v3lib.BRANCHES))
for j, name in enumerate(v3lib.FEATURES):
    cells = []
    for b in range(3):
        base = (T["W"] == W) & (T["branch"] == b)
        for neg in (2, 4):
            vals = []
            for g in (None, desk, night):
                m = base & np.isin(kind, (1, neg)) & (True if g is None else T["fold"] == g) & np.isfinite(T["X"][:, j])
                vals.append(J.auc(T["X"][m, j], (kind[m] == 1).astype(int)))
            cells.append("/".join(f"{v:.2f}" for v in vals))
    print(name.ljust(12) + "".join(c.ljust(22) for c in cells))
for b in range(3):
    base = (T["W"] == W) & (T["branch"] == b)
    print(v3lib.BRANCHES[b], {k: int((base & (kind == k)).sum()) for k in (1, 2, 3, 4)}, "night", {k: int((base & (kind == k) & (T["fold"] == night)).sum()) for k in (1, 2, 4)})
