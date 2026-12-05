# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 单文件 EXE 打包配置。

用法（在仓库根目录执行）::

    pip install -r requirements.txt pyinstaller
    pyinstaller --clean --noconfirm --distpath dist --workpath build packaging/dglab_studio.spec

要点：
* uvicorn / anyio / websockets 大量使用 ``importlib.import_module`` 动态加载
  协议与事件循环实现，必须 collect_submodules，否则 EXE 启动即 ImportError；
* 内置插件由 ``spec_from_file_location`` 读取 **源码 .py**，PyInstaller 默认只打
  .pyc，因此 builtin/*.py 需作为数据文件原样复制到资源根同一相对路径；
* web/ 与 waveforms/ 是只读资源，userdata/ 与 plugins/ 由启动器在 exe 同目录
  创建，不随打包写入；
* 排除 bleak：EXE 默认使用 App WebSocket 中继 / 模拟后端，避免 Windows 上
  WinRT 依赖导致构建体积与失败率上升（需要 BLE 直连请用 Python 版装 bleak）。
"""

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# PyInstaller 执行 spec 时注入 SPECPATH；本地直接 import 本文件时回退到 cwd。
try:
    ROOT = Path(SPECPATH).resolve().parent  # packaging/ 的上一级 = 仓库根
except NameError:
    ROOT = Path(os.getcwd()).resolve()

NAME = "DG-LAB_Studio"
ICON = ROOT / "packaging" / "icon.ico"
icon_arg = str(ICON) if os.name == "nt" and ICON.is_file() else None

datas = [
    (str(ROOT / "dglab_studio" / "web"), "dglab_studio/web"),
    (str(ROOT / "dglab_studio" / "plugins" / "builtin"),
     "dglab_studio/plugins/builtin"),
    (str(ROOT / "waveforms"), "waveforms"),
    (str(ROOT / ".env.example"), "."),
    (str(ROOT / "README.md"), "."),
]
# requests 更新检查需要 CA 根证书
datas += collect_data_files("certifi")

hiddenimports = [
    "dglab_studio.app",
    "dglab_studio.desktop",
    "multipart",
    "python_multipart",
    "qrcode.image.pil",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL.ImageFont",
]
for package in ("uvicorn", "anyio", "websockets", "starlette", "fastapi",
                "pydantic", "qrcode", "requests", "dglab_studio"):
    hiddenimports += collect_submodules(package)

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "pandas", "pytest",
              "bleak", "IPython", "notebook", "PySide6", "PyQt5"],
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name=NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,               # 不做 UPX 压缩：降低杀软误报概率
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,            # 保留控制台窗口，关闭窗口即退出程序
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_arg,
)
