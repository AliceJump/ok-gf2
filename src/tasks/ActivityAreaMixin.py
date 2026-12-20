"""Activity-area actions shared by the task UI and the legacy daily task.

Compose with FoodStatusMixin, CultivationMixin, ActivityRewardMixin and
BaseGfTask. ActivityAreaTask overrides legacy movement with corner navigation;
this mixin does not define the new task's UI settings.
"""

import re
from src.tasks.FixedText import fixed_pattern

from ok.task.exceptions import FinishedException, TaskDisabledException

from src.core.exceptions import SessionStopException
from src.tasks.BaseGfTask import parse_time_option
from src.tasks.FoodStatusMixin import FOOD_OVERWRITE_PATTERN, RETURN_COOKING_PATTERN
from src.tasks.TeaPreparation import ensure_tea_available


class ActivityAreaMixin:
    activity_area_ids = ('tea', 'meal', 'cultivation', 'leisure')

    def _tea_walk_option(self):
        return self.config.get('喝水')

    def _meal_walk_option(self):
        return self.config.get('吃饭')

    def go_drink(self, after_sleep=None):
        # Legacy callers also invoke this helper on duck-typed task objects.
        read_option = getattr(self, '_tea_walk_option', None)
        down_times = parse_time_option(read_option() if read_option else self.config.get('喝水'))
        self.press_keys_sequence(['a', 'w', 'd'], down_times, sleep_between=0.5)
        if after_sleep and after_sleep > 0:
            self.sleep(after_sleep)

    def go_eat(self, after_sleep=None):
        read_option = getattr(self, '_meal_walk_option', None)
        down_time = float(read_option() if read_option else self.config.get('吃饭'))
        self.press_keys_sequence(['s', 'd'], [down_time, 0], sleep_between=1)
        if after_sleep and after_sleep > 0:
            self.sleep(after_sleep)

    def _handle_food_overwrite_dialog(self, boxes, *, is_drink, payment_match):
        """Handle active buff overwrite modal: cancel for drink (done), confirm for meal."""
        dialog_region = (.20, .20, .80, .80)
        if not self._food_find(boxes, FOOD_OVERWRITE_PATTERN, dialog_region):
            return None
        if self._food_find(boxes, payment_match, dialog_region):
            return 'failed'
        button_label = '取消' if is_drink else '确认'
        buttons = self._food_find(boxes, fixed_pattern(button_label), dialog_region)
        if len(buttons) != 1:
            return 'failed'
        self.click(buttons[0], after_sleep=0.6)
        for _ in range(5):
            self.next_frame()
            after_boxes = self.ocr() or []
            if not self._food_find(after_boxes, FOOD_OVERWRITE_PATTERN, dialog_region):
                return 'done' if is_drink else 'confirmed'
            self.sleep(0.4)
        return 'failed'

    def _recover_cooking_failure(self, *, can_retry):
        """Click 返回烹饪 to retry in place, or 确认 to exit cleanly back to world."""
        bottom_region = (.15, .60, .85, .98)
        if can_retry:
            for _ in range(3):
                self.next_frame()
                boxes = self.ocr() or []
                retry_buttons = self._food_find(boxes, RETURN_COOKING_PATTERN, bottom_region)
                if retry_buttons:
                    self.click(retry_buttons[0], after_sleep=1.0)
                for _ in range(5):
                    self.next_frame()
                    check_boxes = self.ocr() or []
                    if not self._food_find(check_boxes, RETURN_COOKING_PATTERN, bottom_region):
                        if self._food_find(check_boxes, fixed_pattern('下一步'), (.5, .5, 1, 1)):
                            return 'retry'
                        break
                    self.sleep(0.4)
            self.log_error('美味烹调：点击返回烹饪后未回到配方页，尝试退出结果页')
        for _ in range(3):
            if self.is_free_layer(time_out=1):
                return 'exited'
            self.next_frame()
            boxes = self.ocr() or []
            if not self._food_find(boxes, RETURN_COOKING_PATTERN, bottom_region):
                if self.is_free_layer(time_out=2):
                    return 'exited'
                continue
            confirms = self._food_find(boxes, fixed_pattern('确认'), bottom_region)
            if len(confirms) == 1:
                self.click(confirms[0], after_sleep=1.0)
            if self.is_free_layer(time_out=3):
                return 'exited'
        return 'blocked'

    def _click_activity_prompt_row(self, prompt):
        """Click an unselected activity-layer F prompt row with bounded Alt ownership."""
        backend = getattr(getattr(self, 'executor', None), 'interaction', None)
        hwnd_window = getattr(backend, 'hwnd_window', None)
        is_fg_fn = getattr(hwnd_window, 'is_foreground', None)
        is_foreground = bool(is_fg_fn()) if callable(is_fg_fn) else False
        if is_foreground and callable(getattr(self, 'send_key_down', None)) and callable(getattr(self, 'send_key_up', None)):
            self.send_key_down('alt')
            try:
                self.sleep(0.12)
                self.click(prompt, after_sleep=0.5)
            finally:
                self.send_key_up('alt')
        else:
            # In background mode inside activity_input_scope, Gf2Interaction holds
            # game-window Alt automatically during activation and releases it on exit.
            self.click(prompt, after_sleep=0.5)

    def _activate_food_station(self, station):
        """Press F normally, or select the target row first in a stacked F prompt list.

        When an event/furniture interaction (such as 「半夏衔雾」) shares the table
        with 「美味烹调」 and takes row 1 with [F], never blindly press F. Try bounded
        wheel scrolling first (stopping immediately if [F] does not move), then fall
        back to clicking the verified target prompt row. Normal single-row prompts
        keep the exact original send_key('f') path with zero extra actions.
        """
        stacked_finder = getattr(self, '_activity_nav_stacked_station', None)
        at_finder = getattr(self, '_activity_nav_at_station', None)
        if not (callable(stacked_finder) and callable(at_finder)):
            self.send_key('f', after_sleep=0.5)
            return True
        boxes = self.ocr() or []
        if at_finder(boxes, station):
            self.send_key('f', after_sleep=0.5)
            return True
        stacked = stacked_finder(boxes, station)
        if stacked is None:
            self.send_key('f', after_sleep=0.5)
            return True
        prompt, active = stacked
        self.info_set(station, '检测到多行交互列表，正在切换至目标交互项')
        scroll_fn = getattr(self, 'scroll_relative', None)
        if callable(scroll_fn):
            for _ in range(3):
                prev_active_y = (active.y + active.height / 2) / self.height
                prompt_x = min(max((prompt.x + prompt.width / 2) / self.width, 0.5), 0.9)
                prompt_y = min(max((prompt.y + prompt.height / 2) / self.height, 0.25), 0.8)
                step = -1 if prompt_y > prev_active_y else 1
                try:
                    scroll_fn(prompt_x, prompt_y, step)
                except (TaskDisabledException, FinishedException, SessionStopException):
                    raise
                except Exception as error:
                    log_info = getattr(self, 'log_info', None)
                    if callable(log_info):
                        log_info(f'{station}：多行交互滚轮切换未完成（{error}），改用点击目标行')
                    break
                self.sleep(0.25)
                self.next_frame()
                boxes = self.ocr() or []
                if at_finder(boxes, station):
                    self.send_key('f', after_sleep=0.5)
                    return True
                next_stacked = stacked_finder(boxes, station)
                if next_stacked is None:
                    is_world = getattr(self, '_activity_nav_is_world', None)
                    return bool(callable(is_world) and not is_world(boxes))
                prompt, active = next_stacked
                new_active_y = (active.y + active.height / 2) / self.height
                if abs(new_active_y - prev_active_y) < 0.02:
                    # Wheel did not move [F] highlight in this scene; stop scrolling immediately.
                    break
        # Fallback: click the verified target prompt row directly (never press F on the wrong row).
        self._click_activity_prompt_row(prompt)
        self.next_frame()
        after_boxes = self.ocr() or []
        if at_finder(after_boxes, station):
            self.send_key('f', after_sleep=0.5)
            return True
        is_world = getattr(self, '_activity_nav_is_world', None)
        return bool(callable(is_world) and not is_world(after_boxes))

    def do_food_flow(
            self,
            *,
            enter_func,
            entry_match,
            main_btn,
            second_btn,
            skip_end_match,
            need_extra_confirm=False,
            need_again_test=False
    ):
        is_drink = main_btn == '制作'
        # Read today's actual HUD before any navigation. The PC meal prompt
        # has no 0/1 counter; only a positive inactive HUD sample authorizes it.
        status = 'unknown' if self.is_adb() else self.food_daily_status(is_drink=is_drink)
        if status == 'done':
            return True
        if status == 'failed':
            return False
        # New modules return an explicit navigation result. Legacy calibrated
        # helpers return None; their existing prompt verification still applies.
        if enter_func(after_sleep=1) is False:
            return False
        if not self.is_adb() and not is_drink and status != 'available':
            # An NPC can hide the cutlery while we are still in the world.
            # Moving to the meal station is safe, but an unreadable HUD never
            # authorizes F or a meal. Recheck after that actual position reset.
            status = self.food_daily_status(is_drink=False)
            if status == 'done':
                return True
            if status != 'available':
                return False
        close_match = fixed_pattern('点击空白处关闭', '点击屏幕任意位置继续', '点击任意位置继续')
        payment_match = re.compile(r'购买|支付|需支付|需要消耗|本次消耗|是否消耗|是否花费|坍塌晶条')
        times = 2 if need_again_test else 1
        attempt = 0
        cooking_failures = 0
        retry_cooking = False
        try:
            while attempt < times or retry_cooking:
                if retry_cooking:
                    # Returned directly to recipe menu via 返回烹饪; do not walk or press F again.
                    retry_cooking = False
                else:
                    attempt += 1
                    self.next_frame()
                    result = self.wait_ocr(match=entry_match, time_out=3, raise_if_not_found=False)
                    if not result:
                        return False
                    if is_drink and not self.is_adb():
                        # Unlike meals, the observed tea prompt really has a daily
                        # counter. A missing blue HUD alone does not authorize drinking.
                        counters = []
                        for prompt in result:
                            match = re.fullmatch(r'茶歇一刻([01])/1', re.sub(r'\s+', '', prompt.name or ''))
                            if match:
                                counters.append(int(match[1]))
                        if counters == [1]:
                            return self.food_daily_status(is_drink=True) == 'done'
                        if counters != [0]:
                            return False
                    if self.is_adb():
                        self.click_with_key('alt', result)
                    else:
                        station_name = '茶歇一刻' if is_drink else '美味烹调'
                        if getattr(self, '_activity_nav_last_arrived_stacked', None) == station_name:
                            activate = getattr(self, '_activate_food_station', None)
                            activated = (
                                activate(station_name)
                                if callable(activate)
                                else ActivityAreaMixin._activate_food_station(self, station_name)
                            )
                            if not activated:
                                return False
                        else:
                            self.send_key('f', after_sleep=0.5)
                    self.next_frame()
                    # SDK timeout=0 means its default ten-second wait. Payment absence
                    # is checked immediately on this fresh frame, not by waiting out it.
                    if self._food_find(self.ocr() or [], payment_match):
                        return False
                    # Tea also exposes the observed explicit used-today menu label.
                    if is_drink and self.wait_ocr(match='今日已饮用', time_out=2, raise_if_not_found=False):
                        return self.is_adb() or (self.return_to_activity_world()
                                                 and self.food_daily_status(is_drink=True) == 'done')
                    if is_drink and not self.is_adb() and not ensure_tea_available(self):
                        return False
                    if not is_drink:
                        # Observed PC menu: the bottom text is a description, not a
                        # button. Verify the regular-dish menu and read it without
                        # clicking; only the actual "下一步" control advances.
                        if not self.wait_ocr(match=fixed_pattern('常规菜品'), box=self.box.top,
                                             time_out=3, raise_if_not_found=False):
                            return False
                        if not self.wait_ocr(
                                match=re.compile(r'常规菜品\s*每日首次免费\s*[，,]\s*与自研菜品效果不叠加'),
                                box=self.box.bottom, time_out=3, raise_if_not_found=False):
                            return False
                if not self.wait_click_ocr(match=main_btn, box=self.box.bottom_right,
                                           time_out=10, raise_if_not_found=False):
                    if attempt < times:
                        self.back(after_sleep=1)
                        if self.is_free_layer(time_out=5):
                            continue
                    return False
                self.next_frame()
                post_main_boxes = self.ocr() or []
                if self._food_find(post_main_boxes, payment_match):
                    return False
                overwrite_handler = getattr(self, '_handle_food_overwrite_dialog', None)
                overwrite = (
                    overwrite_handler(post_main_boxes, is_drink=is_drink, payment_match=payment_match)
                    if callable(overwrite_handler)
                    else ActivityAreaMixin._handle_food_overwrite_dialog(
                        self, post_main_boxes, is_drink=is_drink, payment_match=payment_match
                    )
                )
                if overwrite == 'failed':
                    return False
                if overwrite == 'done':
                    log_info = getattr(self, 'log_info', None)
                    if callable(log_info):
                        log_info('茶歇一刻：同名饮品增益已生效，取消重复制作')
                    return self.is_adb() or (self.return_to_activity_world()
                                             and self.food_daily_status(is_drink=True) == 'done')
                if not is_drink and not self.wait_ocr(match=re.compile(r'(?:02\s*)?邀请人形'),
                                                      box=self.box.top, time_out=3,
                                                      raise_if_not_found=False):
                    return False
                if not self.wait_click_ocr(match=second_btn, time_out=3, after_sleep=2,
                                           raise_if_not_found=False):
                    return False
                # PC meals animate immediately after 确认邀请. The retained
                # need_extra_confirm argument does not authorize a payment modal.
                finish = self._food_finish_result(is_drink=is_drink)
                if finish == 'retry_cooking' and not is_drink:
                    cooking_failures += 1
                    log_info = getattr(self, 'log_info', None)
                    if callable(log_info):
                        log_info(f'美味烹调失败，第 {cooking_failures}/3 次')
                    recover = getattr(self, '_recover_cooking_failure', None)
                    outcome = (
                        recover(can_retry=cooking_failures < 3)
                        if callable(recover)
                        else ActivityAreaMixin._recover_cooking_failure(self, can_retry=cooking_failures < 3)
                    )
                    if outcome == 'retry':
                        retry_cooking = True
                        continue
                    return False
                if not finish:
                    return False
                # Closing the result is a separate state. A missing control or an
                # unknown page must not become a successful meal/drink result.
                for popup_count in range(4):
                    self.next_frame()
                    popup = self.wait_ocr(match=close_match, box=self.box.bottom,
                                          time_out=1, raise_if_not_found=False)
                    if popup:
                        if popup_count == 3:
                            return False
                        self.click(popup[0], after_sleep=0.5)
                        continue
                    if self.is_free_layer(time_out=5):
                        return self.is_adb() or self.food_daily_status(is_drink=is_drink) == 'done'
                    if is_drink and self.wait_ocr(match='今日已饮用', time_out=2,
                                                  raise_if_not_found=False):
                        return self.is_adb() or (self.return_to_activity_world()
                                                 and self.food_daily_status(is_drink=True) == 'done')
                    return False
            return False
        finally:
            self._activity_nav_last_arrived_stacked = None

    def _activity_area_entered(self):
        """Optional task hook after a fresh, verified activity-world entry."""

    def _activity_area_anchor_invalidated(self):
        """Optional task hook when walking or another action changes the anchor."""

    def run_activity_area(self, selected_ids, max_retries=0, *, start_in_world=False):
        """Retry only unfinished actions, with one shared round budget.

        The legacy default makes one visit. New callers may allow up to three
        further rounds. A failed action stays pending for the next round;
        after world recovery, other independent actions still get a turn.
        Only station navigation resets a walking anchor by leaving/reentering.
        Success still requires every selected action and the final exit.
        """
        self.activity_area_retries_exhausted = False
        self._food_dialogue_timed_out = False
        if type(max_retries) is not int or not 0 <= max_retries <= 3:
            raise ValueError('活动区重试次数必须是0至3的整数')
        selected = set(selected_ids)
        if not selected or selected.difference(self.activity_area_ids):
            self.info_set('活动层', '未完成：未选择活动项目或项目标识无效')
            return False
        order = [key for key in self.activity_area_ids if key in selected]
        labels = dict(zip(self.activity_area_ids, ('茶歇一刻', '美味烹调', '栽培浇水', '逸趣导算')))
        self.info_set('current_task', 'activity_area')
        completed_ids = set()
        entered = start_in_world
        self._activity_world_recovery_left = False
        fresh_entry_pending = False
        had_error = False
        rounds_run = 0
        for attempt in range(max_retries + 1):
            self.sleep(0.01)
            rounds_run += 1
            if attempt:
                self.info_set('活动区重试', f'第{attempt}/{max_retries}次，就地恢复，仅补未完成项目')
            current_key = None
            try:
                if entered and getattr(self, '_activity_world_recovery_left', False):
                    # Local ESC may really leave the activity area. Only that
                    # observed transition needs home recovery and a new entry.
                    self._activity_world_recovery_left = False
                    self._activity_area_anchor_invalidated()
                    if self.ensure_main() is False:
                        self.info_set('活动层', '未完成：离开后未确认返回导航')
                        return False
                    entered = False
                    fresh_entry_pending = False
                if not entered:
                    self._activity_recovery_touched = False
                    self._activity_world_recovery_used_input = False
                    if not self.wait_click_ocr(match='活动层', box=self.box.right, time_out=2,
                                               raise_if_not_found=False):
                        self.info_set('活动层', '未完成：未确认活动层入口')
                        continue
                    entered = True
                    self._home_activity_context = True
                    fresh_entry_pending = True
                    ready = self.is_free_layer() and self.return_to_activity_world()
                else:
                    # A failed HUD read, animation or F2 panel is not a reason
                    # to reset the character's position. Recover locally first.
                    ready = self.return_to_activity_world()
                if ready:
                    self._home_activity_context = True
                if ready and fresh_entry_pending:
                    self._activity_area_entered()
                    fresh_entry_pending = False
                pending = [key for key in order if key not in completed_ids]
                for index, key in enumerate(pending):
                    current_key = key
                    if index:
                        ready = self.return_to_activity_world()
                    if not ready:
                        for remaining in pending[index:]:
                            self.info_set(labels[remaining], '未执行：无法确认活动世界，停止后续项目')
                        self.log_error('活动层：未确认活动世界，继续就地恢复')
                        self.screenshot('activity_area_world_failed')
                        break
                    try:
                        if key not in ('tea', 'meal'):
                            self._activity_area_anchor_invalidated()
                        if key == 'tea':
                            completed = self.do_food_flow(
                                enter_func=self.go_drink, entry_match=re.compile('茶歇一刻'),
                                main_btn='制作', second_btn='确认', skip_end_match=['饮品加成'],
                                need_extra_confirm=False)
                        elif key == 'meal':
                            completed = self.do_food_flow(
                                enter_func=self.go_eat, entry_match=re.compile('美味烹调'),
                                main_btn='下一步', second_btn='确认邀请', skip_end_match=['前往战役'],
                                need_extra_confirm=False, need_again_test=True)
                        elif key == 'cultivation':
                            completed = self.daily_cultivation()
                        else:
                            completed = self.collect_activity_leisure_rewards()
                    except (TaskDisabledException, FinishedException, SessionStopException):
                        raise
                    except Exception as error:
                        had_error = True
                        self.info_set(labels[key], '未完成：' + str(error))
                        self.log_error(labels[key] + '异常，恢复活动世界后继续其余项目：' + str(error))
                        # The next item must pass the same world-recovery gate.
                        # Keep this item pending without starving later items.
                        continue
                    if completed is True:
                        completed_ids.add(key)
                        self.info_set(labels[key], '已完成')
                        if key != 'leisure' and 'leisure' in completed_ids:
                            # A later successful retry can earn new leisure
                            # progress after its earlier claim. Recheck at this
                            # round's tail, even on the final allowed round.
                            completed_ids.remove('leisure')
                            pending.append('leisure')
                    else:
                        self.info_set(labels[key], '未完成：未确认操作或奖励结果')
                        self.log_error('活动层 ' + labels[key] + ' 未完成，恢复活动世界后继续其余项目')
                        self.screenshot('activity_area_' + key + '_failed')
            except (TaskDisabledException, FinishedException, SessionStopException):
                raise
            except Exception as error:
                had_error = True
                name = labels[current_key] if current_key else '活动层'
                self.info_set(name, '未完成：' + str(error))
                self.log_error(name + '异常，就地恢复后重试：' + str(error))
                # Completed items and the current location survive retries.
            if len(completed_ids) == len(order):
                break
        # A failed final return never permits the native-loop prerequisite.
        if entered or had_error or max_retries > 0:
            try:
                if self.ensure_main() is False:
                    self.info_set('活动层', '未完成：未确认返回导航')
                    return False
            except (TaskDisabledException, FinishedException, SessionStopException):
                raise
            except Exception as error:
                self.info_set('活动层', '未完成：返回导航失败：' + str(error))
                self.log_error('活动层返回导航失败：' + str(error))
                return False
        all_completed = len(completed_ids) == len(order)
        self.activity_area_retries_exhausted = (
            not all_completed and max_retries > 0 and rounds_run == max_retries + 1)
        if self.activity_area_retries_exhausted:
            self.info_set('活动层', f'未完成：初次尝试及{max_retries}次重试已用尽，跳过未完成项目')
        return all_completed

    def free_time_layer(self):
        self.info_set('current_task', 'free_time_layer')
        results = []
        labels = ('茶歇一刻', '美味烹调', '栽培浇水', '逸趣导算')
        entered = False
        for i, label in enumerate(labels):
            completed = False
            if not entered:
                self.wait_click_ocr(match='活动层', box=self.box.right, time_out=2, raise_if_not_found=True)
                entered = self.is_free_layer() and self.return_to_activity_world()
            if entered:
                if i == 0:
                    completed = self.do_food_flow(
                        enter_func=self.go_drink, entry_match=re.compile('茶歇一刻'),
                        main_btn='制作', second_btn='确认', skip_end_match=['饮品加成'],
                        need_extra_confirm=False)
                elif i == 1:
                    completed = self.do_food_flow(
                        enter_func=self.go_eat, entry_match=re.compile('美味烹调'),
                        main_btn='下一步', second_btn='确认邀请', skip_end_match=['前往战役'],
                        need_extra_confirm=False, need_again_test=True)
                elif i == 2:
                    completed = self.daily_cultivation()
                else:
                    completed = self.collect_activity_leisure_rewards()
            else:
                self.log_error('没检测到稳定的活动层页面')
            completed = completed is True
            results.append(completed)
            self.info_set(label, '已完成' if completed else '未完成：未确认操作或奖励结果')
            if not completed:
                self.log_error(f'活动层 {label} 未完成；保留当前状态供排查')
                self.screenshot('activity_layer_' + str(i) + '_failed')
            # Keep the same activity visit between successful/ordinary failed
            # steps. Home recovery is reserved for an unrecognized panel.
            if i < len(labels) - 1:
                entered = self.return_to_activity_world()
                if not entered:
                    self.ensure_main()
            else:
                self.ensure_main()
        return all(results)
