"""후보마다 한 줄: 기존 21개 값 + 파이프 셋(A 진폭 칸, C CIR 탭, P 위상 칸)의 되풀이·성분 비율·끝 닮음 + 참값 딱지.  → out/cands.npz"""
import glob, os, csv, sys, collections
import numpy as np
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval"); import common
SP = os.path.dirname(os.path.abspath(__file__))
truth = collections.defaultdict(list)
for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t"):
    try: truth[r[0]].append((float(r[1]), float(r[2]), r[3], r[4]))
    except ValueError: pass
def state_at(ses, t):
    for a, b, st, rpm in truth[ses]:
        if a <= t < b: return st, a, rpm
    return "", 0.0, ""
X, M = [], []
for p in sorted(glob.glob(SP + "/out/verify/*.tsv")):
    n = os.path.basename(p)[:-4]; ses, link = n.rsplit(".", 1); d = np.load(common.OUT / "feat" / (n + ".npz")); T, tick, cand = d["t"], d["tick"], d["cand"]
    names = [str(x) for x in d["cand_names"]]; V = {}
    for l in open(p):
        c = l.split("\t"); V[(c[0], c[1])] = [float(x) for x in c[3:]]
    for c, u in zip(cand, tick):
        v = V.get((f"{T[u]:.1f}", f"{c[0]:.2f}"))
        if v is None: continue
        st, a, tr = state_at(ses, T[u]); X.append(np.r_[c, v]); M.append((ses, link, T[u], st, T[u] - a, float(tr) if tr else np.nan))
names += ["A_rep", "A_frac", "A_end", "C_rep", "C_frac", "C_end", "P_rep", "P_frac", "P_end"]
M = list(zip(*M)); np.savez(SP + "/out/cands.npz", X=np.array(X), names=names, ses=np.array(M[0]), link=np.array(M[1]), t=np.array(M[2]), state=np.array(M[3]), since=np.array(M[4]), truth_rpm=np.array(M[5]))
print(len(X), "후보", len(names), "값")
