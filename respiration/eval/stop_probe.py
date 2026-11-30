"""멈춤의 증거가 되는 값이 날마다 갈리는지 잰다.

    python eval/stop_probe.py <세션 일부> [...]

참값 호흡수 f를 아는 자리에서만 잰다(멈춤 구간은 바로 앞 숨 구간의 호흡수).
파형은 판정 특징과 같은 방식(f에서 칸마다 위상을 맞춘 합)으로 만들고 f 주변 대역만 남긴다.
    끝N   = 창 끝 N초의 흔들림(rms) ÷ 그 앞 구간의 rms          (같은 창 안의 비율. 1이면 그대로, 0이면 사라짐)
    tail  = 창 끝 구간의 자기 겹침 ÷ 앞 구간들의 최대 자기 겹침   (features.periodicity)
'이어짐'은 창 전체가 숨 구간 안인 갱신, '멈춘 뒤 a~b초'는 멈춤이 시작되고 그만큼 지난 갱신이다.
"""
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

import common
import features
import pipeline
import score

C = pipeline.PipelineConfig()
ENDS = (10, 15, 20)
AFTER = ((10, 20), (20, 30), (30, 45))


class Probe:
    def __init__(self, truth):
        self.truth, self.rows = truth, []

    def context(self, t):
        for k, (a, b, state, rpm, *_) in enumerate(self.truth):
            if state == "숨" and rpm and a <= t - 60 and t <= b:
                return "이어짐", rpm
            if state.startswith("멈춤") and a <= t < b and k and self.truth[k - 1][2] == "숨" and self.truth[k - 1][3] and abs(self.truth[k - 1][1] - a) < 5:
                for lo, hi in AFTER:
                    if lo <= t - a < hi and self.truth[k - 1][1] - self.truth[k - 1][0] >= 60:
                        return f"멈춘 뒤 {lo}~{hi}초", self.truth[k - 1][3]
        return None, None

    def feed(self, window, result, time_s):
        what, rpm = self.context(time_s)
        if what is None or result.skipped:
            return
        x, fs = result.filtered, 10.0
        period = 60.0 / rpm
        amp = features.Spectrum(x, fs, C)
        i = amp.index(1.0 / period)
        axis = 0.5 * np.angle((amp.F[i] ** 2).sum())
        w = (amp.F[i] * np.exp(-1j * axis)).real
        wave = pipeline.band_limit(amp.z @ (w / (np.linalg.norm(w) + 1e-12)), fs, period, band=(0.7, 1.4))
        ends = [np.sqrt((wave[-int(n * fs):] ** 2).mean() / (wave[: -int(n * fs)] ** 2).mean()) for n in ENDS]
        c_end, c_max, _, _ = features.periodicity(pipeline.band_limit(x, fs, period), fs, period)
        self.rows.append((what, *ends, c_end / c_max if c_max and c_max > 0 else np.nan, c_max))


def one(name):
    p = Probe(score.load_truth()[name.rsplit(".", 1)[0]])
    common.replay(common.RAW / name, p)
    return name, p.rows


def main():
    names = sorted(p.name for p in common.RAW.iterdir() if p.name.endswith("r1n2") and any(a in p.name for a in sys.argv[1:]))
    with ProcessPoolExecutor(len(names)) as ex:
        res = dict(ex.map(one, names))
    np.save(common.OUT / "stop_probe.npy", res, allow_pickle=True)
    cols = [f"끝{n}" for n in ENDS] + ["tail", "c_max"]
    for name, rows in res.items():
        print(name[4:8], name[16:30])
        for what in ["이어짐"] + [f"멈춘 뒤 {a}~{b}초" for a, b in AFTER]:
            v = np.array([r[1:] for r in rows if r[0] == what], dtype=float)
            if len(v):
                print(f"   {what:14s} n={len(v):4d}  " + "  ".join(f"{c} {np.nanpercentile(v[:, j], 10):.2f}/{np.nanmedian(v[:, j]):.2f}/{np.nanpercentile(v[:, j], 90):.2f}" for j, c in enumerate(cols)))


if __name__ == "__main__":
    main()
