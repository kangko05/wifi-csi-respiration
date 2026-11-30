s=open('features.py').read()
a=s.index('def phase_signal'); b=s.index('def _zscore')
new='''def phase_signal(window, bins, config, span_s):
    """위상 파이프: 패킷마다의 공통 위상과 기울기를 빼고, 가장 센 칸에 대한 각 칸의 위상을 진폭과 같은 순서로 처리한 (T, 칸-1).

    보드의 위상은 패킷마다 통째로 돌고(주파수 어긋남) 칸 번호에 비례해 기운다(표본 시각 어긋남). 둘 다 사람과 무관하다.
    칸 번호에 대한 직선을 패킷마다 맞춰 빼면 남는 것은 경로가 바뀌어 생기는 칸 사이의 위상 차다.
    """
    h = window.csi[:, bins].astype(np.complex128)
    weight = np.abs(h).mean(axis=0)
    line = np.stack([np.ones(len(bins)), bins - bins.mean()], axis=1)
    coef = np.linalg.lstsq(line * weight[:, None], (np.unwrap(np.angle(h), axis=1) * weight).T, rcond=None)[0]
    h = h * np.exp(-1j * (line @ coef).T)
    ref = int(np.argmax(weight))
    ratio = np.delete(h * np.conj(h[:, [ref]]), ref, axis=1)
    still = ratio.mean(axis=0, keepdims=True)
    phi = np.angle(ratio * np.conj(still / (np.abs(still) + 1e-12)))  # 칸마다의 고정 위상을 빼서 ±π 접힘을 피한다
    c = config
    t_s = (window.t_us - window.t_us[0]) / 1e6
    _, x = pipeline.to_grid(t_s, phi, c.grid_hz, span_s)
    x, _ = pipeline.hampel(x, int(c.hampel_s * c.grid_hz) // 2 * 2 + 1, c.hampel_k)
    x, fs = pipeline.lowpass(x, c.grid_hz, c.lowpass_hz, c.lowpass_order, c.out_hz)
    return pipeline.detrend(x, fs, c.trend_hz)


'''
s=s[:a]+new+s[b:]
s=s.replace("    위상  이웃한 칸끼리의 위상 차. 패킷마다 달라지는 공통 위상과 기울기는 이웃 차와 그 평균을 빼는 것으로 없앤다","    위상  패킷마다의 공통 위상과 기울기를 뺀 뒤, 가장 센 칸에 대한 각 칸의 위상 (phase_signal)")
open('features.py','w').write(s)
s=open('eval/run_feat.py').read()
a=s.index('def main():'); b=s.index('if __name__')
new='''def save(name, pieces):
    rows = [g for _, got in sorted(pieces, key=lambda p: p[0]) for g in got]
    t = np.array([r[0] for r in rows])
    rows = [r for r, k in zip(rows, np.r_[True, np.diff(t) > 0]) if k]  # 조각 경계에서 겹친 갱신을 뺀다
    out = common.OUT / "feat" / f"{name}.npz"
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez(out, t=np.array([r[0] for r in rows]), skipped=np.array([r[1] for r in rows]),
             quality=np.array([r[2] for r in rows]).reshape(len(rows), -1),
             tick=np.concatenate([np.full(len(r[3]), i) for i, r in enumerate(rows)]),
             cand=np.concatenate([r[3] for r in rows]),
             cand_names=np.array(features.CAND), quality_names=np.array(features.QUALITY))
    print(name, "갱신", len(rows), "처리 안 함", int(sum(r[1] for r in rows)), "후보", int(sum(len(r[3]) for r in rows)), flush=True)


def main():
    plans = sorted((plan(name) for name in sys.argv[1:]), key=len)  # 짧은 녹화부터 끝낸다
    left = {p[0][0]: len(p) for p in plans}
    parts = {}
    with Pool(11) as pool:
        for name, start, got in pool.imap_unordered(piece, [j for p in plans for j in p]):
            parts.setdefault(name, []).append((start, got))
            if len(parts[name]) == left[name]:
                save(name, parts.pop(name))


'''
s=s[:a]+new+s[b:]
open('eval/run_feat.py','w').write(s)
