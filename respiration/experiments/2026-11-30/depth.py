import sys, csv, numpy as np
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval")
import common, labels, features
truth = [r for r in csv.DictReader(open(common.OUT / "truth.tsv", encoding="utf-8"), delimiter="\t")]
SO = features.CAND.index("so")
for ses in sys.argv[1:]:
    rows = [r for r in truth if r["session"] == ses and r["state"] == "숨"]
    out = {}
    fused = np.genfromtxt(common.OUT / "hb" / f"{ses}.both.tsv", delimiter="\t", skip_header=1, dtype=str, encoding="utf-8")
    ft, fs = fused[:, 0].astype(float), fused[:, 1]
    ds = {s: labels.load(f"{ses}.{s}") for s in ("r1n2", "r2n2")}
    for r in rows:
        a, b = float(r["start_s"]) + 60, float(r["end_s"])
        if b <= a: continue
        key = (r["where"].split("/")[-1], r["rate"])
        o = out.setdefault(key, dict(n=0, br=0, so={"r1n2": [], "r2n2": []}, has={"r1n2": [0, 0], "r2n2": [0, 0]}))
        m = (ft >= a) & (ft <= b)
        o["n"] += m.sum(); o["br"] += (fs[m] == "호흡").sum()
        for s, d in ds.items():
            tk = np.where((d["t"] >= a) & (d["t"] <= b))[0]
            o["has"][s][1] += len(tk)
            c = np.isin(d["tick"], tk) & (np.abs(d["cand"][:, 0] - float(r["rate"])) <= 1.5)
            o["has"][s][0] += len(np.unique(d["tick"][c]))
            o["so"][s] += list(d["cand"][c, SO])
    print(ses)
    for k in sorted(out):
        o = out[k]
        if o["n"] < 12: continue
        txt = "  ".join(f"{s} 후보있음 {100*o['has'][s][0]/max(o['has'][s][1],1):3.0f}% 솟음 {np.median(o['so'][s]) if o['so'][s] else float('nan'):5.1f}" for s in ("r1n2", "r2n2"))
        print(f"  {k[0]:8s} {k[1]:>4s}회/분  n={o['n']:5d} 호흡 {100*o['br']/o['n']:3.0f}%  {txt}")
