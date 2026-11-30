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
    """자리, 솟음, 끝 닮음(창 끝 두 주기와 그 앞 두 주기·네 주기 앞의 상관), 가운데 닮음(창 한가운데서 같은 값)."""
    nb = signal.sosfiltfilt(NARROW, seg - np.median(seg, 0), axis=0)
    sd = nb.std(0) + 1e-12; nbn = np.clip(nb, -5 * sd, 5 * sd) / sd
    S = np.fft.rfft(nbn * np.hanning(N)[:, None], n=4 * N, axis=0); P = np.abs(S) ** 2
    tot = P.sum(1)[M]; i = int(np.argmax(tot)); k = np.flatnonzero(M)[i]; rpm = F[k]; so = tot[i] / np.median(tot)
    c = S[k]; ref = np.angle((c ** 2).sum()) / 2; w = (c * np.exp(-1j * ref)).real
    wave = nbn @ w
    T2 = int(round(2 * 60 / rpm * FS))
    def sim(end):
        x = wave[end - T2:end]; out = []
        for m in (1, 2):
            y = wave[end - (m + 1) * T2:end - m * T2]
            if len(y) == T2 and len(x) == T2: out.append(np.corrcoef(x, y)[0, 1])
        return float(np.mean(out)) if out else np.nan
    return rpm, so, [sim(N), sim(N - T2), sim(N // 2 + T2)]
truth = [r for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t") if r[0] == session]
out = pathlib.Path(__file__).parent / "out" / "feat3"; out.mkdir(parents=True, exist_ok=True)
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
