"""60초 창 하나로 알려진 숨이 보이는가. 집 녹화, 서보 기록을 참값으로 쓴다.
숨 구간: 서보가 올라가기 시작한 실제 시각으로 창 안의 주기들을 접는다. 멈춤 구간: 같은 주기 길이로 일정하게 자른 가짜 경계로 접는다(대조).
또렷함 = 접은 모양의 분산 ÷ (주기 사이 분산 ÷ 주기 수). 파이프마다 처리를 따로 둔다.
   진폭 칸: 진폭 ÷ 패킷 평균, SG 1.01초
   CIR 탭 : 공통 위상·기울기 제거 → 칸 방향 역변환 → 탭 0~4, -1~-3의 실수·허수, SG 0.31 / 0.61 / 1.01초
출력: 창마다 상위 4개 성분의 또렷함 평균"""
import sys, json, csv, runpy, pathlib
import numpy as np
from scipy.signal import savgol_filter
args = sys.argv[1:]; sys.argv = sys.argv[:1]
g = runpy.run_path(str(pathlib.Path(__file__).with_name("visible.py"))); load, common = g["load"], g["common"]
session, stream = args[:2]; FS, NB, WIN = 100.0, 40, 60.0
ts, v3 = [], []
for l in open(f"/mnt/tank/wifi-csi/recordings/{session}/doll.jsonl"):
    d = json.loads(l); st = d.get("status")
    if not st or "t1" not in d: continue
    off = d["t1"] - st["now"] / 1000
    for s in st.get("smp", []): ts.append(off + s[1] / 1000); v3.append(s[3])
ts = np.array(ts); o = np.argsort(ts); ts, v3 = ts[o], np.array(v3, float)[o]
truth = [r for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t") if r[0] == session]
rates = sorted({float(r[4]) for r in truth if r[3] == "숨" and r[4]})
def clarity(x, gt, starts, T):
    rows = []
    for s0, s1 in zip(starts[:-1], starts[1:]):
        if not (0.6 * T < s1 - s0 < 1.4 * T): continue
        i, j = np.searchsorted(gt, [s0, s1]); seg = x[i:j]
        if len(seg) < 10: continue
        idx = np.minimum((np.arange(NB) / NB * len(seg)).astype(int), len(seg) - 1); rows.append(seg[idx] - seg.mean(0))
    if len(rows) < 5: return None
    c = np.array(rows); m = c.mean(0); cl = m.var(0) / (c.var(0).mean(0) / len(c) + 1e-18)
    return float(np.sort(cl)[::-1][:4].mean()), len(c)
out = pathlib.Path(__file__).parent / "out" / "servo60"; out.mkdir(parents=True, exist_ok=True)
with open(out / f"{session}.{stream}.tsv", "w") as fo:
    n_stop = 0
    for r in truth:
        a, b = float(r[1]), float(r[2])
        if b - a < 75: continue
        is_b = r[3] == "숨" and bool(r[4])
        if not is_b and (r[3] not in ("멈춤", "멈춤*", "빈방") or n_stop >= 60): continue
        if not is_b: n_stop += 1
        a2, b2 = a + 5, min(b - 2, a + 300)
        try: t, h = load(f"{session}.{stream}", a2, b2)
        except Exception: continue
        host = np.load(common.RAW / f"{session}.{stream}" / "host_time_ns.npy", mmap_mode="r"); i0 = np.searchsorted(host, int(a2 * 1e9))
        ok = np.r_[True, np.diff(t) > 0]; t, h = t[ok], h[ok]
        if len(t) < 3000 or np.diff(t).max() > 2 or t[-1] < 70: continue
        tt = host[i0] / 1e9 + t
        live = np.abs(h).mean(0) > 0.05 * np.abs(h).mean(0).max(); hh = h[:, live]
        amp = np.abs(hh); amp = amp / amp.mean(1, keepdims=True)
        xb = np.arange(hh.shape[1]) - hh.shape[1] / 2; p = np.unwrap(np.angle(hh), axis=1); A = np.c_[xb, np.ones_like(xb)]
        coef = np.linalg.lstsq(A, p.T, rcond=None)[0]; hc = hh * np.exp(-1j * (A @ coef).T)
        cir = np.fft.ifft(hc, n=64, axis=1); taps = cir[:, [0, 1, 2, 3, 4, 63, 62, 61]]; cx = np.c_[taps.real, taps.imag] / np.abs(cir[:, 0]).mean()
        gt = np.arange(tt[0], tt[-1], 1 / FS)
        G = lambda x: np.stack([np.interp(gt, tt, x[:, j]) for j in range(x.shape[1])], 1)
        ga, gc = G(amp), G(cx)
        S = {"진폭 SG1.01": savgol_filter(ga, 101, 3, axis=0), "CIR SG0.31": savgol_filter(gc, 31, 3, axis=0), "CIR SG0.61": savgol_filter(gc, 61, 3, axis=0), "CIR SG1.01": savgol_filter(gc, 101, 3, axis=0)}
        if is_b:
            m = (ts >= a2) & (ts <= b2); st_, sv = ts[m], v3[m]
            if len(st_) < 300 or np.ptp(sv) == 0: continue
            lo = sv.min() + 0.05 * np.ptp(sv); up = np.flatnonzero((sv[:-1] <= lo) & (sv[1:] > lo)); starts = st_[up]; starts = starts[np.r_[True, np.diff(starts) > 1.5]]
            plans = [(float(r[4]), starts)]
        else:
            plans = [(q, np.arange(gt[0], gt[-1], 60 / q)) for q in rates[::2]]
        for rpm, starts in plans:
            T = 60 / rpm
            for w0 in np.arange(gt[0], gt[-1] - WIN, 30):
                ss = starts[(starts >= w0) & (starts <= w0 + WIN)]
                vals = []
                for name, x in S.items():
                    c = clarity(x, gt, ss, T); vals.append(c)
                if any(v is None for v in vals): continue
                fo.write("\t".join(["숨" if is_b else "멈춤", f"{rpm:.0f}", r[5].split("/")[-1], f"{w0:.0f}", str(vals[0][1])] + [f"{v[0]:.2f}" for v in vals]) + "\n")
