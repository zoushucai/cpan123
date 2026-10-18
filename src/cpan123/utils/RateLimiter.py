"""提供秒传接口使用的线程安全滑动窗口限流器。"""

import time
from collections import deque
from threading import Lock


class RateLimiter:
    """在同一实例内记录最近一秒的调用，支持动态调整 QPS。"""

    def __init__(self) -> None:
        """初始化调用历史和用于保护历史记录的锁。"""
        self._timestamps: deque[float] = deque()
        self._lock = Lock()

    def wait(self, qps: int) -> None:
        """等待调用额度，并记录本次调用的开始时间。

        调整 QPS 时保留最近一秒的历史，避免降低限额后立即释放新额度。
        等待期间释放锁，唤醒后重新检查窗口，供多个线程共用一个实例。

        Args:
            qps: 每秒最多允许的调用次数，只接受整数 5 或 10。

        Raises:
            ValueError: QPS 不是整数 5 或 10，或传入了布尔值。
        """
        if isinstance(qps, bool) or not isinstance(qps, int) or qps not in (5, 10):
            raise ValueError("qps 必须是整数 5 或 10")

        while True:
            with self._lock:
                now = time.monotonic()
                while self._timestamps and self._timestamps[0] + 1.0 <= now:
                    self._timestamps.popleft()

                if len(self._timestamps) < qps:
                    self._timestamps.append(now)
                    return

                delay = self._timestamps[0] + 1.0 - now

            time.sleep(delay)
