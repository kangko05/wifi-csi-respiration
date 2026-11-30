"""11-16 인형 녹화(20261116_150622_demo)의 판정 기록을 참값과 대조한다.

    python score_doll_1116.py ticks.tsv [ticks2.tsv ...]

입력은 live.py가 쓴 탭 구분 기록(머리줄에 time_s, state가 있어야 한다)이거나, 기존 시스템(demo-ui)이
쓴 줄마다 JSON인 기록(time, state)이다. time은 유닉스 초다.

참값은 마커 글에서 옮겼다. 반복 구간(16:00~16:33)은 마커에 켬·끔 시각이 없어서 호흡 대역 세기를 120초
주기로 접어 추정했다(마커 14초 전 켬, 44초 뒤 끔, ±3초). 그래서 반복 구간은 따로 센다.
전환 뒤 SETTLE_S초 안의 갱신은 맞고 틀림을 세지 않고, 전환을 알아채는 데 걸린 시간으로만 본다.
"""

import datetime as dt
import json
import sys

import numpy as np

KST = dt.timezone(dt.timedelta(hours=9))
SETTLE_S = 40.0
BREATHING, APNEA = "호흡", "무호흡"
OLD_STATES = {"BREATHING": BREATHING, "APNEA": APNEA}


def at(hms):
    return dt.datetime.combine(dt.date(2026, 11, 16), dt.time.fromisoformat(hms), KST).timestamp()


def truth_table():
    """[(시작, 끝, 숨 있음, 호흡수, 출처)]와 [(전환 시각, 숨 있음으로?, 출처)]."""
    repeat = at("16:00:16")
    spans = [
        (at("15:09:13"), at("15:11:10"), True, None, "마커"),
        (at("15:11:10"), at("15:17:19"), True, 18.0, "마커"),
        (at("15:17:19"), at("15:30:08"), True, 20.0, "마커"),
        (at("15:30:08"), repeat - 14, False, None, "마커"),
    ]
    for k in range(17):
        spans.append((repeat - 14 + 120 * k, repeat + 44 + 120 * k, True, 20.0, "추정"))
        spans.append((repeat + 44 + 120 * k, repeat + 106 + 120 * k if k < 16 else at("16:33:35"), False, None, "추정"))
    spans.append((at("16:33:35"), at("16:48:56"), True, 15.0, "마커"))
    turns = [(spans[0][0], True, "마커")]
    for a, b in zip(spans, spans[1:]):
        if a[2] != b[2]:
            turns.append((b[0], b[2], "마커" if a[4] == b[4] == "마커" or b[0] == at("16:33:35") else "추정"))
    return spans, turns


SPANS, TURNS = truth_table()
END = at("16:48:56")


def truth_at(t):
    for a, b, on, rpm, src in SPANS:
        if a <= t < b:
            return on, rpm, src, t - a
    return None


def read_ticks(path):
    """[(time, 상태 글자)]. 상태는 "호흡", "무호흡", 그 밖의 글자."""
    lines = open(path, encoding="utf-8").read().splitlines()
    if lines and lines[0].startswith("{"):
        rows = [json.loads(line) for line in lines]
        return [(float(r["time"]), OLD_STATES.get(r["state"], r["state"])) for r in rows]
    head = lines[0].split("\t")
    t, s = head.index("time_s"), head.index("state")
    return [(float(c[t]), c[s]) for c in (line.split("\t") for line in lines[1:]) if len(c) > max(t, s)]


def score(ticks):
    settled = [(t, s, u) for t, s in ticks if (u := truth_at(t)) and u[3] >= SETTLE_S]
    out = {}
    for rpm in (18.0, 20.0, 15.0):
        on = [s for _, s, u in settled if u[0] and u[2] == "마커" and u[1] == rpm]
        out[f"{rpm:.0f}/분 호흡 판정"] = f"{sum(s == BREATHING for s in on)}/{len(on)}"
    off = [s for _, s, u in settled if not u[0] and u[2] == "마커"]
    out["끔 30분에서 호흡이라 한 갱신"] = f"{sum(s == BREATHING for s in off)}/{len(off)}"
    r_on = [s for _, s, u in settled if u[0] and u[2] == "추정"]
    r_off = [s for _, s, u in settled if not u[0] and u[2] == "추정"]
    out["반복: 숨 있을 때 호흡"] = f"{sum(s == BREATHING for s in r_on)}/{len(r_on)}"
    out["반복: 숨 없을 때 호흡이라 함"] = f"{sum(s == BREATHING for s in r_off)}/{len(r_off)}"

    false_apnea = false_breath = 0
    for (_, before), (t, now) in zip(ticks, ticks[1:]):
        u = truth_at(t)
        if u and u[2] == "마커" and u[3] >= SETTLE_S and before != now:
            false_apnea += u[0] and now == APNEA
            false_breath += (not u[0]) and now == BREATHING
    out["호흡 구간에서 무호흡으로 들어간 횟수"] = str(false_apnea)
    out["끔 구간에서 호흡으로 들어간 횟수"] = str(false_breath)

    delays, already = {True: [], False: []}, 0
    for i, (when, to_on, _) in enumerate(TURNS):
        until = TURNS[i + 1][0] if i + 1 < len(TURNS) else END
        want = BREATHING if to_on else APNEA
        before = [s for t, s in ticks if t < when]
        if i > 0 and before and before[-1] == want:  # 전환 전에 이미 그 상태면 전환을 잡은 것이 아니다
            already += 1
            continue
        hit = [t - when for t, s in ticks if when <= t < until and s == want]
        delays[to_on].append(hit[0] if hit else np.nan)
    for to_on, name in ((False, "멈춤 → 무호흡"), (True, "시작 → 호흡")):
        v = np.array(delays[to_on])
        ok = v[np.isfinite(v)]
        out[name] = f"{len(ok)}/{len(v)}번" + (f", 중앙 {np.median(ok):.0f}초, 최대 {ok.max():.0f}초" if len(ok) else "")
    out["전환 전에 이미 그 상태였던 전환"] = str(already)
    return out


if __name__ == "__main__":
    results = {path: score(read_ticks(path)) for path in sys.argv[1:]}
    for n, path in enumerate(results, 1):
        print(f"[{n}] {path}")
    for key in next(iter(results.values())):
        print(f"{key:<24}" + " | ".join(f"{r[key]:<28}" for r in results.values()))
