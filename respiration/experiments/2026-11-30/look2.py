import glob, os, collections
import numpy as np
agg = collections.defaultdict(list)
for p in sorted(glob.glob("*home_doll*.tsv")):
    for l in open(p):
        a, w, st, rpm, where, pipe, top, so, tr, t2, s2 = l.rstrip("\n").split("\t")
        if st != "숨" or not rpm or pipe != "진폭": continue
        hit = abs(float(top) - float(rpm)) <= 1.5
        s = os.path.basename(p).rsplit(".", 2)[1]
        agg[("깊이", where.split("/")[-1], s)].append(hit); agg[("호흡수", f"{float(rpm):02.0f}", s)].append(hit)
        agg[("구간", os.path.basename(p)[4:8] + " " + a, s)].append(hit)
for k in sorted(agg):
    if k[0] != "구간": print(k, len(agg[k]), f"{100*np.mean(agg[k]):.0f}%")
for s in ("r1n2", "r2n2"):
    v = np.array([np.mean(x) for k, x in agg.items() if k[0] == "구간" and k[2] == s and len(x) >= 4])
    print(s, "구간 수", len(v), "구간별 맞음 비율 분포: 0%", (v == 0).sum(), " 0~25%", ((v > 0) & (v <= .25)).sum(), " 25~50%", ((v > .25) & (v <= .5)).sum(), " 50~75%", ((v > .5) & (v <= .75)).sum(), " 75%+", (v > .75).sum())
