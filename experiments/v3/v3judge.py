"""v3 steps B, C, D: candidate truth on the 5 s updates, one classifier per input branch, the update-by-update verdict,
and the score with the criterion's own tally (human_public/criterion.tally).

Truth of a candidate row (window of W seconds ending at update time t) means "a breath that is still going at t".
  direct 0 (hold)   every candidate of an update with a + HOLD_IN <= t <= b, holds >= 10 s that are not excluded
  direct 1 (pre)    update with a - PRE_S <= t <= a of a kept pair (hold >= 15 s): the candidate within TOL of a pair
                    candidate labelled breath by the pair scheme (same unit, link, branch)
  direct 0 (stood)  same updates, candidate within TOL of a pair candidate labelled not breath (it stood through the hold)
  weak 1            breathing update (60 s clear of every hold, not marked by the window check): the branch's top-scored
                    candidate, when its score reaches the lower quartile of the direct breath scores of the training groups
  weak 0            in those same windows, a candidate >= 2 SEP from the top one and not at its double or half
Weak truth is made inside each fold from the training groups only (the judged group takes no part), two rounds.
Verdict at an update: breath when any candidate of any used branch of any link has p >= tau, else no breath. Updates the
present judge marks 움직임 / 창을 쓸 수 없음 keep that mark. No waiting, holding or re-entry rule.

    H4_OUT=... H4_PT=... python -B v3judge.py fit [scheme]      -> $H4_OUT/v3/pred_<scheme>.npz (held-out p per candidate row)
    ... python -B v3judge.py score [scheme] [tau]               -> tables, $H4_OUT/v3/score_<scheme>.tsv
"""
import collections
import itertools
import os
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.stats import rankdata

import data
import v3lib

criterion = data.base.criterion
OUT = Path(os.environ["H4_OUT"]) / "v3"
HOLD_IN, PRE_S = 8.0, 25.0
ROUNDS = 2
L2 = 1.0
NF = len(v3lib.FEATURES)
USE = [i for i, f in enumerate(v3lib.FEATURES)]
BINS = criterion.BINS


def tol(W):
    return max(1.5, 0.5 * 120.0 / W)  # /min


# ---------- truth on update rows ----------

def direct_truth(us, T, links, scheme):
    """-> (label -1/0/1, kind 0 none / 1 pre breath / 2 hold / 3 stood / 4 hold, at the pair's breath frequency = the breath that ended) per candidate row"""
    p, _, plinks, _ = data.pair_table(us)
    plab = data.pair_label(p, scheme)
    lab, kind = np.full(len(T["t"]), -1), np.zeros(len(T["t"]), int)
    f = T["X"][:, 0]
    for ui, u in enumerate(us):
        mu = T["unit"] == ui
        if not mu.any():
            continue
        for h, (a, b, note) in enumerate(u.holds):
            if not data.good_hold(note):
                continue
            inhold = mu & (T["t"] >= a + HOLD_IN) & (T["t"] <= b)
            if b - a >= 10:
                lab[inhold], kind[inhold] = 0, 2
            pm = (p["unit"] == ui) & (p["hold"] == h) & (p["seg"] == 0)
            if not pm.any():
                continue
            for r in np.flatnonzero(pm & (plab == 1)):
                m = inhold & (T["link"] == links.index(plinks[p["link"][r]])) & (T["branch"] == p["branch"][r])
                m &= np.abs(f - p["f_min"][r]) <= np.where(T["W"] == 60.0, tol(60.0), tol(20.0))
                kind[m] = 4
            near = mu & (T["t"] >= a - PRE_S) & (T["t"] <= a)
            for li in np.unique(p["link"][pm]):
                for br in range(3):
                    q = pm & (p["link"] == li) & (p["branch"] == br)
                    rows = np.flatnonzero(near & (T["link"] == links.index(plinks[li])) & (T["branch"] == br))
                    if not len(rows):
                        continue
                    tl = np.array([tol(w) for w in T["W"][rows]])
                    hit = {v: np.zeros(len(rows), bool) for v in (1, 0)}
                    for fp, lp in zip(p["f_min"][q], plab[q]):
                        if lp >= 0:
                            hit[lp] |= np.abs(f[rows] - fp) <= tl
                    lab[rows[hit[1]]], kind[rows[hit[1]]] = 1, 1
                    only0 = hit[0] & ~hit[1]
                    lab[rows[only0]], kind[rows[only0]] = 0, 3
    return lab, kind


def breathing_rows(us, T):
    """Rows of updates 60 s clear of every hold, inside the span, not marked by the window check."""
    ok = np.zeros(len(T["t"]), bool)
    for ui, u in enumerate(us):
        m = T["unit"] == ui
        ok[m] = (u.clean & ~u.marked)[T["tick"][m]]
    return ok


# ---------- classifiers ----------

class Linear:
    def __init__(self, X, y, w, ref):
        with np.errstate(all="ignore"):
            self.med = np.nan_to_num(np.nanmedian(ref, axis=0), nan=0.0)  # a column with no value at all (60 s-only values on 20 s rows) is a constant
        z = np.where(np.isfinite(ref), ref, self.med)
        self.mu, self.sd = z.mean(axis=0), z.std(axis=0) + 1e-9
        Z, w = self._z(X), w / w.sum()

        def loss(v):
            s = Z @ v[:-1] + v[-1]
            pr = 1 / (1 + np.exp(-np.clip(s, -30, 30)))
            g = w * (pr - y)
            return float((w * (np.logaddexp(0, s) - y * s)).sum() + 0.5 * L2 / len(y) * (v[:-1] ** 2).sum()), np.r_[Z.T @ g + L2 / len(y) * v[:-1], g.sum()]

        v = minimize(loss, np.zeros(Z.shape[1] + 1), jac=True, method="L-BFGS-B").x
        self.beta, self.b0 = v[:-1], v[-1]

    def _z(self, X):
        return (np.where(np.isfinite(X), X, self.med) - self.mu) / self.sd

    def score(self, X):
        return self._z(X) @ self.beta + self.b0


class Stumps:
    """Shallow non-linear: 150 boosted one-split rules on 16-quantile cuts (an additive model, no interactions)."""

    def __init__(self, X, y, w, ref):
        with np.errstate(all="ignore"):
            self.med = np.nan_to_num(np.nanmedian(ref, axis=0), nan=0.0)  # a column with no value at all (60 s-only values on 20 s rows) is a constant
        ref = np.where(np.isfinite(ref), ref, self.med)
        self.cuts = [np.unique(np.quantile(ref[:, j], np.linspace(0, 1, 17)[1:-1])) for j in range(ref.shape[1])]
        X = np.where(np.isfinite(X), X, self.med)
        w = w / w.sum()
        self.b0 = float(np.log((w * y).sum() / (w * (1 - y)).sum()))
        s = np.full(len(y), self.b0)
        self.rules = []
        side = [(X[:, j][:, None] > self.cuts[j][None, :]).astype(float) for j in range(X.shape[1])]
        for _ in range(150):
            pr = 1 / (1 + np.exp(-s))
            g, hs = w * (y - pr), w * pr * (1 - pr) + 1e-12
            best = None
            for j, sd in enumerate(side):
                gr, hr = g @ sd, hs @ sd
                gl, hl = g.sum() - gr, hs.sum() - hr
                gain = gr ** 2 / (hr + 1e-9) + gl ** 2 / (hl + 1e-9)
                c = int(np.argmax(gain))
                if best is None or gain[c] > best[0]:
                    best = (gain[c], j, c, 0.3 * gl[c] / (hl[c] + 1e-9), 0.3 * gr[c] / (hr[c] + 1e-9))
            _, j, c, vl, vr = best
            self.rules.append((j, self.cuts[j][c], vl, vr))
            s = s + np.where(side[j][:, c] > 0, vr, vl)

    def score(self, X):
        X = np.where(np.isfinite(X), X, self.med)
        s = np.full(len(X), self.b0)
        for j, cut, vl, vr in self.rules:
            s += np.where(X[:, j] > cut, vr, vl)
        return s


KINDS = {"lin": Linear, "stump": Stumps}


HARD = 4.0  # weight factor of the top-scored not-breath candidate of each hold update in the extra fit (option hard)


def fit_branch(T, rows, lab, breathing, W, kind, use=None, dkind=None, hard=False):
    use = list(range(T["X"].shape[1])) if use is None else use
    """rows: candidate rows of one (W, branch) in the training groups. -> (model, weak label per row -1/0/1)"""
    X = T["X"][rows][:, use]
    y0 = lab[rows]
    f = T["X"][rows, 0]
    wid = np.unique(np.stack([T["unit"][rows], T["link"][rows], T["tick"][rows]]), axis=1, return_inverse=True)[1].ravel()
    weak = np.full(len(rows), -1)
    model = None
    for rnd in range(ROUNDS + 1):
        y = np.where(y0 >= 0, y0, weak)
        m = y >= 0
        w = np.zeros(len(rows))
        cls = np.where(y0 >= 0, dkind[rows] if dkind is not None else 0, 9)  # ended breath, hold, stood get a class each when dkind is given
        for c in (0, 1):
            for k in np.unique(cls[y == c]):
                s = (y == c) & (cls == k)
                w[s] = 1.0 / s.sum()
            w[y == c] /= w[y == c].sum()
        model = KINDS[kind](X[m], y[m].astype(float), w[m], X)
        if rnd == ROUNDS:
            break
        s = model.score(X)
        line = np.quantile(s[y0 == 1], 0.25)
        best = np.full(wid.max() + 1, -np.inf)
        np.maximum.at(best, wid, s)
        is_top = (s == best[wid]) & breathing[rows] & (y0 < 0)
        ftop = np.full(wid.max() + 1, np.nan)
        ftop[wid[is_top]] = f[is_top]
        ft = ftop[wid]
        weak = np.full(len(rows), -1)
        sure = is_top & (s >= line)
        weak[sure] = 1
        conf = np.zeros(wid.max() + 1, bool)
        conf[wid[sure]] = True
        far = (np.abs(f - ft) >= 240.0 / W) & (np.abs(f - 2 * ft) > tol(W)) & (np.abs(f - ft / 2) > tol(W))
        weak[conf[wid] & ~is_top & far & breathing[rows] & (y0 < 0)] = 0
    if hard:
        # the verdict of an update is decided by its top-scored candidate: fit once more with the top-scored direct
        # not-breath candidate of every update weighted up
        s = np.where(y0 == 0, model.score(X), -np.inf)
        best = np.full(wid.max() + 1, -np.inf)
        np.maximum.at(best, wid, s)
        w[(y0 == 0) & (s == best[wid])] *= HARD
        w[y == 0] /= w[y == 0].sum()
        model = KINDS[kind](X[m], y[m].astype(float), w[m], X)
    return model, weak


CLIP = ("end1_med", "end1_top", "end2_med", "end2_top", "tail6_med", "tail6_top", "tail10_med", "tail10_top", "cend20_med", "cend20_top", "cend30_med", "cend30_top")
TAUS = np.round(np.arange(0.30, 0.96, 0.05), 2)
TRAIN_B, TRAIN_FA = 0.97, 0.03


PREV = ("prev1", "prev2", "prev3")
PREV_CAP = 6.0  # /min


MS_FROM = ("so_top", "so_med", "lock_top", "pat_end", "pat_half", "run_top", "duty_top", "cv_top", "share", "rank", "end2_top", "tail10_top")
MS = ("none20", "dist20", "amp20_60") + tuple(n + "@20" for n in MS_FROM)


PEER_FROM = ("so_top", "so_med", "lock_top", "lock_med", "rep_top", "pat_end", "pat_half", "depth_top", "h2lock_top", "frac", "coh", "cv_top", "jit_top", "run_top")
PEER = tuple(n + "-peer" for n in PEER_FROM)


HIST = ("hist20", "hist20_top", "hist20_n")
HIST_BACK, HIST_TOL = 9, 1.5  # nine earlier 20 s windows that share no packet with each other (3 minutes), +-1.5 /min


def names(opts):
    return (list(v3lib.FEATURES) + (list(PEER) if "peer" in opts else []) + (list(MS) if "ms" in opts else [])
            + (list(HIST) if "hist" in opts else []) + (list(PREV) if "prev" in opts else []))


def history(T):
    """How often the candidate's frequency was a candidate before: among the 20 s windows of the same link and branch that
    ended 20, 40, ... 180 s earlier, the share holding a candidate within HIST_TOL (hist20), the share where that one was the
    window's first-picked candidate (hist20_top), and how many such windows existed (hist20_n). Past windows only."""
    f = T["X"][:, 0]
    short = {}
    for r in np.flatnonzero(T["W"] == 20.0):
        short.setdefault((T["unit"][r], T["link"][r], T["branch"][r], T["tick"][r]), []).append((f[r], T["k"][r]))
    short = {k: (np.array([x for x, _ in v]), np.array([q for _, q in v])) for k, v in short.items()}
    out = np.full((len(f), 3), np.nan)
    for r in range(len(f)):
        n = hit = top = 0
        for back in range(1, HIST_BACK + 1):
            past = short.get((T["unit"][r], T["link"][r], T["branch"][r], T["tick"][r] - 4 * back))
            if past is None:
                continue
            n += 1
            d = np.abs(past[0] - f[r])
            j = int(np.argmin(d))
            if d[j] <= HIST_TOL:
                hit += 1
                top += past[1][j] == 0
        if n:
            out[r] = hit / n, top / n, n
    return out


def peers(T):
    """A value minus the median of the same value over the other candidates of the same window (same update, link, branch,
    window length): how far the candidate stands from the periodic candidates beside it, most of which are noise."""
    cols = [v3lib.FEATURES.index(n) for n in PEER_FROM]
    X = T["X"][:, cols]
    key = np.stack([T["unit"], T["link"], T["branch"], T["W"].astype(int), T["tick"]])
    order = np.lexsort(key[::-1])
    cut = np.flatnonzero(np.any(np.diff(key[:, order], axis=1) != 0, axis=0)) + 1
    out = np.full(X.shape, np.nan)
    with np.errstate(all="ignore"):
        for seg in np.split(order, cut):
            if len(seg) < 2:
                continue
            x = X[seg]
            for i, r in enumerate(seg):
                out[r] = x[i] - np.nanmedian(np.delete(x, i, axis=0), axis=0)
    return out


def multi_scale(T):
    """For a 60 s candidate: the same line re-measured on the last 20 s = the 20 s window candidate of the same update, link
    and branch nearest in frequency, when within tol(20). none20 = 1 when the 20 s window has no candidate that near.
    amp20_60 = log10 of (depth over the last 20 s / depth over the 60 s). 20 s rows get nan in all of these."""
    F = v3lib.FEATURES
    f = T["X"][:, 0]
    out = np.full((len(f), len(MS)), np.nan)
    cols = [F.index(n) for n in MS_FROM]
    dcol = F.index("depth_top")
    short = {}
    for r in np.flatnonzero(T["W"] == 20.0):
        short.setdefault((T["unit"][r], T["link"][r], T["branch"][r], T["tick"][r]), []).append(r)
    for r in np.flatnonzero(T["W"] == 60.0):
        rows = short.get((T["unit"][r], T["link"][r], T["branch"][r], T["tick"][r]))
        if rows is None:
            continue
        j = min(rows, key=lambda q: abs(f[q] - f[r]))
        d = abs(f[j] - f[r])
        if d > tol(20.0):
            out[r, 0], out[r, 1] = 1.0, tol(20.0)
            continue
        out[r, 0], out[r, 1], out[r, 2] = 0.0, d, T["X"][j, dcol] - T["X"][r, dcol]
        out[r, 3:] = T["X"][j, cols]
    return out


def prepare(T, opts):
    ms = multi_scale(T) if "ms" in opts else None
    pe = peers(T) if "peer" in opts else None
    hi = history(T) if "hist" in opts else None
    if "clip" in opts:  # the end values only say "it shrank at the end"; growth at the end is no evidence of breath
        cols = [v3lib.FEATURES.index(n) for n in CLIP]
        T["X"][:, cols] = np.minimum(T["X"][:, cols], 0.0)
    base = T["X"]
    if pe is not None:
        T["X"] = np.column_stack([T["X"], pe])
    if ms is not None:
        T["X"] = np.column_stack([T["X"], ms])
    if hi is not None:
        T["X"] = np.column_stack([T["X"], hi])
    if "prev" in opts:
        # distance (/min, capped) from the candidate to the nearest candidate of the same link and branch in the window that
        # ended W, 2 W and 3 W earlier: windows that share no packet with this one. nan when that update has no window.
        f = base[:, 0]
        key = np.stack([T["unit"], T["link"], T["branch"], (T["W"]).astype(int)])
        order = np.lexsort((T["tick"], key[3], key[2], key[1], key[0]))
        extra = np.full((len(f), 3), np.nan)
        cut = np.flatnonzero(np.any(np.diff(key[:, order], axis=1) != 0, axis=0)) + 1
        for seg in np.split(order, cut):
            step = int(T["W"][seg[0]] // 5)
            by = {}
            for r in seg:
                by.setdefault(T["tick"][r], []).append(f[r])
            for r in seg:
                for j in range(3):
                    past = by.get(T["tick"][r] - (j + 1) * step)
                    if past is not None:
                        extra[r, j] = min(PREV_CAP, min(abs(f[r] - x) for x in past))
        T["X"] = np.column_stack([T["X"], extra])


def tick_index(us, T, W):
    """Global update index per candidate row and, per update: fold, group, breathing-and-unmarked flag."""
    off = np.cumsum([0] + [len(u.t) for u in us])
    gid = off[T["unit"]] + T["tick"]
    fold = np.concatenate([np.full(len(u.t), T["fold"][T["unit"] == ui][0]) for ui, u in enumerate(us)])
    grp = np.concatenate([np.full(len(u.t), ui) for ui, u in enumerate(us)])
    gname = np.array([u.group for u in us])[grp]
    ok = np.concatenate([u.clean & ~u.marked for u in us])
    allc = np.concatenate([u.clean for u in us])
    return gid, fold, gname, ok, allc, off[-1]


def nested_tau(P_in, rows, gid, n, train, gname, ok, allc):
    """The tau at which the fewest training place groups (>= 30 breathing updates) miss B >= TRAIN_B or FA <= TRAIN_FA, the
    largest such tau (three branches fused, in-sample scores of the fold's own models)."""
    best, best_fail = TAUS[0], None
    groups = [g for g in np.unique(gname[train & ok]) if (train & ok & (gname == g)).sum() >= 30]
    for tau in TAUS:
        has = np.bincount(gid[rows][P_in >= tau], minlength=n) > 0
        fail = 0
        for g in groups:
            m = train & ok & (gname == g)
            fail += has[m].mean() < TRAIN_B or (~has[m]).sum() > TRAIN_FA * (train & allc & (gname == g)).sum()
        if best_fail is None or fail <= best_fail:
            best, best_fail = tau, fail
    return float(best)


ALPHAS = (0.30, 0.25, 0.20, 0.15, 0.12, 0.10, 0.08, 0.06, 0.05, 0.04, 0.03, 0.02, 0.01)


def nested_alpha(ps, trs, negs, gid, n, train, gname, ok, allc):
    """Per-branch thresholds at one shared false-breath rate: tau_b = the (1 - alpha) quantile of the branch's in-sample
    scores on the training groups' direct not-breath candidates. alpha = the strictest one at which the fewest training
    place groups miss B >= TRAIN_B or FA <= TRAIN_FA with the three branches fused. -> (alpha, [tau per branch])"""
    groups = [g for g in np.unique(gname[train & ok]) if (train & ok & (gname == g)).sum() >= 30]
    best = None
    for alpha in ALPHAS:
        taus = [float(np.quantile(p[neg], 1 - alpha)) for p, neg in zip(ps, negs)]
        has = np.zeros(n, bool)
        for p, tr, tau in zip(ps, trs, taus):
            has |= np.bincount(gid[tr][p >= tau], minlength=n) > 0
        fail = 0
        for g in groups:
            m = train & ok & (gname == g)
            fail += has[m].mean() < TRAIN_B or (~has[m]).sum() > TRAIN_FA * (train & allc & (gname == g)).sum()
        if best is None or fail <= best[0]:
            best = (fail, alpha, taus)
    return best[1], best[2]


def fit(scheme, kind="lin", use=None, tag="", opts=()):
    us = data.load_units(new=os.environ.get("V3_NEW", "1") == "1")
    T, groups, links = data.tick_table(us)
    lab, dkind = direct_truth(us, T, links, scheme)
    prepare(T, opts)
    use = list(range(T["X"].shape[1])) if use is None else use
    dk = dkind if "ended" in opts else None
    breathing = breathing_rows(us, T)
    P = np.full(len(lab), np.nan)
    call = np.zeros(len(lab), bool)
    weak_all = np.full(len(lab), -1)
    taus = []
    for W in np.unique(T["W"]):
        gid, tfold, gname, ok, allc, n = tick_index(us, T, W)
        for gi in range(len(groups)):
            trs, ps = [], []
            for b in range(3):
                sel = (T["W"] == W) & (T["branch"] == b)
                tr = np.flatnonzero(sel & (T["group"] != gi))
                te = np.flatnonzero(sel & (T["group"] == gi))
                model, _ = fit_branch(T, tr, lab, breathing, W, kind, use, dk, "hard" in opts)
                P[te] = 1 / (1 + np.exp(-model.score(T["X"][te][:, use])))
                trs.append(tr), ps.append(1 / (1 + np.exp(-model.score(T["X"][tr][:, use]))))
            if "fpr" in opts:
                alpha, tb = nested_alpha(ps, trs, [lab[tr] == 0 for tr in trs], gid, n, tfold != gi, gname, ok, allc)
                for b in range(3):
                    te = (T["W"] == W) & (T["group"] == gi) & (T["branch"] == b)
                    call[te] = P[te] >= tb[b]
                taus.append((W, groups[gi], alpha))
                print(f"W {int(W)} 뺀 묶음 {groups[gi]}: 거짓 숨 비율 {alpha} -> tau 진폭 {tb[0]:.2f} CIR {tb[1]:.2f} 위상 {tb[2]:.2f}", flush=True)
                continue
            tau = nested_tau(np.concatenate(ps), np.concatenate(trs), gid, n, tfold != gi, gname, ok, allc)
            te = (T["W"] == W) & (T["group"] == gi)
            call[te] = P[te] >= tau
            taus.append((W, groups[gi], tau))
            print(f"W {int(W)} 뺀 묶음 {groups[gi]}: tau {tau}", flush=True)
        for b in range(3):
            rows = np.flatnonzero((T["W"] == W) & (T["branch"] == b))
            model, weak = fit_branch(T, rows, lab, breathing, W, kind, use, dk, "hard" in opts)
            weak_all[rows] = weak
            if kind == "lin":
                np.save(OUT / f"beta_{scheme}{tag}_{int(W)}_{v3lib.BRANCHES[b]}.npy", model.beta)
            sel = np.zeros(len(lab), bool)
            sel[rows] = True
            print(f"W {int(W)} {v3lib.BRANCHES[b]:<5} rows {len(rows)} 직접: 숨 {int(((lab == 1) & sel).sum())} / 참는 구간 {int(((dkind == 2) & sel).sum())} / 그중 끝난 숨 자리 {int(((dkind == 4) & sel).sum())} / 참아도 남음 {int(((dkind == 3) & sel).sum())}"
                  f" | 약한 숨 {int((weak == 1).sum())} / 약한 아님 {int((weak == 0).sum())} (전체 자료로 맞출 때)", flush=True)
    np.savez(OUT / f"pred_{scheme}_{kind}{tag}.npz", P=P, call=call, lab=lab, dkind=dkind, weak=weak_all, taus=np.array(taus, dtype=str))
    return P


# ---------- verdict and score ----------

COMBOS = [c for n in (1, 2, 3) for c in itertools.combinations(range(3), n)]
CNAME = {c: "+".join(("진폭", "CIR", "위상")[i] for i in c) for c in COMBOS}


def has_breath(us, T, P, tau, W):
    """-> {unit index: (3, n_ticks) bool, any link}, {unit index: (n_ticks,) bool any link had a usable window}"""
    sel = (T["W"] == W) & (P >= tau)
    out, judged = {}, {}
    for ui, u in enumerate(us):
        hb = np.zeros((3, len(u.t)), bool)
        m = sel & (T["unit"] == ui)
        hb[T["branch"][m], T["tick"][m]] = True
        out[ui] = hb
        j = np.zeros(len(u.t), bool)
        for link in u.links:
            w = u.files[link]["win"]
            ok = w[(w[:, 2] == W) & (w[:, 3] == 1), 0].astype(int)
            j[ok] = True
        judged[ui] = j
    return out, judged


def shown_of(u, breath, judged):
    shown = np.where(breath, "호흡", "무호흡").astype(object)
    shown[~judged] = "판정 없음"
    shown[u.marked] = np.where(u.base["shown"][u.marked] == "움직임", "움직임", "표시")
    return shown.astype(str)


def tally(us, hb, judged, combo):
    acc = collections.defaultdict(collections.Counter)
    for ui, u in enumerate(us):
        r = dict(time=u.t, shown=shown_of(u, hb[ui][list(combo)].any(axis=0), judged[ui]), why=u.base["why"])
        add(acc, u, r)
    return acc


TOTAL, TOTAL_NEW = "전체(39단위)", "새 10단위 전체"


def add(acc, u, r):
    for span in u.spans:
        c = criterion.tally(r, u.holds, span)
        acc[u.group].update(c)
        acc[TOTAL_NEW if u.new else TOTAL].update(c)


def cell(c):
    pct = lambda a, b: f"{100 * a / b:.0f}%" if b else "-"
    return f"B {pct(c['clean_b'], c['clean'])} ({c['clean']}) FA {c['clean_a']}/{c['clean_all']} 참기 {c['s15-24']}/{c['n15-24']} {c['s>=25']}/{c['n>=25']}"


def passed(c):
    if c["clean"] < 30:
        return "-"
    return "통과" if c["clean_b"] >= 0.95 * c["clean"] and c["clean_a"] <= 0.05 * c["clean_all"] else "미달"


def base_tally(us):
    acc = collections.defaultdict(collections.Counter)
    for u in us:
        add(acc, u, u.base)
    return acc


def auc(x, y):
    n1, n0 = int((y == 1).sum()), int((y == 0).sum())
    if not n1 or not n0:
        return np.nan
    r = rankdata(x)
    return float((r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def score(scheme, kind="lin", tau=0.5, tag="", quiet=False):
    us = data.load_units(new=os.environ.get("V3_NEW", "1") == "1")
    T, groups, links = data.tick_table(us)
    z = np.load(OUT / f"pred_{scheme}_{kind}{tag}.npz")
    P, lab, dkind = z["P"], z["lab"], z["dkind"]
    Pv = P
    if tau == "nested":
        Pv, tau_v = z["call"].astype(float), 0.5
        lines_t = "; ".join(f"W{int(float(w))} {g} {t}" for w, g, t in z["taus"])
    else:
        tau_v = tau
    lines = []
    say = lambda s="": lines.append(s)
    say(f"# scheme {scheme} classifier {kind}{tag} tau {tau}")
    if tau == "nested":
        say("묶음을 뺄 때마다 학습 묶음에서 고른 tau: " + lines_t)
    say("\n## 후보 단위 AUC (빼 둔 묶음의 예측, 직접 정답만). 칸 = 전체 / 직전 숨 대 참는 구간 / 직전 숨 대 참아도 남음 | 묶음별(전체 정의)")
    for W in (20.0, 60.0):
        for b in range(3):
            m = (T["W"] == W) & (T["branch"] == b) & (lab >= 0)
            a_all = auc(P[m], lab[m])
            m2, m3 = m & (dkind != 3), m & (dkind != 2)
            per = []
            for gi, g in enumerate(groups):
                gm = m & (T["group"] == gi)
                if (lab[gm] == 1).sum() >= 5 and (lab[gm] == 0).sum() >= 5:
                    per.append(f"{g} {auc(P[gm], lab[gm]):.2f} (숨 {(lab[gm] == 1).sum()}/아님 {(lab[gm] == 0).sum()})")
            say(f"W {int(W)} {v3lib.BRANCHES[b]:<5} {a_all:.3f} / {auc(P[m2], lab[m2]):.3f} / {auc(P[m3], lab[m3]):.3f} (숨 {(lab[m] == 1).sum()}, 참는 구간 {(dkind[m] == 2).sum()}, 남음 {(dkind[m] == 3).sum()}) | " + "; ".join(per))
    bt = base_tally(us)
    old = list(dict.fromkeys(u.group for u in us if not u.new))
    new = list(dict.fromkeys(u.group for u in us if u.new))
    order = old + [TOTAL] + new + ([TOTAL_NEW] if new else [])
    tsv = ["W\tcombo\tgroup\tclean\tclean_b\tclean_all\tclean_a\tn15-24\ts15-24\tn>=25\ts>=25\tn<15\ts<15\tverdict"]
    result = {}
    for W in (20.0, 60.0):
        hb, judged = has_breath(us, T, Pv, tau_v, W)
        say(f"\n## W = {int(W)} s. 칸 = 숨 창을 호흡으로 B (표시 없는 숨 창 수), 거짓 무호흡 FA / 숨 창 전체, 참기 15~24초, 25초 이상 | 기준(B >= 95%, FA <= 5%, 숨 창 30개 이상인 묶음)")
        for g in order:
            say(f"{g}")
            say(f"    {'지금 판정기':<12} {cell(bt[g])} | {passed(bt[g])}")
            for combo in COMBOS:
                acc = tally(us, hb, judged, combo)
                c = acc[g]
                result[(W, combo, g)] = c
                say(f"    {CNAME[combo]:<12} {cell(c)} | {passed(c)}")
                tsv.append("\t".join(map(str, [int(W), CNAME[combo], g, c["clean"], c["clean_b"], c["clean_all"], c["clean_a"], c["n15-24"], c["s15-24"], c["n>=25"], c["s>=25"], c["n<15"], c["s<15"], passed(c)])))
        nj = sum(int((u.clean & ~u.marked & ~judged[ui]).sum()) for ui, u in enumerate(us))
        say(f"표시 없는 숨 창 가운데 v3 창을 못 만든 갱신(판정 없음): {nj}")
        say(f"\n### 사각 보완 W = {int(W)} s (표시 없는 숨 창: 그 갈래 혼자는 무호흡인데 다른 갈래가 숨 후보를 낸 수 / 그 갈래 혼자 무호흡인 수)")
        miss = {b: 0 for b in range(3)}
        saved = {b: 0 for b in range(3)}
        for ui, u in enumerate(us):
            cm = u.clean & ~u.marked & judged[ui]
            for b in range(3):
                mb = cm & ~hb[ui][b]
                miss[b] += int(mb.sum())
                saved[b] += int((mb & hb[ui][[x for x in range(3) if x != b]].any(axis=0)).sum())
        say("  " + ", ".join(f"{('진폭', 'CIR', '위상')[b]} {saved[b]}/{miss[b]}" for b in range(3)))
        say("  참기(15초 이상): 갈래 혼자 잡은 수 -> 셋을 합치면 남는 수")
        full = result[(W, (0, 1, 2), TOTAL)]
        say("  " + ", ".join(f"{CNAME[(b,)]} {result[(W, (b,), TOTAL)]['s15-24'] + result[(W, (b,), TOTAL)]['s>=25']}" for b in range(3)) + f" -> 셋 {full['s15-24'] + full['s>=25']} / {full['n15-24'] + full['n>=25']}")
    (OUT / f"score_{scheme}_{kind}{tag}_{tau}.tsv").write_text("\n".join(tsv) + "\n", encoding="utf-8")
    (OUT / f"score_{scheme}_{kind}{tag}_{tau}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if not quiet:
        print("\n".join(lines))
    return result


def weights(scheme, tag=""):
    for W in (20, 60):
        print(f"\n## 표준화 무게 W = {W} s (전체 자료로 맞춘 선형 분류기; 값 = 특징이 1 표준편차 클 때 숨 쪽 로그 승산 변화)")
        betas = {b: np.load(OUT / f"beta_{scheme}{tag}_{W}_{b}.npy") for b in v3lib.BRANCHES}
        names = globals()["names"](tuple(tag.split("-")))
        print("특징".ljust(12) + "".join(b.rjust(8) for b in v3lib.BRANCHES))
        for i, n in enumerate(names):
            print(n.ljust(12) + "".join(f"{betas[b][i]:8.2f}" for b in v3lib.BRANCHES))
        print("갈래별 절댓값 합에서 차지하는 몫")
        for fam, fs in {**v3lib.FAMILY, "같은 창의 다른 후보 대비": PEER, "마지막 20초에서 다시 잰 값": MS, "앞 창에도 있었나": HIST + PREV}.items():
            idx = [names.index(f) for f in fs if f in names]
            print(f"  {fam:<16}" + "".join(f"{100 * np.abs(betas[b][idx]).sum() / np.abs(betas[b]).sum():7.0f}%" for b in v3lib.BRANCHES))


if __name__ == "__main__":
    cmd = sys.argv[1]
    scheme = sys.argv[2] if len(sys.argv) > 2 else "rel"
    kind = sys.argv[3] if len(sys.argv) > 3 else "lin"
    tag = sys.argv[4] if len(sys.argv) > 4 else ""
    opts = tuple(o for o in tag.split("-") if o)
    if cmd == "fit":
        fit(scheme, kind, tag=tag, opts=opts)
    elif cmd == "score":
        tau = sys.argv[5] if len(sys.argv) > 5 else "0.5"
        score(scheme, kind, tau if tau == "nested" else float(tau), tag=tag)
    elif cmd == "weights":
        weights(scheme, tag)
