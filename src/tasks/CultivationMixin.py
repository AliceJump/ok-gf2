"""PC cultivation flow verified against the 2026-09-20 game captures.

F2 -> 栽培 -> 前往 opens the plant directly; no character movement is needed.
Only daily watering and the observed planting-reward modal are handled here.
"""

import re
import time

import cv2
import numpy as np
from src.tasks.FixedText import fixed_pattern, normalize_text


class CultivationMixin:
    cultivation_max_frames = 96
    cultivation_timeout = 120
    cultivation_reference_size = (1918, 1053)
    cultivation_danger_pattern = re.compile(r'购买|充值|支付|售价|价格|￥|¥|坍塌晶条|取消|退出游戏|返回登录')

    def _cultivation_geometry(self, horizontal='center', vertical='center', *, size=None):
        """One UI scale, with the plant panel and F2 using their own anchors."""
        width, height = size or (self.width, self.height)
        reference_width, reference_height = self.cultivation_reference_size
        scale = min(width / reference_width, height / reference_height)
        dx = (width - reference_width * scale) * {'left': 0, 'center': .5, 'right': 1}[horizontal]
        dy = (height - reference_height * scale) * {'top': 0, 'center': .5, 'bottom': 1}[vertical]
        return reference_width * scale, reference_height * scale, dx, dy

    def _cultivation_click(self, x, y, *, horizontal='center', vertical='center', **kwargs):
        width, height, dx, dy = self._cultivation_geometry(horizontal, vertical)
        self.click(round((x * width + dx) / self.width, 12),
                   round((y * height + dy) / self.height, 12), **kwargs)

    def _cultivation_find(self, boxes, pattern, region, *, horizontal='center', vertical='center'):
        width, height, dx, dy = self._cultivation_geometry(horizontal, vertical)
        matches = []
        for box in boxes:
            x = (box.x + box.width / 2 - dx) / width
            y = (box.y + box.height / 2 - dy) / height
            if (region[0] <= x <= region[2] and region[1] <= y <= region[3]
                    and re.search(pattern, normalize_text(box.name))):
                matches.append(box)
        return matches

    def _cultivation_page(self, boxes):
        markers = (
            (r'盛放值', (0.75, 0.10, 0.99, 0.18)),
            (r'栽培天数', (0.77, 0.26, 0.88, 0.30)),
            (r'生长阶段', (0.77, 0.31, 0.88, 0.35)),
            (r'浇灌', (0.77, 0.48, 0.86, 0.57)),
        )
        return all(self._cultivation_find(boxes, pattern, region, horizontal='right', vertical='top')
                   for pattern, region in markers)

    def _cultivation_harvest_button(self, boxes):
        """Recognize the mature plant page reached after F2 -> 栽培 -> 前往."""
        markers = (
            (r'盛放值', (0.75, 0.10, 0.99, 0.18)),
            (r'栽培天数', (0.77, 0.26, 0.88, 0.30)),
            (r'生长阶段', (0.77, 0.31, 0.88, 0.35)),
        )
        if not all(self._cultivation_find(boxes, pattern, region, horizontal='right', vertical='top')
                   for pattern, region in markers):
            return None
        if self._cultivation_find(boxes, r'浇灌', (0.77, 0.48, 0.86, 0.57), horizontal='right', vertical='top'):
            return None
        button = self._cultivation_find(
            boxes, fixed_pattern('收获'), (0.72, 0.86, 0.99, 0.995),
            horizontal='right', vertical='bottom')
        if button:
            return button[0]
        if self._cultivation_find(boxes, r'可收获', (0.88, 0.30, 0.99, 0.36), horizontal='right', vertical='top'):
            fallback = self._cultivation_find(
                boxes, r'获得[【\[].+[】\]]', (0.74, 0.91, 0.99, 0.995),
                horizontal='right', vertical='bottom')
            if fallback:
                return fallback[0]
        return None

    def _cultivation_count(self, boxes):
        # The fertilizer's separate 0/1 counter is at x=.927, on the same row.
        counts = self._cultivation_find(boxes, r'^[01]/1$', (0.78, 0.58, 0.85, 0.63),
                                        horizontal='right', vertical='top')
        if len(counts) != 1:
            return None
        return int(normalize_text(counts[0].name)[0])

    def _cultivation_overlay_status(self, boxes):
        """Read the F2 watering hint; an unreadable hint is not 'already done'."""
        if self._cultivation_find(boxes, r'今日未浇水', (.67, .72, .85, .78)):
            return 'available'
        frame = getattr(self, 'frame', None)
        if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] < 3:
            return 'unknown'
        # 2026-09-27 before/after captures: watering removes the orange hint
        # strip and changes the growth-speed face from yellow to green. Read
        # both local signals on a verified F2 cultivation page; no extra visit
        # to the plant is necessary for an already watered day.
        h, w = frame.shape[:2]
        ui_width, ui_height, dx, dy = self._cultivation_geometry(size=(w, h))
        strip = frame[round(.735*ui_height + dy):round(.765*ui_height + dy),
                      round(.677*ui_width + dx):round(.829*ui_width + dx), :3]
        face = frame[round(.532*ui_height + dy):round(.577*ui_height + dy),
                     round(.798*ui_width + dx):round(.827*ui_width + dx), :3]
        if not strip.size or not face.size:
            return 'unknown'
        neutral = (np.min(strip, axis=2) >= 170) & (np.ptp(strip, axis=2) <= 25)
        green = cv2.inRange(cv2.cvtColor(face, cv2.COLOR_BGR2HSV), (35, 85, 130), (90, 255, 255))
        return 'done' if float(neutral.mean()) >= .80 and float((green > 0).mean()) >= .22 else 'unknown'

    def _cultivation_frames(self):
        deadline = time.monotonic() + self.cultivation_timeout
        for _ in range(self.cultivation_max_frames):
            if time.monotonic() >= deadline:
                return
            self.next_frame()
            boxes = self.ocr() or []
            if time.monotonic() >= deadline:
                return
            yield boxes
            self.sleep(0.35)

    def _cultivation_seed_cards(self, boxes):
        cards = self._cultivation_find(
            boxes, r'成熟后可收获', (0.74, 0.11, 0.99, 0.86),
            horizontal='right', vertical='top')
        if not cards:
            cards = [
                box for box in self._cultivation_find(
                    boxes, r'[\u4e00-\u9fff]{2,}', (0.76, 0.11, 0.98, 0.84),
                    horizontal='right', vertical='top')
                if not re.search(r'请选择|播种|确认|确定|取消', normalize_text(box.name))
            ]
        cards.sort(key=lambda box: box.y)
        return cards

    def _cultivation_failed(self, reason):
        self.info_set('栽培浇水', '未完成：' + reason)
        self.log_error('栽培浇水：' + reason)
        self.screenshot('cultivation_failed')
        return False

    def daily_cultivation(self):
        """Check daily harvest, planting, watering, and planting rewards; caller recovers home.

        Start on the activity layer, its F2 overlay, the seed picker, or the verified plant page.
        Cancellation and recovery exceptions intentionally propagate.
        """
        self.info_set('current_task', 'daily_cultivation')
        state = 'watering'
        tab_clicked = go_clicked = water_clicked = claim_clicked = False
        f2_attempts = tab_attempts = world_frames = tab_frames = 0
        water_attempts = water_wait_frames = 0
        water_reward_closed = planting_reward_closed = harvest_reward_closed = False
        water_closes = planting_closes = harvest_closes = seed_closes = empty_frames = 0
        harvest_go_clicks = harvest_go_wait = 0
        harvest_clicks = harvest_confirm_clicks = harvest_wait_frames = 0
        harvest_reopened_f2 = planting_reopened_f2 = False
        seed_confirm_attempts = seed_pick_attempts = seed_wait_frames = 0
        seed_need_confirm = seen_seed_page = False
        watered_frames = 0
        for boxes in self._cultivation_frames():
            previous_watered_frames = watered_frames
            watered_frames = 0
            if self.has_recovery_popup(boxes):
                # An announcement or exit dialog breaks consecutive evidence
                # even if the cultivation controls remain visible behind it.
                continue
            if self._cultivation_find(boxes, r'资源加载中|正在加载|加载中|移动中|NOW\s*LOADING', (0, 0, 1, 1)):
                world_frames = 0
                continue
            close = self._cultivation_find(
                boxes, r'点击空白处关闭|点击屏幕任意位置继续|点击任意位置继续',
                (0.25, 0.78, 0.75, 0.98), vertical='bottom')
            reward = self._cultivation_find(boxes, r'获得道具|获得奖励', (0.35, 0.05, 0.65, 0.20), vertical='top')
            if close or reward:
                # Unrelated or incomplete popups must not expose background
                # plant controls for a second watering or reward claim.
                danger_popup = self._cultivation_find(boxes, self.cultivation_danger_pattern, (0, 0, 1, 1))
                if state == 'harvest' and harvest_clicks > 0 and close and not danger_popup and harvest_closes < 3:
                    # Harvest result popups may omit the generic 获得道具 header;
                    # clicking close dismisses the banner so the game returns to the world.
                    self.click(close[0], after_sleep=0.4)
                    harvest_closes += 1
                    harvest_reward_closed = True
                elif close and reward:
                    if state == 'planting' and seed_closes < 3:
                        self.click(close[0], after_sleep=0.4)
                        seed_closes += 1
                    elif state == 'watering' and water_clicked and water_closes < 3:
                        self.click(close[0], after_sleep=0.4)
                        water_closes += 1
                        water_reward_closed = True
                    elif state == 'rewards' and claim_clicked and planting_closes < 3:
                        self.click(close[0], after_sleep=0.4)
                        planting_closes += 1
                        planting_reward_closed = True
                continue

            modal = self._cultivation_find(boxes, r'种植奖励', (0.4, 0.15, 0.6, 0.22))
            if state == 'rewards':
                rows = self._cultivation_find(boxes, r'累[积计]浇灌\d+天', (0.39, 0.23, 0.65, 0.72))
                if not modal or len(rows) < 2:
                    empty_frames = 0
                    continue
                claim_all = self._cultivation_find(
                    boxes, fixed_pattern('一键领取', '键领取'),
                    (0.65, 0.74, 0.80, 0.83))
                individual = self._cultivation_find(
                    boxes, fixed_pattern('领取'),
                    (0.68, 0.25, 0.80, 0.73))
                if claim_all or individual:
                    empty_frames = 0
                    if claim_all and not claim_clicked:
                        self.click(claim_all[0], after_sleep=0.4)
                        claim_clicked = True
                    continue
                if claim_clicked and not planting_reward_closed:
                    continue
                # Two fresh, populated modal frames distinguish the settled
                # no-claim state from a missing button during page rendering.
                empty_frames += 1
                if empty_frames >= 2:
                    self._cultivation_click(0.783, 0.184, after_sleep=0.4)
                    state = 'return'
                continue

            if modal:
                continue
            if self._cultivation_page(boxes):
                if state == 'planting' or (state == 'harvest' and seen_seed_page):
                    state = 'watering'
                elif state == 'harvest':
                    continue
                count = self._cultivation_count(boxes)
                if state == 'return':
                    if count == 1:
                        self.info_set('栽培浇水', '今日浇灌已完成，种植奖励已检查')
                        return True
                    continue
                if count == 1 and (not water_clicked or water_reward_closed):
                    # Gift icon, not its explanatory text; verified in the
                    # cultivation screenshots at (0.036, 0.934).
                    self._cultivation_click(0.036, 0.934, horizontal='left', vertical='bottom', after_sleep=0.4)
                    state = 'rewards'
                elif count == 0 and not water_reward_closed:
                    if water_attempts == 0:
                        water_attempts = 1
                        water_wait_frames = 0
                        water_clicked = True
                        self.log_info('栽培：点击浇灌，尝试1/3')
                        self._cultivation_click(0.812, 0.508, horizontal='right', vertical='top', after_sleep=0.4)
                    elif water_attempts < 3:
                        # First click right after F2 -> 前往 teleport can be swallowed by
                        # camera transition; retry boundedly if still idle on 0/1.
                        water_wait_frames += 1
                        if water_wait_frames >= 5:
                            water_attempts += 1
                            water_wait_frames = 0
                            self.log_info(f'栽培：浇灌计数仍为0/1，重试点击浇灌，尝试{water_attempts}/3')
                            self._cultivation_click(0.812, 0.508, horizontal='right', vertical='top', after_sleep=0.4)
                continue

            danger = self._cultivation_find(boxes, self.cultivation_danger_pattern, (0, 0, 1, 1))
            harvest_btn = self._cultivation_harvest_button(boxes)
            if (harvest_btn is not None and not water_clicked
                    and state in ('watering', 'harvest') and not danger):
                state = 'harvest'
                go_clicked = True
                world_frames = 0
                if harvest_clicks == 0:
                    self.log_info('栽培：进入花盆收获页面，点击收获')
                    self.click(harvest_btn, after_sleep=0.6)
                    harvest_clicks = 1
                    harvest_wait_frames = 0
                else:
                    harvest_wait_frames += 1
                    if harvest_wait_frames >= 5 and harvest_clicks < 2 and not harvest_reward_closed:
                        self.log_info('栽培：收获按钮未消退，重试点击收获')
                        self.click(harvest_btn, after_sleep=0.6)
                        harvest_clicks += 1
                        harvest_wait_frames = 0
                continue

            seed_title = self._cultivation_find(
                boxes, r'请选择一个种子进行播种|选择.*种子.*播种',
                (0.70, 0.01, 0.99, 0.14), horizontal='right', vertical='top')
            seed_confirm = self._cultivation_find(
                boxes, fixed_pattern('确认', '确定'),
                (0.72, 0.85, 0.99, 0.99), horizontal='right', vertical='bottom')
            if (seed_title and seed_confirm and not water_clicked
                    and state in ('watering', 'harvest', 'planting') and not danger):
                state = 'planting'
                seen_seed_page = True
                go_clicked = True
                world_frames = 0
                if seed_confirm_attempts == 0:
                    self.log_info('栽培：进入播种界面，直接点击确认默认种子')
                    self.click(seed_confirm[0], after_sleep=0.8)
                    seed_confirm_attempts = 1
                    seed_wait_frames = 0
                elif seed_need_confirm and seed_confirm_attempts < 4:
                    self.log_info('栽培：已点选花朵，点击确认播种')
                    self.click(seed_confirm[0], after_sleep=0.8)
                    seed_need_confirm = False
                    seed_confirm_attempts += 1
                    seed_wait_frames = 0
                else:
                    seed_wait_frames += 1
                    if seed_wait_frames >= 2 and seed_pick_attempts < 3:
                        cards = self._cultivation_seed_cards(boxes)
                        if cards:
                            card = cards[min(seed_pick_attempts, len(cards) - 1)]
                            self.log_info('栽培：尝试点选花朵后再确认：' + normalize_text(card.name))
                            self.click(card, after_sleep=0.4)
                            seed_pick_attempts += 1
                            seed_need_confirm = True
                            seed_wait_frames = 0
                continue

            if state == 'harvest' and harvest_clicks > 0 and not harvest_reward_closed and not seen_seed_page:
                harvest_confirm = self._cultivation_find(
                    boxes, fixed_pattern('确认', '确定'), (0.25, 0.30, 0.75, 0.82))
                if len(harvest_confirm) == 1 and not danger and harvest_confirm_clicks < 2:
                    self.log_info('栽培：确认收获弹窗')
                    self.click(harvest_confirm[0], after_sleep=0.5)
                    harvest_confirm_clicks += 1
                    continue

            if danger:
                continue

            if state == 'rewards' or state == 'return' or water_clicked:
                continue
            if go_clicked and state != 'harvest':
                # Wait for seed picker or plant page unless an unexpected return to world occurs.
                if not (state == 'planting' and seen_seed_page and seed_confirm_attempts > 0 and not planting_reopened_f2):
                    continue

            # The small plant icon merges into one OCR glyph (上/工 in real
            # captures). The tab ROI and sibling labels establish its context.
            tab = self._cultivation_find(boxes, r'栽培', (0.30, 0.14, 0.43, 0.22))
            overlay = tab and self._cultivation_find(
                boxes, r'逸趣事件|宜居值', (0.14, 0.14, 0.34, 0.22))
            if overlay:
                if state == 'planting' and seen_seed_page and seed_confirm_attempts > 0 and not planting_reopened_f2:
                    continue
                world_frames = 0
                tab_frames += 1
                planted_selected = self._cultivation_find(
                    boxes, r'栽培天数', (0.35, 0.42, 0.55, 0.49))
                unplanted_selected = self._cultivation_find(
                    boxes, r'当前未种植花朵|可找到海伦娜进行种植|未种植花朵', (0.26, 0.40, 0.74, 0.62))
                selected = bool(planted_selected or unplanted_selected)
                if not selected and (not tab_clicked or tab_frames >= 2) and tab_attempts < 3:
                    self.log_info('栽培：切换栽培标签，尝试' + str(tab_attempts + 1))
                    self.click(tab[0], after_sleep=0.4)
                    tab_clicked = True
                    tab_attempts += 1
                    tab_frames = 0
                    continue
                go = self._cultivation_find(boxes, r'前往', (0.66, 0.75, 0.90, 0.88))
                if unplanted_selected and go and (not go_clicked or (state == 'harvest' and harvest_clicks > 0)):
                    watered_frames = 0
                    self.log_info('栽培：当前未种植花朵，前往花盆播种')
                    self.click(go[0], after_sleep=0.4)
                    state = 'planting'
                    go_clicked = True
                    continue
                harvest_ready = bool(planted_selected and (
                    self._cultivation_find(boxes, r'花朵可收获', (0.64, 0.68, 0.90, 0.82))
                    or self._cultivation_find(boxes, r'可收获', (0.74, 0.48, 0.90, 0.56))
                ))
                if harvest_ready and go:
                    watered_frames = 0
                    # On the F2 cultivation tab, 花朵可收获 is a non-clickable
                    # status banner; clicking 前往 teleports to the plant's 收获 button.
                    if harvest_go_clicks == 0:
                        self.log_info('栽培：检测到花朵可收获，点击前往花盆收获')
                        self.click(go[0], after_sleep=0.6)
                        state = 'harvest'
                        go_clicked = True
                        harvest_go_clicks = 1
                        harvest_go_wait = 0
                        tab_clicked = False
                        tab_attempts = 0
                        tab_frames = 0
                    else:
                        harvest_go_wait += 1
                        if harvest_go_wait >= 5 and harvest_go_clicks < 2 and harvest_clicks == 0:
                            self.log_info('栽培：F2 前往未跳转，重试点击前往')
                            self.click(go[0], after_sleep=0.6)
                            harvest_go_clicks += 1
                            harvest_go_wait = 0
                    continue
                if harvest_ready:
                    watered_frames = 0
                    continue
                if planted_selected and go and state != 'harvest':
                    status = self._cultivation_overlay_status(boxes)
                    watered_frames = previous_watered_frames + 1 if status == 'done' else 0
                    if watered_frames >= 2:
                        self.back(after_sleep=.4)
                        if self.return_to_activity_world():
                            self.info_set('栽培浇水', '今日已浇水，关闭栽培页')
                            return True
                        return self._cultivation_failed('关闭已浇水页面后未回到活动世界')
                    if status == 'available':
                        self.log_info('栽培：今日未浇水，前往花盆')
                        self.click(go[0], after_sleep=0.4)
                        go_clicked = True
                else:
                    watered_frames = 0
                continue
            watered_frames = 0
            hotkeys = self._cultivation_find(boxes, r'^(?i:esc|p|m|f[1-4])$', (0, 0.05, 0.85, 0.12),
                                             horizontal='left', vertical='top')
            partial_overlay = self._cultivation_find(
                boxes, r'逸趣事件|宜居值|栽培', (0.14, 0.14, 0.43, 0.22))
            world_check = getattr(self, '_food_is_world', None)
            world = (world_check(boxes) if callable(world_check)
                     else len({box.name.upper() for box in hotkeys}) >= 5)
            world_frames = world_frames + 1 if not partial_overlay and world else 0
            if world_frames >= 2:
                if state == 'harvest' and harvest_clicks > 0 and not harvest_reopened_f2:
                    self.log_info('栽培：收获后返回活动世界，重新打开F2菜单准备播种')
                    harvest_reopened_f2 = True
                    state = 'planting'
                    go_clicked = False
                    f2_attempts = 1
                    tab_clicked = False
                    tab_attempts = 0
                    tab_frames = 0
                    world_frames = 0
                    self.send_key('f2', after_sleep=0.4)
                elif (state == 'planting' and seen_seed_page and seed_confirm_attempts > 0
                      and not planting_reopened_f2):
                    self.log_info('栽培：播种后返回活动世界，重新打开F2菜单继续浇水流程')
                    planting_reopened_f2 = True
                    state = 'watering'
                    go_clicked = False
                    f2_attempts = 1
                    tab_clicked = False
                    tab_attempts = 0
                    tab_frames = 0
                    world_frames = 0
                    self.send_key('f2', after_sleep=0.4)
                elif not go_clicked and state in ('watering', 'planting') and f2_attempts < 3:
                    self.log_info('栽培：打开F2菜单，尝试' + str(f2_attempts + 1))
                    self.send_key('f2', after_sleep=0.4)
                    f2_attempts += 1
                    world_frames = 0
        return self._cultivation_failed('未确认栽培页面、今日浇灌计数或种植奖励结果（阶段：' + state + '）')
