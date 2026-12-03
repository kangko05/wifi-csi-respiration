"""무호흡 표시는 판정기의 무호흡이 wait_s초 이어진 뒤에 낸다. 그 전에는 직전 표시를 유지한다."""


class ApneaWait:
    def __init__(self, wait_s):
        self.wait_s = wait_s
        self.since = None
        self.shown = None

    def update(self, time_s, state):
        if state != "무호흡":
            self.since = None
        elif self.since is None:
            self.since = time_s
        waiting = self.since is not None and time_s - self.since < self.wait_s and self.shown is not None
        if not waiting:
            self.shown = state
        return self.shown
