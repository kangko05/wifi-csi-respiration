"""저장된 스트림에서 갱신(5초)마다 후보 전부의 특징을 뽑아 저장한다.

    python eval/run_feat.py <세션.스트림> [...]     →  OUT/feat/<세션.스트림>.npz

    t        (갱신,)        갱신 시각(유닉스 초)
    skipped  (갱신,)        처리하지 않은 창이면 True
    quality  (갱신, Q)      features.QUALITY
    tick     (후보,)        그 후보가 속한 갱신 번호
    cand     (후보, F)      features.CAND

    python eval/run_feat.py --direct <녹화 폴더> <스트림 ...>   저장해 둔 원본 없이 바로 읽는다

긴 녹화는 15분 조각으로 나눠 여러 프로세스로 돈다. 조각마다 앞 70초를 더 읽어 첫 창을 채운다.
창 하나의 값은 그 창만으로 정해지므로 나눠도 값은 같다. 갱신 경계만 live.py와 다를 수 있다.
"""
import datetime as dt
import re
import sys
import tempfile
from multiprocessing import Pool
from pathlib import Path

import numpy as np

import common
import features
import stream

PIECE_S, LEAD_S = 900.0, 70.0


class Collect:
    def __init__(self, start_s):
        self.start_s = start_s

    def feed(self, window, result, time_s):
        if time_s < self.start_s:
            return None
        f = features.extract(window, result)
        return time_s, bool(result.skipped), f.quality, f.cands


def piece(args):
    name, lo, hi, start_s = args
    got = [g for g in common.replay(common.RAW / name, Collect(start_s), lo=lo, hi=hi, count_seq=name.endswith("r2n2")) if g is not None]
    return name, start_s, got


def plan(name):
    host = np.load(common.RAW / name / "host_time_ns.npy", mmap_mode="r")
    t = np.asarray(host).astype(np.int64) / 1e9
    out = []
    for start in np.arange(t[0], t[-1], PIECE_S):
        lo = int(np.searchsorted(t, start - LEAD_S))
        hi = int(np.searchsorted(t, start + PIECE_S))
        out.append((name, lo, hi, float(start) if lo > 0 else 0.0))
    return out


def save(name, pieces):
    rows = [g for _, got in sorted(pieces, key=lambda p: p[0]) for g in got]
    t = np.array([r[0] for r in rows])
    rows = [r for r, k in zip(rows, np.r_[True, np.diff(t) > 0]) if k]  # 조각 경계에서 겹친 갱신을 뺀다
    out = common.OUT / "feat" / f"{name}.npz"
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez(out, t=np.array([r[0] for r in rows]), skipped=np.array([r[1] for r in rows]),
             quality=np.array([r[2] for r in rows]).reshape(len(rows), -1),
             tick=np.concatenate([np.full(len(r[3]), i) for i, r in enumerate(rows)]),
             cand=np.concatenate([r[3] for r in rows]),
             cand_names=np.array(features.CAND), quality_names=np.array(features.QUALITY))
    print(name, "갱신", len(rows), "처리 안 함", int(sum(r[1] for r in rows)), "후보", int(sum(len(r[3]) for r in rows)), flush=True)


CHUNKS = 3  # 바로 읽을 때 조각 하나에 드는 chunk 수(10분짜리 3개). 앞 chunk 하나를 더 읽어 첫 창을 채운다


def chunk_time(path):
    m = re.search(r"chunk_(\d{8})_(\d{6})", path.name)
    return dt.datetime.strptime(m[1] + m[2], "%Y%m%d%H%M%S").replace(tzinfo=dt.timezone(dt.timedelta(hours=9))).timestamp()


class Keep(Collect):
    """창 점검이 죽어도 그때까지 모은 것을 잃지 않게 직접 모은다."""

    def __init__(self, start_s):
        super().__init__(start_s)
        self.rows = []

    def feed(self, window, result, time_s):
        self.rows.append(super().feed(window, result, time_s))


def direct_piece(args):
    """chunk 몇 개만 바로가기로 모은 임시 폴더를 stream.read로 읽는다. 창 점검이 죽으면(보드 시각이 거꾸로 감) 그 창을 버리고 이어 읽는다."""
    name, stream_name, paths, start_s, end_s = args
    keep, broke = Keep(start_s), 0
    with tempfile.TemporaryDirectory() as tmp:
        for q in paths:
            (Path(tmp) / q.name).symlink_to(q)
        source = stream.read(tmp, stream_name)
        while True:
            try:
                common.replay(None, keep, source=source)
                break
            except ValueError:
                broke += 1
    return name, start_s, [g for g in keep.rows if g is not None and g[0] < end_s], broke


def direct(session_dir, stream_names):
    """저장해 둔 원본이 없는 녹화: 녹화 폴더의 chunk를 CHUNKS개씩 나눠 여러 프로세스로 바로 읽는다."""
    chunks = sorted(Path(session_dir).glob(stream.CHUNK_GLOB))
    jobs, left, parts = [], {}, {}
    for stream_name in stream_names:
        name = f"{Path(session_dir).name}.{stream_name}"
        for i in range(0, len(chunks), CHUNKS):
            end = chunk_time(chunks[i + CHUNKS]) if i + CHUNKS < len(chunks) else float("inf")
            jobs.append((name, stream_name, chunks[max(i - 1, 0) : i + CHUNKS], chunk_time(chunks[i]) if i else 0.0, end))
        left[name] = len(range(0, len(chunks), CHUNKS))
    with Pool(11) as pool:
        for name, start, got, broke in pool.imap_unordered(direct_piece, jobs):
            if broke:
                print(name, f"{start:.0f}", "창 점검이 죽어 이어 읽음", broke, flush=True)
            parts.setdefault(name, []).append((start, got))
            if len(parts[name]) == left[name]:
                save(name, parts.pop(name))


def main():
    if sys.argv[1] == "--direct":
        return direct(sys.argv[2], sys.argv[3:])
    plans = sorted((plan(name) for name in sys.argv[1:]), key=len)  # 짧은 녹화부터 끝낸다
    left = {p[0][0]: len(p) for p in plans}
    parts = {}
    with Pool(11) as pool:
        for name, start, got in pool.imap_unordered(piece, [j for p in plans for j in p]):
            parts.setdefault(name, []).append((start, got))
            if len(parts[name]) == left[name]:
                save(name, parts.pop(name))


if __name__ == "__main__":
    main()
