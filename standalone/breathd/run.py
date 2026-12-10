"""breathd: receive ARI2 packets on a UDP port, print and send one verdict every 5 s, keep the raw packets.

    breathd --port 3334                      (every link that arrives is a link of the one room)
    breathd --port 3334 --only r1n2,r2n2     (when the port also carries other rooms)
    breathd --replay <csirec folder>         (a stored recording, as fast as it reads)

Every verdict goes to stdout, to the page (--http), and as one JSON datagram to --send host:port when given:
    {"time": unix s, "state": "BREATHING", "label": "호흡", "peak_rpm": 14.2 or null, "reason": "", "input_ok": true,
     "links": [{"link", "label", "rpm", "score"}], "ms": 120}
Nothing is written to disk unless --record DIR is given; then each session is a folder under DIR with the raw packets
(csirec layout) and ticks.jsonl. Arguments can also come from a file, one per line: breathd @/etc/breathd.args
"""
from __future__ import annotations

import argparse
import datetime
import json
import socket
import threading
import sys
import time
import webbrowser
from pathlib import Path

from breathd import judge, page, source

COLOUR = {"호흡": "#2a2", "무호흡": "#d22", "움직임": "#c80"}
STALE_S = 40.0
REPORT_S = 60.0


def line(d: dict) -> str:
    clock = datetime.datetime.fromtimestamp(d["time"], source.KST).strftime("%H:%M:%S")
    cells = " | ".join(f"{k['link']} {k['label']} {'-' if k['rpm'] is None else format(k['rpm'], '.1f')} "
                       f"{'-' if k['score'] is None else format(k['score'], '.2f')}" for k in d["links"])
    rate = "-" if d["peak_rpm"] is None else f"{d['peak_rpm']:.1f}/분"
    room = "" if d.get("room") is None else f"방{d['room']} "
    return f"{clock} {room}{d['label']} {rate} ({d['reason']}) {cells} {d['ms']:.0f} ms"


class App:
    """What the page controls. `lock` guards the session and the last verdict: the page threads read them."""

    def __init__(self, a):
        self.a = a
        self.only = tuple(a.only.split(",")) if a.only else None
        self.lock = threading.Lock()
        self.running = False
        self.session = None   # source.Recorder
        self.ticks = None
        self.framer = None
        # One judge per room. With --only the named links are one room (key None); without it the packet's room
        # number is the room, and its nodes are that room's links.
        self.judges: dict[int | None, judge.Judge] = {}
        self.packet_at: dict[int | None, float] = {}
        self.message = ""
        self.arriving = ""
        self.send = None
        if a.send:
            host, port = a.send.rsplit(":", 1)
            self.send = (socket.socket(socket.AF_INET, socket.SOCK_DGRAM), (host, int(port)))

    def start(self) -> str:
        with self.lock:
            if self.running:
                return "이미 판정 중"
            self.session = self.ticks = None
            if self.a.record:
                self.session = source.Recorder(self.a.record, self.a.name, int(self.a.keep_gb * (1 << 30)), f"only\t{self.a.only or '-'}\n")
                self.ticks = open(self.session.folder / "ticks.jsonl", "w", encoding="utf-8")
            self.framer, self.judges, self.packet_at = source.Framer(), {}, {}
            self.running, self.message = True, "판정 시작" + (f", 녹화 {self.session.folder.name}" if self.session else ", 녹화 안 함")
            return self.message

    def stop(self) -> str:
        with self.lock:
            if not self.running:
                return "판정 중이 아님"
            if self.session:
                self.session.close()
                self.ticks.close()
                self.session = self.ticks = None
            self.running, self.message = False, "멈춤"
            return self.message

    def chunk(self, stamp_ns: int, data: bytes) -> None:
        with self.lock:
            if not self.running:
                return
            if self.session:
                self.session.write(stamp_ns, data)
            groups: dict[int | None, list] = {}
            for item in self.framer.feed(data, stamp_ns):
                groups.setdefault(None if self.only else item[1][4], []).append(item)
            out = []
            for room, batch in groups.items():
                if room not in self.judges:
                    if room is not None and not 1 <= room <= 250:
                        continue
                    self.judges[room] = judge.Judge(self.only)
                out += self.tagged(room, self.judges[room].feed(batch))
                self.packet_at[room] = time.time()
        self.emit(out)

    @staticmethod
    def tagged(room, verdicts: list[dict]) -> list[dict]:
        for d in verdicts:
            d["room"] = room
        return verdicts

    def heartbeat(self, now: float) -> None:
        with self.lock:
            out = [d for room, j in self.judges.items() for d in self.tagged(room, j.heartbeat(now))] if self.running else []
        self.emit(out)

    def emit(self, verdicts: list[dict]) -> None:
        for d in verdicts:
            text = json.dumps(d, ensure_ascii=False)
            with self.lock:
                if self.ticks:
                    self.ticks.write(text + "\n")
                    self.ticks.flush()
            print(line(d), flush=True)
            if self.send:
                try:
                    self.send[0].sendto(text.encode("utf-8"), self.send[1])
                except OSError:
                    pass

    def report(self, seconds: float) -> None:
        """Which (room, node) arrived over the last `seconds`, wanted or not."""
        with self.lock:
            if not self.running:
                return
            seen: dict = {}
            for j in self.judges.values():
                for k, n in j.seen.items():
                    seen[k] = seen.get(k, 0) + n
                j.seen.clear()
            used = ", ".join(k for j in self.judges.values() for k in j.room.held) or "없음"
        self.arriving = ", ".join(f"{judge.link_name(*k)} {n / seconds:.0f}/s" for k, n in sorted(seen.items())) or "없음"
        print(f"들어오는 링크: {self.arriving} (판정에 쓰는 링크: {used})", flush=True)

    def status(self) -> dict:
        now = time.time()
        with self.lock:
            running = self.running
            session = self.session.folder.name if self.session and running else None
            rooms = [(room, j.last, self.packet_at.get(room)) for room, j in sorted(self.judges.items(), key=lambda x: x[0] or 0)]
        shown = [self.shown(room, v, at, running, now) for room, v, at in rooms] or [self.shown(None, None, None, running, now)]
        return {"running": running, **{k: shown[0][k] for k in ("label", "colour", "rate", "detail", "verdict")}, "rooms": shown,
                "message": self.message, "session": session, "now": now}

    def shown(self, room, v, packet_at, running: bool, now: float) -> dict:
        rate, detail = "", f"들어오는 링크: {self.arriving}" if self.arriving else ""
        if not running:
            label, colour = "대기", "#666"
        elif packet_at is None or (not self.a.replay and now - packet_at > 5.0):
            label, colour = "입력 끊김" if packet_at else "패킷을 기다리는 중", "#333"
        elif v is None:
            label, colour = "준비 중", "#666"
        else:
            label, colour = v.state, COLOUR.get(v.state, "#666")
            if not self.a.replay and now - v.time > STALE_S:
                label, colour = f"{label} (판정 멈춤)", "#333"
            rate = f"{v.rate:.0f}/분" if v.rate is not None else ""
            cells = " · ".join(f"{k.link} {k.state}" + (f" {k.rate:.0f}" if k.rate is not None else "") for k in v.links)
            detail = f"{v.why + ' · ' if v.why else ''}{cells}"
        return {"room": room, "label": label, "colour": colour, "rate": rate, "detail": detail,
                "verdict": v.to_dict() if v else None}


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")  # a console whose code page lacks Korean must not stop the judge
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, fromfile_prefix_chars="@")
    p.add_argument("--bind", default="0.0.0.0", help="UDP receive address")
    p.add_argument("--port", type=int, default=3334, help="UDP receive port")
    p.add_argument("--sniff", metavar="IFACE:PORT", help="Linux: read the packets going to this UDP port on this interface beside "
                   "the program that receives them (e.g. uap0:3333), instead of opening --port. Needs CAP_NET_RAW")
    p.add_argument("--only", help="use only these links, r<room>n<node> comma separated; default: every link that arrives")
    p.add_argument("--record", type=Path, help="keep the raw packets and ticks.jsonl in session folders under this folder")
    p.add_argument("--name", default="breathd", help="session name")
    p.add_argument("--keep-gb", type=float, default=20.0, help="with --record: delete the oldest raw files beyond this total")
    p.add_argument("--http", type=int, default=8780, help="page port, 0 for no page")
    p.add_argument("--http-bind", default="0.0.0.0")
    p.add_argument("--no-open", action="store_true", help="on Windows, do not open the page in the browser")
    p.add_argument("--send", help="host:port for one JSON datagram per verdict")
    p.add_argument("--replay", type=Path, help="read a csirec folder instead of the UDP port")
    p.add_argument("--speed", type=float, default=0.0, help="replay speed, 0 = as fast as it reads")
    a = p.parse_args(argv)

    app = App(a)
    if a.http:
        page.serve(a.http_bind, a.http, a.name, app.status, {"/start": app.start, "/stop": app.stop})
        print(f"화면 http://127.0.0.1:{a.http}/", flush=True)
        if sys.platform == "win32" and not a.no_open:
            webbrowser.open(f"http://127.0.0.1:{a.http}/")
    print(app.start(), flush=True)
    stop, clock = threading.Event(), source.Clock()
    if a.replay:
        feed = source.Feed(source.recorded_chunks(a.replay, a.speed, stop))
    elif a.sniff:
        interface, _, port = a.sniff.rpartition(":")
        if not interface or not port.isdigit() or not hasattr(socket, "AF_PACKET"):
            sys.exit("--sniff 는 리눅스에서 '인터페이스:포트' 로 준다 (예: uap0:3333)")
        print(f"ARI2 UDP 엿듣기 {interface} 포트 {port}", flush=True)
        feed = source.Feed(source.sniffed_chunks(interface, int(port), clock, stop))
    else:
        print(f"ARI2 UDP {a.bind}:{a.port} 수신 대기", flush=True)
        feed = source.Feed(source.udp_chunks(a.bind, a.port, clock, stop))
    reported, first_report = time.monotonic(), True
    try:
        while True:
            items, ended = feed.drain(0.2)
            for stamp, data in items:
                app.chunk(stamp, data)
            if not a.replay:
                app.heartbeat(clock.now_ns() / 1e9)
                wait = 10.0 if first_report else REPORT_S
                if time.monotonic() - reported >= wait:
                    app.report(time.monotonic() - reported)
                    reported, first_report = time.monotonic(), False
            if ended:
                break
    except KeyboardInterrupt:
        pass
    except PermissionError:
        print("입력을 열 권한이 없음. --sniff 는 root 나 CAP_NET_RAW 가 필요하다 (설치된 서비스에는 들어 있음)", flush=True)
        return 1
    except OSError as error:
        print(f"입력을 열 수 없음: {error}. 포트가 이미 쓰이는지, --sniff 인터페이스 이름이 맞는지 확인", flush=True)
        return 1
    finally:
        stop.set()
        app.stop()
    return 0
