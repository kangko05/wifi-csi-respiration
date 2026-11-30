"""칸마다 SG(1초, 3차)만 건 파형을 주기 T로 접어 한 주기 모양을 만들고 모양을 잰다. 60초 창, 30초씩.
숨은 인형 주기, 멈춤은 같은 주기들로 대조. 되풀이 상위 5칸만 쓰고, 첫째 칸에 방향(위아래)을 맞춘다.
  rise  접은 모양에서 가장 낮은 곳→가장 높은 곳까지의 시간 ÷ T      fall = 1 - rise
  high  (최고+최저)/2 보다 위에 있는 시간 ÷ T
  slope 가장 가파른 오름 기울기 ÷ 가장 가파른 내림 기울기(절댓값)
그림: 첫 숨 창 여섯 개의 접은 모양(상위 5칸)."""
import sys, csv, runpy, pathlib
import numpy as np
from scipy.signal import savgol_filter
args = sys.argv[1:]; sys.argv = sys.argv[:1]
g = runpy.run_path(str(pathlib.Path(__file__).with_name("visible.py")))
load, common = g["load"], g["common"]
session, stream = args[:2]; SGN = int(float(args[2]) * 100) // 2 * 2 + 1; FS, WIN = 100.0, 60.0; N = int(WIN * FS); NB = 40
truth = [r for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t") if r[0] == session]
rates = sorted({float(r[4]) for r in truth if r[3] == "숨" and r[4]}) or [15.0]
def fold(seg, T):
    n = int(round(T * FS)); z = seg - seg.mean(0); v = (z * z).sum(0) + 1e-12
    rep = (z[n:] * z[:-n]).sum(0) / v - (z[n // 2:] * z[:-(n // 2)]).sum(0) / v
    top = np.argsort(rep)[::-1][:5]
    ph = ((np.arange(len(seg)) / FS) % T) / T; b = np.minimum((ph * NB).astype(int), NB - 1)
    # 창 안의 느린 떠돎은 주기마다 그 주기의 평균을 빼서 없앤다(필터 아님)
    cyc = (np.arange(len(seg)) / FS // T).astype(int); zz = seg[:, top].copy()
    for c in np.unique(cyc): m = cyc == c; zz[m] -= zz[m].mean(0)
    sh = np.stack([zz[b == k].mean(0) for k in range(NB)])
    ref = sh[:, 0]
    for j in range(1, sh.shape[1]):
        best = max(((np.roll(s * sh[:, j], k) @ ref, s, k) for s in (1, -1) for k in range(NB)), key=lambda q: q[0])
        sh[:, j] = np.roll(best[1] * sh[:, j], best[2])
    return rep[top], sh
def shape(y):
    """10%→90% 높이를 오르는 데 걸린 시간과 90%→10% 내리는 데 걸린 시간(÷ 주기). 접은 모양을 가장 낮은 곳에서 시작하게 돌려 놓고 잰다."""
    y = np.roll(y, -int(np.argmin(y))); u = (y - y.min()) / (y.max() - y.min() + 1e-12); hi = int(np.argmax(u))
    up = u[:hi + 1]; dn = u[hi:]
    tu = (np.argmax(up >= 0.9) - np.argmax(up >= 0.1)) / NB
    td = (np.argmax(dn <= 0.1) - np.argmax(dn <= 0.9)) / NB if (dn <= 0.1).any() else (len(dn) - np.argmax(dn <= 0.9)) / NB
    return tu, td, hi / NB
out = pathlib.Path(__file__).parent / "out" / f"cir{SGN}"; out.mkdir(parents=True, exist_ok=True)
pics = []
with open(out / f"{session}.{stream}.tsv", "w") as fo:
    for r in truth:
        a, b = float(r[1]), float(r[2])
        if b - a < 75 or r[3] not in ("숨", "멈춤", "빈방", "멈춤*") or (r[3] == "숨" and not r[4]): continue
        b = min(b, a + 600)
        for c0 in np.arange(a, b - 70, 300):
            c1 = min(b, c0 + 330)
            try: t, h = load(f"{session}.{stream}", c0, c1)
            except Exception: continue
            ok = np.r_[True, np.diff(t) > 0]; t, h = t[ok], h[ok]
            if len(t) < 3000 or t[-1] < 65 or t[-1] > 400 or np.diff(t).max() > 2: continue
            live = np.abs(h).mean(0) > 0.05 * np.abs(h).mean(0).max(); hh = h[:, live]
            # 패킷마다 공통 위상과 기울기(도착 시각 어긋남)를 빼고, 칸 방향 역변환으로 지연 탭을 만든다
            xb = np.arange(hh.shape[1]) - hh.shape[1] / 2; p = np.unwrap(np.angle(hh), axis=1); A = np.c_[xb, np.ones_like(xb)]
            coef = np.linalg.lstsq(A, p.T, rcond=None)[0]; hh = hh * np.exp(-1j * (A @ coef).T)
            cir = np.fft.ifft(hh, n=64, axis=1); taps = cir[:, [0, 1, 2, 3, 4, 63, 62, 61]]; ref = np.abs(cir[:, 0:1]).mean()
            amp = np.c_[taps.real, taps.imag, np.abs(taps)] / ref
            gt = np.arange(0, t[-1], 1 / FS); x = savgol_filter(np.stack([np.interp(gt, t, amp[:, j]) for j in range(amp.shape[1])], 1), SGN, 3, axis=0)
            for s in range(0, len(x) - N + 1, N // 2):
                for rpm in ([float(r[4])] if r[3] == "숨" else rates[:2]):
                    rep, sh = fold(x[s:s + N], 60 / rpm)
                    # 방향: 다섯 칸을 맞춘 뒤 평균 모양의 방향은 정할 수 없다(칸마다 부호가 다름). rise와 1-rise 중 작은 쪽도 같이 적는다
                    m = sh.mean(1); ri, hi_, sl = shape(m); per = [shape(sh[:, j]) for j in range(sh.shape[1])]
                    fo.write("\t".join([r[3], f"{rpm:.0f}", f"{rep.mean():.3f}", f"{ri:.3f}", f"{hi_:.3f}", f"{sl:.3f}", f"{np.std([p[0] for p in per]):.3f}"]) + "\n")
                    if r[3] == "숨" and len(pics) < 6 and rep.mean() > 0.5: pics.append((rpm, sh))
                    if r[3] != "숨" and len(pics) >= 6 and len(pics) < 9: pics.append((-rpm, sh))
if pics:
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    from matplotlib import font_manager
    for f in ("NanumGothic", "Noto Sans CJK KR"):
        if any(f in x.name for x in font_manager.fontManager.ttflist): plt.rcParams["font.family"] = f; break
    plt.rcParams["axes.unicode_minus"] = False
    fig, axs = plt.subplots(3, 3, figsize=(13, 9)); 
    for ax, (rpm, sh) in zip(axs.ravel(), pics):
        xx = np.arange(2 * NB) / NB
        for j in range(sh.shape[1]): ax.plot(xx, np.r_[sh[:, j], sh[:, j]] / (np.abs(sh[:, j]).max() + 1e-12), lw=0.9, alpha=0.7)
        ax.set_title(("숨 %g회/분" % rpm) if rpm > 0 else ("멈춤(대조, %g회/분으로 접음)" % -rpm), fontsize=10); ax.grid(alpha=0.3); ax.set_xlabel("주기 (두 번 이어 그림)")
    fig.suptitle(f"{session} {stream}: 칸별 SG만 건 파형을 주기로 접은 모양, 지연 탭 8개의 실수·허수·크기 중 되풀이 상위 5개"); fig.tight_layout(); fig.savefig(out / f"{session}.{stream}.png", dpi=90)
