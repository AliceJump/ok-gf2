import re
import threading
import time
from typing import Union, List

from ok import BaseTask, Box, Logger
from src.core.exceptions import SessionStopException
from src.core.runtime_mixin import RuntimeMixin
from src.image.frame_processs import isolate_by_hsv_ranges
from functools import partial
from src.image.hsv_config import HSVRange as hR
from src.data.FeatureList import FeatureList as fL
from src.interaction.ScreenPosition import ScreenPosition
from src.tasks.PopupRecoveryMixin import PopupRecoveryMixin
from src.tasks.SavedAccountMixin import SavedAccountMixin
from src.tasks.ActivityWorldRecognition import has_activity_world_icons
from src.tasks.FoodResultRecognition import food_result_control
from src.tasks.HomeNavigationRecognition import (
    navigation_button, personal_information_page, resource_download_page, dialog_sample, dialog_unchanged)
from src.tasks.FixedText import as_fixed_match, fixed_pattern, fixed_text_matches, normalize_text

logger = Logger.get_logger(__name__)
pop_ups = ['点击空白处关闭', '点击屏幕任意位置继续', '点击任意位置继续', '新周期开启', '周期已重置']
number_re = re.compile(r"^\d+$")
stamina_re = re.compile(r"^\d+/\d+")
map_re = re.compile(r"^.{0,2}\s*-?\s*\d{1,2}\s*-\s*\d{1,2}\s*\*?$")


def parse_time_option(option: str) -> list[float]:
    """
    将配置中的时间字符串解析为浮点数列表
    例如 "1.087-1.4-0.5" -> [1.087, 1.4, 0.5]
    """
    return [float(x) for x in option.split('-')]


class BaseGfTask(SavedAccountMixin, PopupRecoveryMixin, RuntimeMixin, BaseTask):
    def find_boxes(self, boxes, match=None, boundary=None):
        return super().find_boxes(boxes, as_fixed_match(match), boundary)

    def ocr(self, x=0, y=0, to_x=1, to_y=1, match=None, width=0, height=0,
            box=None, name=None, threshold=0, frame=None, target_height=0,
            use_grayscale=False, log=False, screenshot=False,
            frame_processor=None, lib='default'):
        # Explicit compiled patterns (counts, dates, stage IDs) retain their
        # parser contract. Plain fixed UI strings tolerate OCR decoration.
        return super().ocr(x, y, to_x, to_y, match=as_fixed_match(match), width=width,
                           height=height, box=box, name=name, threshold=threshold,
                           frame=frame, target_height=target_height, use_grayscale=use_grayscale,
                           log=log, screenshot=screenshot, frame_processor=frame_processor, lib=lib)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.roles_dict = {
            "物理": ["夏安", "莱妮", "威玛西娜", "巴希达", "幼熙", "绯", "波波沙", "乌尔丽德", "莉塔拉", "黛烟",
                     "维普蕾", "闪电"],
            "燃烧": ["罗蕾莱", "樱花", "刘易斯", "秋桦", "佩莉", "维克托", "桑朵莱希", "科谢尼娅", "琼玖", "奇塔",
                     "夏克里", "克罗丽科"],
            "电导": ["莱娅", "安朵丝", "比悠卡", "绛雨", "莱娜", "莫辛纳甘"],
            "冷凝": ["海伦", "埃芙", "洛贝拉", "杜莎妮", "索米", "洛塔", "玛绮朵"],
            "浊刻": ["芙洛伦", "妮基塔", "春田", "朝晖", "塞布丽娜", "托洛洛", "寇尔芙"],
            "酸蚀": ["翡图萨", "哈卜茜", "琳德", "米什缇", "可露凯", "纳甘", "佩里缇亚", "纳美西丝"]
        }
        self.box = ScreenPosition(self)
        self.default_config_group = {}

    def isolate_by_hsv_ranges(self, frame, ranges, invert=True, kernel_size=2):
        """
        :param frame: 输入图像（BGR）
        :param ranges: HSV 区间列表
        :param invert: 是否反转结果
        :param kernel_size: 形态学核大小

        作用：按 HSV 范围提取颜色区域。
        """
        return isolate_by_hsv_ranges(frame, ranges, invert, kernel_size)

    def make_hsv_isolator(self, ranges, invert=True, kernel_size=2):
        """
        :param ranges: HSV 区间列表

        作用：生成固定 HSV 范围的图像处理函数。
        """
        return partial(self.isolate_by_hsv_ranges, ranges=ranges, invert=invert, kernel_size=kernel_size)

    def get_role_by_name(self, name):
        return next((k for k, v in self.roles_dict.items() if name in v), None)

    def _home_finish_login_entry(self):
        """A verified game page ends login probing for this whole invocation."""
        session = getattr(self, '_home_login_session', None)
        if session is not None:
            session['pending'] = False
        self._home_startup_pending = False
        self._home_login_pending = False
        self._home_login_probe_remaining = 0
        self._home_profile_return_pending = False
        self._home_return_settle_until = 0
        self._home_download_limit = None
        self._home_downloading = False

    def ensure_main(self, recheck_time=1, time_out=120, esc=True, *, login_probe=False):
        self.info_set('current_task', 'go_to_main')
        self.reset_saved_login_attempts()
        # Only the first navigation of a newly started task gets the login
        # animation probe. Ordinary return-home recovery keeps ESC first.
        session = getattr(self, '_home_login_session', None)
        if session is not None:
            # Composed modules share one entry opportunity. A child's first
            # return-home after its business must not become another login.
            startup_pending = session['pending']
            session['pending'] = False
        else:
            startup_pending = getattr(self, '_home_startup_pending', False)
        self._home_login_probe_remaining = 4 if login_probe or startup_pending else 0
        self._home_startup_pending = False
        self._home_recovery_attempts = 0
        self._home_world_escape_attempts = 0
        self._home_after_leave_until = 0
        self._home_confirm_state = None
        self._home_icon_state = None
        self._home_profile_return_pending = False
        self._home_return_settle_until = 0
        time_out = min(120, max(.1, time_out))
        self._home_return_deadline = time.monotonic() + time_out
        # Only a full startup login may wait for a patch. A confirmed
        # download can defer the normal login deadline by at most 10 min.
        self._home_download_limit = (self._home_return_deadline + 600
                                     if self._home_login_probe_remaining and time_out == 120 else None)
        self._home_downloading = False
        try:
            remaining = time_out
            while remaining > 0:
                deadline = self._home_return_deadline
                if self.wait_until(lambda: self.is_main(recheck_time=recheck_time, esc=esc),
                                   time_out=remaining):
                    return True
                # The SDK snapshots its timeout. Resume only if a download
                # frame actually extended this invocation's deadline.
                if self._home_return_deadline <= deadline:
                    break
                remaining = self._home_return_deadline - time.monotonic()
            self.screenshot('return_home_timeout')
            if self._home_downloading:
                raise SessionStopException('游戏资源仍在下载，等待超时，未操作下载页面')
            raise RuntimeError(f'返回导航页超时（{time_out:g}秒），请从游戏主页进入')
        finally:
            self._home_download_limit = None
            self._home_downloading = False
            self._home_return_deadline = None
            self.reset_saved_login_attempts()
            self._home_confirm_state = None
            self._home_activity_context = False
            self._home_login_probe_remaining = 0
            self._home_profile_return_pending = False
            self._home_return_settle_until = 0

    def _home_dismiss_step(self, boxes=(), *, attempt=0, allow_blank=False):
        self._home_observe_login_overlay(boxes)
        # Within ensure_main, continue delayed ESC until its shared deadline.
        # Direct is_main callers retain their existing finite input budget.
        deadline = getattr(self, '_home_return_deadline', None)
        if deadline is not None:
            if time.monotonic() >= deadline:
                return False
            known_close = any(self.popup_close_pattern.search(
                normalize_text(b.name)) for b in boxes)
            limit = (self.popup_recovery_limit if allow_blank or known_close
                     else self.popup_recovery_limit - self.popup_blank_rounds)
            attempt = min(attempt, max(0, limit - 1))
        return self.dismiss_popup_step(boxes, attempt=attempt, allow_blank=allow_blank)

    def _home_return_controls(self, boxes):
        return [b for b in boxes
                if fixed_text_matches(b.name, '确认', '确定', '退出', '退出作战', '退出战斗',
                                      '离开', '离开作战', '离开战斗', '返回导航')
                and .2 <= (b.x + b.width / 2) / self.width <= .9
                and .35 <= (b.y + b.height / 2) / self.height <= .92]

    def _home_in_activity(self, boxes):
        # A task's type does not identify the current screen: ActivityAreaTask
        # also starts at login, sign-in promotions and the navigation page.
        observed = (self._home_activity_menu(boxes)
                    or has_activity_world_icons(getattr(self, 'frame', None))
                    or food_result_control(boxes, self.width, self.height)[0] is not None
                    or any(re.search(r'是否离开活动[层区]', b.name or '') for b in boxes))
        if observed:
            self._home_activity_context = True
            self._home_finish_login_entry()
        return bool(observed or getattr(self, '_home_activity_context', False))

    def _home_blank_step(self):
        # This is exclusively the non-activity navigation recovery fallback.
        # Do not inherit ActivityAreaTask's zero edge-click budget at login.
        for _ in range(self.popup_blank_clicks):
            self.sleep(.01)
            deadline = getattr(self, '_home_return_deadline', None)
            if deadline is not None and time.monotonic() >= deadline:
                break
            self.click(.995, .005, after_sleep=.08)

    def _home_observe_login_overlay(self, boxes, *, reset_profile=True):
        if reset_profile:
            self._home_profile_return_pending = False
        # A task may start after login has already advanced to a sign-in or
        # announcement. It still owns the complete initial popup chain.
        if ((getattr(self, '_home_login_probe_remaining', 0) > 0
             or getattr(self, '_home_login_pending', False))
                and not self._home_in_activity(boxes)):
            self._home_login_pending = True
            state = getattr(self, '_home_confirm_state', None)
            if state is not None and state.get('navigation_probe', False):
                # A newly recognized modal invalidates evidence gathered on
                # the preceding navigation background, even if it changed.
                self._home_confirm_state = None

    def _home_click_shortcut(self, shortcut):
        sample = dialog_sample(getattr(self, 'frame', None))
        state = getattr(self, '_home_icon_state', None)
        if state is None or dialog_unchanged(state['sample'], sample) is False:
            state = {'attempts': 0, 'sample': sample}
            self._home_icon_state = state
        if state['attempts'] >= 3:
            return False
        self.sleep(.01)
        deadline = getattr(self, '_home_return_deadline', None)
        if deadline is not None and time.monotonic() >= deadline:
            return False
        self.click(shortcut, after_sleep=1.0)
        state['attempts'] += 1
        self._home_return_settle_until = time.monotonic() + 2.0
        return True

    def _home_confirm_fallback(self, boxes, controls, *, known_overlay=False):
        """Four ESC attempts, blank fallback, then fresh-frame modal buttons."""
        if known_overlay:
            self._home_observe_login_overlay(boxes)
        signature = tuple(sorted((normalize_text(b.name),
                                  round((b.x + b.width / 2) / self.width, 1),
                                  round((b.y + b.height / 2) / self.height, 1)) for b in controls))
        state = getattr(self, '_home_confirm_state', None)
        if state is None:
            state = {'signature': signature, 'step': 0, 'attempts': 0, 'confirming': False,
                     'sample': None, 'changed': False}
            self._home_confirm_state = state
        if state['confirming'] and not controls:
            # A following popup can have only an X. Start the ESC/blank cycle
            # again instead of requiring another textual confirmation button.
            state.update(step=0, confirming=False)
        step = state['step']
        if state['attempts'] >= 12 and getattr(self, '_home_return_deadline', None) is None:
            return
        state['attempts'] += 1
        activity = self._home_in_activity(boxes)
        foreground = [b for b in boxes
                      if .2 <= (b.x + b.width / 2) / self.width <= .8
                      and .15 <= (b.y + b.height / 2) / self.height <= .85]
        protected = any(re.search(r'购买|充值|支付|消耗|售价|价格|￥|¥|自选|选择奖励|退出游戏|返回登录|返回标题',
                                  normalize_text(b.name)) for b in foreground)
        sample = dialog_sample(getattr(self, 'frame', None))
        unchanged = dialog_unchanged(state['sample'], sample)
        if unchanged is False:
            state['changed'] = True
        if unchanged is None:
            unchanged = signature == state['signature']
        state['sample'], state['signature'] = sample, signature
        self.sleep(.01)
        deadline = getattr(self, '_home_return_deadline', None)
        if deadline is not None and time.monotonic() >= deadline:
            return
        if step < 4 and not state['confirming']:
            self.log_info(f'返回导航：ESC尝试 {step + 1}/4')
            self.back(after_sleep=1.0 if step == 0 else 2.0)
        elif step == 4 and not activity and not state['confirming']:
            self.log_info('返回导航：ESC后尝试右上空白处关闭')
            self._home_blank_step()
        elif (unchanged or state['confirming']) and len(controls) == 1 and not protected:
            self.log_info('返回导航：关闭未消失弹窗 ' + (controls[0].name or ''))
            self.click(controls[0], after_sleep=1.5)
            state['confirming'] = True
        else:
            self.back(after_sleep=2.0)
            if (not unchanged or not controls) and not state['confirming']:
                state['step'] = 0
        state['step'] += 1

    @staticmethod
    def _is_loading_frame(boxes):
        if not boxes:
            return True
        for box in boxes:
            name = box.name or ''
            if '资源加载中' in name or '正在加载' in name or re.search(r'\d{1,3}%', name):
                return True
        return False

    def skip_dialogs(self, end_match, end_box=None, time_out=120, has_dialog=True, raise_if_not_found=True):
        self.info_set('current_task', 'skip_dialogs')
        start = time.time()
        skip_pattern = re.compile(
            r'^(?!.*(?:自动|是否|确认|确定|不要|不能|不可|无法|禁止|已跳过))'
            r'[^\u3400-\u9fff]*[日口囗工]?[^\u3400-\u9fff]*跳\s*过(?:\s*动\s*画)?[^\u3400-\u9fff]*$'
        )
        while time.time() - start < time_out:
            try:
                boxes = self.ocr()
            except AttributeError:
                self.log_info('WGC 抓帧返回空帧，等待 3s 后重试', notify=False)
                self.sleep(3)
                self.next_frame()
                continue
            if skip := self.find_boxes(boxes, match=skip_pattern):
                self.click(skip, after_sleep=2)
            elif no_alert := self.find_boxes(boxes, match='今日不再提示'):
                self.click(no_alert)
                self.sleep(0.2)
                self.click(self.find_boxes(boxes, match='确认'), after_sleep=2)
            elif result := self.find_boxes(boxes, match=end_match, boundary=end_box):
                # 优先返回"继续前进"
                for r in result:
                    if fixed_text_matches(r.name, '继续前进'):
                        self.sleep(1)
                        return [r]
                self.sleep(1)
                return result
            elif self.find_boxes(boxes, match=pop_ups):
                self.back()
                self.sleep(1)
            else:
                if has_dialog and not self._is_loading_frame(boxes):
                    self.click_relative(0.95, 0.04)
                self.sleep(2)
            self.next_frame()
        if raise_if_not_found:
            raise Exception('跳过剧情超时!')

    def auto_battle(self, end_match=None, end_box=None, has_dialog=False, need_click_auto=False,
                    has_dialog_behind_start=False):
        """Run a bounded battle sequence; only observed wins can complete it."""
        self.info_set('current_task', 'auto battle')
        deadline = time.monotonic() + 900
        entry_deadline = time.monotonic() + (180 if has_dialog_behind_start else 120)
        win_re = fixed_pattern('任务完成', '对战胜利')
        loss_re = fixed_pattern('任务失败', '战斗失败', '对战失败')
        close_re = fixed_pattern('点击空白处关闭', '点击屏幕任意位置继续', '点击任意位置继续')
        default_end = fixed_pattern('开始作战', '每日要务已完成', '要务', '自律', '扩编实练',
                                    '特殊增强', '激化阶群', '极限峰值', '常规峰值', '当期实练奖励')
        landing_match = end_match if end_match is not None else default_end
        stages = 1
        won = start_clicked = auto_clicked = deploying_confirmed = False
        battle_observed = awaiting_next = False
        confirmation_count = dialog_count = result_clicks = 0
        repeated_start = repeated_continue = 0

        def fail(reason):
            self.log_error('自动战斗未完成：' + reason)
            self.screenshot('auto_battle_failed')
            raise RuntimeError('自动战斗未完成：' + reason)

        def check_deadline():
            if time.monotonic() >= deadline:
                fail('达到900秒总时限')

        def click_unique(boxes, match, boundary=None):
            check_deadline()
            targets = self.find_boxes(boxes, match, boundary)
            if len(targets) != 1:
                fail('当前操作目标缺失或不唯一')
            self.click(targets[0], after_sleep=0.7)

        def confirm(boxes, boundary=None):
            nonlocal confirmation_count
            if confirmation_count >= 12:
                fail('结算/提示确认达到次数上限')
            # A result reward may mention a currency; an actual purchase or
            # refill confirmation is outside battle settlement.
            if self.find_boxes(boxes, re.compile(r'购买|充值|消耗.*晶条|补充体力')):
                fail('确认页面含消费或补充资源提示')
            click_unique(boxes, fixed_pattern('确认', '确认结算'), boundary)
            confirmation_count += 1

        for _ in range(900):
            check_deadline()
            self.next_frame()
            boxes = self.ocr(log=True) or []
            check_deadline()
            failures = self.find_boxes(boxes, loss_re)
            if failures:
                fail(failures[0].name)
            victories = self.find_boxes(boxes, win_re)
            # After Continue, an unchanged result still contains the old win
            # title. Require a loading/start/battle transition before accepting
            # that title as the next stage's result.
            if victories and not awaiting_next:
                won = True
                battle_observed = True
                awaiting_next = False
            closes = self.find_boxes(boxes, close_re, self.box.bottom)
            confirms = self.find_boxes(boxes, fixed_pattern('确认', '确认结算'))
            continues = self.find_boxes(boxes, fixed_pattern('继续前进'), self.box.bottom)
            deployment = self.find_boxes(boxes, re.compile(r'还有可部署|仍有可部署'))
            dialogue_allowed = has_dialog or has_dialog_behind_start or start_clicked
            known_skip_prompt = dialogue_allowed and self.find_boxes(boxes, re.compile(r'是否跳过本段动画'))
            known_deployment_prompt = not won and start_clicked and deployment
            other_modal_controls = self.find_boxes(boxes, fixed_pattern('取消', '确定'))
            if other_modal_controls and not (confirms and (known_skip_prompt or known_deployment_prompt)):
                fail('存在未知取消/确定提示，不能操作背景或确认返回页面')

            if won:
                if closes:
                    if confirmation_count >= 12:
                        fail('奖励关闭达到次数上限')
                    click_unique(boxes, close_re, self.box.bottom)
                    confirmation_count += 1
                    continue
                if continues:
                    if stages >= 8:
                        fail('连续战斗达到8关上限')
                    click_unique(boxes, fixed_pattern('继续前进'), self.box.bottom)
                    stages += 1
                    self.info_set('连续战斗关卡', stages)
                    won = start_clicked = auto_clicked = deploying_confirmed = False
                    battle_observed = False
                    awaiting_next = True
                    result_clicks = repeated_start = repeated_continue = 0
                    entry_deadline = min(deadline, time.monotonic() + 120)
                    continue
                if confirms:
                    confirm(boxes, self.box.bottom)
                    continue
                if victories:
                    if result_clicks >= 3:
                        fail('胜利结果页面未推进')
                    click_unique(boxes, win_re)
                    result_clicks += 1
                    continue
                # A win title alone is insufficient: observe the caller's
                # landing screen after all result/confirmation overlays close.
                active = self.find_boxes(boxes, fixed_pattern('作战开始', '行动结束', '行动完成', '资源加载中'))
                if not active and self.find_boxes(boxes, landing_match, end_box):
                    self.info_set('自动战斗', '已确认胜利并返回目标页面')
                    return True

            else:
                if awaiting_next and self.find_boxes(boxes, fixed_pattern('资源加载中')):
                    awaiting_next = False
                    self.sleep(1)
                    continue
                if continues:
                    if not awaiting_next:
                        fail('未观察到胜利结果，不能直接继续下一关')
                    repeated_continue += 1
                    if repeated_continue >= 10:
                        fail('继续前进后页面未推进')
                    self.sleep(0.5)
                    continue
                if deployment:
                    if not start_clicked or deploying_confirmed:
                        fail('部署提示缺少当前开战证据或确认后未消失')
                    confirm(boxes, self.box.bottom)
                    deploying_confirmed = True
                    continue
                starts = self.find_boxes(boxes, fixed_pattern('作战开始'), self.box.bottom)
                if starts:
                    if confirms or closes:
                        fail('作战开始被未知提示遮挡')
                    if start_clicked:
                        repeated_start += 1
                        if repeated_start >= 10:
                            fail('作战开始后页面未推进')
                    else:
                        click_unique(boxes, fixed_pattern('作战开始'), self.box.bottom)
                        start_clicked = True
                        awaiting_next = False
                    self.sleep(0.5)
                    continue
                running = self.find_boxes(boxes, fixed_pattern('行动结束', '行动完成'), self.box.bottom)
                if running and not confirms and not closes:
                    battle_observed = True
                    awaiting_next = False
                    if need_click_auto and not auto_clicked:
                        check_deadline()
                        # Preserve the existing caller-requested control, once
                        # per stage. Repeated toggling can turn auto back off.
                        self.click_relative(0.85 if self.is_adb() else 0.88, 0.05 if self.is_adb() else 0.04,
                                            after_sleep=0.7)
                        auto_clicked = True
                    self.sleep(1)
                    continue

            # Use visible dialogue controls only. Do not click a guessed corner
            # on empty/unknown frames while waiting for a battle to load.
            if dialogue_allowed and self.find_boxes(boxes, re.compile(r'是否跳过本段动画')):
                if dialog_count >= 12:
                    fail('剧情操作达到次数上限')
                confirm(boxes)
                dialog_count += 1
                continue
            skip_match = fixed_pattern('跳过', '跳过动画')
            if dialogue_allowed and self.find_boxes(boxes, skip_match):
                if dialog_count >= 12:
                    fail('剧情操作达到次数上限')
                if confirms or closes:
                    fail('跳过按钮被未知提示遮挡')
                click_unique(boxes, skip_match)
                dialog_count += 1
                continue
            if not won and not battle_observed and time.monotonic() >= entry_deadline:
                fail('未确认作战开始或战斗画面')
            self.sleep(1)
        fail('达到画面检查次数上限，未确认胜利结算')

    def _home_activity_menu(self, boxes):
        """Recognize known activity subpages from the current OCR result."""
        def found(pattern, region):
            return [box for box in boxes
                    if re.search(pattern, normalize_text(box.name))
                    and region[0] <= (box.x + box.width / 2) / self.width <= region[2]
                    and region[1] <= (box.y + box.height / 2) / self.height <= region[3]]

        if (found(fixed_pattern('逸趣事件'), (.14, .14, .27, .22))
                and found(fixed_pattern('栽培'), (.30, .14, .43, .22))):
            return True
        for name in ('_activity_nav_is_map', '_cultivation_page'):
            check = getattr(self, name, None)
            if callable(check) and check(boxes):
                return True
        archive = getattr(self, '_food_archive_state', None)
        if callable(archive) and archive(boxes, False) is not None:
            return True
        return bool(found(fixed_pattern('种植奖励'), (.4, .15, .6, .22))
                    and len(found(r'^累[积计]浇灌\d+天', (.39, .23, .65, .72))) >= 2)

    def is_main(self, recheck_time=0.0, esc=True):
        deadline = getattr(self, '_home_return_deadline', None)
        if deadline is not None and time.monotonic() >= deadline:
            return False
        attempts = getattr(self, '_home_recovery_attempts', 0)
        # OCR is not cached by ok-script. Reuse one full-frame result for all
        # page/overlay decisions; keep navigation and close labels in their ROIs.
        screen_boxes = self.ocr() or []
        if deadline is not None and time.monotonic() >= deadline:
            return False
        if any(
            re.search(r'将\s*返回\s*登录\s*界面', normalize_text(b.name))
            and 0.15 <= (b.x + b.width / 2) / self.width <= 0.85
            and 0.15 <= (b.y + b.height / 2) / self.height <= 0.85
            for b in screen_boxes
        ):
            raise SessionStopException('游戏重连失败，即将返回登录界面，请重新登录后重试')
        if any('循环进行中' in normalize_text(b.name) for b in screen_boxes):
            self._home_finish_login_entry()
            self.sleep(.5)
            self.next_frame()
            return False
        # The blue bar before the turn counter reads as “1” or “I”.
        # A battle outside our loop must not receive return or popup inputs.
        if any(.01 <= (b.x + b.width / 2) / self.width <= .145
               and .068 <= (b.y + b.height / 2) / self.height <= .15
               and re.fullmatch(r'[1I|]?\d{1,2}/\d{1,2}回合', normalize_text(b.name))
               for b in screen_boxes):
            if esc:
                raise SessionStopException('检测到战斗回合计数，已停止任务，未操作战斗界面')
            return False
        if resource_download_page(screen_boxes, self.width, self.height):
            if not getattr(self, '_home_downloading', False):
                self.log_info('游戏资源下载中，等待下载完成后继续登录')
            self._home_downloading = True
            limit = getattr(self, '_home_download_limit', None)
            if limit is not None:
                self._home_return_deadline = deadline = min(limit, time.monotonic() + 120)
            self.sleep(1. if deadline is None else min(1., max(.01, deadline - time.monotonic())))
            self.next_frame()
            return False
        self._home_downloading = False
        # The SDK login window is an expected foreground state. Its saved
        # account login must run before ESC, edge probes or background home
        # shortcuts; read-only navigation checks must still reject it.
        if self.handle_saved_account_login(screen_boxes, allow_input=esc):
            self.next_frame()
            return False
        # The user's toolbar shortcut takes priority over ESC and generic
        # modal probing. If three clicks do nothing, allow recovery underneath.
        profile = personal_information_page(screen_boxes, self.width, self.height)
        shortcut = navigation_button(getattr(self, 'frame', None)) if esc else None
        if shortcut is not None and not profile:
            self._home_profile_return_pending = False
            if self._home_click_shortcut(shortcut):
                self.next_frame()
                return False
        elif shortcut is None:
            self._home_icon_state = None
        bottom_boxes = self.box.bottom.in_boundary(screen_boxes)
        right_boxes = self.box.right.in_boundary(screen_boxes)
        notices = self.find_boxes(screen_boxes, self.popup_notice_pattern)
        exit_prompt = self.find_boxes(screen_boxes, self.popup_exit_pattern)
        return_controls = self._home_return_controls(screen_boxes)
        activity_background = self._home_in_activity(screen_boxes)
        if exit_prompt:
            notices = exit_prompt + self.find_boxes(screen_boxes, fixed_pattern('取消', '返回游戏', '继续游戏'))
        if notices and (exit_prompt or not return_controls):
            self._home_profile_return_pending = False
            explicit_close = any(fixed_text_matches(b.name, '关闭', '关闭公告')
                                 or self.popup_close_pattern.search(b.name or '') for b in screen_boxes)
            if esc:
                if exit_prompt or activity_background or explicit_close:
                    if self._home_dismiss_step(screen_boxes, attempt=attempts):
                        self._home_recovery_attempts = attempts + 1
                else:
                    self._home_confirm_fallback(screen_boxes, [], known_overlay=True)
            self.next_frame()
            return False
        if self.find_boxes(screen_boxes, [fixed_pattern('移动中', '资源加载中'),
                                          re.compile(r'NOW\s*LOADING', re.I)]):
            self._home_observe_login_overlay(screen_boxes, reset_profile=False)
            # Do not queue Escape while a return/teleport is loading: it can
            # execute on the destination and open the profile or exit dialog.
            self.sleep(0.3)
            self.next_frame()
            return False
        food_kind, _ = food_result_control(screen_boxes, self.width, self.height)
        if food_kind:
            self._home_profile_return_pending = False
            # Drink/meal result modals require their right-hand confirmation.
            # Treat them before background navigation; ESC cannot close them.
            if esc and self._home_dismiss_step(screen_boxes, attempt=attempts):
                self._home_recovery_attempts = attempts + 1
            self.next_frame()
            return False
        # Reward overlays can leave the home labels/icons visible underneath.
        # Dismiss only an explicit close/continue prompt before trusting them.
        if popup := self.find_boxes(bottom_boxes,
                                    ['点击空白处关闭', '点击屏幕任意位置继续', '点击任意位置继续']):
            self._home_profile_return_pending = False
            if esc and self._home_dismiss_step(popup, attempt=attempts):
                self._home_recovery_attempts = attempts + 1
            self.next_frame()
            return False
        if any(re.search(r'是否离开活动[层区]', normalize_text(box.name))
               for box in screen_boxes):
            self._home_observe_login_overlay(screen_boxes)
            # Leave the party first, then continue the normal ESC path to
            # navigation. Do not choose its alternative activity-layer button.
            party_prompt = any('派对' in (box.name or '') for box in screen_boxes)
            party = [box for box in screen_boxes
                     if fixed_text_matches(box.name, '离开派对')
                     and .25 <= (box.x + box.width / 2) / self.width <= .5
                     and .5 <= (box.y + box.height / 2) / self.height <= .9]
            leave = [box for box in screen_boxes
                     if fixed_text_matches(box.name, '离开活动层', '离开活动区')
                     and .5 <= (box.x + box.width / 2) / self.width <= .9
                     and .5 <= (box.y + box.height / 2) / self.height <= .9]
            confirm = [box for box in screen_boxes
                       if fixed_text_matches(box.name, '确认')
                       and .5 <= (box.x + box.width / 2) / self.width <= .9
                       and .5 <= (box.y + box.height / 2) / self.height <= .9]
            if party_prompt:
                target = party[0] if len(party) == 1 else None
            else:
                target = leave[0] if len(leave) == 1 else (
                    confirm[0] if not leave and len(confirm) == 1 else None)
            if (esc and target is not None
                    and time.monotonic() >= getattr(self, '_home_after_leave_until', 0)):
                self.sleep(.01)
                self.click(target, after_sleep=2)
                # Give fading home navigation time before sending another ESC.
                self._home_after_leave_until = time.monotonic() + 4
            else:
                self.sleep(.3)
            self.next_frame()
            return False
        if return_controls:
            self._home_profile_return_pending = False
            if esc:
                self._home_confirm_fallback(screen_boxes, return_controls, known_overlay=True)
            self.next_frame()
            return False
        modal_text = [b for b in screen_boxes
                      if (fixed_text_matches(b.name, '提示', '温馨提示', '系统提示', '通知', '警告',
                                             '获得道具', '获得奖励', '签到', '每日登录', '累计登录',
                                             '累计登陆', '登录奖励')
                          or re.search(r'是否.*(?:离开|退出作战|退出战斗)', normalize_text(b.name)))
                      and .2 <= (b.x + b.width / 2) / self.width <= .8
                      and .1 <= (b.y + b.height / 2) / self.height <= .75]
        if modal_text:
            self._home_profile_return_pending = False
            if esc:
                if any(fixed_text_matches(b.name, '获得道具', '获得奖励') for b in modal_text):
                    if self._home_dismiss_step(screen_boxes, attempt=attempts):
                        self._home_recovery_attempts = attempts + 1
                else:
                    self._home_confirm_fallback(screen_boxes, [], known_overlay=True)
            self.next_frame()
            return False
        if profile:
            # Reaching this known page proves the initial home ESC was
            # accepted. Return once, then require a fresh navigation frame;
            # do not keep the old four-ESC/blank probe alive after returning.
            if esc:
                self._home_finish_login_entry()
                self._home_activity_context = False
                if shortcut is not None and self._home_click_shortcut(shortcut):
                    self._home_profile_return_pending = True
                elif self._home_dismiss_step(screen_boxes, attempt=attempts):
                    self._home_recovery_attempts = attempts + 1
                    self._home_profile_return_pending = True
                if getattr(self, '_home_profile_return_pending', False):
                    self._home_login_pending = True
                    self._home_return_settle_until = max(
                        getattr(self, '_home_return_settle_until', 0),
                        time.monotonic() + 2.0,
                    )
            self.next_frame()
            return False
        boxes = self.find_boxes(right_boxes, ['整备室', '公共区', '活动层', '招募',
                                              '战役推进', '限时开启', '巡录', '定向采购'])
        old_labels = [box for box in boxes if fixed_text_matches(box.name, '整备室', '公共区', '活动层', '招募')]
        # Full-frame OCR can merge the bottom navigation row into one box.
        navigation = {name for box in boxes for name in re.findall(
            r'战役推进|限时开启|巡录|定向采购', normalize_text(box.name))}
        feature_boxes = []
        for feature in [fL.dog_icon, fL.message_icon]:
            if result := self.find_one(feature, vertical_variance=0.002, horizontal_variance=0.002):
                feature_boxes.append(result)
        total = len(old_labels) + len(feature_boxes)
        self.log_info(f'is main ocr={len(boxes)} features={len(feature_boxes)} total={total}')
        if total >= 2 or len(navigation) >= 3 or (len(navigation) >= 2 and feature_boxes):
            if (esc and getattr(self, '_home_login_pending', False)
                    and not getattr(self, '_home_profile_return_pending', False)):
                # Login promotions can leave navigation visible behind them
                # and expose only a graphical X. Probe before accepting that
                # background, even when OCR cannot name the promotion.
                state = getattr(self, '_home_confirm_state', None)
                if state is not None and not state.get('navigation_probe', False):
                    # Closing sign-in can reveal another promotion in front
                    # of navigation. Its predecessor's input count or visual
                    # change cannot establish that this new screen is usable.
                    self._home_confirm_state = state = None
                changed = state is not None and (state.get('changed', False) or dialog_unchanged(
                    state['sample'], dialog_sample(getattr(self, 'frame', None))) is False)
                if state is None or state['step'] < 5 or not changed:
                    self._home_confirm_fallback(screen_boxes, [])
                    self._home_confirm_state['navigation_probe'] = True
                    self.next_frame()
                    return False
            self._home_finish_login_entry()
            self._home_recovery_attempts = 0
            self._home_world_escape_attempts = 0
            self._home_after_leave_until = 0
            self._home_activity_context = False
            self._home_confirm_state = None
            return True
        # Returning via the home shortcut or profile dismissal often passes
        # through brief blank/sparse fade frames without a loading banner.
        # Wait them out instead of sending ESC onto the newly revealed home
        # screen (which opens the profile page again and loops until timeout).
        if time.monotonic() < getattr(self, '_home_return_settle_until', 0):
            center_cjk = [
                b for b in screen_boxes
                if re.search(r'[\u4e00-\u9fff]{2,}', normalize_text(b.name))
                and .15 <= (b.x + b.width / 2) / self.width <= .85
                and .15 <= (b.y + b.height / 2) / self.height <= .85
            ]
            if not center_cjk:
                self.sleep(0.3)
                self.next_frame()
                return False
        # A different unknown page breaks the verified profile -> home path.
        # Its later visible navigation may still be behind an unnamed popup.
        self._home_profile_return_pending = False
        if time.monotonic() < getattr(self, '_home_after_leave_until', 0):
            self.sleep(0.3)
            self.next_frame()
            return False
        if esc:
            if activity_background and getattr(self, 'home_prefer_escape', False):
                # Activity recovery shares one budget across known menus,
                # unknown pages and popups. Changing pages cannot reset it.
                if self._home_dismiss_step(screen_boxes, attempt=attempts, allow_blank=False):
                    self._home_recovery_attempts = attempts + 1
                self.next_frame()
                return None
            world_check = getattr(self, '_food_is_world', None)
            if callable(world_check):
                activity_world = world_check(screen_boxes)
            else:
                activity_world = has_activity_world_icons(getattr(self, 'frame', None))
            if activity_world or activity_background:
                world_attempts = getattr(self, '_home_world_escape_attempts', 0)
                if self._home_dismiss_step(attempt=world_attempts, allow_blank=False):
                    self._home_world_escape_attempts = world_attempts + 1
            elif getattr(self, '_home_login_probe_remaining', 0) > 0:
                # Animated login prompts can be absent or unreadable. The user
                # confirmed any edge click enters the game; no text is needed.
                # Each burst is followed by a fresh frame. Known overlays above
                # still take priority, then normal ESC/dialog recovery follows.
                self.log_info('登录进入：右上角连续点击，继续检查登录后弹窗和导航')
                self._home_blank_step()
                self._home_login_probe_remaining -= 1
                self._home_login_pending = True
            else:
                self._home_confirm_fallback(screen_boxes, [])
        self.next_frame()
        return None

    def click(self, x: Union[float, Box, List[Box]] = 0.0, y: Union[float, int] = 0.0, move_back=False, name=None,
              interval=-1, move=True,
              down_time=0.01, after_sleep=0, key="left"):
        frame = self.frame
        super().click(x, y, move_back=move_back, name=name, move=move, down_time=0.04, after_sleep=after_sleep,
                      interval=interval, key=key)
        if self.debug:
            self.screenshot('click', frame=frame)

    def back(self, after_sleep=0):
        frame = self.frame
        self.send_key('esc', down_time=0.04, after_sleep=after_sleep)
        if self.debug:
            self.screenshot('back', frame=frame)

    def free_layer_click(self, x=0, y=0, move_back=False, name=None, interval=-1, move=True,
                         down_time=0.01, after_sleep=0, key="left"):
        frame = self.frame
        self.send_key_down('alt')
        self.click(x, y, move_back=move_back, name=name, move=move, down_time=down_time, after_sleep=after_sleep,
                   interval=interval, key=key)
        self.send_key_up('alt')
        if self.debug:
            self.screenshot('free_layer_click', frame=frame)

    def click_with_key(self, hold_key, result, delay1=1, delay2=0.5, after_sleep=0):
        def start_task1():
            self.send_key(key=hold_key, down_time=delay1)

        def start_task2():
            time.sleep(delay2)  # 控制任务2启动延迟
            self.click(result)

        t1 = threading.Thread(target=start_task1)
        t2 = threading.Thread(target=start_task2)
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        self.sleep(after_sleep)

    def find_top_right_count(self):
        result = self.ocr(0.89, 0.01, 0.99, 0.1, match=re.compile(r"^\d+/\d+$"), box='top_right')
        if not result:
            raise Exception('找不到当前体力或票')
        return int(result[0].name.split('/')[0])

    def find_cost(self, boxes=None, default=30):
        boundary = self.box_of_screen(0.48, 0.56, 0.57, 0.7)
        if not boxes:
            boxes = self.ocr(box=boundary)

        if costs := self.find_boxes(boxes, match=number_re, boundary=boundary):
            cost = int(costs[0].name)
        else:
            cost = default
        return cost

    def out_free_layer(self):
        self.info_set('current_task', 'out_free_layer')
        while not self.wait_click_ocr(match=['确认'], time_out=2):
            self.back()
            self.sleep(2)

    def is_free_layer(self, time_out=20, every_time=1):
        # PC builds can render hotkey labels as white blocks. Use the same
        # unobstructed-world check as food/navigation before the area gate;
        # checking only hotkeys here prevents those fallbacks from ever running.
        world_check = getattr(self, '_food_is_world', None)
        if callable(world_check) and not self.is_adb():
            if every_time <= 0 or time_out < 0:
                raise ValueError('活动世界等待时间无效')
            deadline = time.monotonic() + time_out
            popup_attempts = 0
            for _ in range(max(1, int(time_out / every_time) + 1)):
                self.next_frame()
                boxes = self.ocr() or []
                if time_out > 0 and time.monotonic() >= deadline:
                    return False
                if world_check(boxes):
                    return True
                if time_out > 0 and (self.has_recovery_popup(boxes) or any(
                        self.popup_close_pattern.search(normalize_text(box.name))
                        for box in boxes)):
                    if self.dismiss_popup_step(boxes, attempt=popup_attempts):
                        popup_attempts += 1
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                # SDK sleep services pause/cancel; never busy-wait on a load.
                self.sleep(min(every_time, remaining))
            return False

        max_count = int(time_out / every_time)

        for _ in range(max_count):
            result = self.wait_ocr(
                match=['Esc', 'P', 'M', 'F1', 'F2', 'F3', 'F4'],
                settle_time=every_time,
                box=self.box.top,
                time_out=0
            )

            if result and len(result) >= 5:
                return True

        return False

    def break_if_not_enough(self):
        if self.wait_ocr(match=re.compile('坍塌晶条'), time_out=2, log=True):
            self.wait_click_ocr(match=['取消'], after_sleep=2, time_out=2, raise_if_not_found=True)
            return True
        return False

    def back_if_not_ocr_match(self, match, box=None, max_back_count=1, raise_if_not_found=False):
        for count in range(max_back_count + 1):
            temp_raise_if_not_found = False
            if count == max_back_count:
                temp_raise_if_not_found = True
            if self.wait_ocr(match=match, box=box, raise_if_not_found=temp_raise_if_not_found):
                return
            else:
                self.back(after_sleep=2)
        return

    def fast_combat(self, *, set_cost, battle_max=10, plus_x=0.616, plus_y=0.52, click_all=False,
                    activity=False):
        """Sweep once and return an observed balance; uncertain states raise."""
        if type(set_cost) is not int or set_cost <= 0 or type(battle_max) is not int or battle_max <= 0:
            raise ValueError('自律消耗和次数上限必须为正整数')
        click_all = click_all or activity
        deadline = time.monotonic() + 90
        resource_re = re.compile(r'^\s*\d+(?:\s*/\s*\d+)?\s*$')
        close_re = fixed_pattern('点击空白处关闭', '点击屏幕任意位置继续', '点击任意位置继续')
        reward_re = fixed_pattern('获得道具', '获得奖励')

        def fail(reason):
            self.log_error('自律未完成：' + reason)
            self.screenshot('fast_combat_failed')
            raise RuntimeError('自律未完成：' + reason)

        def check_deadline():
            if time.monotonic() >= deadline:
                fail('等待页面推进超时')

        def click_current(*args, **kwargs):
            check_deadline()
            self.click(*args, **kwargs)

        def read_screen():
            check_deadline()
            self.next_frame()
            boxes = self.ocr(log=True) or []
            check_deadline()
            # A currency name can also be a reward. Only a title + close prompt
            # without confirmation controls identifies that result panel.
            reward_panel = (self.find_boxes(boxes, reward_re)
                            and self.find_boxes(boxes, close_re, self.box.bottom)
                            and not self.find_boxes(boxes, ['确认', '取消']))
            if self.find_boxes(boxes, re.compile('坍塌晶条')) and not reward_panel:
                cancels = self.find_boxes(boxes, '取消')
                if len(cancels) == 1:
                    click_current(cancels[0], after_sleep=0.5)
                fail('出现补充资源请求，已停止自律')
            return boxes

        def resource_count():
            # Preserve the existing header ROI and integer/fraction formats.
            counts = self.ocr(match=resource_re, box=self.box_of_screen(0.84, 0, 0.99, 0.10)) or []
            check_deadline()
            if len(counts) != 1:
                fail('无法唯一识别当前体力或票券')
            value = re.fullmatch(r'\s*(\d+)(?:\s*/\s*(\d+))?\s*', counts[0].name or '')
            if not value or (value[2] is not None and int(value[2]) == 0):
                fail('当前体力或票券格式无效')
            return int(value[1])

        def confirm_control(boxes):
            confirms = self.find_boxes(boxes, '确认')
            has_back = self.find_boxes(boxes, ['取消', '上一步']) or (
                self.find_boxes(boxes, '上') and self.find_boxes(boxes, '一步'))
            if len(confirms) != 1 or not has_back:
                fail('未确认自律准备弹窗，停止点击')
            return confirms[0]

        if not self.wait_click_ocr(match=['自律'], box=self.box.bottom_right, time_out=10,
                                   after_sleep=2, raise_if_not_found=True):
            fail('找不到自律入口')
        boxes = read_screen()
        next_steps = self.find_boxes(boxes, '下一步', self.box.bottom_right)
        if next_steps:
            if len(next_steps) != 1:
                fail('下一步按钮不唯一')
            click_current(next_steps[0], after_sleep=1)
            boxes = read_screen()
        confirm_control(boxes)
        current = resource_count()
        count = current // set_cost
        if not click_all:
            count = min(count, battle_max)
        self.info_set('current_stamina', current)
        self.info_set('battle_cost', set_cost)
        self.info_set('battle_max', battle_max)
        self.info_set('can_fast_count', count)
        self.info_set('click_battle_plus', 0)

        if count <= 0:
            cancels = self.find_boxes(boxes, '取消')
            if len(cancels) != 1:
                fail('资源不足且无法确认取消按钮')
            click_current(cancels[0], after_sleep=0.5)
        else:
            # These are the original normal/directional/max slider controls.
            # Revalidate the modal before each adjustment and the final confirm.
            adjustments = 1 if click_all else count - 1
            for _ in range(adjustments):
                boxes = read_screen()
                confirm_control(boxes)
                click_current(0.65 if click_all else plus_x, 0.52 if click_all else plus_y,
                              after_sleep=0.2)
                self.info_incr('click_battle_plus')
            boxes = read_screen()
            confirm = confirm_control(boxes)
            click_current(confirm, after_sleep=2)

        reward_seen = popup_closed = False
        close_count = 0
        for _ in range(40):
            boxes = read_screen()
            # The old "if self.click(前往)" used stale boxes and an always-None
            # click return. Do not turn that into new automatic item deletion.
            if self.find_boxes(boxes, '前往'):
                fail('出现前往处理提示，请确认仓库或当前阻塞原因')
            reward_seen = reward_seen or bool(self.find_boxes(boxes, reward_re))
            closes = self.find_boxes(boxes, close_re, self.box.bottom)
            if closes:
                if len(closes) != 1 or close_count >= 3:
                    fail('奖励浮层未关闭或关闭提示不唯一')
                click_current(closes[0], after_sleep=0.5)
                popup_closed = reward_seen
                close_count += 1
                continue
            modal_controls = self.find_boxes(boxes, ['确认', '取消', '上一步'])
            on_stage = self.find_boxes(boxes, '自律', self.box.bottom_right)
            if on_stage and not modal_controls and (count <= 0 or popup_closed):
                observed = resource_count()
                if count > 0 and observed >= current:
                    fail('领取后资源未减少，不能确认自律完成')
                self.info_set('remaining_stamina', observed)
                return observed
            self.sleep(0.35)
        fail('未确认奖励关闭并返回自律页面')

    def click_box_by_match_position(self, box: Union[Box, list[Box]], match: Union[str, re.Pattern], after_sleep=None):
        if isinstance(box, list):
            box = box[0]
        text = box.name

        # 找匹配位置
        if isinstance(match, str):
            start = text.find(match)
            if start == -1:
                return self.click_box(box)
            end = start + len(match)

        else:  # regex
            m = match.search(text)
            if not m:
                return self.click_box(box)
            start = m.start()
            end = m.end()

        mid = (start + end) / 2
        ratio = mid / len(text)

        x = box.x
        y = box.y
        w = box.width
        h = min(box.height, int(30/1080 * self.height))  # 限制高度，避免匹配到下方的按钮

        click_y = y + h // 2

        if ratio < 0.33:
            click_x = x + h
        elif ratio > 0.66:
            click_x = x + w - h
        else:
            click_x = x + w // 2

        self.click(click_x, click_y, after_sleep=after_sleep)

    def fast_disassemble_loop(self, model_re):
        while self.wait_click_ocr(match=['快捷选择'], after_sleep=2):
            ocr_select_num = self.wait_ocr(
                match=re.compile(model_re),
                box=self.box.bottom_right
            )

            if not ocr_select_num:
                self.back(after_sleep=2)
                break

            self.wait_click_ocr(match=['拆解'], box=self.box.bottom_right, after_sleep=2)
            self.wait_pop_up(count=1)

    def enter_fast_disassemble(self):
        # 拆解入口是硬条件
        if not self.wait_click_ocr(match=['拆解'], box=self.box.top_right, after_sleep=2):
            return False

        # 以下是“尽力而为”的筛选条件
        self.wait_click_ocr(match=['工业级及以下未培养'], after_sleep=2)
        self.wait_click_ocr(match=['精密级及以下未培养'], after_sleep=2)

        return True

    def loop_click_ocr(self, match_list, box=None, pop_up_count=1, sleep_after_click=0.5):
        """
        循环点击 OCR 匹配元素，直到找不到为止。
        处理弹窗 pop_up_count。
        """
        if box is None:
            box = self.box.bottom_right
        while self.wait_click_ocr(match=match_list, box=box, raise_if_not_found=False, after_sleep=sleep_after_click):
            if pop_up_count:
                self.wait_pop_up(count=pop_up_count)

    def wait_pop_up(self, time_out=15, other=None, box=None, count=100):
        if box is None:
            box = self.box.bottom
        start = time.time()
        check = pop_ups.copy()
        if other:
            if isinstance(other, list):
                check += other
            else:
                check.append(other)
        found_count = 0
        while self.wait_ocr(match=pop_ups, box=box, settle_time=2, time_out=int(time_out - (time.time() - start)),
                            raise_if_not_found=False) and found_count < count:
            found_count += 1
            self.back(after_sleep=3)

    def press_keys_sequence(self, keys, times, sleep_between=0.5, sleep_after_last=False):
        """
        按顺序按下按键，每次按键后等待 sleep_between 秒，可选择最后一个按键后不等待。
        当按键持续时间为 0 时，不传 down_time 参数给 send_key。
        """
        for i, (key, t) in enumerate(zip(keys, times)):
            if t:  # t != 0
                self.send_key(key, down_time=t)
            else:  # t == 0
                self.send_key(key)
            if i < len(keys) - 1 or sleep_after_last:
                self.sleep(sleep_between)

    def run_steps_with_retry_and_rollback(self, steps):
        """
        执行带重试与回退机制的步骤序列。

        参数:
            steps: List[List[Callable, bool, bool]]
                每个元素为 [func, retry_on_fail, rollback_on_fail]
                - func: 无参可调用对象，成功返回 True，失败返回 False
                - retry_on_fail: 是否允许重试（最多尝试 2 次）
                - rollback_on_fail: 失败且未达重试上限时，是否回退到上一步

        返回:
            bool: 全部成功返回 True，中途失败返回 False
        """
        if not steps:
            return True

        retries = [0] * len(steps)
        i = 0

        while 0 <= i < len(steps):
            func, retry_on_fail, rollback_on_fail = steps[i]

            # 执行当前步骤
            try:
                success = func()
            except Exception as e:
                success = False

            if success:
                retries[i] = 0
                i += 1
                continue

            # === 处理失败 ===
            if retry_on_fail:
                retries[i] += 1
                if retries[i] >= 2:
                    return False
            else:
                return False

            # 决定是否回退
            if rollback_on_fail and i > 0:
                i -= 1
            # 否则：留在当前步，下一轮重试（因 i 未变）

        return True
    def kill_all_related_processes(self):
        """尝试杀死游戏进程和本软件自身进程（除当前进程外）"""
        import os, sys
        import win32process, win32gui, win32api, win32con
        import psutil

        # 1. 杀死游戏进程
        try:
            hwnd = getattr(self, "hwnd", None)
            if hwnd is not None:
                hwnd_val = getattr(hwnd, "hwnd", None)
                if hwnd_val:
                    tid, pid = win32process.GetWindowThreadProcessId(hwnd_val)
                    handle = win32api.OpenProcess(win32con.PROCESS_TERMINATE, False, pid)
                    win32api.TerminateProcess(handle, 0)
                    win32api.CloseHandle(handle)
                    self.log_info(f"已终止游戏进程 pid={pid}", notify=True)
                else:
                    self.log_info("未获取到 hwnd，无法终止游戏进程", notify=True)
            else:
                self.log_info("未获取到 hwnd 属性，无法终止游戏进程", notify=True)
        except Exception as e:
            self.log_info(f"终止游戏进程失败: {e}", notify=True)
        # 2. 杀死本软件所有同名进程（除当前进程）
        try:
            current_pid = os.getpid()
            exe_name = psutil.Process(current_pid).name()
            for proc in psutil.process_iter(["pid", "name"]):
                if proc.info["name"] == exe_name and proc.info["pid"] != current_pid:
                    try:
                        proc.kill()
                        self.log_info(f"已终止本软件进程 pid={proc.info['pid']}", notify=True)
                    except Exception as e2:
                        self.log_info(f"终止本软件进程失败: {e2}", notify=True)
        except Exception as e:
            self.log_info(f"查找/终止本软件进程失败: {e}", notify=True)
