"""资源更新完成弹窗自动确认（ok-gf2 补丁）。

游戏热更新完成后会弹出「资源更新完毕，需要重新启动游戏」+「确认」，
原版 ensure_main 不认识这个弹窗，按 ESC 也关不掉，90s 后报「请从游戏主页进入」。
本补丁在 ensure_main 的轮询里识别并点掉它，等游戏重启回来后继续登录。
"""

from __future__ import annotations

import re
import time

_INSTALLED = False
_LAST_CLICK = 0.0

_TEXT = re.compile(r"资源更新完毕|需要重新启动游戏|需要重启游戏|重新启动游戏")
_CONFIRM = re.compile(r"^确认$")
_CLICK_COOLDOWN = 60.0  # 同一弹窗不重复点，也给游戏重启留时间
_RESTART_GRACE = 240.0  # 点击后允许的最长重启+登录等待


def _dismiss(task) -> bool:
    """当前帧有更新完成弹窗则点确认；只做一次 OCR，复用已有帧。"""
    global _LAST_CLICK
    try:
        boxes = task.ocr(box=task.box.center)
    except Exception:
        return False  # 重启期间抓帧失败，安静跳过
    if not boxes:
        return False
    if not any(_TEXT.search(b.name or "") for b in boxes):
        return False
    if time.time() - _LAST_CLICK < _CLICK_COOLDOWN:
        return False
    btn = next((b for b in boxes if _CONFIRM.match((b.name or "").strip())), None)
    if btn is None:
        return False
    task.click_box(btn, after_sleep=2)
    _LAST_CLICK = time.time()
    task.log_info("[更新弹窗] 资源更新完毕，已点击确认，等待游戏重新启动后继续登录", notify=True)
    return True


def install_update_restart_patch():
    """幂等挂载到 BaseGfTask；非 ok-gf2 环境静默跳过。"""
    global _INSTALLED
    if _INSTALLED:
        return
    try:
        from src.core.BaseGfTask import BaseGfTask
    except Exception:
        return  # 框架版本差异或加载过早时，宁可补丁不生效也不影响启动

    orig_is_main = BaseGfTask.is_main
    orig_ensure_main = BaseGfTask.ensure_main

    def is_main(self, *args, **kwargs):
        if _dismiss(self):
            return False
        try:
            return orig_is_main(self, *args, **kwargs)
        except AttributeError:
            # 游戏重启瞬间 WGC 抓帧返回空帧，原版模板匹配会抛 AttributeError
            if time.time() - _LAST_CLICK > _RESTART_GRACE:
                raise
            self.sleep(2)
            return False

    def ensure_main(self, recheck_time=1, time_out=30, esc=True):
        # 刚点过弹窗时给游戏重启 + 自动登录留足时间，正常情况不变
        if time.time() - _LAST_CLICK < _RESTART_GRACE:
            time_out = max(time_out, _RESTART_GRACE)
        return orig_ensure_main(self, recheck_time=recheck_time, time_out=time_out, esc=esc)

    BaseGfTask.is_main = is_main
    BaseGfTask.ensure_main = ensure_main
    _INSTALLED = True
