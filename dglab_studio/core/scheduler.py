"""程序化控制模式（参考社区软件的常见玩法）。

模式：
  ramp        线性渐变
  breathe     正弦呼吸
  random      随机强度
  pulse_train 按节奏播放波形
  plateau     维持平台强度并周期性微调
所有输出仍经过 SafetyGuard，且可被急停立即中断。
"""

from __future__ import annotations

import asyncio
import math
import random
import time
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from .controller import DeviceController

MODES = {
    "ramp": "线性渐变", "breathe": "正弦呼吸", "random": "随机强度",
    "pulse_train": "节奏波形", "plateau": "平台维持",
}


class ProgramRunner:
    def __init__(self, controller: "DeviceController", bus: Any) -> None:
        self.controller = controller
        self.bus = bus
        self._task: asyncio.Task | None = None
        self.mode = ""
        self.params: dict[str, Any] = {}
        self.started_at = 0.0

    @property
    def running(self) -> bool:
        return bool(self._task and not self._task.done())

    def as_dict(self) -> dict[str, Any]:
        return {"running": self.running, "mode": self.mode,
                "label": MODES.get(self.mode, self.mode),
                "params": self.params,
                "elapsed": int(time.time() - self.started_at) if self.running else 0}

    async def start(self, mode: str, params: dict[str, Any] | None = None) -> None:
        if mode not in MODES:
            raise ValueError(f"未知程序模式: {mode}，可用: {', '.join(MODES)}")
        await self.stop()
        self.mode = mode
        self.params = {
            "interval": 1.0, "a_min": 5, "a_max": 40,
            "b_min": 5, "b_max": 40, "period": 20.0,
            "waveform": "breath", "channel": "A", "every": 5.0,
            **(params or {}),
        }
        self.started_at = time.time()
        self._task = asyncio.create_task(self._run())
        await self.bus.emit("program.started", {"mode": mode, "params": self.params},
                            source="program")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None
        if self.mode:
            await self.bus.emit("program.stopped", {"mode": self.mode}, source="program")
        self.mode = ""

    async def _run(self) -> None:
        p = self.params
        tick = 0
        try:
            while True:
                elapsed = time.time() - self.started_at
                if self.controller.safety.estop:
                    break
                await self._apply(p, elapsed, tick)
                tick += 1
                await asyncio.sleep(max(0.2, float(p["interval"])))
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            await self.bus.emit("program.error", {"error": str(exc)}, source="program")
        finally:
            self._task = None
            self.mode = ""

    async def _apply(self, p: dict[str, Any], elapsed: float, tick: int) -> None:
        a_min, a_max = int(p["a_min"]), int(p["a_max"])
        b_min, b_max = int(p["b_min"]), int(p["b_max"])
        period = max(2.0, float(p["period"]))
        phase = (elapsed % period) / period

        if self.mode == "ramp":
            a = round(a_min + (a_max - a_min) * phase)
            b = round(b_min + (b_max - b_min) * phase)
        elif self.mode == "breathe":
            wave = (math.sin(elapsed * 2 * math.pi / period) + 1) / 2
            a = round(a_min + (a_max - a_min) * wave)
            b = round(b_min + (b_max - b_min) * (1 - wave))
        elif self.mode == "random":
            a, b = random.randint(a_min, a_max), random.randint(b_min, b_max)
        elif self.mode == "plateau":
            jitter = random.randint(-3, 3)
            a, b = max(0, a_max + jitter), max(0, b_max + jitter)
        else:
            a, b = a_min, b_min

        if self.mode != "pulse_train":
            # 程序模式自行分别设置 A/B，跳过 AB 同步以免互相覆盖
            await self.controller.set_strength("A", a, sync=False)
            await self.controller.set_strength("B", b, sync=False)
        else:
            every = max(1.0, float(p["every"]))
            if tick == 0 or elapsed - getattr(self, "_last_pulse", -every) >= every:
                self._last_pulse = elapsed
                await self.controller.play_waveform(
                    str(p["waveform"]), str(p["channel"]), loop=False)
        await self.bus.emit("program.tick",
                            {"mode": self.mode, "a": a, "b": b, "tick": tick},
                            source="program")
