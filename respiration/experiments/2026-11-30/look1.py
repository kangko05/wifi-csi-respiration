import glob, os, collections
import numpy as np
rows = collections.defaultdict(dict)   # (rec, win) -> {pipe: (top, so, tr, state, rpm, where)}
for p in sorted(glob.glob("*.tsv")):
    rec = os.path.basename(p)[:-4]
    for l in open(p):
        a, w, st, rpm, where, pipe, top, so, tr, t2, s2 = l.rstrip("\n").split("\t")
        rows[(rec, w, st, rpm, where)][pipe] = (float(top), float(so), float(tr))
PIPES = ["진폭", "잔차위상", "지연", "8칸위상차"]
def grp(rec):
    d = rec[4:8]; s = rec.rsplit(".", 1)[1]
    kind = "집인형" if "home" in rec else "사람밤" if "night" in rec else "10월연구실" if "lab-2026" in rec else "연구실인형"
    return kind
print("== 숨 구간: 가장 센 자리가 참값(±1.5)인 창 비율, 처리별 / 하나라도 / 둘 이상 일치")
agg = collections.defaultdict(list)
for (rec, w, st, rpm, where), d in rows.items():
    if st != "숨" or not rpm or len(d) < 4: continue
    hit = [abs(d[p][0] - float(rpm)) <= 1.5 for p in PIPES]
    key = (grp(rec), rec[4:8] + rec.rsplit(".", 1)[1][:2])
    agg[key].append(hit)
for k in sorted(agg):
    v = np.array(agg[k]); print(f"  {k[0]:6s} {k[1]} 창 {len(v):4d} | " + "  ".join(f"{p} {100*v[:,i].mean():3.0f}%" for i, p in enumerate(PIPES)) + f" | 하나라도 {100*v.any(1).mean():3.0f}%  둘 이상 {100*(v.sum(1)>=2).mean():3.0f}%")
print("== 처리끼리 가장 센 자리가 서로 맞는가(±1.5): 진폭과 다른 처리 중 하나 이상이 같은 자리. 상태별")
agg = collections.defaultdict(list)
for (rec, w, st, rpm, where), d in rows.items():
    if len(d) < 4: continue
    a = d["진폭"][0]; agree = sum(abs(d[p][0] - a) <= 1.5 for p in PIPES[1:])
    anyp = max(sum(abs(d[p][0] - d[q][0]) <= 1.5 for q in PIPES if q != p) for p in PIPES)
    agg[(grp(rec), st)].append((agree >= 1, anyp >= 1, anyp >= 2))
for k in sorted(agg):
    v = np.array(agg[k]); print(f"  {k[0]:6s} {k[1]:4s} 창 {len(v):5d} | 진폭과 맞는 처리 있음 {100*v[:,0].mean():3.0f}%  아무 둘 일치 {100*v[:,1].mean():3.0f}%  셋 일치 {100*v[:,2].mean():3.0f}%")
