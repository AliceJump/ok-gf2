"""Shared, bounded return-only input for announcements and blocked screens."""

import re

from src.tasks.FoodResultRecognition import food_result_control
from src.tasks.FixedText import fixed_pattern, fixed_text_matches, normalize_text


class PopupRecoveryMixin:
    popup_recovery_limit = 8
    popup_blank_rounds = 4
    popup_blank_clicks = 8
    popup_close_pattern = fixed_pattern('点击空白处关闭', '点击空白关闭', '点击屏幕任意位置继续', '点击任意位置继续')
    popup_exit_pattern = re.compile(r'(?:是否|确定|确认).*(?:退出游戏|结束游戏|返回登录|返回标题)|退出游戏|返回登录界面')
    popup_notice_pattern = fixed_pattern('公告', '更新说明', '维护通知', '版本更新内容')

    @staticmethod
    def has_notice_popup(boxes):
        return any(fixed_text_matches(box.name, '公告', '更新说明', '维护通知', '版本更新内容')
                   for box in boxes)

    def has_exit_popup(self, boxes):
        return any(self.popup_exit_pattern.search(normalize_text(box.name))
                   for box in boxes)

    def has_recovery_popup(self, boxes):
        return self.has_notice_popup(boxes) or self.has_exit_popup(boxes)

    def dismiss_popup_step(self, boxes=(), *, attempt=0, allow_blank=False):
        """Close known overlays directly; blank bursts require explicit opt-in.

        The caller must read a new frame and test its destination before the
        next attempt. A zero blank-round budget disables every edge click.
        Sending a close never establishes task completion.
        """
        known_close = any(self.popup_close_pattern.search(normalize_text(box.name))
                          for box in boxes)
        limit = (self.popup_recovery_limit if allow_blank or known_close
                 else self.popup_recovery_limit - self.popup_blank_rounds)
        if not 0 <= attempt < limit:
            return False
        self.sleep(0.01)
        invalidate = getattr(self, '_activity_area_anchor_invalidated', None)
        if callable(invalidate):
            invalidate()
        self._activity_recovery_touched = True
        if self.has_exit_popup(boxes):
            cancel = [box for box in boxes
                      if fixed_text_matches(box.name, '取消', '返回游戏', '继续游戏')]
            if len(cancel) == 1:
                self.click(cancel[0], after_sleep=0.5)
                return True
            # Escape cancels this dialog; edge clicks can leave it open. Never
            # guess a confirmation button if the cancel text was not readable.
            self.back(after_sleep=1.0 if attempt == 0 else 2.0)
            return True
        if not self.has_notice_popup(boxes):
            food_kind, confirm = food_result_control(
                boxes, getattr(self, 'width', 0), getattr(self, 'height', 0))
            if food_kind:
                if confirm is None:
                    return False
                self.click(confirm, after_sleep=1.0 if attempt == 0 else 1.5)
                return True
        close = [box for box in boxes if self.popup_close_pattern.search(normalize_text(box.name))]
        if not close and self.has_notice_popup(boxes):
            close = [box for box in boxes if fixed_text_matches(box.name, '关闭', '关闭公告')]
        if len(close) == 1:
            # This is an explicit, expected close/continue control. One click
            # per fresh observation leaves reward animations time to finish.
            self.click(close[0], after_sleep=.5 if attempt == 0 else 1.0)
            return True
        if close or any(fixed_text_matches(box.name, '获得道具', '获得奖励') for box in boxes):
            # A known result without one readable close uses return, never an
            # unexpected-popup burst and never a guessed confirmation.
            self.back(after_sleep=1.0 if attempt == 0 else 2.0)
            return True
        if allow_blank and attempt < self.popup_blank_rounds:
            # Coordinates are relative to the game client, never the desktop
            # title bar. Repeated edge clicks leave the underlying page intact.
            # Four bursts cover >2 seconds even with instantaneous capture/OCR.
            for _ in range(self.popup_blank_clicks):
                self.sleep(0.01)
                self.click(0.995, 0.005, after_sleep=0.08)
        else:
            escape_attempt = max(0, attempt - self.popup_blank_rounds) if allow_blank else attempt
            delay = 1.0 if escape_attempt == 0 else 2.0
            self.back(after_sleep=delay)
        return True
