"""Receive live ARI2 packets as timestamped blocks for the window decoder."""

import queue
import socket
import struct
import threading
import time
from contextlib import contextmanager

import serial

import serial_recording


@contextmanager
def receiver(bind, port, serial_port, baud):
    if serial_port is None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind((bind, port))
            sock.settimeout(0.1)

            def receive(stamp):
                try:
                    packet = sock.recv(65535)
                except socket.timeout:
                    return b""
                if len(packet) < 40 or not packet.startswith(b"ARI2"):
                    return b""
                size, bins = struct.unpack_from("<HH", packet, 36)
                if not bins or size != 2 * bins or len(packet) != 40 + size:
                    return b""
                return serial_recording.OUTER.pack(stamp(), 0, len(packet)) + packet

            print(f"ARI2 UDP {bind}:{sock.getsockname()[1]} 수신 대기", flush=True)
            yield receive
        return

    connection = serial.Serial()
    connection.port = serial_port
    connection.baudrate = baud
    connection.timeout = 0.1
    connection.dtr = False
    connection.rts = False
    with connection:
        pending = bytearray()

        def receive(stamp):
            data = connection.read(min(65536, connection.in_waiting or 1))
            if not data:
                return b""
            pending.extend(data)
            framed, consumed = serial_recording._records(pending, ([len(pending)], [stamp()]))
            del pending[:consumed]
            return framed

        print(f"ARI2 USB {serial_port} {baud} baud 수신 대기", flush=True)
        yield receive


def blocks(receive, interval):
    """Keep receiving while the previous window is being scored."""
    ready = queue.Queue(maxsize=3)
    stop = threading.Event()
    failure = []
    epoch = time.time_ns() - time.monotonic_ns()

    def stamp():
        return epoch + time.monotonic_ns()

    def collect():
        period = round(interval * 1e9)
        edge = stamp() + period
        block = bytearray()
        try:
            while not stop.is_set():
                record = receive(stamp)
                now = stamp()
                # All records in one read share an arrival time.
                arrival = struct.unpack_from("<Q", record)[0] if record else now
                while arrival >= edge:
                    ready.put_nowait((edge, bytes(block)))
                    block.clear()
                    edge += period
                block.extend(record)
        except queue.Full:
            failure.append(RuntimeError("실시간 판정이 수신 속도를 따라가지 못했습니다"))
        except Exception as exc:
            failure.append(exc)

    worker = threading.Thread(target=collect, daemon=True)
    worker.start()
    try:
        while True:
            if failure:
                raise failure[0]
            try:
                item = ready.get(timeout=0.25)
            except queue.Empty:
                continue
            yield item
    finally:
        stop.set()
        worker.join()
