"""값 하나씩: 숨 후보 가운데 숨 아닌 후보 종류의 95% 선을 넘는(방향은 중앙값으로 정함) 비율. 숨은 전체와, 잘 안 보이는 링크 여섯(1102r1 1103r1 1113r1 1113r2 1118r1 1118r2)을 따로."""
import numpy as np, os
d = np.load(os.path.dirname(os.path.abspath(__file__)) + "/out/cands.npz"); X, names = d["X"], [str(x) for x in d["names"]]
day = np.array([s[4:8] for s in d["ses"]]); lk = np.array([a + b[:2] for a, b in zip(day, d["link"])]); st, since, tr = d["state"], d["since"], d["truth_rpm"]; rate = X[:, 0]
ok = since >= 65
br = ok & (st == "숨") & (np.abs(rate - tr) <= 1.5); weak = br & np.isin(lk, ["1102r1", "1103r1", "1113r1", "1113r2", "1118r1", "1118r2"])
neg = {"멈춤·빈방": ok & np.isin(st, ["멈춤", "빈방", "멈춤*"]) & ~((day < "1100") & (rate >= 21.5) & (rate <= 26)), "움직임": ok & (st == "움직임"),
       "10월23~24": ok & (day < "1100") & np.isin(st, ["빈방", "움직임"]) & (rate >= 21.5) & (rate <= 26), "숨구간 다른주기": ok & (st == "숨") & (np.abs(rate - tr) > 1.5) & (np.abs(rate - 2 * tr) > 2) & (np.abs(rate - tr / 2) > 1.5)}
print("후보 수: 숨", br.sum(), "안 보이는 링크의 숨", weak.sum(), {k: int(v.sum()) for k, v in neg.items()})
print(f"{'값':9s}" + "".join(f"{k:>22s}" for k in neg) + "    (숨 전체 % / 안 보이는 링크의 숨 %)")
for j, nm in enumerate(names[1:], 1):
    row = f"{nm:9s}"
    for k, m in neg.items():
        a, b, w = X[br, j], X[m, j], X[weak, j]; a, b, w = a[np.isfinite(a)], b[np.isfinite(b)], w[np.isfinite(w)]
        if np.median(a) >= np.median(b): th = np.percentile(b, 95); pa, pw = (a > th).mean(), (w > th).mean()
        else: th = np.percentile(b, 5); pa, pw = (a < th).mean(), (w < th).mean()
        row += f"{100*pa:14.0f} / {100*pw:3.0f}  "
    print(row)
