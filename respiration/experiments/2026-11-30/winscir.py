"""창(60초, 30초씩 옮김)마다, 처리마다: 스펙트럼(6~42회/분)에서 가장 센 자리와 그 솟음, 참값 자리의 솟음을 적는다.
거르기는 창을 자른 뒤 창 안에서만 한다(실사용과 같게, 창 밖을 보지 않는다).
    python wins.py <세션> <스트림>  →  out/wins/<세션>.<스트림>.tsv
열: 구간 시작, 창 시작, 상태, 참값 호흡수, 자리, 처리, 가장 센 자리(회/분), 그 솟음(자리 세기 ÷ 대역 중앙값), 참값 자리 솟음, 둘째 자리, 둘째 솟음
"""
import sys, csv, runpy, pathlib
import numpy as np
from scipy import signal
args = sys.argv[1:]; sys.argv = sys.argv[:1]
g = runpy.run_path(str(pathlib.Path(__file__).with_name("visible.py")))
load, common = g["load"], g["common"]
session, stream = args[:2]
FS, WIN = 20.0, 60.0
N = int(WIN * FS)
SOS = signal.butter(3, [0.1, 0.7], btype="bandpass", fs=FS, output="sos")
F = np.fft.rfftfreq(4 * N, 1 / FS) * 60; M = (F >= 6) & (F <= 42)
def grid_of(t, x):
    gt = np.arange(0, t[-1], 1 / FS)
    return np.stack([np.interp(gt, t, x[:, j]) for j in range(x.shape[1])], 1)
def spec(seg):
    seg = signal.sosfiltfilt(SOS, seg - np.median(seg, 0), axis=0)
    sd = seg.std(0) + 1e-12; seg = np.clip(seg, -5 * sd, 5 * sd) / sd
    P = (np.abs(np.fft.rfft(seg * np.hanning(len(seg))[:, None], n=4 * len(seg), axis=0)) ** 2).sum(1)
    return P[M] / np.median(P[M])
def series(t, h):
    """CIR 탭(공통 위상·기울기 뺀 뒤 칸 방향 역변환). 탭 0~4, -1~-3의 실수·허수 / 탭 16개 전부의 실수·허수 / 탭 크기."""
    xb = np.arange(h.shape[1]) - h.shape[1] / 2; p = np.unwrap(np.angle(h), axis=1); A = np.c_[xb, np.ones_like(xb)]
    coef = np.linalg.lstsq(A, p.T, rcond=None)[0]; hc = h * np.exp(-1j * (A @ coef).T)
    cir = np.fft.ifft(hc, n=64, axis=1); ref = np.abs(cir[:, 0]).mean()
    near = cir[:, [0, 1, 2, 3, 4, 63, 62, 61]] / ref; wide = cir[:, list(range(0, 9)) + list(range(56, 64))] / ref
    return {"CIR 가까운 탭 실·허": grid_of(t, np.c_[near.real, near.imag]), "CIR 탭 17개 실·허": grid_of(t, np.c_[wide.real, wide.imag]), "CIR 탭 크기": grid_of(t, np.abs(near)), "CIR 탭0 허수만": grid_of(t, near[:, :1].imag), "CIR 탭1 실·허": grid_of(t, np.c_[near[:, 1:2].real, near[:, 1:2].imag])}
truth = [r for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t") if r[0] == session]
out = pathlib.Path(__file__).parent / "out" / "winscir"; out.mkdir(parents=True, exist_ok=True)
fm = F[M]
with open(out / f"{session}.{stream}.tsv", "w") as fo:
    for r in truth:
        a, b = float(r[1]), float(r[2])
        if b - a < 75: continue
        b = min(b, a + 900)
        for c0 in np.arange(a, b - 70, 300):
            c1 = min(b, c0 + 330)
            try: t, h = load(f"{session}.{stream}", c0, c1)
            except Exception: continue
            ok = np.r_[True, np.diff(t) > 0]; t, h = t[ok], h[ok]
            if len(t) < 3000 or t[-1] < 65 or t[-1] > 400 or np.diff(t).max() > 2: continue
            live = np.abs(h).mean(0) > 0.05 * np.abs(h).mean(0).max(); h = h[:, live]
            for name, x in series(t, h).items():
                for s in range(0, len(x) - N + 1, N // 2):
                    if c0 + s / FS + WIN > c0 + 300 + 30 and c1 != b: continue
                    q = spec(x[s:s + N]); i = int(np.argmax(q))
                    far = np.abs(fm - fm[i]) > 3; j = int(np.argmax(np.where(far, q, 0)))
                    tr = q[np.abs(fm - float(r[4])) <= 1.5].max() if r[4] else float("nan")
                    fo.write("\t".join([f"{a:.0f}", f"{c0 + s / FS:.0f}", r[3], r[4], r[5], name, f"{fm[i]:.1f}", f"{q[i]:.1f}", f"{tr:.1f}", f"{fm[j]:.1f}", f"{q[j]:.1f}"]) + "\n")
