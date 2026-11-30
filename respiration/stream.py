"""ARI2 녹화 폴더(gzip chunk 또는 csirec 시리얼)에서 스트림 하나의 패킷을 묶음(Batch)으로 차례로 낸다.

값은 `read_session`과 같다(DC 칸 포함, 시각은 저장된 host_ns와 보드 시각 그대로). 재생 속도를 주면
host_ns 간격만큼 기다리며 내고, follow이면 녹화기가 쓰고 있는 폴더를 따라간다.

    import stream
    for b in stream.read(session_dir, "r1n2"):                       # 쉬지 않고 끝까지
        window.push(b.csi, b.board_time_us, b.boot_id, b.rssi, b.agc, b.fft_gain, b.packet_seq)
    stream.read(session_dir, "r1n2", speed=1.0)                       # 녹화 속도로 재생
    stream.read(session_dir, "r1n2", follow=True)                     # 쓰는 중인 폴더, 새 패킷이 없으면 None
"""

from __future__ import annotations

import dataclasses
import re
import sys
import time
import zlib
from collections.abc import Iterator
from pathlib import Path

import numpy as np

CHUNK_GLOB = "chunk_*.ari.gz"
MAGIC = np.frombuffer(b"ARI2", dtype=np.uint8)
HEADER_BYTES = 40
OUTER = np.dtype([("host_ns", "<u8"), ("source_ip", "<u4"), ("length", "<u2")])
# csi-pipeline newpipe.reading.HEADER_DTYPE와 같은 배치(ari2_packet.h의 "<4sBBBBIIIIIIbBbbHH")
HEADER = np.dtype(
    [
        ("magic", "S4"),
        ("room", "u1"),
        ("node", "u1"),
        ("channel", "u1"),
        ("flags", "u1"),
        ("boot_id", "<u4"),
        ("packet_seq", "<u4"),
        ("sample_seq", "<u4"),
        ("timestamp_us", "<u4"),
        ("temperature", "<i4"),
        ("noise_floor", "<i4"),
        ("rssi", "i1"),
        ("agc", "u1"),
        ("fft_gain", "i1"),
        ("tx_power", "i1"),
        ("iq_bytes", "<u2"),
        ("bins", "<u2"),
    ]
)
READ_BYTES = 1 << 20  # 한 번에 읽는 압축 바이트. 풀린 패킷을 이만큼씩만 메모리에 둔다
POLL_S = 0.5


@dataclasses.dataclass
class Batch:
    """한 스트림의 패킷 묶음. boot_id가 같은 것만 한 묶음. 모든 배열의 첫 축 길이는 n, 파일 순서 그대로."""

    csi: np.ndarray  # (n, B) complex64, real + 1j*imag, 모든 칸(DC 칸 포함)
    board_time_us: np.ndarray  # (n,) uint32, 보드 시각 그대로(돈 것을 안 폄)
    rssi: np.ndarray  # (n,) int8
    agc: np.ndarray  # (n,) uint8
    fft_gain: np.ndarray  # (n,) int8
    packet_seq: np.ndarray  # (n,) uint32
    boot_id: int
    host_ns: np.ndarray  # (n,) uint64, unix ns. 시리얼 읽기 한 번의 패킷들이 같은 값을 갖는다


def read(session_dir, stream="r1n2", speed=None, follow=False) -> Iterator[Batch | None]:
    """session_dir의 녹화를 파일 순서로 읽어 stream(`r{room}n{node}`, 칸 수가 여럿이면 `r1n2b57`)의 묶음을 낸다.

    speed=None이면 읽는 대로(boot_id가 바뀌는 곳에서만 나눔), speed가 있으면 host_ns가 같은 패킷끼리 한 묶음으로
    host_ns 간격 ÷ speed만큼 기다려 낸다. follow=True이면 끝나지 않고, 새 패킷이 없을 때마다 None을 낸다.
    """
    session_dir = Path(session_dir)
    picker = _Picker(stream)
    batches = _read_format(session_dir, picker, follow)
    return batches if speed is None else _paced(batches, speed)


def _read_format(session_dir, picker, follow):
    import serial_recording

    while True:
        if (session_dir / "index.tsv").is_file() and any(session_dir.glob("stream_*.bin")):
            for block in serial_recording.blocks(session_dir, follow):
                if block is None:
                    yield None
                else:
                    yield from picker.batches(block)
            return
        if any(session_dir.glob(CHUNK_GLOB)):
            yield from (_follow(session_dir, picker) if follow else _replay(session_dir, picker))
            return
        if not follow or not session_dir.is_dir():
            raise FileNotFoundError(f"{session_dir}: ARI2 gzip 또는 csirec 시리얼 녹화를 찾을 수 없음")
        time.sleep(POLL_S)
        yield None


def _replay(session_dir: Path, picker: "_Picker") -> Iterator[Batch]:
    for path in sorted(session_dir.glob(CHUNK_GLOB)):
        chunk = _Chunk(path)
        while block := chunk.read():
            yield from picker.batches(block)


def _follow(session_dir: Path, picker: "_Picker") -> Iterator[Batch | None]:
    chunk = None
    while True:
        files = sorted(session_dir.glob(CHUNK_GLOB))
        if chunk is None:
            next_file = files[-1] if files else None
        else:
            next_file = next((path for path in files if path.name > chunk.path.name), None)
        produced = False
        if chunk is not None:
            while block := chunk.read():
                for b in picker.batches(block):
                    produced = True
                    yield b
        # 녹화기는 chunk를 닫은 뒤 다음 것을 만든다. 위에서 읽기 전에 더 새 파일이 보였으면 지금 것은 끝까지 읽은 것이다
        if next_file is not None:
            chunk = _Chunk(next_file)
            continue
        if not produced:
            time.sleep(POLL_S)
            yield None


def _paced(batches, speed: float) -> Iterator[Batch | None]:
    # 처음 낸 패킷을 기준으로 한 절대 시각에 맞춘다. 처리가 늦어지면 기다리지 않고 따라잡는다
    start_ns = start_mono = None
    for b in batches:
        if b is None:
            yield None
            continue
        cuts = np.flatnonzero(np.diff(b.host_ns.astype(np.int64))) + 1
        for k in np.split(np.arange(len(b.host_ns)), cuts):
            host = int(b.host_ns[k[0]])
            if start_ns is None:
                start_ns, start_mono = host, time.monotonic()
            wait = start_mono + (host - start_ns) / 1e9 / speed - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            yield _take(b, k)


def _take(b: Batch, k) -> Batch:
    return Batch(b.csi[k], b.board_time_us[k], b.rssi[k], b.agc[k], b.fft_gain[k], b.packet_seq[k], b.boot_id, b.host_ns[k])


class _Chunk:
    """gzip chunk 하나를 덧붙은 만큼씩 푼다. read()는 이번에 끝까지 들어온 바깥 레코드들을 담은 bytes(없으면 b"").

    덜 들어온 레코드는 다음 read를 기다린다. gzip 멤버가 여러 개 이어진 파일도 읽는다(newpipe `_inflate_gzip`과 같게).
    """

    def __init__(self, path: Path):
        self.path = path
        self._offset = 0
        self._inflater = zlib.decompressobj(wbits=31)
        self._pending = bytearray()
        self._broken = False

    def read(self) -> bytes:
        while True:
            data = b""
            if not self._broken:
                with open(self.path, "rb") as f:
                    f.seek(self._offset)
                    data = f.read(READ_BYTES)
                self._offset += len(data)
                self._inflate(data)
            end = _complete(self._pending)
            if end or not data:
                out = bytes(self._pending[:end])
                del self._pending[:end]
                return out

    def _inflate(self, data: bytes):
        while data:
            try:
                self._pending += self._inflater.decompress(data)
            except zlib.error as exc:
                # newpipe도 깨진 곳 앞까지만 쓴다
                print(f"{self.path.name}: gzip 깨짐({exc}), 앞까지만 씀", file=sys.stderr)
                self._broken = True
                return
            if not self._inflater.eof:
                return
            data = self._inflater.unused_data
            self._inflater = zlib.decompressobj(wbits=31)


def _complete(buf) -> int:
    """buf 앞에서 끝까지 들어온 바깥 레코드들이 차지하는 바이트 수."""
    position, end = 0, len(buf)
    while position + OUTER.itemsize <= end:
        next_position = position + OUTER.itemsize + (buf[position + 12] | (buf[position + 13] << 8))
        if next_position > end:
            break
        position = next_position
    return position


class _Picker:
    """바깥 레코드 bytes에서 한 스트림의 패킷만 골라 Batch로. newpipe `_classify_packets`와 같은 패킷을 받는다."""

    def __init__(self, stream: str):
        m = re.fullmatch(r"r(\d+)n(\d+)(?:b(\d+))?", stream)
        if not m:
            raise ValueError(f"스트림 이름은 r{{room}}n{{node}}[b{{bins}}]: {stream!r}")
        self.room, self.node = int(m[1]), int(m[2])
        self.bins = int(m[3]) if m[3] else None  # 없으면 첫 패킷의 칸 수로 정한다
        self.other_bins = 0

    def batches(self, block: bytes) -> Iterator[Batch]:
        view = np.frombuffer(block, dtype=np.uint8)
        starts = []
        position = 0
        while position < len(block):
            starts.append(position)
            position += OUTER.itemsize + (block[position + 12] | (block[position + 13] << 8))
        starts = np.array(starts, dtype=np.int64)
        outer = _gather(view, starts, OUTER.itemsize).view(OUTER)[:, 0]
        offsets, lengths = starts + OUTER.itemsize, outer["length"].astype(np.int64)

        has_header = lengths >= HEADER_BYTES
        has_header[has_header] = (_gather(view, offsets[has_header], 4) == MAGIC).all(axis=1)
        offsets, lengths, host_ns = offsets[has_header], lengths[has_header], outer["host_ns"][has_header]
        header = _gather(view, offsets, HEADER_BYTES).view(HEADER)[:, 0]
        iq_bytes = header["iq_bytes"].astype(np.int64)
        ok = (iq_bytes == 2 * header["bins"].astype(np.int64)) & (lengths == HEADER_BYTES + iq_bytes)
        ok &= (header["room"] == self.room) & (header["node"] == self.node)
        if self.bins is None and ok.any():
            self.bins = int(header["bins"][np.argmax(ok)])
        same = ok & (header["bins"] == self.bins)
        if (ok & ~same).any():
            # read_session은 칸 수가 다른 패킷을 다른 스트림(r1n2b..)으로 낸다. 한 창에 못 섞으므로 여기서는 뺀다
            if not self.other_bins:
                print(f"r{self.room}n{self.node}: 칸 수가 {self.bins}이 아닌 패킷이 있어 뺌", file=sys.stderr)
            self.other_bins += int((ok & ~same).sum())
        k = np.flatnonzero(same)
        if len(k) == 0:
            return

        header, host_ns = header[k], host_ns[k]
        iq = _gather(view, offsets[k] + HEADER_BYTES, 2 * self.bins).view(np.int8).reshape(len(k), self.bins, 2)
        csi = iq[:, :, 1].astype(np.float32) + 1j * iq[:, :, 0].astype(np.float32)  # shapes.complex_csi와 같은 식
        boot = header["boot_id"]
        cuts = np.flatnonzero(np.diff(boot.astype(np.int64))) + 1
        for part in np.split(np.arange(len(k)), cuts):
            yield Batch(
                csi=csi[part],
                board_time_us=header["timestamp_us"][part].astype(np.uint32),
                rssi=header["rssi"][part].astype(np.int8),
                agc=header["agc"][part].astype(np.uint8),
                fft_gain=header["fft_gain"][part].astype(np.int8),
                packet_seq=header["packet_seq"][part].astype(np.uint32),
                boot_id=int(boot[part[0]]),
                host_ns=host_ns[part].astype(np.uint64),
            )


def _gather(view, offsets, width):
    if len(offsets) == 0:
        return np.zeros((0, width), dtype=np.uint8)
    return np.lib.stride_tricks.sliding_window_view(view, width)[offsets]
