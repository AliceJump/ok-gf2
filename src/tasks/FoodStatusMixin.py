"""Read the activity HUD's cup/cutlery before moving or preparing food."""

import re
import time

from src.tasks.ActivityFoodHudRecognition import has_food_hud, read_food_hud
from src.tasks.FoodResultRecognition import FOOD_PAYMENT_PATTERN, food_result_control
from src.tasks.FixedText import fixed_pattern, normalize_text
from src.tasks.TeaDialogue import TeaDialogue

from src.tasks.ActivityWorldRecognition import has_activity_world_icons, has_dimmed_activity_world_icons


FOOD_SKIP_BUTTON_PATTERN = re.compile(
    r'^(?!.*(?:自动|是否|确认|确定|不要|不能|不可|无法|禁止|已跳过))'
    r'[^\u3400-\u9fff]*[日口囗工]?[^\u3400-\u9fff]*跳\s*过(?:\s*动\s*画)?[^\u3400-\u9fff]*$'
)
FOOD_AUTO_SKIP_PATTERN = re.compile(
    r'^(?!.*(?:是否|确认|确定|不要|不能|不可|无法|禁止|已跳过))'
    r'[^\u3400-\u9fff]{0,4}自动[^\u3400-\u9fff]{0,4}[工日口囗]?[^\u3400-\u9fff]{0,4}跳过(?:动画)?[^\u3400-\u9fff]{0,4}$'
)
FOOD_AUTO_DIALOGUE_PATTERN = re.compile(
    r'^(?!.*(?:是否|确认|确定|不要|不能|不可|无法|禁止|已跳过))'
    r'[^\u3400-\u9fff]{0,4}自动'
    r'(?:[^\u3400-\u9fff]{0,4}[工日口囗]?[^\u3400-\u9fff]{0,4}跳过(?:动画)?)?[^\u3400-\u9fff]{0,4}$'
)
FOOD_SKIP_TEXT_REGION = (.94, .012, .992, .075)
FOOD_SKIP_FALLBACK_REGION = (.88, .012, .995, .075)
FOOD_MEAL_CHOICE_NUMBERS_REGION = (.62, .50, .71, .83)
FOOD_OVERWRITE_PATTERN = re.compile(
    r'同名(?:菜品|饮品)已生效|覆\s*盖\s*已\s*生\s*效(?:菜品|饮品)|当前已有.+?生效中.*确认更换'
)
RETURN_COOKING_PATTERN = fixed_pattern('返回烹饪')




class FoodStatusMixin:
    def _food_find(self, boxes, pattern, region=(0, 0, 1, 1)):
        found = []
        for box in boxes:
            x = (box.x + box.width / 2) / self.width
            y = (box.y + box.height / 2) / self.height
            if (region[0] <= x <= region[2] and region[1] <= y <= region[3]
                    and re.search(pattern, normalize_text(box.name))):
                found.append(box)
        return found

    def _food_dialogue_skip_in_region(self, region):
        frame = getattr(self, 'frame', None)
        if frame is None:
            return None
        crop = self.ocr(*region, frame=frame) or []
        targets = self._food_find(crop, FOOD_SKIP_BUTTON_PATTERN, region)
        return targets[0] if len(targets) == 1 else None

    def _food_dialogue_skip(self, boxes):
        """PP-OCRv6 can merge the two adjacent 自动 / 跳过 controls (or prefix ⟳ as C/O)."""
        buttons = self._food_find(boxes, FOOD_SKIP_BUTTON_PATTERN, (.8, 0, 1, .15))
        if buttons:
            return buttons[0] if len(buttons) == 1 else None
        merged = self._food_find(boxes, FOOD_AUTO_SKIP_PATTERN, (.85, .01, .95, .08))
        if len(merged) != 1:
            return None
        # In 1918x1053 and 3838x2133 tea/meal captures the joined box spans x≈0.85..0.98.
        # Its centre is between controls. Re-read just the text to the right
        # of the skip icon on this same frame, never click the combined box.
        row = merged[0]
        if row.x > .90 * self.width or row.x + row.width < .96 * self.width:
            return None
        return FoodStatusMixin._food_dialogue_skip_in_region(self, FOOD_SKIP_TEXT_REGION)

    def _food_meal_skip_fallback(self, boxes):
        """Re-read the top-right skip strip on the same frame when full-frame OCR misses it."""
        if getattr(self, 'frame', None) is None or self._food_is_world(boxes):
            return None
        target = FoodStatusMixin._food_dialogue_skip_in_region(self, FOOD_SKIP_TEXT_REGION)
        if target is not None:
            return target
        if not self._food_find(boxes, r'自动', (.80, 0, 1, .15)):
            return FoodStatusMixin._food_dialogue_skip_in_region(self, FOOD_SKIP_FALLBACK_REGION)
        return None

    def _food_has_panel(self, boxes):
        """Recognize foreground controls/layouts, not plant names in the world."""
        if self._food_find(boxes, r'公告|维护通知|更新说明|版本更新内容|是否离开|是否跳过|'
                                 r'退出游戏|结束游戏|返回登录|返回标题|'
                                 r'确认|取消|确定|获得道具|获得奖励|菜品档案|用餐效果|饮用效果|'
                                 r'饮品加成|常规菜品|经典饮品|今日已饮用|快捷前往|当前饮品|前往战役|'
                                 r'当前未种植花朵|请选择一个种子进行播种|点击.*(?:关闭|继续)'):
            return True
        menu_check = getattr(self, '_home_activity_menu', None)
        if callable(menu_check) and menu_check(boxes):
            return True
        # Sparse OCR can miss a sibling F2 tab. Its distinctive panel labels
        # still veto background HUDs only in their observed panel positions.
        return any(self._food_find(boxes, pattern, region) for pattern, region in (
            (r'种植奖励', (.4, .15, .6, .22)),
            (r'今日逸趣值', (.40, .24, .60, .30)),
            (r'逸趣导算进度', (.15, .22, .40, .36)),
            (r'栽培', (.30, .14, .43, .22)),
            (r'盛放值', (.75, .10, .99, .18)),
            (r'逸趣事件', (.14, .14, .27, .22)),
            (r'宜居值', (.24, .14, .35, .22)),
        ))

    def _food_is_world(self, boxes):
        if self._food_has_panel(boxes):
            return False
        if has_food_hud(getattr(self, 'frame', None)):
            return True
        escape = self._food_find(boxes, r'^(?i:esc)$', (0, 0, 0.15, 0.16))
        keys = self._food_find(boxes, r'^(?i:F[1-7])$', (0.55, 0, 1, 0.16))
        frame = getattr(self, 'frame', None)
        if bool(escape) and len({box.name.upper() for box in keys}) >= 3:
            return not has_dimmed_activity_world_icons(frame)
        return has_activity_world_icons(frame)

    def _food_archive_state(self, boxes, is_drink):
        """Return None for an unverified archive; False is no positive buff proof."""
        if not (self._food_find(boxes, r'菜品档案', (0.4, 0.17, 0.6, 0.24))
                and self._food_find(boxes, r'增益效果将于每日05[:：]00重置',
                                    (0.3, 0.73, 0.7, 0.81))):
            return None
        meal = self._food_find(boxes, r'用餐效果', (0.23, 0.25, 0.4, 0.55))
        drink = self._food_find(boxes, r'饮用效果', (0.23, 0.25, 0.4, 0.70))
        heading = drink if is_drink else meal
        if len(heading) != 1:
            return False
        top = (heading[0].y + heading[0].height) / self.height
        bottom = 0.72
        if not is_drink:
            if len(drink) != 1:
                return False
            bottom = drink[0].y / self.height
        pattern = r'每消耗.+(?:概率|获得)|增益不可驱散' if is_drink else r'增益不可驱散'
        return bool(self._food_find(boxes, pattern, (0.25, top, 0.75, bottom)))

    @staticmethod
    def _food_hud_state(frame, *, is_drink):
        return read_food_hud(frame)['tea' if is_drink else 'meal']

    def food_daily_status(self, *, is_drink):
        """Read two fresh world HUDs without any keyboard or mouse input."""
        deadline = time.monotonic() + 8
        previous = None
        streak = 0
        for _ in range(30):
            if time.monotonic() >= deadline:
                break
            self.next_frame()
            boxes = self.ocr() or []
            if time.monotonic() >= deadline:
                break
            if self._food_is_world(boxes):
                observed = self._food_hud_state(self.frame, is_drink=is_drink)
                streak = streak + 1 if observed == previous else 1
                previous = observed
                if streak >= 2 and observed != 'unknown':
                    self.log_info('餐饮状态：' + ('咖啡杯' if is_drink else '餐具') + '=' + observed)
                    return observed
            else:
                streak = 0
                previous = None
            self.sleep(0.3)
        if previous == 'unknown' and streak >= 2:
            # The transparent HUD may temporarily overlap a moving character.
            # Give it the full observation window; uncertainty never means done.
            self.screenshot('food_status_world_unknown')
            self.log_info('餐饮状态：' + ('咖啡杯' if is_drink else '餐具') + '=unknown')
            return 'unknown'
        self.log_error('餐饮状态：未确认稳定的活动层餐饮图标')
        self.screenshot('food_status_hud_failed')
        return 'failed'

    def return_to_activity_world(self):
        """Escape activity panels; hand home/leave recovery back to the caller."""
        deadline = time.monotonic() + 30
        # A timed-out conversation can still be waiting for a skip. ESC does
        # not advance it. Only the first local recovery owns this transition.
        recover_dialogue = getattr(self, '_food_dialogue_timed_out', False)
        self._food_dialogue_timed_out = False
        dialogue_skips = 0
        world_streak = panel_streak = actions = 0
        self._activity_world_recovery_used_input = False
        self._activity_world_recovery_left = False
        reward_close_clicked = False
        previous_panel = None
        world_settle_until = 0.
        pending_world_escape = False
        leave_cancelled = False
        for _ in range(32):
            if time.monotonic() >= deadline:
                return False
            self.next_frame()
            boxes = self.ocr() or []
            if time.monotonic() >= deadline:
                return False
            if self._food_find(boxes, r'(?i)移动中|加载中|NOWLOADING'):
                world_streak = panel_streak = 0
                previous_panel = None
                self.sleep(0.3)
                continue
            exit_popup = self.has_exit_popup(boxes)
            notice = self.has_notice_popup(boxes)
            food_kind, food_confirm = food_result_control(boxes, self.width, self.height)
            if not exit_popup and self._food_find(boxes, r'是否离开活动[层区]'):
                # A local recovery ESC can outrun the panel-close animation and
                # open Leave on the world underneath. Cancel our own accidental
                # leave once; an already-open leave dialog still belongs to home
                # recovery. Never bounce repeatedly between ESC and Cancel.
                cancel = self._food_find(boxes, fixed_pattern('取消'), (.2, .5, .52, .85))
                if pending_world_escape and not leave_cancelled and not notice and len(cancel) == 1:
                    self.sleep(.01)
                    if time.monotonic() >= deadline:
                        return False
                    self.log_info('活动层恢复：取消本次返回触发的离开提示，等待活动界面')
                    self.click(cancel[0], after_sleep=.5)
                    leave_cancelled = True
                    pending_world_escape = False
                    world_settle_until = time.monotonic() + 3.
                    world_streak = panel_streak = 0
                    previous_panel = None
                    continue
                if leave_cancelled and time.monotonic() < world_settle_until:
                    self.sleep(.3)
                    continue
                self._activity_world_recovery_left = True
                return False
            target = None
            if exit_popup:
                panel = '退出提示'
                cancel = self._food_find(boxes, fixed_pattern('取消', '返回游戏', '继续游戏'))
                if len(cancel) == 1:
                    target = cancel[0]
            elif notice:
                panel = '公告'
            elif food_kind:
                panel = '餐饮结果'
                target = food_confirm
            elif self._food_find(boxes, r'获得(?:道具|奖励)'):
                panel = '奖励弹窗'
                close = self._food_find(
                    boxes, r'点击空白处关闭|点击屏幕任意位置继续|点击任意位置继续',
                    (0.2, 0.8, 0.8, 0.97))
                if len(close) == 1 and not reward_close_clicked:
                    target = close[0]
            elif self._food_has_panel(boxes):
                panel = '活动菜单'
            elif (recover_dialogue and dialogue_skips < 2
                  and self._food_find(boxes, FOOD_AUTO_DIALOGUE_PATTERN, (.82, .01, .95, .08))
                  and self._food_find(boxes, r'[\u3400-\u9fff]', (.35, .85, .65, .94))
                  and not self._food_find(boxes, r'.', (.04, .15, .96, .80))
                  and not self._food_find(boxes, FOOD_PAYMENT_PATTERN)):
                # Require a spoken line and no topic/answer rows or modal.
                panel = '餐饮对话'
                target = self._food_dialogue_skip(boxes)
            else:
                panel = None
            world = panel is None and self._food_is_world(boxes)
            if panel is None and not world:
                navigation = self._food_find(
                    boxes, r'整备室|公共区|活动层|招募|战役推进|限时开启|巡录|定向采购',
                    (0.5, 0, 1, 1))
                labels = {name for box in navigation for name in re.findall(
                    r'整备室|公共区|活动层|招募|战役推进|限时开启|巡录|定向采购',
                    re.sub(r'\s+', '', box.name or ''))}
                if (len(labels & {'整备室', '公共区', '活动层', '招募'}) >= 2
                        or len(labels & {'战役推进', '限时开启', '巡录', '定向采购'}) >= 3):
                    # A fresh home frame terminates this local recovery. Never
                    # send another Escape or reopen F2 on the navigation page.
                    self._activity_world_recovery_left = True
                    return False
            if world:
                world_streak += 1
                panel_streak = 0
                previous_panel = None
                if world_streak >= 2:
                    return True
                self.sleep(0.3)
                continue
            world_streak = 0
            if leave_cancelled:
                # If Cancel did not expose a verified world, leave the bounded
                # outer recovery in charge instead of sending ESC again.
                if time.monotonic() >= world_settle_until:
                    return False
                self.sleep(.3)
                continue
            if panel is None and time.monotonic() < world_settle_until:
                # The plant/F2 close can leave temporarily unreadable HUDs.
                # Inspect every fresh frame, accepting a verified world above
                # immediately; two unknown frames are not another ESC request.
                panel_streak = 0
                previous_panel = None
                self.sleep(.3)
                continue
            panel = panel or '未识别页面'
            panel_streak = panel_streak + 1 if panel == previous_panel else 1
            previous_panel = panel
            if panel in ('餐饮结果', '餐饮对话') and target is None:
                # This modal cannot be escaped. Wait for its explicit control.
                self.sleep(.3)
                continue
            if panel_streak >= 2:
                if actions >= self.popup_recovery_limit:
                    return False
                # Every action, including a local ESC, services SDK cancellation
                # before output. OCR or a pause must not authorize a late click.
                self.sleep(0.01)
                if time.monotonic() >= deadline:
                    return False
                self.log_info('活动层恢复：关闭' + panel)
                self._activity_world_recovery_used_input = True
                self._activity_recovery_touched = True
                invalidate = getattr(self, '_activity_area_anchor_invalidated', None)
                if callable(invalidate):
                    invalidate()
                if target is not None:
                    self.click(target, after_sleep=1.0 if panel in ('餐饮结果', '餐饮对话') else 0.5)
                    pending_world_escape = False
                    if panel == '奖励弹窗':
                        reward_close_clicked = True
                    elif panel == '餐饮对话':
                        dialogue_skips += 1
                        world_settle_until = time.monotonic() + 3.
                else:
                    self.back(after_sleep=1.0 if actions == 0 else 2.0)
                    pending_world_escape = panel in ('活动菜单', '未识别页面')
                    if panel == '活动菜单':
                        world_settle_until = time.monotonic() + 3.
                actions += 1
                panel_streak = 0
            self.sleep(0.3)
        return False

    def _parse_food_meal_choices(self, boxes, *, require_top_controls=True):
        """Pair numbered right-side meal answers, ignoring speech-bubble OCR noise."""
        if require_top_controls and not self._food_find(boxes, r'自动|跳过', (.8, 0, 1, .15)):
            return []
        numbers = self._food_find(boxes, r'^[1-4]$', (.60, .50, .72, .83))
        answers = self._food_find(boxes, r'[\u3400-\u9fff]', (.69, .50, .98, .83))
        pairs = []
        for number in numbers:
            row = []
            for answer in answers:
                text = re.sub(r'\s+', '', answer.name or '')
                if (answer.x > number.x + number.width
                        and abs(answer.y + answer.height / 2 - number.y - number.height / 2)
                        <= max(self.height * .012, answer.height * .65, number.height * .65)
                        and 2 <= len(text) <= 32
                        and len(re.findall(r'[\u3400-\u9fff]', text)) >= 2):
                    row.append(answer)
            if len(row) == 1:
                pairs.append((int(number.name), row[0]))
        pairs.sort(key=lambda pair: pair[0])
        # A single digit or scene label cannot authorize an answer. The actual
        # failure frame has two separate numbered rows; preserve that evidence.
        if (len(pairs) < 2 or [number for number, _ in pairs] != list(range(1, len(pairs) + 1))
                or any(lower.y - upper.y < self.height * .025
                       for (_, upper), (_, lower) in zip(pairs, pairs[1:]))):
            return []
        return pairs

    def _food_meal_choices(self, boxes):
        """Pair the meal dialogue's numbered right-side answers on this frame."""
        pairs = FoodStatusMixin._parse_food_meal_choices(self, boxes, require_top_controls=True)
        if pairs:
            return pairs
        frame = getattr(self, 'frame', None)
        if frame is None or not self._food_find(boxes, r'自动|跳过', (.8, 0, 1, .15)):
            return []
        # At 4K (3838x2133), full-frame PP-OCRv6 scales the image down and can
        # drop thin '[1]' while keeping the right-side answer texts. Re-read
        # only the narrow number strip at native resolution on the same frame.
        candidate_answers = [
            box for box in self._food_find(boxes, r'[\u3400-\u9fff]', (.69, .50, .98, .83))
            if 2 <= len(re.sub(r'\s+', '', box.name or '')) <= 32
            and len(re.findall(r'[\u3400-\u9fff]', re.sub(r'\s+', '', box.name or ''))) >= 2
        ]
        if len(candidate_answers) < 2:
            return []
        num_crop = self.ocr(*FOOD_MEAL_CHOICE_NUMBERS_REGION, frame=frame) or []
        crop_numbers = self._food_find(num_crop, r'^[1-4]$', (.60, .50, .72, .83))
        if len(crop_numbers) < 2:
            return []
        non_numbers = [
            box for box in boxes
            if not (
                .60 <= (box.x + box.width / 2) / self.width <= .72
                and .50 <= (box.y + box.height / 2) / self.height <= .83
                and re.fullmatch(r'[1-4]', re.sub(r'\s+', '', box.name or ''))
            )
        ]
        return FoodStatusMixin._parse_food_meal_choices(
            self, non_numbers + crop_numbers, require_top_controls=True
        )

    def _food_finish_result(self, *, is_drink):
        """Skip only visible animation controls and confirm the actual result.

        The meal enters animation immediately after 确认邀请. No generic extra
        confirmation or 今日不再提示 action is authorized by that transition.
        """
        desktop = not self.is_adb()
        tea_enabled = is_drink and desktop
        meal_enabled = not is_drink and desktop
        deadline = time.monotonic() + (120 if tea_enabled or meal_enabled else 60)
        tea = TeaDialogue(self, deadline) if tea_enabled else None
        skips = confirms = closed_frames = 0
        meal_skip_pending = False
        meal_skip_confirms = 0
        meal_next_skip_at = 0.
        meal_choice = None
        meal_choice_signature = None
        meal_choice_frames = meal_choice_attempts = meal_choice_left_frames = 0
        meal_choice_started_at = None
        meal_next_choice_at = 0.
        meal_choice_finished = False
        for _ in range(300 if tea or meal_enabled else 40):
            if time.monotonic() >= deadline:
                break
            self.next_frame()
            boxes = self.ocr() or []
            if time.monotonic() >= deadline:
                break
            if self._food_find(boxes, r'公告|维护通知|更新说明|版本更新内容|退出游戏|结束游戏|返回登录|返回标题'):
                # An overlay's close prompt cannot prove the result underneath
                # has closed, or authorize a background animation's skip.
                closed_frames = 0
                self.sleep(.35)
                continue
            if tea:
                skip_confirmation = tea.skip_confirmation(boxes)
                if skip_confirmation is not None:
                    if skip_confirmation == 'failed':
                        return False
                    continue
            if meal_enabled and meal_skip_pending and self._food_find(
                    boxes, r'是否跳过.*|确认跳过.*', (.2, .15, .8, .7)):
                # The normal skip dialog has a Cancel button, so service this
                # owned dialog before the generic payment/cancel veto below.
                if self._food_find(boxes, r'购买|支付|消耗|充值|今日不再提示'):
                    return False
                targets = self._food_find(boxes, fixed_pattern('确认', '确定'), (.5, .45, .85, .88))
                if len(targets) == 1 and meal_skip_confirms < 4:
                    self.sleep(.01)
                    if time.monotonic() >= deadline:
                        return False
                    self.click(targets[0], after_sleep=1.0 if meal_skip_confirms == 0 else 1.5)
                    meal_skip_confirms += 1
                    meal_next_skip_at = time.monotonic() + 2.
                else:
                    self.sleep(.5)
                continue
            if self._food_find(boxes, FOOD_PAYMENT_PATTERN):
                return False
            if not is_drink and self._food_find(boxes, RETURN_COOKING_PATTERN, (.15, .60, .85, .98)):
                self.log_info('美味烹调：检测到烹饪失败「返回烹饪」，准备原地重试')
                return 'retry_cooking'
            kind, confirm = food_result_control(boxes, self.width, self.height, is_drink=is_drink)
            if kind:
                closed_frames = 0
                if confirm is not None:
                    if confirms >= 4:
                        return False
                    self.sleep(.01)
                    if time.monotonic() >= deadline:
                        return False
                    self.click(confirm, after_sleep=1.0 if confirms == 0 else 1.5)
                    confirms += 1
                else:
                    self.sleep(.35)
                # A sent click is not proof that the animation accepted it.
                # Re-read this result and retry its close, never make more tea.
                continue
            if confirms and (self._food_is_world(boxes) or self._food_find(
                    boxes, r'今日已饮用|点击空白处关闭|点击屏幕任意位置继续|点击任意位置继续')):
                closed_frames += 1
                if closed_frames >= 2:
                    return True
                self.sleep(.3)
                continue
            closed_frames = 0
            if tea:
                if tea.step(boxes, time.monotonic()) == 'failed':
                    return False
                continue
            if meal_enabled:
                now = time.monotonic()
                if self._food_find(boxes, r'确认|确定|取消|购买|开启|下一个|请选择奖励'):
                    # Never select an answer or a background skip through an
                    # unrecognized modal; known result/skip dialogs were handled.
                    self.sleep(.5)
                    continue
                choices = self._food_meal_choices(boxes)
                if choices and not meal_choice_finished:
                    meal_skip_pending = False
                    meal_choice_left_frames = 0
                    if meal_choice_started_at is None:
                        meal_choice_started_at = now
                    signature = tuple((number, re.sub(r'\s+', '', box.name or ''))
                                      for number, box in choices)
                    meal_choice_frames = meal_choice_frames + 1 if signature == meal_choice_signature else 1
                    meal_choice_signature = signature
                    if now - meal_choice_started_at >= 10 or meal_choice_attempts >= 4:
                        meal_choice_finished = True
                    elif meal_choice_frames < 2 or now < meal_next_choice_at:
                        self.sleep(.5)
                        continue
                    else:
                        if meal_choice is None:
                            meal_choice = signature[0]
                        target = next((box for number, box in choices
                                       if (number, re.sub(r'\s+', '', box.name or '')) == meal_choice), None)
                        if target is None:
                            self.sleep(.5)
                            continue
                        self.sleep(.01)
                        if time.monotonic() >= deadline:
                            return False
                        self.click(target, after_sleep=1.0)
                        meal_choice_attempts += 1
                        meal_next_choice_at = time.monotonic() + .5
                        continue
                elif not choices:
                    meal_choice_signature = None
                    meal_choice_frames = 0
                    if meal_choice is not None and not meal_choice_finished:
                        meal_choice_left_frames += 1
                        if meal_choice_left_frames < 2:
                            self.sleep(.5)
                            continue
                        meal_choice_finished = True
                if skips < 8 and now >= meal_next_skip_at:
                    skip = (
                        self._food_dialogue_skip(boxes)
                        or FoodStatusMixin._food_meal_skip_fallback(self, boxes)
                    )
                else:
                    skip = None
                if skip is not None:
                    self.sleep(.01)
                    if time.monotonic() >= deadline:
                        return False
                    self.click(skip, after_sleep=1.0)
                    skips += 1
                    meal_skip_pending = True
                    meal_next_skip_at = time.monotonic() + 2.
                else:
                    # Exhausted skip attempts are not a failed meal. Give the
                    # animation time to finish, still observing the result.
                    self.sleep(.5)
                continue
            skip = self._food_find(boxes, FOOD_SKIP_BUTTON_PATTERN)
            if len(skip) == 1:
                if skips >= 4:
                    return False
                self.click(skip[0], after_sleep=0.4)
                skips += 1
            else:
                self.sleep(0.35)
        self._food_dialogue_timed_out = desktop and (meal_enabled or tea.topic_finished)
        return False
