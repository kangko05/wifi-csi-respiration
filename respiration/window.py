import dataclasses

import numpy as np

WRAP_US = 1 << 32  # board_time_us는 u32라 약 71분마다 돈다


@dataclasses.dataclass
class WindowState:
    """창에 든 데이터의 상태. 전부 측정값이고 판정은 없다. 위치(초)는 창의 첫 패킷 기준."""

    # 수집 상태
    full: bool
    n: int  # 패킷 수
    span_s: float  # 첫 패킷부터 끝 패킷까지
    rate: float  # 초당 패킷
    interval_ms: tuple  # 패킷 간격 (중앙값, 99%, 최댓값)
    gaps: list  # 가장 긴 간격 5개 [(위치 초, 길이 초)], 긴 순서
    seq_missing: int  # 빠진 순번 수
    seq_back: int  # 순번이 줄어든 횟수
    seq_same: int  # 순번이 앞 패킷과 같은 횟수
    time_back: int  # 보드 시각이 안 늘어난 횟수
    gain_kinds: dict  # {(agc, fft_gain): 패킷 수}
    gain_changes: list  # [(위치 초, 앞 (agc, fft_gain), 뒤 (agc, fft_gain))]
    dead_bins: np.ndarray  # 창 내내 0인 칸 번호
    saturated: np.ndarray  # (칸,) 실수부나 허수부가 int8 끝(-128, 127)에 닿은 패킷 수

    # 잡음: 진폭 |csi|를 block_s초 블록으로 나눈 (블록, 칸). 죽은 칸과 빈 블록은 NaN
    block_s: float
    block_t: np.ndarray  # (블록,) 블록 시작 위치(초)
    block_n: np.ndarray  # (블록,) 블록의 패킷 수
    level: np.ndarray  # 블록 안 진폭의 중앙값
    spread: np.ndarray  # 블록 안 진폭의 MAD
    peak: np.ndarray  # 블록 안에서 중앙값에서 가장 멀리 벗어난 거리

    @property
    def problems(self):
        """이 창을 쓰면 안 되는 이유들. 문턱 없이 가릴 수 있는 것만 본다. 비어 있으면 통과."""
        out = []
        if self.n == 0:
            out.append("창이 비어 있음")
        elif not self.full:
            out.append(f"창이 다 안 참({self.span_s:.1f} s)")
        if self.time_back:
            out.append(f"보드 시각이 뒤로 감 {self.time_back}번")
        if self.seq_back:
            out.append(f"순번이 뒤로 감 {self.seq_back}번")
        if self.n > 1 and self.seq_same == self.n - 1:
            out.append("순번이 안 들어옴(창 내내 같은 값)")
        elif self.seq_same:
            out.append(f"순번이 앞 패킷과 같음 {self.seq_same}번")
        return out

    @property
    def ok(self):
        return not self.problems


class Window:
    def __init__(self, length_s=60, n_bins=57):
        self.length_us = int(length_s * 1e6)
        self.n_bins = n_bins
        self._reset(None)

    def _reset(self, boot_id):
        self.boot_id = boot_id
        self._last_raw = None
        self._offset_us = 0
        self._first_us = None
        self.csi = np.empty((0, self.n_bins), dtype=np.complex64)
        self.t_us = np.empty(0, dtype=np.int64)
        self.rssi = np.empty(0, dtype=np.int8)
        self.agc = np.empty(0, dtype=np.uint8)
        self.fft_gain = np.empty(0, dtype=np.int8)
        self.packet_seq = np.empty(0, dtype=np.uint32)

    def push(self, csi, board_time_us, boot_id, rssi, agc, fft_gain, packet_seq):
        if len(board_time_us) == 0:
            return

        if boot_id != self.boot_id:  # 재부팅하면 보드 시각이 처음부터 다시 시작
            self._reset(boot_id)

        t_us = self._unwrap(np.asarray(board_time_us, dtype=np.int64))

        if self._first_us is None:
            self._first_us = int(t_us[0])

        self.csi = np.concatenate([self.csi, csi])
        self.t_us = np.concatenate([self.t_us, t_us])
        self.rssi = np.concatenate([self.rssi, rssi])
        self.agc = np.concatenate([self.agc, agc])
        self.fft_gain = np.concatenate([self.fft_gain, fft_gain])
        self.packet_seq = np.concatenate([self.packet_seq, packet_seq])

        keep = self.t_us >= self.t_us[-1] - self.length_us
        self.csi = self.csi[keep]
        self.t_us = self.t_us[keep]
        self.rssi = self.rssi[keep]
        self.agc = self.agc[keep]
        self.fft_gain = self.fft_gain[keep]
        self.packet_seq = self.packet_seq[keep]

    @property
    def n(self):
        """지금 창에 든 패킷 수."""
        return len(self.t_us)

    @property
    def full(self):
        return (
            self._first_us is not None
            and self.t_us[-1] - self._first_us >= self.length_us
        )

    def check(self, block_s=1.0):
        """창 상태를 잰다(WindowState). 걸러내거나 보간하지 않고 든 값 그대로 본다."""
        n, n_bins = len(self.t_us), self.csi.shape[1]
        rel_s = (self.t_us - self.t_us[0]) / 1e6 if n else np.empty(0)
        span_s = float(rel_s[-1]) if n else 0.0

        dt_s = np.diff(rel_s)
        longest = np.argsort(-dt_s, kind="stable")[:5]
        d_seq = np.diff(self.packet_seq.astype(np.int64))

        gain = np.stack([self.agc.astype(np.int64), self.fft_gain.astype(np.int64)], axis=1)
        pairs, counts = np.unique(gain, axis=0, return_counts=True)
        changed = np.flatnonzero((np.diff(gain, axis=0) != 0).any(axis=1)) + 1

        amp = np.abs(self.csi)
        dead = (amp == 0).all(axis=0) if n else np.zeros(n_bins, dtype=bool)
        at_end = np.isin(self.csi.real, (-128, 127)) | np.isin(self.csi.imag, (-128, 127))

        block = np.floor(rel_s / block_s).astype(np.int64)
        n_blocks = int(block[-1]) + 1 if n else 0
        level, spread, peak = (np.full((n_blocks, n_bins), np.nan, dtype=np.float32) for _ in range(3))
        block_n = np.bincount(block, minlength=n_blocks)
        order = np.argsort(block, kind="stable")
        for k in np.split(order, np.cumsum(block_n)[:-1]):
            if len(k) == 0:
                continue
            a = amp[k]
            med = np.median(a, axis=0)
            off = np.abs(a - med)
            level[block[k[0]]], spread[block[k[0]]], peak[block[k[0]]] = med, np.median(off, axis=0), off.max(axis=0)
        for m in (level, spread, peak):
            m[:, dead] = np.nan

        return WindowState(
            full=bool(self.full),
            n=n,
            span_s=span_s,
            rate=n / span_s if span_s > 0 else 0.0,
            interval_ms=tuple(float(v) * 1e3 for v in (np.median(dt_s), np.percentile(dt_s, 99), dt_s.max())) if n > 1 else (),
            gaps=[(float(rel_s[i]), float(dt_s[i])) for i in longest],
            seq_missing=int((d_seq[d_seq > 1] - 1).sum()),
            seq_back=int((d_seq < 0).sum()),
            seq_same=int((d_seq == 0).sum()),
            time_back=int((dt_s <= 0).sum()),
            gain_kinds={tuple(p): c for p, c in zip(pairs.tolist(), counts.tolist())},
            gain_changes=[(float(rel_s[i]), tuple(gain[i - 1].tolist()), tuple(gain[i].tolist())) for i in changed],
            dead_bins=np.flatnonzero(dead),
            saturated=at_end.sum(axis=0),
            block_s=block_s,
            block_t=np.arange(n_blocks) * block_s,
            block_n=block_n,
            level=level,
            spread=spread,
            peak=peak,
        )

    def __repr__(self):
        if len(self.t_us) == 0:
            return f"Window {self.length_us / 1e6:g} s: 비어 있음"
        s = self.check()
        top = ", ".join(f"({a}, {f})×{c}" for (a, f), c in sorted(s.gain_kinds.items(), key=lambda p: -p[1])[:3])
        gaps = ", ".join(f"{t:.2f} s에서 {d * 1e3:.0f} ms" for t, d in s.gaps[:3])
        return "\n".join([
            f"Window {self.length_us / 1e6:g} s, boot {self.boot_id}, full {s.full}: "
            f"패킷 {s.n}, {s.span_s:.2f} s ({s.n / max(s.span_s, 1e-9):.1f} /s), 칸 {self.csi.shape[1] - len(s.dead_bins)}/{self.csi.shape[1]}",
            f"  빠진 순번 {s.seq_missing}, 순번 뒤로 감 {s.seq_back}, 순번 같음 {s.seq_same}, 시각 뒤로 감 {s.time_back}",
            "  간격 " + (f"중앙값 {s.interval_ms[0]:.1f} ms, 99% {s.interval_ms[1]:.1f} ms, 가장 긴 것: {gaps}" if s.interval_ms else "없음"),
            f"  이득 (agc, fft_gain) {len(s.gain_kinds)}가지, 바뀐 횟수 {len(s.gain_changes)}: {top}",
            f"  끝에 닿은 값 {int(s.saturated.sum())}개(칸 {int((s.saturated > 0).sum())}개)",
            f"  rssi 중앙값 {np.median(self.rssi):.0f}, 범위 {self.rssi.min()}~{self.rssi.max()}",
            "  상태: " + ("통과" if s.ok else ", ".join(s.problems)),
        ])

    def _unwrap(self, raw):
        prev = np.concatenate(
            [[raw[0] if self._last_raw is None else self._last_raw], raw]
        )
        wraps = np.cumsum(np.diff(prev) < -(WRAP_US // 2))
        t = raw + self._offset_us + wraps * WRAP_US
        self._offset_us += int(wraps[-1]) * WRAP_US
        self._last_raw = int(raw[-1])

        return t
