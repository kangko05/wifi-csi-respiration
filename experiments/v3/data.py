"""Tables read back from ticks.py output.

Candidate row (ticks):  unit, group, link, tick, t, W, branch, k, power + v3lib.FEATURES
Tick row (per unit):    t, full, touch, clean, marked, hold index it lies in (>= SETTLE into the hold) or -1
Pair row:               unit, group, link, hold, hold_s, a, seg (0 pre, 1 hold), branch, k, f_min, power, ratio_sum, ratio_top, rel + features
"""
import numpy as np

import cands
import base
import ticks as tk
import units
import v3lib

MARKED = ("움직임", "창을 쓸 수 없음")


class Unit:
    def __init__(self, uid, group, links, holds, spans):
        self.uid, self.group, self.links, self.holds, self.spans = uid, group, links, holds, spans
        self.new, self.fold = units.is_new(uid), units.fold(group)
        self.base = base.load(uid)
        t = self.t = self.base["time"]
        self.full = t >= t[0] + 55
        if spans[0]:
            self.full &= np.any([(t >= a) & (t < b) for a, b in spans], axis=0)
        self.touch = np.zeros(len(t), bool)
        for a, b, _ in holds:
            self.touch |= (t - 60 < b) & (t > a)
        self.marked = np.isin(self.base["why"], MARKED) | (self.base["shown"] == "움직임")
        self.clean = self.full & ~self.touch
        self.files = {k: np.load(tk.OUT / f"{uid}.{k}.npz") for k in links}


def load_units(new=True):
    return [Unit(*u) for u in units.specs() if (new or not units.is_new(u[0])) and all((tk.OUT / f"{u[0]}.{k}.npz").exists() for k in u[2])]


def good_hold(note):
    return "제외" not in note and "숨 쉼" not in note


def tick_table(us):
    """All candidate rows as one dict of arrays. unit/group/link are indices into the returned name lists."""
    groups = list(dict.fromkeys(u.group for u in us))
    links = sorted({k for u in us for k in u.links})
    cols = {k: [] for k in ("unit", "group", "link", "tick", "t", "W", "branch", "k", "power")}
    xs = []
    for ui, u in enumerate(us):
        for link in u.links:
            m = u.files[link]["meta"]
            n = len(m)
            cols["unit"].append(np.full(n, ui)), cols["group"].append(np.full(n, groups.index(u.group))), cols["link"].append(np.full(n, links.index(link)))
            for j, name in enumerate(tk.META):
                cols[name].append(m[:, j])
            xs.append(u.files[link]["X"])
    out = {k: np.concatenate(v) for k, v in cols.items()}
    for k in ("unit", "group", "link", "tick", "branch", "k"):
        out[k] = out[k].astype(int)
    out["X"] = np.concatenate(xs).astype(float)
    folds = list(dict.fromkeys(u.fold for u in us))
    out["fold"] = np.array([folds.index(u.fold) for u in us])[out["unit"]]
    out["group"] = out["fold"]
    return out, folds, links


def pair_table(us):
    groups = list(dict.fromkeys(u.group for u in us))
    links = sorted({k for u in us for k in u.links})
    cols = {k: [] for k in ("unit", "group", "link") + tk.PMETA}
    xs, plog = [], []
    for ui, u in enumerate(us):
        for link in u.links:
            m = u.files[link]["pmeta"]
            n = len(m)
            cols["unit"].append(np.full(n, ui)), cols["group"].append(np.full(n, groups.index(u.group))), cols["link"].append(np.full(n, links.index(link)))
            for j, name in enumerate(tk.PMETA):
                cols[name].append(m[:, j])
            xs.append(u.files[link]["pX"])
            plog.extend(map(tuple, u.files[link]["plog"]))
    out = {k: np.concatenate(v) for k, v in cols.items()}
    for k in ("unit", "group", "link", "hold", "seg", "branch", "k"):
        out[k] = out[k].astype(int)
    out["X"] = np.concatenate(xs).astype(float)
    return out, groups, links, plog


BREATH_MAX, OTHER_MIN = 0.25, 0.5
SCHEMES = {"sum": "ratio_sum", "top": "ratio_top", "rel": "rel"}


def pair_label(p, scheme):
    """1 breath, 0 not breath, -1 none. Hold-segment candidates are all 0."""
    r = p[SCHEMES[scheme]]
    lab = np.where(r <= BREATH_MAX, 1, np.where(r >= OTHER_MIN, 0, -1))
    lab[~np.isfinite(r)] = -1
    lab[p["seg"] == 1] = 0
    return lab
