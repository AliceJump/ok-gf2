"""The game's saved native queue owns stamina consumption and its rewards."""

import time

from src.tasks.NativeLoopMixin import NativeLoopMixin
from src.tasks.daily.ActivityAreaTask import ActivityAreaTask
from src.tasks.daily.DailyModule import DailyModule
from src.tasks.daily.defaults import NATIVE_LOOP_DEFAULTS


class NativeLoopTask(NativeLoopMixin, DailyModule):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '游戏自主循环'
        self.description = '沿用游戏保存队列；新开前先做活动区，重试耗尽可继续但保留失败；已有循环只恢复'
        self.default_config.update(NATIVE_LOOP_DEFAULTS)

    def execute_module(self):
        """Business operation; its caller must confirm the activity prerequisite."""
        self.sleep(0.01)
        return self.run_native_loop() is True

    def can_retry_failed_loop(self):
        """Only an entry failure can authorize another new-loop attempt."""
        return getattr(self, '_native_loop_phase', None) == 'entry'

    def recover_failed_loop(self):
        """Read fresh state before the coordinator may navigate or retry.

        This probe sends no navigation input. A currently visible end result
        uses only the dedicated result closer; unknown active state must never
        fall through to generic ESC recovery or another loop submission.
        """
        self.sleep(.01)
        deadline = time.monotonic() + 15
        self.next_frame()
        boxes = self.ocr(log=True) or []
        self.sleep(.01)
        if self._loop_is_running(boxes):
            self._native_loop_phase = 'active'
            return False
        ended = self._loop_end_title(boxes)
        if ended:
            self._native_loop_phase = 'result'
        if time.monotonic() >= deadline:
            return False
        if ended:
            # Success sets idle, which allows return but forbids another
            # execute_module/start. None means running resumed: keep ownership.
            return self._loop_finish_results(allow_reentry=False) is True
        return getattr(self, '_native_loop_phase', None) in ('entry', 'idle')

    def run(self):
        self.sleep(0.01)
        # This read may also finish an existing result page. It is already a
        # game session, so its return-home must never probe the login screen.
        with self._login_probe_session(enabled=False):
            resumed = self.try_resume_native_loop()
        if resumed is not None:
            if resumed is not True:
                raise RuntimeError('现有游戏自主循环未确认完成，未重新启动')
            self.log_info(self.name + '已完成', notify=True)
            return
        with self._login_probe_session():
            self._run_new_loop()

    def _run_new_loop(self):
        # A standalone UI/scheduled launch has the same prerequisite as the
        # daily coordinator. Completion is never cached across daily resets.
        activity = self.get_task_by_class(ActivityAreaTask)
        if activity is not None:
            activity.activity_area_retries_exhausted = False
        if self.call_module(ActivityAreaTask) is not True:
            if getattr(activity, 'activity_area_retries_exhausted', False) is not True:
                self.info_set(self.name, '未执行：活动区尚未确认完成')
                raise RuntimeError('活动区尚未确认完成，未开始游戏自主循环')
            self.info_set('活动区日常', '未完成：活动区重试已耗尽，跳过并继续游戏自主循环')
            if self.execute_module() is not True:
                raise RuntimeError('活动区重试已耗尽，游戏自主循环也未确认完成')
            self.info_set(self.name, '已确认完成；活动区重试耗尽仍未完成')
            raise RuntimeError('活动区重试已耗尽；游戏自主循环已完成，仍有未完成项目')
        super().run()
