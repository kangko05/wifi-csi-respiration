"""특징을 합쳤을 때: 한 녹화를 빼고 나머지로 무게를 잡아, 뺀 녹화에서 숨 후보와 숨 아닌 창이 갈리는가.

    python eval/combine.py [쓸 특징 ...]        (없으면 USE 전부)

합치는 방법은 로지스틱 회귀 하나다: 점수 = 절편 + Σ 무게 × (특징 - 평균) ÷ 표준편차.  무게 표를 그대로 찍는다.
녹화마다:
    선        나머지 녹화의 숨 없는 창(멈춤·빈방) 가운데 1%만 넘는 점수(창에서 가장 높은 후보 기준)
    숨 넘음   이 녹화에서 참값 호흡수 자리의 후보가 그 선을 넘는 비율
    거짓 창   이 녹화의 숨 없는 창 중 어느 후보든 선을 넘는 창의 비율
'이어 봄'은 같은 호흡수(±1.5회/분)의 후보 점수를 최근 HOLD번 갱신에 걸쳐 평균한 것이다. 그 자리에 후보가 없던 갱신은 FLOOR로 친다.
"""
import sys

import numpy as np

import common  # 저장소 경로를 먼저 건다
import features
import labels

USE = ["so", "c_end", "duty", "run_s", "cv", "amp_cv", "rise_sd", "coh", "h2", "sub"]
LOGS = {"so", "h2", "sub", "cv", "amp_cv"}  # 비율이라 로그로 본다
HOLD, FLOOR, NEAR = 6, -6.0, 1.5


def table(d, use):
    x = np.stack([d["cand"][:, features.CAND.index(f)] for f in use], axis=1)
    for j, f in enumerate(use):
        if f == "sub":
            x[x[:, j] == 0, j] = np.nan  # 3회/분 아래라 잴 수 없던 자리
        if f in LOGS:
            x[:, j] = np.log(np.clip(x[:, j], 1e-3, None))
    return x


def fit(x, y, l2=1.0):
    """로지스틱 회귀(뉴턴법). 빈 값은 평균으로 채운다. (평균, 표준편차, 무게, 절편)."""
    mu, sd = np.nanmean(x, axis=0), np.nanstd(x, axis=0) + 1e-9
    z = np.nan_to_num((x - mu) / sd)
    a = np.c_[z, np.ones(len(z))]
    w = np.zeros(a.shape[1])
    weight = np.where(y == 1, (y == 0).sum() / max((y == 1).sum(), 1), 1.0)  # 숨 후보가 적어서 무게를 맞춘다
    reg = l2 * np.eye(len(w))
    reg[-1, -1] = 0
    for _ in range(30):
        p = 1 / (1 + np.exp(-a @ w))
        g = a.T @ (weight * (p - y)) + reg @ w
        h = (a * (weight * p * (1 - p))[:, None]).T @ a + reg
        step = np.linalg.solve(h, g)
        w -= step
        if np.abs(step).max() < 1e-6:
            break
    return mu, sd, w[:-1], w[-1]


def apply(model, x):
    mu, sd, w, b = model
    return np.nan_to_num((x - mu) / sd) @ w + b


def held(d, s):
    """후보마다, 같은 호흡수 자리의 점수를 최근 HOLD번 갱신에 걸쳐 평균."""
    tick, rate = d["tick"].astype(int), d["cand"][:, 0]
    start = np.searchsorted(tick, np.arange(len(d["t"]) + 1))
    out = np.empty(len(s))
    for i in range(len(s)):
        k, tot = tick[i], 0.0
        for back in range(HOLD):
            j = k - back
            if j < 0 or d["t"][k] - d["t"][j] > 5.5 * back + 1:
                tot += FLOOR
                continue
            lo, hi = start[j], start[j + 1]
            m = np.abs(rate[lo:hi] - rate[i]) <= NEAR
            tot += s[lo:hi][m].max() if m.any() else FLOOR
        out[i] = tot / HOLD
    return out


def window_max(d, s, state_ok):
    """숨 없는 창마다 가장 높은 후보 점수."""
    tick = d["tick"].astype(int)
    best = np.full(len(d["t"]), -np.inf)
    np.maximum.at(best, tick, s)
    return best[state_ok & np.isfinite(best)]


def main():
    use = sys.argv[1:] or USE
    data = [labels.load(n) for n in labels.names()]
    xs = [table(d, use) for d in data]
    print("특징:", " ".join(use))
    print(f"{'녹화':32s}{'숨 n':>6s} | 한 창: {'숨 넘음':>7s}{'거짓 창':>8s} | 이어 봄: {'숨 넘음':>7s}{'거짓 창':>8s}{'(숨 없는 창)':>10s}")
    for i, d in enumerate(data):
        tx = np.concatenate([x[e["train"] >= 0] for k, (x, e) in enumerate(zip(xs, data)) if k != i])
        ty = np.concatenate([e["train"][e["train"] >= 0] for k, e in enumerate(data) if k != i])
        model = fit(tx, ty.astype(float))
        row = []
        for mode in ("one", "held"):
            score = {}
            for k, e in enumerate(data):
                s = apply(model, xs[k])
                score[k] = held(e, s) if mode == "held" else s
            quiet = lambda e: np.isin(e["state"], ("멈춤", "빈방"))
            others = np.concatenate([window_max(e, score[k], quiet(e)) for k, e in enumerate(data) if k != i])
            line = np.percentile(others, 99)
            pos = score[i][d["label"] == 1]
            mine = window_max(d, score[i], quiet(d))
            row.append((100 * (pos > line).mean() if len(pos) else np.nan, 100 * (mine > line).mean() if len(mine) else np.nan, len(mine)))
        n = int((d["label"] == 1).sum())
        print(f"{d['name'][4:8] + ' ' + d['name'][16:38]:32s}{n:6d} |        {row[0][0]:6.0f}%{row[0][1]:7.1f}% |          {row[1][0]:6.0f}%{row[1][1]:7.1f}%{row[1][2]:10d}")
    model = fit(np.concatenate([x[d["train"] >= 0] for x, d in zip(xs, data)]), np.concatenate([d["train"][d["train"] >= 0] for d in data]).astype(float))
    print("\n전부로 잡은 무게 (표준화한 특징 하나가 1 표준편차 클 때 점수가 얼마나 오르는가)")
    for f, mu, sd, w in zip(use, *model[:3]):
        print(f"  {f:8s}{'(로그)' if f in LOGS else '':6s} 평균 {mu:7.3f} 표준편차 {sd:6.3f} 무게 {w:+.2f}")
    print(f"  절편 {model[3]:+.2f}")


if __name__ == "__main__":
    main()
