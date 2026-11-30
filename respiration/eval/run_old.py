"""지금 저장소의 judge.Judge(고치기 전 판정기)를 저장된 스트림에 그대로 돌려 판정 기록을 쓴다. 기준선이다.

    python eval/run_old.py <세션.스트림> [...]   →  OUT/old/<세션.스트림>.tsv (time_s, state, held, rate_per_min)
"""
import sys
from multiprocessing import Pool

import common
import judge as old_judge


class Old:
    def __init__(self):
        self.j = old_judge.Judge()

    def feed(self, window, result, time_s):
        t = self.j.feed(result, time_s)
        return f"{t.time_s:.3f}\t{t.state.value}\t{t.held}\t{t.rate_per_min:.3f}"


def one(name):
    rows = common.replay(common.RAW / name, Old())
    out = common.OUT / "old" / f"{name}.tsv"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("time_s\tstate\theld\trate_per_min\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return name, len(rows)


if __name__ == "__main__":
    with Pool(min(10, len(sys.argv) - 1)) as pool:
        for name, n in pool.imap_unordered(one, sys.argv[1:]):
            print(name, n, flush=True)
