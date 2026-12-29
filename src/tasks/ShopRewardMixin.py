"""Verified PC daily/weekly free gifts, shared without legacy daily dispatch."""

import re
import time

from src.tasks.FixedText import fixed_pattern, fixed_text_matches, normalize_text
from src.tasks.PopupRecoveryMixin import PopupRecoveryMixin
from src.tasks.RewardTabs import has_tab_underline


def _matching_boxes(boxes, pattern, region, width, height):
    matches_text = pattern.search if isinstance(pattern, re.Pattern) else re.compile(pattern).fullmatch
    found = []
    for box in boxes:
        if not matches_text(normalize_text(box.name)):
            continue
        x = (box.x + box.width / 2) / width
        y = (box.y + box.height / 2) / height
        if region[0] <= x <= region[2] and region[1] <= y <= region[3]:
            found.append(box)
    return found


def is_featured_contract_copy(boxes, controls, width, height):
    """Match the monthly pass description only, never a button over it."""
    controls = tuple(controls)
    if not controls or width <= 0 or height <= 0:
        return False
    for label, region in (('精品推荐', (0, .09, .18, .23)), ('晶钥合约', (.17, .50, .46, .68))):
        if len(_matching_boxes(boxes, fixed_pattern(label), region, width, height)) != 1:
            return False
    copy = _matching_boxes(
        controls, r'(?:\d+天)?活动期间首次购买可获得[\u3400-\u9fff]{1,12}的馈赠|本次购买不受合约时长上限影响',
        (.17, .70, .39, .90), width, height)
    return len(copy) == len(controls)


class ShopRewardMixin:
    shop_supply_names = ('每日补给箱', '每周补给箱', '周周乐补给箱')
    wishlist_shop_names = ('家具商店', '班组商店', '调度商店', '讯段交易', '心智统合', '人形堆栈')
    wishlist_paid_guard = re.compile(r'[￥¥$]\s*\d|\d+(?:\.\d+)?\s*(?:元|信用币|坍塌晶条)|充值')

    def _shop_supply_name(self, text):
        names = [name for name in self.shop_supply_names if fixed_text_matches(text, name)]
        return names[0] if len(names) == 1 else None

    def _shop_failed(self, label, reason):
        self.info_set(label, '未完成：' + reason)
        self.log_error(f'{label}：{reason}')
        self.screenshot('daily_' + label + '_failed')
        return False

    def collect_free_shop_gifts(self, *, daily=True, weekly=True):
        """Collect selected free gifts only; never consult wishlist settings."""
        self._weekly_gift_skip_reason = None
        self.sleep(0.01)
        if not (daily or weekly):
            self.info_set('购买免费礼包', '未选择免费礼包')
            return True
        deadline = time.monotonic() + 150
        if not self._shop_collect_selected_gifts(daily=daily, weekly=weekly, deadline=deadline):
            return False
        self.ensure_main()
        detail = '所选免费礼包已确认完成'
        if self._weekly_gift_skip_reason:
            detail = ('每日补给箱已确认，' if daily else '') + self._weekly_gift_skip_reason
        self.info_set('购买免费礼包', detail)
        return True

    def _shop_collect_selected_gifts(self, *, daily=True, weekly=True, deadline):
        self.info_set('current_task', 'shopping')
        self.ensure_main()
        if self.is_adb():
            return self._shop_failed('购买免费礼包', '此商店流程适用于 PC 客户端')
        # PC entry confirmed by MaaGF2Exilium's PC shop pipeline.
        self.send_key('e', after_sleep=0.6)
        if not self._shop_click(fixed_pattern('品质甄选'), deadline, (0, 0, 0.5, 0.40)):
            return self._shop_failed('购买免费礼包', '未确认品质甄选入口')
        for selected, item, tabs in (
            (daily, '每日补给箱', ('周期礼包', '常驻礼包')),
            (weekly, '每周补给箱', ('臻品礼包', '限时礼包')),
        ):
            if selected:
                self.sleep(0.01)
                if self._shop_claim_free_gift(item, tabs, deadline) is not True:
                    return False
        return True

    def _shop_frames(self, deadline, limit=8, *, tabs=None, reopen_item=None, browsing=False):
        """One OCR result per fresh frame; never combine prices across frames."""
        if self.__dict__.get('_shop_notice_deadline') != deadline:
            self._shop_notice_deadline = deadline
            self._shop_notice_attempts = 0
            self._shop_reentries = 0
            self._shop_reentry = None
        observed = offer_cancels = 0
        for _ in range(limit + PopupRecoveryMixin.popup_recovery_limit + 12):
            if observed >= limit:
                return
            if time.monotonic() >= deadline:
                return
            frame = self.next_frame()
            if frame is None:
                observed += 1
                self.sleep(0.35)
                continue
            boxes = self.ocr(frame=frame) or []
            # Capture/OCR can themselves use up the remaining time.
            if time.monotonic() >= deadline:
                return
            if PopupRecoveryMixin.has_recovery_popup(self, boxes):
                if self._shop_notice_attempts >= PopupRecoveryMixin.popup_recovery_limit:
                    return
                if not PopupRecoveryMixin.dismiss_popup_step(
                        self, boxes, attempt=self._shop_notice_attempts, allow_blank=True):
                    return
                if self._shop_notice_attempts >= PopupRecoveryMixin.popup_blank_rounds:
                    self._shop_reentry = {'steps': set(), 'counted': False}
                self._shop_notice_attempts += 1
                continue
            if browsing and self._shop_has_modal(boxes):
                # Only the free-gift entry can dismiss this promotion. Never
                # follow a tab or card that remains readable behind a modal.
                observed += 1
                cancel = self._shop_promotion_cancel(boxes)
                if cancel is not None and offer_cancels < 2:
                    self.click(cancel, after_sleep=0.6)
                    offer_cancels += 1
                else:
                    self.sleep(0.35)
                continue
            recovery = self._shop_reenter_after_popup(boxes, deadline, tabs, reopen_item)
            if recovery is None:
                return
            if recovery:
                self.sleep(0.35)
                continue
            observed += 1
            yield boxes
            self.sleep(0.35)

    def _shop_reenter_after_popup(self, boxes, deadline, tabs, reopen_item):
        """Restore the current gift page without ever repeating a purchase."""
        route = self.__dict__.get('_shop_reentry')
        if route is None or self._shop_has_modal(boxes):
            return False
        entry = self._shop_find(boxes, fixed_pattern('品质甄选'), (0, 0, 0.5, 0.40))
        target_tab = self._shop_gift_tab(boxes, tabs) if tabs else None
        any_tabs = self._shop_matches(
            boxes, fixed_pattern('新手礼包', '臻品礼包', '重逢礼遇', '周期礼包', '常驻礼包', '限时礼包'), (0, 0, 1, 0.2))
        if entry is not None:
            if tabs is None:
                self._shop_reentry = None
                return False
            if not any_tabs:
                step, target = 'quality', entry
            elif target_tab is not None and 'tab' not in route['steps']:
                step, target = 'tab', target_tab
            elif target_tab is not None:
                if reopen_item is None:
                    self._shop_reentry = None
                    return False
                target = self._shop_find(boxes, fixed_pattern(reopen_item))
                if target is None or self._shop_card_is_claimed(boxes, target, reopen_item != '每日补给箱'):
                    return False
                step = 'item'
            else:
                return True
        else:
            # The pass icon can disappear between seasons. Require the rest
            # of the bottom bar in the same frame if it isn't present.
            main = (self._shop_find(boxes, fixed_pattern('编队'), (.59, .87, .66, .99)),
                    self._shop_find(boxes, fixed_pattern('委托'), (.68, .87, .78, .99)),
                    self._shop_find(boxes, fixed_pattern('巡录'), (.53, .87, .60, .99))
                    or (self._shop_find(boxes, fixed_pattern('活动'), (.64, .87, .70, .99))
                        and self._shop_find(boxes, fixed_pattern('班组'), (.75, .87, .82, .99))))
            if not all(box is not None for box in main):
                return False
            step, target = 'home', None
        if step in route['steps']:
            return True
        if not route['counted']:
            if self._shop_reentries >= 3:
                return None
            self._shop_reentries += 1
            route['counted'] = True
        if time.monotonic() >= deadline:
            return None
        if target is None:
            self.send_key('e', after_sleep=0.6)
        else:
            self.click(target, after_sleep=0.5)
        route['steps'].add(step)
        if step == 'item':
            self._shop_reentry = None
        return True

    def _shop_matches(self, boxes, pattern, region=(0, 0, 1, 1)):
        return _matching_boxes(boxes, pattern, region, self.width, self.height)

    def _shop_find(self, boxes, pattern, region=(0, 0, 1, 1)):
        """Ambiguous matches are not valid controls or price evidence."""
        found = self._shop_matches(boxes, pattern, region)
        return found[0] if len(found) == 1 else None

    def _shop_click(self, pattern, deadline, region=(0, 0, 1, 1)):
        for boxes in self._shop_frames(deadline, browsing=True):
            target = self._shop_find(boxes, pattern, region)
            if target is not None:
                self.click(target, after_sleep=0.5)
                return True
        return False

    def _shop_promotion_cancel(self, boxes):
        """The three-day paid offer sometimes opens on entering 品质甄选."""
        if not self._shop_find(boxes, r'惠享物资箱[·•・]三日', (.32, .23, .68, .315)):
            return None
        if not self._shop_find(boxes, r'¥\d+(?:\.\d+)?', (.73, .23, .85, .315)):
            return None
        buttons = (.2, .5, .8, .9)
        left = self._shop_find(boxes, '取消', (.32, .70, .46, .83))
        right = self._shop_find(boxes, '购买', (.56, .70, .70, .83))
        if (left is not None and right is not None
                and self._shop_find(boxes, fixed_pattern('取消'), buttons) is left
                and self._shop_find(boxes, fixed_pattern('购买', '确认'), buttons) is right
                and not self._shop_matches(boxes, fixed_pattern('获得道具', '获得奖励', '点击空白'))):
            return left
        return None

    def _shop_gift_tab(self, boxes, tabs):
        # The current PC shop shows both 周期礼包 and 常驻礼包 together.
        # Prefer the verified current tab, keeping the older label as fallback.
        for name in ('周期礼包', '常驻礼包', '臻品礼包', '限时礼包'):
            # tabs identifies allowed canonical tabs; OCR matching below is
            # containment-based. Retain string compatibility for legacy callers.
            if not (name in tabs if isinstance(tabs, (tuple, list)) else re.fullmatch(tabs, name)):
                continue
            found = self._shop_matches(boxes, fixed_pattern(name), (0, 0, 1, 0.2))
            if found:
                return found[0] if len(found) == 1 else None
        return None

    def _shop_click_gift_tab(self, tabs, deadline):
        entry_retries = 0
        for boxes in self._shop_frames(deadline, browsing=True):
            target = self._shop_gift_tab(boxes, tabs)
            if target is not None:
                self.click(target, after_sleep=0.5)
                return True
            # A lost first click can leave 精品推荐 open. Recheck the current
            # sidebar and absence of tabs/modal before retrying this entry only.
            entry = self._shop_find(boxes, fixed_pattern('品质甄选'), (0, 0, 0.18, 0.40))
            any_tabs = self._shop_matches(
                boxes, fixed_pattern('新手礼包', '臻品礼包', '重逢礼遇', '周期礼包', '常驻礼包', '限时礼包'), (0, 0, 1, 0.2))
            if entry is not None and not any_tabs and entry_retries < 3:
                self.click(entry, after_sleep=0.5)
                entry_retries += 1
        return False

    def _shop_gift_tab_active(self, boxes, tabs):
        # All captions remain visible while another list is selected. Use
        # only the current frame and never infer selection from hover.
        frame = getattr(self, 'frame', None)
        target = self._shop_gift_tab(boxes, tabs)
        labels = self._shop_matches(
            boxes, fixed_pattern('新手礼包', '臻品礼包', '重逢礼遇', '周期礼包', '常驻礼包', '限时礼包'),
            (.15, .08, .97, .16))
        selected = [box for box in labels if has_tab_underline(frame, box)]
        return None if not selected else len(selected) == 1 and selected[0] is target

    def _shop_supply_dialog(self, boxes, item):
        """Return (observed layout, verified purchase control) from one frame.

        PC evidence: the large product heading and its free price share a row
        below the switching tabs. The left product limit and bottom buttons
        complete the modal geometry; a bare free word alone cannot authorize it.
        """
        header = (0.32, 0.23, 0.68, 0.315)
        price_region = (0.73, 0.23, 0.85, 0.315)
        limit_region = (0.20, 0.44, 0.33, 0.53)
        products = self._shop_matches(boxes, r'.*(?:礼包|补给箱|礼箱|礼盒).*', header)
        prices = self._shop_matches(boxes, r'.+', price_region)
        limits = self._shop_matches(boxes, r'.*限购.*', limit_region)
        observed = (any(box.height / self.height >= 0.034 for box in products)
                    or bool(prices) or bool(limits))
        if not observed:
            return False, None
        if (len(products) != 1 or self._shop_supply_name(products[0].name) != item
                or not 0.034 <= products[0].height / self.height <= 0.07):
            return True, None
        title = products[0]
        if (len(prices) != 1 or re.sub(r'\s+', '', prices[0].name or '') != '免费'
                or prices[0].height / self.height < 0.03):
            return True, None
        free = prices[0]
        if abs((title.y + title.height / 2) - (free.y + free.height / 2)) / self.height > 0.015:
            return True, None
        period = {'每日补给箱': '日', '每周补给箱': '周', '周周乐补给箱': '周'}.get(item)
        if (period is None or len(limits) != 1
                or re.sub(r'\s+', '', limits[0].name or '') != period + '限购1/1'):
            return True, None
        # Restrict evidence to the modal body: an unselected paid tab is above
        # it and cards behind the modal remain visible below it.
        body = (0.18, 0.22, 0.85, 0.81)
        body_products = self._shop_matches(boxes, r'.*(?:礼包|补给箱|礼箱|礼盒).*', body)
        if len(body_products) != 1 or body_products[0] is not title:
            return True, None
        paid = self._shop_matches(
            boxes, r'.*(?:[￥¥$]\d|\d+(?:\.\d+)?(?:元|信用币|坍塌晶条)|'
                   r'(?:价格|售价|总价|合计|需支付)[:：]?\d).*', body)
        if paid:
            return True, None
        buttons = (0.2, 0.5, 0.8, 0.9)
        confirm = self._shop_find(boxes, fixed_pattern('购买', '确认'), buttons)
        cancel = self._shop_find(boxes, fixed_pattern('取消'), buttons)
        if (confirm is None or cancel is None
                or self._shop_find(boxes, fixed_pattern('购买'), (0.56, 0.70, 0.70, 0.83)) is not confirm
                or self._shop_find(boxes, fixed_pattern('取消'), (0.32, 0.70, 0.46, 0.83)) is not cancel
                or abs((confirm.y + confirm.height / 2)
                       - (cancel.y + cancel.height / 2)) / self.height > 0.02):
            return True, None
        return True, confirm

    def _shop_card_is_claimed(self, boxes, entry, weekly):
        """Associate the two sold-out marks with this card, never a neighbour."""
        x = (entry.x + entry.width / 2) / self.width
        y = (entry.y + entry.height / 2) / self.height
        if not (0.17 <= x <= 0.9 and 0.25 <= y <= 0.9):
            return False
        period = '周' if weekly else '日'
        limit = self._shop_find(boxes, period + r'限购0(?:/1)?',
                                (x - 0.055, y - 0.06, x + 0.055, y - 0.01))
        sold_out = self._shop_find(boxes, fixed_pattern('已领取', '已购买', '已售罄'),
                                   (x - 0.055, y + 0.015, x + 0.055, y + 0.075))
        return limit is not None and sold_out is not None

    def _shop_claim_free_gift(self, item, tabs, deadline):
        label = '购买免费礼包'
        weekly = item in ('每周补给箱', '周周乐补给箱')
        item_pattern = r'(?:每周补给箱|周周乐补给箱)' if weekly else re.escape(item)
        if not self._shop_click_gift_tab(tabs, deadline):
            return self._shop_failed(label, f'{item}：未确认礼包标签')
        # Open only the named supply box. A free label on another card is not
        # permission to buy that card, nor evidence for the later confirmation.
        missing_frames = 0
        missing_notice_attempts = None
        wrong_tab_frames = 0
        tab_retries = 0
        for boxes in self._shop_frames(deadline, tabs=tabs, browsing=True):
            if not self._shop_is_gift_list(boxes, tabs):
                missing_frames = 0
                wrong_tab_frames = 0
                continue
            entries = self._shop_matches(boxes, fixed_pattern(
                *(('每周补给箱', '周周乐补给箱') if weekly else (item,))))
            active = self._shop_gift_tab_active(boxes, tabs)
            others = (('每日补给箱', '好运礼箱', '特惠周礼盒') if weekly
                      else ('阶梯礼包', '主题精选', '好运礼袋'))
            if active is False or (active is None and not entries and self._shop_matches(
                    boxes, fixed_pattern('启航心智自选礼箱', '启航基核补给箱', *others), (.16, .16, .96, .94))):
                missing_frames = 0
                wrong_tab_frames += 1
                if wrong_tab_frames >= 2 and tab_retries < 2:
                    self.click(self._shop_gift_tab(boxes, tabs), after_sleep=0.5)
                    tab_retries += 1
                    wrong_tab_frames = 0
                continue
            wrong_tab_frames = 0
            done = self._shop_find(boxes, re.compile(item_pattern + r'[:：]?(已领取|已购买|已售罄)'))
            if done is not None:
                return True
            entry = entries[0] if len(entries) == 1 else None
            if entry is not None:
                if self._shop_card_is_claimed(boxes, entry, weekly):
                    return True
                item = self._shop_supply_name(entry.name)
                if item is None:
                    return self._shop_failed(label, '补给箱名称不唯一，未打开商品')
                self.click(entry, after_sleep=0.5)
                break
            # Unclaimed weekly boxes are first on the initial list. Absence
            # after two fresh list observations is a skip, not proof of purchase.
            # Do not scroll into paid products to search for an already hidden box.
            if weekly and not entries:
                notices = self._shop_notice_attempts
                missing_frames = missing_frames + 1 if notices == missing_notice_attempts else 1
                missing_notice_attempts = notices
                if missing_frames >= 2:
                    self._weekly_gift_skip_reason = '首屏未发现周周乐补给箱，已跳过'
                    self.info_set('每周免费礼包', self._weekly_gift_skip_reason)
                    return True
            else:
                missing_frames = 0
        else:
            if wrong_tab_frames:
                return self._shop_failed(label, f'{item}：仍在其他礼包页，未确认切页')
            return self._shop_failed(label, f'{item}：未找到商品，不能视为已领取')
        dialog = (0.2, 0.15, 0.8, 0.88)
        buttons = (0.2, 0.5, 0.8, 0.9)
        list_frames = card_retries = 0
        for boxes in self._shop_frames(deadline, tabs=tabs, reopen_item=item):
            if self._shop_is_gift_list(boxes, tabs):
                # Unchanged catalogue after the click, not a checkout with
                # conflicting titles. Reopen only a verified free card. Once
                # a purchase has been sent, this loop is never re-entered.
                entry = self._shop_find(boxes, re.escape(item), (.17, .24, .90, .89))
                if entry is not None and self._shop_free_card(boxes, entry, weekly):
                    list_frames += 1
                    if list_frames >= 2 and card_retries < 2:
                        self.click(entry, after_sleep=0.5)
                        card_retries += 1
                        list_frames = 0
                else:
                    list_frames = 0
                continue
            list_frames = 0
            observed, confirm = self._shop_supply_dialog(boxes, item)
            if observed:
                if confirm is None:
                    return self._shop_failed(label, f'{item}：免费补给箱详情证据不完整或存在冲突，未购买')
                self.click(confirm, after_sleep=0.5)
                return self._shop_finish_free_claim(item, tabs, deadline)
            if self._shop_find(boxes, fixed_pattern('每日晶条礼包'), (0.2, 0.22, 0.8, 0.88)):
                cancel = self._shop_find(boxes, fixed_pattern('取消'), buttons)
                if cancel is not None:
                    self.click(cancel, after_sleep=0.4)
                return self._shop_failed(label, f'{item}：出现付费礼包，已停止')
            # A zero total cannot associate a background card with an open
            # checkout. Conflicting gift names make product identity unclear.
            products = self._shop_matches(boxes, r'.*(?:礼包|补给箱).*', dialog)
            if any(self._shop_supply_name(box.name) != item for box in products):
                return self._shop_failed(label, f'{item}：确认区域出现其他礼包名称，未购买')
            title = self._shop_find(boxes, fixed_pattern(item), dialog)
            # Only an explicit status naming this item proves prior completion.
            # Generic "已领取" elsewhere on the shop page may belong to another card.
            done = self._shop_find(boxes, re.compile(re.escape(item) + r'[:：]?(已领取|已购买|已售罄)'), dialog)
            if done is not None:
                close = self._shop_find(boxes, fixed_pattern('关闭', '取消'), buttons)
                if close is None:
                    return self._shop_failed(label, f'{item}：已领状态未能关闭')
                self.click(close, after_sleep=0.4)
                return self._shop_returned_to_gifts(tabs, deadline)
            if title is None:
                continue
            confirm = self._shop_find(boxes, fixed_pattern('购买', '确认'), buttons)
            cancel = self._shop_find(boxes, fixed_pattern('取消'), buttons)
            if confirm is None or cancel is None:
                continue
            # The legacy layout requires an explicitly labelled checkout total;
            # the observed PC layout above requires its complete geometry.
            free = self._shop_find(
                boxes, r'(?:总价|合计|需支付)[:：]?(?:免费|0(?:\.0+)?(?:元)?)',
                (0.25, 0.45, 0.75, 0.85))
            paid = any(re.search(
                r'(?:价格|售价|总价|合计|需支付)[:：]?(?!0(?:\.0+)?(?:元)?$)\d|[￥¥$]\d|每日晶条礼包',
                re.sub(r'\s+', '', box.name or ''))
                for box in boxes
                if 0.2 <= (box.x + box.width / 2) / self.width <= 0.8
                and 0.15 <= (box.y + box.height / 2) / self.height <= 0.9)
            if free is None or paid:
                return self._shop_failed(label, f'{item}：确认页未核实明确免费或零价，未购买')
            self.click(confirm, after_sleep=0.5)
            return self._shop_finish_free_claim(item, tabs, deadline)
        return self._shop_failed(label, f'{item}：未确认商品详情与购买弹窗')

    def _shop_free_card(self, boxes, entry, weekly):
        x = (entry.x + entry.width / 2) / self.width
        y = (entry.y + entry.height / 2) / self.height
        limit = self._shop_find(boxes, ('周' if weekly else '日') + r'限购1(?:/1)?',
                                (x - .055, y - .06, x + .055, y - .01))
        price = self._shop_find(boxes, r'.+', (x - .055, y + .015, x + .055, y + .075))
        return limit is not None and price is not None and normalize_text(price.name) == '免费'

    def _shop_has_modal(self, boxes):
        if self._shop_matches(
                boxes, fixed_pattern('获得道具', '获得奖励', '点击空白处关闭', '点击空白关闭', '点击屏幕任意位置继续', '点击任意位置继续')):
            return True
        controls = self._shop_matches(boxes, fixed_pattern('购买', '确认', '取消'), (0.2, 0.5, 0.8, 0.9))
        return bool(controls) and not is_featured_contract_copy(boxes, controls, self.width, self.height)

    def _shop_is_gift_list(self, boxes, tabs):
        return (self._shop_find(boxes, fixed_pattern('品质甄选'), (0, 0, 0.5, 0.40)) is not None
                and self._shop_gift_tab(boxes, tabs) is not None
                and not self._shop_has_modal(boxes))

    def _shop_returned_to_gifts(self, tabs, deadline):
        for boxes in self._shop_frames(deadline, tabs=tabs):
            if self._shop_is_gift_list(boxes, tabs):
                return True
        return self._shop_failed('购买免费礼包', '未确认已返回礼包列表')

    def _shop_finish_free_claim(self, item, tabs, deadline):
        reward_closes = list_frames = unknown_frames = recovery_escs = 0
        cancel_attempts = 0
        cancel_frames = 0
        # A supply box can first award the box, then open it in another reward
        # overlay. Keep transitions in this loop so a brief animation cannot
        # hand control to a list-only waiter and strand the next overlay.
        notice_attempts = self.__dict__.get('_shop_notice_attempts', 0)
        for boxes in self._shop_frames(deadline, limit=24, tabs=tabs):
            reward = self._shop_find(boxes, fixed_pattern('获得道具', '获得奖励'))
            close = self._shop_find(boxes, fixed_pattern('点击空白处关闭', '点击空白关闭', '点击屏幕任意位置继续', '点击任意位置继续'),
                                    (0, 0.5, 1, 1))
            if reward is not None:
                list_frames = unknown_frames = 0
                cancel_frames = 0
                if reward_closes < 4:
                    if close is not None:
                        self.click(close, after_sleep=0.5)
                    else:
                        self.send_key('esc', after_sleep=0.5)
                    reward_closes += 1
                continue
            if self._shop_find(boxes, fixed_pattern('每日晶条礼包'), (0.32, 0.23, 0.68, 0.315)) is not None:
                list_frames = unknown_frames = 0
                cancel = self._shop_find(boxes, fixed_pattern('取消'), (0.2, 0.5, 0.8, 0.9))
                # The paid offer can still be on screen while its close animation
                # runs. Retry only a fresh, unambiguous left-hand Cancel button.
                left_cancel = self._shop_find(boxes, fixed_pattern('取消'), (0.32, 0.70, 0.46, 0.83))
                if cancel is None or left_cancel is not cancel:
                    cancel_frames = 0
                    continue
                cancel_frames += 1
                if cancel_attempts == 0 or (reward_closes and cancel_frames >= 2):
                    if cancel_attempts >= 3:
                        return self._shop_failed('购买免费礼包', f'{item}：领取后每日晶条礼包弹窗未关闭')
                    self.click(cancel, after_sleep=0.4)
                    cancel_attempts += 1
                    cancel_frames = 0
                continue
            cancel_frames = 0
            returned = self._shop_is_gift_list(boxes, tabs)
            recovered_claim = False
            if returned and self._shop_notice_attempts > notice_attempts:
                # If Esc closed a reward before it was observed, only an
                # explicit sold-out status for this exact item can replace it.
                done = self._shop_find(boxes, re.compile(re.escape(item) + r'[:：]?(已领取|已购买|已售罄)'))
                entry = self._shop_find(boxes, fixed_pattern(item))
                recovered_claim = (done is not None or (entry is not None and
                    self._shop_card_is_claimed(boxes, entry, item != '每日补给箱')))
            if (reward_closes or recovered_claim) and returned:
                unknown_frames = 0
                list_frames += 1
                if list_frames >= 2:
                    return True
            else:
                list_frames = 0
                if reward_closes:
                    unknown_frames += 1
                    # Return-only recovery after an observed reward. This does
                    # not establish success or authorize any purchase control.
                    if unknown_frames >= 2 and recovery_escs < 2:
                        self.send_key('esc', after_sleep=0.5)
                        recovery_escs += 1
                        unknown_frames = 0
        return self._shop_failed('购买免费礼包', f'{item}：未确认奖励弹窗及领取结果')

    def collect_shop_wishlist(self):
        """Buy configured wishlist items across the 6 exchange shops safely."""
        label = '商店心愿单购买'
        self.sleep(0.01)
        if self.is_adb():
            return self._shop_failed(label, '此商店心愿单流程适用于 PC 客户端')
        self.info_set('current_task', 'wishlist_shop')
        self.ensure_main()
        deadline = time.monotonic() + 180
        self.send_key('e', after_sleep=0.8)
        if not self._shop_enter_exchange_hall(deadline):
            return self._shop_failed(label, '未确认进入易物所界面')

        purchased = []
        for shop_name in self.wishlist_shop_names:
            self.sleep(0.01)
            if time.monotonic() >= deadline:
                return self._shop_failed(label, f'{shop_name}前超时')
            outcome = self._shop_buy_wishlist_in_store(shop_name, deadline)
            if outcome is False:
                return False
            if outcome == 'purchased':
                purchased.append(shop_name)

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return self._shop_failed(label, '返回导航前超时')
        if self.ensure_main(time_out=min(30, remaining)) is False:
            return self._shop_failed(label, '返回导航失败')
        if time.monotonic() >= deadline:
            return self._shop_failed(label, '返回导航超时')
        detail = ('已完成心愿单购买：' + '、'.join(purchased)) if purchased else '已检查 6 个易物所商店，无待购心愿单'
        self.info_set(label, detail)
        self.log_info(f'{label}：{detail}')
        return True

    def _shop_exchange_visible(self, boxes):
        return any(
            self._shop_matches(boxes, fixed_pattern(name), (0, 0.08, 0.32, 0.92))
            for name in self.wishlist_shop_names
        )

    def _shop_enter_exchange_hall(self, deadline):
        clicked_entry = 0
        for boxes in self._shop_frames(deadline, limit=12):
            if self._shop_exchange_visible(boxes):
                return True
            exchange = self._shop_find(boxes, fixed_pattern('易物所'), (0, 0.78, 0.24, 1.0))
            if exchange is not None:
                self.click(exchange, after_sleep=0.8)
                clicked_entry += 1
                continue
            # Fallback to the verified PC bottom-left exchange button only when the shop sidebar is confirmed.
            shop_sidebar = self._shop_matches(
                boxes, fixed_pattern('品质甄选', '精品推荐', '限时礼包', '外观采购'), (0, 0.08, 0.25, 0.80)
            )
            if shop_sidebar and clicked_entry < 2:
                self.click_relative(0.055, 0.946, after_sleep=0.8)
                clicked_entry += 1
        return False

    def _shop_buy_wishlist_in_store(self, shop_name, deadline):
        """Select one exchange shop, click one-click wishlist buy if present, and confirm."""
        label = '商店心愿单购买'
        selected = False
        for boxes in self._shop_frames(deadline, limit=6):
            tab = self._shop_find(boxes, fixed_pattern(shop_name), (0, 0.08, 0.35, 0.92))
            if tab is not None:
                self.click(tab, after_sleep=0.8)
                selected = True
                break
        if not selected:
            self.log_info(f'{label}：未找到「{shop_name}」，跳过')
            return 'skipped'

        buy_clicked = False
        no_button_frames = 0
        for boxes in self._shop_frames(deadline, limit=8):
            if self._shop_matches(boxes, fixed_pattern('加载中', '资源加载中', '正在加载', '通信中')):
                no_button_frames = 0
                self.sleep(0.3)
                continue
            if self._shop_has_modal(boxes):
                continue
            buttons = self._shop_matches(
                boxes,
                fixed_pattern('一键购买', '心愿单购买', '购买'),
                (0.62, 0.76, 1.0, 1.0),
            )
            if len(buttons) == 1:
                self.click(buttons[0], after_sleep=0.6)
                buy_clicked = True
                break
            if len(buttons) > 1:
                return self._shop_failed(label, f'{shop_name}：右下购买按钮不唯一，未盲点')
            no_button_frames += 1
            if no_button_frames >= 2:
                return 'skipped'
        if not buy_clicked:
            return 'skipped'

        confirmed = False
        reward_closed = False
        for boxes in self._shop_frames(deadline, limit=14):
            if self._shop_matches(boxes, fixed_pattern('加载中', '资源加载中', '正在加载', '通信中')):
                self.sleep(0.3)
                continue
            reward = self._shop_find(boxes, fixed_pattern('获得道具', '获得奖励'))
            close = self._shop_find(
                boxes,
                fixed_pattern('点击空白处关闭', '点击屏幕任意位置继续', '点击任意位置继续'),
                (0, 0.5, 1, 1),
            )
            if reward is not None or close is not None:
                if close is not None:
                    self.click(close, after_sleep=0.6)
                else:
                    self.send_key('esc', after_sleep=0.6)
                reward_closed = True
                continue
            if confirmed and reward_closed and not self._shop_has_modal(boxes):
                return 'purchased'
            if not confirmed:
                modal_boxes = [
                    box for box in boxes
                    if 0.18 <= (box.x + box.width / 2) / self.width <= 0.85
                    and 0.15 <= (box.y + box.height / 2) / self.height <= 0.90
                ]
                if any(self.wishlist_paid_guard.search(normalize_text(box.name)) for box in modal_boxes):
                    cancel = self._shop_find(boxes, fixed_pattern('取消'), (0.2, 0.5, 0.8, 0.9))
                    if cancel is not None:
                        self.click(cancel, after_sleep=0.4)
                    return self._shop_failed(label, f'{shop_name}：弹窗出现付费货币或坍塌晶条，已取消')
                confirm = self._shop_find(boxes, fixed_pattern('购买', '确认'), (0.45, 0.50, 0.85, 0.92))
                if confirm is not None:
                    self.click(confirm, after_sleep=0.6)
                    confirmed = True
                    continue
                if not self._shop_has_modal(boxes):
                    # Button did not open a confirm modal (e.g. insufficient currency / empty wishlist).
                    return 'skipped'
        if confirmed and reward_closed:
            return 'purchased'
        if confirmed:
            return self._shop_failed(label, f'{shop_name}：确认购买后未确认奖励弹窗')
        return 'skipped'
