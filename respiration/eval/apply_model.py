"""저장한 무게표(model.<스트림>.json)를 맞추는 데 쓰지 않은 녹화에 그대로 돌린다.

    python eval/apply_model.py <이름> <무게표 스트림> <세션.스트림 일부> [...]     →  OUT/<이름>/<세션.스트림>.tsv

무게와 선을 그 녹화로 다시 잡지 않는다. labels.FIT에 든 녹화에는 쓰지 않는다(그 녹화로 잡은 무게라서 성적이 아니다).
"""
import sys

import common
import judge2
import labels
import run_judge2


def main():
    tag, stream = sys.argv[1], sys.argv[2]
    model = judge2.Model.load(stream)
    (common.OUT / tag).mkdir(parents=True, exist_ok=True)
    for p in sorted((common.OUT / "feat").glob("*.npz")):
        if not any(a in p.stem for a in sys.argv[3:]):
            continue
        if p.stem.rsplit(".", 1)[0] in labels.FIT:
            sys.exit(f"{p.stem}: 무게를 잡는 데 쓴 녹화")
        d = labels.load(p.stem)
        ticks = run_judge2.run(d, model, model.config(switch=False))
        with open(common.OUT / tag / f"{p.stem}.tsv", "w", encoding="utf-8") as f:
            f.write("time_s\tstate\theld\trate_per_min\tscore\n")
            for t in ticks:
                f.write(f"{t.time_s:.3f}\t{t.state}\t{t.why}\t{t.rate_per_min:.3f}\t{t.score:.3f}\n")
        print(p.stem, len(ticks))


if __name__ == "__main__":
    main()
