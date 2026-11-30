"""칸마다, SG 필터만(1초, 3차). 100 Hz, 진폭 ÷ 패킷 평균. 칸 합치기·대역 필터 없음. 60초 창(30초씩 옮김).
숨 구간은 인형 주기 T로, 멈춤·빈방 구간은 그 녹화에서 인형이 쓰던 주기들로(대조) 잰다.
칸마다:
  rep    되풀이 = 자기상관(T 늦춤) - 자기상관(T/2 늦춤). 주기 T로 되풀이하면 +, 느린 떠돎은 0 근처
  lock   주기마다 가장 높은 점이 주기 안 같은 자리에 오는 정도(0~1, 원 위 평균 길이)
  rise   (가장 높은 점 - 가장 낮은 점의 주기 안 위치 차) ÷ T, 주기들의 원 위 평균 (골→마루에 걸린 시간 비율)
  up     기울기가 +인 시간 ÷ 창 길이
출력: 창마다 칸 전체의 rep, lock 분포와, rep 상위 5칸의 rise·up
"""
import sys, csv, runpy, pathlib
import numpy as np
from scipy.signal import savgol_filter
args = sys.argv[1:]; sys.argv = sys.argv[:1]
g = runpy.run_path(str(pathlib.Path(__file__).with_name("visible.py")))
load, common = g["load"], g["common"]
session, stream = args[:2]
FS, WIN = 100.0, 60.0; N = int(WIN * FS)
def circ(ph):
    z = np.exp(2j * np.pi * ph).mean(0); return np.abs(z), (np.angle(z) / (2 * np.pi)) % 1
def feats(x, T):
    n = int(round(T * FS)); h = n // 2
    z = x - x.mean(0); v = (z * z).sum(0) + 1e-12
    ac = lambda L: (z[L:] * z[:-L]).sum(0) / v
    rep = ac(n) - ac(h)
    k = len(x) // n; c = x[:k * n].reshape(k, n, -1)
    imax = c.argmax(1) / n; imin = c.argmin(1) / n
    lock, _ = circ(imax); _, rise = circ((imax - imin) % 1)
    up = (np.diff(x, axis=0) > 0).mean(0)
    return rep, lock, rise, up
truth = [r for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t") if r[0] == session]
rates = sorted({float(r[4]) for r in truth if r[3] == "숨" and r[4]}) or [15.0]
out = pathlib.Path(__file__).parent / "out" / "cirfeat"; out.mkdir(parents=True, exist_ok=True)
with open(out / f"{session}.{stream}.tsv", "w") as fo:
    for r in truth:
        a, b = float(r[1]), float(r[2])
        if b - a < 75 or r[3] not in ("숨", "멈춤", "빈방", "멈춤*", "움직임"): continue
        if r[3] == "숨" and not r[4]: continue
        b = min(b, a + 300)
        for c0 in np.arange(a, b - 70, 300):
            c1 = min(b, c0 + 330)
            try: t, h = load(f"{session}.{stream}", c0, c1)
            except Exception: continue
            ok = np.r_[True, np.diff(t) > 0]; t, h = t[ok], h[ok]
            if len(t) < 3000 or t[-1] < 65 or t[-1] > 400 or np.diff(t).max() > 2: continue
            live = np.abs(h).mean(0) > 0.05 * np.abs(h).mean(0).max(); hh = h[:, live]
            xb = np.arange(hh.shape[1]) - hh.shape[1] / 2; p = np.unwrap(np.angle(hh), axis=1); A = np.c_[xb, np.ones_like(xb)]
            coef = np.linalg.lstsq(A, p.T, rcond=None)[0]; hh = hh * np.exp(-1j * (A @ coef).T)
            cir = np.fft.ifft(hh, n=64, axis=1); taps = cir[:, [0, 1, 2, 3, 4, 63, 62, 61]]
            amp = np.c_[taps.real, taps.imag, np.abs(taps)] / np.abs(cir[:, 0:1]).mean()
            gt = np.arange(0, t[-1], 1 / FS); x = np.stack([np.interp(gt, t, amp[:, j]) for j in range(amp.shape[1])], 1)
            x = savgol_filter(x, 31, 3, axis=0)
            for s in range(0, len(x) - N + 1, N // 2):
                seg = x[s:s + N]
                for rpm in ([float(r[4])] if r[3] == "숨" else rates):
                    rep, lock, rise, up = feats(seg, 60 / rpm); top = np.argsort(rep)[::-1][:5]
                    q = np.percentile(rep, [50, 90]); 
                    fo.write("\t".join([r[3], f"{rpm:.0f}", f"{c0 + s / FS:.0f}", f"{q[0]:.3f}", f"{q[1]:.3f}", f"{rep[top].mean():.3f}", f"{(rep > 0.3).mean():.3f}", f"{np.median(lock):.3f}", f"{lock[top].mean():.3f}", f"{np.median(rise[top]):.3f}", f"{np.median(up[top]):.3f}", f"{np.median(up):.3f}"]) + "\n")
