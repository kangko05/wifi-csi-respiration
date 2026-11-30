"""특징을 하나씩, 그리고 합쳐서: 날 하나를 빼고 나머지 날로 기준을 잡아 뺀 날에 적용한다(크기인 솟음은 따로 표시).
숨 = 숨 구간의 창 전부(자리가 맞든 틀리든. 실사용에서는 참값을 모른다). 숨 아님 = 멈춤·빈방, 움직임, 10월 23~24회/분."""
import glob, os, collections
import numpy as np
NAMES = ["so", "rise", "ar", "rise_sd", "pcv", "acv", "h2", "h3", "run", "bins", "inph"]
R = []
for p in sorted(glob.glob("*.tsv")):
    rec = os.path.basename(p)[:-4]; day = rec[4:8]; link = rec.rsplit(".", 1)[1]
    for l in open(p):
        c = l.rstrip("\n").split("\t"); st, rpm = c[2], float(c[4]); f = [float(c[5])] + [float(x) for x in c[6:]]
        if st == "숨" and c[3]: k = "숨"
        elif day in ("1020", "1021") and 21.5 <= rpm <= 26 and st != "숨": k = "24회/분"
        elif st in ("멈춤", "빈방", "멈춤*", "멈춤?"): k = "멈춤·빈방"
        elif st == "움직임": k = "움직임"
        else: continue
        R.append((day, link, k, f))
X = np.array([r[3] for r in R]); X = np.where(np.isnan(X), np.nanmedian(X, 0), X)
day = np.array([r[0] for r in R]); kind = np.array([r[2] for r in R]); y = kind == "숨"
days = sorted(set(day))
def fit(Xa, ya):
    mu, sd = Xa.mean(0), Xa.std(0) + 1e-9; Z = (Xa - mu) / sd; w = np.zeros(Z.shape[1]); b = 0.0
    for _ in range(400):
        p = 1 / (1 + np.exp(-(Z @ w + b))); g = Z.T @ (p - ya) / len(ya) + 0.01 * w; w -= 0.5 * g; b -= 0.5 * (p - ya).mean()
    return lambda Xb: ((Xb - mu) / sd) @ w + b, w
def lodo(cols):
    s = np.zeros(len(y))
    for d in days:
        te = day == d; tr = ~te
        if y[tr].all() or not y[tr].any(): continue
        f, _ = fit(X[tr][:, cols], y[tr].astype(float)); s[te] = f(X[te][:, cols])
    return s
def report(name, s):
    out = [f"{name:22s}"]
    for k in ("숨", "멈춤·빈방", "움직임", "24회/분"):
        m = kind == k; out.append(f"{k} {100*np.mean(s[m] > 0):3.0f}%")
    print("  " + "  ".join(out))
print("날 하나 빼고 잡은 기준으로 '숨'이라 한 창의 비율 (숨은 높아야, 나머지는 낮아야)")
for j, n in enumerate(NAMES): report(n + (" (크기)" if n == "so" else ""), lodo([j]))
tr_ = [NAMES.index(n) for n in ("pcv", "acv", "h2", "run", "bins", "inph", "rise_sd")]
s_all = lodo(tr_); report("시간·비율 7개 합침", s_all)
s_so = lodo(tr_ + [0]); report("7개 + 솟음", s_so)
print("날별, 시간·비율 7개 합침: 숨 / 멈춤·빈방 / 움직임 / 24회/분 에서 '숨'이라 한 비율 (창 수)")
for d in days:
    row = []
    for k in ("숨", "멈춤·빈방", "움직임", "24회/분"):
        m = (day == d) & (kind == k); row.append(f"{100*np.mean(s_all[m] > 0):3.0f}% ({m.sum()})" if m.any() else "   -    ")
    print("  ", d, "  ".join(row))
