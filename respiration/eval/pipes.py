"""처리 변형마다 '아는 호흡이 보이는가'를 녹화별로 잰다. 판정기를 돌리기 전에 처리부터 확인하는 도구다.

    python eval/pipes.py <세션 일부> [...]

30초마다 60초 창을 꺼내, 변형마다 스펙트럼을 만들고 두 값을 잰다.
    숨 창:      참값 호흡수(±1회/분) 자리의 솟음(그 칸 세기 ÷ 주변 칸 중앙값)
    숨 없는 창: 탐색 범위(3~40회/분) 전체에서 가장 큰 솟음
출력은 변형마다 '숨 창의 솟음이, 다른 녹화들의 숨 없는 창 99% 선을 넘은 비율'이다. 선을 그 녹화 자신으로 잡지 않는다.
"""
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

import common
import pipeline
import score

C = pipeline.PipelineConfig()


def front(window, state, normalize):
    """진폭 → 격자 → Hampel → 저역 → 흐름 제거. normalize면 패킷마다 칸 평균 진폭으로 나눈다(전 칸에 같이 실리는 흔들림 제거)."""
    bins = np.setdiff1d(np.arange(window.csi.shape[1]), state.dead_bins)
    amp = np.abs(window.csi[:, bins]).astype(np.float64)
    if normalize:
        amp = amp / amp.mean(axis=1, keepdims=True)
    else:
        amp, _ = pipeline.gain_correct(amp, window.agc, window.fft_gain)
    t_s = (window.t_us - window.t_us[0]) / 1e6
    _, x = pipeline.to_grid(t_s, amp, C.grid_hz, state.span_s)
    x, _ = pipeline.hampel(x, int(C.hampel_s * C.grid_hz) // 2 * 2 + 1, C.hampel_k)
    x, fs = pipeline.lowpass(x, C.grid_hz, C.lowpass_hz, C.lowpass_order, C.out_hz)
    return pipeline.detrend(x, fs, C.trend_hz), fs


def so_of(power):
    return pipeline.stand_out(power, C.floor_bins, C.floor_skip)


def variants(window, state):
    """{이름: (주파수, 솟음)}"""
    out = {}
    for tag, norm in (("", False), ("n", True)):
        x, fs = front(window, state, norm)
        sd = x.std(axis=0)
        z = np.divide(x - x.mean(axis=0), sd, out=np.zeros_like(x), where=sd > 0)
        spec = np.abs(np.fft.rfft(z * np.hanning(len(z))[:, None], axis=0)) ** 2  # (주파수, 칸)
        freq = np.fft.rfftfreq(len(z), 1.0 / fs)
        out["평균" + tag] = freq, so_of(spec.mean(axis=1))
        per = np.stack([so_of(spec[:, b]) for b in range(spec.shape[1])], axis=1)  # 칸마다 솟음
        out["칸상위5" + tag] = freq, np.sort(per, axis=1)[:, -5:].mean(axis=1)
        out["칸중앙" + tag] = freq, np.median(per, axis=1)
        for n in (3, 8):
            comp, _ = pipeline.pca(x, n)
            cs = np.abs(np.fft.rfft(comp * np.hanning(len(comp))[:, None], axis=0)) ** 2
            out[f"성분{n}최대" + tag] = freq, np.max([so_of(cs[:, k]) for k in range(cs.shape[1])], axis=0)
    return out


class Probe:
    def __init__(self):
        self.rows = []

    def feed(self, window, result, time_s):
        if result.skipped:
            return None
        self.rows.append((time_s, variants(window, result.state)))
        return None


def one(name):
    p = Probe()
    common.replay(common.RAW / name, p, update_s=30.0, count_seq=name.endswith("r2n2"))
    truth = score.load_truth()[name.rsplit(".", 1)[0]]
    got = {}
    for t, v in p.rows:
        seg = [s for s in truth if s[0] <= t - 60 and t <= s[1]]
        if not seg:
            continue
        state, rpm = seg[0][2], seg[0][3]
        for k, (freq, so) in v.items():
            band = (freq >= 1 / C.period_s[1]) & (freq <= 1 / C.period_s[0]) & np.isfinite(so)
            if state == "숨" and rpm and np.isfinite(float(rpm)):
                near = band & (np.abs(freq * 60 - float(rpm)) <= 1.0)
                if near.any():
                    got.setdefault(k, {"숨": [], "없음": []})["숨"].append(so[near].max())
            elif state in ("멈춤", "빈방"):
                got.setdefault(k, {"숨": [], "없음": []})["없음"].append(so[band].max())
    return name, got


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("stream=")]
    streams = [a[7:] for a in sys.argv[1:] if a.startswith("stream=")] or ["r1n2"]
    names = sorted(p.name for p in common.RAW.iterdir() if (p / "done").exists() and any(a in p.name for a in args) and p.name.rsplit(".", 1)[1] in streams)
    with ProcessPoolExecutor(min(8, len(names))) as ex:
        res = dict(ex.map(one, names))
    np.save(common.OUT / f"pipes-{'-'.join(streams)}.npy", res, allow_pickle=True)
    report(res)


def report(res):
    keys = sorted({k for g in res.values() for k in g})
    print(f"{'녹화':26s}" + "".join(f"{k:>11s}" for k in keys) + "   (숨 창 가운데, 다른 녹화의 숨 없는 창 99% 선을 넘은 %, n=숨 창 수)")
    for name, g in res.items():
        line = f"{name[4:8] + ' ' + name[16:34]:26s}"
        n = 0
        for k in keys:
            neg = np.concatenate([np.asarray(o[k]["없음"]) for m, o in res.items() if m != name and k in o] or [np.empty(0)])
            pos = np.asarray(g.get(k, {}).get("숨", []))
            n = len(pos)
            line += f"{100 * (pos > np.percentile(neg, 99)).mean():10.0f}%" if len(pos) and len(neg) else f"{'-':>11s}"
        print(line + f"   n={n}")
    print("숨 없는 창 99% 선:", "  ".join(f"{k} {np.percentile(np.concatenate([np.asarray(o[k]['없음']) for o in res.values() if k in o]), 99):.1f}" for k in keys))


if __name__ == "__main__":
    main()
