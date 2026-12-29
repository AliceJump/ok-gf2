"""PC pass daily actions and voyage rewards, based on local 2026-09-20 captures."""

import re
import time

import numpy as np

from src.tasks.FixedText import fixed_pattern, normalize_text
from src.tasks.LocalOcr import enlarged_region
from src.tasks.PassChoiceRewardMixin import PassChoiceRewardMixin
from src.tasks.PopupRecoveryMixin import PopupRecoveryMixin


class PassRewardMixin(PassChoiceRewardMixin):
    pass_reward_timeout = 45
    pass_reward_max_frames = 90
    pass_daily_empty_frames = 5
    pass_claim_region = (.76, .87, .98, .99)
    pass_claim_pattern = fixed_pattern('一键领取', '键领取')
    # Progress actions share the choice dialog's status/action distinction.
    # Confirmation/payment/selection signals remain independent, so a status
    # label never hides a genuine control elsewhere (or in the same OCR box).
    pass_blocking_pattern = re.compile(
        r'确认|取消|确定|购买|充值|.*选择奖励.*|'
        + PassChoiceRewardMixin.pass_open_question_pattern.pattern + '|'
        + PassChoiceRewardMixin.pass_progress_pattern.pattern)
    pass_preview_blocking_pattern = re.compile(
        r'购买|充值|.*自选.*|.*选择奖励.*|'
        + PassChoiceRewardMixin.pass_open_question_pattern.pattern + '|'
        + PassChoiceRewardMixin.pass_progress_pattern.pattern)

    def _pass_claim_buttons(self, boxes, *, reread=False):
        """Read the bottom control, including the observed missing first glyph."""
        claim = self._pass_find(boxes, self.pass_claim_pattern, self.pass_claim_region)
        if claim or not reread:
            return claim
        # Only called after identifying a clean daily/voyage page. An absent
        # full-screen word is not evidence that the visible control is absent.
        local = enlarged_region(self, self.pass_claim_region)
        if self._pass_find(local, r'.*(?:公告|确认|确定|取消|购买|充值|支付|售价|价格|'
                           r'￥|¥|\d+元|获得道具|获得奖励|点击.*(?:关闭|继续)).*'):
            return None
        return self._pass_find(local, self.pass_claim_pattern, self.pass_claim_region)

    def _pass_find(self, boxes, pattern, region=(0, 0, 1, 1)):
        # Explicit fixed-label regexes use containment; numeric/page formats
        # and split single-glyph labels retain their complete-token contract.
        matches_text = pattern.search if isinstance(pattern, re.Pattern) else re.compile(pattern).fullmatch
        matches = []
        for box in boxes:
            x = (box.x + box.width / 2) / self.width
            y = (box.y + box.height / 2) / self.height
            if (region[0] <= x <= region[2] and region[1] <= y <= region[3]
                    and matches_text(normalize_text(box.name))):
                matches.append(box)
        return matches

    def _pass_has_header(self, boxes):
        return (len(self._pass_find(boxes, fixed_pattern('远航巡录'), (0.37, 0, 0.50, 0.09))) == 1
                and len(self._pass_find(boxes, fixed_pattern('沿途行动'), (0.50, 0, 0.64, 0.09))) == 1)

    def _pass_is_level_up(self, boxes):
        # The earned-mileage animation leaves the daily/voyage page visible
        # underneath but swallows input. Its center title is not the top tab.
        return bool(self._pass_find(boxes, fixed_pattern('等级提升'), (.35, .38, .65, .58))
                    and (self._pass_has_header(boxes) or self._pass_find(
                        boxes, fixed_pattern('远航巡录'), (.40, .40, .60, .49))))

    def _pass_reward_failed(self, reason):
        self.info_set('大月卡', '未完成：' + reason)
        self.log_error('巡录日常奖励：' + reason)
        self.screenshot('pass_daily_rewards_failed')
        return False

    def collect_pass_rewards(self):
        notice_budget = {'attempts': 0}
        daily = self.collect_pass_daily_rewards(return_home=False, _notice_budget=notice_budget)
        if daily is not True:
            return 'skipped' if daily == 'skipped' else False
        return self.collect_pass_level_rewards(_notice_budget=notice_budget)

    def _pass_home_entry(self, boxes):
        """Return (target, empty slot). Missing OCR alone cannot establish absence."""
        region = (.53, .87, .60, .99)
        formation_region = (.59, .87, .66, .99)
        commission_region = (.68, .87, .78, .99)
        entry = self._pass_find(boxes, fixed_pattern('巡录'), region)
        formation = self._pass_find(boxes, fixed_pattern('编队'), formation_region)
        commission = self._pass_find(boxes, fixed_pattern('委托'), commission_region)
        if not len(formation) == len(commission) == 1 or len(entry) > 1:
            return None, False
        if entry:
            return entry[0], False
        if not (self._pass_find(boxes, fixed_pattern('战役推进'), (.78, .05, .99, .20))
                and self._pass_find(boxes, fixed_pattern('限时开启'), (.78, .20, .99, .30))):
            return None, False
        local = enlarged_region(self, (.52, .86, .82, .98))
        if (self._pass_find(local, self.pass_blocking_pattern)
                or self._pass_find(local, r'.*(?:公告|支付|售价|价格|￥|¥|\d+元|获得道具|获得奖励).*')
                or len(self._pass_find(local, fixed_pattern('编队'), formation_region)) != 1
                or len(self._pass_find(local, fixed_pattern('委托'), commission_region)) != 1):
            return None, False
        entry = self._pass_find(local, fixed_pattern('巡录'), region)
        if entry:
            return (entry[0] if len(entry) == 1 else None), False
        # 2026-12-14: the four other shortcuts remained in their usual places
        # on both accounts. Check the icon AND text slot one step left of 编队
        # against the neighbouring white shortcut, never click by offset.
        frame = getattr(self, 'frame', None)
        if (not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] < 3
                or frame.shape[:2] != (self.height, self.width)
                or self._pass_find([*boxes, *local], r'.+', (.53, .87, .59, .98))):
            return None, False
        left, right = formation[0], commission[0]
        x = (left.x + left.width / 2) / self.width
        pitch = ((right.x + right.width / 2) / self.width - x) / 2
        if not .045 <= pitch <= .065 or not .54 <= x - pitch <= .58:
            return None, False

        def white_fraction(center):
            patch = frame[round(.87 * self.height):round(.96 * self.height),
                          round((center - .02) * self.width):round((center + .02) * self.width), :3]
            return float((patch.min(axis=2) >= 165).mean()) if patch.size else 0.0

        return None, .07 <= white_fraction(x) <= .45 and white_fraction(x - pitch) < .01

    def _pass_recover_notice(self, boxes, budget):
        attempt = budget['attempts']
        if attempt >= PopupRecoveryMixin.popup_recovery_limit:
            return self._pass_reward_failed('公告恢复次数已耗尽，未确认巡录奖励结果')
        budget['attempts'] += 1
        if PopupRecoveryMixin.dismiss_popup_step(self, boxes=boxes, attempt=attempt, allow_blank=True) is not True:
            return self._pass_reward_failed('公告未能关闭，未确认巡录奖励结果')
        if attempt >= PopupRecoveryMixin.popup_blank_rounds:
            budget['route'] = {'steps': {}, 'counted': False}
        return True

    def _pass_reenter_after_popup(self, boxes, budget, *, daily, deadline):
        """Reopen only the interrupted page, preserving every issued claim."""
        route = budget.get('route')
        if route is None:
            return None
        if self._pass_find(boxes, fixed_pattern('确认', '取消', '确定', '购买', '充值', '获得道具', '获得奖励', '点击空白处关闭', '点击屏幕任意位置继续', '点击任意位置继续')):
            return None
        if ((self._pass_has_header(boxes) and self._pass_find(boxes, fixed_pattern('每日行动'), (.04, .18, .20, .30)))
                if daily else self._pass_is_level_page(boxes)):
            budget.pop('route', None)
            return 'ready'
        if self._pass_has_header(boxes):
            daily_tab = self._pass_find(boxes, fixed_pattern('每日行动'), (0.04, 0.18, 0.20, 0.30))
            if daily and len(daily_tab) == 1:
                step, target = 'daily', daily_tab[0]
            else:
                step = 'along' if daily else 'voyage'
                targets = self._pass_find(
                    boxes, fixed_pattern('沿途行动' if daily else '远航巡录'),
                    (0.50, 0, 0.64, 0.09) if daily else (0.37, 0, 0.50, 0.09))
                # Page recognition and click selection must accept the same
                # OCR decoration. Missing/ambiguous controls need a new frame,
                # not an unchecked index or a guessed target.
                if len(targets) != 1:
                    return None
                target = targets[0]
        else:
            target, _ = self._pass_home_entry(boxes)
            if target is None:
                return None
            step = 'entry'
        attempts = route['steps'].get(step, 0)
        if attempts >= 4:
            self._pass_reward_failed('巡录恢复入口点击4次仍未进入：' + target.name)
            return 'failed'
        if not route['counted']:
            if budget.get('reentries', 0) >= 3:
                self._pass_reward_failed('巡录页面重入次数已耗尽，停止重复进入')
                return 'failed'
            budget['reentries'] = budget.get('reentries', 0) + 1
            route['counted'] = True
        self.sleep(.01)
        if time.monotonic() >= deadline:
            return 'navigating'
        self.click(target, after_sleep=.4 if attempts == 0 else 1.5)
        route['steps'][step] = attempts + 1
        return 'navigating'

    def _pass_is_level_page(self, boxes):
        return (self._pass_has_header(boxes)
                and len(self._pass_find(boxes, fixed_pattern('远航巡录'), (0.33, 0.20, 0.50, 0.30))) == 1
                and len(self._pass_find(boxes, fixed_pattern('通行证'), (0.34, 0.35, 0.42, 0.42))) == 1)

    def _pass_level_empty(self, boxes):
        return (self._pass_is_level_page(boxes)
                and self._pass_claim_buttons(boxes) == [])

    def collect_pass_level_rewards(self, *, _notice_budget=None):
        notice_budget = {'attempts': 0} if _notice_budget is None else _notice_budget
        self.info_set('current_task', 'pass_level_rewards')
        deadline = time.monotonic() + self.pass_reward_timeout
        claimed = False
        tab_attempts = 0
        upgrade_waiting = False
        preview_confirms = claim_attempts = 0
        claim_page_left = result_seen = False
        choice_state = {}
        choice_started = False
        claimed_mileage = None
        preview_frames = 0
        stable_page = stable_empty = close_count = 0
        business_frames = 0
        for _ in range(self.pass_reward_max_frames + self.pass_choice_max_frames + PopupRecoveryMixin.popup_recovery_limit):
            frame_limit = self.pass_choice_max_frames if choice_started else self.pass_reward_max_frames
            if time.monotonic() >= deadline or business_frames >= frame_limit:
                break
            self.next_frame()
            boxes = self.ocr() or []
            if time.monotonic() >= deadline:
                break
            if PopupRecoveryMixin.has_recovery_popup(self, boxes):
                stable_page = stable_empty = preview_frames = 0
                choice_state['stable'] = 0
                if self._pass_recover_notice(boxes, notice_budget) is not True:
                    return False
                continue
            business_frames += 1
            if self._pass_is_level_up(boxes):
                stable_page = stable_empty = preview_frames = 0
                choice_state['stable'] = 0
                if not upgrade_waiting:
                    self.info_set('远航巡录', '等待等级提升动画结束')
                upgrade_waiting = True
                self.sleep(.5)
                continue
            upgrade_waiting = False
            recovery = self._pass_reenter_after_popup(boxes, notice_budget, daily=False, deadline=deadline)
            if recovery == 'failed':
                return False
            if recovery == 'navigating':
                stable_page = stable_empty = preview_frames = 0
                self.sleep(0.35)
                continue
            blocked = self._pass_find(boxes, self.pass_blocking_pattern)
            payment = self._pass_find(boxes, r'.*(?:支付|售价|价格|￥|¥|\d+元).*',
                                      (.20, .15, .80, .85))
            if payment:
                # Dedicated preview/choice handlers may own narrower panels.
                # A foreground payment warning must block before either can
                # submit a confirmation or select/open a reward.
                return self._pass_reward_failed('远航巡录出现支付提示，保留现场等待明确处理')
            choice_names = self._pass_find(boxes, r'.*自选.*')
            reward = self._pass_find(boxes, fixed_pattern('获得道具', '获得奖励'), (0.20, 0.03, 0.80, 0.30))
            close = self._pass_find(boxes, fixed_pattern('点击空白处关闭', '点击屏幕任意位置继续', '点击任意位置继续'),
                                    (0.10, 0.65, 0.90, 0.99))
            choice = None if reward or close else self._pass_choice_step(boxes, choice_state, deadline)
            if choice is not None:
                if choice == 'failed':
                    return False
                if not choice_started:
                    deadline = max(deadline, time.monotonic() + self.pass_choice_timeout)
                    choice_started = True
                claimed = claim_page_left = result_seen = True
                stable_page = stable_empty = preview_frames = 0
                continue
            preview = self._pass_free_reward_confirmation(boxes, claimed_mileage) if claimed else None
            if preview is not None and not reward and not close:
                if result_seen:
                    return self._pass_reward_failed('已经进入奖励结果，不再次确认领取预览')
                claim_page_left = True
                stable_page = stable_empty = 0
                preview_frames += 1
                if preview_frames >= 2:
                    if preview_confirms >= 4:
                        return self._pass_reward_failed('巡录领取预览确认4次仍未关闭')
                    self.screenshot('pass_level_free_reward_confirmation')
                    self.sleep(.01)
                    if time.monotonic() >= deadline:
                        break
                    self.click(preview, after_sleep=1.0 if preview_confirms == 0 else 1.5)
                    preview_confirms += 1
                    preview_frames = 0
                self.sleep(0.35)
                continue
            preview_frames = 0
            if blocked or (choice_names and not (claimed and len(reward) == len(close) == 1)):
                return self._pass_reward_failed('远航巡录出现确认或自选奖励，保留现场等待明确处理')
            if reward or close:
                claim_page_left = result_seen = True
                stable_page = stable_empty = 0
                if claimed and len(reward) == len(close) == 1 and close_count < 3:
                    self.screenshot('pass_level_reward_result')
                    self.click(close[0], after_sleep=0.4)
                    close_count += 1
                self.sleep(0.35)
                continue
            if self._pass_is_level_page(boxes):
                claim = self._pass_claim_buttons(boxes)
                if claim is None:
                    stable_page = stable_empty = 0
                    self.sleep(.5)
                    continue
                stable_page += 1
                empty = not claim
                stable_empty = stable_empty + 1 if empty else 0
                if stable_empty >= 3:
                    self.screenshot('pass_level_no_pending_rewards')
                    if time.monotonic() >= deadline:
                        break
                    self.ensure_main()
                    self.info_set('远航巡录', '一键领取已处理' if claimed else '未显示一键领取，跳过远航巡录')
                    self.info_set('大月卡', '巡录一键领取检查完成并回到主页')
                    return True
                if stable_page >= 2 and len(claim) == 1 and not claim_page_left:
                    if claim_attempts >= 4:
                        return self._pass_reward_failed('巡录一键领取点击4次仍未推进')
                    self.screenshot('pass_level_before_claim')
                    self.sleep(.01)
                    if time.monotonic() >= deadline:
                        break
                    self.click(claim[0], after_sleep=.5 if claim_attempts == 0 else 1.0)
                    claim_attempts += 1
                    claimed = True
                    stable_page = 0
                    counts = self._pass_find(boxes, r'\d+/\d+', (0.90, 0.39, 0.98, 0.45))
                    if len(counts) == 1:
                        claimed_mileage = int(re.sub(r'\s+', '', counts[0].name).split('/')[0])
            else:
                stable_page = stable_empty = 0
                if self._pass_has_header(boxes) and not claimed:
                    tab = self._pass_find(boxes, fixed_pattern('远航巡录'), (0.37, 0, 0.50, 0.09))
                    if tab_attempts >= 4:
                        return self._pass_reward_failed('远航巡录页签点击4次仍未进入')
                    self.sleep(.01)
                    if time.monotonic() >= deadline:
                        break
                    self.click(tab[0], after_sleep=.4 if tab_attempts == 0 else 1.5)
                    tab_attempts += 1
            self.sleep(0.35)
        return self._pass_reward_failed('未确认远航巡录领取结果或无奖励状态；停止重复领取')

    def _pass_free_reward_confirmation(self, boxes, mileage):
        """Observed free-reward preview; the adjacent unlock advertisement is never clicked."""
        if (mileage is not None and mileage < 0) or not self._pass_has_header(boxes):
            return None
        title = self._pass_find(boxes, fixed_pattern('领取奖励'), (0.43, 0.20, 0.57, 0.27))
        earned = self._pass_find(boxes, r'.*获得.*奖励.*', (0.27, 0.28, 0.60, 0.35))
        cancel = self._pass_find(boxes, fixed_pattern('取消'), (0.34, 0.69, 0.47, 0.78))
        confirm = self._pass_find(boxes, fixed_pattern('确认'), (0.55, 0.69, 0.69, 0.78))
        if any(len(found) != 1 for found in (title, earned, cancel, confirm)):
            return None
        shown_mileage = re.search(r'(\d+)里程', re.sub(r'\s+', '', earned[0].name))
        if mileage is not None and shown_mileage and int(shown_mileage[1]) != mileage:
            return None
        if self._pass_find(boxes, r'.*(?:购买|充值|支付|消耗|价格|￥|¥|\d+元).*',
                           (0.25, 0.19, 0.75, 0.80)):
            return None
        if self._pass_find(boxes, self.pass_preview_blocking_pattern,
                           (0.25, 0.19, 0.75, 0.80)):
            return None
        if len(self._pass_find(boxes, fixed_pattern('确认'))) != 1 or len(self._pass_find(boxes, fixed_pattern('取消'))) != 1:
            return None
        return confirm[0]

    def collect_pass_daily_rewards(self, return_home=True, *, _notice_budget=None):
        """Handle currently earned daily rewards, then allow the voyage check.

        Claim the visible bottom button; skip when absent on the known page.
        Row counters and checkmarks never gate the claim.
        """
        notice_budget = {'attempts': 0} if _notice_budget is None else _notice_budget
        self.info_set('current_task', 'xunlu')
        deadline = time.monotonic() + self.pass_reward_timeout
        entry_clicked = along_clicked = daily_clicked = claimed = False
        upgrade_waiting = False
        claim_attempts = 0
        stable_button_count = None
        stable_count = close_count = 0
        empty_entry_frames = 0
        business_frames = 0
        for _ in range(self.pass_reward_max_frames + PopupRecoveryMixin.popup_recovery_limit):
            if time.monotonic() >= deadline or business_frames >= self.pass_reward_max_frames:
                break
            previous_empty, empty_entry_frames = empty_entry_frames, 0
            self.next_frame()
            boxes = self.ocr() or []
            if time.monotonic() >= deadline:
                break
            if PopupRecoveryMixin.has_recovery_popup(self, boxes):
                stable_button_count = None
                stable_count = 0
                if self._pass_recover_notice(boxes, notice_budget) is not True:
                    return False
                continue
            business_frames += 1
            if self._pass_is_level_up(boxes):
                stable_button_count = None
                stable_count = 0
                if not upgrade_waiting:
                    self.info_set('巡录每日', '等待等级提升动画结束')
                upgrade_waiting = True
                self.sleep(.5)
                continue
            upgrade_waiting = False
            recovery = self._pass_reenter_after_popup(boxes, notice_budget, daily=True, deadline=deadline)
            if recovery == 'failed':
                return False
            if recovery == 'navigating':
                stable_button_count = None
                stable_count = 0
                self.sleep(0.35)
                continue
            if recovery == 'ready':
                daily_clicked = True

            if (self._pass_find(boxes, fixed_pattern('每日订单'), (.53, 0, .66, .10))
                    and self._pass_find(boxes, fixed_pattern('周期订单'), (.65, 0, .77, .10))):
                return self._pass_reward_failed('当前为委托订单页，未进入巡录')

            reward = self._pass_find(boxes, fixed_pattern('获得道具', '获得奖励'), (0.20, 0.03, 0.80, 0.30))
            close = self._pass_find(boxes, fixed_pattern('点击空白处关闭', '点击屏幕任意位置继续', '点击任意位置继续'),
                                    (0.10, 0.65, 0.90, 0.99))
            blocked = self._pass_find(boxes, self.pass_blocking_pattern)
            payment = self._pass_find(boxes, r'.*(?:支付|售价|价格|￥|¥|\d+元).*',
                                      (0.20, 0.15, 0.80, 0.85))
            choice_names = self._pass_find(boxes, r'.*自选.*')
            if blocked or payment or (choice_names and not (claimed and len(reward) == len(close) == 1)):
                return self._pass_reward_failed('每日行动出现确认、支付或自选奖励，保留现场等待明确处理')
            if reward or close:
                stable_count = 0
                stable_button_count = None
                if claimed and len(reward) == 1 and len(close) == 1 and close_count < 3:
                    self.click(close[0], after_sleep=0.4)
                    close_count += 1
                self.sleep(0.35)
                continue

            if self._pass_has_header(boxes):
                daily = self._pass_find(boxes, fixed_pattern('每日行动'), (0.04, 0.18, 0.20, 0.30))
                if not daily_clicked and not claimed and len(daily) == 1:
                    self.click(daily[0], after_sleep=0.4)
                    daily_clicked = True
                    stable_count = 0
                    stable_button_count = None
                elif daily_clicked and len(daily) == 1:
                    claim = self._pass_claim_buttons(boxes, reread=True)
                    if time.monotonic() >= deadline:
                        break
                    if claim is None:
                        stable_count = 0
                        stable_button_count = None
                        self.sleep(.5)
                        continue
                    # Presence of the actual control is sufficient. Counters,
                    # row order and checkmarks are not prerequisites to claim.
                    if self._pass_find(boxes, r'.*每周获得活跃度.*'):
                        stable_count = 0
                        stable_button_count = None
                        self.sleep(.35)
                        continue
                    visible = len(claim)
                    stable_count = stable_count + 1 if visible == stable_button_count else 1
                    stable_button_count = visible
                    required_frames = self.pass_daily_empty_frames if visible == 0 else 2
                    if stable_count >= required_frames and visible <= 1:
                        if not claim:
                            self.screenshot('pass_daily_claimed' if claimed else 'pass_daily_skipped')
                            if return_home:
                                self.ensure_main()
                            self.info_set('大月卡' if return_home else '巡录每日',
                                          '一键领取已处理' if claimed else '未显示一键领取，跳过每日行动')
                            return True
                        if claim_attempts >= 4:
                            return self._pass_reward_failed('每日一键领取尝试4次仍未关闭，停止重复点击')
                        self.sleep(.01)
                        if time.monotonic() >= deadline:
                            break
                        self.screenshot('pass_daily_before_claim')
                        self.click(claim[0], after_sleep=1.0 if claim_attempts == 0 else 1.5)
                        claim_attempts += 1
                        claimed = True
                        stable_count = 0
                        stable_button_count = None
                    if visible == 0:
                        self.sleep(.5)
                        continue
                elif not along_clicked and not claimed:
                    along = self._pass_find(boxes, fixed_pattern('沿途行动'), (0.50, 0, 0.64, 0.09))
                    self.click(along[0], after_sleep=0.4)
                    along_clicked = True
                    stable_count = 0
                    stable_button_count = None
                else:
                    stable_count = 0
                    stable_button_count = None
            elif not entry_clicked and not along_clicked and not daily_clicked and not claimed:
                entry, empty_slot = self._pass_home_entry(boxes)
                if time.monotonic() >= deadline:
                    break
                if entry is not None:
                    self.click(entry, after_sleep=0.4)
                    entry_clicked = True
                elif empty_slot and not notice_budget.get('reentries'):
                    empty_entry_frames = previous_empty + 1
                    if empty_entry_frames >= 5:
                        self.info_set('巡录领奖', '导航页连续5帧未显示巡录入口，本次跳过')
                        return 'skipped'
                    self.sleep(.5)
                    continue
                stable_button_count = None
                stable_count = 0
            else:
                stable_button_count = None
                stable_count = 0
            self.sleep(0.35)
        return self._pass_reward_failed('未确认当前可领每日行动奖励已处理完；保留当前页面，停止重复领取')
