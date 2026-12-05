"""作者与项目信息（关于 / 赞助页、Release 说明共用）。"""

from __future__ import annotations

from . import __version__

AUTHOR_NAME = "YuzuCatStudio"
AUTHOR_GITHUB = "hali886"
AUTHOR_EMAIL = "hali886-mc@qq.com"

REPO_URL = "https://github.com/hali886/DG-LAB_Studio"
GITHUB_PROFILE_URL = "https://github.com/hali886"
BILIBILI_URL = "https://space.bilibili.com/3546818719778864"
SPONSOR_URL = "https://afdian.com/a/YuzuCatStudio?utm_source=copylink&utm_medium=link"

LINKS = [
    {"key": "sponsor", "label": "爱发电 · 赞助作者", "url": SPONSOR_URL,
     "desc": "如果这个项目帮到了你，可以请作者喝杯咖啡", "primary": True},
    {"key": "repo", "label": "GitHub 仓库", "url": REPO_URL,
     "desc": "源码、Issues、Releases 与更新日志"},
    {"key": "github", "label": "GitHub 个人主页", "url": GITHUB_PROFILE_URL,
     "desc": "@hali886 的其他项目"},
    {"key": "bilibili", "label": "哔哩哔哩主页", "url": BILIBILI_URL,
     "desc": "演示视频与教程"},
    {"key": "email", "label": "联系邮箱", "url": f"mailto:{AUTHOR_EMAIL}",
     "desc": AUTHOR_EMAIL},
]


def about() -> dict:
    return {
        "app": "DG-LAB Studio",
        "version": __version__,
        "author": AUTHOR_NAME,
        "github_name": AUTHOR_GITHUB,
        "email": AUTHOR_EMAIL,
        "license": "MIT",
        "repo": REPO_URL,
        "releases": REPO_URL + "/releases",
        "sponsor": SPONSOR_URL,
        "links": LINKS,
        "notice": ("本项目为第三方开源实现，仅重新实现 DG-LAB 官方公开协议的交互逻辑；"
                   "官方文档与 SDK 版权归 DG-LAB 所有。涉及电刺激设备，请遵守厂商安全指引，"
                   "从低强度开始、理性安全使用，作者不对使用后果承担责任。"),
        "official_docs": [
            {"label": "BLE V2/V3 与配件协议", "url": "https://github.com/dungeonlab-open/dglab-bluetooth-protocol"},
            {"label": "WebSocket V3/V4 协议", "url": "https://github.com/dungeonlab-open/dglab-websocket-server"},
        ],
    }
