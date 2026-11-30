"""회의실 후보 특징을 같은 녹화·링크 안에서 하나씩 대조한다.

python eval/meeting_features.py CACHE_DIR [특징 ...]
참값 주기 ±1.5회/분 후보와, 같은 주기대에 있는 멈춤·빈방 후보를 나란히 본다.
표는 특징마다 유한한 값의 개수와 분포를 싣는다.
"""

import argparse
from pathlib import Path

import numpy as np

import meeting_model
from meeting_judge import COLUMNS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("features", nargs="*")
    args = parser.parse_args()
    names = args.features or COLUMNS[1:]
    if set(names) - set(COLUMNS[1:]):
        parser.error("알 수 없는 특징 이름")
    paths = sorted(args.cache.glob("*.npz"))
    if not paths:
        parser.error("후보 표가 없음")
    truth = meeting_model.score.load_truth()
    print("녹화.링크\t특징\t후보\t전체\t유효\t25%\t중앙\t75%")
    for path in paths:
        session = path.stem.rsplit(".", 1)[0]
        rec = meeting_model.load(path, truth[session])
        rate = rec.cands[:, 0]
        # 멈춤·빈방의 비교 후보도 이 녹화에서 실제로 사용한 인형 호흡수 주변으로 제한한다.
        rates = {rpm for _, _, state, rpm, *_ in truth[session] if state == "숨" and rpm}
        same_band = np.zeros(len(rate), dtype=bool)
        for rpm in rates:
            same_band |= np.abs(rate - rpm) <= 1.5
        quiet = rec.quiet[rec.tick] & same_band
        for name in names:
            values = rec.cands[:, COLUMNS.index(name)]
            for group, mask in (("참값주기", rec.label == 1), ("멈춤·빈방 같은 주기대", quiet)):
                finite = values[mask & np.isfinite(values)]
                q = np.percentile(finite, (25, 50, 75)) if len(finite) else np.full(3, np.nan)
                print(path.stem, name, group, int(mask.sum()), len(finite), *(f"{v:.4g}" for v in q), sep="\t")


if __name__ == "__main__":
    main()
