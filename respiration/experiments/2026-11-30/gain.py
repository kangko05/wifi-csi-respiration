import sys, numpy as np
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration")
import stream
for name in sys.argv[2:]:
    bs = list(stream.read(sys.argv[1], name))
    t = np.concatenate([b.host_ns for b in bs]).astype(np.int64) / 1e9
    bt = np.concatenate([b.board_time_us for b in bs]).astype(np.float64) / 1e6
    agc = np.concatenate([b.agc for b in bs]).astype(float); fg = np.concatenate([b.fft_gain for b in bs]).astype(float)
    rssi = np.concatenate([b.rssi for b in bs]).astype(float)
    amp = np.concatenate([np.abs(b.csi).mean(axis=1) for b in bs])
    print(name, "패킷", len(t), "agc 값", np.unique(agc)[:8], "fft_gain 값", np.unique(fg)[:8], "간격 중앙(ms)", round(float(np.median(np.diff(bt)) * 1e3), 2))
    g = np.arange(t[0], t[-1], 0.1)
    for label, x in (("agc", agc), ("fft_gain", fg), ("rssi", rssi), ("평균 진폭", amp), ("패킷 간격", np.r_[0, np.diff(bt)])):
        y = np.interp(g, t, x); y = y - y.mean()
        if y.std() == 0:
            print(f"   {label:8s} 변화 없음"); continue
        n = 600
        segs = [y[i:i + n] for i in range(0, len(y) - n, 300)]
        p = np.mean([np.abs(np.fft.rfft((s - s.mean()) * np.hanning(n), 4096)) ** 2 for s in segs], axis=0)
        f = np.fft.rfftfreq(4096, 0.1) * 60
        band = (f >= 4) & (f <= 45)
        print(f"   {label:8s} 4~45/분 최대 봉우리 {f[band][np.argmax(p[band])]:5.1f}/분, 중앙값의 {p[band].max() / np.median(p[band]):6.1f}배; 26~29/분 최대 ÷ 중앙값 {p[(f >= 26) & (f <= 29)].max() / np.median(p[band]):5.1f}")
