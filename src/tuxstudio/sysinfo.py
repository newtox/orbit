import os
import time


class CpuMeter:
    def __init__(self):
        self.count = os.cpu_count() or 1
        self.last = self._sample()

    def _sample(self):
        times = os.times()
        return time.monotonic(), times.user + times.system

    def percent(self):
        """TuxStudio's CPU usage since the last call, in percent of all cores."""
        now = self._sample()
        wall = now[0] - self.last[0]
        used = now[1] - self.last[1]
        self.last = now
        if wall <= 0:
            return 0.0
        return max(0.0, min(100.0, used / wall / self.count * 100))
