"""집 인형 녹화, 60초 창마다 칸별 솟음. 숨 구간: 참값 자리와 가짜 자리(참값+6회/분). 멈춤·빈집 구간: 가짜 자리 15회/분.
솟음 = 그 자리(±1칸) 세기 ÷ 6~42회/분 세기의 중앙값. 창은 60초, 30초씩 옮긴다. 진폭 ÷ 패킷 평균, 0.05~2 Hz."""
import sys, csv, runpy, pathlib
import numpy as np
from scipy import signal
args = sys.argv[1:]; sys.argv = sys.argv[:1]
g = runpy.run_path(str(pathlib.Path(__file__).with_name("visible.py")))
load, common = g["load"], g["common"]
truth = [r for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t")]
session, stream = args
FS = 10.0
def windows(t, amp):
    ok = np.r_[True, np.diff(t) > 0]; t, amp = t[ok], amp[ok]
    grid = np.arange(0, t[-1], 1 / FS)
    x = np.stack([np.interp(grid, t, amp[:, j]) for j in range(amp.shape[1])], 1)
    x = signal.sosfiltfilt(signal.butter(3, [0.05, 2.0], btype="bandpass", fs=FS, output="sos"), x - np.median(x, 0), axis=0)
    n = int(60 * FS)
    for s in range(0, len(x) - n + 1, n // 2):
        seg = x[s:s + n]; seg = np.clip(seg, -5 * seg.std(0), 5 * seg.std(0))
        P = np.abs(np.fft.rfft(seg * np.hanning(n)[:, None], axis=0)) ** 2
        yield np.fft.rfftfreq(n, 1 / FS) * 60, P
def hot(f, P, rpm):
    band = (f >= 6) & (f <= 42); i = int(np.argmin(np.abs(f - rpm)))
    so = P[i - 1:i + 2].max(0) / np.median(P[band], 0)
    return int((so >= 5).sum()), float(so.max()), float(P[i - 1:i + 2].max(0).sum() / np.median(P[band], 0).sum())
res = {"숨, 참값 자리": [], "숨, 가짜 자리": [], "멈춤·빈집, 가짜 자리": []}
for r in truth:
    if r[0] != session or float(r[2]) - float(r[1]) < 170: continue
    kind = "숨" if r[3] == "숨" and r[4] else "쉼" if r[3] in ("멈춤", "빈방", "멈춤*") else None
    if kind is None: continue
    key = "숨, 참값 자리" if kind == "숨" else "멈춤·빈집, 가짜 자리"
    if len(res[key]) >= 400: continue
    a, b = float(r[1]), min(float(r[2]), float(r[1]) + 300)
    try: t, h = load(f"{session}.{stream}", a + 10, b - 5)
    except Exception: continue
    if len(t) < 5000 or t[-1] < 120 or t[-1] > 400: continue
    amp = np.abs(h); live = amp.mean(0) > 0.05 * amp.mean(0).max(); amp = amp[:, live]; amp = amp / amp.mean(1, keepdims=True)
    for f, P in windows(t, amp):
        if kind == "숨":
            res["숨, 참값 자리"].append(hot(f, P, float(r[4]))); res["숨, 가짜 자리"].append(hot(f, P, float(r[4]) + 6))
        else:
            res[key].append(hot(f, P, 15.0))
print(f"{session[4:]} {stream} (60초 창)")
for k, v in res.items():
    if not v: continue
    n5 = np.array([x[0] for x in v]); mx = np.array([x[1] for x in v]); tot = np.array([x[2] for x in v])
    print(f"   {k:14s} 창 {len(v):4d} | 솟은 칸 1개 이상 {100*np.mean(n5>=1):3.0f}%  3개 이상 {100*np.mean(n5>=3):3.0f}%  6개 이상 {100*np.mean(n5>=6):3.0f}% | 가장 솟은 칸 중앙 {np.median(mx):4.1f} | 칸 합친 솟음 중앙 {np.median(tot):.1f}")
