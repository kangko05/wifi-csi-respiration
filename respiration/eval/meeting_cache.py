"""실시간 입력과 같은 5초 경계에서 진폭·CIR·위상 후보 특징을 기록한다.

python eval/meeting_cache.py OUTPUT_DIR SESSION [SESSION ...] [--streams r1n2 r2n2]
"""

import argparse
from pathlib import Path

import numpy as np

import common
import features
import live2
import waveform


def collect(session, streams, directory):
    sources = {}
    for name in streams:
        path = common.RAW / f"{session}.{name}"
        if path.is_dir():
            sources[name] = common.batches(path)
    if not sources:
        raise FileNotFoundError(f"{session}: {common.RAW}에 입력 스트림이 없음")
    rows = {name: [] for name in sources}
    for time_s, windows in live2.windows(sources):
        for name, window in windows.items():
            quality, candidates, skipped = features.meeting(window)
            rows[name].append((time_s, skipped, quality, candidates))
    directory.mkdir(parents=True, exist_ok=True)
    for name, ticks in rows.items():
        if not ticks:
            raise ValueError(f"{session}.{name}: 갱신 없음")
        times, skipped, quality, candidates = zip(*ticks)
        counts = [len(c) for c in candidates]
        path = directory / f"{session}.{name}.npz"
        temp = path.with_suffix(".tmp.npz")
        np.savez(temp, t=times, skipped=skipped, quality=quality, tick=np.repeat(np.arange(len(times)), counts),
                 cand=np.concatenate(candidates), cand_names=np.array(features.CAND + waveform.COLUMNS),
                 quality_names=np.array(features.QUALITY))
        temp.replace(path)
        print(f"{path.name}: {len(times)}회 갱신, 후보 {sum(counts)}개", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("sessions", nargs="+")
    parser.add_argument("--streams", nargs="+", default=["r1n2", "r2n2"])
    args = parser.parse_args()
    for session in args.sessions:
        collect(session, args.streams, args.directory)
