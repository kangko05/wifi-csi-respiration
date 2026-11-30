"""후보마다 여러 값을 합쳐 '호흡인가' 점수를 내고(로지스틱 회귀, 날 하나를 빼고 나머지 날로 학습), 갱신마다 두 링크의 후보 중 최고 점수로 상태를 낸다.
학습 딱지: 숨 구간에서 참값 ±1.5회/분인 후보 = 호흡. 멈춤·빈방·움직임의 후보 전부와 숨 구간의 다른 주기(배음·절반 제외) = 호흡 아님. 구간 시작 65초 뒤부터.
선: 학습 날들의 숨 없는 갱신(멈춤·빈방·움직임)에서 갱신 최고 점수의 PCT%.
상태: 최고 점수 > 선이면 호흡. 아니고 최근 HOLD초 안에 호흡이었으면 GAP번째 갱신부터 무호흡. 그 밖은 판정불가. 전환 구간을 빼지 않고 센다.
    python ml.py <값 묶음: all | old21 | nomag | noac | 쉼표로 이름> [PCT 95] [GAP 2] [HOLD 300]     'base:<기록 이름>'을 주면 저장된 기존 판정 기록을 같은 채점기로 센다"""
import sys, os, csv, collections
import numpy as np
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval"); import common
A = sys.argv[1:] + [None] * 6; STABLE = float(A[5] or 0); TAILMIN = float(A[4] or 0); SET = A[0] or "all"; PCT = float(A[1] or 95); GAP = int(A[2] or 2); HOLD = float(A[3] or 300)
truth = collections.defaultdict(list)
for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t"):
    try: truth[r[0]].append((float(r[1]), float(r[2]), r[3], r[4]))
    except ValueError: pass
def state_at(ses, t):
    for a, b, st, rpm in truth[ses]:
        if a <= t < b: return st, a, rpm
    return None, None, None
def report(title, OUTS):
    """OUTS[ses] = {t(5초 격자): (상태, 호흡수)}"""
    tot = collections.defaultdict(collections.Counter); rows = []; rk = collections.Counter(); G = [0, 0, 0, []]
    for ses, out in sorted(OUTS.items()):
        day = ses[4:8]; ts = sorted(out)
        for t in ts:
            st, a, rpm = state_at(ses, t)
            if st:
                for key in ((day, st), ("11월" if day > "1100" else "10월", st)): tot[key][out[t][0]] += 1
                if st == "숨" and rpm and out[t][0] == "호흡" and out[t][1] > 0:
                    for key in (day, "11월" if day > "1100" else "10월"): rk[(key, abs(out[t][1] - float(rpm)) <= 1.5)] += 1
        got, miss, notb = [], 0, 0
        for a, b, st, rpm in truth[ses]:
            if st in ("멈춤", "멈춤*") and b - a >= 15 and state_at(ses, a - 1)[0] == "숨":
                if out.get(round(a / 5) * 5 - 5, ("",))[0] != "호흡": notb += 1; continue
                k = [t for t in ts if a <= t < b + 15 and out[t][0] == "무호흡"]
                if k: got.append(k[0] - a)
                else: miss += 1
        if got or miss or notb:
            rows.append(f"   {day} 멈춤→무호흡 {len(got)}/{len(got)+miss+notb}" + (f", 지연 중앙 {np.median(got):.0f}초 최대 {max(got):.0f}초, 40초 안 {sum(x <= 40 for x in got)}" if got else "") + f" (직전에 호흡 아님 {notb}, 안 나옴 {miss})")
            if day > "1100": G[0] += len(got); G[1] += notb; G[2] += miss; G[3] += got
    print(title)
    for k in sorted(tot):
        c = tot[k]; n = sum(c.values()); e = ""
        if k[1] == "숨" and rk[(k[0], True)] + rk[(k[0], False)]: e = f" | 호흡일 때 주기가 참값 {100*rk[(k[0], True)]/(rk[(k[0], True)]+rk[(k[0], False)]):3.0f}%"
        print(f"   {k[0]:5s} {k[1]:4s} 갱신 {n:5d} | 호흡 {100*c['호흡']/n:3.0f}%  무호흡 {100*c['무호흡']/n:3.0f}%  판정불가 {100*(n-c['호흡']-c['무호흡'])/n:3.0f}%{e}")
    print("\n".join(rows)); n = G[0] + G[1] + G[2]
    print(f"   11월 합계 멈춤→무호흡 {G[0]}/{n}, 40초 안 {sum(x <= 40 for x in G[3])}/{n}, 직전에 호흡 아님 {G[1]}, 안 나옴 {G[2]}\n")
if SET.startswith("base:"):
    sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval"); import score
    for link in ("r1n2", "r2n2"):
        OUTS = {}
        for p in sorted((common.OUT / SET[5:]).glob(f"*.{link}.tsv")):
            ses = p.stem.rsplit(".", 1)[0]
            if not ("demo" in ses or "lab" in ses): continue
            t, s, rate = score.load_ticks(p); OUTS[ses] = {round(a / 5) * 5: (b, c) for a, b, c in zip(t, s, rate)}
        report(f"[기존 판정 기록 {SET[5:]}] {link}", OUTS)
    sys.exit()
d = np.load(os.path.dirname(os.path.abspath(__file__)) + "/out/cands.npz"); X, names = d["X"], [str(x) for x in d["names"]]
ses, st, since, tr, T = d["ses"], d["state"], d["since"], d["truth_rpm"], np.round(d["t"] / 5) * 5; day = np.array([s[4:8] for s in ses]); rate = X[:, 0]
MAG = ["so", "ph_so", "depth"]; AC = [n for n in names if n[:2] in ("A_", "C_", "P_")]
cols = {"all": names[1:], "old21": names[1:21], "nomag": [n for n in names[1:] if n not in MAG], "noac": [n for n in names[1:] if n not in AC], "ac": AC}.get(SET) or SET.split(",")
if SET.startswith("-"): cols = [n for n in names[1:] if n not in SET[1:].split(",")]
J = [names.index(c) for c in cols]; F = X[:, J].copy()
for j, c in enumerate(cols):
    if c in ("so", "ph_so", "h2", "sub", "depth"): F[:, j] = np.log(np.clip(F[:, j], 1e-3, None))
ok = since >= 65
pos = ok & (st == "숨") & (np.abs(rate - tr) <= 1.5)
neg = ok & (np.isin(st, ["멈춤", "빈방", "멈춤*", "움직임"]) | ((st == "숨") & (np.abs(rate - tr) > 1.5) & (np.abs(rate - 2 * tr) > 2) & (np.abs(rate - tr / 2) > 1.5)))
def fit(Z, y, l2=1.0, it=40):
    w = np.zeros(Z.shape[1]); sw = np.where(y == 1, 0.5 / y.sum(), 0.5 / (1 - y).sum()) * len(y)
    for _ in range(it):
        p = 1 / (1 + np.exp(-Z @ w)); g = Z.T @ (sw * (p - y)) + l2 * np.r_[w[:-1], 0]; H = (Z * (sw * p * (1 - p))[:, None]).T @ Z + l2 * np.eye(len(w)); w -= np.linalg.solve(H, g)
    return w
score_all = np.full(len(X), np.nan); thr = {}; W = []
for dd in sorted(set(day)):
    trn = (day != dd) & (pos | neg); med = np.nanmedian(F[trn], 0); sd = np.nanstd(F[trn], 0) + 1e-9
    Z = lambda m: np.c_[(np.where(np.isfinite(F[m]), F[m], med) - med) / sd, np.ones(m.sum())]
    w = fit(Z(trn), pos[trn].astype(float)); W.append(w); score_all[day == dd] = Z(day == dd) @ w
    m = (day != dd) & ok & np.isin(st, ["멈춤", "빈방", "멈춤*", "움직임"]); s_trn = Z(m) @ w; key = np.char.add(ses[m], T[m].astype(str))
    best = collections.defaultdict(lambda: -1e9)
    for k, v in zip(key, s_trn): best[k] = max(best[k], v)
    thr[dd] = np.percentile(list(best.values()), PCT)
OUTS = {}
for s in sorted(set(ses)):
    m = ses == s; dd = s[4:8]; ticks = collections.defaultdict(lambda: (-1e9, 0.0))
    for t, v, r, tl in zip(T[m], score_all[m], rate[m], X[m, names.index('tail')]):
        if v > ticks[t][0] and (TAILMIN <= 0 or tl >= TAILMIN): ticks[t] = (v, r)
    out = {}; last = -1e9; none = 0; ev = {}; solid = False
    for t in sorted(ticks):
        ev[t] = ticks[t][0] > thr[dd]
        if ev[t]: out[t] = ("호흡", ticks[t][1]); last = t; none = 0
        else:
            none += 1
            if none == 1: solid = np.mean([ev.get(t - 5 * k, False) for k in range(1, 13)]) >= STABLE   # 놓치기 직전 60초 동안 호흡 근거가 있던 갱신의 비율
            if t - last > HOLD or not solid: out[t] = ("판정불가", 0)
            else: out[t] = ("무호흡" if none >= GAP else "호흡", 0)
    OUTS[s] = out
report(f"[합침] 값 {SET}({len(cols)}개) | 선 {PCT:g}% | 무호흡까지 {GAP*5}초 | 기억 {HOLD:.0f}초 | 끝÷최대 ≥ {TAILMIN:g}인 후보만 | 무호흡은 직전 60초의 {100*STABLE:.0f}% 이상이 호흡일 때만", OUTS)
w = np.mean(W, 0)[:-1]; o = np.argsort(-np.abs(w)); print("   가중치(표준화한 값 기준, 날 평균, 큰 순서): " + "  ".join(f"{cols[i]} {w[i]:+.2f}" for i in o[:14]))
if os.environ.get("MISS"):
    print("\n놓친 멈춤 직전 60초(12갱신): 링크마다 참값 주기 후보가 있던 갱신 수 / 그 점수가 선을 넘은 갱신 수 / 점수-선 중앙 / 그때 다른 주기 후보의 최고 점수-선 중앙")
    lk = d["link"]
    for s in sorted(set(ses)):
        if s[4:8] < "1100": continue
        for a, b, stt, rpm in truth[s]:
            if stt in ("멈춤", "멈춤*") and b - a >= 15 and state_at(s, a - 1)[0] == "숨" and OUTS[s].get(round(a / 5) * 5 - 5, ("",))[0] != "호흡":
                r0 = float(state_at(s, a - 1)[2]); line = f"   {s[4:8]} 멈춤 {a - min(x[0] for x in truth[s]):5.0f}초 참값 {r0:.0f}회"
                for L in ("r1n2", "r2n2"):
                    m = (ses == s) & (lk == L) & (T >= a - 60) & (T < a); hit = m & (np.abs(rate - r0) <= 1.5); oth = m & ~hit
                    best = collections.defaultdict(lambda: -9.0)
                    for t, v in zip(T[oth], score_all[oth]): best[t] = max(best[t], v)
                    sc = score_all[hit] - thr[s[4:8]]
                    line += f" | {L[:2]} {len(set(T[hit])):2d} / {(sc > 0).sum():2d} / {np.median(sc) if len(sc) else np.nan:+.1f} / {np.median(list(best.values())) - thr[s[4:8]] if best else np.nan:+.1f}"
                print(line)
