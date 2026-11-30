import glob, os, csv, sys, collections
import numpy as np
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval")
import common
truth = collections.defaultdict(list)
for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t"):
    try: truth[r[0]].append((float(r[1]), float(r[2]), r[3], r[4]))
    except ValueError: pass
def state_at(ses, t):
    for a, b, st, rpm in truth[ses]:
        if a <= t < b: return st, a, rpm
    return None, None, None
obs = collections.defaultdict(list)
for p in sorted(glob.glob("*.tsv")):
    ses, link = os.path.basename(p)[:-4].rsplit(".", 1); day = ses[4:8]
    for l in open(p):
        c = l.split("\t"); t = float(c[0]); rpm = float(c[1]); e, e2, mid = float(c[3]), float(c[4]), float(c[5])
        st, a, tr = state_at(ses, t)
        if st is None: continue
        if st == "숨" and tr and t - a >= 60:
            hit = abs(rpm - float(tr)) <= 1.5
            obs[("숨, 자리 맞음" if hit else "숨, 다른 자리", "전체")].append(e); obs[("숨, 자리 맞음" if hit else "숨, 다른 자리", day + link[:2])].append(e)
        if st in ("멈춤", "빈방", "멈춤*"):
            if state_at(ses, a - 1)[0] == "숨":
                for k in (5, 10, 15, 20, 30, 40):
                    if abs((t - a) - k) < 2.5: obs[(f"멈춘 뒤 {k:2d}초", "전체")].append(e)
            if t - a >= 90: obs[("멈춤·빈방 90초 뒤", "전체")].append(e)
        if st == "움직임": obs[("움직임", "전체")].append(e)
print("끝 닮음(창 끝 두 주기와 그 앞 주기들의 상관, -1~1) 중앙[25,75] | 0.5 넘는 비율")
for k in sorted(obs):
    v = np.array(obs[k]); v = v[~np.isnan(v)]
    if len(v) >= 8: print(f"   {k[0]:14s} {k[1]:7s} n={len(v):5d}  {np.median(v):5.2f} [{np.percentile(v,25):5.2f}, {np.percentile(v,75):5.2f}]   0.5 넘음 {100*np.mean(v>0.5):3.0f}%   0 아래 {100*np.mean(v<0):3.0f}%")
