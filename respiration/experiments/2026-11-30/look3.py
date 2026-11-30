import glob, os, collections
import numpy as np
rows = collections.defaultdict(dict)
for p in sorted(glob.glob("*.tsv")):
    rec = os.path.basename(p)[:-4]
    for l in open(p):
        a, w, st, rpm, where, pipe, top, so, tr, t2, s2 = l.rstrip("\n").split("\t")
        rows[(rec, w, st, rpm)][pipe] = (float(top), float(so), float(s2))
def grp(rec):
    return "집인형" if "home" in rec else "10월연구실" if "lab-2026" in rec else "11-24" if "meeting" in rec else "연구실인형"
agg = collections.defaultdict(list)
for (rec, w, st, rpm), d in rows.items():
    if len(d) < 4: continue
    a, r = d["진폭"], d["잔차위상"]
    hit = (abs(a[0] - float(rpm)) <= 1.5) if (st == "숨" and rpm) else np.nan
    agg[(grp(rec), st)].append((abs(a[0] - r[0]) <= 1.5, a[1], r[1], a[1] / a[2], hit, a[0]))
print("상태별: 진폭과 잔차위상의 가장 센 자리가 같은 창 비율 | 진폭 솟음 중앙[25,75] | 첫째÷둘째 중앙 | 숨이면 그 자리가 참값인 비율(같을 때 / 다를 때)")
for k in sorted(agg):
    v = np.array(agg[k], float); ag = v[:, 0] > 0
    q = np.percentile(v[:, 1], [25, 50, 75])
    extra = ""
    if not np.isnan(v[:, 4]).all():
        m = ~np.isnan(v[:, 4]); extra = f" | 참값 맞음: 같을 때 {100*np.nanmean(v[m & ag, 4]):3.0f}% (창 {int((m&ag).sum())}), 다를 때 {100*np.nanmean(v[m & ~ag, 4]):3.0f}%"
    print(f"  {k[0]:6s} {k[1]:4s} 창 {len(v):5d} | 같은 자리 {100*ag.mean():3.0f}% | 솟음 {q[1]:5.1f} [{q[0]:.1f}, {q[2]:.1f}] | 첫째÷둘째 {np.median(v[:,3]):.2f}{extra}")
print("10월 연구실 빈방·움직임 창에서 진폭의 가장 센 자리 분포(회/분):")
for k in agg:
    if k[0] == "10월연구실":
        v = np.array(agg[k], float); h, e = np.histogram(v[:, 5], bins=[6, 10, 14, 18, 22, 26, 30, 42]); print("   ", k[1], dict(zip([f"{int(x)}~" for x in e[:-1]], h.tolist())), "같은 자리일 때:", np.round(v[v[:, 0] > 0, 5]).astype(int).tolist()[:25])
