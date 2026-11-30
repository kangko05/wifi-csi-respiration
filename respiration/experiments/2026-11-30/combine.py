"""세 파이프 × 두 링크의 근거를 합쳐 5초마다 상태를 낸다. 전환 구간을 빼지 않고 센다.
근거(링크, 파이프) = 되풀이 > 선_되풀이[파이프] 그리고 끝 닮음 > 선_끝[파이프].
선은 날 하나를 빼고, 나머지 날의 숨 없는 구간(멈춤·빈방, 구간 시작 60초 뒤부터)에서 잡는다: 되풀이는 PCT_R%, 끝 닮음은 PCT_T%.
상태: 근거가 하나라도 있으면 호흡. 근거가 없고 최근 HOLD초 안에 호흡이었으면, 없는 갱신이 GAP번 이어진 때부터 무호흡(그 전은 호흡 유지).
      호흡을 본 적이 없거나 HOLD초가 지났으면 판정불가.
    python combine.py [쓸 파이프 예: ACP] [PCT_R] [PCT_T] [GAP] [HOLD]"""
import glob, os, csv, sys, collections
import numpy as np
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval"); import common
USE = sys.argv[1] if len(sys.argv) > 1 else "ACP"; PCT_R = float(sys.argv[2]) if len(sys.argv) > 2 else 99; PCT_T = float(sys.argv[3]) if len(sys.argv) > 3 else 90
GAP = int(sys.argv[4]) if len(sys.argv) > 4 else 2; HOLD = float(sys.argv[5]) if len(sys.argv) > 5 else 300
PIPES = "ACP"; truth = collections.defaultdict(list)
for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t"):
    try: truth[r[0]].append((float(r[1]), float(r[2]), r[3], r[4]))
    except ValueError: pass
def state_at(ses, t):
    for a, b, st, rpm in truth[ses]:
        if a <= t < b: return st, a
    return None, None
L = collections.defaultdict(dict)
for p in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", "tl", "*.tsv"))):
    ses, link = os.path.basename(p)[:-4].rsplit(".", 1)
    for l in open(p):
        c = l.split("\t"); t = round(float(c[0]) / 5) * 5
        L[ses].setdefault(t, {})[link] = np.array(c[1:], float).reshape(3, 3)   # 파이프 × (주기, 되풀이, 끝)
days = sorted({s[4:8] for s in L})
quiet = collections.defaultdict(list)
for ses, tl in L.items():
    for t, d in tl.items():
        st, a = state_at(ses, t)
        if st in ("멈춤", "빈방", "멈춤*") and t - a >= 60 + 60:
            for v in d.values(): quiet[ses[4:8]].append(v[:, 1:])
def lines(day):
    q = np.concatenate([np.array(v) for d, v in quiet.items() if d != day and d not in ("1020", "1021")])
    return np.percentile(q[:, :, 0], PCT_R, axis=0), np.percentile(q[:, :, 1], PCT_T, axis=0)
tot = collections.defaultdict(collections.Counter); rows = []; who = collections.Counter(); nb = 0
for ses, tl in sorted(L.items()):
    day = ses[4:8]; thr, tht = lines(day); ts = sorted(tl); last = -1e9; none = 0; out = {}
    for t in ts:
        ev = [(lk, PIPES[k]) for lk, v in tl[t].items() for k in range(3) if PIPES[k] in USE and v[k, 1] > thr[k] and v[k, 2] > tht[k]]
        if ev: out[t] = "호흡"; last = t; none = 0
        else:
            none += 1; out[t] = ("무호흡" if none >= GAP else "호흡") if t - last <= HOLD else "판정불가"
        st, a = state_at(ses, t)
        if st:
            tot[(day, st)][out[t]] += 1; tot[("전체" if day > "1100" else "10월", st)][out[t]] += 1
            if st == "숨" and day > "1100":
                nb += 1
                for e in set(ev): who[e] += 1
                if len({e[1] for e in ev}) == 1: who["그 파이프만: " + ev[0][1]] += 1
    got, miss, notb = [], 0, 0
    for a, b, st, rpm in truth[ses]:
        if st in ("멈춤", "멈춤*") and b - a >= 15 and state_at(ses, a - 1)[0] == "숨":
            if out.get(round(a / 5) * 5 - 5) != "호흡": notb += 1; continue
            k = [t for t in ts if a <= t < b + 15 and out[t] == "무호흡"]
            if k: got.append(k[0] - a)
            else: miss += 1
    if got or miss or notb: rows.append(f"   {day} 멈춤→무호흡 {len(got)}/{len(got)+miss+notb}" + (f", 지연 중앙 {np.median(got):.0f}초 최대 {max(got):.0f}초, 40초 안 {sum(x <= 40 for x in got)}" if got else "") + f" (직전에 호흡 아님 {notb}, 안 나옴 {miss})")
print(f"파이프 {USE}, 선: 되풀이 {PCT_R}% 끝 닮음 {PCT_T}% (다른 날의 숨 없는 구간), 무호흡까지 {GAP*5}초, 기억 {HOLD:.0f}초")
for k in sorted(tot):
    c = tot[k]; n = sum(c.values()); print(f"   {k[0]:4s} {k[1]:4s} 갱신 {n:5d} | 호흡 {100*c['호흡']/n:3.0f}%  무호흡 {100*c['무호흡']/n:3.0f}%  판정불가 {100*c['판정불가']/n:3.0f}%")
print("\n".join(rows))
print("   숨 구간에서 근거를 낸 비율(11월): " + "  ".join(f"{k if isinstance(k, str) else k[0] + ' ' + k[1]} {100*v/nb:.0f}%" for k, v in sorted(who.items(), key=lambda x: str(x[0]))))
