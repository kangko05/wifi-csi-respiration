"""후보 표(OUT/feat)에 참값을 붙인다. 채점과 특징 확인이 같이 쓴다.

창(60초) 전체가 참값 구간 하나 안에 들어 있는 갱신만 쓴다. 후보마다 딱지 하나:
     1  숨: 숨 구간이고 호흡수를 알며 후보의 호흡수가 참값 ±1회/분 안
     0  숨 아님: 멈춤·빈방 구간의 후보 전부, 그리고 숨 구간에서 참값과 다른 자리의 후보(잡음 봉우리)
    -1  안 씀: 참값 호흡수의 배음·절반 자리, 호흡수를 모르는 숨 구간, 움직임 구간, 구간 밖
"""
import os

import numpy as np

import common
import score

WINDOW_S = 60.0

# 무게와 선을 잡는 데 쓰는 녹화(연구실·회의실). 이 목록은 고정한다. 바뀌면 앞뒤 판을 비교할 수 없다.
# 여기 없는 녹화(집 전부)는 맞추는 데 쓰지 않고 채점만 한다.
MEETING_SESSIONS = ("20261020_104818_lab-20261020", "20261021_100957_lab-20261021", "20261102_115648_demo", "20261102_121157_demo",
       "20261103_114420_demo", "20261103_131355_demo", "20261105_152706_demo", "20261113_110932_demo",
       "20261116_150622_demo", "20261118_150245_lab_doll", "20261124_152733_meeting_doll")

FIT = MEETING_SESSIONS

# 집에서 사람이 잔 밤 녹화 가운데 빈집 구간이 있는 것. 사람 숨은 호흡수 참값이 없어 '숨'으로는 못 쓰고,
# 빈집 구간의 후보만 '숨 아님'으로 들어간다. 10-19 밤과 집 인형 녹화는 넣지 않고 채점에만 쓴다.
HOME_EMPTY = ("20261018_154825_night-20261018-r1", "20261018_174004_night-20261018-r1", "20261018_191457_night-20261018-r4",
              "20261018_213527_night-20261018-r5", "20261020_215022_night-20261020", "20261021_225802_night-20261021")
if os.environ.get("HOME_EMPTY"):  # 시험용: HOME_EMPTY=1이면 위 녹화도 맞추는 데 넣는다. 저장한 무게표는 이것 없이 만든 것이다
    FIT = FIT + HOME_EMPTY

# 무게를 잡을 때 '숨' 후보로 쓰지 않는 녹화: docs/DATA.md(11-27, 이전 기록만으로 붙인 등급)에서 인형이 '나쁨'이거나 기록이 없는 날.
# 참값 호흡수 자리에 우연히 선 잡음 봉우리가 '숨'으로 들어가는 것을 막으려는 것이다. 채점에서는 빼지 않는다.
WEAK_DAYS = ("20261120_100956_home_doll", "20261122_181753_home_doll_bedroom", "20261124_152733_meeting_doll",
             "20261115_190704_newboard_test", "20261122_085916_home_doll_day2", "20261123_094743_home_doll_bedroom2")


def load(name):
    """세션.스트림 하나의 dict: t, skipped, quality, tick, cand, 그리고 갱신·후보마다의 참값."""
    session = name.rsplit(".", 1)[0]
    z = dict(np.load(common.OUT / "feat" / f"{name}.npz"))
    truth = score.load_truth().get(session, [])
    n = len(z["t"])
    state = np.full(n, "", dtype=object)
    rpm = np.full(n, np.nan)
    src = np.full(n, "", dtype=object)
    where = np.full(n, "", dtype=object)
    for a, b, st, r, w, s in truth:
        m = (z["t"] - WINDOW_S >= a) & (z["t"] < b)
        state[m], rpm[m], src[m], where[m] = st, (r if r else np.nan), s, w
    rate = z["cand"][:, 0]
    k = z["tick"].astype(int)
    lab = np.full(len(rate), -1)
    quiet = np.isin(state[k], ("멈춤", "빈방"))
    lab[quiet] = 0
    known = (state[k] == "숨") & np.isfinite(rpm[k])
    r = rpm[k]
    hit = known & (np.abs(rate - r) <= 1)
    harm = known & ((np.abs(rate - 2 * r) <= 2) | (np.abs(rate - 3 * r) <= 3) | (np.abs(rate - r / 2) <= 1))
    lab[known & ~hit & ~harm] = 0
    lab[hit] = 1
    train = lab.copy()
    if session in WEAK_DAYS:
        train[train == 1] = -1
    z.update(state=state, rpm=rpm, src=src, where=where, label=lab, train=train, name=name)
    return z


def names(stream="r1n2"):
    return sorted(p.stem for p in (common.OUT / "feat").glob(f"*.{stream}.npz"))
