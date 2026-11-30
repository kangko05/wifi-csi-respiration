import sys, numpy as np
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval")
import common, pipeline, features
from window import Window
name, t0, n, rpm = sys.argv[1], float(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4])
R = common.RAW / name
a = {p.stem: np.load(p, mmap_mode="r") for p in R.glob("*.npy")}
t = np.asarray(a["host_time_ns"]).astype(np.int64) / 1e9
c = pipeline.PipelineConfig()
def chain(sig, tt, span):
    _, x = pipeline.to_grid(tt, sig, c.grid_hz, span)
    x, _ = pipeline.hampel(x, 101, c.hampel_k)
    x, fs = pipeline.lowpass(x, c.grid_hz, c.lowpass_hz, c.lowpass_order, c.out_hz)
    return pipeline.detrend(x, fs, c.trend_hz), fs
def so_at(x, fs, rpm):
    s = features.Spectrum(x, fs, c); i = s.index(rpm / 60)
    j = i - 1 + int(np.argmax(s.power[i-1:i+2]))
    return s.so[j], s.coh(j), np.nanmax(s.so[3:41])
for k in range(n):
    end = t0 + 30 * k
    m = np.flatnonzero((t > end - 61) & (t <= end))
    iq = np.asarray(a["iq"][m[0]:m[-1]+1]); h = iq[:, :, 1].astype(np.float32) + 1j * iq[:, :, 0]
    w = Window(60, n_bins=h.shape[1]); sl = slice(m[0], m[-1]+1)
    w.push(h, np.asarray(a["board_time_us"][sl]), int(a["boot_id"][m[0]]), np.asarray(a["rssi"][sl]), np.asarray(a["agc"][sl]), np.asarray(a["fft_gain"][sl]), np.asarray(a["packet_seq"][sl]))
    r = pipeline.run(w)
    if r.skipped: print("skip", r.skipped); continue
    fs = 10.0; bins = r.bins; hh = w.csi[:, bins]; tt = (w.t_us - w.t_us[0]) / 1e6; span = r.state.span_s
    out = [so_at(r.filtered, fs, rpm)]
    # 1) 선형 맞춤 잔차 위상
    ph = np.unwrap(np.angle(hh), axis=1); wgt = np.abs(hh).mean(0)
    A = np.stack([np.ones(len(bins)), bins - bins.mean()], 1)
    coef = np.linalg.lstsq(A * wgt[:, None], (ph * wgt).T, rcond=None)[0]
    res = ph - (A @ coef).T
    res = res - np.round(res.mean(0) / (2*np.pi)) * 0
    x1, _ = chain(res, tt, span); out.append(so_at(x1, fs, rpm))
    # 2) 공통 위상·기울기를 뺀 복소 CSI의 실수/허수 (진폭으로 나눔)
    al = hh * np.exp(-1j * (A @ coef).T); al = al / (np.abs(al).mean(1, keepdims=True) + 1e-9)
    x2, _ = chain(np.concatenate([al.real, al.imag], 1).astype(np.float64), tt, span); out.append(so_at(x2, fs, rpm))
    # 3) 칸 비: H_k / H_ref (ref = 가장 센 칸), 기울기 제거 뒤 위상
    ref = int(np.argmax(wgt)); ratio = al * np.conj(al[:, [ref]]); x3, _ = chain(np.angle(ratio * np.conj(ratio.mean(0) / np.abs(ratio.mean(0)))), tt, span); out.append(so_at(np.delete(x3, ref, 1), fs, rpm))
    # 4) 이웃 차 (지금 features.phase_signal)
    x4 = features.phase_signal(w, bins, c, span); out.append(so_at(x4, fs, rpm))
    print(f"{end:.0f} " + " | ".join(f"so {s:5.1f} coh {co:.2f} top {tp:5.1f}" for s, co, tp in out))
print("순서: 진폭 | 잔차 위상 | 정렬 복소 | 칸 비 위상 | 이웃 차")
