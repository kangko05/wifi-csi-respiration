"""특징 하나씩: 숨 후보와 숨 아닌 후보가 갈리는가, 다른 녹화에서 잡은 선으로도 갈리는가.

    python eval/separate.py [특징 이름 ...]

특징마다, 녹화마다:
    숨 중앙값 / 숨 아님 중앙값
    선: 이 녹화를 뺀 나머지 녹화의 '숨 아님' 후보 99%가 넘지 못하는 값(방향은 전체 중앙값으로 정함)
    숨 넘음: 이 녹화의 숨 후보 중 그 선을 넘는 비율   ← 높아야 한다
    아님 넘음: 이 녹화의 숨 아닌 후보 중 그 선을 넘는 비율   ← 1% 근처여야 한다. 높으면 선이 이 녹화로 안 옮겨진다
"""
import sys

import numpy as np

import common  # 저장소 경로를 먼저 건다
import features
import labels


def main():
    data = [labels.load(n) for n in labels.names()]
    want = sys.argv[1:] or list(features.CAND[1:])
    for feat in want:
        j = features.CAND.index(feat)
        pos = [d["cand"][d["label"] == 1, j] for d in data]
        neg = [d["cand"][d["label"] == 0, j] for d in data]
        pos = [p[np.isfinite(p)] for p in pos]
        neg = [q[np.isfinite(q)] for q in neg]
        allp, alln = np.concatenate(pos), np.concatenate(neg)
        up = np.median(allp) >= np.median(alln)
        print(f"\n== {feat}  (숨이면 {'큼' if up else '작음'})  전체 숨 중앙 {np.median(allp):.3g}, 아님 중앙 {np.median(alln):.3g}")
        print(f"   {'녹화':34s}{'숨 n':>7s}{'숨 중앙':>9s}{'아님 중앙':>9s}{'선':>9s}{'숨 넘음':>8s}{'아님 넘음':>9s}")
        for i, d in enumerate(data):
            if len(pos[i]) < 20 and len(neg[i]) < 200:
                continue
            others = np.concatenate([q for k, q in enumerate(neg) if k != i])
            line = np.percentile(others, 99 if up else 1)
            over = (lambda v: (v > line).mean() if up else (v < line).mean())
            sp = f"{np.median(pos[i]):9.3g}{'':0s}" if len(pos[i]) else f"{'-':>9s}"
            print(f"   {d['name'][4:8] + ' ' + d['name'][16:40]:34s}{len(pos[i]):7d}{sp}{np.median(neg[i]) if len(neg[i]) else np.nan:9.3g}{line:9.3g}"
                  f"{100 * over(pos[i]) if len(pos[i]) else np.nan:7.0f}%{100 * over(neg[i]) if len(neg[i]) else np.nan:8.1f}%")


if __name__ == "__main__":
    main()
