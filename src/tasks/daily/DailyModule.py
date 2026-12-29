"""Common SDK entry points; composition stays on the current task thread."""

from contextlib import contextmanager

from src.tasks.BaseGfTask import BaseGfTask


class DailyModule(BaseGfTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.group_name = '日常'
        self.support_schedule_task = True

    def execute_module(self):
        raise NotImplementedError

    def _reset_login_entry(self):
        self._home_startup_pending = False
        self._home_login_pending = False
        self._home_login_probe_remaining = 0
        self._home_profile_return_pending = False

    @contextmanager
    def _login_probe_session(self, *, enabled=True):
        """Own one login opportunity per top-level invocation, shared by children."""
        active = getattr(self, '_home_login_session', None)
        if active is not None:
            yield active
            return
        self._reset_login_entry()
        self._home_login_session = session = {'pending': enabled}
        try:
            yield session
        finally:
            self._home_login_session = None
            self._reset_login_entry()

    def call_module(self, task_class):
        # A positive sleep delegates pause/cancel checks to the SDK. Do not
        # queue another executor task from inside this task's worker thread.
        with self._login_probe_session() as session:
            self.sleep(0.01)
            child = self.get_task_by_class(task_class)
            if child is None:
                raise RuntimeError('日常模块未注册：' + task_class.__name__)
            previous_info = child.info
            previous_session = getattr(child, '_home_login_session', None)
            DailyModule._reset_login_entry(child)
            try:
                child.info = self.info
                child._home_login_session = session
                result = child.execute_module()
                self.sleep(0.01)
                return result
            finally:
                child.info = previous_info
                child._home_login_session = previous_session
                DailyModule._reset_login_entry(child)

    def run(self):
        # ok-script ignores the return value of run(). An incomplete module
        # must raise here so the UI cannot label it as successfully finished.
        self.info.pop(self.name, None)
        with self._login_probe_session():
            result = self.execute_module()
            if result is not True and result != 'skipped':
                raise RuntimeError(self.name + '未完成，请查看任务信息')
        detail = self.info.get(self.name)
        message = self.name + ('已跳过' if result == 'skipped' else '已完成')
        self.log_info(f'{self.name}：{detail}' if detail else message, notify=True)
