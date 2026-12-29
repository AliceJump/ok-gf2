"""Optional first-clear battles, with ticket accounting separate from sweeping.

Maa's shared battle chain recognizes start, an explicit win/loss, and result
controls. Its PC resource overrides the auto-off image, not that chain. We use
those states but do not copy its random deployment or blindly toggle auto: the
game's saved auto-battle setting owns combat. The caller verifies the selected
unlocked supply stage, one-ticket cost and balance before invoking this mixin.
"""

from dataclasses import dataclass
import re
import time

from src.tasks.FixedText import fixed_pattern, fixed_text_matches, normalize_text


@dataclass(frozen=True)
class SupplyBattleResult:
    success: bool
    returned_to_list: bool
    remaining_tickets: int | None
    completed_stages: int
    submitted_stages: int
    reason: str


class SupplyBattleMixin:
    supply_battle_seconds = 900
    supply_battle_entry_seconds = 120
    supply_battle_max_frames = 900
    supply_battle_owned_phases = frozenset(('submitted', 'active', 'result'))

    def _supply_battle_targets(self, boxes, *labels, region=(0, 0, 1, 1)):
        return self.find_boxes(boxes, fixed_pattern(*labels), self.box_of_screen(*region))

    def _supply_battle_list_context(self, boxes):
        return (len(self._supply_battle_targets(
                    boxes, '物资模式', region=(.35, .01, .65, .16))) == 1
                and bool(self._supply_stage_boxes(boxes)))

    def _supply_battle_list_visible(self, boxes):
        return (self._supply_battle_list_context(boxes)
                and not self._supply_battle_targets(
                    boxes, '挑战目标', '挑战', '自律', region=(.72, .16, 1, 1))
                and not self._supply_battle_targets(
                    boxes, '自律准备', '自律作战次数', '任务完成', '对战胜利', '战斗胜利',
                    '任务失败', '对战失败', '战斗失败', '获得道具', '获得奖励',
                    '确认', '确定', '取消', '点击空白处关闭'))

    def _supply_battle_current_detail(self, boxes, selected_name):
        if (not self._supply_battle_list_context(boxes)
                or self._supply_battle_targets(boxes, '确认', '确定', '取消', '自律准备',
                                              '自律作战次数', '获得道具', '获得奖励')):
            return None
        goals = self._supply_battle_targets(boxes, '挑战目标', region=(.74, .18, .99, .35))
        challenge = self._supply_battle_targets(boxes, '挑战', region=(.86, .88, .995, .99))
        selected = [box for box in self._supply_stage_boxes(boxes)
                    if normalize_text(box.name) == selected_name]
        if (len(goals) == len(challenge) == len(selected) == 1
                and self._supply_selected(self.frame, selected[0])
                and self._supply_detail_cost(boxes) == 1):
            return challenge[0]
        return None

    def _supply_battle_result_tickets(self, boxes):
        # A generic combat HUD's top-right numbers are not supply tickets.
        # Continue is optional: without the actual supply page context, return
        # to its list and let the caller read its real balance again.
        if (not self._supply_battle_list_context(boxes)
                or self._supply_battle_targets(boxes, '挑战目标', '自律准备', '自律作战次数')):
            return None
        return self._supply_tickets(boxes)

    @staticmethod
    def _supply_battle_result_signature(boxes):
        return tuple(sorted((normalize_text(box.name), round(box.x), round(box.y),
                             round(box.width), round(box.height)) for box in boxes))

    def recover_pending_supply_battle(self):
        """Read-only reconciliation at the start of a new user-run task.

        A manual return may resolve an earlier cancellation/error. Never call
        this from immediate failure recovery or account switching, where an
        old navigation frame could still precede a just-submitted battle.
        """
        if getattr(self, '_supply_battle_phase', None) not in self.supply_battle_owned_phases:
            return True
        deadline = time.monotonic() + 15
        previous = None
        stable = 0
        for _ in range(4):
            self.sleep(.01)
            if time.monotonic() >= deadline:
                return False
            self.next_frame()
            boxes = self.ocr() or []
            if time.monotonic() >= deadline:
                return False
            blockers = self._supply_battle_targets(
                boxes, '确认', '确定', '取消', '退出', '离开', '提示', '通知', '警告',
                '获得道具', '获得奖励', '签到', '每日登录', '登录奖励',
                '点击空白处关闭', '点击屏幕任意位置继续', '点击任意位置继续',
                '任务完成', '对战胜利', '战斗胜利', '任务失败', '对战失败', '战斗失败',
                '作战开始', '战斗开始', '行动结束', '行动完成', '战斗中',
                '资源加载中', '正在加载', '加载中', '循环进行中', '循环结束')
            # Action matching intentionally excludes questions/payments.
            # Those are still blockers for a read-only page reconciliation.
            dialog_words = self.find_boxes(boxes, re.compile(r'确认|确定|取消|退出|离开'))
            if blockers or dialog_words or self.has_recovery_popup(boxes):
                return False
            if self._supply_battle_list_visible(boxes):
                tickets = self._supply_tickets(boxes)
                if tickets is None:
                    return False
                signature = ('list', tickets, tuple(sorted(
                    normalize_text(box.name) for box in self._supply_stage_boxes(boxes))))
            elif self._supply_battle_list_context(boxes):
                return False  # Sidebar/preparation cannot be reconciled as a clean list.
            elif self.is_main(esc=False) is True:
                signature = ('navigation',)
            else:
                return False
            if time.monotonic() >= deadline:
                return False
            stable = stable + 1 if signature == previous else 1
            previous = signature
            if stable >= 2:
                self._supply_battle_phase = 'returned'
                self.info_set('物资自动挑战', '两帧确认已手动返回安全页面，允许重新执行任务')
                return True
            self.sleep(.5)
        return False

    def _supply_run_optional_battle(self, challenge_box, initial_tickets, selected_name):
        """Return only a verified list balance; leave uncertain combat owned.

        Phase is set *before* any potentially consuming click, including a
        backend exception. Callers must not ESC/retry/switch accounts while it
        remains submitted/active/result. No helper here navigates home.
        """
        previous = getattr(self, '_supply_battle_phase', 'idle')
        submitted = completed = 0

        def outcome(reason, *, returned=False, tickets=None, success=False):
            if not success:
                self.log_error('物资自动挑战：' + reason)
                self.screenshot('activity_supply_battle_failed')
            self.info_set('物资自动挑战', reason)
            return SupplyBattleResult(success, returned, tickets, completed, submitted, reason)

        if previous in self.supply_battle_owned_phases:
            return outcome('上次战斗状态仍未确认，未重新提交挑战')
        if self.config.get('未通关关卡自动挑战') is not True:
            return outcome('自动挑战后备未开启')
        if (isinstance(initial_tickets, bool) or not isinstance(initial_tickets, int)
                or initial_tickets < 1):
            return outcome('没有已确认的可用活动票，未提交挑战')
        if (not selected_name or challenge_box is None
                or not fixed_text_matches(challenge_box.name, '挑战')
                or re.search(r'目标|次数|不足|不可|无法|未解锁', normalize_text(challenge_box.name))):
            return outcome('挑战按钮或关卡身份不明确')

        started_at = time.monotonic()
        deadline = started_at + self.supply_battle_seconds
        entry_deadline = started_at + self.supply_battle_entry_seconds
        stage_limit = min(initial_tickets, 8)
        start_clicks = result_clicks = dialogue_clicks = 0
        challenge_clicks = 1
        detail_frames = detail_closes = 0
        entry_progressed = closing_detail = False
        won = lost = returning = awaiting_next = battle_observed = False
        transitioned = True  # The caller observed a supply detail before this first click.
        pending_next = None
        stable_tickets = None
        ticket_frames = list_frames = list_context_frames = 0
        observed_list_tickets = None
        self.sleep(.01)
        if time.monotonic() >= deadline:
            return outcome('挑战提交前已超时')
        self._supply_battle_phase = 'submitted'
        submitted = 1
        self.click(challenge_box, after_sleep=.8)
        self.info_set('物资自动挑战', f'{selected_name}：使用现有票尝试首次通关，沿用游戏自动战斗设置')

        def click(target, *, delay=.8):
            self.sleep(.01)
            if time.monotonic() >= deadline:
                return False
            self.click(target, after_sleep=delay)
            return True

        for _ in range(self.supply_battle_max_frames):
            if time.monotonic() >= deadline:
                return outcome('达到900秒战斗时限，未确认返回物资页')
            self.sleep(.01)
            self.next_frame()
            boxes = self.ocr() or []
            if time.monotonic() >= deadline:
                return outcome('读取战斗画面超时，未确认返回物资页')
            targets = lambda *names, **kwargs: self._supply_battle_targets(boxes, *names, **kwargs)
            victories = targets('任务完成', '对战胜利', '战斗胜利')
            failures = targets('任务失败', '对战失败', '战斗失败')
            starts = targets('作战开始', '战斗开始', region=(.5, .5, 1, 1))
            running = targets('行动结束', '行动完成', region=(.5, .5, 1, 1))
            loading = targets('资源加载中', '正在加载', '加载中')
            confirms = targets('确认离开', '确认', '确定', region=(.25, .5, 1, 1))
            next_buttons = targets('下一关', '继续前进', region=(.25, .5, 1, 1))
            next_buttons = [box for box in next_buttons if not re.search(
                r'未解锁|不可|无法|锁定|未开放|尚未', normalize_text(box.name))]
            closes = targets('点击空白处关闭', '点击屏幕任意位置继续',
                             '点击任意位置继续', region=(.1, .65, .9, 1))
            rewards = targets('获得奖励', '获得道具')
            modals = targets('取消', '确定')
            forbidden = self.find_boxes(boxes, re.compile(
                r'购买|充值|消耗.*晶条|补充体力|票券不足|次数不足|资源不足|体力不足'),
                self.box_of_screen(.2, .2, .8, .85))
            if forbidden:
                return outcome('出现消费或资源不足提示，未购买或补票')
            undeployed = self.find_boxes(boxes, re.compile(
                r'未部署|没有部署|(?:还有|仍有)可部署|^\s*0\s*/\s*[456]\s*$'))
            if undeployed and not (won or victories or failures):
                return outcome('当前队伍未完成部署，未调整阵容或强行开始')

            if loading or starts or running or victories or failures:
                entry_progressed = True
            if not entry_progressed:
                detail = self._supply_battle_current_detail(boxes, selected_name)
                if detail is not None:
                    balance = self._supply_tickets(boxes)
                    # The selected-stage sidebar can hide the ticket header.
                    # Its absence is not a contradictory balance; the caller
                    # already checked two fresh list balances before entry.
                    if balance is not None and balance != initial_tickets:
                        return outcome('挑战尚未推进但活动票发生变化，未再次提交')
                    if time.monotonic() >= entry_deadline:
                        return outcome('未确认挑战进入战斗，停止后续自动输入')
                    detail_frames += 1
                    if detail_frames >= 2:
                        detail_frames = 0
                        if challenge_clicks < 3 and not closing_detail:
                            if not click(detail, delay=1.0):
                                return outcome('挑战重试前超时')
                            challenge_clicks += 1
                        else:
                            if detail_closes >= 3:
                                return outcome('挑战未推进且选关侧栏未能关闭，保留现场')
                            self.sleep(.01)
                            if time.monotonic() >= deadline:
                                return outcome('关闭未推进的选关侧栏前超时')
                            # Only this freshly verified non-consuming stage
                            # preview permits ESC. Unknown/battle pages do not.
                            self.back(after_sleep=.8)
                            closing_detail = True
                            detail_closes += 1
                        continue
                    self.sleep(.7)
                    continue
                detail_frames = 0

            if awaiting_next and not (victories or failures) and (loading or starts or running):
                awaiting_next = False
                pending_next = None
                transitioned = True
                won = lost = False
                battle_observed = False
                start_clicks = result_clicks = 0
                entry_deadline = min(deadline, time.monotonic() + self.supply_battle_entry_seconds)
            if failures and transitioned and not awaiting_next:
                lost, won = True, False
                returning = True
                self._supply_battle_phase = 'result'
            elif victories and transitioned and not awaiting_next and not won:
                won = True
                completed += 1
                self._supply_battle_phase = 'result'

            # An explicit result may need a title click before its buttons.
            # Arbitrary confirmation dialogs never supply victory evidence.
            if won or lost or pending_next:
                if (any(box not in confirms for box in modals)
                        or (modals and not (confirms and (victories or failures or rewards)))):
                    return outcome('战斗结果被未知弹窗遮挡')
                if rewards and closes:
                    if len(closes) != 1 or result_clicks >= 12:
                        return outcome('奖励关闭按钮不唯一或重试耗尽')
                    if not click(closes[0]):
                        return outcome('奖励关闭前超时')
                    result_clicks += 1
                    continue
                count = self._supply_battle_result_tickets(boxes) if victories else None
                expected = initial_tickets - submitted
                if count == stable_tickets and count is not None:
                    ticket_frames += 1
                else:
                    stable_tickets, ticket_frames = count, 1 if count is not None else 0
                if pending_next:
                    # Re-click only the unchanged old result with the same
                    # verified post-battle ticket balance; reserve just once.
                    same_result = (bool(victories) and count == pending_next['tickets']
                                   and self._supply_battle_result_signature(boxes) == pending_next['signature'])
                    pending_next['frames'] += 1
                    if same_result and len(next_buttons) == 1 and not returning:
                        if pending_next['frames'] >= 3:
                            if pending_next['attempts'] < 3:
                                if not click(next_buttons[0], delay=1.5):
                                    return outcome('下一关重试前超时')
                                pending_next['attempts'] += 1
                                pending_next['frames'] = 0
                                continue
                            returning = True
                    elif not same_result:
                        # Do not act on a different result until its actual
                        # start/loading/battle transition has been observed.
                        if not victories and not failures:
                            if (not (starts or running or loading or confirms or rewards or closes or modals)
                                    and self._supply_battle_list_visible(boxes)
                                    and time.monotonic() - pending_next['started_at'] >= 5):
                                pending_next = None
                            else:
                                self.sleep(1)
                                continue
                        returning = True
                    if not returning:
                        self.sleep(1)
                        continue
                if not returning and won and next_buttons and submitted < stage_limit:
                    if count is not None and count == expected and count > 0:
                        if ticket_frames < 2:
                            self.sleep(.6)
                            continue
                        if len(next_buttons) != 1:
                            returning = True
                        else:
                            self.sleep(.01)
                            if time.monotonic() >= deadline:
                                return outcome('下一关提交前超时')
                            pending_next = {'tickets': count, 'attempts': 1, 'frames': 0,
                                            'started_at': time.monotonic(),
                                            'signature': self._supply_battle_result_signature(boxes)}
                            submitted += 1
                            self._supply_battle_phase = 'submitted'
                            awaiting_next, transitioned = True, False
                            self.click(next_buttons[0], after_sleep=1)
                            ticket_frames = 0
                            continue
                    # No actual ticket evidence on results: prefer leaving
                    # now over guessing from an unrelated top-right number.
                    returning = True
                if confirms:
                    if len(confirms) != 1 or result_clicks >= 12:
                        return outcome('结算确认按钮不唯一或重试耗尽')
                    returning = True
                    if not click(confirms[0]):
                        return outcome('结算确认前超时')
                    result_clicks += 1
                    pending_next = None
                    continue
                if victories or failures:
                    titles = failures or victories
                    if len(titles) != 1 or result_clicks >= 12:
                        return outcome('结算标题不唯一或页面未推进')
                    if not click(titles[0]):
                        return outcome('结算推进前超时')
                    result_clicks += 1
                    continue
            else:
                known_skip = targets('是否跳过本段动画', '是否跳过动画')
                if known_skip and len(confirms) == 1:
                    if dialogue_clicks >= 8 or not click(confirms[0]):
                        return outcome('动画确认重试耗尽')
                    dialogue_clicks += 1
                    continue
                if modals or confirms or rewards or closes:
                    return outcome('尚未观察到战斗结果，未点击未知确认弹窗')
                if starts:
                    if len(starts) != 1 or start_clicks >= 4:
                        return outcome('作战开始按钮不唯一或四次点击后未推进')
                    self._supply_battle_phase = 'active'
                    if not click(starts[0], delay=1 if start_clicks else .8):
                        return outcome('作战开始前超时')
                    start_clicks += 1
                    continue
                if running:
                    self._supply_battle_phase = 'active'
                    battle_observed = True
                    self.sleep(1)
                    continue
                skip = targets('跳过', '跳过动画', region=(.65, 0, 1, .25))
                if skip:
                    if len(skip) != 1 or dialogue_clicks >= 8 or not click(skip[0]):
                        return outcome('动画跳过重试耗尽')
                    dialogue_clicks += 1
                    continue

            clear_list = (not (victories or failures or starts or running or loading or confirms
                               or next_buttons or closes or rewards or modals)
                          and self._supply_battle_list_visible(boxes))
            if clear_list and (won or lost or closing_detail or time.monotonic() - started_at >= 5):
                list_context_frames += 1
                count = self._supply_tickets(boxes)
                if count is not None and count == observed_list_tickets:
                    list_frames += 1
                else:
                    observed_list_tickets, list_frames = count, 1 if count is not None else 0
                if list_frames >= 2:
                    self._supply_battle_phase = 'returned'
                    debit_ok = initial_tickets - submitted <= count <= initial_tickets - completed
                    success = bool(completed and not lost and debit_ok)
                    reason = ('已确认通关并返回物资页' if success else
                              '战斗失败，已返回物资页' if lost else
                              '票数与已提交的一票关卡不一致' if not debit_ok else
                              '挑战未进入战斗，已确认仍在物资页')
                    return outcome(reason, returned=True, tickets=count, success=success)
                if list_context_frames >= 4 and count is None:
                    # Navigation is known even if the tiny ticket digit is
                    # unreadable. Ordinary module recovery may now return
                    # home, but this cannot authorize another battle/sweep.
                    self._supply_battle_phase = 'returned'
                    return outcome('已返回物资页，但剩余票数未确认', returned=True)
            else:
                list_frames = list_context_frames = 0
                observed_list_tickets = None
            if not (won or lost or battle_observed) and time.monotonic() >= entry_deadline:
                return outcome('未确认挑战进入战斗，停止后续自动输入')
            self.sleep(1)
        return outcome('战斗画面检查次数耗尽，未确认返回物资页')
