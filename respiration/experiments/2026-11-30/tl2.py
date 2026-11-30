"""회의실 녹화를 5초 갱신, 60초 창으로 처음부터 끝까지 훑는다. 링크 하나, 파이프 셋. 주기는 알려 주지 않는다.
파이프(각자 처리):
  A 진폭 칸      진폭 ÷ 패킷 평균, SG 1.01초
  C CIR 탭       공통 위상·기울기 제거 → 칸 방향 역변환 → 탭 0~4, -1~-3의 실수·허수, SG 1.01초
  P 위상 칸      공통 위상·기울기 뺀 위상, SG 1.01초
파이프마다 6~42회/분(1회/분 간격)을 훑어 되풀이(한 주기 뒤와의 상관 - 반 주기 뒤와의 상관) 상위 5개 평균이 가장 큰 주기를 고른다.
적는 값: 고른 주기, 그 되풀이(상위 5개 평균), 끝 닮음(상위 5개 성분에서 창 끝 두 주기와 그 앞 두 주기의 상관 평균)."""
import sys, csv, runpy, pathlib
import numpy as np
from scipy.signal import savgol_filter
args = sys.argv[1:]; sys.argv = sys.argv[:1]
g = runpy.run_path(str(pathlib.Path(__file__).with_name("visible.py"))); load, common = g["load"], g["common"]
session, stream = args[:2]; FS, WIN = 50.0, 60.0; N = int(WIN * FS); HOP = int(5 * FS)
RPMS = np.arange(6, 42.1, 1.0)
def scan(seg, K=4):
    """되풀이(상위 5개 평균)가 주기 방향으로 봉우리인 곳을 전부 후보로 낸다(큰 순서로 K개). 후보마다 (주기, 되풀이, 끝 닮음)."""
    z = seg - seg.mean(0); v = (z * z).sum(0) + 1e-12; vals, tops = [], []
    for rpm in RPMS:
        n = int(round(60 / rpm * FS)); rep = (z[n:] * z[:-n]).sum(0) / v - (z[n // 2:] * z[:-(n // 2)]).sum(0) / v
        top = np.argsort(rep)[::-1][:5]; vals.append(rep[top].mean()); tops.append(top)
    vals = np.array(vals); pk = [i for i in range(len(vals)) if (i == 0 or vals[i] >= vals[i - 1]) and (i == len(vals) - 1 or vals[i] > vals[i + 1])]
    pk = sorted(pk, key=lambda i: -vals[i])[:K]; out = []
    for i in pk:
        rpm, top = RPMS[i], tops[i]; T2 = int(round(2 * 60 / rpm * FS)); x = z[-T2:, top]; y = z[-2 * T2:-T2, top]
        x = x - x.mean(0); y = y - y.mean(0); tail = float(np.mean((x * y).sum(0) / (np.sqrt((x * x).sum(0) * (y * y).sum(0)) + 1e-12)))
        out.append((rpm, float(vals[i]), tail))
    return out
truth = [r for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t") if r[0] == session]
t0 = min(float(r[1]) for r in truth); t1 = max(float(r[2]) for r in truth)
out = pathlib.Path(__file__).parent / "out" / "tl2"; out.mkdir(parents=True, exist_ok=True)
with open(out / f"{session}.{stream}.tsv", "w") as fo:
    for c0 in np.arange(t0, t1 - 70, 300):
        c1 = min(t1, c0 + 300 + WIN)
        try: t, h = load(f"{session}.{stream}", c0, c1)
        except Exception: continue
        ok = np.r_[True, np.diff(t) > 0]; t, h = t[ok], h[ok]
        if len(t) < 3000 or t[-1] < 65 or t[-1] > 400 or np.diff(t).max() > 2: continue
        live = np.abs(h).mean(0) > 0.05 * np.abs(h).mean(0).max(); hh = h[:, live]
        amp = np.abs(hh); amp = amp / amp.mean(1, keepdims=True)
        xb = np.arange(hh.shape[1]) - hh.shape[1] / 2; p = np.unwrap(np.angle(hh), axis=1); A = np.c_[xb, np.ones_like(xb)]
        coef = np.linalg.lstsq(A, p.T, rcond=None)[0]; hc = hh * np.exp(-1j * (A @ coef).T)
        cir = np.fft.ifft(hc, n=64, axis=1); taps = cir[:, [0, 1, 2, 3, 4, 63, 62, 61]]; cx = np.c_[taps.real, taps.imag] / np.abs(cir[:, 0]).mean()
        gt = np.arange(0, t[-1], 0.01)
        def prep(x):   # 100 Hz에서 SG를 건 뒤, 되풀이 계산만 50 Hz 표본으로 한다(SG 1초 뒤라 잃는 것이 없다)
            y = savgol_filter(np.stack([np.interp(gt, t, x[:, j]) for j in range(x.shape[1])], 1), 101, 3, axis=0); return y[::2]
        S = [prep(amp), prep(cx), prep(np.angle(hc))]
        for s in range(0, len(S[0]) - N + 1, HOP):
            if s >= 300 * FS: break
            row = [f"{c0 + s / FS + WIN:.1f}"]
            for x in S:
                row.append(";".join(f"{r:.0f},{v:.3f},{tl:.3f}" for r, v, tl in scan(x[s:s + N])))
            fo.write("\t".join(row) + "\n")
