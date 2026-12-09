"""Replay a csirec recording through the v3 per-branch candidate classifiers (60 s window, linear models fit on all units).

    python -B tonight.py <recording folder> <link> [<link> ...]   -> $H4_OUT/v3/tonight/<folder name>.npz and a printed timeline
"""
import datetime
import pickle
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cands  # first: paths and thread env
import numpy as np

import data
import ticks as tk
import v3judge
import v3lib

lib = cands.lib
OPTS = ("clip", "ended", "prev", "ms", "peer", "hard")
MODEL = v3judge.OUT / "model_full_w60.pkl"
OUT = v3judge.OUT / "tonight"
KST = datetime.timezone(datetime.timedelta(hours=9))
TAU = 0.6


def models():
    if MODEL.exists():
        return pickle.loads(MODEL.read_bytes())
    us = data.load_units(new=True)
    T, _, links = data.tick_table(us)
    lab, dkind = v3judge.direct_truth(us, T, links, "rel")
    v3judge.prepare(T, OPTS)
    breathing = v3judge.breathing_rows(us, T)
    out = {}
    for b in range(3):
        rows = np.flatnonzero((T["W"] == 60.0) & (T["branch"] == b))
        m, _ = v3judge.fit_branch(T, rows, lab, breathing, 60.0, "lin", None, dkind, True)
        out[b] = {"med": m.med, "mu": m.mu, "sd": m.sd, "beta": m.beta, "b0": m.b0}
    MODEL.write_bytes(pickle.dumps(out))
    return out


def extract(job):
    folder, link, times = job
    pk = cands.packets(lib.stream.read(Path(folder), link), times[0] - 61, times[-1] + 1)
    meta, rows = [], []
    for i, t in enumerate(times):
        for W in tk.WINDOWS:
            sel = tk.cut(pk, t - W, t)
            if not tk.usable(sel, W):
                continue
            tau = sel["board"] - sel["board"][0]
            chans = cands.branches(sel)
            for b, name in enumerate(v3lib.BRANCHES):
                w = v3lib.Window(tau, chans[name])
                f, p, _ = v3lib.candidates(w)
                rows.append(v3lib.features(w, f, p, tk.level_of(name, chans[name])))
                meta.extend((i, t, W, b, k) for k in range(len(f)))
    return link, np.array(meta, float).reshape(-1, 5), np.concatenate(rows) if rows else np.empty((0, len(v3lib.FEATURES)))


def span(folder):
    lines = (Path(folder) / "index.tsv").read_text().split("\n")
    return int(lines[0].split()[0]) / 1e9, int(lines[-2].split()[0]) / 1e9


def markers(folder, lo, hi):
    out = []
    p = Path(folder) / "markers.tsv"
    for line in p.read_text(encoding="utf-8").splitlines() if p.exists() else []:
        hms, day, label = line.split("\t")[:3]
        t = datetime.datetime.fromisoformat(f"{day}T{hms}").replace(tzinfo=KST).timestamp()
        if lo <= t <= hi:
            out.append((t, label))
    return out


def main(folder, links):
    lo, hi = span(folder)
    times = np.arange(lo + 60, hi, 5.0)
    with ProcessPoolExecutor(len(links)) as ex:
        got = list(ex.map(extract, [(folder, k, times) for k in links]))
    T = {"unit": [], "link": [], "tick": [], "W": [], "branch": [], "k": []}
    xs = []
    for li, (link, meta, X) in enumerate(got):
        T["unit"].append(np.zeros(len(meta), int)), T["link"].append(np.full(len(meta), li))
        T["tick"].append(meta[:, 0].astype(int)), T["W"].append(meta[:, 2]), T["branch"].append(meta[:, 3].astype(int)), T["k"].append(meta[:, 4].astype(int))
        xs.append(X)
    T = {k: np.concatenate(v) for k, v in T.items()}
    T["X"] = np.concatenate(xs).astype(float)
    v3judge.prepare(T, OPTS)
    M = models()
    P = np.full(len(T["X"]), np.nan)
    for b, m in M.items():
        r = (T["W"] == 60.0) & (T["branch"] == b)
        X = T["X"][r]
        P[r] = 1 / (1 + np.exp(-(((np.where(np.isfinite(X), X, m["med"]) - m["mu"]) / m["sd"]) @ m["beta"] + m["b0"])))
    OUT.mkdir(parents=True, exist_ok=True)
    np.savez(OUT / (Path(folder).name + ".npz"), times=times, links=np.array(links), P=P, **T)
    marks = markers(folder, lo, hi)
    clock = lambda t: datetime.datetime.fromtimestamp(t, KST).strftime("%H:%M:%S")
    print("markers:", ", ".join(f"{clock(t)} {label}" for t, label in marks))
    print("칸 = 갈래별 가장 숨다운 후보의 점수와 분당 횟수. * = 점수가", TAU, "이상(숨으로 부름)")
    for i, t in enumerate(times):
        cells = []
        for li, link in enumerate(links):
            part = []
            for b, name in enumerate(v3lib.BRANCHES):
                r = np.flatnonzero((T["W"] == 60.0) & (T["branch"] == b) & (T["link"] == li) & (T["tick"] == i))
                if len(r) == 0:
                    part.append(f"{name} -")
                    continue
                j = r[np.argmax(P[r])]
                part.append(f"{name} {P[j]:.2f}{'*' if P[j] >= TAU else ' '}{T['X'][j, 0]:4.1f}")
            cells.append(f"{link}: " + " ".join(part))
        note = " ".join(label for mt, label in marks if t - 5 < mt <= t)
        print(clock(t), " | ".join(cells), note)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
