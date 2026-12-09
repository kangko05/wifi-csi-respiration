"""Follow a csirec folder that is being written and print one verdict line every 5 s from the v3 CIR candidate classifier.

A link is breathing when a CIR candidate of its last 60 s scores >= TAU and is no faster than RATE_MAX. The room is
breathing when any link is. Apnea is shown after WAIT updates in a row without a breath candidate. A link with no
usable 60 s window is 판정불가. When the present judge's log shows 움직임 for the same update, 움직임 is shown.

    python -B live_v3.py <recording folder> <present judge log, or - for none> <link> [<link> ...]
"""
import collections
import datetime
import sys
import time
from pathlib import Path

import cands  # first: paths and thread env
import numpy as np

import ticks as tk
import tonight
import v3judge
import v3lib

lib = cands.lib
KST = datetime.timezone(datetime.timedelta(hours=9))
TAU = tonight.TAU
USED = (1,)  # cir. Amplitude and phase are computed and printed, not used (2026-12-09 night: amplitude noise candidates were called breath during holds)
RATE_MAX = 24.0  # /min. Candidates faster than this are not called breath (user, 2026-12-09)
WAIT = 2  # apnea is shown only when this many updates in a row had no breath candidate
KEEP_TICKS = 40
ONLY_USED = True  # compute the branches in USED only; the verdict does not read the others
SHORT = {"amp": "진폭", "cir": "CIR", "phase": "위상"}


def cir(p):
    """The CIR branch of cands.branches alone, same arithmetic."""
    h = p["csi"].astype(np.complex128)
    levels = np.abs(h).mean(axis=0)
    active = np.flatnonzero(levels > 0.05 * levels.max())
    active = active[active != 28]
    carriers = active - 28
    k = carriers - carriers.mean()
    ph = np.unwrap(np.angle(h[:, active]), axis=1)
    slope = ph @ k / np.dot(k, k)
    aligned = h[:, active] * np.exp(-1j * (ph.mean(axis=1, keepdims=True) + slope[:, None] * k))
    taps = cands.waveform._ht20_taps(aligned, carriers)[:, :4]
    return np.c_[taps.real, taps.imag]


def moving(log, t):
    """True when the present judge's line nearest in time (within 4 s) shows 움직임. Its updates are not on the same second."""
    if log == "-":
        return False
    with open(log, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 900))
        lines = f.read().decode("utf-8", "replace").splitlines()
    day = datetime.datetime.fromtimestamp(t, KST).date()
    for line in lines[-4:]:
        part = line.split(" ", 2)
        if len(part) < 2 or len(part[0]) != 8 or part[0][2] != ":":
            continue
        lt = datetime.datetime.combine(day, datetime.time.fromisoformat(part[0]), KST).timestamp()
        if abs(lt - t) <= 4 and part[1] == "움직임":
            return True
    return False


def main(folder, log, links):
    M = tonight.models()
    gens = {k: lib.stream.read(Path(folder), k, None, True) for k in links}
    held = {k: collections.deque() for k in links}
    latest = dict.fromkeys(links, 0.0)
    hist = collections.deque()  # (tick, link index, W, branch, k, feature row)
    start = time.time() - 200
    next_t = None
    run = 0
    while True:
        for k, g in gens.items():
            while True:
                b = next(g)
                if b is None:
                    break
                latest[k] = float(b.host_ns[-1]) / 1e9
                if latest[k] >= start - 70:
                    held[k].append(b)
                while held[k] and float(held[k][0].host_ns[-1]) / 1e9 < latest[k] - 70:
                    held[k].popleft()
        now = min(latest.values())
        if next_t is None:
            if now < start:
                time.sleep(0.2)
                continue
            next_t = np.ceil(now / 5) * 5
        if now < next_t:
            time.sleep(0.2)
            continue
        t, tick = next_t, int(round(next_t / 5))
        next_t += 5
        t0 = time.perf_counter()
        usable = {}
        for li, k in enumerate(links):
            pk = cands.packets(held[k], t - 61, t)
            for W in tk.WINDOWS:
                sel = tk.cut(pk, t - W, t) if pk else None
                ok = sel is not None and tk.usable(sel, W)
                if W == 60.0:
                    usable[k] = ok
                if not ok:
                    continue
                tau = sel["board"] - sel["board"][0]
                chans = {"cir": cir(sel)} if ONLY_USED and USED == (1,) else cands.branches(sel)
                for b, name in enumerate(v3lib.BRANCHES):
                    if name not in chans:
                        continue
                    w = v3lib.Window(tau, chans[name])
                    f, p, _ = v3lib.candidates(w)
                    X = v3lib.features(w, f, p, tk.level_of(name, chans[name]))
                    hist.extend((tick, li, W, b, j, X[j]) for j in range(len(f)))
        while hist and hist[0][0] < tick - KEEP_TICKS:
            hist.popleft()
        rows = list(hist)
        T = {"unit": np.zeros(len(rows), int), "link": np.array([r[1] for r in rows], int), "tick": np.array([r[0] for r in rows], int),
             "W": np.array([r[2] for r in rows], float), "branch": np.array([r[3] for r in rows], int), "k": np.array([r[4] for r in rows], int),
             "X": np.array([r[5] for r in rows], float).reshape(len(rows), len(v3lib.FEATURES))}
        if rows:
            with np.errstate(all="ignore"):
                v3judge.prepare(T, tonight.OPTS)
        cells, breath, best = [], False, (0.0, np.nan, "")
        for li, k in enumerate(links):
            if not usable[k]:
                cells.append(f"{k} 판정불가 nan")
                continue
            tops, link_breath, rate = [], False, np.nan
            for b, name in enumerate(v3lib.BRANCHES):
                r = np.flatnonzero((T["W"] == 60.0) & (T["branch"] == b) & (T["link"] == li) & (T["tick"] == tick))
                if len(r) == 0:
                    tops.append(f"{SHORT[name]} -")
                    continue
                m = M[b]
                X = T["X"][r]
                P = 1 / (1 + np.exp(-(((np.where(np.isfinite(X), X, m["med"]) - m["mu"]) / m["sd"]) @ m["beta"] + m["b0"])))
                P = np.where(T["X"][r, 0] <= RATE_MAX, P, 0.0)
                j = int(np.argmax(P))
                tops.append(f"{SHORT[name]} {P[j]:.2f}")
                if b in USED and P[j] >= TAU:
                    link_breath = True
                    if P[j] > best[0]:
                        best = (float(P[j]), float(T["X"][r[j], 0]), k)
                    rate = float(T["X"][r[j], 0]) if not np.isfinite(rate) else rate
            breath |= link_breath
            cells.append(f"{k} {'호흡' if link_breath else '무호흡'} {rate:.1f}")
            usable[k] = ", ".join(tops)
        clock = datetime.datetime.fromtimestamp(t, KST).strftime("%H:%M:%S")
        if not any(usable.values()):
            state, why = "판정불가", "쓸 수 있는 창 없음"
        else:
            run = 0 if breath else run + 1
            state = "무호흡" if run >= WAIT else "호흡"
            why = ("무호흡 확인 중; " if 0 < run < WAIT else "") + "; ".join(f"{k}: {v}" for k, v in usable.items() if v)
            if moving(log, t):
                state, why, run = "움직임", "지금 판정기의 움직임 표시; " + why, 0
        ms = (time.perf_counter() - t0) * 1e3
        print(clock, state, f"({why})", " | ".join(cells), f"{ms:.0f} ms", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
