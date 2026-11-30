"""흩어져 있는 참값을 표 하나로 모은다:  OUT/truth.tsv

    python eval/truth.py

줄 하나가 구간 하나다: 세션, 시작, 끝(유닉스 초), 상태, 호흡수(모르면 빈칸), 자리, 출처.
상태는 넷이다.
    숨     대상(인형이나 사람)이 숨 쉬는 중이고 큰 움직임이 없다
    멈춤   대상이 있는데 숨이 없다(인형 끔·멈춤, 사람 숨 참기)
    빈방   아무도 없다
    멈춤*  인형은 멈췄지만 사람이 집 안(다른 방)에 있다. 사람의 숨이 잡힐 수 있어서 '숨 없음'으로 쓰지 않는다
    움직임 사람이 드나들거나 움직이는 중(호흡/무호흡으로 판정하면 안 되는 구간)

출처는 셋이고 새로 붙인 참값은 없다.
    손표    csi-pipeline/data/truth/segments.tsv 의 use=score 줄(마커를 사람이 옮긴 표)
    마커    11-29에 마커에서 옮긴 구간(eval/spans.py; 손표에 없는 날과, 손표가 '모름'으로 둔 11-02·11-16 구간, 10월 집 사람 녹화)
    인형    집 녹화의 doll.jsonl 상태 기록(1=숨, 2=멈춤, 0=꺼짐)
"""
import csv
import datetime as dt
import json
from pathlib import Path

import common
import spans

KST = dt.timezone(dt.timedelta(hours=9))
SEGMENTS = Path.home() / ".projects/wifi-csi-tests/csi-pipeline/data/truth/segments.tsv"
REC = Path("/mnt/tank/wifi-csi/recordings")
HOME = ["20261120_100956_home_doll", "20261121_232541_home_doll_night", "20261122_085916_home_doll_day2",
        "20261122_181753_home_doll_bedroom", "20261123_094743_home_doll_bedroom2"]


# 집 녹화에서 집이 비어 있던 시간(이 시각 전). 기록: 11-20은 18시까지 빈집(docs/DATA.md). 나머지는 사람이 집에 있었다
EMPTY_HOUSE = {"20261120_100956_home_doll": dt.datetime(2026, 11, 20, 18, 0, tzinfo=KST).timestamp()}


def hand_rows():
    for r in csv.DictReader(open(SEGMENTS, encoding="utf-8"), delimiter="\t"):
        if r["use"] != "score":
            continue
        subject, breathing, motion = r["subject"], r["breathing"], r["motion"]
        if subject == "none":
            # 집 녹화에서 '침실이 비었다'는 줄은 사람이 다른 방에 있을 때다. 집 안에 숨이 있으므로 '숨 없음'으로 쓰지 않는다
            state = "멈춤*" if r["place"] == "bedroom" else "빈방"
        elif subject == "person" and motion != "none" and r["place"] == "lab":
            state = "움직임"  # 연구실의 사람 구간은 드나든 시간이다
        elif breathing == "breathing":
            state = "숨"
        elif breathing == "stopped":
            # 10-21 10:57~11:05: '인형 끔' 마커로 붙인 구간인데 15회/분과 30회/분이 주변의 80배로 솟아 있다(eval/pipes.py).
            # 인형이 돌고 있었을 수 있어서 '숨 없음'으로 쓰지 않는다
            state = "멈춤?" if r["recording"].startswith("20261021_100957") else "멈춤"
        else:
            continue
        yield r["recording"], float(r["start_s"]), float(r["end_s"]), state, r["rate_per_min"], f"{subject}/{r['place']}", "손표"


def doll_rows(session):
    """조회가 3초 넘게 끊기면 구간을 끊는다(doll_truth.py와 같다)."""
    cur = None
    empty_until = EMPTY_HOUSE.get(session, 0.0)
    stop = lambda t: "멈춤" if t < empty_until else "멈춤*"
    names = {1: lambda t: "숨", 2: stop, 0: stop}
    for line in open(REC / session / "doll.jsonl", encoding="utf-8"):
        r = json.loads(line)
        if "status" not in r:
            continue
        s, t = r["status"], (r["t0"] + r["t1"]) / 2
        key = (s["st"], s["cfg"]["bpm"], s["cfg"]["depth"])
        if cur and cur[2] == key and t - cur[1] < 3:
            cur[1] = t
            continue
        if cur and cur[2][0] in names:
            yield session, cur[0], cur[1], names[cur[2][0]](cur[1]), cur[2][1] if cur[2][0] == 1 else "", f"doll/home/st{cur[2][0]}/깊이{cur[2][2]}", "인형"
        cur = [t, t, key]
    if cur and cur[2][0] in names:
        yield session, cur[0], cur[1], names[cur[2][0]](cur[1]), cur[2][1] if cur[2][0] == 1 else "", f"doll/home/st{cur[2][0]}/깊이{cur[2][2]}", "인형"


def main():
    rows = [*hand_rows(), *spans.rows(), *spans.night_rows()]
    for s in HOME:
        rows += list(doll_rows(s))
    rows.sort(key=lambda r: (r[0], r[1]))
    common.OUT.mkdir(parents=True, exist_ok=True)
    with open(common.OUT / "truth.tsv", "w", encoding="utf-8") as f:
        f.write("session\tstart_s\tend_s\tstate\trate\twhere\tsource\tstart_kst\tminutes\n")
        for s, a, b, state, rate, where, src in rows:
            f.write(f"{s}\t{a:.2f}\t{b:.2f}\t{state}\t{rate}\t{where}\t{src}\t{dt.datetime.fromtimestamp(a, KST):%m-%d %H:%M:%S}\t{(b - a) / 60:.1f}\n")
    tot = {}
    for s, a, b, state, *_ in rows:
        tot[(s, state)] = tot.get((s, state), 0) + (b - a) / 60
    for (s, state), m in sorted(tot.items()):
        print(f"{s:45s}{state}\t{m:7.1f}분")


if __name__ == "__main__":
    main()
