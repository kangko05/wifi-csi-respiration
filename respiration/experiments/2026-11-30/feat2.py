"""회의실 녹화, 60초 창마다 진폭 스펙트럼의 가장 센 자리(후보) 하나에 대해 파형 특징을 잰다.
주기는 좁은 대역(0.1~0.7 Hz)으로 찾고, 파형은 넓은 대역(0.05~3 Hz)으로 살린 뒤 잰다. 거르기는 창 안에서만.
칸을 합치는 무게: 좁은 대역에서 칸마다 후보 주파수 성분의 복소수 값. 실수부 부호와 크기로 넓은 대역 칸들을 더한다(파형 하나).
특징(전부 시간 또는 비율):
  rise    한 주기 안에서 골→마루 시간 ÷ 주기 (주기마다, 중앙값). 0.5에서 먼 쪽으로 접지 않고 |rise-0.5|도 같이
  pcv     주기 길이의 표준편차 ÷ 평균
  acv     마루-골 폭의 표준편차 ÷ 평균
  h2, h3  파형 스펙트럼에서 2배·3배 주파수 세기 ÷ 기본 주파수 세기
  run     주기가 후보 주기 ±30% 안에 든 주기들이 차지한 시간 ÷ 창 길이
  bins    후보 자리 솟음이 3 이상인 칸 ÷ 전체 칸
  inph    칸들의 후보 성분 위상이 한쪽(±45도)이나 그 반대쪽에 모인 칸 ÷ 전체 칸 (세기 무게)
"""
import sys, csv, runpy, pathlib
import numpy as np
from scipy import signal
args = sys.argv[1:]; sys.argv = sys.argv[:1]
g = runpy.run_path(str(pathlib.Path(__file__).with_name("visible.py")))
load, common = g["load"], g["common"]
session, stream = args[:2]
FS, WIN = 20.0, 60.0; N = int(WIN * FS)
NARROW = signal.butter(3, [0.1, 0.7], btype="bandpass", fs=FS, output="sos")
WIDE = signal.butter(3, [0.05, 3.0], btype="bandpass", fs=FS, output="sos")
F = np.fft.rfftfreq(4 * N, 1 / FS) * 60; M = (F >= 6) & (F <= 42)
def grid_of(t, x):
    gt = np.arange(0, t[-1], 1 / FS)
    return np.stack([np.interp(gt, t, x[:, j]) for j in range(x.shape[1])], 1)
def one(seg):
    nb = signal.sosfiltfilt(NARROW, seg - np.median(seg, 0), axis=0)
    sd = nb.std(0) + 1e-12; nbn = np.clip(nb, -5 * sd, 5 * sd) / sd
    S = np.fft.rfft(nbn * np.hanning(N)[:, None], n=4 * N, axis=0); P = np.abs(S) ** 2
    tot = P.sum(1)[M]; i = int(np.argmax(tot)); k = np.flatnonzero(M)[i]; rpm = F[k]; so = tot[i] / np.median(tot)
    c = S[k]; ref = np.angle((c ** 2).sum()) / 2; rot = c * np.exp(-1j * ref)
    w = rot.real / sd
    per_bin = P[k] / np.median(P[M], 0); bins = float((per_bin >= 3).mean())
    ang = np.abs(np.angle(rot)); near = (ang < np.pi / 4) | (ang > 3 * np.pi / 4); inph = float((np.abs(c)[near]).sum() / np.abs(c).sum())
    wb = signal.sosfiltfilt(WIDE, seg - np.median(seg, 0), axis=0); wave = wb @ w; wave = wave / (wave.std() + 1e-12)
    W = np.abs(np.fft.rfft(wave * np.hanning(N), n=4 * N)) ** 2
    def at(m): j = int(np.argmin(np.abs(F - m * rpm))); return W[max(j - 3, 0):j + 4].max()
    h2, h3 = at(2) / at(1), at(3) / at(1)
    T = 60 / rpm * FS
    sm = signal.sosfiltfilt(signal.butter(2, min(3.5 * rpm / 60, 2.9), fs=FS, output="sos"), wave)
    pk, _ = signal.find_peaks(sm, distance=max(int(0.5 * T), 1), prominence=0.3)
    tr, _ = signal.find_peaks(-sm, distance=max(int(0.5 * T), 1), prominence=0.3)
    rise, per, amp = [], [], []
    for a, b in zip(tr[:-1], tr[1:]):
        p = pk[(pk > a) & (pk < b)]
        if len(p) != 1: continue
        L = b - a; per.append(L)
        if 0.7 * T <= L <= 1.3 * T: rise.append((p[0] - a) / L); amp.append(sm[p[0]] - (sm[a] + sm[b]) / 2)
    per = np.array(per, float); good = per[(per >= 0.7 * T) & (per <= 1.3 * T)]
    ends = [b for a, b in zip(tr[:-1], tr[1:]) if 0.7 * T <= b - a <= 1.3 * T and len(pk[(pk > a) & (pk < b)]) == 1]
    tail = (N - max(ends)) / FS if ends else WIN
    if len(good) < 3: return rpm, so, [np.nan] * 5 + [h2, h3, good.sum() / N, bins, inph, tail]
    return rpm, so, [float(np.median(rise)), abs(float(np.median(rise)) - 0.5), float(np.std(rise)), good.std() / good.mean(), np.std(amp) / np.mean(amp), h2, h3, good.sum() / N, bins, inph, tail]
truth = [r for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t") if r[0] == session]
out = pathlib.Path(__file__).parent / "out" / "feat2"; out.mkdir(parents=True, exist_ok=True)
t0 = min(float(r[1]) for r in truth); t1 = max(float(r[2]) for r in truth)
HOP = int(5 * FS)
with open(out / f"{session}.{stream}.tsv", "w") as fo:
    for c0 in np.arange(t0, t1 - 70, 300):
        c1 = min(t1, c0 + 300 + WIN)
        try: t, h = load(f"{session}.{stream}", c0, c1)
        except Exception: continue
        ok = np.r_[True, np.diff(t) > 0]; t, h = t[ok], h[ok]
        if len(t) < 3000 or t[-1] < 65 or t[-1] > 400 or np.diff(t).max() > 2: continue
        amp = np.abs(h); live = amp.mean(0) > 0.05 * amp.mean(0).max(); amp = amp[:, live]
        x = grid_of(t, amp / amp.mean(1, keepdims=True))
        for s in range(0, len(x) - N + 1, HOP):
            if s >= 300 * FS: break
            rpm, so, f = one(x[s:s + N])
            fo.write("\t".join([f"{c0 + s / FS + WIN:.1f}", f"{rpm:.1f}", f"{so:.1f}"] + [f"{v:.3f}" for v in f]) + "\n")
