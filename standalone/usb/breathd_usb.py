"""breathd for a main board on USB: reads the board's serial port and hands its ARI2 packets to the unchanged breathd
over UDP on this machine, the way the home measurement does it with two programs.

    breathd-usb COM5                       Windows
    breathd-usb /dev/ttyUSB0               Linux
    breathd-usb COM5 --baud 921600 --only r11n2,r12n2

Everything after the port goes to breathd as it is (--http, --send, --record, ...). Without --only the links are
r1n2,r2n2: the room 100 pair as the home main board labels it.
"""
import socket
import sys
import threading
import time

import serial

from breathd import run, source

LOCAL_PORT = 3399
RETRY_S = 2.0


def relay(port: str, baud: int, to: tuple[str, int], opened: threading.Event, failed: list) -> None:
    """Serial bytes to one UDP datagram per ARI2 packet. A wrong port fails at once; a board that drops out later is
    opened again every RETRY_S, so pulling the cable does not end the judge."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    while True:
        link = serial.Serial()
        link.port, link.baudrate, link.timeout = port, baud, 0.05
        link.dtr = link.rts = False  # the board's reset and boot pins hang on these lines
        framer = source.Framer()
        try:
            with link:
                opened.set()
                while True:
                    data = link.read(max(1, min(65536, link.in_waiting)))
                    for _, packet in framer.feed(data, 0) if data else ():
                        sock.sendto(packet, to)
        except (serial.SerialException, OSError) as error:
            if not opened.is_set():
                failed.append(error)
                opened.set()
                return
            print(f"USB {port} 끊김, 다시 여는 중: {error}", flush=True)
            time.sleep(RETRY_S)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0].startswith("-"):
        print(__doc__)
        return 2
    port, rest, baud = argv[0], argv[1:], 2000000
    if "--baud" in rest:
        at = rest.index("--baud")
        baud = int(rest[at + 1])
        del rest[at:at + 2]
    if "--only" not in rest:
        rest += ["--only", "r1n2,r2n2"]
    opened, failed = threading.Event(), []
    threading.Thread(target=relay, args=(port, baud, ("127.0.0.1", LOCAL_PORT), opened, failed), daemon=True).start()
    opened.wait()
    if failed:
        print(f"USB 포트 {port} 를 열 수 없음: {failed[0]}", flush=True)
        return 1
    print(f"ARI2 USB {port} {baud} baud", flush=True)
    return run.main(["--bind", "127.0.0.1", "--port", str(LOCAL_PORT)] + rest)


if __name__ == "__main__":
    sys.exit(main())
