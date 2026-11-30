"""Read indexed csirec serial recordings, including packets split across file rotation."""
import bisect
import os
import struct
import time

MAGIC = b"ARI2"
HEADER_BYTES = 40
OUTER = struct.Struct("<QIH")
POLL_S = 0.1


def _records(pending, host_times, final=False):
    """Return complete outer records and the number of source bytes consumed."""
    ends, stamps = host_times
    framed = bytearray()
    pos = 0
    while True:
        start = pending.find(MAGIC, pos)
        if start < 0:
            # Keep enough bytes to recognize a magic split across serial reads.
            return framed, max(pos, len(pending) - 3)
        if len(pending) < start + HEADER_BYTES:
            return framed, start
        size, bins = struct.unpack_from("<HH", pending, start + 36)
        end = start + HEADER_BYTES + size
        if bins == 0 or size != 2 * bins or HEADER_BYTES + size > 65535:
            pos = start + 4
            continue
        if end + 4 > len(pending) and not final:
            return framed, start
        if end > len(pending) or not (pending.startswith(MAGIC, end) or
                                      (final and MAGIC.startswith(pending[end:]))):
            pos = start + 4
            continue
        framed.extend(OUTER.pack(stamps[bisect.bisect_left(ends, end)], 0, end - start))
        framed.extend(pending[start:end])
        pos = end


def blocks(folder, follow):
    """Yield blocks compatible with stream._Picker. Each packet uses its last byte's timestamp."""
    pending = bytearray()
    ends, stamps = [], []
    current_file = None
    file_number = None
    next_offset = None
    with (folder / "index.tsv").open("rb") as index:
        if follow:
            # Start with recent indexed bytes so an old recording can be joined live.
            length = index.seek(0, os.SEEK_END)
            if length > 65536:
                index.seek(length - 65536)
                index.readline()
            else:
                index.seek(0)
        try:
            while True:
                position = index.tell()
                line = index.readline()
                idle = not line.endswith(b"\n")
                if idle:
                    if line and not follow:
                        raise ValueError("녹화 인덱스가 중간에서 끊겼습니다")
                    index.seek(position)
                else:
                    stamp, number, offset, size = map(int, line.split())
                    if offset < 0 or not 0 < size <= (1 << 20):
                        raise ValueError("녹화 인덱스의 읽기 범위가 잘못되었습니다")
                    if number != file_number:
                        if file_number is not None and (number != file_number + 1 or offset != 0):
                            raise ValueError("녹화 인덱스에서 시리얼 파일이 건너뛰었습니다")
                        try:
                            new_file = (folder / f"stream_{number:04d}.bin").open("rb")
                        except FileNotFoundError:
                            if not follow:
                                raise
                            index.seek(position)
                            time.sleep(POLL_S)
                            yield None
                            continue
                        if current_file is not None:
                            current_file.close()
                        current_file = new_file
                        file_number = number
                        next_offset = offset
                    if offset != next_offset:
                        raise ValueError("시리얼 파일에서 인덱스 바이트 범위가 불연속입니다")
                    if current_file.tell() != offset:
                        current_file.seek(offset)
                    data = current_file.read(size)
                    if len(data) != size:
                        if not follow:
                            raise EOFError("녹화 인덱스보다 짧은 시리얼 파일")
                        index.seek(position)
                        idle = True
                    else:
                        next_offset += size
                        pending.extend(data)
                        ends.append(len(pending))
                        stamps.append(stamp)
                if not idle and len(pending) < 65536:
                    continue
                framed, used = _records(pending, (ends, stamps), final=idle and not follow)
                del pending[:used]
                first = bisect.bisect_right(ends, used)
                ends, stamps = [e - used for e in ends[first:]], stamps[first:]
                if framed:
                    yield bytes(framed)
                if idle:
                    if not follow:
                        break
                    time.sleep(POLL_S)
                    yield None
        finally:
            if current_file is not None:
                current_file.close()
