"""语音档位判定：主程序与界面共用一处，别再从面板的私有函数里反着拿。

返回值三档：`muted`（关着）/ `plain`（纯语音）/ `interactive`（互动数字人）。
"""

from __future__ import annotations


def voice_mode() -> str:
    """当前档位存在 speech_prefs 里（和音色、Key 同一个家）。

    读不出来（文件缺了/坏了）就当「静音」：显示成「纯语音」会让人以为语音是好的，
    一点却不出声，还不如老实显示关着。
    """
    try:
        from .speech_prefs import current as voice_prefs

        prefs = voice_prefs()
        if not prefs["enabled"]:
            return "muted"
        return "interactive" if prefs["mode"] == "interactive" else "plain"
    except Exception:
        return "muted"
