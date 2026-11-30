"""후보(주기) 단위로 합친다. 전환 구간을 빼지 않고 센다.
1. 갱신마다 링크 둘 × 파이프 셋(A 진폭 칸, C CIR 탭, P 위상 칸)이 낸 주기 후보를 전부 모은다.
2. 되풀이가 그 파이프의 선을 넘은 후보만 남기고, 주기가 ±1.5회/분 안인 것끼리 묶는다(묶음 = 주기 신호 하나).
3. 묶음마다: 지지 = 그 주기를 낸 (링크, 파이프) 수.  이어짐 = 15·30·45초 전 갱신 중 같은 주기의 묶음이 있던 갱신 수(0~3).
   끝 = 지지한 것들의 끝 닮음 중 가장 큰 값.
4. 호흡 후보 = (지지 ≥ SUP 이거나 이어짐 ≥ PERS) 그리고 끝 > 선_끝.
상태: 호흡 후보가 있으면 호흡(그 주기를 적는다). 없고 최근 HOLD초 안에 호흡이었으면 GAP번째 갱신부터 무호흡. 그 밖은 판정불가.
선: 날 하나를 빼고 나머지 11월 날의 숨 없는 구간(시작 120초 뒤부터)에서, 파이프마다 가장 큰 후보의 되풀이 PCT_R%, 끝 닮음 PCT_T%.
    python combine2.py [파이프 ACP] [PCT_R 95] [PCT_T 90] [SUP 2] [PERS 2] [GAP 2] [HOLD 300]"""
import glob, os, csv, sys, collections
import numpy as np
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval"); import common
A = sys.argv[1:] + [None] * 7
USE = A[0] or "ACP"; PCT_R = float(A[1] or 95); PCT_T = float(A[2] or 90); SUP = int(A[3] or 2); PERS = int(A[4] or 2); GAP = int(A[5] or 2); HOLD = float(A[6] or 300)
PIPES = "ACP"; truth = collections.defaultdict(list)
for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t"):
    try: truth[r[0]].append((float(r[1]), float(r[2]), r[3], r[4]))
    except ValueError: pass
def state_at(ses, t):
    for a, b, st, rpm in truth[ses]:
        if a <= t < b: return st, a, rpm
    return None, None, None
L = collections.defaultdict(dict)
for p in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", "tl2", "*.tsv"))):
    ses, link = os.path.basename(p)[:-4].rsplit(".", 1)
    for l in open(p):
        c = l.rstrip("\n").split("\t"); t = round(float(c[0]) / 5) * 5
        L[ses].setdefault(t, {})[link] = [[tuple(float(x) for x in cand.split(",")) for cand in col.split(";") if cand] for col in c[1:]]
quiet = collections.defaultdict(lambda: [[], [], []])
for ses, tl in L.items():
    for t, d in tl.items():
        st, a, _ = state_at(ses, t)
        if st in ("멈춤", "빈방", "멈춤*") and t - a >= 120:
            for pipes in d.values():
                for k in range(3):
                    if pipes[k]: m = max(pipes[k], key=lambda c: c[1]); quiet[ses[4:8]][k].append((m[1], m[2]))
def lines(day):
    out = []
    for k in range(3):
        q = np.array([x for d, v in quiet.items() if d != day and d > "1100" for x in v[k]]); out.append((np.percentile(q[:, 0], PCT_R), np.percentile(q[:, 1], PCT_T)))
    return out
tot = collections.defaultdict(collections.Counter); rows = []; rate_ok = collections.Counter(); sup_hist = collections.Counter()
for ses, tl in sorted(L.items()):
    day = ses[4:8]; ln = lines(day); ts = sorted(tl); last = -1e9; none = 0; out = {}; groups_at = {}
    for t in ts:
        cands = [(c[0], lk, PIPES[k], c[2]) for lk, pipes in tl[t].items() for k in range(3) if PIPES[k] in USE for c in pipes[k] if c[1] > ln[k][0]]
        cands.sort(); groups = []
        for c in cands:
            if groups and c[0] - groups[-1][-1][0] <= 1.5: groups[-1].append(c)
            else: groups.append([c])
        gs = [(float(np.median([c[0] for c in g])), len({(c[1], c[2]) for c in g}), max(c[3] for c in g), max(ln["ACP".index(c[2])][1] for c in g)) for g in groups]
        groups_at[t] = [g[0] for g in gs]
        best = None
        for rpm, sup, tail, tline in gs:
            pers = sum(any(abs(rpm - q) <= 1.5 for q in groups_at.get(t - k, [])) for k in (15, 30, 45))
            if (sup >= SUP or pers >= PERS) and tail > tline and (best is None or sup + pers > best[1]): best = (rpm, sup + pers, sup)
        if best: out[t] = ("호흡", best[0]); last = t; none = 0
        else:
            none += 1; out[t] = (("무호흡" if none >= GAP else "호흡") if t - last <= HOLD else "판정불가", 0)
        st, a, rpm = state_at(ses, t)
        if st:
            grp = "11월 전체" if day > "1100" else "10월 전체"
            for key in ((day, st), (grp, st)): tot[key][out[t][0]] += 1
            if st == "숨" and rpm and best: rate_ok[(day, abs(best[0] - float(rpm)) <= 1.5)] += 1
            if st in ("빈방", "움직임") and best and day < "1100": sup_hist[round(best[0])] += 1
    got, miss, notb = [], 0, 0
    for a, b, st, rpm in truth[ses]:
        if st in ("멈춤", "멈춤*") and b - a >= 15 and state_at(ses, a - 1)[0] == "숨":
            if out.get(round(a / 5) * 5 - 5, ("",))[0] != "호흡": notb += 1; continue
            k = [t for t in ts if a <= t < b + 15 and out[t][0] == "무호흡"]
            if k: got.append(k[0] - a)
            else: miss += 1
    if got or miss or notb: rows.append(f"   {day} 멈춤→무호흡 {len(got)}/{len(got)+miss+notb}" + (f", 지연 중앙 {np.median(got):.0f}초 최대 {max(got):.0f}초, 40초 안 {sum(x <= 40 for x in got)}" if got else "") + f" (직전에 호흡 아님 {notb}, 안 나옴 {miss})")
print(f"파이프 {USE} | 선 되풀이 {PCT_R:g}% 끝 {PCT_T:g}% | 호흡 후보: 지지 ≥ {SUP} 또는 이어짐 ≥ {PERS} | 무호흡까지 {GAP*5}초 | 기억 {HOLD:.0f}초")
for k in sorted(tot):
    c = tot[k]; n = sum(c.values()); extra = ""
    if k[1] == "숨" and (rate_ok[(k[0], True)] + rate_ok[(k[0], False)]): extra = f" | 호흡일 때 주기가 참값 {100*rate_ok[(k[0], True)]/(rate_ok[(k[0], True)]+rate_ok[(k[0], False)]):3.0f}%"
    print(f"   {k[0]:7s} {k[1]:4s} 갱신 {n:5d} | 호흡 {100*c['호흡']/n:3.0f}%  무호흡 {100*c['무호흡']/n:3.0f}%  판정불가 {100*c['판정불가']/n:3.0f}%{extra}")
print("\n".join(rows))
if sup_hist: print("   10월 빈방·움직임에서 호흡 후보가 된 주기(회/분: 갱신 수):", dict(sorted(sup_hist.items())))
