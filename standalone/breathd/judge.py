"""ARI2 packets of a room's links -> one verdict per 5 s update. No sockets, files or threads here.

    judge = Judge()                          # one per room
    for v in judge.feed(batch): ...          # batch = [(host_ns, raw ARI2 packet)] of that room; -> [dict]
    for v in judge.heartbeat(time.time()): ...   # call when no packet came, so a silent link cannot stall the updates

Every (room, node) found in the packets handed over is a link of the room: one link or several, nothing to name.
A link that sends nothing for KEEP_S is dropped. Judge(only=("r1n2", "r2n2")) keeps just those when the caller cannot
separate the rooms itself. feed and heartbeat have the shape of the hub's BreathRoom (respiration_runtime.py).
A verdict dict:
    time      unix s of the update
    state     BREATHING / APNEA / NO_SIGNAL / ABSENT (movement is BREATHING with no rate, reason "motion")
    label     호흡 / 무호흡 / 움직임 / 준비 중 / 판정불가 / 부재
    peak_rpm  breaths per minute, or None (only with BREATHING and a breath candidate in this update)
    reason    "", "warming", "motion", "confirming apnea", "no usable window", "absent"
    input_ok  False when no link had a usable 60 s window
    links     [{"link", "label", "rpm", "score"}]
    ms        time the update took

A link is breathing when a CIR candidate of its last 60 s scores >= TAU and is no faster than RATE_MAX. The room is
breathing when any link is. Apnea is shown after WAIT updates in a row without a breath candidate. When every link
with a usable window is a moving window, the room is 움직임 and the count starts over.

An update at time t (a multiple of UPDATE_S on the host clock) runs once every link has a packet at or after t, or
GRACE_S after t when a link stays silent; a silent link is 판정불가 and the others decide.
"""
from __future__ import annotations

import collections
import math
import struct
import time
from dataclasses import dataclass

import numpy as np

from breathd import classify
from breathd.presence import Presence

UPDATE_S = 5.0
TAU = 0.6
RATE_MAX = 24.0  # /min
WAIT = 2
KEEP_S = 70.0
KEEP_TICKS = 40
GRACE_S = 2.0
WARMUP_S = 60.0


HEADER = struct.Struct("<4sBBBBIIIIiibBbbHH")  # ari2_packet.h
HEADER_BYTES = 40
CODE = {"호흡": "BREATHING", "무호흡": "APNEA", "움직임": "BREATHING", "준비 중": "NO_SIGNAL", "판정불가": "NO_SIGNAL", "부재": "ABSENT"}


@dataclass(frozen=True)
class Block:
    """Packets of one link in arrival order."""
    link: str
    host: np.ndarray      # (n,) unix seconds
    board_us: np.ndarray  # (n,) int64, the board's uint32 microsecond clock as sent
    boot: np.ndarray      # (n,) int64
    csi: np.ndarray       # (n, bins) complex64
    agc: np.ndarray       # (n,) int64
    fft: np.ndarray       # (n,) int64


def link_name(room: int, node: int) -> str:
    return f"r{room}n{node}"


@dataclass(frozen=True)
class LinkView:
    link: str
    state: str            # 호흡 / 무호흡 / 움직임 / 판정불가
    rate: float | None    # /min of the best breath candidate
    score: float | None   # best candidate score of the window


@dataclass(frozen=True)
class Verdict:
    time: float
    state: str            # 준비 중 / 호흡 / 무호흡 / 움직임 / 판정불가 / 부재
    rate: float | None    # /min, only while 호흡 with a breath candidate in this update
    why: str
    links: tuple[LinkView, ...]
    ms: float

    def to_dict(self) -> dict:
        return {"time": self.time, "state": CODE[self.state], "label": self.state, "peak_rpm": self.rate, "reason": self.why,
                "input_ok": self.state != "판정불가" and any(k.state != "판정불가" for k in self.links),
                "links": [{"link": k.link, "label": k.state, "rpm": k.rate, "score": k.score} for k in self.links], "ms": round(self.ms, 1)}


class Judge:
    """The one entry of the core. Keeps the verdicts as Verdict in `last`; feed and heartbeat return dicts."""

    def __init__(self, only: tuple[str, ...] | None = None, presence=None, moved=None):
        """presence(t) -> Presence and moved(t) -> bool are answers from outside. Without `moved` the judge decides
        movement itself from each link's window; with it the outside answer is the room's movement."""
        self.only = only
        self.presence = presence
        self.moved = moved
        self.own_motion = None
        if moved is None:
            from breathd import motion  # the judge's own movement measure, only when nobody outside answers
            self.own_motion = motion.moving
        self.model = classify.Model()
        self._restart()
        self.bins: dict[str, int] = {}
        self.seen: collections.Counter = collections.Counter()  # packets per (room, node), wanted or not
        self.last = None

    def _restart(self) -> None:
        self.room = Room(self.model)
        self.room.own_motion = self.own_motion
        self.clock = -math.inf

    def feed(self, batch) -> list[dict]:
        rows: dict[str, list] = {}
        for host_ns, raw in batch:
            if len(raw) < HEADER_BYTES or raw[:4] != b"ARI2":
                continue
            (_, room, node, _, _, boot, _, _, board_us, _, _, _, agc, fft_gain, _, iq_bytes, bins) = HEADER.unpack_from(raw)
            if bins == 0 or iq_bytes != 2 * bins or len(raw) != HEADER_BYTES + iq_bytes:
                continue
            self.seen[(room, node)] += 1
            link = link_name(room, node)
            if self.only and link not in self.only:
                continue
            if link not in self.room.latest and link not in rows:
                self.bins[link] = bins  # a new link, or one back after being dropped: its bin count may have changed
            if self.bins[link] != bins:
                continue
            if host_ns / 1e9 < self.clock - KEEP_S:
                # the host clock stepped back: what is held is in the future now, so start over from this packet
                self._restart()
                rows = {}
                self.bins[link] = bins
            rows.setdefault(link, []).append((host_ns, board_us, boot, agc, fft_gain, raw[HEADER_BYTES:]))
            self.clock = max(self.clock, host_ns / 1e9)
        blocks = []
        for link, r in rows.items():
            iq = np.frombuffer(b"".join(x[5] for x in r), np.int8).reshape(len(r), self.bins[link], 2)
            blocks.append(Block(link, np.array([x[0] for x in r], np.uint64).astype(np.float64) / 1e9,
                                np.array([x[1] for x in r], np.int64), np.array([x[2] for x in r], np.int64),
                                iq[:, :, 1].astype(np.float32) + 1j * iq[:, :, 0].astype(np.float32),
                                np.array([x[3] for x in r], np.int64), np.array([x[4] for x in r], np.int64)))
        self.room.take(blocks)
        return self.heartbeat(self.clock)

    def heartbeat(self, now: float) -> list[dict]:
        out = []
        while True:
            t = self.room.due(now)
            if t is None:
                break
            self.last = self.room.tick(t, self.presence(t) if self.presence else Presence.PRESENT,
                                       self.moved(t) if self.moved else None)
            out.append(self.last.to_dict())
        return out


class Room:
    def __init__(self, model: classify.Model):
        self.model = model
        self.held = {}    # link -> deque of Block, in the order the links first appeared
        self.latest = {}
        self.first = None
        self.first_clock = None
        self.next_t = None
        self.run = 0
        self.hist = collections.deque()  # (tick, link, x60 or None, x20 or None)

    def take(self, blocks) -> None:
        for b in blocks:
            held = self.held.setdefault(b.link, collections.deque())
            self.latest[b.link] = float(b.host[-1])
            if self.first is None:
                self.first = float(b.host[0])
            held.append(b)
            while held and float(held[0].host[-1]) < self.latest[b.link] - KEEP_S:
                held.popleft()

    def due(self, clock_s: float) -> float | None:
        """The update time to run now, or None."""
        if self.first is None:
            return None
        if self.first_clock is None:
            self.first_clock = clock_s
        ready = min(self.latest.values(), default=-math.inf)
        if self.next_t is not None and clock_s - self.next_t > KEEP_S:
            # a long silence or the host clock stepping forward: one verdict for now, not one per 5 s of the gap
            self.next_t = math.floor(clock_s / UPDATE_S) * UPDATE_S
        if self.next_t is None:
            if math.isfinite(ready):
                self.next_t = math.ceil(ready / UPDATE_S) * UPDATE_S
            elif clock_s - self.first_clock >= GRACE_S:
                self.next_t = math.ceil(clock_s / UPDATE_S) * UPDATE_S
            else:
                return None
        if ready >= self.next_t or clock_s >= self.next_t + GRACE_S:
            return self.next_t
        return None

    def tick(self, t: float, presence: Presence = Presence.PRESENT, moved: bool | None = None) -> Verdict:
        t0 = time.perf_counter()
        self.next_t = t + UPDATE_S
        tick = int(round(t / UPDATE_S))
        for link in [k for k, last in self.latest.items() if last < t - KEEP_S]:
            del self.held[link], self.latest[link]
        views, breath, moving, best = [], False, [], (0.0, None)
        for link in list(self.held):
            pk = classify.packets(self.held[link], t - 61, t)
            win = {}
            for W in classify.WINDOWS:
                sel = classify.cut(pk, t - W, t) if pk else None
                win[W] = sel if sel is not None and classify.usable(sel, W) else None
            x60 = classify.rows(win[60.0]) if win[60.0] else None
            x20 = classify.rows(win[20.0]) if win[20.0] else None
            self.hist.append((tick, link, x60, x20))
            if x60 is None:
                views.append(LinkView(link, "판정불가", None, None))
                continue
            sel = win[60.0]
            moving.append(moved is None and self.own_motion(sel["board"] - sel["board"][0], sel["csi"], sel["agc"], sel["fft"]))
            if len(x60) == 0:
                views.append(LinkView(link, "움직임" if moving[-1] else "무호흡", None, None))
                continue
            past = []
            for back in classify.PREV_STEPS:
                x = next((h[2] for h in self.hist if h[0] == tick - back and h[1] == link), None)
                past.append(None if x is None else x[:, 0])
            P = self.model.score(classify.inputs(x60, x20, past))
            P = np.where(x60[:, 0] <= RATE_MAX, P, 0.0)
            j = int(np.argmax(P))
            ok = bool(P[j] >= TAU)
            if ok:
                breath = True
                if P[j] > best[0]:
                    best = (float(P[j]), float(x60[j, 0]))
            views.append(LinkView(link, "움직임" if moving[-1] else "호흡" if ok else "무호흡", float(x60[j, 0]) if ok else None, float(P[j])))
        while self.hist and self.hist[0][0] < tick - KEEP_TICKS:
            self.hist.popleft()
        rate = None
        if presence is Presence.ABSENT:
            state, why, self.run = "부재", "absent", 0
        elif not moving:
            warming = t - self.first < WARMUP_S
            state, why = ("준비 중", "warming") if warming else ("판정불가", "no usable window")
        elif all(moving) if moved is None else moved:
            state, why, self.run = "움직임", "motion", 0
        else:
            self.run = 0 if breath else self.run + 1
            state = "무호흡" if self.run >= WAIT else "호흡"
            why = "confirming apnea" if 0 < self.run < WAIT else ""
            rate = best[1] if breath else None
        return Verdict(t, state, rate, why, tuple(views), (time.perf_counter() - t0) * 1e3)
