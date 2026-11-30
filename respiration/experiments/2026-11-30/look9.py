"""끝 닮음으로 실사용처럼 센다. 전환 구간을 빼지 않는다. 두 링크를 같이 본다.
근거 = 어느 링크든 끝 닮음 > TH.   호흡 = 지금 근거 있음.
무호흡 = 최근 HOLD초 안에 호흡이었고, 근거 없는 갱신이 연달아 GAP번.   모름 = 그 밖(호흡을 본 적 없거나 오래 전)."""
import glob, os, csv, sys, collections
import numpy as np
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval")
import common
TH, GAP, HOLD = float(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
truth = collections.defaultdict(list)
for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t"):
    try: truth[r[0]].append((float(r[1]), float(r[2]), r[3], r[4]))
    except ValueError: pass
def state_at(ses, t):
    for a, b, st, rpm in truth[ses]:
        if a <= t < b: return st
    return None
L = collections.defaultdict(dict)
for p in sorted(glob.glob("*.tsv")):
    ses, link = os.path.basename(p)[:-4].rsplit(".", 1)
    for l in open(p):
        c = l.split("\t"); L[ses].setdefault(round(float(c[0]) / 5) * 5, {})[link] = float(c[3])
tot = collections.defaultdict(collections.Counter); rows = []
for ses, tl in sorted(L.items()):
    ts = sorted(tl); last = -1e9; none = 0; out = {}
    for t in ts:
        ev = any(v > TH for v in tl[t].values() if not np.isnan(v))
        if ev: out[t] = "호흡"; last = t; none = 0
        else:
            none += 1
            out[t] = "무호흡" if (t - last <= HOLD and none >= GAP) else ("호흡" if t - last <= HOLD else "모름")
        st = state_at(ses, t)
        if st: tot[(ses[4:8], st)][out[t]] += 1; tot[("전체", st)][out[t]] += 1
    d = ses[4:8]; got = []; miss = 0; nb = 0; fb = []
    for a, b, st, rpm in truth[ses]:
        if st in ("멈춤", "멈춤*") and b - a >= 15 and state_at(ses, a - 1) == "숨":
            if out.get(round(a / 5) * 5 - 5) != "호흡": nb += 1; continue
            k = [t for t in ts if a <= t < b + 15 and out[t] == "무호흡"]
            if k: got.append(k[0] - a)
            else: miss += 1
        if st == "숨" and b - a >= 100:
            k = [t for t in ts if a + 0 <= t < b and tl[t] and any(v > TH for v in tl[t].values() if not np.isnan(v))]
            fb.append(k[0] - a if k else np.inf)
    fb = np.array(fb)
    rows.append(f"   {d} 멈춤→무호흡 {len(got)}/{len(got)+miss+nb}번" + (f" 지연 중앙 {np.median(got):.0f}초 최대 {max(got):.0f}초, 40초 안 {sum(x<=40 for x in got)}번" if got else "") + f" (직전에 호흡 아님 {nb}, 안 나옴 {miss})" + (f" | 숨 구간에서 호흡 한 번이라도 {np.isfinite(fb).sum()}/{len(fb)}" if len(fb) else ""))
print(f"끝 닮음 > {TH}, 근거 없는 갱신 {GAP}번 연달아(={GAP*5}초), 호흡 기억 {HOLD:.0f}초")
for k in sorted(tot):
    c = tot[k]; n = sum(c.values()); print(f"   {k[0]} {k[1]:4s} 갱신 {n:5d} | 호흡 {100*c['호흡']/n:3.0f}%  무호흡 {100*c['무호흡']/n:3.0f}%  모름 {100*c['모름']/n:3.0f}%")
print("\n".join(rows))
