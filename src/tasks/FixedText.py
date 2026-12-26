"""Containment matching for fixed UI labels, separate from numeric parsers.

OCR may attach decoration or insert spaces into a button. Keep those readings
usable without treating status labels such as 已领取 as a 领取 action. Geometry,
modal ownership and completion evidence remain the caller's responsibility.
"""

from functools import lru_cache
import re
import unicodedata


def normalize_text(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text or ''))


def _literal(text):
    """A literal with OCR spaces and the common full-width ASCII equivalents."""
    parts = []
    for char in normalize_text(text):
        if '!' <= char <= '~':
            parts.append('[' + re.escape(char + chr(ord(char) + 0xFEE0)) + ']')
        else:
            parts.append(re.escape(char))
    return r'\s*'.join(parts)


_ACTION_STATUS = {
    '领取': ('已领取', '已全部领取', '全部已领取', '今日已领', '未领取',
           '不可领取', '不能领取', '无法领取', '暂无可领取', '没有可领取',
           '无可领取', '领取失败', '领取条件', '领取说明', '领取完毕', '领取完成'),
    '开启': ('未开启', '未开放', '未开', '尚未开放', '暂未开放', '已开启',
           '不可开启', '不能开启', '无法开启', '开启失败', '开启条件', '开启时间'),
    '确认': ('确认购买', '确认支付', '确认付款', '确认充值', '确认消耗', '确认花费'),
    '确定': ('确定购买', '确定支付', '确定付款', '确定充值', '确定消耗', '确定花费'),
    '关闭': ('后关闭', '已关闭', '未关闭', '关闭时间', '关闭倒计时', '距离关闭',
           '即将关闭', '不可关闭', '不能关闭', '无法关闭'),
    '跳过': ('已跳过', '不可跳过', '不能跳过', '无法跳过', '禁止跳过', '不要跳过',
           '请勿跳过', '确认跳过', '确定跳过'),
    '跳过动画': ('已跳过', '不可跳过', '不能跳过', '无法跳过', '禁止跳过', '不要跳过',
             '请勿跳过', '确认跳过', '确定跳过'),
}
_CLAIM_ACTIONS = frozenset(('领取', '领取全部', '一键领取', '键领取', '全部领取'))
_QUESTION_ACTIONS = frozenset((
    *_CLAIM_ACTIONS, '开启', '确认', '确定', '取消', '退出', '离开', '关闭', '关闭公告',
    '退出作战', '退出战斗', '离开作战', '离开战斗', '离开活动层',
    '离开活动区', '离开派对', '返回导航', '跳过', '跳过动画',
))


@lru_cache(maxsize=256)
def fixed_pattern(*labels):
    """Return a SDK-compatible regex for literal labels, never regex sources.

    Whitespace may occur between glyphs, and punctuation/adjoining descriptive
    text may surround the label. Action status/confirmation-question exclusions
    apply only to the small explicit action vocabulary above, not to titles.
    """
    branches = []
    for label in labels:
        label = normalize_text(label)
        if not label:
            continue
        kind = '领取' if label in _CLAIM_ACTIONS else '关闭' if label == '关闭公告' else label
        excluded = [_literal(text) for text in _ACTION_STATUS.get(kind, ())]
        if kind == '领取':
            excluded.extend(_literal(prefix + action)
                            for prefix in ('已', '未', '不可', '不能', '无法', '暂无可', '没有可', '无可')
                            for action in sorted(_CLAIM_ACTIONS))
        if label in _QUESTION_ACTIONS:
            excluded.extend(_literal(text) for text in ('是否', '要不要', '确定要', '确认要'))
        guard = (r'\A(?![\s\S]*(?:' + '|'.join(excluded) + r'))[\s\S]*?') if excluded else ''
        branches.append(guard + _literal(label))
    return re.compile('(?:' + '|'.join(branches) + ')' if branches else r'(?!)')


def fixed_text_matches(text, *labels):
    """Match fixed literal labels; do not pass numeric/date/identifier regexes."""
    return bool(fixed_pattern(*labels).search(normalize_text(text)))


def as_fixed_match(match):
    """Adapt SDK string matches; explicit regexes retain their exact contract.

    Single Latin keys and F1..F12/ESC are identifiers, so they remain exact.
    Lists are copied because the SDK's translation adapter may mutate them.
    """
    if isinstance(match, str):
        text = normalize_text(match)
        if re.fullmatch(r'(?i:esc|f\d{1,2}|[a-z])', text):
            return re.compile(r'^\s*' + _literal(text) + r'\s*$')
        return fixed_pattern(match)
    if isinstance(match, (list, tuple)):
        return [as_fixed_match(item) for item in match]
    return match
