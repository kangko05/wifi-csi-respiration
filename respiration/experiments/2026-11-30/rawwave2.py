"""칸별 원래 파형, 이득 상태가 같은 패킷만(가장 흔한 agc·fft_gain 조합). 필터·스무딩·격자·칸 합치기 없음. 점 하나가 패킷 하나."""
import sys, csv
import numpy as np
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval"); import common
for f in ("NanumGothic", "Noto Sans CJK KR", "NanumBarunGothic", "UnDotum"):
    if any(f in x.name for x in font_manager.fontManager.ttflist): plt.rcParams["font.family"] = f; break
plt.rcParams["axes.unicode_minus"] = False
session, stream, out = sys.argv[1:4]; bins = [26, 10, 7, 0, 23, 31]
d = common.RAW / f"{session}.{stream}"; host = np.load(d / "host_time_ns.npy", mmap_mode="r")
def get(a, b):
    lo, hi = np.searchsorted(host, [int(a * 1e9), int(b * 1e9)])
    iq = np.asarray(np.load(d / "iq.npy", mmap_mode="r")[lo:hi]).astype(np.float32); amp = np.hypot(iq[..., 0], iq[..., 1])
    t = np.asarray(np.load(d / "board_time_us.npy", mmap_mode="r")[lo:hi]).astype(np.int64) / 1e6; t = t - t[0]
    agc = np.asarray(np.load(d / "agc.npy", mmap_mode="r")[lo:hi]).astype(int); fg = np.asarray(np.load(d / "fft_gain.npy", mmap_mode="r")[lo:hi]).astype(int)
    key = agc * 100 + fg; v, c = np.unique(key, return_counts=True); m = key == v[np.argmax(c)]
    live = amp.mean(0) > 0.05 * amp.mean(0).max(); idx = np.flatnonzero(live); n = amp[:, live] / amp[:, live].mean(1, keepdims=True)
    return t, n, idx, m, v[np.argmax(c)]
truth = [r for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t") if r[0] == session]
br = [r for r in truth if r[3] == "숨" and r[4] and float(r[2]) - float(r[1]) > 200][0]
st = [r for r in truth if r[3] in ("멈춤", "빈방") and float(r[2]) - float(r[1]) > 100][0]
fig, axs = plt.subplots(6, 2, figsize=(15, 13), sharex=True)
for col, (r, name, off) in enumerate(((br, f"숨 {br[4]}회/분", 90), (st, "멈춤", 50))):
    t, n, idx, m, key = get(float(r[1]) + off, float(r[1]) + off + 40)
    for row, b in enumerate(bins):
        j = int(np.flatnonzero(idx == b)[0]); ax = axs[row, col]
        ax.plot(t[m], n[m, j], ".", ms=2.5, color="#1f4e79")
        y = n[m, j]; med = np.median(y); s = np.percentile(np.abs(y - med), 99); ax.set_ylim(med - 1.4 * s, med + 1.4 * s); ax.grid(alpha=0.3)
        ax.set_title(f"{name} | 칸 {b} | agc {key // 100}, fft_gain {key % 100}인 패킷만 {m.sum()}/{len(m)}개", fontsize=10, loc="left")
        if col == 0:
            for k in np.arange(0, 40, 60 / float(r[4])): ax.axvline(k, color="#c00000", lw=0.4, alpha=0.5)
for ax in axs[-1]: ax.set_xlabel("초 (빨간 세로줄 간격 = 인형 주기)")
fig.suptitle(f"{session} {stream}: 칸별 원래 진폭(÷ 패킷 평균), 이득 상태가 같은 패킷만, 필터 없음", fontsize=12)
fig.tight_layout(); fig.savefig(out, dpi=95); print(out)
