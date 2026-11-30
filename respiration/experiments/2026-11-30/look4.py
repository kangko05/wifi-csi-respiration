import glob, os, collections
import numpy as np
NAMES = ["rise", "|rise-.5|", "rise_sd", "pcv", "acv", "h2", "h3", "run", "bins", "inph"]
G = collections.defaultdict(list); D = collections.defaultdict(list)
for p in sorted(glob.glob("*.tsv")):
    rec = os.path.basename(p)[:-4]; day = rec[4:8]; st_ = rec.rsplit(".", 1)[1]
    for l in open(p):
        c = l.rstrip("\n").split("\t"); st, tr, rpm, so = c[2], c[3], float(c[4]), float(c[5]); f = [float(x) for x in c[6:]]
        if st == "숨" and tr: k = "숨, 자리 맞음" if abs(rpm - float(tr)) <= 1.5 else "숨, 다른 자리"
        elif st == "숨": continue
        elif day in ("1020", "1021") and 21.5 <= rpm <= 26: k = "10월 23~24회/분 신호"
        elif st in ("멈춤", "빈방", "멈춤*", "멈춤?"): k = "멈춤·빈방"
        elif st == "움직임": k = "움직임"
        else: continue
        G[k].append([so] + f)
        if k == "숨, 자리 맞음": D[day + st_[:2]].append([so] + f)
def show(title, groups):
    print(title); print(" " * 22 + "창    " + "  ".join(f"{n:>13s}" for n in ["솟음"] + NAMES))
    for k in groups:
        v = np.array(groups[k], float)
        cells = []
        for j in range(v.shape[1]):
            x = v[:, j]; x = x[~np.isnan(x)]
            cells.append(f"{np.median(x):5.2f}[{np.percentile(x,25):4.2f},{np.percentile(x,75):4.2f}]" if len(x) else "      -      ")
        print(f"  {k:18s} {len(v):4d}  " + " ".join(cells) + f"  (주기 셈 됨 {100*np.mean(~np.isnan(v[:,4])):.0f}%)")
show("상태별 중앙[25%,75%]", {k: G[k] for k in ["숨, 자리 맞음", "숨, 다른 자리", "멈춤·빈방", "움직임", "10월 23~24회/분 신호"] if k in G})
show("숨(자리 맞음)의 날·링크별", dict(sorted(D.items())))
