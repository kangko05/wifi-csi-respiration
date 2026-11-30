"""주기 신호가 실제로 느린가, 빠른 신호가 패킷 간격(100 Hz)에 접혀 보이는 것인가.
패킷 n의 값 y_n = A cos(2πF t_n). t_n = 고른 격자 + δ_n(시각 흔들림)이면  y_n ≈ 느린 파형 s(t) - 2πF·δ_n·(s의 90도 앞선 파형).
남은 것 e_n = y_n - s 를 δ_n·q_n에 맞춘 기울기 ÷ 2π = F 추정. 진짜 느린 신호면 F ≈ 그 신호의 주파수(1 Hz 아래), 접힌 것이면 100 Hz의 배수 근처.
"""
import sys, re, tempfile, pathlib, datetime as dt
import numpy as np
from scipy import signal
sys.path.insert(0, "/home/kang/.projects/wifi-csi-tests/respiration")
import stream
KST = dt.timezone(dt.timedelta(hours=9)); SP = pathlib.Path(__file__).parent
def ts(s): return dt.datetime.strptime(s, "%Y%m%d %H:%M:%S").replace(tzinfo=KST).timestamp()
def ct(q):
    m = re.search(r"chunk_(\d{8})_(\d{6})", q.name)
    return dt.datetime.strptime(m[1] + m[2], "%Y%m%d%H%M%S").replace(tzinfo=KST).timestamp()
for arg in sys.argv[1:]:
    label, folder, name, t0, t1, lo, hi = arg.split(","); a0, a1, lo, hi = ts(t0), ts(t1), float(lo) / 60, float(hi) / 60
    cache = SP / f"raw_{label}.npz"
    if cache.exists():
        z = np.load(cache); t, a = z["t"], z["a"]
    else:
        tmp = tempfile.mkdtemp(dir=SP)
        for q in sorted(pathlib.Path("/mnt/tank/wifi-csi/recordings/" + folder).glob(stream.CHUNK_GLOB)):
            if ct(q) < a1 and ct(q) + 660 > a0: (pathlib.Path(tmp) / q.name).symlink_to(q)
        T, A = [], []
        for b in stream.read(tmp, name):
            h = b.host_ns.astype(np.int64) / 1e9; m = (h >= a0) & (h < a1)
            T.append(b.board_time_us[m].astype(np.int64) / 1e6); A.append(np.abs(b.csi[m]).astype(np.float32))
        t, a = np.concatenate(T), np.concatenate(A); np.savez(cache, t=t, a=a)
    keep = np.r_[True, np.diff(t) > 0]; t, a = t[keep] - t[0], a[keep]
    live = a.mean(0) > 0.05 * a.mean(0).max(); a = a[:, live].astype(float)
    a = a / a.mean(1, keepdims=True)  # 패킷마다 전체 세기로 나눈다(이득 제거)
    dt_ = np.diff(t); T0 = np.median(dt_)
    out = open(SP / "alias.out", "a")
    out.write(f"{label}: 패킷 {len(t)}, 간격 중앙 {T0*1e3:.3f} ms, 간격 흔들림(표준편차, 20 ms 아래만) {dt_[dt_ < 0.02].std()*1e3:.3f} ms, 간격 10/90% {np.percentile(dt_,10)*1e3:.2f}/{np.percentile(dt_,90)*1e3:.2f} ms\n")
    # 고른 격자로 옮겨 대역의 칸 무늬(첫 주성분)를 얻는다
    fs = 20.0; grid = np.arange(0, t[-1], 1 / fs)
    g = np.stack([np.interp(grid, t, a[:, j]) for j in range(a.shape[1])], 1)
    sos = signal.butter(3, [lo, hi], btype="bandpass", fs=fs, output="sos")
    gb = signal.sosfiltfilt(sos, g - g.mean(0), axis=0)
    u, s, vt = np.linalg.svd(gb[int(30 * fs):-int(30 * fs)], full_matrices=False); w = vt[0]
    y = (a - a.mean(0)) @ w  # 패킷마다의 값
    sg = gb @ w; qg = np.imag(signal.hilbert(sg))  # 느린 파형과 90도 파형
    s_n, q_n = np.interp(t, grid, sg), np.interp(t, grid, qg)
    # 시각 흔들림: 0.5초 이동 평균 시계에서 벗어난 정도
    n = np.arange(len(t)); k = 51
    resid_t = t - np.convolve(np.pad(t - T0 * n, k // 2, mode="edge"), np.ones(k) / k, "valid") - T0 * n
    e = y - np.interp(t, grid, signal.sosfiltfilt(signal.butter(3, 2.0, fs=fs, output="sos"), np.stack([np.interp(grid, t, y)], 1), axis=0)[:, 0])
    ok = (np.abs(resid_t) < 0.005) & (t > 30) & (t < t[-1] - 30)
    x = (resid_t * q_n)[ok]; ee = e[ok]
    c = float((x * ee).sum() / (x ** 2).sum()); se = float(np.sqrt(((ee - c * x) ** 2).mean() / (x ** 2).sum()))
    out.write(f"    시각 흔들림 표준편차 {resid_t[ok].std()*1e3:.3f} ms, 느린 파형 세기 {s_n[ok].std():.2e}, 패킷 잡음 {ee.std():.2e}\n")
    out.write(f"    F 추정 = {-c/(2*np.pi):+.1f} Hz (표준오차 {se/(2*np.pi):.1f} Hz)   느린 신호면 0 근처, 접힌 신호면 ±100·k\n"); out.close()
