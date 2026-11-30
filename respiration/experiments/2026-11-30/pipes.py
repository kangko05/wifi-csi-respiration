"""처리별로, 60초 창에서 알려진 숨(인형 기록의 호흡수)이 보이는가.
창마다 그 처리가 낸 스펙트럼(6~42회/분)에서 가장 센 자리를 찾는다.
    맞음   그 자리가 참값 호흡수 ±1.5회/분 안인 창의 비율
    대조   그 자리가 가짜 호흡수(참값에서 7회/분 떨어진 자리) ±1.5 안인 창의 비율. 우연이면 맞음과 같다
    python pipes.py <세션> <스트림> [창 길이 초]
"""
import sys, csv, runpy, pathlib
import numpy as np
from scipy import signal
args = sys.argv[1:]; sys.argv = sys.argv[:1]
g = runpy.run_path(str(pathlib.Path(__file__).with_name("visible.py")))
load, common = g["load"], g["common"]
session, stream = args[:2]; WIN = float(args[2]) if len(args) > 2 else 60.0
FS = 20.0
def grid_of(t, x):
    gt = np.arange(0, t[-1], 1 / FS)
    return np.stack([np.interp(gt, t, x[:, j]) for j in range(x.shape[1])], 1)
def band(x, lo, hi):
    return signal.sosfiltfilt(signal.butter(3, [lo, hi], btype="bandpass", fs=FS, output="sos"), x - np.median(x, 0), axis=0)
def spec_sum(seg):
    seg = np.clip(seg, -5 * seg.std(0), 5 * seg.std(0)); seg = seg / (seg.std(0) + 1e-12)
    return (np.abs(np.fft.rfft(seg * np.hanning(len(seg))[:, None], n=4 * len(seg), axis=0)) ** 2).sum(1)
def spec_pca(seg, k=3):
    seg = np.clip(seg, -5 * seg.std(0), 5 * seg.std(0)); seg = (seg - seg.mean(0)) / (seg.std(0) + 1e-12)
    u, s, vt = np.linalg.svd(seg, full_matrices=False)
    P = np.abs(np.fft.rfft(u[:, :k] * np.hanning(len(seg))[:, None], n=4 * len(seg), axis=0)) ** 2
    return (P / np.median(P, 0)).max(1)
def spec_best(seg):
    """칸마다 따로 스펙트럼을 내고, 칸마다 자기 중앙값으로 나눈 뒤 칸 방향 최댓값."""
    seg = np.clip(seg, -5 * seg.std(0), 5 * seg.std(0))
    P = np.abs(np.fft.rfft(seg * np.hanning(len(seg))[:, None], n=4 * len(seg), axis=0)) ** 2
    return (P / np.median(P, 0)).max(1)
def build(t, h):
    """처리 이름 → (T, 열) 시계열."""
    amp = np.abs(h); out = {}
    a = grid_of(t, amp / amp.mean(1, keepdims=True))
    out["진폭 0.1~0.7 Hz(주기용)"] = band(a, 0.1, 0.7)
    out["진폭 0.05~3 Hz(파형용)"] = band(a, 0.05, 3.0)
    k = int(np.argmax(amp.mean(0)))
    r = h / (h[:, [k]] + 1e-9); r = np.delete(r, k, 1)
    ph = np.unwrap(np.angle(r), axis=0)
    out["가장 센 칸 기준 위상"] = band(grid_of(t, ph), 0.1, 0.7)
    prod = h[:, 1:] * np.conj(h[:, :-1]); out["이웃 칸 위상차"] = band(grid_of(t, np.unwrap(np.angle(prod), axis=0)), 0.1, 0.7)
    lag = 8; prod = h[:, lag:] * np.conj(h[:, :-lag]); out["8칸 떨어진 칸 위상차"] = band(grid_of(t, np.unwrap(np.angle(prod), axis=0)), 0.1, 0.7)
    # 패킷마다 공통 위상과 기울기를 뺀 위상
    x = np.arange(h.shape[1]) - h.shape[1] / 2; p = np.unwrap(np.angle(h), axis=1)
    A = np.c_[x, np.ones_like(x)]; coef = np.linalg.lstsq(A, p.T, rcond=None)[0]; res = p - (A @ coef).T
    out["기울기·공통 위상 뺀 위상"] = band(grid_of(t, res), 0.1, 0.7)
    out["기울기(지연) 자체"] = band(grid_of(t, coef[0][:, None]), 0.1, 0.7)
    rr = np.c_[r.real, r.imag]; out["가장 센 칸에 대한 복소수 비"] = band(grid_of(t, rr), 0.1, 0.7)
    return out
truth = [r for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t")]
score = {}
nwin = 0
for r in truth:
    if r[0] != session or r[3] != "숨" or not r[4] or float(r[2]) - float(r[1]) < 170: continue
    if nwin >= 260: break
    a, b, rpm = float(r[1]), min(float(r[2]), float(r[1]) + 300), float(r[4])
    try: t, h = load(f"{session}.{stream}", a + 10, b - 5)
    except Exception: continue
    ok = np.r_[True, np.diff(t) > 0]; t, h = t[ok], h[ok]
    if len(t) < 5000 or t[-1] < 120 or t[-1] > 400: continue
    live = np.abs(h).mean(0) > 0.05 * np.abs(h).mean(0).max(); h = h[:, live]
    fake = rpm + 7 if rpm + 7 <= 40 else rpm - 7
    n = int(WIN * FS)
    for name, x in build(t, h).items():
        for s in range(0, len(x) - n + 1, n // 2):
            seg = x[s:s + n]; f = np.fft.rfftfreq(4 * n, 1 / FS) * 60; m = (f >= 6) & (f <= 42)
            for how, fn in (("칸 합침", spec_sum), ("주성분 3", spec_pca), ("칸별 최대", spec_best)):
                if seg.shape[1] == 1 and how != "칸 합침": continue
                top = f[m][np.argmax(fn(seg)[m])]
                score.setdefault((name, how), []).append((abs(top - rpm) <= 1.5, abs(top - fake) <= 1.5))
    nwin += int((len(x) - n) // (n // 2) + 1)
print(f"{session[4:]} {stream}, 창 {WIN:g}초, 창 수 {nwin}")
for (name, how), v in score.items():
    v = np.array(v); print(f"   {name:24s} {how:8s} 맞음 {100*v[:,0].mean():3.0f}%   대조 {100*v[:,1].mean():3.0f}%")
