"""서보 위치 기록(doll.jsonl의 smp)과 CSI를 같은 시간축에 놓는다. 숨 구간 하나를 서보의 실제 주기 경계로 접는다.
CSI 쪽: (가) 진폭 칸(÷ 패킷 평균)  (나) CIR 탭 8개의 실수·허수·크기. 둘 다 SG(0.31초, 3차)만.
접기: 서보가 바닥에서 올라가기 시작한 시각들을 주기 경계로 삼고, 주기마다 0~1로 늘여 같은 위치끼리 평균한다."""
import sys, json, csv, runpy, pathlib
import numpy as np
from scipy.signal import savgol_filter
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
from matplotlib import font_manager
for f in ("NanumGothic", "Noto Sans CJK KR"):
    if any(f in x.name for x in font_manager.fontManager.ttflist): plt.rcParams["font.family"] = f; break
plt.rcParams["axes.unicode_minus"] = False
args = sys.argv[1:]; sys.argv = sys.argv[:1]
g = runpy.run_path(str(pathlib.Path(__file__).with_name("visible.py"))); load, common = g["load"], g["common"]
session, stream, want = args[0], args[1], args[2:]   # want: 깊이, 호흡수
ts, v2, v3 = [], [], []
for l in open(f"/mnt/tank/wifi-csi/recordings/{session}/doll.jsonl"):
    d = json.loads(l); st = d.get("status")
    if not st or "t1" not in d: continue
    off = d["t1"] - st["now"] / 1000
    for s in st.get("smp", []): ts.append(off + s[1] / 1000); v2.append(s[2]); v3.append(s[3])
ts = np.array(ts); o = np.argsort(ts); ts, v2, v3 = ts[o], np.array(v2, float)[o], np.array(v3, float)[o]
truth = [r for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t") if r[0] == session and r[3] == "숨" and r[4]]
truth = [r for r in truth if want[0] in r[5] and abs(float(r[4]) - float(want[1])) < 0.5 and float(r[2]) - float(r[1]) >= 150]
print("서보 표본", len(ts), "열2 범위", v2.min(), v2.max(), "열3 범위", v3.min(), v3.max(), "| 맞는 숨 구간", len(truth))
FS, NB = 100.0, 50
acc = {}
for r in truth[:6]:
    a, b = float(r[1]) + 5, min(float(r[2]) - 2, float(r[1]) + 300)
    m = (ts >= a) & (ts <= b); st_, sv = ts[m], (v3[m] if np.ptp(v3[m]) > 0 else v2[m])
    if len(st_) < 500: continue
    lo = sv.min() + 0.05 * np.ptp(sv); up = np.flatnonzero((sv[:-1] <= lo) & (sv[1:] > lo)); starts = st_[up]
    starts = starts[np.r_[True, np.diff(starts) > 1.5]]
    t, h = load(f"{session}.{stream}", a, b); host = np.load(common.RAW / f"{session}.{stream}" / "host_time_ns.npy", mmap_mode="r")
    i0 = np.searchsorted(host, int(a * 1e9)); th = np.asarray(host[i0:i0 + len(t)]) / 1e9
    ok = np.r_[True, np.diff(t) > 0]; t, h, th = t[ok], h[ok], th[ok]
    tt = th[0] + t   # 보드 시각 간격 + host 시작 시각
    live = np.abs(h).mean(0) > 0.05 * np.abs(h).mean(0).max(); hh = h[:, live]
    amp = np.abs(hh); amp = amp / amp.mean(1, keepdims=True)
    xb = np.arange(hh.shape[1]) - hh.shape[1] / 2; p = np.unwrap(np.angle(hh), axis=1); A = np.c_[xb, np.ones_like(xb)]
    coef = np.linalg.lstsq(A, p.T, rcond=None)[0]; hc = hh * np.exp(-1j * (A @ coef).T)
    cir = np.fft.ifft(hc, n=64, axis=1); taps = cir[:, [0, 1, 2, 3, 4, 63, 62, 61]]; cx = np.c_[taps.real, taps.imag, np.abs(taps)] / np.abs(cir[:, 0]).mean()
    gt = np.arange(tt[0], tt[-1], 1 / FS)
    def prep(x): return savgol_filter(np.stack([np.interp(gt, tt, x[:, j]) for j in range(x.shape[1])], 1), 31, 3, axis=0)
    series = {"진폭 칸": prep(amp), "CIR 탭": prep(cx), "서보": np.interp(gt, st_, sv)[:, None]}
    for name, x in series.items():
        rows = []
        for s0, s1 in zip(starts[:-1], starts[1:]):
            if not (0.6 < (s1 - s0) * float(r[4]) / 60 < 1.4) or s0 < gt[0] or s1 > gt[-1]: continue
            i, j = np.searchsorted(gt, [s0, s1]); seg = x[i:j]; ph = np.linspace(0, 1, len(seg), endpoint=False)
            rows.append(np.stack([np.interp(np.arange(NB) / NB, ph, seg[:, k] - seg[:, k].mean()) for k in range(seg.shape[1])], 1))
        if rows: acc.setdefault(name, []).extend(rows)
if not acc: sys.exit("접을 주기가 없다")
def shape(y):
    y = np.roll(y, -int(np.argmin(y))); u = (y - y.min()) / (np.ptp(y) + 1e-12); hi = int(np.argmax(u)); up, dn = u[:hi + 1], u[hi:]
    tu = (np.argmax(up >= 0.9) - np.argmax(up >= 0.1)) / NB; td = ((np.argmax(dn <= 0.1) if (dn <= 0.1).any() else len(dn)) - np.argmax(dn <= 0.9)) / NB
    return tu, td
fig, axs = plt.subplots(1, 3, figsize=(16, 4.6)); xx = np.arange(2 * NB) / NB
for ax, name in zip(axs, ("서보", "진폭 칸", "CIR 탭")):
    c = np.array(acc[name]); mean = c.mean(0); n = len(c)
    snr = mean.var(0) / (c.var(0).mean(0) / n + 1e-18)   # 접은 모양의 분산 ÷ 평균의 오차 분산
    top = np.argsort(snr)[::-1][:5]
    for k in top:
        y = mean[:, k]; y = y / (np.abs(y).max() + 1e-12)
        if name != "서보" and np.corrcoef(y, np.array(acc["서보"]).mean(0)[:, 0])[0, 1] < 0: y = -y
        ax.plot(xx, np.r_[y, y], lw=1.1, label=f"{k} (또렷함 {snr[k]:.0f})")
        tu, td = shape(y); print(f"  {name} {k:2d}: 또렷함 {snr[k]:6.1f}  오름 {tu:.2f}  내림 {td:.2f}  주기 수 {n}")
    ax.set_title(f"{name} (주기 {n}개 접음)"); ax.grid(alpha=0.3); ax.legend(fontsize=7); ax.set_xlabel("서보 주기 (두 번 이어 그림, 0 = 올라가기 시작)")
fig.suptitle(f"{session} {stream} {' '.join(want)}회/분: 서보 위치와 CSI를 서보 주기로 접음. SG 0.31초만, 칸·탭 따로"); fig.tight_layout()
out = pathlib.Path(__file__).parent / "out" / f"servo_{session[4:8]}_{stream}_{want[0]}_{want[1]}.png"; fig.savefig(out, dpi=90); print(out)
