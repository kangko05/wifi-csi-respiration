"""녹화 하나를 한 번 읽어 스트림마다 .npy 묶음으로 저장한다. 판정을 고칠 때마다 gz를 다시 풀지 않으려는 것이다.

ksrv에서 돌린다(노트북은 /mnt/tank에 쓸 권한이 없다):
    /tank/wifi-csi/venv/bin/python cache_raw.py <세션 폴더> [...]

저장: RAW/<세션>.<스트림>/{iq,board_time_us,host_time_ns,boot_id,packet_seq,rssi,agc,fft_gain}.npy
값은 newpipe.reading이 읽은 그대로다(정렬·거르기 없음). 이미 있으면 건너뛴다.
"""
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(Path.home() / ".projects/wifi-csi-tests/csi-pipeline")]
from newpipe import reading

RAW = Path("/tank/wifi-csi/cache/resp-try02/raw")
FIELDS = ("iq", "board_time_us", "host_time_ns", "boot_id", "packet_seq", "rssi", "agc", "fft_gain")


def stream_names(rec):
    """r{방}n{노드}. 같은 방·노드에 칸 수가 다른 스트림이 둘이면 b{칸}을 붙인다(run_all.py와 같은 규칙)."""
    out = {}
    for k in rec.streams:
        twins = sum(1 for j in rec.streams if (j.room, j.node) == (k.room, k.node))
        out[f"r{k.room}n{k.node}" + ("" if twins == 1 else f"b{k.bins}")] = k
    return out


def main():
    for session in map(Path, sys.argv[1:]):
        if list(RAW.glob(session.name + ".*/done")):
            print(session.name, "있음", flush=True)
            continue
        rec = reading.read_recording(session)
        for name, key in sorted(stream_names(rec).items()):
            p = rec.streams[key]
            n = len(p.host_time_ns)
            if n < 10000:
                continue
            out = RAW / f"{session.name}.{name}"
            out.mkdir(parents=True, exist_ok=True)
            for f in FIELDS:
                np.save(out / f"{f}.npy", getattr(p, f))
            span = (int(p.host_time_ns[-1]) - int(p.host_time_ns[0])) / 1e9
            uniq = len(np.unique(p.packet_seq[:100000]))
            (out / "done").write_text(f"{n}\t{key.bins}\t{span:.1f}\t{uniq}\n")
            print(f"{session.name} {name}: 패킷 {n}, 칸 {key.bins}, {span / 60:.1f}분, {n / max(span, 1):.1f}/s, 앞 10만 순번 고유 {uniq}", flush=True)
        del rec


if __name__ == "__main__":
    main()
