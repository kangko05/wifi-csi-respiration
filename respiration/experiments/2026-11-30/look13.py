"""검증 표를 후보 종류별로 본다. 후보 종류: 숨(참값 ±1.5), 숨 구간의 다른 주기, 멈춤·빈방의 후보, 움직임의 후보, 10월 23~24회/분.
값: 파이프(A 진폭 칸, C CIR 탭, P 위상 칸)마다 되풀이 상위5, 되풀이하는 성분 비율, 끝 닮음."""
import glob, os, csv, sys, collections
import numpy as np
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval"); import common
truth = collections.defaultdict(list)
for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t"):
    try: truth[r[0]].append((float(r[1]), float(r[2]), r[3], r[4]))
    except ValueError: pass
def state_at(ses, t):
    for a, b, st, rpm in truth[ses]:
        if a <= t < b: return st, a, rpm
    return None, None, None
G = collections.defaultdict(list)
for p in sorted(glob.glob("*.tsv")):
    ses, link = os.path.basename(p)[:-4].rsplit(".", 1); day = ses[4:8]
    for l in open(p):
        c = [float(x) for x in l.split("\t")]; t, rpm = c[0], c[1]
        st, a, tr = state_at(ses, t)
        if st is None or t - a < 65: continue
        if st == "숨" and tr: k = "숨 후보" if abs(rpm - float(tr)) <= 1.5 else "숨 구간의 다른 주기"
        elif day < "1100" and st in ("빈방", "움직임") and 21.5 <= rpm <= 26: k = "10월 23~24회/분"
        elif st in ("멈춤", "빈방", "멈춤*"): k = "멈춤·빈방의 후보"
        elif st == "움직임": k = "움직임의 후보"
        else: continue
        G[(k, "전체")].append(c[2:]); 
        if k == "숨 후보": G[(k, day + link[:2])].append(c[2:])
N = ["기존 솟음", "A 되풀이", "A 칸비율", "A 끝", "C 되풀이", "C 성분비율", "C 끝", "P 되풀이", "P 칸비율", "P 끝"]
print("후보 종류별 중앙값 (괄호는 75% / 95%)")
print(" " * 30 + "  ".join(f"{n:>12s}" for n in N))
for k in sorted(G, key=lambda x: (x[0] != "숨 후보", x[0], x[1])):
    v = np.array(G[k]); print(f"{k[0]:14s} {k[1]:6s} {len(v):6d} " + "  ".join(f"{np.median(v[:,j]):5.2f}({np.percentile(v[:,j],75):4.2f}/{np.percentile(v[:,j],95):4.2f})"[:17] for j in range(10)))
