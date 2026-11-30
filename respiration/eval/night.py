"""10-19 밤 집 사람 녹화(숨 참기 13회)의 판정 기록을 방별로 세고, 숨 참기마다 무엇이 나왔는지 찍는다.

    python eval/night.py [<세션> ...] <판정 기록 이름> [...]     (OUT/<이름>/<세션>.<스트림>.tsv, 세션을 안 주면 10-19 밤)

참값은 손표(truth.tsv)의 이 녹화 줄이다. 사람이 있던 방이 '자리'에 적혀 있어서 방별로 나눠 센다.
숨 참기는 20~40초라 score.py의 전환 지연(50초 넘는 구간만)에 안 잡힌다. 여기서는 참기 시작부터 끝 + AFTER초 안에
첫 무호흡이 나온 시각을 지연으로 본다. 참기 직전에 호흡으로 잡고 있었는지도 같이 적는다.
"""
import collections
import datetime as dt
import sys

import numpy as np

import common
import score

SESSION = "20261019_192030_night-20261019"
AFTER = 15.0
KST = dt.timezone(dt.timedelta(hours=9))
SHORT = {"호흡": "호", "무호흡": "무", "움직임": "움", "판정불가": "불", "모름": "모"}


def main():
    args = sys.argv[1:]
    sessions = [a for a in args if a.startswith("2026")] or [SESSION]
    for session in sessions:
        table(session, [a for a in args if not a.startswith("2026")])


def table(session, tags):
    truth = score.load_truth()[session]
    for tag in tags:
        for path in sorted((common.OUT / tag).glob(f"{session}.*.tsv")):
            t, s, rate = score.load_ticks(path)
            print(f"[{tag}] {path.stem.rsplit('.', 1)[1]}")
            groups = collections.OrderedDict()
            for a, b, state, rpm, where, src in truth:
                long = b - a >= 60
                m = (t >= a + (score.SETTLE if long else 0)) & (t < b)
                groups.setdefault((state, where.split("/")[-1]), collections.Counter()).update(s[m].tolist())
            for (state, place), c in groups.items():
                n = sum(c.values())
                if n:
                    print(f"    {state:3s} {place:9s} n={n:5d}  " + "  ".join(f"{x} {100 * c[x] / n:3.0f}%" for x in score.STATES))
            got, delays = 0, []
            for a, b, state, rpm, where, src in truth:
                if state != "멈춤":
                    continue
                before = s[(t >= a - 11) & (t < a)]
                k = np.flatnonzero((t >= a) & (t < b + AFTER) & (s == "무호흡"))
                strip = "".join(SHORT[x] for x in s[(t >= a - 20) & (t < b + 30)])
                lead = int(((t >= a - 20) & (t < a)).sum())
                hold = int(((t >= a) & (t < b)).sum())
                delay = f"{t[k[0]] - a:4.0f}초" if len(k) else "  없음"
                if len(k):
                    got += 1
                    delays.append(t[k[0]] - a)
                print(f"    숨 참기 {dt.datetime.fromtimestamp(a, KST):%H:%M:%S} {b - a:3.0f}초  직전 {before[-1] if len(before) else '기록 없음':4s}  첫 무호흡 {delay}   {strip[:lead]}[{strip[lead:lead + hold]}]{strip[lead + hold:]}")
            n = sum(1 for r in truth if r[2] == "멈춤")
            if n:
                print(f"    숨 참기 {got}/{n}번 무호흡" + (f", 지연 중앙 {np.median(delays):.0f}초" if delays else ""))


if __name__ == "__main__":
    main()
