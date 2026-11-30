s=open('judge2.py').read()
a=s.index('4. 호흡 중:'); b=s.index('6. 무호흡은')
s=s[:a]+'''4. 호흡 중에는 잡은 호흡수 자리의 후보만 본다. 방금까지 또렷했는가(최근 clear_ticks번 안에 이어 본 점수가 enter 이상)에 따라 다르게 본다.
     또렷했음: 창 끝에서도 이어지면(tail ≥ tail_min) 호흡. lost_ticks번 연속 끊기면 무호흡.
               또렷하던 숨이 끝에서만 끊긴 것은 멈춘 것이다.
     흐림:     그 후보의 점수가 stay 이상이면 호흡을 유지한다. 그 아래로 lost_ticks번 내려가면 판정불가(약함).
               흐릴 때는 끝에서 끊긴 것처럼 보여도 멈춘 것인지 묻힌 것인지 가를 수 없다.
5. 움직이는 창(move ≥ move_max 또는 disturb ≥ disturb_max)에서 끊기면 판정불가(움직임).
'''+s[b:]
a=s.index('    lost_ticks: int = 2'); b=s.index('    move_max')
s=s[:a]+'''    lost_ticks: int = 2
    clear_ticks: int = 3  # 최근 이만큼 안에 enter를 넘었으면 "방금까지 또렷했음"
    stay: float = 0.0  # 흐릴 때, 잡은 후보의 점수가 이 이상이면 호흡 유지
'''+s[b:]
a=s.index('        self.c_max = []'); 
s=s.replace('        self.c_max = []  # 호흡 중 잡은 후보의 c_max 기록\n','        self.clear = 0  # enter를 넘은 뒤 지난 갱신 수\n')
a=s.index('        tracked = None'); b=s.index('    def _held')
s=s[:a]+'''        if self.rate is None or self.state in ("모름", "무호흡", "판정불가"):
            if held[best] >= c.enter:
                self.rate, self.clear, self.lost = float(rate[best]), 0, 0
                return self._enter(time_s, "호흡", "호흡 후보가 이어짐", held[best])
            if self.state in ("무호흡", "판정불가") and time_s - self.since >= c.apnea_timeout_s:
                self.rate = None
                return self._enter(time_s, "모름", f"{self.state}가 오래 이어짐", held[best])
            return self._out(time_s, self.state, "호흡 후보 없음", held[best])

        # 호흡 중: 잡은 호흡수 자리의 후보
        near = np.flatnonzero(np.abs(rate - self.rate) <= c.near_rpm)
        tracked = int(near[np.argmax(s[near])]) if len(near) else None
        if tracked is not None and held[tracked] >= c.enter:
            self.clear = 0
        else:
            self.clear += 1
        clear = self.clear < c.clear_ticks
        if tracked is None:
            alive = False
        elif clear:
            alive = cands[tracked, TAIL] >= c.tail_min
        else:
            alive = s[tracked] >= c.stay
        if not alive and held[best] >= c.enter and abs(rate[best] - self.rate) > c.near_rpm:
            tracked, alive, self.clear = best, True, 0  # 호흡수가 바뀌어 다른 자리에서 잡힘
        if alive:
            self.lost = 0
            self.rate = float(rate[tracked])
            return self._out(time_s, "호흡", "또렷함" if clear else "흐리지만 이어짐", held[best])
        self.lost += 1
        if self.lost < c.lost_ticks:
            return self._out(time_s, "호흡", "한 번 끊김", held[best])
        if moving:
            return self._enter(time_s, "판정불가", "움직임", held[best])
        if clear:
            return self._enter(time_s, "무호흡", "또렷하던 숨이 창 끝에서 끊김", held[best])
        return self._enter(time_s, "판정불가", "신호가 약해짐", held[best])

'''+s[b:]
s=s.replace('''        if state != self.state:
            self.state, self.since = state, time_s
            if state != "판정불가":
                self.lost = 0
''','''        if state != self.state:
            self.state, self.since = state, time_s
''')
s=s.replace("C_END, C_MAX, TAIL = (CAND.index(n) for n in (\"rate\", \"c_end\", \"c_max\", \"tail\"))","TAIL = (CAND.index(n) for n in (\"rate\", \"tail\"))").replace("RATE, TAIL = (CAND","RATE, TAIL = (CAND")
s=s.replace("    edge_min: float = 0.5  # 끊길 때 c_max가 호흡 중 평소 값의 이 비율 이상이면 \"끝에서만 끊김\"\n","")
open('judge2.py','w').write(s)
