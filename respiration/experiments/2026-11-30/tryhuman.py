"""특징 묶음을 바꿔 가며: 연구실 FIT 전부로 무게·선을 잡고, 사람 밤 녹화(r1n2)에서 빈집/누운 사람 구간의 상태 비율을 본다.
    python tryuse.py <세션 일부,...> <특징,특징,...> [...]
"""
import sys, collections, time
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval")
import numpy as np
import common, combine, judge2, labels, run_judge2

import os
STREAM = os.environ.get("STREAM", "r1n2")
if os.environ.get("HOLDS"): run_judge2.HOLDS = tuple(int(h) for h in os.environ["HOLDS"].split(","))
if os.environ.get("ALL_LINE"): run_judge2.NO_LINE = ()
which = sys.argv[1].split(",")
fit = [labels.load(n) for n in labels.names(STREAM) if n.split(".")[0] in labels.FIT]
import features
if os.environ.get("HUMAN_POS"):
    # 실험: 사람이 침실에서 잔 구간에서, 창마다 8~22회/분 안에서 가장 솟은 후보(so>=3)를 '숨'으로 붙인다(참값 아님, 임의 규칙)
    for d in fit:
        if "night" not in d["name"]: continue
        k = d["tick"].astype(int); r = d["cand"][:, 0]; so = d["cand"][:, features.CAND.index("so")]
        bed = ((d["state"] == "숨") & np.array(["bedroom" in w for w in d["where"]]))[k]
        m = bed & (r >= 8) & (r <= 22)
        top = {}
        for i in np.flatnonzero(m):
            if k[i] not in top or so[i] > so[top[k[i]]]: top[k[i]] = i
        idx = np.array([i for i in top.values() if so[i] >= 3], dtype=int)
        d["train"][idx] = 1
        print("   사람 숨으로 붙인 후보", d["name"], len(idx))
test = [labels.load(n) for n in labels.names(STREAM) if any(w in n for w in which)]
for use in sys.argv[2:]:
    began = time.time()
    combine.USE[:] = use.split(",")
    xs = [combine.table(d, combine.USE) for d in fit]
    model = run_judge2.model_without(fit, xs, -1)
    routes = []
    for hold in run_judge2.HOLDS:
        best = []
        for e in fit:
            if e["name"].split(".")[0] in run_judge2.NO_LINE: continue
            quiet = np.isin(e["state"], ("멈춤", "빈방"))
            best += [t.score for t, q in zip(run_judge2.run(e, model, judge2.Config(routes=((hold, 0.0),)), probe_only=True), quiet) if q and np.isfinite(t.score)]
        routes.append([hold, round(float(np.percentile(best, run_judge2.PCT)), 3)])
    model.routes = routes
    print(f"== {use}\n   무게 " + " ".join(f"{u} {w:+.2f}" for u, w in zip(model.use, model.weight)) + f"  선 {routes}")
    tot = collections.defaultdict(collections.Counter)
    for d in test:
        ticks = run_judge2.run(d, model, model.config(switch=False))
        st = np.array([t.state for t in ticks])
        for key, m in (("빈집", d["state"] == "빈방"), ("침실 숨", (d["state"] == "숨") & np.array(["bedroom" in w for w in d["where"]])), ("참기", d["state"] == "멈춤")):
            c = collections.Counter(st[m].tolist()); tot[key].update(c)
            if m.sum() > 50:
                print(f"   {d['name'][4:13]} {key:5s} n={m.sum():5d} " + " ".join(f"{s} {100*c[s]/m.sum():3.0f}" for s in ("호흡", "무호흡", "판정불가", "모름")))
    for key, c in tot.items():
        n = sum(c.values()) or 1
        print(f"   합계 {key:5s} n={n:5d} " + " ".join(f"{s} {100*c[s]/n:3.0f}" for s in ("호흡", "무호흡", "판정불가", "모름")))
    print(f"   {time.time()-began:.0f}초", flush=True)
