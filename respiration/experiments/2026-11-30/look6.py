"""회의실: 창을 넘어 같은 호흡수가 이어지는가, 두 링크가 같은 호흡수를 내는가. 진폭 처리의 가장 센 자리만 쓴다.
이어짐 = 이 창과 앞 창 3개(30초 간격, 90초 전까지) 중 이 창의 자리 ±1.5 안에 든 창 수(0~3).
두 링크 = 같은 시각 창에서 r1n2와 r2n2의 자리가 ±1.5 안."""
import glob, os, collections
import numpy as np
T = collections.defaultdict(dict)
for p in sorted(glob.glob("*.tsv")):
    rec = os.path.basename(p)[:-4]; ses, link = rec.rsplit(".", 1)
    if "home" in ses or "night" in ses or "meeting" in ses: continue
    for l in open(p):
        a, w, st, rpm, where, pipe, top, so, tr, t2, s2 = l.rstrip("\n").split("\t")
        if pipe != "진폭": continue
        T[(ses, a, st, rpm)].setdefault(int(w), {})[link] = float(top)
agg = collections.defaultdict(list)
for (ses, a, st, rpm), wd in T.items():
    ws = sorted(wd)
    for i, w in enumerate(ws):
        d = wd[w]
        for link in d:
            prev = [wd[x][link] for x in ws[max(0, i - 3):i] if link in wd[x] and w - x <= 95]
            if len(prev) < 3: continue
            pers = sum(abs(q - d[link]) <= 1.5 for q in prev)
            other = [v for k, v in d.items() if k != link]
            both = (abs(other[0] - d[link]) <= 1.5) if other else None
            day = ses[4:8]
            if st == "숨" and rpm: kind = "숨"
            elif st in ("멈춤", "빈방", "멈춤*", "멈춤?"): kind = "멈춤·빈방"
            elif st == "움직임": kind = "움직임"
            else: continue
            hit = abs(d[link] - float(rpm)) <= 1.5 if kind == "숨" else None
            for key in ((kind, "전체"), (kind, day + link[:2])):
                agg[key].append((pers, both, hit))
def line(k):
    v = agg[k]; pers = np.array([x[0] for x in v]); b = [x[1] for x in v if x[1] is not None]
    both = np.array([x[1] for x in v], object)
    s = f"  {k[0]:6s} {k[1]:7s} 창 {len(v):4d} | 이어짐 2개 이상 {100*np.mean(pers>=2):3.0f}%  3개 {100*np.mean(pers>=3):3.0f}%"
    if b:
        bb = np.array([bool(x[1]) for x in v if x[1] is not None]); pp = np.array([x[0] for x in v if x[1] is not None])
        s += f" | 두 링크 같은 자리 {100*bb.mean():3.0f}% | 이어짐 2개 이상이거나 두 링크 같음 {100*np.mean((pp>=2)|bb):3.0f}% | 둘 다 {100*np.mean((pp>=2)&bb):3.0f}%"
    if v[0][2] is not None:
        h = np.array([x[2] for x in v]); s += f" | 이어짐≥2일 때 그 자리가 참값 {100*h[pers>=2].mean() if (pers>=2).any() else 0:3.0f}%"
    print(s)
for kind in ("숨", "멈춤·빈방", "움직임"):
    for k in sorted(x for x in agg if x[0] == kind): line(k)
