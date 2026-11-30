"""후보의 파형이 수신 이득(agc, fft_gain)·rssi·평균 진폭과 같이 움직이는가. 창마다 대역 통과한 두 신호의 상관 최댓값(±1주기 안)."""
import sys, re, tempfile, pathlib, datetime as dt
import numpy as np
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration"); sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval")
import common, pipeline, stream, features
KST = dt.timezone(dt.timedelta(hours=9))
SP = pathlib.Path(__file__).parent

def ts(s): return dt.datetime.strptime(s, "%Y%m%d %H:%M:%S").replace(tzinfo=KST).timestamp()
def ct(q):
    m = re.search(r"chunk_(\d{8})_(\d{6})", q.name)
    return dt.datetime.strptime(m[1] + m[2], "%Y%m%d%H%M%S").replace(tzinfo=KST).timestamp()

class Probe:
    def __init__(self, a0, a1, lo, hi): self.a0, self.a1, self.lo, self.hi, self.rows, self.n = a0, a1, lo, hi, [], 0
    def feed(self, window, result, time_s):
        self.n += 1
        if time_s < self.a0 + 60 or time_s >= self.a1 or result.skipped or self.n % 3: return
        x = result.filtered; fs = 1.0 / float(result.t_s[1] - result.t_s[0])
        peaks = [k for k in result.peaks if self.lo <= 60 / k.period_s < self.hi]
        if not peaks: return
        k = max(peaks, key=lambda k: k.stand_out); f = 1 / k.period_s
        amp = features.Spectrum(x, fs, pipeline.PipelineConfig()); i = amp.index(f)
        axis = 0.5 * np.angle((amp.F[i] ** 2).sum()); w = (amp.F[i] * np.exp(-1j * axis)).real
        wave = pipeline.band_limit((amp.z @ (w / (np.linalg.norm(w) + 1e-12)))[:, None], fs, k.period_s)[:, 0]
        t = (window.t_us - window.t_us[0]) / 1e6
        raw = np.abs(window.csi[:, result.bins]).astype(float)
        sigs = {"agc": window.agc.astype(float), "fft": window.fft_gain.astype(float), "rssi": window.rssi.astype(float), "평균진폭": raw.mean(1),
                "기울기": (raw[:, raw.shape[1] // 2:].mean(1) - raw[:, :raw.shape[1] // 2].mean(1)) / raw.mean(1)}
        out = [60 * f, k.stand_out]
        lag = int(round(k.period_s * fs))
        for nm, v in sigs.items():
            g = np.interp(result.t_s, t, v)
            if g.std() == 0: out.append(0.0); continue
            g = pipeline.band_limit((g - g.mean())[:, None], fs, k.period_s)[:, 0]
            n = min(len(g), len(wave)); a, b = wave[:n] - wave[:n].mean(), g[:n] - g[:n].mean()
            best = 0.0
            for L in range(-lag, lag + 1):
                p, q = (a[L:], b[:n - L]) if L >= 0 else (a[:n + L], b[-L:])
                d = np.sqrt((p ** 2).sum() * (q ** 2).sum())
                if d > 0: best = max(best, abs(float((p * q).sum() / d)))
            out.append(best)
        out.append(len(set(zip(window.agc.tolist(), window.fft_gain.tolist()))))
        self.rows.append(out)

for arg in sys.argv[1:]:
    label, folder, name, t0, t1, lo, hi = arg.split(",")
    a0, a1 = ts(t0), ts(t1)
    tmp = tempfile.mkdtemp(dir=SP)
    for q in sorted(pathlib.Path("/mnt/tank/wifi-csi/recordings/" + folder).glob(stream.CHUNK_GLOB)):
        if ct(q) < a1 and ct(q) + 660 > a0: (pathlib.Path(tmp) / q.name).symlink_to(q)
    p = Probe(a0, a1, float(lo), float(hi))
    src = stream.read(tmp, name)
    while True:
        try: common.replay(None, p, source=src); break
        except ValueError: pass
    r = np.array(p.rows)
    if not len(r): print(label, "없음", flush=True); continue
    print(f"{label}: 창 {len(r)}개, 호흡수 중앙 {np.median(r[:,0]):.1f}, 솟음 중앙 {np.median(r[:,1]):.1f}, 이득 조합 수 중앙 {np.median(r[:,-1]):.0f}")
    print("    상관 중앙[25%,75%]: " + "  ".join(f"{nm} {np.median(r[:,2+j]):.2f}[{np.percentile(r[:,2+j],25):.2f},{np.percentile(r[:,2+j],75):.2f}]" for j, nm in enumerate(("agc", "fft", "rssi", "평균진폭", "기울기"))), flush=True)
