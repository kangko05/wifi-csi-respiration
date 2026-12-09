"""Tables from cands.py output: per feature and branch x processing, the breath / not-breath AUC (0.5 = chance).

    H4_OUT=... python -B report.py   -> $H4_OUT/v3/cands.tsv, auc.tsv, labels.tsv, cross.tsv, nan.tsv; prints the tables

Scopes:
  rule  the rule as given: labelled pre candidates plus every hold candidate (all not breath)
  pre   pre-segment candidates only (both classes from the same segment, so the segment itself cannot separate them)
  top   pre only, breath = the segment's strongest candidate when it is labelled breath (drops the leakage of that
        line into neighbouring peaks), not breath as in pre
AUC = P(value of a breath candidate > value of a not-breath candidate), ties half. Group AUC needs >= MIN_N of each class.
"Worst" is the group furthest toward the other side of 0.5 from the pooled AUC.
"""
import collections
import csv
import os
import sys
from pathlib import Path

import numpy as np
from scipy.stats import rankdata

sys.path.insert(0, str(Path(__file__).resolve().parent))
OUT = Path(os.environ["H4_OUT"]) / "v3"
MIN_N = 5
BRANCHES, PROCS = ("amp", "cir", "phase"), ("sg", "raw")
ENTANGLED = {"log_power", "so_med", "so_q4", "so_sum"}
BY_F = {"h2_med", "h2_q4", "sub_med", "sub_q4"}


def load():
    rows, pairs = [], []
    for p in sorted((OUT / "units").glob("*.tsv")):
        with open(p, encoding="utf-8") as fh:
            (pairs if p.name.endswith(".pairs.tsv") else rows).extend(csv.DictReader(fh, delimiter="\t"))
    return rows, pairs


def auc(x, y):
    """x values, y 1/0. nan dropped."""
    m = np.isfinite(x)
    x, y = x[m], y[m]
    n1, n0 = int((y == 1).sum()), int((y == 0).sum())
    if n1 == 0 or n0 == 0:
        return np.nan, n1, n0
    r = rankdata(x)
    return float((r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)), n1, n0


def main():
    rows, pairs = load()
    seg_of = collections.defaultdict(list)
    for i, r in enumerate(rows):
        seg_of[(r["unit"], r["hold"], r["link"], r["seg"], r["branch"], r["proc"])].append(i)
    for idx in seg_of.values():
        for k, i in enumerate(sorted(idx, key=lambda i: -float(rows[i]["power"]))):
            rows[i]["rank"] = str(k + 1)
    head = list(rows[0])
    with open(OUT / "cands.tsv", "w", encoding="utf-8") as fh:
        fh.write("\t".join(head) + "\n")
        for r in rows:
            fh.write("\t".join(r[k] for k in head) + "\n")
    feats = ["log_power"] + head[head.index("so_med"):head.index("n_ch")]
    col = {k: np.array([r[k] for r in rows]) for k in ("group", "link", "seg", "branch", "proc", "unit", "hold", "rank")}
    label = np.array([int(r["label"]) for r in rows])
    val = {f: np.array([float(r[f]) for r in rows]) for f in feats if f != "log_power"}
    val["log_power"] = np.log10(np.array([float(r["power"]) for r in rows]))

    links = sorted(set(col["link"]))
    out = []
    for scope in ("rule", "pre", "top"):
        for link in ["전체"] + links:
            for b in BRANCHES:
                for p in PROCS:
                    m = (col["branch"] == b) & (col["proc"] == p) & (label >= 0)
                    if scope in ("pre", "top"):
                        m &= col["seg"] == "pre"
                    if scope == "top":
                        m &= (label == 0) | (col["rank"] == "1")
                    if link != "전체":
                        m &= col["link"] == link
                    groups = sorted(set(col["group"][m]))
                    for f in feats:
                        a, n1, n0 = auc(val[f][m], label[m])
                        per = []
                        for g in groups:
                            gm = m & (col["group"] == g)
                            ga, g1, g0 = auc(val[f][gm], label[gm])
                            if g1 >= MIN_N and g0 >= MIN_N and np.isfinite(ga):
                                per.append((ga, g))
                        med = float(np.median([x for x, _ in per])) if per else np.nan
                        worst = (min(per) if a >= 0.5 else max(per)) if per and np.isfinite(a) else (np.nan, "-")
                        out.append((scope, link, b, p, f, a, med, worst[0], worst[1], n1, n0, len(per)))
    with open(OUT / "auc.tsv", "w", encoding="utf-8") as fh:
        fh.write("scope\tlink\tbranch\tproc\tfeature\tauc\tauc_group_median\tauc_worst\tworst_group\tn_breath\tn_other\tn_groups\n")
        for r in out:
            fh.write("\t".join(f"{v:.3f}" if isinstance(v, float) else str(v) for v in r) + "\n")

    # nan share among labelled candidates
    with open(OUT / "nan.tsv", "w", encoding="utf-8") as fh:
        fh.write("branch\tproc\tfeature\tnan_share_breath\tnan_share_other\n")
        for b in BRANCHES:
            for p in PROCS:
                m = (col["branch"] == b) & (col["proc"] == p)
                for f in feats:
                    s1 = np.isnan(val[f][m & (label == 1)]).mean()
                    s0 = np.isnan(val[f][m & (label == 0)]).mean()
                    fh.write(f"{b}\t{p}\t{f}\t{s1:.3f}\t{s0:.3f}\n")

    # label distribution and pairs without a breath candidate
    kept = [(r["unit"], r["hold"], r["link"]) for r in pairs if r["kept"] == "1"]
    lab = []
    has = collections.defaultdict(set)  # (proc, unit, hold, link) -> branches with a breath candidate
    pre = col["seg"] == "pre"
    for i in np.flatnonzero(pre & (label == 1)):
        has[(col["proc"][i], col["unit"][i], col["hold"][i], col["link"][i])].add(col["branch"][i])
    for p in PROCS:
        for b in BRANCHES:
            for link in links:
                m = pre & (col["branch"] == b) & (col["proc"] == p) & (col["link"] == link)
                n_pairs = sum(k[2] == link for k in kept)
                none = sum(k[2] == link and b not in has[(p, *k)] for k in kept)
                lab.append((p, b, link, int((label[m] == 1).sum()), int((label[m] == 0).sum()), int((label[m] == -1).sum()),
                            int(((col["seg"] == "hold") & (col["branch"] == b) & (col["proc"] == p) & (col["link"] == link)).sum()), n_pairs, none))
    with open(OUT / "labels.tsv", "w", encoding="utf-8") as fh:
        fh.write("proc\tbranch\tlink\tpre_breath\tpre_other\tpre_none\thold_cands\tpairs\tpairs_without_breath\n")
        for r in lab:
            fh.write("\t".join(map(str, r)) + "\n")

    names = {frozenset(): "없음", frozenset({"amp"}): "진폭만", frozenset({"cir"}): "CIR만", frozenset({"phase"}): "위상만",
             frozenset({"amp", "cir"}): "진폭+CIR", frozenset({"amp", "phase"}): "진폭+위상", frozenset({"cir", "phase"}): "CIR+위상",
             frozenset(BRANCHES): "셋"}
    cross = []
    for p in PROCS:
        for link in ["전체"] + links:
            c = collections.Counter(names[frozenset(has[(p, *k)])] for k in kept if link in ("전체", k[2]))
            cross.append((p, link, *(c[n] for n in names.values())))
    with open(OUT / "cross.tsv", "w", encoding="utf-8") as fh:
        fh.write("proc\tlink\t" + "\t".join(names.values()) + "\n")
        for r in cross:
            fh.write("\t".join(map(str, r)) + "\n")

    show(out, feats, lab, cross, names, pairs)


def show(out, feats, lab, cross, names, pairs):
    idx = {r[:5]: r for r in out}
    for scope in ("rule", "pre", "top"):
        for link in ["전체"] + sorted({r[1] for r in out} - {"전체"}):
            print(f"\n## AUC scope={scope} link={link}   cell = 전체 / 묶음 중앙값 / 가장 나쁜 묶음")
            print("feature".ljust(14) + "".join(f"{b}-{p}".ljust(22) for b in BRANCHES for p in PROCS))
            for f in feats:
                mark = " [얽힘]" if f in ENTANGLED else " [f로 나눔]" if f in BY_F else ""
                cells = []
                for b in BRANCHES:
                    for p in PROCS:
                        r = idx.get((scope, link, b, p, f))
                        cells.append("-" if r is None else f"{r[5]:.2f}/{r[6]:.2f}/{r[7]:.2f}")
                print((f + mark).ljust(14) + "".join(c.ljust(22) for c in cells))
            ns = []
            for b in BRANCHES:
                for p in PROCS:
                    r = idx.get((scope, link, b, p, "so_med"))
                    ns.append("-" if r is None else f"숨{r[9]}/아님{r[10]} 묶음{r[11]}")
            print("n".ljust(14) + "".join(c.ljust(22) for c in ns))
    print("\n## 정답 분포 (직전 구간 후보)")
    print("proc branch link 숨 아님 없음 | 참는구간후보 | 짝 | 숨후보없는짝")
    for r in lab:
        print(*r)
    print("\n## 교차표 (짝 = 참기 x 링크)")
    print("proc link " + " ".join(names.values()))
    for r in cross:
        print(*r)
    why = collections.Counter(r["why"] for r in pairs if r["kept"] == "0")
    print("\n## 버린 짝", dict(why), "남은 짝", sum(r["kept"] == "1" for r in pairs))


if __name__ == "__main__":
    main()
