"""Select the requested resource/weapon in the pass's known choice dialogs."""

import re
import time

from src.tasks.FixedText import fixed_pattern, fixed_text_matches

import cv2
from ok import Box

from src.tasks.LocalOcr import enlarged_region


class PassChoiceRewardMixin:
    pass_choice_timeout = 120
    pass_choice_max_frames = 200
    pass_choice_title_labels = ('拂晓之光补给包', '破晓天光补给包', '标准武器自选礼箱', '远行守护自选礼箱')
    pass_choice_titles = fixed_pattern(*pass_choice_title_labels)
    # "开启中" describes an activity's state; it is not the gift's 开启
    # control. Keep containment for decorated action labels, and distinguish
    # status grammar independently of the event name or its screen position.
    # fixed_pattern also excludes 未开启/已开启/开启条件 and other non-actions.
    pass_open_action_pattern = re.compile(
        r'\A(?![\s\S]*(?:限时开启|(?:即将|正在|已经)开启|'
        r'开启(?:中|时间|日期|倒计时|状态|说明|完成)|(?:距离|距).*开启))'
        + fixed_pattern('开启').pattern)
    pass_choice_action_pattern = re.compile(
        '(?:' + fixed_pattern('下一个', '下ー个').pattern + '|' + pass_open_action_pattern.pattern + ')')
    # 下一 is an incomplete OCR fragment, unlike the full action labels.
    # Accept it only as its own decorated token, not inside 下一期活动.
    pass_progress_pattern = re.compile(
        '(?:' + pass_choice_action_pattern.pattern + '|' + fixed_pattern('下一步').pattern
        + r'|\A[\W_]*下一[\W_]*\Z)')
    pass_open_question_pattern = re.compile(r'(?:是否|要不要|确定要|确认要).*开启')

    def _pass_choice_observation(self, boxes):
        """Supplement missed dialog labels from this same frame, never a later one."""
        titles = self._pass_find(boxes, self.pass_choice_titles, (.28, .18, .74, .31))
        prompt_pattern = fixed_pattern('请在以上奖励中选择1项')
        prompt_region = (.32, .62, .70, .72)
        prompts = self._pass_find(boxes, prompt_pattern, prompt_region)
        if not titles and not prompts:
            return boxes
        config = getattr(self, 'config', {})
        names = [
            config.get('拂晓之光补给包奖励', '坍塌晶条'),
            config.get('标准武器自选', '野兔'),
            config.get('远行守护自选', '绝密手稿'),
        ]
        valid_names = [name for name in names if isinstance(name, str) and name.strip()]
        target_pattern = fixed_pattern(*valid_names) if valid_names else fixed_pattern('坍塌晶条')
        groups = ((self.pass_choice_titles, (.28, .18, .74, .31)),
                  (prompt_pattern, prompt_region), (fixed_pattern('取消'), (.28, .69, .49, .80)),
                  (target_pattern, (.21, .31, .80, .63)))
        missing = [(pattern, region) for pattern, region in groups
                   if not self._pass_find(boxes, pattern, region)]
        missing_action = not self._pass_choice_actions(boxes)
        if not missing and not missing_action:
            return boxes
        # Keep every original warning and every ambiguous reading. A clearer
        # crop must not erase a payment prompt or make two controls into one.
        local = enlarged_region(self, (.20, .17, .80, .82))
        if not local:
            return boxes
        result = list(boxes)
        for pattern, region in groups:
            observed = self._pass_find(result, pattern, region)
            for candidate in self._pass_find(local, pattern, region):
                if not any(self._pass_same_choice_label(candidate, original) for original in observed):
                    result.append(candidate)
                    observed.append(candidate)
        actions = self._pass_choice_actions(boxes)
        for candidate in self._pass_choice_actions(local):
            if not any(self._pass_same_choice_label(candidate, original) for original in actions):
                result.append(candidate)
                actions.append(candidate)
        result.extend(self._pass_find(
            local, re.compile('.*(?:公告|维护通知|更新说明|退出游戏|返回登录|购买|充值|支付|售价|价格|￥|¥|\\d+元).*|确认|确定')))
        if not self._pass_choice_actions(result) and self._pass_choice_cancel_control(result) is not None:
            # The whole panel can still yield only "下-". A same-frame crop
            # of the established action ROI reads the complete label; never
            # infer a next action from that incomplete fragment itself.
            action_local = enlarged_region(self, (.50, .69, .73, .80))
            result.extend(self._pass_choice_actions(action_local))
            result.extend(self._pass_find(
                action_local, re.compile('.*(?:公告|维护通知|更新说明|退出游戏|返回登录|购买|充值|支付|售价|价格|￥|¥|\\d+元).*|确认|确定')))
        return result

    @staticmethod
    def _pass_same_choice_label(first, second):
        """Deduplicate two OCR readings of one label, preserving separate controls."""
        if not (fixed_text_matches(first.name, second.name) or fixed_text_matches(second.name, first.name)):
            return False
        area = min(first.width * first.height, second.width * second.height)
        overlap_width = min(first.x + first.width, second.x + second.width) - max(first.x, second.x)
        overlap_height = min(first.y + first.height, second.y + second.height) - max(first.y, second.y)
        return (area > 0 and overlap_width > 0 and overlap_height > 0
                and overlap_width * overlap_height / area >= .5)

    def _pass_choice_actions(self, boxes):
        """Read the action label, including its observed split OCR boxes."""
        region = (.50, .69, .73, .80)
        actions = []
        for action in self._pass_find(boxes, self.pass_choice_action_pattern, region):
            # The November 8 crop read the horizontal glyph as U+30FC.
            # Canonicalize this known action only here, preserving source OCR
            # and the same page's retry identity across full/crop readings.
            if fixed_text_matches(action.name, '下ー个'):
                action = Box(action.x, action.y, action.width, action.height, name='下一个')
            actions.append(action)
        # 2026-10-01: the actual '下一个' button was split into '下一' and
        # '个'. Join only these complete adjacent parts inside the button ROI;
        # a lone '下一' never authorizes advancing a reward choice.
        for first, last, name in (('下一', '个', '下一个'), ('开', '启', '开启')):
            starts = self._pass_find(boxes, first, region)
            ends = self._pass_find(boxes, last, region)
            for start in starts:
                for end in ends:
                    action = self._pass_join_action(start, end, name)
                    if action is not None:
                        actions.append(action)
        return actions

    def _pass_choice_cancel_control(self, boxes):
        """Cancel only our known gift panel when failed claims need recovery."""
        titles = self._pass_find(boxes, self.pass_choice_titles, (.28, .18, .74, .31))
        prompt = self._pass_find(boxes, fixed_pattern('请在以上奖励中选择1项'), (.32, .62, .70, .72))
        cancels = self._pass_find(boxes, fixed_pattern('取消'), (.28, .69, .49, .80))
        if not len(titles) == len(prompt) == len(cancels) == 1:
            return None
        if sum(fixed_text_matches(titles[0].name, name) for name in self.pass_choice_title_labels) != 1:
            return None
        if (len(self._pass_find(boxes, fixed_pattern('取消'))) != 1
                or len(self._pass_find(boxes, self.pass_choice_action_pattern)) > 1
                or len(self._pass_choice_actions(boxes)) > 1
                or self._pass_find(boxes, self.pass_open_question_pattern)
                or self._pass_find(boxes, fixed_pattern('确认', '确定'))
                or self._pass_find(boxes, r'.*(?:公告|维护通知|更新说明|退出游戏|返回登录).*')
                or self._pass_find(boxes, r'.*(?:购买|充值|支付|售价|价格|￥|¥|\d+元).*',
                                   (.21, .15, .80, .80))):
            return None
        return cancels[0]

    @staticmethod
    def _pass_join_action(start, end, name):
        overlap = min(start.y + start.height, end.y + end.height) - max(start.y, end.y)
        gap = end.x - (start.x + start.width)
        if (end.x <= start.x or min(start.width, end.width, start.height, end.height) <= 0
                or overlap < min(start.height, end.height) * .5
                or not -.35 * min(start.width, end.width) <= gap <= max(start.height, end.height) * .75):
            return None
        left, top = min(start.x, end.x), min(start.y, end.y)
        right, bottom = max(start.x + start.width, end.x + end.width), max(
            start.y + start.height, end.y + end.height)
        return Box(left, top, right - left, bottom - top, name=name)

    @staticmethod
    def _pass_choice_selected(frame, target):
        """Read the orange check at the right of the matched three-column card."""
        if frame is None or frame.ndim != 3 or min(frame.shape[:2]) < 360:
            return False
        height, width = frame.shape[:2]
        x = (target.x + target.width / 2) / width
        y = (target.y + target.height / 2) / height
        column = min(2, max(0, int((x - .21) / .194)))
        left = .215 + column * .194
        crop = frame[round((y - .019) * height):round((y + .019) * height),
                     round((left + .145) * width):round((left + .175) * width), :3]
        if crop.size == 0:
            return False
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        orange = cv2.inRange(hsv, (5, 140, 160), (30, 255, 255))
        white = cv2.inRange(hsv, (0, 0, 190), (179, 90, 255))
        return (orange > 0).mean() > .13 and (white > 0).mean() > .05

    def _pass_choice_step(self, boxes, state, deadline):
        """Return None off-dialog, handled after a bounded step, or failed."""
        boxes = self._pass_choice_observation(boxes)
        titles = self._pass_find(boxes, self.pass_choice_titles, (.28, .18, .74, .31))
        if not titles:
            state['stable'] = 0
            return None

        def fail(reason):
            self._pass_reward_failed(reason)
            return 'failed'

        if len(titles) != 1:
            return fail('礼包标题不唯一，未选择奖励')
        if (self._pass_find(boxes, r'.*(?:公告|维护通知|更新说明|退出游戏|返回登录).*')
                or self._pass_find(boxes, r'.*(?:购买|充值|支付|售价|价格|￥|¥|\d+元).*',
                                   (.21, .15, .80, .80))):
            state['stable'] = 0
            return fail('礼包上存在其他确认或消费提示，未开启')
        prompt = self._pass_find(boxes, fixed_pattern('请在以上奖励中选择1项'), (.32, .62, .70, .72))
        actions = self._pass_choice_actions(boxes)
        cancels = self._pass_find(boxes, fixed_pattern('取消'), (.28, .69, .49, .80))
        if (len(actions) > 1 or len(cancels) > 1
                or len(self._pass_find(boxes, self.pass_choice_action_pattern)) > 1
                or self._pass_find(boxes, self.pass_open_question_pattern)
                or self._pass_find(boxes, fixed_pattern('确认', '确定'))):
            return fail('礼包控件不唯一，未开启')
        if not len(prompt) == len(actions) == len(cancels) == 1:
            state['stable'] = 0
            self.sleep(.3)
            return 'handled'
        title_labels = [name for name in self.pass_choice_title_labels if fixed_text_matches(titles[0].name, name)]
        action_labels = [name for name in ('下一个', '开启') if fixed_text_matches(actions[0].name, name)]
        if len(title_labels) != 1 or len(action_labels) != 1:
            return fail('礼包标题或操作包含多个类别，未猜选奖励')
        # OCR decorations do not create a new gift or reset its retry budget.
        title = title_labels[0]
        pages = self._pass_find(boxes, r'\d+/\d+', (.40, .15, .60, .235))
        if len(pages) > 1:
            return fail('礼包页码不唯一')
        page = re.sub(r'\s+', '', pages[0].name) if pages else ''
        action = action_labels[0]
        previous = state.get('page')
        # A missing counter is not evidence of a new box. Learning its first
        # value also keeps the attempts already spent on this title/button.
        same_page = (previous is not None and previous[0] == title and previous[2] == action
                     and (not page or not previous[1] or page == previous[1]))
        if not same_page:
            state['pages'] = state.get('pages', 0) + 1
            if state['pages'] > 30:
                return fail('礼包页数超过本次处理上限')
            state.update(select_attempts=0, action_attempts=0, scrolls=0, stable=0)
        state['page'] = (title, page or (previous[1] if same_page else ''), action)
        state['stable'] += 1
        if state['stable'] < 2:
            self.sleep(.25)
            return 'handled'

        config = getattr(self, 'config', {})
        if title in ('拂晓之光补给包', '破晓天光补给包'):
            desired = config.get('拂晓之光补给包奖励', '坍塌晶条')
        elif title == '远行守护自选礼箱':
            desired = config.get('远行守护自选', '绝密手稿')
        elif title == '标准武器自选礼箱':
            desired = config.get('标准武器自选', '野兔')
        else:
            return fail('未知自选礼包类型，未猜选奖励：' + title)
        if not isinstance(desired, str) or not desired.strip():
            return fail('自选奖励名称为空，请填写巡录领奖设置')
        desired = re.sub(r'\s+', '', desired)
        targets = self._pass_find(boxes, fixed_pattern(desired), (.21, .31, .80, .63))
        if len(targets) > 1:
            return fail('礼包目标名称不唯一：' + desired)
        self.sleep(.01)
        if time.monotonic() >= deadline:
            return fail('礼包处理超时')
        if not targets:
            if state['scrolls'] >= 6:
                return fail('礼包内未找到配置的奖励：' + desired)
            # Scroll inside the card list; preserve identity and action limits.
            self.scroll_relative(.70, .50, -3)
            state['scrolls'] += 1
            state['stable'] = 0
            self.sleep(.5)
            return 'handled'
        target = targets[0]
        if not self._pass_choice_selected(getattr(self, 'frame', None), target):
            if state['select_attempts'] >= 4:
                return fail('礼包奖励点选4次仍未选中：' + desired)
            state['select_attempts'] += 1
            self.info_set('巡录自选奖励', desired)
            self.click(target, after_sleep=.4 if state['select_attempts'] == 1 else .8)
            return 'handled'
        if state['action_attempts'] >= 4:
            return fail('礼包按钮点击4次仍未推进：' + actions[0].name)
        state['action_attempts'] += 1
        self.info_set('巡录礼包', f'{title}：{desired}，{actions[0].name}，尝试{state["action_attempts"]}/4')
        self.click(actions[0], after_sleep=1.0 if state['action_attempts'] == 1 else 1.5)
        return 'handled'
