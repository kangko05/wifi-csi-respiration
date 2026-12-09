"""The present judge (variants 'final') replayed per unit, per-tick output kept for v3 to read: tick times, the shown
state and the window-check mark. Same calls as human_public/criterion.one, without its append to grid/criterion.tsv.

    H4_OUT=... H4_PT=... python -B base.py   -> $H4_OUT/v3/base/<unit>.npz (time, shown, why, det); prints the criterion rows
"""
import collections
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "experiments" / "human_public"))
import criterion  # noqa: E402

import numpy as np  # noqa: E402

OUT = Path(os.environ["H4_OUT"]) / "v3" / "base"
g, ea, lib = criterion.g, criterion.ea, criterion.lib


def units():
    return [(uid, group, paths, holds, span) for uid, group, paths, holds, span, rate in g.units("M")]


def one(u):
    uid, group, paths, holds, span = u
    r = lib.judge(ea.swapped(uid, paths), lib.CURRENT, fix=lib.meeting_judge.ADOPTED)
    np.savez(OUT / f"{uid}.npz", **r)
    return group, criterion.tally(r, holds, span)


def load(uid):
    path = OUT / f"{uid}.npz"
    if not path.exists():
        import units
        np.savez(path, **units.judge_now(uid))
    z = np.load(path)
    return {k: z[k] for k in z.files}


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    acc = collections.defaultdict(collections.Counter)
    us = units()
    with ProcessPoolExecutor(8) as pool:
        for group, c in pool.map(one, us):
            acc[group].update(c)
            acc["전체"].update(c)
    for grp in list(dict.fromkeys(u[1] for u in us)) + ["전체"]:
        print(f"{grp:<16} | {criterion.row(acc[grp])}")
