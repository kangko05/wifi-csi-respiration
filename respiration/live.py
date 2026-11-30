"""녹화 폴더를 재생하거나 녹화 중인 폴더를 따라가며 갱신마다 pipeline.run → Judge.feed를 돌리고 한 줄씩 찍는다.

    python live.py ~/rec/20261116_150622_demo --stream r1n2                  # 쉬지 않고 끝까지
    python live.py ~/rec/20261116_150622_demo --speed 1 --out ticks.tsv      # 녹화 속도로 재생
    python live.py ~/rec/지금_녹화_중 --follow                                # 쓰는 중인 폴더 따라가기

갱신은 첫 패킷의 host 시각 + update_s·k 경계마다 한 번, 경계 앞에 도착한 패킷까지 넣은 창으로 한다.
판정은 judge.py가 한다. 여기서는 묶음을 창에 넣고, 시간을 재고, 찍기만 한다.
"""

import argparse
import dataclasses
import datetime as dt
import enum
import sys
import time

import numpy as np

import pipeline
import stream
from judge import Judge
from window import Window

KST = dt.timezone(dt.timedelta(hours=9))


@dataclasses.dataclass
class Timing:
    time_s: float  # judge.feed에 준 시각: 이 갱신에 들어간 마지막 패킷의 host 시각(유닉스 초)
    proc_ms: float  # pipeline.run + judge.feed
    delay_s: float  # speed가 있을 때: 마지막 패킷이 실시간으로 도착했어야 할 때부터 판정이 나온 때까지. 없으면 nan


def run(batches, update_s=5.0, window_s=60.0, on_tick=None, on_silence=None, speed=None, silence_s=10.0):
    """batches(stream.read가 내는 Batch 또는 None)를 받아 갱신마다 on_tick(tick, Timing)을 부른다.

    None은 새 입력이 없다는 뜻이다. 데이터가 silence_s초 넘게 안 오면 on_silence(끊긴 초)를 한 번 부른다.
    """
    step_ns = int(round(update_s * 1e9))
    judge = Judge()
    window = None
    pending = []  # 다음 경계 전에 도착해 아직 창에 안 넣은 묶음
    last_ns = None  # 창에 넣은 마지막 패킷의 host_ns
    last_data = time.monotonic()
    silent = False

    def update():
        nonlocal last_ns
        if pending:
            for part in _same_boot(pending):
                window.push(part.csi, part.board_time_us, part.boot_id, part.rssi, part.agc, part.fft_gain, part.packet_seq)
            last_ns = int(pending[-1].host_ns[-1])
            pending.clear()
        time_s = last_ns / 1e9
        began = time.perf_counter()
        tick = judge.feed(pipeline.run(window), time_s)
        proc_ms = (time.perf_counter() - began) * 1e3
        delay = time.monotonic() - (first_mono + (last_ns - first_ns) / 1e9 / speed) if speed else np.nan
        if on_tick:
            on_tick(tick, Timing(time_s, proc_ms, delay))

    for b in batches:
        now = time.monotonic()
        if b is None:
            if not silent and now - last_data > silence_s:
                silent = True
                if on_silence:
                    on_silence(now - last_data)
            continue
        last_data, silent = now, False

        if window is None:
            window = Window(window_s, n_bins=b.csi.shape[1])
            first_ns, first_mono = int(b.host_ns[0]), now
            next_ns = first_ns + step_ns

        i = 0
        while True:
            # 경계는 도착 순서로 넘는다: 경계 이후 시각의 패킷이 처음 온 곳에서 그 앞까지가 이번 갱신
            crossed = np.flatnonzero(b.host_ns[i:].astype(np.int64) >= next_ns)
            if len(crossed) == 0:
                pending.append(_part(b, slice(i, None)))
                break
            j = i + int(crossed[0])
            if j > i:
                pending.append(_part(b, slice(i, j)))
            update()  # 끊김이 경계 여러 개를 건너면 같은 창으로 여러 번 갱신한다
            next_ns += step_ns
            i = j


def _part(b, k):
    return stream.Batch(b.csi[k], b.board_time_us[k], b.rssi[k], b.agc[k], b.fft_gain[k], b.packet_seq[k], b.boot_id, b.host_ns[k])


def _same_boot(batches):
    """이어진 묶음 중 boot_id가 같은 것을 하나로 합친다. 창에 한 번에 넣어도 하나씩 넣은 것과 같다."""
    group = [batches[0]]
    for b in batches[1:]:
        if b.boot_id != group[0].boot_id:
            yield _concat(group)
            group = []
        group.append(b)
    yield _concat(group)


def _concat(group):
    if len(group) == 1:
        return group[0]
    cat = {f.name: np.concatenate([getattr(b, f.name) for b in group]) for f in dataclasses.fields(stream.Batch) if f.name != "boot_id"}
    return stream.Batch(boot_id=group[0].boot_id, **cat)


def _cell(v):
    if isinstance(v, enum.Enum):
        return str(v.value)
    if isinstance(v, (float, np.floating)):
        return f"{v:.3f}" if abs(v) >= 1e6 else f"{v:.4g}"
    return str(v)


def _clock(unix_s):
    return dt.datetime.fromtimestamp(unix_s, KST).strftime("%H:%M:%S")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("session_dir")
    p.add_argument("--stream", default="r1n2")
    p.add_argument("--speed", type=float, default=None, help="재생 배속. 없으면 쉬지 않고 읽는다")
    p.add_argument("--follow", action="store_true", help="녹화 중인 폴더를 따라간다")
    p.add_argument("--out", default=None, help="갱신마다 탭 구분 한 줄을 덧붙일 파일")
    p.add_argument("--update", type=float, default=5.0, help="갱신 주기(초)")
    p.add_argument("--window", type=float, default=60.0, help="창 길이(초)")
    a = p.parse_args(argv)

    out = open(a.out, "a", encoding="utf-8") if a.out else None
    header = []
    proc = []

    def emit(line):
        print(line, flush=True)
        if out:
            out.write(line + "\n")
            out.flush()

    def on_tick(tick, timing):
        if not header:
            header.extend(["clock", *(f.name for f in dataclasses.fields(tick)), "proc_ms", "delay_s"])
            emit("\t".join(header))
        values = [getattr(tick, f.name) for f in dataclasses.fields(tick)]
        emit("\t".join([_clock(timing.time_s), *map(_cell, values), f"{timing.proc_ms:.1f}", _cell(timing.delay_s)]))
        proc.append(timing.proc_ms)

    def on_silence(seconds):
        emit(f"# {_clock(time.time())} 입력 끊김({seconds:.0f} s 동안 새 패킷 없음)")

    try:
        run(stream.read(a.session_dir, a.stream, a.speed, a.follow), a.update, a.window, on_tick, on_silence, a.speed)
    except KeyboardInterrupt:
        print("중단", file=sys.stderr)
    finally:
        if out:
            out.close()
        if proc:
            q = np.percentile(proc, [50, 95, 100])
            print(f"갱신 {len(proc)}번, 처리 시간 중앙값 {q[0]:.0f} ms, 95% {q[1]:.0f} ms, 최댓값 {q[2]:.0f} ms", file=sys.stderr)


if __name__ == "__main__":
    main()
