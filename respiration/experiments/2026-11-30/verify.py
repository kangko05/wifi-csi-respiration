"""기존 검출(pipeline.py)이 갱신마다 낸 주기 후보를 하나씩 검증한다. 후보의 주기를 알고, 그 주기로 파이프 셋에서 따로 잰다.
  A 진폭 칸  진폭 ÷ 패킷 평균, SG 1.01초      C CIR 탭  공통 위상·기울기 제거 → 역변환 → 탭 8개 실수·허수, SG 1.01초      P 위상 칸  같은 제거 뒤 위상, SG 1.01초
후보마다 파이프마다: 되풀이(한 주기 뒤와의 상관 - 반 주기 뒤와의 상관) 상위 5개 평균, 되풀이 > 0.3인 성분의 비율, 끝 닮음(창 끝 두 주기와 그 앞 두 주기의 상관, 상위 5개 평균).
    python verify.py <세션> <스트림>   →  out/verify/<세션>.<스트림>.tsv   (갱신 시각, 후보 주기, 기존 솟음, A 셋, C 셋, P 셋)"""
import sys, os, pathlib
import numpy as np
from scipy.signal import savgol_filter
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval"); import common
session, stream = sys.argv[1:3]; FS, WIN = 50.0, 60.0; N = int(WIN * FS)
d = np.load(common.OUT / "feat" / f"{session}.{stream}.npz"); T, tick, cand = d["t"], d["tick"], d["cand"]
names = [str(x) for x in d["cand_names"]]; RATE, SO = names.index("rate"), names.index("so")
raw = common.RAW / f"{session}.{stream}"; host = np.load(raw / "host_time_ns.npy", mmap_mode="r"); IQ = np.load(raw / "iq.npy", mmap_mode="r"); BT = np.load(raw / "board_time_us.npy", mmap_mode="r")
def measure(z, v, rpm):
    n = int(round(60 / rpm * FS)); rep = (z[n:] * z[:-n]).sum(0) / v - (z[n // 2:] * z[:-(n // 2)]).sum(0) / v
    top = np.argsort(rep)[::-1][:5]; T2 = min(2 * n, N // 3); x = z[-T2:, top]; y = z[-2 * T2:-T2, top]; x = x - x.mean(0); y = y - y.mean(0)
    tail = float(np.mean((x * y).sum(0) / (np.sqrt((x * x).sum(0) * (y * y).sum(0)) + 1e-12)))
    return float(rep[top].mean()), float((rep > 0.3).mean()), tail
out = pathlib.Path(__file__).parent / "out" / "verify"; out.mkdir(parents=True, exist_ok=True)
order = np.argsort(tick, kind="stable"); bounds = np.searchsorted(tick[order], np.arange(len(T) + 1))
with open(out / f"{session}.{stream}.tsv", "w") as fo:
    i = 0
    while i < len(T):
        j = int(np.searchsorted(T, T[i] + 300)); a, b = T[i] - WIN - 2, T[min(j, len(T)) - 1] + 0.5
        lo, hi = np.searchsorted(host, [int(a * 1e9), int(b * 1e9)])
        if hi - lo > 3000:
            iq = np.asarray(IQ[lo:hi]).astype(np.float32); h = iq[:, :, 1] + 1j * iq[:, :, 0]; bt = np.asarray(BT[lo:hi]).astype(np.int64); db = np.diff(bt); db[db < -2**31] += 2**32; t = np.r_[0, np.cumsum(db)] / 1e6
            ok = np.r_[True, np.diff(t) > 0]; t, h = t[ok], h[ok]; h0 = host[lo] / 1e9
            if np.diff(t).max() <= 2:
                live = np.abs(h).mean(0) > 0.05 * np.abs(h).mean(0).max(); hh = h[:, live]
                amp = np.abs(hh); amp = amp / amp.mean(1, keepdims=True)
                xb = np.arange(hh.shape[1]) - hh.shape[1] / 2; p = np.unwrap(np.angle(hh), axis=1); A = np.c_[xb, np.ones_like(xb)]
                coef = np.linalg.lstsq(A, p.T, rcond=None)[0]; hc = hh * np.exp(-1j * (A @ coef).T)
                cir = np.fft.ifft(hc, n=64, axis=1); taps = cir[:, [0, 1, 2, 3, 4, 63, 62, 61]]; cx = np.c_[taps.real, taps.imag] / np.abs(cir[:, 0]).mean()
                gt = np.arange(0, t[-1], 0.01)
                if len(gt) < 7000: i = max(j, i + 1); continue
                prep = lambda x: savgol_filter(np.stack([np.interp(gt, t, x[:, k]) for k in range(x.shape[1])], 1), 101, 3, axis=0)[::2]
                S = [prep(amp), prep(cx), prep(np.angle(hc))]
                for u in range(i, min(j, len(T))):
                    e = int(round((T[u] - h0) * FS)); s = e - N
                    if s < 0 or e > len(S[0]): continue
                    Z = []
                    for x in S: z = x[s:e] - x[s:e].mean(0); Z.append((z, (z * z).sum(0) + 1e-12))
                    for c in order[bounds[u]:bounds[u + 1]]:
                        rpm = float(cand[c, RATE])
                        if not (4 <= rpm <= 45): continue
                        row = [f"{T[u]:.1f}", f"{rpm:.2f}", f"{cand[c, SO]:.2f}"]
                        for z, v in Z: row += [f"{q:.3f}" for q in measure(z, v, rpm)]
                        fo.write("\t".join(row) + "\n")
        i = max(j, i + 1)
