"""세 파이프(진폭 칸, CIR 탭, 위상 칸)의 60초 창 되풀이를 녹화·링크별로 나란히. 값 = 되풀이 상위 5개 평균.
숨은 인형 주기로, 멈춤은 같은 주기들로 잰 대조. 문턱은 파이프마다 '회의실+집 멈춤 대조 전체의 99%'로 놓고(크기 아님, 상관값),
숨 창이 그 위에 있는 비율을 센다. 멈춤 쪽은 정의상 1% 안팎이다."""
import glob, os, sys, collections
import numpy as np
P = [p for p in ("ampfeat", "cirfeat", "phfeat") if os.path.isdir(p)]
D = {}
for p in P:
    for f in sorted(glob.glob(f"{p}/*.tsv")):
        rec = os.path.basename(f)[:-4]; key = rec[4:8] + rec.rsplit(".", 1)[1][:2]
        for l in open(f):
            c = l.split("\t"); kind = "숨" if c[0] == "숨" else "움직임" if c[0] == "움직임" else "멈춤"
            D.setdefault((key, kind, c[2], c[1]), {})[p] = float(c[5])
th = {p: np.percentile([d[p] for (k, kind, w, r), d in D.items() if kind == "멈춤" and p in d], 99) for p in P}
print("문턱(멈춤 대조의 99%):", {p: round(v, 2) for p, v in th.items()})
agg = collections.defaultdict(list)
for (key, kind, w, r), d in D.items():
    if len(d) < len(P): continue
    agg[(kind, key)].append([d[p] for p in P])
name = {"ampfeat": "진폭", "cirfeat": "CIR", "phfeat": "위상"}
for kind in ("숨", "멈춤", "움직임"):
    print(f"== {kind}: 창 수 | 파이프별 되풀이 중앙 | 문턱 넘는 창 비율 | 하나라도 넘는 창")
    for k in sorted(x for x in agg if x[0] == kind):
        v = np.array(agg[k]); over = v > np.array([th[p] for p in P])
        print(f"  {k[1]} 창 {len(v):4d} | " + "  ".join(f"{name[p]} {np.median(v[:,i]):5.2f}" for i, p in enumerate(P)) + " | " + "  ".join(f"{name[p]} {100*over[:,i].mean():3.0f}%" for i, p in enumerate(P)) + f" | 하나라도 {100*over.any(1).mean():3.0f}%")
