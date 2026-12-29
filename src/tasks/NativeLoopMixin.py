"""The native saved-queue loop, independent of the legacy daily scheduler.

Compose with BaseGfTask and call run_native_loop for the independent task.
auto_loop retains the legacy config switch; gongongqu is its diagnostic alias.
"""

import re
import time

from src.tasks.FixedText import fixed_pattern, fixed_text_matches, normalize_text
from src.tasks.LocalOcr import enlarged_region
from src.tasks.PopupRecoveryMixin import PopupRecoveryMixin
from src.tasks.NativeLoopProgress import NativeLoopProgressTracker


class NativeLoopMixin:
    # These bound loss of recognizable state, not the game's combat duration.
    loop_unknown_seconds = 660
    loop_unknown_frames = 600
    loop_result_seconds = 120
    loop_result_checks = 120
    loop_result_title_region = (0.35, 0.02, 0.65, 0.13)
    loop_result_confirm_region = (0.38, 0.86, 0.64, 0.97)
    # Navigation's bottom row shifts horizontally with the viewport layout.
    # The legacy _claim rectangle is narrower than the real 委托 OCR box at
    # 1918x1007 (1393..1448 versus an area ending at 1438). Use its row, then
    # require a unique live text target; this is never a coordinate click.
    loop_commission_entry_region = (0.50, 0.80, 0.90, 1.0)
    loop_commission_tabs_region = (0.45, 0.0, 0.95, 0.14)
    loop_periodic_sidebar_region = (0.0, 0.08, 0.25, 0.65)

    def _loop_failed(self, reason):
        self.info_set('自主循环', '未完成：' + reason)
        self.log_error(f'自主循环：{reason}')
        self.screenshot('daily_自主循环_failed')
        return False

    def gongongqu(self):
        """Compatibility entry for the diagnostic runner's existing whitelist."""
        return self.auto_loop()

    def _loop_reset_recovery(self):
        self._loop_notice_attempts = 0
        self._loop_reentries = 0
        self._loop_reentry = None

    def _loop_read_screen(self, deadline, *, allow_reentry=True):
        if '_loop_notice_attempts' not in self.__dict__:
            self._loop_reset_recovery()
        for _ in range(PopupRecoveryMixin.popup_recovery_limit + 7):
            if time.monotonic() >= deadline:
                return None
            self.next_frame()
            boxes = self.ocr(log=True) or []
            # The game handles combat and its own popups during the queue.
            # Never dismiss a background notice or send ESC over this status.
            if self._loop_is_running(boxes):
                self._native_loop_phase = 'active'
                self._loop_reentry = None
                return boxes
            if self._loop_end_title(boxes):
                self._native_loop_phase = 'result'
            if time.monotonic() >= deadline:
                return None
            if not PopupRecoveryMixin.has_recovery_popup(self, boxes):
                recovery = self._loop_reenter_after_popup(boxes, deadline) if allow_reentry else False
                if recovery is None:
                    return None
                if recovery:
                    self.sleep(0.3)
                    continue
                return boxes
            # Recovery counts belong to this invocation, independently of the
            # renewable monitoring deadline and the result cleanup deadline.
            if self._loop_notice_attempts >= PopupRecoveryMixin.popup_recovery_limit:
                return None
            if not PopupRecoveryMixin.dismiss_popup_step(
                    self, boxes, attempt=self._loop_notice_attempts, allow_blank=True):
                return None
            if self._loop_notice_attempts >= PopupRecoveryMixin.popup_blank_rounds:
                # Repeated notices during the same route do not renew its
                # click allowance. A newly observed loop page ends the route.
                if self._loop_reentry is None:
                    self._loop_reentry = {'attempts': {}, 'counted': False}
            self._loop_notice_attempts += 1
        return None

    def _loop_reenter_after_popup(self, boxes, deadline):
        """Restore navigation only; starting/finished business state stays in the caller."""
        route = self.__dict__.get('_loop_reentry')
        if route is None:
            return False
        if self._loop_end_title(boxes) or self._loop_is_running(boxes):
            self._loop_reentry = None
            return False
        if self._loop_entry_animation(boxes):
            return True
        if (self.find_boxes(boxes, fixed_pattern('自主循环'), self.box.top)
                or self.find_boxes(boxes, fixed_pattern('开始循环', '确认排序'))):
            self._loop_reentry = None
            return False
        if self.find_boxes(boxes, fixed_pattern('每日订单', '日活跃', '日活跃度')):
            if (self._loop_on_other_commission_tab(boxes)
                    and self.find_boxes(boxes, fixed_pattern('每日订单'), self._loop_commission_tabs_area())):
                step, pattern, area = 'daily_tab', '每日订单', self._loop_commission_tabs_area()
            else:
                step, pattern, area = 'loop', '自主循环', self.box.bottom_left
        elif self.find_boxes(boxes, fixed_pattern('委托'), self._loop_commission_area()):
            step, pattern, area = 'commission', '委托', self._loop_commission_area()
        else:
            return False
        if not self.find_boxes(boxes, fixed_pattern(pattern), area):
            return True
        if not route['counted']:
            if self._loop_reentries >= 3:
                return None
            self._loop_reentries += 1
            route['counted'] = True
        if not self._loop_click_entry(boxes, step, pattern, area, deadline, route['attempts']):
            return None
        return True

    def _loop_entry_animation(self, boxes):
        """A loading/upgrade overlay cannot authorize a background entry."""
        return bool(self.find_boxes(boxes, re.compile(
            r'资源加载中|正在加载|加载中|连接中|等级提升|契合度提升')))

    def _loop_commission_area(self):
        return self.box_of_screen(*self.loop_commission_entry_region)

    def _loop_commission_tabs_area(self):
        return self.box_of_screen(*self.loop_commission_tabs_region)

    def _loop_on_other_commission_tab(self, boxes):
        """True when 委托 opened on 周期订单 / another tab instead of 每日订单."""
        if self.find_boxes(boxes, fixed_pattern('自主循环'), self.box.bottom_left):
            return False
        if self.find_boxes(boxes, fixed_pattern('日活跃', '日活跃度', '日活跃度报酬')):
            return False
        if not self.find_boxes(boxes, fixed_pattern('每日订单'), self._loop_commission_tabs_area()):
            return False
        if self.find_boxes(
                boxes,
                fixed_pattern('扩编实练', '首领挑战', '峰值推定', '逸趣导算'),
                self.box_of_screen(*self.loop_periodic_sidebar_region)):
            return True
        return bool(
            self.find_boxes(boxes, fixed_pattern('周期订单'), self._loop_commission_tabs_area())
            and self.find_boxes(boxes, re.compile(r'当期实练奖励|已挑战次数|激化等级|逸趣导算进度|周期指标|危途见证进度|征程丰碑'))
        )

    def _loop_click_entry(self, boxes, step, pattern, area, deadline, attempts):
        """Retry only a currently visible parent-page entry, never loop start."""
        count = attempts.get(step, 0)
        name = {'commission': '委托', 'daily_tab': '每日订单'}.get(step, '自主循环')
        if count >= 4:
            self.log_error('自主循环入口重试4次仍未切页：' + name)
            return False
        self.sleep(0.01)
        if not self._loop_click_unique(
                boxes, fixed_pattern(pattern), deadline, area,
                after_sleep=1.0 if count == 0 else 1.5):
            return False
        attempts[step] = count + 1
        self.log_info(f'自主循环入口：{name}，尝试{count + 1}/4')
        return True

    @staticmethod
    def _is_commission_task_label(box):
        text = normalize_text(getattr(box, 'name', '') or '')
        return bool(re.match(r'^(?:每日|周期)指标[:：]', text) or text == '情报购买')

    def _loop_modal_controls(self, boxes, *extra_labels):
        labels = ('确认', '取消', '确定', '购买', '充值', *extra_labels)
        return [
            box for box in self.find_boxes(boxes, fixed_pattern(*labels))
            if not self._is_commission_task_label(box)
        ]

    def _loop_click_unique(self, boxes, match, deadline, box=None, *, after_sleep=0.5):
        matches = self.find_boxes(boxes, match, box)
        if len(matches) != 1 or time.monotonic() >= deadline:
            return False
        # Never click a page control through a reward or unknown dialog.
        if self.find_boxes(boxes, fixed_pattern('点击空白处关闭', '点击屏幕任意位置继续',
                                                '点击任意位置继续', '获得道具', '获得奖励')):
            return False
        controls = self._loop_modal_controls(boxes)
        if fixed_text_matches(matches[0].name, '确认排序'):
            # Sorting contains “确认”, but is a page action, not a modal OK.
            if any(control is not matches[0] for control in controls):
                return False
        elif controls and not fixed_text_matches(matches[0].name, '确认'):
            return False
        if fixed_text_matches(matches[0].name, '开始循环'):
            # The click may reach the game before the backend raises. Mark
            # ownership before sending it, never after the click returns.
            self._native_loop_phase = 'active'
        self.click(matches[0], after_sleep=after_sleep)
        return True

    def _loop_end_title(self, boxes):
        # The header ROI supplies the context; OCR decoration and merged
        # reward captions do not change the fixed title's meaning.
        titles = []
        area = self.box_of_screen(*self.loop_result_title_region)
        for box in area.in_boundary(boxes):
            title = normalize_text(box.name)
            if (fixed_text_matches(title, '循环结束')
                    and not re.search(r'(?:未|是否).*循环结束|循环结束.*失败', title)):
                titles.append(box)
        return len(titles) == 1

    def _loop_result_boxes(self, boxes, deadline):
        """Supplement missing result controls from this same frame only."""
        result = list(boxes)
        if not self._loop_end_title(result):
            local = enlarged_region(self, self.loop_result_title_region)
            if time.monotonic() >= deadline:
                return None
            if self._loop_end_title(local):
                result.extend(local)
        area = self.box_of_screen(*self.loop_result_confirm_region)
        if not self.find_boxes(result, fixed_pattern('确认'), area):
            local = enlarged_region(self, self.loop_result_confirm_region)
            if time.monotonic() >= deadline:
                return None
            # Keep all original OCR, including any foreground cancel/payment
            # controls. A crop must not erase evidence of another dialog.
            result.extend(self.find_boxes(local, fixed_pattern('确认'), area))
        return result

    def _loop_is_running(self, boxes):
        # Search the whole screen; moving decoration and merged OCR labels
        # must not turn a valid long boss fight into a lost-state timeout.
        return any(fixed_text_matches(box.name, '循环进行中') for box in boxes)

    def _loop_finish_results(self, *, allow_reentry=True):
        """Recheck results; None means a running overlay returned, so keep waiting."""
        fail = lambda reason: self._loop_failed(reason)
        deadline = time.monotonic() + self.loop_result_seconds
        confirm_area = self.box_of_screen(*self.loop_result_confirm_region)
        confirm_attempts = closed_frames = 0
        input_recovery_attempted = False
        # Every iteration waits >=1s (also after clicking), so the frame guard
        # cannot exhaust the two-minute budget after just a few seconds.
        for attempt in range(self.loop_result_checks):
            boxes = self._loop_read_screen(deadline, allow_reentry=allow_reentry)
            if boxes is None:
                return fail('循环结束结果确认超时')
            if self._loop_is_running(boxes):
                self._native_loop_phase = 'active'
                return None
            boxes = self._loop_result_boxes(boxes, deadline)
            if boxes is None or time.monotonic() >= deadline:
                return fail('循环结束结果确认超时')
            if self._loop_end_title(boxes):
                self._native_loop_phase = 'result'
                closed_frames = 0
                if self.find_boxes(boxes, re.compile(r'购买|充值|支付|消耗.*晶条|取消|确定')):
                    return fail('循环结束页面存在消费提示或未知弹窗，停止确认')
                confirms = self.find_boxes(boxes, fixed_pattern('确认'))
                if len(confirms) > 1:
                    return fail('循环结束确认按钮不唯一或存在未知浮层')
                if self.find_boxes(boxes, fixed_pattern('确认'), confirm_area):
                    if confirm_attempts == 3 and not input_recovery_attempted:
                        # Capture the still-open page before another click.
                        # A subsequent minimize/pause may prevent the timeout
                        # screenshot, so retain evidence during recovery too.
                        self.screenshot('loop_result_unclosed_after_3_clicks')
                        self.log_info('循环结果三次点击后仍未关闭，已保留现场并继续重试')
                        input_recovery_attempted = True
                        backend = getattr(self.executor, 'interaction', None)
                        recover = getattr(backend, 'recover_stalled_menu', None)
                        if callable(recover):
                            self.sleep(0.01)  # Check pause/cancellation before input recovery.
                            if time.monotonic() >= deadline:
                                return fail('循环结束结果确认超时')
                            if recover() is not True:
                                return fail('循环结果输入状态恢复未完成')
                            self.log_info('已重置游戏窗口的菜单输入状态，重新识别结果页')
                            self.sleep(0.3)
                            # Focus/key cleanup may change the visible page.
                            # Never click coordinates from before the reset.
                            continue
                    self.sleep(0.01)
                    if not self._loop_click_unique(
                            boxes, fixed_pattern('确认'), deadline, confirm_area,
                            after_sleep=1.0 if confirm_attempts == 0 else 1.5):
                        return fail('循环结束确认按钮不唯一或存在未知浮层')
                    confirm_attempts += 1
                    self.info_set('自主循环', f'循环已结束，确认结果第{confirm_attempts}次，等待关闭')
                    continue
            elif confirm_attempts:
                # One missed header OCR cannot turn an unclosed result into
                # permission to send navigation inputs through it.
                if self.find_boxes(boxes, fixed_pattern('确认'), confirm_area):
                    closed_frames = 0
                else:
                    closed_frames += 1
                if closed_frames >= 2:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return fail('循环结果关闭超时')
                    if self.ensure_main(time_out=min(60, remaining)) is not True:
                        return fail('循环结束后未确认回到导航页，暂不执行后续任务')
                    if time.monotonic() >= deadline:
                        return fail('循环结束回主页超时')
                    self._native_loop_phase = 'idle'
                    self.info_set('自主循环', '已确认循环结束并回到主页')
                    return True
            if attempt % 10 == 0:
                self.info_set('自主循环', '循环结果确认中，持续复查标题和底部确认按钮')
            self.sleep(1)
        return fail('循环结束结果确认超时，未确认关闭结果并返回导航页')

    def _loop_open_page(self, deadline):
        """Keep a current loop/commission page; recover home only if unknown."""
        recovered = False
        attempts = {}
        for attempt in range(40):
            boxes = self._loop_read_screen(deadline)
            if boxes is None:
                return None
            if self._loop_end_title(boxes) or self._loop_is_running(boxes):
                return boxes
            if self._loop_entry_animation(boxes):
                self.sleep(0.3)
                continue
            if (self.find_boxes(boxes, fixed_pattern('开始循环', '确认排序'))
                    or self.find_boxes(boxes, fixed_pattern('自主循环'), self.box.top)):
                return boxes
            if self.find_boxes(boxes, fixed_pattern('每日订单', '日活跃', '日活跃度')):
                # The commission header can appear before its bottom controls.
                # If the game remembered the 周期订单 tab from weekly tasks, switch
                # back to 每日订单 so the lower-left 自主循环 button becomes visible.
                if self.find_boxes(
                        boxes, fixed_pattern('自主循环'), self.box.bottom_left):
                    if not self._loop_click_entry(
                            boxes, 'loop', '自主循环', self.box.bottom_left, deadline, attempts):
                        return None
                elif self._loop_on_other_commission_tab(boxes):
                    if not self._loop_click_entry(
                            boxes, 'daily_tab', '每日订单', self._loop_commission_tabs_area(), deadline, attempts):
                        return None
            elif self.find_boxes(boxes, fixed_pattern('委托'), self._loop_commission_area()):
                if not self._loop_click_entry(
                        boxes, 'commission', '委托', self._loop_commission_area(), deadline, attempts):
                    return None
            elif attempt >= 3 and not (recovered or attempts):
                if self._loop_modal_controls(
                        boxes, '点击空白处关闭', '获得道具', '获得奖励'):
                    return None
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self.ensure_main(time_out=min(30, remaining))
                recovered = True
            self.sleep(0.3)
        return None

    def auto_loop(self):
        """Compatibility entry preserving the legacy daily-task switch."""
        if not self.config.get('自主循环'):
            self.info_set('自主循环', '按配置跳过')
            return True
        return self.run_native_loop()

    def try_resume_native_loop(self):
        """Read the current page; None means no existing loop was observed.

        A recognized running/result page is handled without opening another
        page or authorizing a new loop. Reuse this fresh read in the core.
        """
        self._native_loop_phase = 'entry'
        self._loop_reset_recovery()
        deadline = time.monotonic() + 660
        boxes = self._loop_read_screen(deadline, allow_reentry=False)
        if boxes is None:
            return self._loop_failed('识别当前自主循环状态超时')
        if not (self._loop_end_title(boxes) or self._loop_is_running(boxes)):
            return None
        self.info_set('current_task', 'auto_loop')
        return self._run_native_loop_from_screen(boxes, deadline, resume_only=True)

    def run_native_loop(self, *, resume_only=False):
        """Run the saved queue; resume_only never authorizes navigation/start."""
        self.info_set('current_task', 'auto_loop')
        self._native_loop_phase = 'entry'
        self._loop_reset_recovery()
        deadline = time.monotonic() + 660
        boxes = self._loop_read_screen(deadline, allow_reentry=False) if resume_only else self._loop_open_page(deadline)
        return self._run_native_loop_from_screen(boxes, deadline, resume_only=resume_only)

    def _run_native_loop_from_screen(self, boxes, deadline, *, resume_only=False):
        fail = lambda reason: self._loop_failed(reason)
        if boxes is None:
            return fail('未确认自主循环页面或入口')
        if self._loop_is_running(boxes):
            self._native_loop_phase = 'active'
        elif self._loop_end_title(boxes):
            self._native_loop_phase = 'result'
        # Entry can recognize the current loop page without ensure_main. End
        # the shared login phase here so the eventual result return does not
        # spend a still-unused entry probe on an already logged-in session.
        if (self._loop_is_running(boxes) or self._loop_end_title(boxes)
                or self.find_boxes(boxes, fixed_pattern('开始循环', '确认排序'))
                or self.find_boxes(boxes, fixed_pattern('自主循环'), self.box.top)):
            self._home_finish_login_entry()
        monitoring = self._loop_is_running(boxes)
        if not monitoring and self._loop_end_title(boxes):
            result = self._loop_finish_results(allow_reentry=not resume_only)
            if result is not None:
                return result
            monitoring = True
        if resume_only and not monitoring:
            return fail('当前页面已不是循环进行中或循环结束，未重新启动')
        sorted_once = started = False
        for attempt in range(20):
            if monitoring:
                break
            if attempt:
                boxes = self._loop_read_screen(deadline)
            if boxes is None:
                return fail('等待开始循环超时')
            if self._loop_is_running(boxes):
                self._native_loop_phase = 'active'
                monitoring = True
                break
            if self._loop_end_title(boxes):
                self._native_loop_phase = 'result'
                result = self._loop_finish_results(allow_reentry=not resume_only)
                if result is not None:
                    return result
                monitoring = True
                break
            if self.find_boxes(boxes, fixed_pattern('确认排序')):
                # Only accept an already visible first-use sorting page.
                # Do not open sorting, alter the queue or repeat confirmation.
                if not sorted_once:
                    if not self._loop_click_unique(boxes, fixed_pattern('确认排序'), deadline):
                        return fail('确认排序按钮不唯一或存在未知弹窗')
                    sorted_once = True
            elif self.find_boxes(boxes, fixed_pattern('开始循环')):
                if not self._loop_click_unique(
                        boxes, fixed_pattern('开始循环'), deadline, self.box.bottom_left):
                    return fail('开始循环按钮不唯一、位置未知或存在弹窗')
                started = True
                break
            self.sleep(0.3)
        if not (started or monitoring):
            return fail('没有观察到开始循环按钮，不重复确认排序')

        confirmed = False
        allow_start_confirmation = started
        unknown_deadline = time.monotonic() + self.loop_unknown_seconds
        unknown_frames = attempt = 0
        progress = NativeLoopProgressTracker()
        # The game owns dispatch/rewards/combat. Do not send inputs to those
        # tasks or restart the loop while waiting for its explicit end summary.
        while unknown_frames < self.loop_unknown_frames:
            # Capture/recovery has its own bounded budget. A previous game's
            # total duration cannot prevent reading its next running/end frame.
            deadline = time.monotonic() + 60
            boxes = self._loop_read_screen(deadline, allow_reentry=not resume_only)
            if boxes is None:
                return fail('读取自主循环状态超时或弹窗恢复耗尽')
            if self._loop_is_running(boxes):
                self._native_loop_phase = 'active'
                allow_start_confirmation = False
                observed_at = time.monotonic()
                unknown_deadline = observed_at + self.loop_unknown_seconds
                unknown_frames = 0
                if progress.due(observed_at):
                    sampled_frame = self.frame
                    if progress.observe(sampled_frame, boxes, time.monotonic()):
                        self.log_error(f'自主循环停滞检测：{progress.evidence}')
                        return fail('连续5分钟画面相似度超过90%，全部数字及其位置未变，疑似卡死；未退出游戏循环')
                self.info_set('自主循环', '循环进行中，等待游戏完成')
                self.sleep(1)
                continue
            if self._loop_end_title(boxes):
                self._native_loop_phase = 'result'
                progress.reset()
                result = self._loop_finish_results(allow_reentry=not resume_only)
                if result is not None:
                    return result
                allow_start_confirmation = False
                unknown_deadline = time.monotonic() + self.loop_unknown_seconds
                unknown_frames = 0
                self.sleep(1)
                continue
            progress.reset()
            unknown_frames += 1
            if time.monotonic() >= unknown_deadline:
                return fail('长时间未识别到循环进行中或循环结束')
            loop_page = self.find_boxes(boxes, fixed_pattern('自主循环', '开始循环'))
            confirms = self.find_boxes(boxes, fixed_pattern('确认'), self.box.center)
            if allow_start_confirmation and not confirmed and attempt < 20 and loop_page and confirms:
                if self.find_boxes(boxes, re.compile(r'坍塌晶条|购买|充值')):
                    return fail('循环启动确认含消费提示，停止确认')
                if not self._loop_click_unique(boxes, fixed_pattern('确认'), deadline, self.box.center):
                    return fail('循环启动确认按钮不唯一或存在未知浮层')
                confirmed = True
            attempt += 1
            self.sleep(1)
        return fail('连续未识别到循环进行中或循环结束，达到状态检测次数上限')
