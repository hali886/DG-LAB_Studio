"""v0.2.4 专项测试：.pulse / zip 批量导入 / 分类 / 多设备 / 同步 / 开火 / 联动。"""

from __future__ import annotations

import asyncio
import io
import json
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import dglab_studio.core.automation as automation_mod
import dglab_studio.core.waveform as waveform_mod
from dglab_studio import __version__
from dglab_studio.about import about
from dglab_studio.app import app
from dglab_studio.config import store
from dglab_studio.core.controller import DeviceController
from dglab_studio.core.pulse import pulse_to_frames, split_bundle
from dglab_studio.core.safety import SafetyGuard
from dglab_studio.core.waveform import WaveLibrary, parse_waveform_text
from dglab_studio.events import EventBus
from dglab_studio.protocols import registry

PULSE_BREATH = ("Dungeonlab+pulse:35,1,8=0,20,0,1,1/"
                "0.00-1,20.00-0,40.00-0,60.00-0,80.00-0,100.00-1,100.00-1,100.00-1")
PULSE_TWO = ("preset-A:Dungeonlab+pulse:5,2,16=0,20,19,1,1/0.00-1,100.00-1"
             "+section+0,20,19,3,1/50.00-1,100.00-1")


def setup_module():
    tmp = Path(tempfile.mkdtemp(prefix="dglab_v024_"))
    waveform_mod.USER_DIR = tmp / "waves"
    waveform_mod.CATEGORY_PATH = tmp / "categories.json"
    automation_mod.STATE_PATH = tmp / "automation.json"


def test_pulse_official_sample():
    frames, meta = pulse_to_frames(PULSE_BREATH)
    assert frames and len(frames) <= 500
    assert meta["sections"] == 1 and meta["speed"] == 1
    assert all(len(f) == 16 and all(c in "0123456789ABCDEF" for c in f) for f in frames)
    # 休息滑块 35 -> 35 帧静音（强度字节为 0）
    assert any(f.endswith("00000000") for f in frames)


def test_pulse_multi_section_and_prefix():
    frames, meta = pulse_to_frames(PULSE_TWO)
    assert meta["sections"] == 2 and meta["speed"] == 2
    assert frames


def test_parse_waveform_text_detects_pulse():
    wf = parse_waveform_text(PULSE_BREATH, "呼吸.pulse")
    assert wf.source == "imported" and wf.category == "App 导入"
    assert ".pulse" in wf.tags and wf.frames


def test_legacy_bundle():
    points = json.dumps([[0, 0], [50, 1], [100, 1]])
    bundle = json.dumps([{"name": "集合波形", "points1": points}])
    items = split_bundle(bundle)
    assert len(items) == 1 and items[0][0] == "集合波形"
    assert items[0][1].startswith("Dungeonlab+pulse:")


def test_zip_batch_import_and_categories():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("轻柔/a.pulse", PULSE_BREATH)
        z.writestr("节奏/b.pulse", PULSE_TWO)
        z.writestr("readme.md", "ignore me")
    lib = WaveLibrary()
    result = lib.import_archive(buf.getvalue(), "波形包.zip")
    assert result["count"] == 2 and not result["errors"]
    assert "轻柔" in result["categories"] and "节奏" in result["categories"]
    items = lib.list("轻柔")
    assert len(items) >= 1
    assert "a" in [w["key"] for w in items]
    assert all(w["category"] == "轻柔" for w in items)
    keys = [w["key"] for w in lib.list()]
    assert "a" in keys and "b" in keys


def test_category_crud():
    lib = WaveLibrary()
    cats = lib.add_category("我的分类")
    assert "我的分类" in cats
    cats = lib.rename_category("我的分类", "新分类")
    assert "新分类" in cats and "我的分类" not in cats
    cats = lib.delete_category("新分类")
    assert "新分类" not in cats


def test_openapi_new_routes():
    paths = app.openapi()["paths"]
    for path in ("/api/devices", "/api/sync", "/api/fire", "/api/fire/press",
                 "/api/links", "/api/links/simulate", "/api/accessories",
                 "/api/about", "/api/waveforms/categories",
                 "/api/waveforms/import-archive"):
        assert path in paths, f"缺少路由 {path}"


def test_about_links():
    data = about()
    assert data["version"] == __version__
    assert "afdian.com/a/YuzuCatStudio" in data["sponsor"]
    assert "hali886-mc@qq.com" in data["email"]
    assert "space.bilibili.com" in [l["url"] for l in data["links"] if l["key"] == "bilibili"][0]
    assert "github.com/hali886/DG-LAB_Studio" in data["repo"]


def test_runtime_features():
    async def run():
        bus = EventBus()
        controller = DeviceController(bus, store, SafetyGuard(store), registry)
        await controller.start_automation()
        try:
            # 多设备：连续连接两个设备都保持在线
            await controller.connect("mock")
            await controller.connect("mock")
            assert len(controller.list_devices()) == 2
            assert controller.status()["device_count"] == 2
            first = next(iter(controller.sessions))
            controller.set_active(first)
            assert controller.status()["active_id"] == first

            # AB 强度同步
            controller.automation.set_sync({"strength": True, "strength_mode": "same"})
            await controller.set_strength("A", 25)
            t = controller.transport
            assert t.status.a.strength == 25 and t.status.b.strength == 25
            controller.automation.set_sync({"strength": False})

            # 一键开火：按下覆盖、松开恢复
            await controller.set_strength("A", 10)
            controller.automation.set_fire({"target": "strength", "value": 40,
                                            "channel": "A", "max_hold": 5})
            pressed = await controller.automation.fire_press()
            assert pressed["ok"] and t.status.a.strength == 40
            released = await controller.automation.fire_release()
            assert released["restored"] and t.status.a.strength == 10

            # 设备联动：模拟爪印按下 -> 默认规则触发开火
            await controller.automation.simulate(
                "sensor.event", {"device": "ble_pawprints", "event": "telemetry",
                                 "pressed": True})
            await asyncio.sleep(0.05)
            assert controller.automation.holding is True
            await controller.automation.fire_release()

            # 单独断开
            await controller.disconnect(list(controller.sessions)[0])
            assert len(controller.list_devices()) == 1
        finally:
            await controller.stop_automation()
            await controller.disconnect()

    asyncio.run(run())
