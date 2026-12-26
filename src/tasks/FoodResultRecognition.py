"""Recognize the explicit drink/meal result close, never its navigation links."""

import re
from src.tasks.FixedText import fixed_text_matches, normalize_text


FOOD_PAYMENT_PATTERN = re.compile(
    r'购买|支付|充值|需要消耗|本次消耗|(?:确认|是否).*(?:消耗|花费)|坍塌晶条|取消|今日不再提示')


def food_result_control(boxes, width, height, *, is_drink=None):
    """Return (kind, confirm); a recognized but blocked result has no target."""
    names = [normalize_text(box.name) for box in boxes]
    if any(fixed_text_matches(name, '菜品档案', '常规菜品', '经典饮品') for name in names):
        return None, None
    titles = [(box, 'tea' if fixed_text_matches(name, '饮品加成') else 'meal')
              for box, name in zip(boxes, names) if fixed_text_matches(name, '饮品加成', '用餐效果')]
    if not titles:
        return None, None
    kind = titles[0][1]
    if (len(titles) != 1 or width <= 0 or height <= 0
            or (is_drink is not None and (kind == 'tea') != is_drink)):
        return kind, None

    def inside(box, area):
        x = (box.x + box.width / 2) / width
        y = (box.y + box.height / 2) / height
        return area[0] <= x <= area[2] and area[1] <= y <= area[3]

    if not inside(titles[0][0], (.2, .15, .85, .6)):
        return None, None
    # Buff prose such as 每消耗10情报拼图 is descriptive, not a purchase.
    if any(FOOD_PAYMENT_PATTERN.search(name) or re.search(
            r'公告|维护通知|更新说明|版本更新内容|退出游戏|结束游戏|返回登录|返回标题|确定', name)
           for name in names):
        return kind, None
    confirms = [box for box, name in zip(boxes, names) if fixed_text_matches(name, '确认')]
    if len(confirms) != 1 or not inside(confirms[0], (.60, .60, .80, .78)):
        return kind, None
    if kind == 'meal' and len([box for box, name in zip(boxes, names)
                              if fixed_text_matches(name, '前往战役') and inside(box, (.4, .60, .60, .78))]) != 1:
        return kind, None
    return kind, confirms[0]
