"""참값 호흡수를 아는 긴 숨 구간 하나를 통째로 놓고, 처리 방식별로 그 호흡수 자리가 솟는지 본다(60초 창이 아니라 구간 전체).
솟음 = 참값 자리(±0.4회/분) 세기 ÷ 6~42회/분 세기의 중앙값."""
import sys, csv
import numpy as np
from scipy import signal
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration/eval")
import common
def load(name, a, b):
    d = common.RAW / name
    host = np.load(d / "host_time_ns.npy", mmap_mode="r")
    lo, hi = np.searchsorted(host, [int(a * 1e9), int(b * 1e9)])
    iq = np.asarray(np.load(d / "iq.npy", mmap_mode="r")[lo:hi]).astype(np.float32)
    t = np.asarray(np.load(d / "board_time_us.npy", mmap_mode="r")[lo:hi]).astype(np.int64) / 1e6
    return t - t[0], iq[:, :, 1] + 1j * iq[:, :, 0]
def so(x, t, rpm, fs=10.0):
    """x (패킷, 열) → 열마다 솟음."""
    ok = np.r_[True, np.diff(t) > 0]; t, x = t[ok], x[ok]
    grid = np.arange(0, t[-1], 1 / fs)
    g = np.stack([np.interp(grid, t, x[:, j]) for j in range(x.shape[1])], 1)
    g = signal.sosfiltfilt(signal.butter(3, [0.05, 2.0], btype="bandpass", fs=fs, output="sos"), g - np.median(g, 0), axis=0)
    g = np.clip(g, -5 * g.std(0), 5 * g.std(0))
    f, P = signal.welch(g, fs=fs, nperseg=int(120 * fs), noverlap=int(60 * fs), axis=0)
    band = (f >= 0.1) & (f <= 0.7); at = np.abs(f * 60 - rpm) <= 0.4
    return P[at].max(0) / np.median(P[band], 0), P[at].max(0), np.median(P[band], 0)
def report(label, s):
    so_, p, n = s
    tot = p.sum() / n.sum()
    print(f"    {label:26s} 합친 솟음 {tot:6.1f} | 열별 중앙 {np.median(so_):5.1f} 최대 {so_.max():6.1f} | 5 넘는 열 {int((so_>=5).sum()):2d}/{len(so_)}")
truth = [r for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t")]
for arg in sys.argv[1:]:
    name, when = arg.split(",")
    row = [r for r in truth if r[0] == name.rsplit(".", 1)[0] and r[7].endswith(when)][0]
    a, b, rpm = float(row[1]), float(row[2]), float(row[4])
    t, h = load(name, a + 10, b - 5)
    amp = np.abs(h); live = amp.mean(0) > 0.05 * amp.mean(0).max(); h, amp = h[:, live], amp[:, live]
    print(f"{name} {row[7]} {rpm:g}회/분 {row[5]} {b-a:.0f}초, 패킷 {len(t)}, 칸 {live.sum()}")
    report("진폭(그대로)", so(amp, t, rpm))
    report("진폭 ÷ 패킷 평균", so(amp / amp.mean(1, keepdims=True), t, rpm))
    report("진폭 로그, 패킷 평균 뺌", so(np.log(amp + 1e-6) - np.log(amp + 1e-6).mean(1, keepdims=True), t, rpm))
    prod = h[:, 1:] * np.conj(h[:, :-1])
    report("이웃 칸 위상차", so(np.angle(prod * np.conj(prod.mean(0) / np.abs(prod.mean(0)))), t, rpm))
    k = int(np.argmax(amp.mean(0))); r = h / (h[:, [k]] + 1e-9); r = np.delete(r, k, 1)
    report("가장 센 칸에 대한 비(크기)", so(np.abs(r), t, rpm))
    report("가장 센 칸에 대한 비(위상)", so(np.angle(r * np.conj(r.mean(0) / np.abs(r.mean(0)))), t, rpm))
    # 주성분: 패킷 평균으로 나눈 진폭의 앞 5개 성분
    x = amp / amp.mean(1, keepdims=True); x = x - x.mean(0)
    u, s_, vt = np.linalg.svd(x[::5], full_matrices=False)
    report("주성분 앞 5개(진폭)", so(x @ vt[:5].T, t, rpm))
