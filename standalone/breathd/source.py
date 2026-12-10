"""Ways to get ARI2 packets for the judge: a UDP port, a stored csirec recording. The judge itself (judge.Judge) takes
[(host_ns, packet)] and knows nothing of this file.

Everything enters as chunks: (host_ns, bytes), bytes = whole ARI2 packets back to back. The same chunks go to the
Recorder and to the Framer, so a recording made here replays to the same packets with the same host times.

A UDP chunk is the datagrams of one BATCH_S, stamped when the batch closes. The recorder of 2026-12-09 night did the
same, and the judge that read its folder saw those stamps.

Layout from wifi-csi `breath/source.py` (chunk generators, `_frame`, `Feed`).
"""
from __future__ import annotations

import bisect
import datetime
import queue
import socket
import struct
import threading
import time
from pathlib import Path

MAGIC = b"ARI2"
HEADER_BYTES = 40
BATCH_S = 0.03
ROTATE_S = 600.0
KST = datetime.timezone(datetime.timedelta(hours=9))


def _frame(pending: bytearray, host_times, final=False):
    """Complete ARI2 packets in `pending` as (host_ns, bytes), and how many bytes were used.

    A packet counts only when the next packet's magic follows it (or the stream ended), so a byte run that
    merely looks like a header is skipped.
    """
    ends, stamps = host_times
    packets = []
    pos = 0
    while True:
        start = pending.find(MAGIC, pos)
        if start < 0:
            return packets, max(pos, len(pending) - 3)
        if len(pending) < start + HEADER_BYTES:
            return packets, start
        size, bins = struct.unpack_from("<HH", pending, start + 36)
        end = start + HEADER_BYTES + size
        if bins == 0 or size != 2 * bins or HEADER_BYTES + size > 65535:
            pos = start + 4
            continue
        if end + 4 > len(pending) and not final:
            return packets, start
        if end > len(pending) or not (pending.startswith(MAGIC, end) or (final and MAGIC.startswith(bytes(pending[end:])))):
            pos = start + 4
            continue
        packets.append((stamps[bisect.bisect_left(ends, end)], bytes(pending[start:end])))
        pos = end


class Framer:
    """Chunks to whole ARI2 packets: feed(data, stamp_ns) -> [(host_ns, packet)]."""

    def __init__(self):
        self.pending = bytearray()
        self.ends: list[int] = []
        self.stamps: list[int] = []

    def feed(self, data: bytes, stamp_ns: int, final: bool = False) -> list[tuple[int, bytes]]:
        if data:
            self.pending.extend(data)
            self.ends.append(len(self.pending))
            self.stamps.append(stamp_ns)
        packets, used = _frame(self.pending, (self.ends, self.stamps), final)
        del self.pending[:used]
        first = bisect.bisect_right(self.ends, used)
        self.ends = [e - used for e in self.ends[first:]]
        self.stamps = self.stamps[first:]
        return packets


class Clock:
    """Host time in unix ns that does not jump when the wall clock is set."""

    def __init__(self):
        self.epoch = time.time_ns() - time.monotonic_ns()

    def now_ns(self) -> int:
        return self.epoch + time.monotonic_ns()


def _is_packet(p: bytes) -> bool:
    if len(p) < HEADER_BYTES or not p.startswith(MAGIC):
        return False
    size, bins = struct.unpack_from("<HH", p, 36)
    return bins != 0 and size == 2 * bins and len(p) == HEADER_BYTES + size


def udp_chunks(bind: str, port: int, clock: Clock, stop: threading.Event):
    """One chunk per BATCH_S of ARI2 datagrams. Datagrams that are not one whole ARI2 packet are dropped."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
        sock.bind((bind, port))
        sock.settimeout(BATCH_S)
        batch, deadline = bytearray(), time.monotonic() + BATCH_S
        while not stop.is_set():
            try:
                p = sock.recv(65535)
                if _is_packet(p):
                    batch += p
            except socket.timeout:
                pass
            if time.monotonic() >= deadline:
                if batch:
                    yield clock.now_ns(), bytes(batch)
                    batch = bytearray()
                deadline = time.monotonic() + BATCH_S


def sniffed_chunks(interface: str, port: int, clock: Clock, stop: threading.Event):
    """ARI2 datagrams going to UDP `port` on a network interface, read beside the program that owns the port (Linux,
    needs CAP_NET_RAW). The owner still gets every packet. Sent packets are skipped, so one on `lo` is not read twice."""
    ETH_P_IP, PACKET_OUTGOING = 0x0800, 4
    with socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, socket.htons(ETH_P_IP)) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
        sock.bind((interface, ETH_P_IP))
        sock.settimeout(BATCH_S)
        batch, deadline = bytearray(), time.monotonic() + BATCH_S
        while not stop.is_set():
            try:
                p, where = sock.recvfrom(65535)
                head = (p[0] & 0x0F) * 4 if len(p) >= 20 else 0
                # IPv4, UDP, not a later fragment, the wanted destination port
                if (where[2] != PACKET_OUTGOING and head >= 20 and len(p) >= head + 8 and p[0] >> 4 == 4 and p[9] == 17
                        and not (int.from_bytes(p[6:8], "big") & 0x1FFF) and int.from_bytes(p[head + 2:head + 4], "big") == port):
                    p = p[head + 8:]
                    if _is_packet(p):
                        batch += p
            except socket.timeout:
                pass
            if time.monotonic() >= deadline:
                if batch:
                    yield clock.now_ns(), bytes(batch)
                    batch = bytearray()
                deadline = time.monotonic() + BATCH_S


def recorded_chunks(folder: Path, speed: float, stop: threading.Event):
    """A csirec recording as chunks with its own stamps. speed 0 = as fast as they can be read, N = N x real time."""
    lines = (folder / "index.tsv").read_text().split("\n")
    first, began = None, time.monotonic()
    current, number = None, None
    try:
        for line in lines:
            if stop.is_set():
                return
            if not line.strip():
                continue
            stamp, file_number, offset, size = map(int, line.split())
            if file_number != number:
                if current is not None:
                    current.close()
                path = folder / f"stream_{file_number:04d}.bin"
                if not path.exists():
                    continue  # a session that ran past --keep-gb has lost its oldest files
                current = path.open("rb")
                number = file_number
            current.seek(offset)
            data = current.read(size)
            if speed > 0:
                first = stamp if first is None else first
                wait = (stamp - first) / 1e9 / speed - (time.monotonic() - began)
                if wait > 0:
                    time.sleep(wait)
            yield stamp, data
    finally:
        if current is not None:
            current.close()


class Feed:
    """Runs a chunk generator in a thread so receiving never waits for the judge. None marks the end."""

    def __init__(self, chunks, limit: int = 4000):
        self.queue: queue.Queue = queue.Queue(maxsize=limit)
        self.failure: list[BaseException] = []
        self.thread = threading.Thread(target=self._run, args=(chunks,), daemon=True)
        self.thread.start()

    def _run(self, chunks):
        try:
            for item in chunks:
                self.queue.put(item)
        except BaseException as exc:
            self.failure.append(exc)
        finally:
            self.queue.put(None)

    def drain(self, timeout: float) -> tuple[list, bool]:
        """Everything waiting now (blocks up to `timeout` for the first item). Second value is True at the end."""
        items, ended = [], False
        try:
            item = self.queue.get(timeout=timeout)
            while True:
                if item is None:
                    ended = True
                    break
                items.append(item)
                item = self.queue.get_nowait()
        except queue.Empty:
            pass
        if self.failure:
            raise self.failure[0]
        return items, ended


class Recorder:
    """Writes every chunk as a csirec session: index.tsv (stamp, file, offset, size) and stream_NNNN.bin.

    When the stream files under `root` pass `keep_bytes`, the oldest ones are deleted, never the one being written.
    """

    def __init__(self, root: Path, name: str, keep_bytes: int, note: str = ""):
        now = datetime.datetime.now(KST)
        self.root, self.keep_bytes = root, keep_bytes
        self.folder = root / f"{now:%Y%m%d_%H%M%S}_{name}"
        self.folder.mkdir(parents=True)
        (self.folder / "session.txt").write_text(
            f"start\t{now.isoformat(timespec='milliseconds')}\nstart_ns\t{time.time_ns()}\nname\t{name}\n"
            "source\tARI2 datagrams received by breathd, whole packets back to back in arrival order\n"
            f"stamp\tclose time of each {BATCH_S * 1e3:.0f} ms batch\nrotate_seconds\t{ROTATE_S:.0f}\n{note}", encoding="utf-8")
        self.index = open(self.folder / "index.tsv", "w")
        self.number, self.offset, self.opened = 0, 0, time.monotonic()
        self.out = open(self.folder / "stream_0000.bin", "wb")

    def write(self, stamp_ns: int, data: bytes) -> None:
        if time.monotonic() - self.opened >= ROTATE_S:
            self.out.close()
            self.number, self.offset, self.opened = self.number + 1, 0, time.monotonic()
            self.out = open(self.folder / f"stream_{self.number:04d}.bin", "wb")
            self._trim()
        self.out.write(data)
        self.out.flush()
        self.index.write(f"{stamp_ns}\t{self.number}\t{self.offset}\t{len(data)}\n")
        self.index.flush()
        self.offset += len(data)

    def _trim(self) -> None:
        files = sorted(self.root.glob("*/stream_*.bin"), key=lambda p: p.stat().st_mtime)
        total = sum(p.stat().st_size for p in files)
        current = Path(self.out.name)
        for p in files:
            if total <= self.keep_bytes:
                break
            if p != current:
                total -= p.stat().st_size
                p.unlink()

    def close(self) -> None:
        self.out.close()
        self.index.close()
