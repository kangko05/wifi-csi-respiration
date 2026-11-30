"""judge2를 후보 표(OUT/feat)에 돌려 판정 기록을 쓴다. 녹화마다 그 녹화를 뺀 나머지로 무게를 잡는다.

    python eval/run_judge2.py <이름> [stream=r2n2] [설정=값 ...]     →  OUT/<이름>/<세션.스트림>.tsv

무게는 combine.fit(로지스틱 회귀)으로 잡는다. enter를 주지 않으면 나머지 녹화의 숨 없는 창 1%만 넘는 이어 본 점수로 잡는다.
"""
import sys

import numpy as np

import common
import combine
import judge2
import labels


# enter 선을 잡을 때 빼는 녹화: 숨 없는 구간에 23~24회/분, 15회/분 주기 신호가 계속 있는 10월 연구실 녹화.
# 이 신호가 무엇인지 모른다(예전 기록: "빈방에서도 98% 틱에서 23~24/분 선"). 무게를 잡을 때는 '숨 아님'으로 넣고, 채점도 한다.
NO_LINE = ("20261020_104818_lab-20261020", "20261021_100957_lab-20261021")


def model_without(data, xs, i):
    keep = [k for k in range(len(data)) if k != i and data[k]["name"].split(".")[0] in labels.FIT]
    x = np.concatenate([xs[k][data[k]["train"] >= 0] for k in keep])
    y = np.concatenate([data[k]["train"][data[k]["train"] >= 0] for k in keep]).astype(float)
    mu, sd, w, b = combine.fit(x, y)
    return judge2.Model(combine.USE, sorted(combine.LOGS & set(combine.USE)), mu.tolist(), sd.tolist(), w.tolist(), float(b))


HOLDS, PCT = (2, 6, 18), 99.5


def run(d, model, config, probe_only=False):
    """probe_only: 상태를 바꾸지 않고 갱신마다 가장 높은 평균 점수만 잰다(선을 잡을 때)."""
    j = judge2.Judge(model, config)
    if probe_only:
        j.probe = True
    start = np.searchsorted(d["tick"], np.arange(len(d["t"]) + 1))
    return [j.decide(d["quality"][k], d["cand"][start[k] : start[k + 1]], d["t"][k], bool(d["skipped"][k])) for k in range(len(d["t"]))]


def main():
    tag = sys.argv[1]
    global HOLDS
    args = dict(a.split("=") for a in sys.argv[2:])
    if "add" in args:  # 특징을 더 넣어 본다: add=ph_so,ph_coh
        for f in args.pop("add").split(","):
            combine.USE.append(f)
            if f.endswith("so"):
                combine.LOGS.add(f)
    stream = args.pop("stream", "r1n2")
    if "holds" in args:
        HOLDS = tuple(int(h) for h in args.pop("holds").split(","))
    over = {k: float(v) for k, v in args.items()}
    over = {k: int(v) if k in ("hold", "lost_ticks", "mid_lost_ticks") else bool(v) if k in ("switch", "entry_tail") else v for k, v in over.items()}
    data = [labels.load(n) for n in labels.names(stream)]
    xs = [combine.table(d, combine.USE) for d in data]
    (common.OUT / tag).mkdir(parents=True, exist_ok=True)
    for i, d in enumerate(data):
        model = model_without(data, xs, i)
        # 길마다 선: 나머지 녹화의 숨 없는 창에서, 그 길의 평균 점수(창에서 가장 높은 후보)가 PCT%만 넘지 못하는 값
        lines = []
        for hold in HOLDS:
            best = []
            for k, e in enumerate(data):
                if k == i or e["name"].split(".")[0] in NO_LINE or e["name"].split(".")[0] not in labels.FIT:
                    continue
                quiet = np.isin(e["state"], ("멈춤", "빈방"))
                probe = judge2.Config(**{**over, "routes": ((hold, 0.0),)})
                best += [t.score for t, q in zip(run(e, model, probe, probe_only=True), quiet) if q and np.isfinite(t.score)]
            lines.append(float(np.percentile(best, PCT)))
        cfg = judge2.Config(**{**over, "routes": tuple(zip(HOLDS, lines)), "enter": lines[HOLDS.index(6)] if 6 in HOLDS else lines[0]})
        ticks = run(d, model, cfg)
        with open(common.OUT / tag / f"{d['name']}.tsv", "w", encoding="utf-8") as f:
            f.write("time_s\tstate\theld\trate_per_min\tscore\n")
            for t in ticks:
                f.write(f"{t.time_s:.3f}\t{t.state}\t{t.why}\t{t.rate_per_min:.3f}\t{t.score:.3f}\n")
        print(f"{d['name']}  선 " + " ".join(f"{h * 5}초 {l:+.2f}" for h, l in cfg.routes), flush=True)


if __name__ == "__main__":
    main()
