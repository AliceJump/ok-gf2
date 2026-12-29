"""Recognize the PC saved-account dialog without storing account identifiers.

The summary row is separate from the dropdown's saved entries. All returned
click targets remain in the text area, well left of the destructive delete X.
"""

from dataclasses import dataclass, field
import hashlib
import re

from ok import Box

from src.tasks.FixedText import fixed_text_matches, normalize_text


ACCOUNT_HEADER = (.29, .34, .65, .465)
ACCOUNT_ENTRIES = (.29, .475, .65, .715)
UID_REGION = (.08, .20, .32, .47)


def in_region(box, region, width, height):
    return (width > 0 and height > 0
            and region[0] <= (box.x + box.width / 2) / width <= region[2]
            and region[1] <= (box.y + box.height / 2) / height <= region[3])


def controls(boxes, labels, region, width, height):
    return [box for box in boxes if in_region(box, region, width, height)
            and fixed_text_matches(box.name, *labels)]


def account_identity(text):
    """Parse only a saved email/phone label, never a date, age or arbitrary text."""
    text = normalize_text(text).lower()
    if re.fullmatch(r'[a-z0-9.!#$%&\'*/+\-=?^_`{|}~]+@[a-z0-9.-]+\.[a-z]{2,}', text):
        return text
    if re.fullmatch(r'\+?[0-9*●•]{7,20}', text) and len(re.findall(r'\d', text)) >= 4:
        return text.replace('●', '*').replace('•', '*')
    return None


@dataclass(frozen=True)
class SavedAccountRow:
    identity: str = field(repr=False)
    target: Box = field(repr=False)


@dataclass(frozen=True)
class SavedAccountPanel:
    selected: SavedAccountRow | None = field(default=None, repr=False)
    entries: tuple = field(default=(), repr=False)
    login: Box | None = field(default=None, repr=False)
    expanded: bool = False
    manual_auth: bool = False


def saved_account_panel(boxes, width, height):
    if width <= 0 or height <= 0:
        return None
    brand = [box for box in boxes
             if in_region(box, (.39, .19, .64, .31), width, height)
             and ('sunborn' in normalize_text(box.name).lower()
                  or fixed_text_matches(box.name, '散爆'))]
    other = controls(boxes, ('其他账号登录',), (.37, .65, .65, .77), width, height)
    ages = controls(boxes, ('上次登录',), (.29, .38, .65, .72), width, height)
    manual = controls(boxes, ('验证码', '密码', '扫码登录', '手机验证', '安全验证'),
                      (.26, .31, .74, .72), width, height)
    # The logo and account-switch footer establish the login foreground even
    # if the email/phone OCR is temporarily incomplete. No generic 登录 alone.
    if not (brand and (other or ages or manual)):
        return None

    def rows(region):
        result = []
        for box in boxes:
            if not in_region(box, region, width, height):
                continue
            identity = account_identity(box.name)
            if identity is None:
                continue
            center_y = (box.y + box.height / 2) / height
            if not any(0 < (age.y + age.height / 2) / height - center_y < .085
                       and abs(age.x - box.x) / width < .10 for age in ages):
                continue
            # Copy only the geometric target, so clicks/debug names do not
            # contain the email/phone. Clamp the center away from deletion.
            center_x = min(.60, max(.33, (box.x + box.width / 2) / width))
            target = Box(center_x * width - 2, center_y * height - 2,
                         4, 4, name='已保存账号')
            if not any(row.identity == identity and
                       abs(row.target.y - target.y) < height * .02 for row in result):
                result.append(SavedAccountRow(identity, target))
        return tuple(sorted(result, key=lambda row: row.target.y))

    header = rows(ACCOUNT_HEADER)
    entries = rows(ACCOUNT_ENTRIES)
    selected = header[0] if len(header) == 1 else None
    # Text in the dropdown can cover the old red button. Never retain a
    # stale login target while even one account entry is visible.
    expanded = bool(entries or any((age.y + age.height / 2) / height > .49 for age in ages))
    buttons = [box for box in controls(boxes, ('登录',), (.40, .53, .61, .65), width, height)
               if not fixed_text_matches(box.name, '上次登录', '其他账号登录', '账号登录',
                                         '验证码登录', '密码登录', '登录失败')]
    login = buttons[0] if len(buttons) == 1 and not expanded and not manual else None
    return SavedAccountPanel(selected, entries, login, expanded, bool(manual))


def settings_logout(boxes, width, height):
    tabs = controls(boxes, ('个人信息',), (.60, 0, .80, .13), width, height)
    settings = controls(boxes, ('设置',), (.84, 0, 1, .13), width, height)
    footer = controls(boxes, ('用户中心', '客服中心'), (.63, .88, .87, 1), width, height)
    logout = controls(boxes, ('退出账号',), (.52, .88, .65, 1), width, height)
    return logout[0] if tabs and len(settings) == 1 and footer and len(logout) == 1 else None


def profile_settings_tab(boxes, width, height):
    tabs = controls(boxes, ('设置',), (.84, 0, 1, .13), width, height)
    return tabs[0] if len(tabs) == 1 else None


def profile_information_tab(boxes, width, height):
    """The complete three-tab strip also identifies remembered settings/resources."""
    personal = controls(boxes, ('个人信息',), (.60, 0, .80, .13), width, height)
    resources = controls(boxes, ('资源',), (.78, 0, .86, .13), width, height)
    settings = controls(boxes, ('设置',), (.84, 0, 1, .13), width, height)
    # A modal can leave this header visible behind it. Do not click through
    # any readable foreground question, confirmation or authentication form.
    foreground = controls(boxes, ('确认', '确定', '取消', '是否', '验证码', '密码',
                                   '公告', '系统提示', '温馨提示'),
                          (.25, .18, .85, .86), width, height)
    if len(personal) == len(resources) == len(settings) == 1 and not foreground:
        return personal[0]
    return None


def logout_confirmation(boxes, width, height):
    foreground = [box for box in boxes if in_region(box, (.2, .20, .85, .88), width, height)]
    if any(fixed_text_matches(box.name, '退出游戏', '购买', '充值', '支付') for box in foreground):
        return None
    questions = [box for box in foreground
                 if re.search(r'(?:是否|确定|确认).*(?:退出.*账号|注销.*账号|返回登录|退出登录|切换账号)',
                              normalize_text(box.name))]
    buttons = controls(foreground, ('确认', '确定', '退出账号', '退出登录', '退出'),
                       (.46, .45, .85, .88), width, height)
    # The question itself is not an action even if it contains the label.
    buttons = [box for box in buttons if box not in questions]
    return buttons[0] if questions and len(buttons) == 1 else None


def account_slot_from_uid(uid):
    """Derive a stable, non-identifying local state key from a verified UID."""
    text = str(uid or '').strip()
    if not text:
        return None
    digest = hashlib.sha256(f'ok-gf2-uid:{text}'.encode('utf-8')).hexdigest()[:16]
    return f'uid_{digest}'


def profile_uid(boxes, width, height):
    """Return a UID only inside the profile label region; never log its value."""
    candidates = [box for box in boxes if in_region(box, UID_REGION, width, height)]
    values = set()
    for box in candidates:
        text = normalize_text(box.name).upper()
        match = re.fullmatch(r'[^A-Z0-9]*UID[:：]?([0-9]{5,20})[^A-Z0-9]*', text)
        if match:
            values.add(match.group(1))
        elif re.fullmatch(r'[^A-Z0-9]*UID[:：]?[^A-Z0-9]*', text):
            for number in candidates:
                if (re.fullmatch(r'\d{5,20}', normalize_text(number.name))
                        and 0 <= number.x - (box.x + box.width) <= .06 * width
                        and abs(number.y + number.height / 2 - box.y - box.height / 2) <= .015 * height):
                    values.add(normalize_text(number.name))
    return next(iter(values)) if len(values) == 1 else None
