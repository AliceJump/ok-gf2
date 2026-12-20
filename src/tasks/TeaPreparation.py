"""Recover a locked selected drink before the existing preparation flow."""

from functools import lru_cache
from pathlib import Path
import time

import cv2
import numpy as np
from ok import Box

from src.tasks.FixedText import fixed_pattern
from src.tasks.UiGeometry import reference_frame


@lru_cache(maxsize=1)
def _favorite_template():
    return cv2.imread(str(Path(__file__).resolve().parents[2] /
                          'assets/images/daily_status/tea_favorite_star.png'))


def first_favorite_drink(frame):
    """Find the first actual yellow star in the classic-drink card list.

    The screenshot asset is only a star, not a drink name or a fixed card
    coordinate. Match shape and yellow/black appearance at uniform scales.
    """
    view = reference_frame(frame, (1918, 1007))
    template = _favorite_template()
    if view is None or template is None or min(view.shape[:2]) < 360:
        return None
    vh, vw = view.shape[:2]
    x1, y1, x2, y2 = 0, round(vh * .11), round(vw * .24), round(vh * .64)
    crop = view[y1:y2, x1:x2]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    candidates = []
    for scale in (.8, .9, 1., 1.1, 1.2):
        target = cv2.resize(template, None, fx=scale, fy=scale)
        th, tw = target.shape[:2]
        if th > crop.shape[0] or tw > crop.shape[1]:
            continue
        scores = cv2.matchTemplate(gray, cv2.cvtColor(target, cv2.COLOR_BGR2GRAY),
                                   cv2.TM_CCOEFF_NORMED)
        for _ in range(8):
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if score < .85:
                break
            patch = crop[y:y + th, x:x + tw]
            hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
            yellow = ((hsv[:, :, 0] >= 15) & (hsv[:, :, 0] <= 40)
                      & (hsv[:, :, 1] >= 130) & (hsv[:, :, 2] >= 190))
            if float(cv2.absdiff(patch, target).mean()) < 35 and float(yellow.mean()) >= .45:
                candidates.append((x + x1, y + y1, tw, th))
            scores[max(0, y - th):y + th, max(0, x - tw):x + tw] = -1
    if not candidates:
        return None
    # All glyphs on a row share a band; tiny scale/crop differences must not
    # put the second star before the leftmost first card.
    first_y = min(item[1] for item in candidates)
    x, y, w, h = min((item for item in candidates if item[1] <= first_y + item[3] / 2),
                     key=lambda item: item[0])
    factor = frame.shape[1] / vw
    # Select inside the drink card, not on its favorite star (which may itself
    # toggle the favorite flag). The icon is anchored at the card's left edge.
    return Box(round((x + 1.4 * w) * factor), round((y + .9 * h) * factor),
               round(w * factor), round(h * factor), name='首个星标饮品')


def ensure_tea_available(task):
    """Unlock at most one selected drink, otherwise choose the first favorite.

    Unlock confirmation is allowed only after our own unlock click and near
    that control. Paid-shop controls still block confirmation. A disabled
    unlock, missing/failed requirement or lost click falls back within the
    same menu; navigation/world retries remain owned by ActivityAreaTask.
    """
    deadline = time.monotonic() + 30
    unlock_clicks = confirm_clicks = favorite_clicks = back_clicks = 0
    unlocked = False
    fallback = False
    unlock_center = None
    no_progress = 0
    for _ in range(45):
        task.sleep(.01)
        if time.monotonic() >= deadline:
            return False
        task.next_frame()
        boxes = task.ocr() or []
        if time.monotonic() >= deadline:
            return False
        find = lambda pattern, region=(0, 0, 1, 1): task._food_find(boxes, pattern, region)
        payment = find(r'购买|充值|支付|坍塌晶条|晶条不足')
        make = find(fixed_pattern('制作'), (.65, .86, 1, 1))
        menu = bool(find(fixed_pattern('经典饮品'), (0, 0, .35, .2)))
        locked = find(r'未解锁|尚未解锁', (.65, .8, 1, 1))
        unlock = find(r'^(?!.*(?:未解锁|尚未解锁|已解锁)).*(?:饮品解锁|解锁饮品|解锁)',
                      (.7, .55, 1, .9))
        confirms = find(fixed_pattern('确定', '确认'), (.65, .5, 1, .95))
        if unlock_center is not None:
            confirms = [box for box in confirms
                        if abs((box.x + box.width / 2) / task.width - unlock_center[0]) < .22
                        and abs((box.y + box.height / 2) / task.height - unlock_center[1]) < .25]
        insufficient = find(r'不足|未满足|未达成|尚未获得|无法解锁|未持有')
        if payment or insufficient:
            fallback = True
        if unlock_clicks and not fallback and len(confirms) == 1:
            if confirm_clicks < 3:
                task.sleep(.01)
                if time.monotonic() >= deadline:
                    return False
                task.click(confirms[0], after_sleep=.8)
                confirm_clicks += 1
                unlocked = True
                no_progress = 0
                continue
            fallback = True
        # A secondary unlock panel can expose the list/title and 制作 behind
        # it. Read all blocking evidence first. After opening unlock, do not
        # accept that background button until its confirmation (or a verified
        # return/favorite selection) has actually been handled.
        secondary_pending = (unlock_clicks and not confirm_clicks
                             and not back_clicks and not favorite_clicks and not locked)
        if (menu and len(make) == 1 and not (locked or payment or insufficient or confirms)
                and not secondary_pending):
            return True
        if not fallback and menu and locked and len(unlock) == 1:
            if unlocked and no_progress < 3:
                # The confirmation may disappear before the card has updated.
                no_progress += 1
                task.sleep(.35)
                continue
            if unlock_clicks < 3 and not unlocked:
                target = unlock[0]
                unlock_center = ((target.x + target.width / 2) / task.width,
                                 (target.y + target.height / 2) / task.height)
                task.sleep(.01)
                if time.monotonic() >= deadline:
                    return False
                task.info_set('茶歇饮品', '尝试解锁当前饮品')
                task.click(target, after_sleep=.8)
                unlock_clicks += 1
                no_progress = 0
                continue
            fallback = True
        if fallback:
            # A secondary panel may leave the list visible underneath. Its
            # confirm/payment text must disappear before clicking any star.
            if not menu or confirms or payment or insufficient or secondary_pending:
                if back_clicks >= 2:
                    return False
                task.sleep(.01)
                if time.monotonic() >= deadline:
                    return False
                task.back(after_sleep=.7)
                back_clicks += 1
                continue
            favorite = first_favorite_drink(getattr(task, 'frame', None))
            if favorite is None or favorite_clicks >= 3:
                return False
            task.sleep(.01)
            if time.monotonic() >= deadline:
                return False
            task.info_set('茶歇饮品', '当前饮品无法解锁，改选首个星标饮品')
            task.click(favorite, after_sleep=.6)
            favorite_clicks += 1
            continue
        no_progress += 1
        if no_progress >= 5:
            if unlock_clicks or (menu and locked):
                fallback = True
            else:
                return False
        task.sleep(.35)
    return False
