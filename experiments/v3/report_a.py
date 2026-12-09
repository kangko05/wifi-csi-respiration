"""Step A tables from the pairs: per truth scheme (sum = channel sum as 12-09 morning, top = per carrier channel,
rel = against the other frequencies of the same pair), how many breath candidates a pre segment gets, which branches
see a breath per pair, how the schemes agree, and feature x branch AUC per place group.

    H4_OUT=... H4_PT=... python -B report_a.py  -> $H4_OUT/v3/a_counts.tsv, a_cross.tsv, a_auc.tsv; prints
"""
import collections
import os
from pathlib import Path

import numpy as np
from scipy.stats import rankdata

import data
import v3lib

OUT = Path(os.environ["H4_OUT"]) / "v3"
MIN_N = 5
STRENGTH = v3lib.FAMILY["세기(그 자리 잡음 대비)"]


def auc(x, y):
    m = np.isfinite(x)
    x, y = x[m], y[m]
    n1, n0 = int((y == 1).sum()), int((y == 0).sum())
    if n1 == 0 or n0 == 0:
        return np.nan, n1, n0
    r = rankdata(x)
    return float((r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)), n1, n0


def main():
    us = data.load_units(new=False)
    p, groups, links, plog = data.pair_table(us)
    kept = [(r[0], r[2], int(r[3])) for r in plog if r[5] == "1"]
    print("짝(참기 x 링크):", len(plog), "남은 짝", len(kept), "버린 이유", dict(collections.Counter(r[6] for r in plog if r[5] != "1")))
    key = np.array([f"{us[u].uid}|{links[l]}|{h}" for u, l, h in zip(p["unit"], p["link"], p["hold"])])
    pre = p["seg"] == 0
    names = {frozenset(): "없음", frozenset({0}): "진폭만", frozenset({1}): "CIR만", frozenset({2}): "위상만", frozenset({0, 1}): "진폭+CIR",
             frozenset({0, 2}): "진폭+위상", frozenset({1, 2}): "CIR+위상", frozenset({0, 1, 2}): "셋"}
    fc, fx, fa = open(OUT / "a_counts.tsv", "w"), open(OUT / "a_cross.tsv", "w"), open(OUT / "a_auc.tsv", "w")
    fc.write("scheme\tbranch\tpairs\tbreath_0\tbreath_1\tbreath_2\tbreath_3plus\tbreath_per_pair\tpre_breath\tpre_other\tpre_none\thold_cands\n")
    fx.write("scheme\tlink\t" + "\t".join(names.values()) + "\n")
    fa.write("scheme\tscope\tbranch\tfeature\tauc\tauc_group_median\tauc_worst\tworst_group\tn_breath\tn_other\tn_groups\n")
    labs = {s: data.pair_label(p, s) for s in data.SCHEMES}
    for s, lab in labs.items():
        print(f"\n## 정답 방식 {s}: 직전 구간 한 짝당 '숨' 후보 수 분포")
        has = collections.defaultdict(set)
        for b, name in enumerate(v3lib.BRANCHES):
            m = pre & (p["branch"] == b)
            cnt = collections.Counter(key[m & (lab == 1)])
            n = [sum(cnt.get(f"{u}|{l}|{h}", 0) == c for u, l, h in kept) for c in (0, 1, 2)]
            n3 = len(kept) - sum(n)
            total = sum(cnt.values())
            for kk in cnt:
                has[kk].add(b)
            row = (s, name, len(kept), *n, n3, round(total / len(kept), 2), int((lab[m] == 1).sum()), int((lab[m] == 0).sum()), int((lab[m] == -1).sum()),
                   int(((p["seg"] == 1) & (p["branch"] == b)).sum()))
            fc.write("\t".join(map(str, row)) + "\n")
            print(f"  {name:<6} 짝 {len(kept)}: 0개 {n[0]}, 1개 {n[1]}, 2개 {n[2]}, 3개 이상 {n3} (짝당 {total / len(kept):.2f}) | 직전 후보 숨 {row[8]} / 아님 {row[9]} / 없음 {row[10]} | 참는 구간 후보 {row[11]}")
        print("  교차표(짝마다 숨 후보를 본 갈래)")
        for link in ["전체"] + links:
            c = collections.Counter(names[frozenset(has[f"{u}|{l}|{h}"])] for u, l, h in kept if link in ("전체", l))
            fx.write("\t".join([s, link] + [str(c[n]) for n in names.values()]) + "\n")
            print(f"   {link:<5}", " ".join(f"{n} {c[n]}" for n in names.values()))
        for scope in ("pre", "rule"):
            for b, name in enumerate(v3lib.BRANCHES):
                m = (p["branch"] == b) & (lab >= 0) & (pre if scope == "pre" else True)
                for j, f in enumerate(v3lib.FEATURES):
                    a, n1, n0 = auc(p["X"][m, j], lab[m])
                    per = []
                    for gi, g in enumerate(groups):
                        gm = m & (p["group"] == gi)
                        ga, g1, g0 = auc(p["X"][gm, j], lab[gm])
                        if g1 >= MIN_N and g0 >= MIN_N and np.isfinite(ga):
                            per.append((ga, g))
                    med = float(np.median([x for x, _ in per])) if per else np.nan
                    worst = (min(per) if a >= 0.5 else max(per)) if per and np.isfinite(a) else (np.nan, "-")
                    fa.write("\t".join(str(round(v, 3)) if isinstance(v, float) else str(v) for v in (s, scope, name, f, a, med, worst[0], worst[1], n1, n0, len(per))) + "\n")
    for f in (fc, fx, fa):
        f.close()
    print("\n## 정답 방식끼리 일치 (직전 구간 후보, 행 = top, 열 = rel; 1 숨 / 0 아님 / -1 없음)")
    for b, name in enumerate(v3lib.BRANCHES):
        m = pre & (p["branch"] == b)
        print(" ", name, {f"{x}->{y}": int(((labs['top'][m] == x) & (labs['rel'][m] == y)).sum()) for x in (1, 0, -1) for y in (1, 0, -1)})
    rows = [r.rstrip("\n").split("\t") for r in open(OUT / "a_auc.tsv")][1:]
    idx = {(r[0], r[1], r[2], r[3]): r for r in rows}
    for scope in ("pre", "rule"):
        print(f"\n## AUC scope={scope} (pre = 직전 구간 후보끼리, rule = 참는 구간 후보를 아님으로 더함)  칸 = 전체 / 묶음 중앙값 / 가장 나쁜 묶음")
        print("feature".ljust(12) + "".join(f"{b}:{s}".ljust(20) for b in v3lib.BRANCHES for s in ("top", "rel")))
        for f in v3lib.FEATURES:
            cells = [idx[(s, scope, b, f)] for b in v3lib.BRANCHES for s in ("top", "rel")]
            print((f + ("*" if f in STRENGTH else "")).ljust(12) + "".join(f"{c[4]}/{c[5]}/{c[6]}".ljust(20) for c in cells))
        cells = [idx[(s, scope, b, "f_min")] for b in v3lib.BRANCHES for s in ("top", "rel")]
        print("n".ljust(12) + "".join(f"숨{c[8]}/아님{c[9]} 묶음{c[10]}".ljust(20) for c in cells))


if __name__ == "__main__":
    main()
