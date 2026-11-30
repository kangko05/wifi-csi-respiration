"""기존 시스템(demo-ui)이 그날 실제로 남긴 판정 기록(ticks.jsonl)을 채점기가 읽는 표로 옮긴다.  →  OUT/demo-ui/

기존 기록은 신호 없음일 때 10초, 아닐 때 5초 간격이다. 갱신 수가 아니라 시간으로 견주려고 5초 격자로 옮긴다
(격자 시각 직전의 판정을 쓴다). BREATHING → 호흡, APNEA → 무호흡, 그 밖은 모름.
"""
import json
import sys
from pathlib import Path

import numpy as np

import common

REC = Path("/mnt/tank/wifi-csi/recordings")
NAMES = {"BREATHING": "호흡", "APNEA": "무호흡"}

for path in sorted(REC.glob("*/ticks.jsonl")) if len(sys.argv) == 1 else map(Path, sys.argv[1:]):
    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    if len(rows) < 10:
        continue
    t = np.array([r["time"] for r in rows])
    grid = np.arange(t[0], t[-1] + 5, 5.0)
    k = np.searchsorted(t, grid, side="right") - 1
    out = common.OUT / "demo-ui" / f"{path.parent.name}.r1n2.tsv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("time_s\tstate\theld\trate_per_min\n")
        for g, i in zip(grid, k):
            r = rows[i]
            f.write(f"{g:.3f}\t{NAMES.get(r['state'], '모름')}\t\t{r.get('peak_rpm') if r.get('peak_rpm') is not None else 'nan'}\n")
    print(path.parent.name, len(grid))
