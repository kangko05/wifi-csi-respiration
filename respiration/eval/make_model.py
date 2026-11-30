"""무게표와 선을 labels.FIT 녹화 전부로 잡아 저장한다(링크마다 하나).

    python eval/make_model.py [r1n2 r2n2 ...]     →  model.<스트림>.json

채점(run_judge2.py)은 녹화 하나를 빼고 잡은 무게로 그 녹화를 본다. 여기서 만드는 것은 빼지 않고 전부로 잡은 것이라,
이 파일로 FIT 녹화를 다시 채점한 수치는 성적이 아니다. 새 녹화에 쓸 때만 쓴다.
"""
import dataclasses
import json
import sys

import numpy as np

import common
import combine
import judge2
import labels
import run_judge2


def main():
    for stream in sys.argv[1:] or ["r1n2", "r2n2"]:
        data = [labels.load(n) for n in labels.names(stream) if n.split(".")[0] in labels.FIT]
        xs = [combine.table(d, combine.USE) for d in data]
        model = run_judge2.model_without(data, xs, -1)
        routes = []
        for hold in run_judge2.HOLDS:
            best = []
            for e in data:
                if e["name"].split(".")[0] in run_judge2.NO_LINE:
                    continue
                quiet = np.isin(e["state"], ("멈춤", "빈방"))
                probe = judge2.Config(routes=((hold, 0.0),))
                best += [t.score for t, q in zip(run_judge2.run(e, model, probe, probe_only=True), quiet) if q and np.isfinite(t.score)]
            routes.append([hold, round(float(np.percentile(best, run_judge2.PCT)), 3)])
        model.routes, model.made_from = routes, [d["name"] for d in data]
        path = common.REPO / f"model.{stream}.json"
        path.write_text(json.dumps(dataclasses.asdict(model), ensure_ascii=False, indent=1), encoding="utf-8")
        print(path.name, "녹화", len(data), "선", routes)
        for u, w, m, s in zip(model.use, model.weight, model.mean, model.sd):
            print(f"   {u:8s} 무게 {w:+.2f}   (평균 {m:.3g}, 표준편차 {s:.3g}{', 로그' if u in model.logs else ''})")


if __name__ == "__main__":
    main()
