"""장비에서 ARI2 패킷을 직접 수신해 5초마다 링크별 호흡 상태와 결합 판정을 출력한다."""

import argparse
import datetime as dt
import sys
import time
from collections import deque
from pathlib import Path

import numpy as np

import features
import judge2
import live
import pipeline
import stream
from display import ApneaWait
from window import Window

KST = dt.timezone(dt.timedelta(hours=9))
UPDATE_S, WINDOW_S = 5.0, 60.0
APNEA_WAIT_S = 10.0  # 표시 전 기다림. 11월 회의실 4개 녹화에서 고른 값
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


def run(sources, on_tick=None, *, follow=False, meeting_model=None, fixes=""):
    """공통 5초 경계에서 각 링크를 판정하고 합친다."""
    return decide_windows(sources, windows(sources, follow=follow), on_tick, meeting_model, fixes)


def device_windows(names, blocks):
    links = {name: Link(name) for name in names}
    pickers = {name: stream._Picker(name) for name in names}
    for edge_ns, block in blocks:
        for name, link in links.items():
            if block:
                for batch in pickers[name].batches(block):
                    link.take(batch)
        yield edge_ns / 1e9, {name: link.update(edge_ns) for name, link in links.items()}


def decide_windows(sources, updates, on_tick, meeting_model, fixes=""):
    if meeting_model is not None:
        import meeting_judge
        system = meeting_judge.System(meeting_judge.Model.load(meeting_model), sources, meeting_judge.Fixes.parse(fixes))
    else:
        judges = {}
        for name in sources:
            model = judge2.Model.load(name)
            judges[name] = judge2.Judge(model, model.config(switch=False, update_s=UPDATE_S, window_s=WINDOW_S))
        fuser = judge2.Fuser(WINDOW_S)

    for time_s, available in updates:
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


def meeting_judge_fixes():
    import meeting_judge

    return meeting_judge.ADOPTED


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("session_dir", nargs="?", help="기존 녹화를 재생할 때만 지정")
    p.add_argument("--serial", metavar="PORT", help="ARI2 보드의 USB 포트")
    p.add_argument("--baud", type=int, default=921600)
    p.add_argument("--bind", default="0.0.0.0", help="UDP 수신 인터페이스 주소")
    p.add_argument("--port", type=int, default=3334, help="UDP 수신 포트")
    p.add_argument("--streams", nargs="+", default=["r1n2", "r2n2"])
    p.add_argument("--speed", type=float, default=None, help="재생 배속. 없으면 쉬지 않고 읽는다")
    p.add_argument("--follow", action="store_true", help="녹화 중인 폴더를 따라간다")
    p.add_argument("--out", default=None, help="갱신마다 탭 구분 한 줄을 쓸 파일")
    models = p.add_mutually_exclusive_group()
    models.add_argument("--meeting-model", metavar="JSON", default=Path(__file__).with_name("model.meeting.json"),
                        help="회의실 모델 JSON 경로 (기본값: 동봉 모델)")
    models.add_argument("--link-models", action="store_true", help="링크별 모델 사용 (r1n2, r2n2)")
    p.add_argument("--fix", default=meeting_judge_fixes(), help="켤 판정 고침의 쉼표 목록. 빈 문자열이면 고치기 전 판정")
    p.add_argument("--apnea-wait", type=float, default=APNEA_WAIT_S, metavar="SECONDS",
                   help="판정기의 무호흡이 이만큼 이어진 뒤에 무호흡을 표시한다. 0이면 바로 표시한다")
    a = p.parse_args(argv)

    if a.session_dir and a.serial:
        p.error("USB 장비 입력과 녹화 재생은 동시에 지정할 수 없습니다")
    if not a.session_dir and (a.follow or a.speed is not None):
        p.error("--follow와 --speed는 녹화 재생 옵션입니다")

    out = open(a.out, "w", encoding="utf-8") if a.out else None
    head = ["time_s", "state", "why", "rate_per_min", "score", "link"] + [f"{n}_{c}" for n in a.streams for c in ("state", "why", "rate", "score")] + ["proc_ms", "detector_state"]
    if out:
        out.write("\t".join(head) + "\n")
    proc = deque(maxlen=720)  # 최근 한 시간 처리 통계
    tick_count = 0
    display = ApneaWait(a.apnea_wait)

    def on_tick(time_s, state, by, ticks, proc_ms):
        nonlocal tick_count
        tick_count += 1
        t = ticks[by]
        shown = display.update(time_s, state)
        row = [f"{time_s:.3f}", shown, t.why, f"{t.rate_per_min:.3f}", f"{t.score:.3f}", by]
        for n in a.streams:
            row += [ticks[n].state, ticks[n].why, f"{ticks[n].rate_per_min:.1f}", f"{ticks[n].score:.2f}"]
        row += [f"{proc_ms:.1f}", state]
        clock = dt.datetime.fromtimestamp(time_s, KST).strftime("%H:%M:%S")
        reason = f"{by}: {t.why}" if shown == state else f"무호흡 확인 중, {by}: {t.why}"
        print(clock, shown, f"({reason})", " | ".join(f"{n} {ticks[n].state} {ticks[n].rate_per_min:.1f}" for n in a.streams), f"{proc_ms:.0f} ms", flush=True)
        if out:
            out.write("\t".join(row) + "\n")
            out.flush()
        proc.append(proc_ms)

    try:
        model = None if a.link_models else a.meeting_model
        if a.session_dir:
            sources = {n: stream.read(a.session_dir, n, a.speed, a.follow) for n in a.streams}
            run(sources, on_tick, follow=a.follow, meeting_model=model, fixes=a.fix)
        else:
            import device
            from contextlib import closing

            with device.receiver(a.bind, a.port, a.serial, a.baud) as receive:
                with closing(device.blocks(receive, UPDATE_S)) as blocks:
                    decide_windows(a.streams, device_windows(a.streams, blocks), on_tick, model, a.fix)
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
