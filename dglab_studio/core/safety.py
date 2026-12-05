"""安全护栏：所有控制来源（手动 / AI / 插件 / 程序）都必须经过这里。

参考 DG-MCP 的安全建议：低强度起步、软上限、随时可急停。
"""

from __future__ import annotations

import re
import time
from typing import Any

HEX_FRAME = re.compile(r"^[0-9A-Fa-f]{16}$")


class SafetyError(RuntimeError):
    pass


class SafetyGuard:
    def __init__(self, config: Any) -> None:
        self.config = config
        self._estop = False
        self._session_start: float | None = None
        self._last_change: dict[str, float] = {"A": 0.0, "B": 0.0}
        self._rate_limit_ms = 40

    @property
    def estop(self) -> bool:
        return self._estop

    @property
    def session_seconds(self) -> int:
        return int(time.time() - self._session_start) if self._session_start else 0

    def begin_session(self) -> None:
        self._session_start = time.time()

    def _limit_for(self, channel: str) -> int:
        s = self.config.data.safety
        return s.max_strength_a if channel == "A" else s.max_strength_b

    def check_strength(self, channel: str, value: int, status: Any = None) -> int:
        """夹紧到安全上限；急停时只允许归零。"""
        ch = channel.upper()
        value = int(value)
        limit = self._limit_for(ch)
        if self._estop and value != 0:
            raise SafetyError("急停已触发，请先解除急停")
        if self._session_expired():
            raise SafetyError("已达到会话时长上限，请重新开始会话")
        return max(0, min(limit, value))

    def check_delta(self, channel: str, delta: int, status: Any = None) -> int:
        ch = channel.upper()
        s = self.config.data.safety
        delta = max(-s.max_step, min(s.max_step, int(delta)))
        if self._estop and delta > 0:
            raise SafetyError("急停已触发，请先解除急停")
        current = 0
        if status is not None:
            current = (status.a if ch == "A" else status.b).strength
        target = current + delta
        limit = self._limit_for(ch)
        # 不允许越过上限，也不允许低于 0
        return max(-current, min(limit - current, delta))

    def check_frames(self, frames: list[str]) -> None:
        if not isinstance(frames, list) or not frames:
            raise SafetyError("波形数据不能为空")
        if len(frames) > 500:
            raise SafetyError("波形帧数超过 500（官方 App 队列上限 50 秒）")
        for frame in frames:
            if not isinstance(frame, str) or not HEX_FRAME.match(frame.strip()):
                raise SafetyError(f"非法波形帧: {frame!r}（需 8 字节 HEX，共 16 位）")

    def ai_check(self, channel: str, value: int) -> int:
        """AI 拥有独立且更保守的上限。"""
        limit = min(self._limit_for(channel.upper()),
                    self.config.data.ai.max_strength)
        return max(0, min(limit, int(value)))

    def allow_write(self, channel: str) -> bool:
        now = time.time() * 1000
        last = self._last_change.get(channel.upper(), 0)
        if now - last < self._rate_limit_ms:
            return False
        self._last_change[channel.upper()] = now
        return True

    def _session_expired(self) -> bool:
        minutes = self.config.data.safety.max_session_minutes
        return bool(minutes and self._session_start
                    and time.time() - self._session_start > minutes * 60)

    def engage_estop(self) -> None:
        self._estop = True

    def release_estop(self) -> None:
        self._estop = False
        self._session_start = None

    def as_dict(self) -> dict[str, Any]:
        s = self.config.data.safety
        return {"estop": self._estop, "session_seconds": self.session_seconds,
                "max_strength_a": s.max_strength_a,
                "max_strength_b": s.max_strength_b,
                "max_step": s.max_step,
                "max_session_minutes": s.max_session_minutes}
