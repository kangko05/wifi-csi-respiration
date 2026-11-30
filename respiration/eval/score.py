"""판정 기록을 참값 표와 대조해 세션·상태별로 센다.

    python eval/score.py <판정 기록 폴더 이름> [세션 이름 일부 ...]      (OUT/<이름>/<세션.스트림>.tsv)

판정 기록: time_s, state(호흡/무호흡/움직임/판정불가/모름), ..., rate_per_min.
- 상태가 바뀐 구간(숨↔멈춤·빈방)의 처음 SETTLE초는 맞고 틀림을 세지 않고 전환 지연으로만 본다.
  숨 구간이 숨 구간에 바로 이어지면(호흡수만 바뀜) 빼지 않는다.
- 전환 지연: 50초 넘게 숨이던 구간 바로 뒤의 멈춤 구간에서, 직전에 호흡으로 잡고 있었을 때 첫 무호흡까지. 반대도 같다.
"""
import collections
import sys

import numpy as np

import common

SETTLE = 40.0
STATES = ("호흡", "무호흡", "움직임", "판정불가", "모름")


def load_truth():
    rows = [l.rstrip("\n").split("\t") for l in open(common.OUT / "truth.tsv", encoding="utf-8")][1:]
    by = collections.defaultdict(list)
    for s, a, b, state, rate, where, src, *_ in rows:
        by[s].append((float(a), float(b), state, float(rate) if rate else None, where, src))
    return by


def load_ticks(path):
    lines = open(path, encoding="utf-8").read().splitlines()
    h = lines[0].split("\t")
    rows = [l.split("\t") for l in lines[1:]]
    t = np.array([float(r[h.index("time_s")]) for r in rows])
    s = np.array([r[h.index("state")] for r in rows])
    rate = np.array([float(r[h.index("rate_per_min")]) for r in rows])
    return t, s, rate


def score(truth, t, s, rate):
    """[(묶음 이름, 분, 상태별 갱신 수, 호흡수 맞은 수/호흡수 아는 호흡 갱신 수)], 전환 지연 목록 둘."""
    groups = collections.OrderedDict()
    stop_delay, start_delay = [], []
    for i, (a, b, state, rpm, where, src) in enumerate(truth):
        prev = [p for p in truth[:i] if abs(p[1] - a) < 5]
        same = bool(prev) and (prev[-1][2] == "숨") == (state == "숨")  # 멈춤, 멈춤*, 빈방은 한 묶음
        lo = a if same else a + SETTLE
        m = (t >= lo) & (t < b)
        key = (state, src)
        g = groups.setdefault(key, [0.0, collections.Counter(), 0, 0])
        g[0] += (b - a) / 60
        g[1].update(s[m].tolist())
        if state == "숨" and rpm:
            br = m & (s == "호흡") & np.isfinite(rate)
            g[2] += int((np.abs(rate[br] - rpm) <= 1).sum())
            g[3] += int(br.sum())
        if prev and not same and prev[-1][1] - prev[-1][0] >= 50 and b - a >= 50 and state in ("숨", "멈춤") and prev[-1][2] in ("숨", "멈춤"):
            before = s[(t < a) & (t >= a - 6)]
            want = "무호흡" if state != "숨" else "호흡"
            prior = "호흡" if want == "무호흡" else "무호흡"
            if not len(before) or before[-1] != prior:
                continue
            k = np.flatnonzero((t >= a) & (t < b) & (s == want))
            (stop_delay if state != "숨" else start_delay).append(t[k[0]] - a if len(k) else np.nan)
    return groups, stop_delay, start_delay


def fmt_delay(d):
    d = np.array(d)
    ok = d[np.isfinite(d)]
    return f"{len(ok)}/{len(d)}번" + (f" 중앙 {np.median(ok):.0f}초 최대 {ok.max():.0f}초" if len(ok) else "")


def main():
    tag, pick = sys.argv[1], sys.argv[2:]
    truth = load_truth()
    print(f"[{tag}] 호흡/무호흡/움직임/판정불가/모름 갱신 수 (전환 뒤 {SETTLE:.0f}초 제외)")
    for path in sorted((common.OUT / tag).glob("*.tsv")):
        session, stream = path.stem.rsplit(".", 1)
        if session not in truth or (pick and not any(p in path.stem for p in pick)):
            continue
        t, s, rate = load_ticks(path)
        groups, stop_d, start_d = score(truth[session], t, s, rate)
        print(f"{session[4:8]} {session[16:36]:20s} {stream}")
        for (state, src), (mins, c, hit, known) in groups.items():
            n = sum(c.values())
            if n == 0:
                continue
            cells = " ".join(f"{c[x]:5d}" for x in STATES)
            pct = " ".join(f"{100 * c[x] / n:3.0f}%" for x in STATES)
            extra = f"  호흡수 맞음 {hit}/{known}" if known else ""
            print(f"    {state:3s} {src:3s} {mins:6.1f}분  {cells}   {pct}{extra}")
        if stop_d or start_d:
            print(f"    멈춤→무호흡 {fmt_delay(stop_d)}   시작→호흡 {fmt_delay(start_d)}")


if __name__ == "__main__":
    main()
