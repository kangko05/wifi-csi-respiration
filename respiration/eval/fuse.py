"""링크마다 따로 낸 판정 기록을 하나로 합친다.

    python eval/fuse.py <합친 이름> <이름> <이름> [...]     →  OUT/<합친 이름>/<세션>.both.tsv

갱신 시각이 링크마다 조금 달라서, 첫 기록의 시각마다 다른 기록에서 가장 가까운(±5초) 갱신을 짝짓는다.
합치는 규칙은 judge2.Fuser에 있다. 호흡수와 이유는 그 상태를 낸 링크의 것을 쓴다.
"""
import collections
import sys

import numpy as np

import common
import judge2


def load(path):
    rows = [l.rstrip("\n").split("\t") for l in open(path, encoding="utf-8")][1:]
    return np.array([float(r[0]) for r in rows]), rows


def main():
    out, tags = sys.argv[1], sys.argv[2:]
    by = collections.defaultdict(list)
    for tag in tags:
        for p in sorted((common.OUT / tag).glob("*.tsv")):
            by[p.stem.rsplit(".", 1)[0]].append((p.stem.rsplit(".", 1)[1], *load(p)))
    (common.OUT / out).mkdir(parents=True, exist_ok=True)
    for session, links in by.items():
        _, t0, rows0 = links[0]
        fuser = judge2.Fuser()
        with open(common.OUT / out / f"{session}.both.tsv", "w", encoding="utf-8") as f:
            f.write("time_s\tstate\theld\trate_per_min\tscore\n")
            for i, t in enumerate(t0):
                got = {links[0][0]: rows0[i]}
                for name, tk, rows in links[1:]:
                    j = int(np.argmin(np.abs(tk - t))) if len(tk) else -1
                    if j >= 0 and abs(tk[j] - t) <= 5.0:
                        got[name] = rows[j]
                state, name = fuser.feed(t, {n: (r[1], r[2]) for n, r in got.items()})
                r = got[name]
                f.write(f"{t:.3f}\t{state}\t{name}: {r[2]}\t{r[3] if state == '호흡' else 'nan'}\t{r[4]}\n")


if __name__ == "__main__":
    main()
