"""Unified weekly tasks (exchange wishlist, boss sweep, peak periodic rewards).

Scheduled once per week on a chosen weekday when orchestrated by DailyRoutineTask
(with independent per-account, per-subtask weekly completion tracking under the
05:00 reset clock). When invoked directly in the GUI or via --module WeeklyTask,
selected subtasks execute immediately regardless of the current weekday.
"""

import json
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from ok.task.exceptions import CaptureException, FinishedException, TaskDisabledException

from src.core.exceptions import SessionStopException
from src.tasks.daily.DailyModule import DailyModule
from src.tasks.daily.defaults import WEEKLY_TASK_DEFAULTS, WISHLIST_WEEKDAYS
from src.tasks.SavedAccountRecognition import account_slot_from_uid
from src.tasks.ShopRewardMixin import ShopRewardMixin
from src.tasks.WeeklyRewardMixin import WeeklyRewardMixin

GAME_RESET_HOUR = 5
STATE_FILENAME = '_weekly_state.json'
LEGACY_WISHLIST_STATE_FILENAME = '_shop_wishlist_state.json'


def game_clock(now=None):
    """Shift wall clock by the GF2 05:00 daily/weekly reset boundary."""
    current = datetime.now() if now is None else now
    shifted = current - timedelta(hours=GAME_RESET_HOUR)
    iso_year, iso_week, _ = shifted.isocalendar()
    return WISHLIST_WEEKDAYS[shifted.weekday()], f'{iso_year}-W{iso_week:02d}'


class WeeklyTask(ShopRewardMixin, WeeklyRewardMixin, DailyModule):
    subtasks = (
        ('商店心愿单购买', 'collect_shop_wishlist'),
        ('首领挑战', 'boss_fast'),
        ('峰值推定', 'peak_estimate_tion'),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '周常任务'
        self.description = '每周按配置日期执行商店心愿单购买、首领挑战自律与峰值推定周期报酬；单独启动时立即执行所选项目'
        self.default_config.update(WEEKLY_TASK_DEFAULTS)
        self.config_type.update({
            '执行日期': {
                'type': 'drop_down',
                'options': ['周一', '周二', '周三', '周四', '周五', '周六', '周日'],
            },
        })
        self.config_description.update({
            '执行日期': '一键日常中仅在选定星期执行一次周常（按凌晨 05:00 切日，双账号各子项独立记录本周状态）',
            '商店心愿单购买': '一键购买易物所 6 大商店的心愿单商品',
            '首领挑战': '经由委托-周期订单检查常规挑战权限，有余量时自律并确认剩余为 0，不补充资源',
            '峰值推定': '经由委托-周期订单进入峰值推定检查并领取周期报酬，不进入极限峰值战斗',
        })
        self.module_results = {}
        self._weekly_account_slot = None
        self._weekly_respect_schedule = False
        self._weekly_require_stable_account = False
        self._weekly_consumption_pending = False
        self._current_account_uid = None

    def _weekly_now(self):
        return datetime.now()

    def _weekly_config_dir(self):
        folder = None
        executor = getattr(self, 'executor', None)
        if executor is not None:
            cfg = getattr(executor, 'config', None)
            if isinstance(cfg, dict):
                folder = cfg.get('config_folder')
        if not folder:
            folder = 'configs'
        return Path(folder)

    def _weekly_state_path(self):
        return self._weekly_config_dir() / STATE_FILENAME

    def _read_json_file(self, path):
        try:
            if not path.is_file():
                return None
            return json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return None

    def _read_weekly_state(self):
        data = self._read_json_file(self._weekly_state_path())
        if not isinstance(data, dict) or not isinstance(data.get('slots'), dict):
            return {'slots': {}}
        return data

    def _completed_for_week(self, state, slot, week_key):
        completed = {}
        record = state.get('slots', {}).get(slot)
        if isinstance(record, dict) and record.get('week') == week_key:
            stored = record.get('completed')
            if isinstance(stored, dict):
                for key, value in stored.items():
                    if isinstance(key, str) and value:
                        completed[key] = value
        # One-way compatibility with pre-2.0.0.11 _shop_wishlist_state.json so
        # upgrading mid-week does not repurchase wishlist items in the same week.
        if '商店心愿单购买' not in completed:
            legacy = self._read_json_file(self._weekly_config_dir() / LEGACY_WISHLIST_STATE_FILENAME)
            if isinstance(legacy, dict) and isinstance(legacy.get('slots'), dict):
                legacy_record = legacy['slots'].get(slot)
                if isinstance(legacy_record, dict) and legacy_record.get('week') == week_key:
                    completed['商店心愿单购买'] = legacy_record.get('completed_at') or week_key
        return completed

    def _write_weekly_state(self, state):
        path = self._weekly_state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode='w',
                encoding='utf-8',
                newline='\n',
                dir=path.parent,
                prefix='.weekly-state-',
                suffix='.tmp',
                delete=False,
            ) as stream:
                temporary = Path(stream.name)
                json.dump(state, stream, ensure_ascii=False, indent=2)
                stream.write('\n')
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _record_subtask_done(self, state, slot, week_key, today_day, label, now):
        record = state['slots'].get(slot)
        if not isinstance(record, dict) or record.get('week') != week_key:
            record = {'week': week_key, 'weekday': today_day, 'completed': {}}
            state['slots'][slot] = record
        if not isinstance(record.get('completed'), dict):
            record['completed'] = {}
        record['weekday'] = today_day
        record['completed'][label] = now.isoformat(timespec='seconds')
        try:
            self._write_weekly_state(state)
        except OSError as error:
            self.log_error(f'{self.name}：写入本周执行记录失败：{error}')

    def _weekly_slot(self):
        explicit = getattr(self, '_weekly_account_slot', None)
        if explicit:
            return str(explicit)
        cached_uid = getattr(self, '_current_account_uid', None)
        if cached_uid:
            return account_slot_from_uid(cached_uid)
        if getattr(self, '_weekly_require_stable_account', False) is True:
            try:
                uid = self.identify_current_account_uid()
            except (TaskDisabledException, FinishedException, CaptureException, SessionStopException):
                raise
            except Exception as error:
                self.log_error(f'{self.name}：识别当前账号 UID 失败：{error}')
                uid = None
            slot = account_slot_from_uid(uid)
            if slot is None:
                self.info_set(self.name, '未完成：未能确认当前账号身份，未跳过或写入周常进度')
                return None
            return slot
        return 'account_1'

    def execute_module(self):
        self.sleep(0.01)
        self.module_results = {}
        self._weekly_consumption_pending = False
        respect_schedule = getattr(self, '_weekly_respect_schedule', False) is True

        configured_day = self.config.get('执行日期')
        if configured_day not in WISHLIST_WEEKDAYS:
            self.info_set(self.name, '未完成：执行日期配置无效，请选择周一至周日')
            self.log_error(f'{self.name}：执行日期配置无效 ({configured_day!r})')
            return False

        selected_labels = [label for label, _ in self.subtasks if self.config.get(label) is True]
        if not selected_labels:
            for label, _ in self.subtasks:
                self.module_results[label] = 'skipped'
            message = '未选择任何周常项目'
            self.info_set(self.name, message)
            self.log_info(f'{self.name}：{message}')
            return 'skipped'

        now = self._weekly_now()
        today_day, week_key = game_clock(now)
        if respect_schedule and today_day != configured_day:
            for label, _ in self.subtasks:
                self.module_results[label] = 'skipped'
            message = f'按周期跳过：配置为{configured_day}执行，当前为{today_day}'
            self.info_set(self.name, message)
            self.log_info(f'{self.name}：{message}')
            return 'skipped'

        slot = self._weekly_slot()
        if not slot:
            return False
        state = self._read_weekly_state()
        completed_map = self._completed_for_week(state, slot, week_key)
        if respect_schedule and all(label in completed_map for label in selected_labels):
            for label, _ in self.subtasks:
                self.module_results[label] = 'skipped'
            message = f'按周期跳过：本周（{week_key}）所选周常均已执行过'
            self.info_set(self.name, message)
            self.log_info(f'{self.name}：{message}')
            return 'skipped'

        blocked = False
        ran_any = False
        for label, method_name in self.subtasks:
            self.sleep(0.01)
            if self.config.get(label) is not True:
                self.module_results[label] = 'skipped'
                continue
            if respect_schedule and label in completed_map:
                self.module_results[label] = 'skipped'
                self.info_set(label, f'按周期跳过：本周（{week_key}）已执行过')
                continue
            if blocked:
                self.module_results[label] = 'blocked'
                self.info_set(label, '未执行：前项结果未确认或未能返回导航')
                continue
            ran_any = True
            action = getattr(self, method_name)
            try:
                result = action() is True
            except (TaskDisabledException, FinishedException, CaptureException, SessionStopException):
                raise
            except Exception as error:
                self.log_error(label + '异常：' + str(error))
                result = False
            self.module_results[label] = 'completed' if result else 'failed'
            if result:
                self._record_subtask_done(state, slot, week_key, today_day, label, now)
            else:
                if self._weekly_consumption_pending:
                    # A submitted sweep might still own the screen. Do not
                    # ESC out or re-enter it to manufacture a retry.
                    blocked = True
                else:
                    try:
                        self.ensure_main()
                    except (TaskDisabledException, FinishedException, CaptureException, SessionStopException):
                        raise
                    except Exception:
                        blocked = True

        failed = [label for label, status in self.module_results.items()
                  if status in ('failed', 'blocked')]
        if failed:
            self.info_set(self.name, '未完成：' + '、'.join(failed))
            return False
        if not ran_any:
            return 'skipped'
        done_labels = [label for label, status in self.module_results.items() if status == 'completed']
        self.info_set(self.name, '已确认完成：' + '、'.join(done_labels))
        return True

    def run(self):
        self.info.pop(self.name, None)
        self._current_account_uid = None
        with self._login_probe_session():
            result = self.execute_module()
            if result is not True and result != 'skipped':
                failed = [label for label, status in self.module_results.items()
                          if status in ('failed', 'blocked')]
                detail = '、'.join(failed) if failed else str(self.info.get(self.name) or '请查看任务信息')
                raise RuntimeError('周常未完成：' + detail)
        detail = self.info.get(self.name)
        message = '所选周常已确认完成' if result is True else (detail or '未选择周常项目')
        self.log_info(f'{self.name}：{detail}' if detail and result == 'skipped' else message, notify=True)
