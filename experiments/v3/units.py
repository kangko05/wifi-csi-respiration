"""Every people unit v3 reads: the criterion's 39 owner units and the 10 marker-backed awake units of human_public/more.py.

Spec = (uid, group, links, holds [(a, b, note)], spans [(lo, hi) or None = whole file]). The 10 new units have no
holds; their spans are the stated awake-and-still stretches. FOLD names the place group a unit is held out with: a new
unit recorded at the same place and day as an owner group is held out together with it.
"""
import os
import sys
import tempfile
from pathlib import Path

import cands  # first: paths and thread env
import numpy as np

import more  # human_public
import h10_extract  # human_ext

lib = cands.lib
SCRATCH = Path(os.environ.get("V3_TMP", tempfile.gettempdir()))
FOLD = {"9-29 강의실 자연 호흡": "9-29 강의실", "10-11 책상 참기 없음": "10-10·11 책상", "누움 취침 선언 전 침실 10-20": "10-20 밤  누움"}


def specs():
    out = [(uid, group, links, holds, [span]) for uid, group, links, holds, span in cands.unit_specs()]
    for uid, group, paths, spans in more.units():
        out.append((uid, group, tuple(paths), [], spans))
    return out


def is_new(uid):
    return uid in more.FILES or uid in more.PEOPLE


def fold(group):
    return FOLD.get(group, group)


def batches(uid, link, lo, hi):
    """Packets of one link as stream.Batch, read lazily; host time roughly inside [lo, hi] where the reader can cut."""
    if uid in more.FILES:
        yield from more.own.source(more.FILES[uid][2])
    elif uid in more.PEOPLE:
        u = more.PEOPLE[uid]
        folder = h10_extract.REC / u.recording
        with tempfile.TemporaryDirectory(dir=SCRATCH) as d:
            if (folder / "index.tsv").is_file():
                src = folder
            else:
                src = Path(d)
                for p in h10_extract.chunk_files(folder, u.start, u.end):
                    (src / ("chunk_" + p.name if not p.name.startswith("chunk_") else p.name)).symlink_to(p)
            yield from h10_extract.cut(lib.stream.read(src, link), max(lo, u.start), min(hi, u.end))
    else:
        yield from cands.sources(uid, (link,), lo, hi)[link]


def judge_now(uid, paths=None):
    """The present judge's per-update output for a new unit (as more.score: features as extracted, no column swap)."""
    paths = paths or next(p for u, _, p, _ in more.units() if u == uid)
    return lib.judge({k: lib.load(p) for k, p in paths.items()}, lib.CURRENT)
