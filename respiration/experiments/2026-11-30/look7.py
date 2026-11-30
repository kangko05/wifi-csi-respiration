"""회의실 5초 갱신 표. (1) 관찰: 끝자락 비율 = 마지막으로 온전한 주기가 끝난 뒤 창 끝까지의 시간 ÷ 후보 주기.
(2) 실사용처럼 셈: 전환 뒤 구간을 빼지 않는다. 두 링크를 같이 본다.
   호흡 근거(링크) = 이 갱신의 자리가 30·60·90초 전 갱신의 자리 중 2개 이상과 ±1.5 안 그리고 끝자락 비율 < TAIL
   상태 = 어느 링크든 호흡 근거가 있으면 호흡. 직전 HOLD초 안에 호흡이었고 지금 근거가 없으면 무호흡. 그 밖은 모름."""
import glob, os, csv, sys, collections
import numpy as np
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval")
import common
TAIL = float(sys.argv[1]) if len(sys.argv) > 1 else 2.0
truth = collections.defaultdict(list)
for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t"):
    try: truth[r[0]].append((float(r[1]), float(r[2]), r[3], r[4]))
    except ValueError: pass
def state_at(ses, t):
    for a, b, st, rpm in truth[ses]:
        if a <= t < b: return st, a, rpm
    return None, None, None
L = collections.defaultdict(dict)
for p in sorted(glob.glob("*.tsv")):
    ses, link = os.path.basename(p)[:-4].rsplit(".", 1)
    for l in open(p):
        c = l.split("\t"); t = round(float(c[0]) / 5) * 5
        L[ses].setdefault(t, {})[link] = (float(c[1]), float(c[-1]) / (60 / float(c[1])), float(c[10]))
print("(1) 끝자락 비율(주기 몇 개째 안 오는가) 중앙[25,75], 두 링크 중 작은 쪽")
obs = collections.defaultdict(list)
for ses, tl in L.items():
    for t, d in tl.items():
        st, a, rpm = state_at(ses, t)
        if st is None: continue
        v = min(x[1] for x in d.values())
        if st == "숨" and t - a >= 60: obs["숨 (구간 시작 60초 뒤부터)"].append(v)
        if st in ("멈춤", "빈방", "멈춤*"):
            pst, _, _ = state_at(ses, a - 1)
            if pst == "숨":
                for k in (5, 10, 15, 20, 30, 40, 60):
                    if abs((t - a) - k) < 2.5: obs[f"멈춘 뒤 {k:2d}초"].append(v)
            if t - a >= 90: obs["멈춤·빈방 90초 뒤부터"].append(v)
for k in sorted(obs): v = np.array(obs[k]); print(f"   {k:22s} n={len(v):4d}  {np.median(v):4.1f} [{np.percentile(v,25):.1f}, {np.percentile(v,75):.1f}]   2 넘음 {100*np.mean(v>=2):3.0f}%  3 넘음 {100*np.mean(v>=3):3.0f}%")
print(f"(2) 실사용처럼 센 것, 끝자락 문턱 {TAIL} 주기, 전환 구간 포함")
for HOLD in (120,):
    tot = collections.defaultdict(collections.Counter); delays = collections.defaultdict(list); miss = collections.Counter(); first = collections.defaultdict(list)
    for ses, tl in sorted(L.items()):
        ts = sorted(tl); last_b = -1e9; out = {}
        for t in ts:
            ev = False
            for link, (rpm, tail, run) in tl[t].items():
                prev = [tl[t - k][link][0] for k in (30, 60, 90) if t - k in tl and link in tl[t - k]]
                if len(prev) == 3 and sum(abs(q - rpm) <= 1.5 for q in prev) >= 2 and tail < TAIL: ev = True
            if ev: out[t] = "호흡"; last_b = t
            elif t - last_b <= HOLD: out[t] = "무호흡"
            else: out[t] = "모름"
            st, a, rpm = state_at(ses, t)
            if st: tot[(ses[4:8], st)][out[t]] += 1
        for a, b, st, rpm in truth[ses]:
            if st in ("멈춤", "멈춤*") and b - a >= 15 and state_at(ses, a - 1)[0] == "숨":
                was = out.get(round(a / 5) * 5 - 5)
                k = [t for t in ts if a <= t < b + 15 and out[t] == "무호흡"]
                if was != "호흡": miss[ses[4:8] + " 직전에 호흡 아님"] += 1
                elif k: delays[ses[4:8]].append(k[0] - a)
                else: miss[ses[4:8] + " 무호흡 안 나옴"] += 1
            if st == "숨" and b - a >= 100 and state_at(ses, a - 1)[0] in ("멈춤", "빈방", "멈춤*", None):
                k = [t for t in ts if a <= t < b and out[t] == "호흡"]; first[ses[4:8]].append(k[0] - a if k else np.inf)
    for k in sorted(tot):
        c = tot[k]; n = sum(c.values()); print(f"   {k[0]} {k[1]:4s} 갱신 {n:5d} | 호흡 {100*c['호흡']/n:3.0f}%  무호흡 {100*c['무호흡']/n:3.0f}%  모름 {100*c['모름']/n:3.0f}%")
    for d in sorted(set(list(delays) + [m[:4] for m in miss])):
        v = delays.get(d, []); print(f"   {d} 멈춤→무호흡: 잡음 {len(v)}번" + (f", 지연 중앙 {np.median(v):.0f}초 최대 {max(v):.0f}초, 40초 안 {sum(x<=40 for x in v)}번" if v else "") + "  | " + ", ".join(f"{m[5:]} {n}번" for m, n in miss.items() if m[:4] == d))
    for d in sorted(first): v = np.array(first[d]); print(f"   {d} 숨 시작→호흡: {np.isfinite(v).sum()}/{len(v)}번, 지연 중앙 {np.median(v[np.isfinite(v)]) if np.isfinite(v).any() else float('nan'):.0f}초")
