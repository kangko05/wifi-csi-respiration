import glob, os, numpy as np, collections
N = ["진폭 SG1.01", "CIR SG0.31", "CIR SG0.61", "CIR SG1.01"]
for p in sorted(glob.glob("*.tsv")):
    R = [l.rstrip("\n").split("\t") for l in open(p)]
    st = np.array([[float(x) for x in r[5:]] for r in R if r[0] == "멈춤"]); th = np.percentile(st, 95, axis=0)
    print(os.path.basename(p)[4:8], os.path.basename(p).rsplit(".", 2)[1], f"| 멈춤 대조 창 {len(st)}: 중앙 " + " ".join(f"{n} {np.median(st[:,i]):.1f}" for i, n in enumerate(N)) + " | 95% " + " ".join(f"{v:.1f}" for v in th))
    G = collections.defaultdict(list)
    for r in R:
        if r[0] == "숨":
            for k in ("전체", r[2], f"{int(r[1]):02d}회"): G[k].append([float(x) for x in r[5:]])
    for k in sorted(G):
        v = np.array(G[k]); print(f"   숨 {k:6s} 창 {len(v):4d} | 또렷함 중앙 " + "  ".join(f"{n} {np.median(v[:,i]):5.1f}" for i, n in enumerate(N)) + " | 멈춤 95% 넘는 창 " + "  ".join(f"{100*np.mean(v[:,i] > th[i]):3.0f}%" for i in range(4)))
