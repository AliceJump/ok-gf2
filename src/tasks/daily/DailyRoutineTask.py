"""Select modules, enforce the one prerequisite, and report honest results."""

from ok.task.exceptions import FinishedException, TaskDisabledException

from src.core.exceptions import SessionStopException
from src.tasks.ActivityCheckinScanMixin import CHECKIN_SCAN_MODULE
from src.tasks.daily.ActivityAreaTask import ActivityAreaTask
from src.tasks.daily.CommunityTask import CommunityTask
from src.tasks.daily.DailyModule import DailyModule
from src.tasks.daily.EventRewardTask import EventRewardTask
from src.tasks.daily.EventSupplyTask import EventSupplyTask
from src.tasks.daily.NativeLoopTask import NativeLoopTask
from src.tasks.daily.PassRewardTask import PassRewardTask
from src.tasks.daily.SupplementalRewardTask import SupplementalRewardTask
from src.tasks.daily.WeeklyTask import WeeklyTask
from src.tasks.daily.defaults import DAILY_ROUTINE_DEFAULTS


class DailyRoutineTask(DailyModule):
    modules = (
        ('activity_checkins', '限时活动签到', EventRewardTask),
        ('weekly_tasks', '周常任务', WeeklyTask),
        ('activity_area', '活动区日常', ActivityAreaTask),
        ('native_loop', '游戏自主循环', NativeLoopTask),
        ('event_supply', '活动物资', EventSupplyTask),
        ('community_daily', '社区与官网签到', CommunityTask),
        ('supplemental_rewards', '邮件与免费礼包', SupplementalRewardTask),
        ('pass_rewards', '巡录领奖', PassRewardTask),
    )
    prerequisites = {'native_loop': ('activity_area',)}
    status_labels = {
        'completed': '已确认完成', 'failed': '失败后跳过：结果未确认',
        'blocked': '未执行：当前状态无法安全继续', 'skipped': '已跳过',
    }
    max_saved_accounts = 10

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '一键日常'
        self.description = '按顺序执行所选日常模块（首项限时活动签到与周常任务可按需开关），支持自动遍历登录列表内所有已保存账号'
        self.default_config.update(DAILY_ROUTINE_DEFAULTS)
        self.module_results = {}
        self.account_results = []
        self._skip_details = {}
        self._module_details = {}
        self._account_switch_status = 'skipped'
        self.config_description.update({
            '限时活动签到': '扫描活动面板中的常规限时签到（竖排领取列表与横排签到卡片）并自动领取；异常仅记警告并跳过，不阻塞后续日常',
            '周常任务': '每周仅在配置的星期执行一次所选周常（商店心愿单购买、首领挑战、峰值推定；日期与子项在“周常任务”中设置）',
            '活动区日常': '一次进入活动区完成所选项目；细分项目在“活动区日常”任务设置',
            '游戏自主循环': '活动区本次确认完成或明确重试耗尽后运行；未选活动区仍不运行，沿用游戏保存队列',
            '活动物资': '使用当前活动已有票券的最大数量；与活动区完成状态无依赖',
            '社区与官网签到': '纯 HTTP 接口完成官网月度/限时签到、社区每日积分任务与积分兑换（默认关闭，账号在“社区与官网签到”中配置；整轮日常仅跑一次，不阻塞游戏日常）',
            '邮件与免费礼包': '可选补领邮件、助战奖励及每日/每周免费礼包，默认关闭；子项在对应任务中设置',
            '巡录领奖': '最后运行；所选前序核心日常均未完成则暂不领取，单独选择巡录时照常检查',
            '自动切换账号': '默认开启；自动遍历已保存登录列表内的全部账号（支持上下拖拽翻页，无新账号时自动结束）；普通任务最多尝试3次，运行中的循环或返航失败不强行切号',
        })

    def execute_module(self):
        self.account_results = []
        self._account_switch_status = 'skipped'
        self._community_daily_ran = False
        self._saved_account_visited_identities = set()
        self._saved_account_visited_uids = set()
        self._saved_account_list_exhausted = False
        for task in self._account_tasks():
            if '_current_account_uid' in vars(task):
                task._current_account_uid = None
        for key in list(self.info):
            if key == '自动切换账号' or (isinstance(key, str) and key.startswith('账号') and key[2:].isdigit()):
                self.info.pop(key, None)
        selected = {option: self.config.get(option) is True for _, option, _ in self.modules}
        auto_switch = self.config.get('自动切换账号') is True
        if self._execute_account(1, selected, auto_switch=auto_switch) is not True:
            if auto_switch:
                message = ('自动切换账号未执行：账号1的' + '、'.join(self._incomplete_modules())
                           + '未能确认安全返回导航页，保留当前页面')
                self.info_set('自动切换账号', message)
                self.log_info(message)
            return False
        if not auto_switch or not any(selected.values()):
            return True

        account_index = 1
        completed = True
        try:
            while account_index < self.max_saved_accounts:
                if getattr(self, '_saved_account_list_exhausted', False) is True:
                    break
                # Ordinary failures have already exhausted bounded retries and returned
                # home. Active inputs or an unresolved loop still forbid account changes.
                self.sleep(0.01)
                self._check_account_inputs_released()
                self._account_switch_status = 'failed'
                self.info_set('自动切换账号', '正在切换至下一个未执行的已保存账号')
                try:
                    switch_result = self.switch_to_next_saved_account()
                    if switch_result == 'no_more_accounts':
                        self._account_switch_status = 'completed'
                        self._saved_account_list_exhausted = True
                        break
                    if switch_result is not True:
                        return False
                    self._account_switch_status = 'completed'
                finally:
                    if self._account_switch_status == 'failed':
                        self.info_set('自动切换账号', f'未确认切换成功，不执行账号{account_index + 1}')
                switched_uid = getattr(self, '_current_account_uid', None)
                self._reset_account_state_after_switch()
                if switched_uid:
                    for task in self._account_tasks():
                        task._current_account_uid = switched_uid
                account_index += 1
                self.sleep(0.01)
                self.info_set('自动切换账号', f'已切换；正在执行账号{account_index}')
                completed = self._execute_account(account_index, selected, auto_switch=auto_switch)
                if not completed:
                    break
        finally:
            if len(self.account_results) > 1:
                self._aggregate_account_results()

        total = len(self.account_results)
        if not completed:
            message = f'账号{account_index}未安全结束，不再切换'
        elif total == 1:
            message = '已保存账号列表无更多账号，流程已结束'
        elif self._incomplete_modules():
            prefix = '两账号' if total == 2 else f'全部{total}个账号'
            message = f'{prefix}流程已结束，部分任务失败或跳过，不再切换'
        elif any(account['skip_details'] for account in self.account_results):
            prefix = '两账号' if total == 2 else f'全部{total}个账号'
            message = f'{prefix}流程已结束，部分项目已跳过，不再切换'
        else:
            prefix = '两账号' if total == 2 else f'全部{total}个账号'
            message = f'{prefix}均已完成，不再切换'
        self.info_set('自动切换账号', message)
        return completed

    def _execute_account(self, index, selected, *, auto_switch=False):
        self.module_results = {}
        self._skip_details = {}
        self._module_details = {}
        completed = False
        state = 'interrupted'
        weekly_child = (self.get_task_by_class(WeeklyTask)
                        if any(cls is WeeklyTask for _, _, cls in self.modules) else None)
        previous_slot = getattr(weekly_child, '_weekly_account_slot', None) if weekly_child is not None else None
        previous_respect = getattr(weekly_child, '_weekly_respect_schedule', False) if weekly_child is not None else False
        previous_require_stable = (getattr(weekly_child, '_weekly_require_stable_account', False)
                                   if weekly_child is not None else False)
        if weekly_child is not None:
            weekly_child._weekly_account_slot = None
            weekly_child._weekly_respect_schedule = True
            weekly_child._weekly_require_stable_account = bool(auto_switch)
        try:
            # switch_to_next_saved_account has already verified navigation;
            # the second account gets a fresh, consumed login opportunity.
            with self._login_probe_session(enabled=index == 1):
                completed = self._execute_modules(selected) is True
            partial = any(value in ('failed', 'blocked') for value in self.module_results.values())
            if completed:
                state = 'completed_with_skips' if partial or self._skip_details else 'completed'
            else:
                state = 'failed'
            return completed
        finally:
            if weekly_child is not None:
                weekly_child._weekly_account_slot = previous_slot
                weekly_child._weekly_respect_schedule = previous_respect
                weekly_child._weekly_require_stable_account = previous_require_stable
            snapshot = dict(self.module_results)
            details = dict(self._skip_details)
            module_details = dict(self._module_details)
            self.account_results.append({'account': index, 'status': state,
                                         'module_results': snapshot, 'skip_details': details,
                                         'module_details': module_details})
            summary = '；'.join(
                option + '：' + details.get(module_id, module_details.get(module_id, self.status_labels[result]))
                for module_id, option in self._report_modules()
                if (result := snapshot.get(module_id)) is not None
                and (result != 'skipped' or module_id in details or module_id in module_details)
            )
            if state == 'interrupted':
                summary = '执行中断；' + summary
            self.info_set(f'账号{index}', summary or '未选择日常模块')

    def _account_tasks(self):
        return [self] + [child for _, _, task_class in self.modules
                         if (child := self.get_task_by_class(task_class)) is not None]

    def _report_modules(self):
        yield from ((module_id, option) for module_id, option, _ in self.modules)

    def _incomplete_modules(self):
        return [option for module_id, option in self._report_modules()
                if self.module_results.get(module_id) in ('failed', 'blocked')]

    def _aggregate_account_results(self):
        # The external manager reads module_results, not account_results. Never
        # overwrite account one's failure with account two's successful result.
        rank = {'skipped': 0, 'completed': 1, 'blocked': 2, 'failed': 3}
        combined = {}
        for account in self.account_results:
            for module_id, status in account['module_results'].items():
                if rank[status] > rank.get(combined.get(module_id), -1):
                    combined[module_id] = status
        self.module_results = combined
        for module_id, option in self._report_modules():
            if module_id not in combined:
                continue
            has_detail = any(
                module_id in record['skip_details'] or module_id in record.get('module_details', {})
                for record in self.account_results
            )
            detail = self.status_labels[combined[module_id]]
            if combined[module_id] == 'skipped':
                detail = '按配置跳过'
            if has_detail:
                detail = '；'.join(
                    f"账号{record['account']}：" + record['skip_details'].get(
                        module_id,
                        record.get('module_details', {}).get(
                            module_id,
                            self.status_labels[record['module_results'][module_id]],
                        ),
                    )
                    for record in self.account_results if module_id in record['module_results'])
            self.info_set(option, detail)

    def _check_account_inputs_released(self, tasks=None):
        for task in self._account_tasks() if tasks is None else tasks:
            if getattr(task, '_supply_battle_phase', None) in ('submitted', 'active', 'result'):
                raise RuntimeError('活动物资战斗尚未确认退出，停止后续恢复与切换账号')
            if getattr(task, '_weekly_consumption_pending', False) is True:
                raise RuntimeError('周常挑战自律尚未确认退出，停止后续恢复与切换账号')
            # Input cleanup belongs to the live input owner. Do not discard
            # its handle or switch accounts while a movement is still active.
            if getattr(task, '_corner_active_hold', None) is not None:
                raise RuntimeError('活动区按键尚未释放，未切换账号')
            # A hold's finally clears the task handle even when a native
            # KEYUP failed. The shared backend retains that actual ownership.
            backend = getattr(getattr(task, 'executor', None), 'interaction', None)
            pending = getattr(backend, 'has_pending_input', None)
            if callable(pending) and pending() is True:
                raise RuntimeError('游戏输入尚未释放，停止后续恢复与切换账号')

    def _reset_account_state_after_switch(self):
        """Forget account observations only after a verified account change.

        No configuration, executor, input ownership or SDK state is replaced.
        Food/reward completion and loop progress trackers are function-local;
        the persistent fields below are navigation/recovery observations.
        """
        states = {
            '_home_login_session': None, '_home_startup_pending': False,
            '_home_login_pending': False, '_home_login_probe_remaining': 0,
            '_home_profile_return_pending': False, '_home_activity_context': False,
            '_home_after_leave_until': 0, '_home_confirm_state': None,
            '_home_icon_state': None, '_home_recovery_attempts': 0,
            '_home_world_escape_attempts': 0, '_home_return_deadline': None,
            '_home_downloading': False, '_home_download_limit': None,
            '_tea_entry_ready': False, '_activity_route_requires_reentry': False,
            '_food_dialogue_timed_out': False, '_mail_skip_reason': None, '_weekly_gift_skip_reason': None,
            '_activity_recovery_touched': False, '_activity_world_recovery_left': False,
            '_activity_world_recovery_used_input': False,
            'activity_area_retries_exhausted': False,
            '_loop_notice_attempts': 0, '_loop_reentries': 0, '_loop_reentry': None,
            '_native_loop_phase': 'entry',
            '_supply_popup_attempts': 0, '_supply_reentries': 0,
            '_supply_resume_event': None, '_supply_chapter_name': None,
            '_supply_skin': None,
            '_supply_battle_phase': 'idle', '_supply_sweep_submitted': False,
            '_weekly_consumption_pending': False, '_weekly_entry_done': None,
            '_current_account_uid': None,
            '_shop_notice_deadline': None,
            '_shop_notice_attempts': 0, '_shop_reentries': 0, '_shop_reentry': None,
            '_last_checkin_result': None, '_activity_checkin_warnings': [],
        }
        for task in self._account_tasks():
            for name, value in states.items():
                if name in vars(task):
                    setattr(task, name, value)
            task.reset_saved_login_attempts()

    def _recover_failed_module(self, module_id, child):
        """Only verified navigation permits retries, later modules or logout."""
        owner = child or self
        try:
            self.sleep(.01)
            self._check_account_inputs_released([self, owner])
            if module_id == 'native_loop':
                if child is None or child.recover_failed_loop() is not True:
                    return False
            elif module_id == 'pass_rewards':
                return child is not None and child.recover_failed_pass_rewards() is True
            return owner.ensure_main() is True
        except (TaskDisabledException, FinishedException, SessionStopException):
            raise
        except Exception as error:
            self.log_error(f'任务失败后无法安全返回导航：{error}')
            return False

    def _emit_checkin_warning(self, option, warn_msg):
        logger = getattr(self, 'log_warning', None)
        if callable(logger):
            logger(f'{option}：{warn_msg}')
        self.info_set(option, warn_msg)

    def _attempt_activity_checkins(self, option, task_class):
        """Single-pass non-blocking execution for limited-time check-in scanning."""
        child = self.get_task_by_class(task_class)
        self.sleep(.01)
        try:
            self._check_account_inputs_released()
        except Exception:
            warn_msg = '警告：检测到未释放的游戏输入，已跳过本次活动签到扫描'
            self._emit_checkin_warning(option, warn_msg)
            return 'skipped', True
        self.info.pop(option, None)
        try:
            result = self.call_module(task_class)
        except (TaskDisabledException, FinishedException, SessionStopException):
            self.module_results[CHECKIN_SCAN_MODULE] = 'failed'
            raise
        except Exception as error:
            warn_msg = f'警告：活动签到扫描异常（{error}），已跳过'
            self._emit_checkin_warning(option, warn_msg)
            return 'skipped', self._recover_failed_module(CHECKIN_SCAN_MODULE, child)
        except BaseException:
            self.module_results[CHECKIN_SCAN_MODULE] = 'failed'
            raise

        last_result = getattr(child, '_last_checkin_result', None) if child is not None else None
        if result is True or result == 'skipped':
            if isinstance(last_result, dict) and last_result.get('returned_home') is False:
                return result, self._recover_failed_module(CHECKIN_SCAN_MODULE, child)
            return result, True

        warn_msg = str(self.info.get(option) or '警告：活动签到未确认完成，已跳过')
        if '警告：' not in warn_msg:
            warn_msg = '警告：' + warn_msg
        self._emit_checkin_warning(option, warn_msg)
        return 'skipped', self._recover_failed_module(CHECKIN_SCAN_MODULE, child)

    def _attempt_community_daily(self, option, task_class):
        """Run HTTP-only community/web sign-in once per routine without touching game UI."""
        if getattr(self, '_community_daily_ran', False) is True:
            self.info_set(option, '已在首轮完成全部社区账号')
            return 'skipped', True
        self.sleep(.01)
        self.info.pop(option, None)
        try:
            result = self.call_module(task_class)
        except (TaskDisabledException, FinishedException, SessionStopException):
            self.module_results['community_daily'] = 'failed'
            raise
        except Exception as error:
            self._community_daily_ran = True
            warn_msg = f'警告：社区与官网签到异常（{error}），已跳过'
            self._emit_checkin_warning(option, warn_msg)
            return 'skipped', True
        except BaseException:
            self.module_results['community_daily'] = 'failed'
            raise
        self._community_daily_ran = True
        if result is True or result == 'skipped':
            return result, True
        warn_msg = str(self.info.get(option) or '警告：社区与官网签到未确认完成，已跳过')
        if '警告：' not in warn_msg:
            warn_msg = '警告：' + warn_msg
        self._emit_checkin_warning(option, warn_msg)
        return 'skipped', True

    def _attempt_module(self, module_id, option, task_class):
        """Return (completed, safe_to_continue); ordinary errors get 3 attempts."""
        if module_id == CHECKIN_SCAN_MODULE:
            return self._attempt_activity_checkins(option, task_class)
        if module_id == 'community_daily':
            return self._attempt_community_daily(option, task_class)
        child = self.get_task_by_class(task_class)
        if module_id == 'activity_area' and child is not None:
            child.activity_area_retries_exhausted = False
        for attempt in range(3):
            self.sleep(.01)
            # Child info is shared. Only this attempt can explain a skip.
            self.info.pop(option, None)
            try:
                result = self.call_module(task_class)
            except (TaskDisabledException, FinishedException, SessionStopException):
                self.module_results[module_id] = 'failed'
                raise
            except Exception as error:
                self.log_error(f'{option}第{attempt + 1}次执行失败：{error}')
                result = False
            except BaseException:
                self.module_results[module_id] = 'failed'
                raise
            if result is True:
                return True, True
            if result == 'skipped':
                return 'skipped', True
            self.module_results[module_id] = 'failed'
            if not self._recover_failed_module(module_id, child):
                return False, False
            if module_id == 'native_loop' and getattr(child, '_native_loop_phase', None) == 'idle':
                return True, True  # Dedicated result recovery verified completion.
            if (module_id == 'activity_area'
                    and getattr(child, 'activity_area_retries_exhausted', False) is True):
                break  # Its internal retry budget has already been exhausted.
            if module_id == 'event_supply' and getattr(child, '_supply_sweep_submitted', False) is True:
                break  # A fresh attempt would forget the submission and its original event.
            if module_id == 'weekly_tasks' and getattr(child, '_weekly_consumption_pending', False) is True:
                break  # A submitted boss sweep cannot be re-entered safely.
            # Finishing an existing queue cannot authorize a new loop retry.
            if module_id == 'native_loop' and not child.can_retry_failed_loop():
                break
            if attempt < 2:
                self.info_set(option, f'第{attempt + 1}次未完成，已回导航，准备重试')
        return False, True

    def _execute_modules(self, selected=None):
        self.module_results = {}
        if selected is None:
            selected = {option: self.config.get(option) is True for _, option, _ in self.modules}
        # A stopped/failed optional battle may still own the game page on a
        # later run. Check before the first module, even when supply is now
        # deselected, so an activity/mail entry cannot blindly ESC out of it.
        safe_to_continue = True
        for task in self._account_tasks():
            if getattr(task, '_supply_battle_phase', None) in ('submitted', 'active', 'result'):
                recover = getattr(task, 'recover_pending_supply_battle', None)
                if not callable(recover) or recover() is not True:
                    safe_to_continue = False
                    break
        activity_attempted = False
        for module_id, option, task_class in self.modules:
            self.sleep(0.01)
            status_info = None
            preceding_regular = [
                self.module_results[mid]
                for mid, _, _ in self.modules
                if mid not in ('pass_rewards', CHECKIN_SCAN_MODULE, 'community_daily') and mid in self.module_results
            ]
            if selected.get(option) is not True:
                status = 'skipped'
                status_info = '按配置跳过'
            elif not safe_to_continue:
                status = 'blocked'
                status_info = '前序任务未安全返回导航，暂不切换页面'
            elif (module_id == 'pass_rewards'
                  and any(value != 'skipped' for value in preceding_regular)
                  and 'completed' not in preceding_regular):
                status = 'blocked'
                status_info = '前序日常均未完成，暂不领取'
            elif any(self.module_results.get(required) != 'completed'
                     and not (required == 'activity_area' and activity_attempted
                              and self.module_results.get(required) == 'failed')
                     for required in self.prerequisites.get(module_id, ())):
                # A selected activity task that exhausted recovery may be
                # skipped; an unselected prerequisite still cannot start combat.
                status = 'blocked'
            else:
                if module_id == 'activity_area':
                    activity = self.get_task_by_class(task_class)
                    activity_attempted = activity is not None and any(
                        activity.config.get(key) is True for key, _ in ActivityAreaTask.actions)
                completed, safe_to_continue = self._attempt_module(module_id, option, task_class)
                if module_id == CHECKIN_SCAN_MODULE:
                    child = self.get_task_by_class(task_class)
                    last_result = getattr(child, '_last_checkin_result', None) if child is not None else None
                    raw_info = str(self.info.get(option) or '')
                    has_warnings = bool(
                        (isinstance(last_result, dict) and last_result.get('warnings'))
                        or '警告：' in raw_info
                    )
                    if not safe_to_continue:
                        status = 'blocked'
                        status_info = raw_info or '未完成：无法安全恢复，保留当前页面'
                    elif completed == 'skipped':
                        status = 'skipped'
                        status_info = raw_info or '已扫描活动页，无可领签到项'
                        if has_warnings:
                            self._skip_details[module_id] = status_info
                        else:
                            self._module_details[module_id] = status_info
                    else:
                        status = 'completed'
                        if raw_info:
                            status_info = raw_info
                            self._module_details[module_id] = raw_info
                elif module_id == 'community_daily':
                    raw_info = str(self.info.get(option) or '')
                    if completed == 'skipped':
                        status = 'skipped'
                        status_info = raw_info or '未配置社区账号，跳过'
                        if '警告：' in status_info:
                            self._skip_details[module_id] = status_info
                        else:
                            self._module_details[module_id] = status_info
                    else:
                        status = 'completed'
                        if raw_info:
                            status_info = raw_info
                            self._module_details[module_id] = raw_info
                elif completed == 'skipped':
                    status = 'skipped'
                    status_info = self.info.get(option) or '本次跳过'
                    self._skip_details[module_id] = status_info
                else:
                    status = 'completed' if completed else 'failed'
                    if completed and module_id == 'supplemental_rewards' and self.info.get(option):
                        status_info = self.info[option]
                        self._skip_details[module_id] = status_info
                    if not safe_to_continue:
                        status = 'blocked'
                        status_info = '未完成：无法安全恢复，保留当前页面'
            self.module_results[module_id] = status
            self.info_set(option, status_info or self.status_labels[status])
        return safe_to_continue

    def run(self):
        if self.execute_module() is not True:
            incomplete = self._incomplete_modules()
            if self._account_switch_status == 'failed':
                incomplete.append('自动切换账号')
            raise RuntimeError('日常未完成：' + '、'.join(incomplete))
        total = len(self.account_results)
        incomplete = any(status in ('failed', 'blocked') for status in self.module_results.values())
        if incomplete:
            prefix = ('两个账号流程已结束' if total == 2
                      else f'全部{total}个账号流程已结束' if total > 2
                      else '日常流程已结束')
            self.log_info(prefix + '，部分任务失败或跳过，请查看任务信息', notify=True)
            return
        if any(account['skip_details'] for account in self.account_results):
            self.log_info('日常流程已结束，部分所选项目已跳过，详情见账号记录', notify=True)
            return
        ran_any = (any(status == 'completed' for status in self.module_results.values())
                   or any(account.get('module_details') for account in self.account_results))
        if not ran_any:
            message = '未选择日常模块'
        elif total == 2:
            message = '两个账号的所选日常模块已完成'
        elif total > 2:
            message = f'全部{total}个账号的所选日常模块已完成'
        else:
            message = '所选日常模块已完成'
        self.log_info(message, notify=True)
