"""판정 기록 여러 벌을 녹화마다 한 줄로 나란히 놓는다.

    python eval/summary.py <이름> [<이름> ...]

칸: 숨 구간에서 호흡 % / 무호흡 % / 판정불가 % ‖ 숨 없는 구간(멈춤·빈방)에서 호흡 % ‖ 멈춤→무호흡 잡은 수/전체와 중앙 지연(초) ‖ 시작→호흡 중앙 지연(초)
숨 구간은 손표와 인형 기록만 센다(11-02·11-18·11-24의 '마커' 숨 구간은 숨이 내내 있었는지 불확실해서 '숨?'로 따로 센다).
"""
import collections
import sys

import numpy as np

import common
import score


def cell(truth, path):
    if not path.exists():
        return None
    t, s, rate = score.load_ticks(path)
    groups, stop_d, start_d = score.score(truth, t, s, rate)
    tot = collections.defaultdict(collections.Counter)
    for (state, src), (mins, c, hit, known) in groups.items():
        key = "숨?" if state == "숨" and src == "마커" and not path.stem.startswith("20261116") else state
        tot[key].update(c)
    return tot, np.array(stop_d), np.array(start_d)


def pct(c, k):
    n = sum(c.values())
    return f"{100 * c[k] / n:3.0f}" if n else "  -"


def main():
    tags = sys.argv[1:]
    truth = score.load_truth()
    names = sorted({p.stem for t in tags for p in (common.OUT / t).glob("*.tsv") if p.stem.rsplit(".", 1)[0] in truth})
    print("숨: 호흡/무호흡/불가 % | 숨 없음: 호흡 % | 멈춤→무호흡 n/N 중앙초 | 시작→호흡 중앙초")
    for name in names:
        session = name.rsplit(".", 1)[0]
        print(f"{session[4:8]} {session[16:34]}")
        for tag in tags:
            got = cell(truth[session], common.OUT / tag / f"{name}.tsv")
            if got is None:
                continue
            tot, sd, st = got
            line = f"   {tag:9s}"
            for key in ("숨", "숨?"):
                c = tot[key]
                line += f" {key} {pct(c, '호흡')}/{pct(c, '무호흡')}/{pct(c, '판정불가')} n={sum(c.values()):<5d}" if sum(c.values()) else ""
            for key in ("멈춤", "빈방", "멈춤*", "멈춤?", "움직임"):
                c = tot[key]
                line += f" | {key} 호흡 {pct(c, '호흡')} 불가 {pct(c, '판정불가')} n={sum(c.values())}" if sum(c.values()) else ""
            if len(sd):
                ok = sd[np.isfinite(sd)]
                line += f" | 멈춤→무호흡 {len(ok)}/{len(sd)}" + (f" {np.median(ok):.0f}초" if len(ok) else "")
            if len(st):
                ok = st[np.isfinite(st)]
                line += f" | 시작→호흡 {len(ok)}/{len(st)}" + (f" {np.median(ok):.0f}초" if len(ok) else "")
            print(line)


if __name__ == "__main__":
    main()
