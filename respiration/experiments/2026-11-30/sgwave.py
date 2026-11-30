"""칸별 파형. 진폭 ÷ 패킷 평균, 100 Hz 격자, Savitzky-Golay 필터만(창 SGW초, 3차). 칸 합치기 없음."""
import sys, csv, runpy, pathlib
import numpy as np
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from scipy.signal import savgol_filter
for f in ("NanumGothic", "Noto Sans CJK KR", "NanumBarunGothic", "UnDotum"):
    if any(f in x.name for x in font_manager.fontManager.ttflist): plt.rcParams["font.family"] = f; break
plt.rcParams["axes.unicode_minus"] = False
args = sys.argv[1:]; sys.argv = sys.argv[:1]
g = runpy.run_path(str(pathlib.Path(__file__).with_name("visible.py")))
load, common = g["load"], g["common"]
session, stream, out = args[0], args[1], args[2]; SGW = float(args[3])
truth = [r for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t") if r[0] == session]
FS = 100.0
def get(a, b):
    t, h = load(f"{session}.{stream}", a, b); ok = np.r_[True, np.diff(t) > 0]; t, h = t[ok], h[ok]
    amp = np.abs(h); live = amp.mean(0) > 0.05 * amp.mean(0).max(); idx = np.flatnonzero(live); amp = amp[:, live]; amp = amp / amp.mean(1, keepdims=True)
    gt = np.arange(0, t[-1], 1 / FS); x = np.stack([np.interp(gt, t, amp[:, j]) for j in range(amp.shape[1])], 1)
    return gt, x, idx, len(t) / t[-1]
br = [r for r in truth if r[3] == "숨" and r[4] and float(r[2]) - float(r[1]) > 200][0]
st = [r for r in truth if r[3] in ("멈춤", "빈방") and float(r[2]) - float(r[1]) > 100][0]
fig, axs = plt.subplots(6, 2, figsize=(15, 13), sharex=True)
for col, (r, name) in enumerate(((br, f"숨 {br[4]}회/분"), (st, "멈춤"))):
    a = float(r[1]) + 90 if col == 0 else float(r[1]) + 50
    gt, x, idx, rate = get(a, a + 40)
    if col == 0:
        f = float(r[4]) / 60; n = len(x); P = np.abs(np.fft.rfft((x - x.mean(0)) * np.hanning(n)[:, None], axis=0)) ** 2; fr = np.fft.rfftfreq(n, 1 / FS)
        k = int(np.argmin(np.abs(fr - f))); band = (fr >= 0.1) & (fr <= 0.7); so = P[k - 1:k + 2].max(0) / np.median(P[band], 0)
        order = np.argsort(so)[::-1]; pick = list(order[:4]) + [order[len(order) // 2], order[-1]]
    for row, j in enumerate(pick):
        ax = axs[row, col]; y = savgol_filter(x[:, j], int(SGW * FS) // 2 * 2 + 1, 3); ax.plot(gt, y, lw=0.9, color="#1f4e79")
        if col == 0:
            for kk in np.arange(0, 40, 60 / float(r[4])): ax.axvline(kk, color="#c00000", lw=0.4, alpha=0.5)
        tag = f"칸 {idx[j]}" + (f", 솟음 {so[j]:.0f}" if col == 0 else "")
        ax.set_title(f"{name} | {tag} | 패킷 {rate:.0f}/초", fontsize=10, loc="left"); ax.grid(alpha=0.3)
        m = np.median(y); s = np.percentile(np.abs(y - m), 99.5); ax.set_ylim(m - 1.3 * s, m + 1.3 * s); ax.set_xlim(0, 40)
for ax in axs[-1]: ax.set_xlabel("초")
fig.suptitle(f"{session} {stream}: 칸별 진폭(÷ 패킷 평균), SG 필터만 (창 {SGW}초, 3차). 빨간 줄 간격 = 인형 주기", fontsize=12)
fig.tight_layout(); fig.savefig(out, dpi=95)
print(out, "숨 구간", br[1], br[4], "칸", [int(idx[j]) for j in pick])
