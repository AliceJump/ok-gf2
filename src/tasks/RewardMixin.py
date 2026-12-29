"""Bounded PC reward flows adapted from MaaGF2Exilium's PC pipelines.

See THIRD_PARTY_NOTICES.md and docs/dev/MAA_PORTING.md for provenance.
Only act on recognized page controls; never treat an unknown screen as success.
"""

import re
import time

from src.tasks.FixedText import fixed_pattern, normalize_text
from src.tasks.MailRecognition import (
    mail_controls_visible,
    mail_feedback_candidates,
    mail_frame_snapshot,
    mail_page_visible,
    new_mail_feedback,
)


def _reward_label_pattern(labels, english):
    # Preserve existing English case-insensitive whole-label semantics;
    # e.g. AlreadyClaimed must not become a Claim button.
    return re.compile(fixed_pattern(*labels).pattern + r'|^(?:' + english + r')$', re.I)


CLOSE_RE = _reward_label_pattern(('点击空白处关闭', '点击空白关闭', '点击屏幕任意位置继续', '点击任意位置继续'), r'Tapanywheretoclose')
REWARD_RE = _reward_label_pattern(('获得道具', '获得奖励'), r'Rewards?Obtained|ItemsObtained')
PROFILE_RE = _reward_label_pattern(('个人信息',), r'PersonalInformation|Profile')
CLAIM_RE = _reward_label_pattern(('领取',), r'Claim|Collect')
SUPPORT_EMPTY_RE = re.compile(r"暂无助战奖励|暂无可领取奖励|无可领取奖励|今日助战奖励已领取|Nosupportrewards", re.I)
SUPPORT_LABEL_RE = re.compile(r"助战人形|SupportDolls?", re.I)
COUNTER_NUMBER = r"(?:\d+|\d{1,3}(?:[,，]\d{3})+)"
COUNTER_RE = re.compile(rf"^({COUNTER_NUMBER})/({COUNTER_NUMBER})$")
BLESSING_PAGE_RE = re.compile(r"每日祝福次数|DailyBlessings?", re.I)
BLESSING_EMPTY_RE = re.compile(r"今日祝福次数已用尽|祝福次数不足|祝福次数已达上限|暂无可祝福|暂无动态|没有可祝福|已全部祝福|Noblessings?remaining", re.I)
BLESS_RE = _reward_label_pattern(('一键祝福', '键祝福'), r'BlessAll')
MAIL_EMPTY_RE = fixed_pattern('无可领取物品', '没有可领取物品', '暂无可领取物品',
                              '无可领取附件', '没有可领取附件', '已无可领取物品')


class RewardMixin:
    reward_max_frames = 24
    reward_timeout = 35

    @staticmethod
    def _reward_counter(text):
        match = COUNTER_RE.fullmatch(re.sub(r"\s+", "", text or ""))
        if match is None:
            return None
        return tuple(int(re.sub(r"[,，]", "", part)) for part in match.groups())

    def _reward_find(self, boxes, pattern, region=None):
        for box in boxes:
            text = normalize_text(box.name)
            if not pattern.search(text):
                continue
            if region:
                x = (box.x + box.width / 2) / self.width
                y = (box.y + box.height / 2) / self.height
                if not (region[0] <= x <= region[2] and region[1] <= y <= region[3]):
                    continue
            return box
        return None

    def _reward_frames(self):
        deadline = time.monotonic() + self.reward_timeout
        for _ in range(self.reward_max_frames):
            if time.monotonic() >= deadline:
                break
            self.next_frame()
            yield self.ocr() or []
            # Framework sleep also checks task stop/pause; do not use time.sleep.
            self.sleep(0.35)

    def _reward_failed(self, label, reason):
        self.info_set(label, "未完成：" + reason)
        self.log_error(f"{label}：{reason}")
        self.screenshot("reward_" + label + "_failed")
        return False

    def _reward_done(self, label, detail):
        self.ensure_main()
        self.info_set(label, detail)
        self.log_info(f"{label}：{detail}")
        return True

    def _mail_is_page(self):
        frame = getattr(self, 'frame', None)
        return mail_page_visible(frame) or mail_controls_visible(frame, self.ocr)

    def _mail_feedback(self):
        # Read only known transient feedback in the middle/top of the screen.
        # This flow does not log mail text or infer inventory/claimability.
        boxes = self.ocr(x=.2, y=.05, to_x=.8, to_y=.67,
                         match=re.compile(MAIL_EMPTY_RE.pattern + '|' + REWARD_RE.pattern)) or []
        return mail_feedback_candidates(boxes, self.width, self.height)

    def collect_mail_rewards(self):
        """Claim at most three times, stopping on newly observed mail feedback."""
        label = "邮件"
        self._mail_skip_reason = None
        self.ensure_main()
        self.info_set("current_task", label)
        if self.is_adb():
            return self._reward_failed(label, "此领奖流程适用于 PC 客户端")
        self.send_key("m", after_sleep=0.6)
        deadline = time.monotonic() + self.reward_timeout
        attempts = 0

        def input_ready():
            # Framework sleep checks pause/cancel before every active input.
            self.sleep(.01)
            return time.monotonic() < deadline

        for _ in range(3):
            ready = False
            # Wait for the mailbox or a preceding reward animation. Recheck
            # visual anchors before every claim; never click another page at
            # the mailbox coordinates merely because M was sent earlier.
            for observation in range(4):
                if not input_ready():
                    break
                self.next_frame()
                if time.monotonic() >= deadline:
                    break
                if self._mail_is_page():
                    ready = True
                    break
                if not attempts and observation == 3:
                    # Save the unrecognized view before sleep/return-home
                    # invalidates the current frame. Do not log message text.
                    self.screenshot('mail_page_unconfirmed')
                    break
                if attempts and observation < 3:
                    if not input_ready():
                        break
                    self.click(.985, .05, after_sleep=.6)
                else:
                    self.sleep(.5)
            if not ready or not input_ready():
                break
            # A matching phrase already printed in the mail body is not a
            # new toast. Snapshot only these fixed feedback tokens before the
            # click, then require a new token after this claim.
            baseline = self._mail_feedback()
            baseline_frame = mail_frame_snapshot(getattr(self.executor, '_frame', None))
            if not input_ready():
                break
            self.log_info(f'邮件：尝试领取全部 {attempts + 1}/3')
            self.click(.218, .944, after_sleep=.25)
            attempts += 1
            reward_seen = False
            for _ in range(4):
                if not input_ready():
                    break
                self.next_frame()
                feedback = new_mail_feedback(
                    self._mail_feedback(), baseline, self.width, self.height,
                    baseline_frame, getattr(self.executor, '_frame', None))
                if not input_ready():
                    break
                if 'empty_or_limit' in feedback:
                    self._mail_skip_reason = '邮件提示“无可领取物品或有道具库存达到上限”，未确认领取'
                    return self._reward_done(label, self._mail_skip_reason)
                if 'empty' in feedback:
                    return self._reward_done(label, '已确认无可领取物品')
                if 'reward' in feedback:
                    reward_seen = True
                    break
                self.sleep(.25)
            if not input_ready():
                break
            # Close known reward overlays before navigation. Seeing the new
            # reward feedback is enough to stop submitting Claim All again.
            self.click(.985, .05, after_sleep=.6)
            if reward_seen:
                return self._reward_done(label, '已领取邮件奖励')

        detail = (f"已尝试领取{attempts}次；无响应按设置跳过" if attempts
                  else "未确认邮箱页面，按设置跳过")
        # Returning home is still required before the following free gifts.
        # A cancelled task or failed navigation propagates instead of claiming
        # success; absence of mail feedback is explicitly allowed to continue.
        self._mail_skip_reason = detail
        return self._reward_done(label, detail)

    def collect_support_rewards(self):
        label = "助战奖励"
        self.ensure_main()
        self.info_set("current_task", label)
        if self.is_adb():
            return self._reward_failed(label, "此领奖流程适用于 PC 客户端")
        self.send_key("esc", after_sleep=0.6)
        clicked = False
        for boxes in self._reward_frames():
            on_profile = self._reward_find(boxes, PROFILE_RE) is not None
            support_label = self._reward_find(boxes, SUPPORT_LABEL_RE, (0.15, 0.5, 0.65, 0.9))
            counter = self._reward_find(boxes, COUNTER_RE, (0.2, 0.6, 0.65, 0.85))
            counts = self._reward_counter(counter.name) if counter else None
            amount = counts[0] if counts and counts[1] > 0 else None
            close = self._reward_find(boxes, CLOSE_RE, (0, 0.5, 1, 1))
            if close:
                if clicked:
                    self.click(close, after_sleep=0.4)
                # Background profile text is not a post-claim result while a
                # popup still covers the page, even if its counter reads zero.
                continue
            if on_profile and support_label and amount == 0:
                return self._reward_done(label, "助战收益为 0，无需领取")
            if on_profile and support_label and self._reward_find(boxes, SUPPORT_EMPTY_RE):
                return self._reward_done(label, "无待领取助战奖励")
            # A reward popup only proves that some rewards were obtained.
            # Require the current support balance to clear (or explicit empty
            # state above), rather than treating one click as all collected.
            claim = self._reward_find(boxes, CLAIM_RE, (0.2, 0.6, 0.65, 0.85))
            if on_profile and support_label and amount is not None and amount > 0 and claim and not clicked:
                self.click(claim, after_sleep=0.25)
                clicked = True
        return self._reward_failed(label, "未确认个人信息页或助战奖励状态")

    def collect_friend_blessings(self):
        label = "动态祝福"
        self.ensure_main()
        self.info_set("current_task", label)
        if self.is_adb():
            return self._reward_failed(label, "此领奖流程适用于 PC 客户端")
        self.send_key("`", after_sleep=0.6)
        tab_clicked = clicked = False
        for boxes in self._reward_frames():
            blessing_label = self._reward_find(boxes, BLESSING_PAGE_RE, (0, 0.8, 0.4, 1))
            on_blessings = blessing_label is not None
            close = self._reward_find(boxes, CLOSE_RE, (0, 0.5, 1, 1))
            if close:
                if clicked:
                    self.click(close, after_sleep=0.4)
                continue
            if on_blessings:
                compact_label = re.sub(r"\s+", "", blessing_label.name)
                label_end = BLESSING_PAGE_RE.search(compact_label).end()
                # Parse the whole suffix, not a matching fragment such as
                # "003/3" inside "1,003/3,000".
                counter = self._reward_counter(compact_label[label_end:].lstrip(":："))
                if counter is None:
                    count_box = self._reward_find(boxes, COUNTER_RE, (0, 0.8, 0.4, 1))
                    counter = self._reward_counter(count_box.name) if count_box else None
                # The PC daily counter shows uses / daily limit. Only treat a
                # full, nonzero counter on the verified page as already done.
                if counter and counter[1] > 0 and counter[0] == counter[1]:
                    return self._reward_done(label, "今日祝福次数已满")
            if on_blessings and self._reward_find(boxes, BLESSING_EMPTY_RE):
                return self._reward_done(label, "当前没有可祝福动态或剩余次数")
            # Closing one reward popup does not prove the daily limit or all
            # available blessings were completed. Unknown/partial states fail.
            if on_blessings:
                bless = self._reward_find(boxes, BLESS_RE, (0.5, 0.65, 1, 1))
                if bless and not clicked:
                    self.click(bless, after_sleep=0.25)
                    clicked = True
            elif not tab_clicked:
                tab = self._reward_find(boxes, _reward_label_pattern(('动态',), r'Activity|Feed'), (0.5, 0, 1, 0.2))
                if tab:
                    self.click(tab, after_sleep=0.4)
                    tab_clicked = True
        return self._reward_failed(label, "未确认动态页或祝福结果")
