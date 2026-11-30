"""집 인형 녹화의 긴 구간마다: 칸별 솟음(진폭 ÷ 패킷 평균). 숨 구간은 참값 호흡수 자리, 멈춤·빈집 구간은 가짜 자리 15회/분(대조)."""
import sys, csv, runpy, pathlib
import numpy as np
args = sys.argv[1:]; sys.argv = sys.argv[:1]
g = runpy.run_path(str(pathlib.Path(__file__).with_name("visible.py")))
load, so, common = g["load"], g["so"], g["common"]
truth = [r for r in csv.reader(open(common.OUT / "truth.tsv"), delimiter="\t")]
session, stream = args
rows = [r for r in truth if r[0] == session and float(r[2]) - float(r[1]) >= 170]
out = {"숨": [], "대조": []}; hot = np.zeros(57)
for r in rows[: int(1e9)]:
    a, b = float(r[1]), min(float(r[2]), float(r[1]) + 300)
    kind = "숨" if r[3] == "숨" and r[4] else "대조" if r[3] in ("멈춤", "빈방", "멈춤*") else None
    if kind is None or len(out[kind]) >= 40: continue
    rpm = float(r[4]) if kind == "숨" else 15.0
    try: t, h = load(f"{session}.{stream}", a + 10, b - 5)
    except Exception as e: continue
    if len(t) < 5000 or t[-1] < 120 or t[-1] > 400: continue
    amp = np.abs(h); live = amp.mean(0) > 0.05 * amp.mean(0).max(); amp = amp[:, live]
    s = so(amp / amp.mean(1, keepdims=True), t, rpm)[0]
    out[kind].append((int((s >= 5).sum()), float(s.max()), float(np.median(s)), rpm, r[5].split("/")[-1], r[7]))
    if kind == "숨": hot[np.flatnonzero(live)[s >= 5]] += 1
for kind, v in out.items():
    if not v: continue
    n5 = np.array([x[0] for x in v]); mx = np.array([x[1] for x in v])
    print(f"{session[4:]} {stream} {kind}: 구간 {len(v)}, 5 넘는 칸 수 중앙 {np.median(n5):.0f} (0개 {int((n5==0).sum())}, 1~2개 {int(((n5>0)&(n5<3)).sum())}, 3개 이상 {int((n5>=3).sum())}), 최대 솟음 중앙 {np.median(mx):.1f} 90% {np.percentile(mx,90):.1f}")
    if kind == "숨":
        for d in sorted({x[4] for x in v}):
            w = [x for x in v if x[4] == d]; print(f"      {d}: 구간 {len(w)}, 3칸 이상 솟은 구간 {sum(x[0]>=3 for x in w)}, 최대 솟음 중앙 {np.median([x[1] for x in w]):.1f}")
print("   숨 구간에서 자주 솟은 칸:", {int(i): int(c) for i, c in enumerate(hot) if c >= 3})
