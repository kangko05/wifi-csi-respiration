"""후보의 칸별 무늬가 매끄러운가(이웃 칸끼리 닮았는가). 몸이 움직여 생긴 변화는 주파수(칸)에 따라 매끄럽게 변한다.
창마다 대역 안에서 가장 솟은 후보 하나: w = 그 주파수에서 칸마다의 부호 있는 세기(features의 파형 무게).
    이웃   Σ w_k·w_{k+1} ÷ Σ w_k²   (이웃 칸 상관. 매끄러우면 1, 제멋대로면 0)
    다항   w를 칸 번호의 3차 다항식으로 맞춘 분산 비율
    기울기 w와 '윗 절반 - 아랫 절반' 무늬의 닮음(|cos|)
"""
import sys, re, tempfile, pathlib, datetime as dt
import numpy as np
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration"); sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval")
import common, pipeline, stream, features
KST = dt.timezone(dt.timedelta(hours=9)); SP = pathlib.Path(__file__).parent
def ts(s): return dt.datetime.strptime(s, "%Y%m%d %H:%M:%S").replace(tzinfo=KST).timestamp()
def ct(q):
    m = re.search(r"chunk_(\d{8})_(\d{6})", q.name)
    return dt.datetime.strptime(m[1] + m[2], "%Y%m%d%H%M%S").replace(tzinfo=KST).timestamp()
class Probe:
    def __init__(self, a0, a1, lo, hi): self.a0, self.a1, self.lo, self.hi, self.rows, self.n = a0, a1, lo, hi, [], 0
    def feed(self, window, result, time_s):
        self.n += 1
        if time_s < self.a0 + 60 or time_s >= self.a1 or result.skipped or self.n % 2: return
        x = result.filtered; fs = 1.0 / float(result.t_s[1] - result.t_s[0])
        peaks = [k for k in result.peaks if self.lo <= 60 / k.period_s < self.hi]
        if not peaks: return
        k = max(peaks, key=lambda k: k.stand_out); f = 1 / k.period_s
        amp = features.Spectrum(x, fs, pipeline.PipelineConfig()); i = amp.index(f)
        axis = 0.5 * np.angle((amp.F[i] ** 2).sum()); w = (amp.F[i] * np.exp(-1j * axis)).real
        b = result.bins.astype(float); adj = np.diff(result.bins) == 1
        near = float((w[:-1] * w[1:])[adj].sum() / (w ** 2).sum())
        u = (b - b.mean()) / b.std(); fit = np.polyval(np.polyfit(u, w, 3), u)
        poly = float(1 - ((w - fit) ** 2).sum() / ((w - w.mean()) ** 2).sum()) if w.std() > 0 else 0.0
        tilt = np.where(np.arange(len(w)) >= len(w) // 2, 1.0, -1.0); tilt = float(abs(w @ tilt) / (np.linalg.norm(w) * np.linalg.norm(tilt)))
        # 같은 값을 칸별 세기(|F|)로도: 부호를 빼고 세기 분포가 매끄러운가
        p = np.abs(amp.F[i]); near_p = float(((p[:-1] - p.mean()) * (p[1:] - p.mean()))[adj].sum() / ((p - p.mean()) ** 2).sum())
        self.rows.append([time_s, 60 * f, k.stand_out, amp.coh(i), near, poly, tilt, near_p])
for arg in sys.argv[1:]:
    label, folder, name, t0, t1, lo, hi = arg.split(",")
    a0, a1 = ts(t0), ts(t1); tmp = tempfile.mkdtemp(dir=SP)
    for q in sorted(pathlib.Path("/mnt/tank/wifi-csi/recordings/" + folder).glob(stream.CHUNK_GLOB)):
        if ct(q) < a1 and ct(q) + 660 > a0: (pathlib.Path(tmp) / q.name).symlink_to(q)
    p = Probe(a0, a1, float(lo), float(hi)); src = stream.read(tmp, name)
    while True:
        try: common.replay(None, p, source=src); break
        except ValueError: pass
    r = np.array(p.rows); np.save(SP / f"smooth_{label}.npy", r)
    if not len(r): open(SP / "smooth.out", "a").write(f"{label} 없음\n"); continue
    q = lambda j: "{:.2f}[{:.2f},{:.2f}]".format(*np.percentile(r[:, j], [50, 10, 90]))
    open(SP / "smooth.out", "a").write(f"{label:18s} 창 {len(r):3d} 호흡수 {np.median(r[:,1]):4.1f} 솟음 {np.median(r[:,2]):4.1f} | 정렬 {q(3)} 이웃 {q(4)} 다항 {q(5)} 기울기 {q(6)} 세기이웃 {q(7)}\n")
