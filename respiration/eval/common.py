"""채점 도구들이 같이 쓰는 것: 저장해 둔 원본을 묶음으로 내기, 갱신마다 처리 결과를 받기.

원본은 eval/cache_raw.py가 ksrv에서 만들어 둔 .npy 묶음이고, 여기서는 /mnt/tank로 읽기만 한다.
갱신 경계와 창에 넣는 방식은 live.run을 그대로 쓴다. 실시간으로 돌 때와 같은 창이 나와야 하기 때문이다.
"""
import os
import sys
from pathlib import Path

# 프로세스를 여럿 띄우므로 프로세스 하나는 스레드 하나만 쓴다. 안 그러면 서로 밀려 수십 배 느려진다
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
import live
import pipeline
import stream

RAW = Path("/mnt/tank/wifi-csi/cache/resp-try02/raw")
OUT = Path.home() / ".cache/respiration-check/try02"


def batches(raw_dir, size=200, lo=0, hi=None, count_seq=False):
    """저장된 스트림 하나를 stream.read와 같은 모양의 묶음으로 낸다. boot_id가 바뀌는 곳에서 묶음을 끊는다.

    count_seq: 패킷 번호를 받은 순서로 새로 매긴다. r2n2는 번호가 고정이라 창 점검에 걸리는데, 그 스트림에 숨이 보이는지만 볼 때 쓴다.
    빠진 패킷을 알 수 없게 되므로 판정 기록에는 쓰지 않는다.
    """
    a = {p.stem: np.load(p, mmap_mode="r") for p in Path(raw_dir).glob("*.npy")}
    hi = len(a["boot_id"]) if hi is None else hi
    boot = np.asarray(a["boot_id"]).astype(np.int64)
    cuts = np.r_[lo, lo + 1 + np.flatnonzero(np.diff(boot[lo:hi])), hi]
    for lo, hi in zip(cuts[:-1], cuts[1:]):
        for i in range(lo, hi, size):
            k = slice(i, min(i + size, hi))
            iq = np.asarray(a["iq"][k])
            yield stream.Batch(
                iq[:, :, 1].astype(np.float32) + 1j * iq[:, :, 0].astype(np.float32),
                np.asarray(a["board_time_us"][k]), np.asarray(a["rssi"][k]), np.asarray(a["agc"][k]),
                np.asarray(a["fft_gain"][k]), np.arange(k.start, k.stop, dtype=np.uint32) if count_seq else np.asarray(a["packet_seq"][k]), int(boot[i]), np.asarray(a["host_time_ns"][k]),
            )


def replay(raw_dir, judge, update_s=5.0, window_s=60.0, lo=0, hi=None, count_seq=False, source=None):
    """judge.feed(창, 처리 결과, 시각)을 갱신마다 부르고 돌려준 것을 차례로 모은다.

    source를 주면 저장해 둔 원본 대신 그 묶음들(stream.read가 내는 것)을 쓴다.
    live.run은 Judge()를 만들어 feed(result, time_s)를 부른다. 그 자리에 judge를 끼워 넣고, 창도 같이 넘긴다.
    """
    out = []
    seen = {}

    class Shim:
        def feed(self, result, time_s):
            got = judge.feed(seen["window"], result, time_s)
            out.append(got)
            return got

    def run(window, *a, **k):
        seen["window"] = window
        return pipeline.run(window, *a, **k)

    class Pipe:
        pass

    Pipe.run = staticmethod(run)
    old = live.Judge, live.pipeline
    live.Judge, live.pipeline = Shim, Pipe
    try:
        live.run(source if source is not None else batches(raw_dir, lo=lo, hi=hi, count_seq=count_seq), update_s, window_s)
    finally:
        live.Judge, live.pipeline = old
    return out
