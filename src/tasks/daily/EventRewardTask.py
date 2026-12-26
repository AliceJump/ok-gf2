"""First-class daily module for generic limited-time check-in reward scanning."""

from ok.task.exceptions import FinishedException, TaskDisabledException

from src.core.exceptions import SessionStopException
from src.tasks.ActivityCheckinScanMixin import ActivityCheckinScanMixin
from src.tasks.daily.DailyModule import DailyModule
from src.tasks.daily.defaults import EVENT_REWARD_DEFAULTS


class EventRewardTask(ActivityCheckinScanMixin, DailyModule):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '限时活动签到'
        self.description = (
            '打开活动面板扫描常规限时签到（竖排领取列表与横排签到卡片），自动领取可领奖励；'
            '未识别页签静默跳过，异常或弹窗仅记录警告，不阻塞日常流程'
        )
        self.default_config.update(EVENT_REWARD_DEFAULTS)
        self._last_checkin_result = None
        self._activity_checkin_warnings = []

    def execute_module(self):
        self._last_checkin_result = None
        self._activity_checkin_warnings = []
        try:
            result = self.collect_activity_checkins()
        except (TaskDisabledException, FinishedException, SessionStopException):
            raise
        except Exception as error:
            warn_msg = f'警告：活动签到扫描异常（{error}），已跳过'
            self._checkin_warn(self._activity_checkin_warnings, warn_msg)
            self.info_set(self.name, warn_msg)
            returned_home = self.ensure_main(time_out=15) is True
            self._last_checkin_result = {
                'scanned': False,
                'claimed': [],
                'warnings': list(self._activity_checkin_warnings),
                'returned_home': returned_home,
                'detail': warn_msg,
            }
            return 'skipped'

        if not isinstance(result, dict):
            detail = '当前运行环境不支持 PC 活动签到扫描，已跳过'
            self.info_set(self.name, detail)
            self._last_checkin_result = {
                'scanned': False,
                'claimed': [],
                'warnings': [],
                'returned_home': True,
                'detail': detail,
            }
            return 'skipped'

        self._last_checkin_result = result
        self._activity_checkin_warnings = list(result.get('warnings') or ())
        if result.get('claimed'):
            return True
        return 'skipped'
