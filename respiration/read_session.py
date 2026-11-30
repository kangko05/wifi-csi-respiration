"""직접 측정한 ARI2 녹화 세션 하나 읽기 (csidata 서버가 생기기 전까지 임시).

디코딩은 csi-pipeline의 `newpipe.reading`을 그대로 쓴다. 값은 저장된 그대로이고 정렬·필터·보정이 없다.
`chunk_*.ari.gz`(메인 중계)와 `stream_*.bin + index.tsv`(11월 집 녹화)를 둘 다 읽는다.

    from read_session import read_session
    s = read_session("20261116_150622_demo")
    s.streams                 # ['r1n1', 'r1n2', ...]
    x = s.stream("r1n2")      # x.csi (P, B) complex64, x.t_s, x.host_ns, x.rssi, ...
    s.markers                 # [(unix_ns, "2026-11-16T15:09:13.251", "인형 켬"), ...]
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import sys
from pathlib import Path

import numpy as np

PIPELINE = Path.home() / ".projects/wifi-csi-tests/csi-pipeline"
RECORDINGS = Path("/mnt/tank/wifi-csi/recordings")  # 노트북의 ksrv /tank 마운트 위치
KST = dt.timezone(dt.timedelta(hours=9))
CACHE = (
    Path.home() / ".cache/read_session"
)  # 한 번 읽은 세션의 디코딩 결과(newpipe save_recording 그대로)

sys.path.insert(0, str(PIPELINE))
from newpipe import reading  # noqa: E402


@dataclasses.dataclass
class Stream:
    """스트림 하나. 모든 배열의 첫 축 길이는 P(패킷 수), 파일 순서 그대로."""

    name: str
    csi: np.ndarray  # (P, B) complex64, real + 1j*imag, 모든 칸
    t_s: (
        np.ndarray
    )  # (P,) float64, 세션 첫 패킷의 host 시각 기준 초(host 시각은 여러 패킷이 공유)
    host_ns: np.ndarray  # (P,) uint64, unix ns
    packets: object  # newpipe.shapes.StreamPackets 원본(board_time_us, packet_seq, agc, fft_gain, ...)
    markers: list  # [(t_s와 같은 기준 초, 시각 "HH:MM:SS.fff" KST, 글)]
    t0_ns: int  # t_s = 0인 unix ns

    @property
    def clock(self) -> np.ndarray:
        """패킷마다 수신 시각(KST), datetime64[ms]."""
        return (self.host_ns.astype(np.int64) // 1_000_000 + 9 * 3_600_000).astype("datetime64[ms]")

    def to_s(self, when) -> float:
        """초(그대로) 또는 시각 글자("15:09:13", "15:09:13.5", "2026-11-16 15:09:13")를 t_s 기준 초로."""
        if not isinstance(when, str):
            return float(when)
        start = dt.datetime.fromtimestamp(self.t0_ns / 1e9, KST)
        if "-" in when:
            moment = dt.datetime.fromisoformat(when.replace(" ", "T")).replace(tzinfo=KST)
        else:
            moment = dt.datetime.combine(start.date(), dt.time.fromisoformat(when), KST)
            if moment < start - dt.timedelta(minutes=1):  # 자정을 넘긴 녹화: 다음 날의 그 시각
                moment += dt.timedelta(days=1)
        return (moment.timestamp() * 1e9 - self.t0_ns) / 1e9

    def __getattr__(self, field):
        return getattr(self.packets, field)

    def cut(self, start, end) -> "Stream":
        """start <= t_s < end인 패킷만 담은 Stream. 모든 값이 같이 잘린다. 초 또는 시각 글자("15:09:13")."""
        start_s, end_s = self.to_s(start), self.to_s(end)
        m = (self.t_s >= start_s) & (self.t_s < end_s)
        fields = {
            f.name: getattr(self.packets, f.name)[m]
            for f in dataclasses.fields(self.packets)
            if f.name != "key"
        }
        return Stream(
            self.name,
            self.csi[m],
            self.t_s[m],
            self.host_ns[m],
            dataclasses.replace(self.packets, **fields),
            [mk for mk in self.markers if start_s <= mk[0] < end_s],
            self.t0_ns,
        )

    def marker_time(self, text: str, nth: int = 0) -> float:
        """글이 text와 같은 마커 중 nth번째(0부터)의 시각(초)."""
        times = [t for t, _, m in self.markers if m == text]
        if nth >= len(times):
            raise KeyError(f"마커 {text!r}는 {len(times)}개: {[round(t, 1) for t in times]}")
        return times[nth]

    def after(self, marker: str, length_s: float, nth: int = 0) -> "Stream":
        """마커 marker(nth번째)부터 length_s초."""
        t0 = self.marker_time(marker, nth)
        return self.cut(t0, t0 + length_s)

    def to_window(self, length_s: float | None = None):
        """이 스트림의 패킷을 순서대로 Window에 넣어 돌려준다. length_s를 안 주면 스트림 전체 길이."""
        from window import Window

        w = Window(1e9 if length_s is None else length_s, n_bins=self.csi.shape[1])
        cuts = np.flatnonzero(np.diff(self.boot_id.astype(np.int64))) + 1
        for k in np.split(np.arange(len(self.t_s)), cuts):  # boot_id가 바뀌는 곳에서 나눠 넣는다
            w.push(
                self.csi[k],
                self.board_time_us[k],
                int(self.boot_id[k[0]]),
                self.rssi[k],
                self.agc[k],
                self.fft_gain[k],
                self.packet_seq[k],
            )
        if length_s is None:  # 창 길이 = 넣은 패킷이 덮는 보드 시각 길이
            w.length_us = int(w.t_us[-1] - w.t_us[0])
        return w


@dataclasses.dataclass
class Session:
    name: str
    path: Path
    markers: list[tuple[int, str, str]]
    report: object  # newpipe.shapes.ReadReport: 디코딩 실패 개수
    t0_ns: int
    _streams: dict

    @property
    def streams(self) -> list[str]:
        return sorted(self._streams)

    def stream(self, name: str) -> Stream:
        return self._streams[name]

    def marker_s(self) -> list[tuple[float, str]]:
        """마커를 t_s와 같은 기준(초)으로."""
        return [((ns - self.t0_ns) / 1e9, text) for ns, _, text in self.markers]


def read_session(name_or_path: str | Path) -> Session:
    path = Path(name_or_path)
    if not path.is_absolute():
        path = RECORDINGS / path
    cache = CACHE / f"{path.name}.npz"
    if cache.exists():
        rec = reading.load_recording(cache)
    else:
        rec = reading.read_recording(path)
        CACHE.mkdir(parents=True, exist_ok=True)
        reading.save_recording(rec, cache)
    t0_ns = min(
        int(p.host_time_ns[0]) for p in rec.streams.values() if len(p.host_time_ns)
    )

    markers = _read_markers(path / "markers.txt")
    marker_s = [((ns - t0_ns) / 1e9, iso[11:], text) for ns, iso, text in markers]

    streams = {}
    for key, p in rec.streams.items():
        name = f"r{key.room}n{key.node}" + (
            "" if _single_bins(rec, key) else f"b{key.bins}"
        )
        streams[name] = Stream(
            name=name,
            csi=p.complex_csi(),
            t_s=(p.host_time_ns.astype(np.int64) - t0_ns) / 1e9,
            host_ns=p.host_time_ns,
            packets=p,
            markers=marker_s,
            t0_ns=t0_ns,
        )
    return Session(path.name, path, markers, rec.report, t0_ns, streams)


def _single_bins(rec, key) -> bool:
    return sum(1 for k in rec.streams if (k.room, k.node) == (key.room, key.node)) == 1


def _read_markers(path: Path) -> list[tuple[int, str, str]]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3 and parts[0].isdigit():
            out.append((int(parts[0]), parts[1], parts[2]))
    return out


if __name__ == "__main__":
    s = read_session(sys.argv[1] if len(sys.argv) > 1 else "20261116_150622_demo")
    print(s.name, s.report)
    for n in s.streams:
        x = s.stream(n)
        dur = x.t_s[-1] - x.t_s[0]
        print(
            f"{n}: {x.csi.shape} {dur:.0f} s, {len(x.t_s) / dur:.1f} pkt/s, rssi median {np.median(x.rssi):.0f}"
        )
    for t, text in s.marker_s():
        print(f"{t:8.1f} s  {text}")
