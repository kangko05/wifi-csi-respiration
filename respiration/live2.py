"""링크 여럿을 함께 읽어, 링크마다 judge2로 판정하고 Fuser로 합쳐 갱신마다 한 줄씩 찍는다.

    python live2.py ~/rec/20261116_150622_demo                         # 쉬지 않고 끝까지 (r1n2, r2n2)
    python live2.py ~/rec/20261116_150622_demo --speed 1 --out t.tsv   # 녹화 속도로 재생
    python live2.py ~/rec/지금_녹화_중 --follow                          # 쓰는 중인 폴더 따라가기

live.py와 같은 일을 링크 여럿에 한다. 갱신은 첫 패킷의 host 시각 + 5초·k 경계마다 한 번이고, 모든 링크가 같은 경계를 쓴다.
링크 하나의 흐름:  패킷 → 창(60초) → pipeline.run → features.extract(후보와 특징) → judge2.Judge(점수, 상태)
그 다음 judge2.Fuser가 링크들의 상태를 하나로 합친다. 무게표는 링크마다 model.<링크>.json이다.

갱신 주기는 5초로 고정이다. 무게표의 선이 '갱신 몇 번을 이어 보는가'로 잡혀 있어서 주기를 바꾸면 선을 다시 잡아야 한다.
"""

import argparse
import datetime as dt
import sys
import time
from collections import deque

import numpy as np

import features
import judge2
import live
import pipeline
import stream
from window import Window

KST = dt.timezone(dt.timedelta(hours=9))
UPDATE_S, WINDOW_S = 5.0, 60.0
STALE_S = 10.0  # 링크에 이만큼 새 패킷이 없으면 그 링크의 창은 쓰지 않는다


class Link:
    def __init__(self, name):
        self.name = name
        self.window = None
        self.pending = []  # 읽었지만 아직 창에 안 넣은 묶음
        self.seen_ns = None  # 읽은 마지막 패킷의 host 시각
        self.pushed_ns = None  # 창에 넣은 마지막 패킷의 host 시각
        self.done = False
        self.fixed_seq = None  # 패킷 번호가 늘 같은 링크인가(첫 묶음에서 정한다)
        self.count = 0

    def take(self, b):
        if self.fixed_seq is None and len(b.packet_seq) > 1:
            self.fixed_seq = bool((b.packet_seq == b.packet_seq[0]).all())
        if self.fixed_seq:
            # r2n2는 패킷 번호가 고정이라 창 점검(번호가 이어지는가)에 걸린다. 받은 순서로 번호를 매긴다.
            # 이 링크에서는 빠진 패킷을 번호로 알 수 없고, 시각 간격으로만 안다
            b = stream.Batch(b.csi, b.board_time_us, b.rssi, b.agc, b.fft_gain,
                             np.arange(self.count, self.count + len(b.packet_seq), dtype=np.uint32), b.boot_id, b.host_ns)
        self.count += len(b.packet_seq)
        self.pending.append(b)
        self.seen_ns = int(b.host_ns[-1])

    def update(self, edge_ns):
        """경계 앞에 도착한 패킷까지 창에 넣고 판정한다."""
        ready, rest = [], []
        for b in self.pending:
            late = np.flatnonzero(b.host_ns.astype(np.int64) >= edge_ns)
            if rest or (len(late) and late[0] == 0):
                rest.append(b)  # 경계는 도착 순서로 넘는다
            elif len(late):
                ready.append(live._part(b, slice(0, int(late[0]))))
                rest.append(live._part(b, slice(int(late[0]), None)))
            else:
                ready.append(b)
        self.pending = rest
        if ready:
            if self.window is None:
                self.window = Window(WINDOW_S, n_bins=ready[0].csi.shape[1])
            for part in live._same_boot(ready):
                self.window.push(part.csi, part.board_time_us, part.boot_id, part.rssi, part.agc, part.fft_gain, part.packet_seq)
            self.pushed_ns = int(ready[-1].host_ns[-1])
        if self.pushed_ns is None or edge_ns - self.pushed_ns > STALE_S * 1e9:
            return None
        return self.window


def windows(sources, *, follow=False):
    """같은 경계 직전의 링크별 창. 창은 다음 갱신 전까지 유효하고 오래된 링크는 None이다."""
    links = {name: Link(name) for name in sources}
    readers = {name: iter(src) for name, src in sources.items()}
    latest_ns = None
    arrived_ns = None
    step_ns = int(round(UPDATE_S * 1e9))
    edge_ns = None
    while True:
        for name, link in links.items():
            # 이 링크가 다음 경계를 넘을 때까지 읽는다. None은 '지금은 새 패킷이 없다'(따라가는 중)
            while not link.done and (edge_ns is None or link.seen_ns is None or link.seen_ns < edge_ns):
                b = next(readers[name], StopIteration)
                if b is StopIteration:
                    link.done = True
                elif b is None:
                    break
                else:
                    link.take(b)
                    if latest_ns is None or link.seen_ns > latest_ns:
                        latest_ns = link.seen_ns
                        if follow:
                            arrived_ns = time.monotonic_ns()
                    if edge_ns is None:
                        break
        if edge_ns is None and latest_ns is not None:
            edge_ns = min(int(link.pending[0].host_ns[0]) for link in links.values() if link.pending) + step_ns
            continue
        horizon = latest_ns
        if follow and arrived_ns is not None and not all(link.done for link in links.values()):
            horizon += time.monotonic_ns() - arrived_ns
        if edge_ns is not None and horizon >= edge_ns:
            yield edge_ns / 1e9, {name: link.update(edge_ns) for name, link in links.items()}
            edge_ns += step_ns
        elif all(link.done for link in links.values()):
            return


def run(sources, on_tick=None, *, follow=False, meeting_model=None):
    """공통 5초 경계에서 각 링크를 판정하고 합친다."""
    if meeting_model is not None:
        import meeting_judge
        system = meeting_judge.System(meeting_judge.Model.load(meeting_model), sources.keys())
    else:
        judges = {}
        for name in sources:
            model = judge2.Model.load(name)
            judges[name] = judge2.Judge(model, model.config(switch=False, update_s=UPDATE_S, window_s=WINDOW_S))
        fuser = judge2.Fuser(WINDOW_S)

    for time_s, available in windows(sources, follow=follow):
        began = time.perf_counter()
        if meeting_model is not None:
            inputs = {name: features.meeting(window) for name, window in available.items()}
            state, by, ticks = system.decide(inputs, time_s)
        else:
            ticks = {}
            for name, window in available.items():
                if window is None:
                    ticks[name] = judges[name].decide(None, np.empty((0, len(judge2.CAND))), time_s, skipped=True)
                else:
                    ticks[name] = judges[name].feed(window, pipeline.run(window), time_s)
            state, by = fuser.feed(time_s, {name: (tick.state, tick.why) for name, tick in ticks.items()})
        if on_tick:
            on_tick(time_s, state, by, ticks, (time.perf_counter() - began) * 1e3)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("session_dir")
    p.add_argument("--streams", nargs="+", default=["r1n2", "r2n2"])
    p.add_argument("--speed", type=float, default=None, help="재생 배속. 없으면 쉬지 않고 읽는다")
    p.add_argument("--follow", action="store_true", help="녹화 중인 폴더를 따라간다")
    p.add_argument("--out", default=None, help="갱신마다 탭 구분 한 줄을 쓸 파일")
    p.add_argument("--meeting-model", metavar="JSON", help="진폭·CIR·위상 후보 특징으로 학습한 회의실 모델")
    a = p.parse_args(argv)

    out = open(a.out, "w", encoding="utf-8") if a.out else None
    head = ["time_s", "state", "why", "rate_per_min", "score", "link"] + [f"{n}_{c}" for n in a.streams for c in ("state", "why", "rate", "score")] + ["proc_ms"]
    if out:
        out.write("\t".join(head) + "\n")
    proc = deque(maxlen=720)  # 최근 한 시간 처리 통계
    tick_count = 0

    def on_tick(time_s, state, by, ticks, proc_ms):
        nonlocal tick_count
        tick_count += 1
        t = ticks[by]
        row = [f"{time_s:.3f}", state, t.why, f"{t.rate_per_min:.3f}", f"{t.score:.3f}", by]
        for n in a.streams:
            row += [ticks[n].state, ticks[n].why, f"{ticks[n].rate_per_min:.1f}", f"{ticks[n].score:.2f}"]
        row.append(f"{proc_ms:.1f}")
        clock = dt.datetime.fromtimestamp(time_s, KST).strftime("%H:%M:%S")
        print(clock, state, f"({by}: {t.why})", " | ".join(f"{n} {ticks[n].state} {ticks[n].rate_per_min:.1f}" for n in a.streams), f"{proc_ms:.0f} ms", flush=True)
        if out:
            out.write("\t".join(row) + "\n")
            out.flush()
        proc.append(proc_ms)

    try:
        run({n: stream.read(a.session_dir, n, a.speed, a.follow) for n in a.streams}, on_tick, follow=a.follow, meeting_model=a.meeting_model)
    except KeyboardInterrupt:
        print("중단", file=sys.stderr)
    finally:
        if out:
            out.close()
        if proc:
            q = np.percentile(proc, [50, 95, 100])
            print(f"갱신 {tick_count}번, 최근 {len(proc)}회 처리 시간 중앙값 {q[0]:.0f} ms, 95% {q[1]:.0f} ms, 최댓값 {q[2]:.0f} ms", file=sys.stderr)


if __name__ == "__main__":
    main()
