"""限时活动相关：活动自律（物资关卡）、活动层（喝水/吃饭/领奖）、活动列表识别。"""

import re

from src.core.BaseGfTask import map_re, parse_time_option, pop_ups
from src.tasks.daily.daily_common_mixin import (
    chapter_suffix_re,
    down_chapter_re,
    middle_chapter_re,
    up_chapter_re,
)

activity_time_re = re.compile(r"^(\d+)\s*(?:天|days?)\s*(\d+)\s*(?:小时|hours?)", re.I)


class DailyActivityMixin:
    def activities(self):
        """检查补给活动入口并返回领取结果。"""
        self.info_set("current_task", "activity_stamina")
        return self._collect_supply_activities()

    def _collect_supply_activities(self):
        """逐项领取补给，区分活动缺席与页面未确认并恢复主页。"""
        uncertain = False
        try:
            self.wait_click_ocr(
                match=["活动"], box=self.box._activities, after_sleep=1, time_out=3, raise_if_not_found=False
            )
            if not self._ensure_supply_menu():
                self.info_set("情报补给", "待核查：未确认活动列表打开")
                self.info_set("战前补给", "待核查：未确认活动列表打开")
                return "待核查"
            for reward_activity in ("情报补给", "战前补给"):
                self.info_set(reward_activity, "检查中")
                if not self._open_supply_activity(reward_activity):
                    self.info_set(reward_activity, "未找到入口，跳过")
                    self.log_info(f"{reward_activity}：活动列表中未找到入口，跳过")
                    continue
                if self._claim_supply_activity(reward_activity) == "待核查":
                    uncertain = True
            return "待核查" if uncertain else True
        finally:
            self.ensure_main()

    def _ensure_supply_menu(self):
        """结合侧边列表与主页标识确认活动菜单打开。"""
        menu_box = self.box_of_screen(0.035, 0.10, 0.23, 0.84)

        def opened():
            """仅在侧栏可识别且不再是主页时确认菜单。"""
            menu = self.ocr(
                box=menu_box,
                match=re.compile(r"^\s*(?:情\s*报\s*补\s*给|战\s*前\s*补\s*给|新\s*手|活\s*动)\s*$"),
            )
            home = self.ocr(box=self.box.right, match=["整备室", "活动层", "招募"])
            names = {re.sub(r"\s+", "", box.name) for box in menu}
            return not home and bool(names & {"情报补给", "战前补给"} or {"新手", "活动"} <= names)

        if self.wait_until(opened, time_out=4, settle_time=0):
            self.log_info("已确认活动列表打开")
            return True
        self.log_warning("未确认活动列表打开，跳过补给检查")
        self.screenshot("supply_menu_not_open")
        return False

    def _open_supply_activity(self, reward_activity):
        menu_box = self.box_of_screen(0.035, 0.10, 0.23, 0.84)
        match = re.compile(r"^\s*" + r"\s*".join(map(re.escape, reward_activity)) + r"\s*$")
        # 活动列表会记住滚动位置；从顶部开始，覆盖藏在列表下方的补给入口。
        self._scroll_supply_menu(30)
        for page in range(8):
            if self.wait_click_ocr(
                match=match, box=menu_box, time_out=1, raise_if_not_found=False, after_sleep=0.6, log=True
            ):
                return True
            if page < 7:
                self._scroll_supply_menu(-3)
        return False

    def _scroll_supply_menu(self, count):
        """ADB 滑动补给侧栏；PC 临时切前台滚动后恢复窗口和鼠标。"""
        self.sleep(0.01)
        if self.is_adb():
            # 三格滚轮对应一页；回顶的 30 格需要多次下拖，不能只滑一页。
            for _ in range((abs(count) + 2) // 3):
                self.swipe_relative(0.12, 0.40 if count > 0 else 0.72, 0.12, 0.72 if count > 0 else 0.40, duration=0.3)
                self.sleep(0.6)
            return
        interaction = getattr(self.executor, "interaction", None)
        scroll = getattr(interaction, "scroll", None)
        if not callable(scroll):
            raise RuntimeError("当前输入后端不支持补给列表滚动")
        x, y = int(self.width * 0.12), int(self.height * 0.60)
        scroll(x, y, count)
        self.sleep(0.6)

    def _claim_supply_activity(self, reward_activity):
        """验证补给页与领取结果，无法确认时保留待核查。"""
        page_match = re.compile(r"^\s*" + r"\s*".join(map(re.escape, reward_activity)) + r"\s*$")
        # 战前补给的正文标题位于画面中下方、左半屏；排除侧栏，不能仅凭入口文字确认页面。
        page_box = self.box_of_screen(0.24, 0, 1, 1)
        claim_match = re.compile(r"^\s*(?:一\s*键\s*)?领\s*取(?:\s*奖\s*励)?\s*$")
        empty_match = re.compile(
            r"已\s*领\s*取|暂无可领取|未到领取时间|未到开放时间|"
            r"(?:\d+\s*天\s*)?\d+\s*:\s*\d{2}\s*:\s*\d{2}\s*后\s*可\s*领取"
        )
        claimed = 0
        for _ in range(10):
            if not self.wait_ocr(match=page_match, box=page_box, time_out=3, raise_if_not_found=False):
                self.info_set(reward_activity, "待核查：未确认补给页面")
                return "待核查"
            # 必须完整匹配，不能把「已领取」当成「领取」反复点击。
            if not self.wait_click_ocr(
                match=claim_match, box=self.box.right, time_out=2, raise_if_not_found=False, after_sleep=0.3
            ):
                if claimed:
                    self.info_set(reward_activity, self.tr("已确认领取 {count} 次").format(count=claimed))
                    self.log_info(f"{reward_activity}：已确认领取 {claimed} 次")
                    return True
                if self.wait_ocr(match=empty_match, box=self.box.right, time_out=1, raise_if_not_found=False):
                    self.info_set(reward_activity, "已领取或未到领取时间")
                    return True
                self.info_set(reward_activity, "待核查：未识别到领取按钮或领取状态")
                return "待核查"
            if not self.wait_ocr(match=pop_ups, box=self.box.bottom, time_out=5, raise_if_not_found=False):
                self.info_set(reward_activity, "待核查：点击后未确认奖励弹窗")
                return "待核查"
            self.wait_pop_up(time_out=6, count=1)
            claimed += 1
        self.info_set(reward_activity, "待核查：领取按钮持续出现")
        return "待核查"

    def _enter_free_time_layer(self):
        # 点击命中不代表切页成功；只有活动层 HUD 才能开始移动和交互。
        """有限重试进入活动层，避免主页漏读导致长时间等待。"""
        for attempt in range(3):
            self.log_info(f"尝试进入活动层：第 {attempt + 1}/3 次")
            self.wait_click_ocr(
                match="活动层",
                box=self.box.right,
                time_out=2,
                raise_if_not_found=False,
                after_sleep=0.5,
            )
            if self.is_free_layer(time_out=8):
                return True
            # 已离开主页时可能正在加载，不在未知页面再次点击。
            home = self.ocr(box=self.box.right, match=["整备室", "公共区", "活动层", "招募"])
            if len(home) < 2:
                if self.is_free_layer(time_out=12):
                    return True
                # 额外等待后重新确认主页，避免单次 OCR 漏读提前结束重试。
                home = self.ocr(box=self.box.right, match=["整备室", "公共区", "活动层", "招募"])
                if len(home) < 2:
                    break
        self.log_warning("活动层入口未成功打开，恢复主页后继续后续步骤")
        self.screenshot("activity_layer_entry_failed")
        return False

    def free_time_layer(self):
        """执行活动层日常，区分失败和跳过结果并返回主页。"""
        self.info_set("current_task", "free_time_layer")
        completed = True
        uncertain = False
        for skip_option in ("跳过活动层喝水", "跳过活动层吃饭"):
            if self.config.get(skip_option, False):
                continue
            if not self._enter_free_time_layer():
                self.ensure_main(time_out=60)
                completed = False
                continue
            if self.is_free_layer(time_out=1):
                if skip_option == "跳过活动层喝水":
                    drink_result = self.do_food_flow(
                        enter_func=self.go_drink,
                        entry_match=re.compile("茶歇一刻"),
                        main_btn="制作",
                        second_btn="确认",
                        skip_end_match=["饮品加成"],
                        need_extra_confirm=False,
                    )
                    if drink_result is not True:
                        if drink_result == "entry":
                            self.log_warning(
                                "未找到茶歇一刻入口，角色可能被挡住，请检查「喝水」按键时长，参考 1.087-1.0-0.8"
                            )
                        elif drink_result == "button":
                            self.log_warning("喝水流程未完成：未找到制作按钮，请检查移动是否到位或界面是否已加载完成")
                        else:
                            self.log_warning("喝水流程未完成：未找到确认按钮，请检查界面是否已加载完成")
                        completed = False

                else:
                    eat_result = self.do_food_flow(
                        enter_func=self.go_eat,
                        entry_match=re.compile("美味烹调"),
                        main_btn="下一步",
                        second_btn="确认邀请",
                        skip_end_match=["前往战役"],
                        need_extra_confirm=True,
                        need_again_test=True,
                        select_dish=self.select_food if (self.config.get("指定菜品") or "").strip() else None,
                    )
                    if eat_result is not True:
                        if eat_result != "dish":
                            self.log_warning("吃饭流程未完成，请检查移动是否到位或界面是否已加载完成")
                        completed = False
            else:
                self.log_error("没检测到活动层页面")
                completed = False
            self.ensure_main(time_out=60)
        # 奖励领取属于活动层本身；即使关闭浇花，也要进入一次 F2 面板处理逸趣导算奖励。
        if not self._enter_free_time_layer():
            self.ensure_main(time_out=60)
            return False
        if self.is_free_layer(time_out=1):
            if self.config.get("活动层浇花", True):
                water_result = self.water_flowers()
                if water_result is False:
                    completed = False
                elif water_result == "待核查":
                    uncertain = True
            elif self._ensure_activity_panel():
                self._claim_activity_panel_rewards()
            else:
                completed = False
        else:
            self.log_error("没检测到活动层页面，跳过领奖和浇花")
            completed = False
        self.ensure_main(time_out=60)
        return "待核查" if uncertain and completed else completed

    def _ensure_activity_panel(self):
        panel_match = re.compile(
            r"逸\s*趣(?:\s*导\s*算|\s*事\s*件)?|宜\s*居\s*值|栽\s*培|生\s*长\s*阶\s*段|浇\s*灌|一\s*键\s*领\s*取"
        )
        panel_box = self.box_of_screen(0.13, 0.16, 0.87, 0.82)

        def is_open(timeout):
            return bool(
                self.wait_ocr(match=panel_match, box=panel_box, time_out=timeout, raise_if_not_found=False, log=True)
            )

        # 已打开时不要再次按 F2，以免把面板关闭。领奖态也属于已打开状态。
        if is_open(1):
            self.log_info("活动层面板已打开")
            return True
        for attempt in range(2):
            self.log_info(f"尝试打开活动层面板：发送 F2（第 {attempt + 1}/2 次）")
            self.send_key("f2", down_time=0.15, after_sleep=1)
            if is_open(4):
                self.log_info("已确认 F2 面板打开")
                return True
        self.log_info("F2 后未检测到面板，尝试点击顶部 F2 入口")
        if self.wait_click_ocr(
            match=re.compile(r"^F\s*2$"),
            box=self.box_of_screen(0.65, 0, 0.74, 0.12),
            time_out=2,
            raise_if_not_found=False,
            after_sleep=1,
            log=True,
        ):
            if is_open(4):
                self.log_info("点击入口后已确认活动层面板打开")
                return True
        self.log_error("活动层 F2 面板未打开：按键重试及入口点击未成功，跳过领奖和浇花")
        return False

    def _claim_activity_panel_rewards(self):
        """领取逸趣导算进度奖励，并关闭每次领取后的通用奖励弹层。"""
        claim_match = re.compile(r"^\s*(?:一\s*)?键\s*领\s*取\s*$")
        claim_box = self.box_of_screen(0.10, 0.08, 0.95, 0.90)
        claimed = False
        for _ in range(5):
            if not self.wait_click_ocr(
                match=claim_match,
                box=claim_box,
                time_out=1,
                raise_if_not_found=False,
                after_sleep=0.5,
                log=True,
            ):
                break
            claimed = True
            self.wait_pop_up(time_out=6, count=1)
        if claimed:
            self.log_info("活动层逸趣导算进度奖励已领取")
        return claimed

    def _dismiss_activity_progress_dialog(self):
        """关闭遮住栽培页签的进度窗口，并确认它已消失。"""
        # 总览本身也显示“逸趣导算进度”；只有弹窗独有的“奖励清单”才能授权返回。
        # 关闭后仍应按同一标记核验，不能把露出的总览标题当成关闭失败。
        match = re.compile(r"奖\s*励\s*清\s*单")
        box = self.box_of_screen(0.13, 0.16, 0.87, 0.82)
        if not self.wait_ocr(match=match, box=box, time_out=1, raise_if_not_found=False):
            return True
        self.back(after_sleep=1)
        if self.wait_ocr(match=match, box=box, time_out=2, raise_if_not_found=False):
            self.log_warning("逸趣导算进度窗口未关闭，跳过被遮挡的栽培入口")
            return False
        return True

    def water_flowers(self):
        """验证浇灌次数，无法识别栽培入口时标记待核查。"""
        self.info_set("current_task", "water_flowers")
        if not self._ensure_activity_panel():
            self.info_set("浇灌", "已跳过：未识别到栽培入口")
            self.log_info("未识别到栽培入口，跳过浇灌并继续后续任务")
            return "待核查"
        # F2 可能先停在逸趣导算奖励页；先处理奖励，再导航到栽培。
        self._claim_activity_panel_rewards()
        if self._dismiss_activity_progress_dialog() is False:
            self.info_set("浇灌", "待核查：进度窗口未关闭")
            return "待核查"
        watering_match = re.compile(r"浇\s*灌")
        # F2 可能直接选中栽培页；优先识别内容，避免依赖选中页签的黑字。
        on_watering_page = self.wait_ocr(match=watering_match, box=self.box.right, time_out=2, raise_if_not_found=False)
        on_overview = False
        if not on_watering_page:
            on_overview = self.wait_ocr(
                match=re.compile(r"栽\s*培\s*天\s*数|生\s*长\s*阶\s*段"),
                box=self.box_of_screen(0.36, 0.43, 0.85, 0.59),
                time_out=2,
                raise_if_not_found=False,
                log=True,
            )
        if on_overview:
            self.log_info("F2 已打开栽培概览，直接前往浇灌")
        if not on_watering_page and not on_overview:
            # 未进入栽培页时才切换页签，允许文字前带图标。
            if not self.wait_click_ocr(
                match=re.compile(r"栽\s*培"),
                box=self.box_of_screen(0.30, 0.15, 0.42, 0.25),
                time_out=10,
                raise_if_not_found=False,
                after_sleep=2,
                log=True,
            ):
                self.info_set("浇灌", "已跳过：未识别到栽培入口")
                self.log_info("未识别到栽培入口，跳过浇灌并继续后续任务")
                return "待核查"
        if not self.wait_ocr(match=watering_match, box=self.box.right, time_out=3, raise_if_not_found=False):
            # 部分界面先显示栽培概览，需点击“前往”才进入花盆页面。
            if not self.wait_click_ocr(
                match=re.compile("前往"),
                box=self.box.bottom_right,
                time_out=5,
                raise_if_not_found=False,
                after_sleep=3,
                log=True,
            ):
                self.info_set("浇灌", "已跳过：未识别到浇灌入口")
                self.log_info("未识别到浇灌入口，跳过浇灌并继续后续任务")
                return "待核查"
        watering_buttons = self.wait_ocr(
            match=watering_match, box=self.box.right, time_out=10, raise_if_not_found=False
        )
        if not watering_buttons:
            self.info_set("浇灌", "已跳过：未进入浇灌页面")
            self.log_info("未进入浇灌页面，跳过浇灌并继续后续任务")
            return "待核查"
        # 用按钮文字定位下方次数。旧固定区域只框住“浇灌”，漏掉了次数。
        # 限制在浇灌这一列，避免把右侧施肥的 1/1 当成浇水完成。
        watering_button = watering_buttons[0]
        center_x = (watering_button.x + watering_button.width / 2) / self.width
        bottom_y = (watering_button.y + watering_button.height) / self.height
        count_box = self.box_of_screen(
            max(0, center_x - 0.05), bottom_y, min(1, center_x + 0.05), min(1, bottom_y + 0.12)
        )
        done_match = re.compile(r"^\s*1\s*[/／]\s*1\s*$")
        if self.wait_ocr(match=done_match, box=count_box, time_out=1, raise_if_not_found=False):
            self.log_info("今日已浇灌，跳过重复浇花")
            self.back(after_sleep=2)
            return True
        if not self.wait_click_ocr(
            match=watering_match, box=self.box.right, time_out=5, raise_if_not_found=False, after_sleep=2, log=True
        ):
            self.log_error("未找到浇灌按钮，跳过浇花")
            return False
        self.wait_pop_up(count=1, time_out=5)
        completed = bool(
            self.wait_ocr(match=done_match, box=count_box, time_out=10, raise_if_not_found=False, log=True)
        )
        if not completed:
            self.log_error("点击浇灌后未检测到次数 1/1，浇花未确认完成")
        # 关闭栽培页面后，由活动层共用的 ensure_main 处理退出确认。
        self.back(after_sleep=2)
        return completed

    def _skip_active_food_buff(self, next_match=None):
        """仅处理已生效饮食的覆盖提示，取消重复制作并验证弹窗关闭。"""
        duplicate = re.compile(r"同名(?:菜品|饮品)已生效|覆盖已生效(?:菜品|饮品)|当前已有.+?生效中.*确认更换")

        def page_state():
            """页面状态判定：无重复弹窗且出现预期界面"""
            if self.ocr(match=duplicate, box=self.box.center):
                return False
            if next_match is not None:
                return bool(self.ocr(match=next_match, box=self.box.center))
            return (
                not self.ocr(match="饮品加成")
                and len(self.ocr(match=["Esc", "P", "M", "F1", "F2", "F3", "F4"], box=self.box.top)) >= 5
            )

        if not self.wait_until(
            lambda: self.ocr(match=duplicate, box=self.box.center),
            time_out=3,
            raise_if_not_found=False,
        ):
            return None
        if not self.wait_click_ocr(
            match="取消",
            box=self.box.center,
            time_out=2,
            raise_if_not_found=False,
            after_sleep=0.5,
        ):
            self.screenshot("food_duplicate_cancel_failed")
            return False
        if not self.wait_until(page_state, time_out=3, settle_time=0):
            self.screenshot("food_duplicate_dialog_blocked")
            return False
        self.log_info("已确认同名饮食增益生效，取消重复制作，继续日常")
        return True

    def _confirm_drink_result(self):
        """确认饮品结果页已关闭并回到活动层，丢失点击最多重试三次。"""

        def returned_to_layer():
            # time_out=0 在 ok-script 中使用默认超时，不能用于外层轮询。
            # HUD 同样直接读取当前帧，避免 is_free_layer 内部再次等待。
            """单帧确认结果页消失且活动层 HUD 出现，避免嵌套默认超时。"""
            return (
                not self.ocr(match="饮品加成")
                and len(self.ocr(match=["Esc", "P", "M", "F1", "F2", "F3", "F4"], box=self.box.top)) >= 5
            )

        for attempt in range(3):
            if not self.wait_click_ocr(
                match=re.compile(r"^\s*确\s*认\s*$"),
                box=self.box.bottom,
                time_out=3,
                raise_if_not_found=False,
                after_sleep=1,
            ):
                if returned_to_layer():
                    return True
            elif self.wait_until(returned_to_layer, time_out=4, settle_time=0.3):
                return True
            self.log_warning(f"饮品加成确认后未返回活动层，重试 {attempt + 1}/3")
        self.screenshot("drink_result_blocked")
        return False

    def select_food(self):
        dish = re.sub(r"\s+", "", self.config.get("指定菜品", "") or "")
        if not dish:
            return True
        # 包含匹配：允许菜名前后混入图标字符，以及文字之间的空格。
        dish_match = re.compile(r"\s*".join(re.escape(c) for c in dish))
        grid = self.box_of_screen(0.20, 0.20, 0.56, 0.75)
        detail = self.box_of_screen(0.58, 0.19, 0.72, 0.26)
        self.scroll_relative(0.48, 0.45, 30)
        self.sleep(1)
        for page in range(12):
            boxes = self.wait_ocr(match=dish_match, box=grid, time_out=2, raise_if_not_found=False, log=True)
            if boxes:
                card = boxes[0]
                center_x = (card.x + card.width / 2) / self.width
                name_bottom = (card.y + card.height) / self.height
                status = self.box_of_screen(
                    center_x - 0.033, name_bottom, center_x + 0.033, min(name_bottom + 0.04, 0.755)
                )
                if self.wait_ocr(match=re.compile("可解锁|未解锁"), box=status, time_out=1, raise_if_not_found=False):
                    self.log_warning(f"指定菜品「{dish}」未解锁，跳过吃饭")
                    return False
                self.click(card, after_sleep=1)
                if self.wait_ocr(match=dish_match, box=detail, time_out=3, raise_if_not_found=False, log=True):
                    self.log_info(f"已选择菜品：{dish}")
                    return True
                self.log_warning(f"未确认选中菜品「{dish}」，跳过吃饭")
                return False
            if page < 11:
                self.scroll_relative(0.48, 0.45, -3)
                self.sleep(1)
        self.log_warning(f"未找到指定菜品「{dish}」，跳过吃饭；请检查完整名称及是否已解锁")
        return False

    def do_food_flow(
        self,
        *,
        enter_func,
        entry_match,
        main_btn,
        second_btn,
        skip_end_match,
        need_extra_confirm=False,
        need_again_test=False,
        select_dish=None,
    ):
        """返回 True 表示流程完成；失败时返回 'entry'、'button'、'confirm' 或 'dish' 表示失败阶段。"""
        enter_func(after_sleep=1)
        times = 3 if main_btn == "制作" else 2 if need_again_test else 1
        entry_attempt = 0
        cooking_failures = 0
        retry_cooking = False
        return_cooking_match = re.compile(r"^\s*返\s*回\s*烹\s*饪\s*$")
        while entry_attempt < times or retry_cooking:
            if retry_cooking:
                # 返回烹饪已到配方页，不重复移动或 Alt 点击活动层入口。
                retry_cooking = False
            elif result := self.wait_ocr(match=entry_match, time_out=3):
                entry_attempt += 1
                drink_done = False
                if main_btn == "制作":
                    for entry in result:
                        name = getattr(entry, "name", "")
                        title = re.search(r"茶\s*歇\s*一\s*刻", name)
                        if not title:
                            continue
                        count = re.search(r"(\d+)\s*[/／]\s*(\d+)\s*$", name[title.end() :])
                        if count:
                            drink_done = count.groups() == ("1", "1")
                        else:
                            # 计数可能被 OCR 分成独立框，只读取入口旁及下方的局部区域。
                            h = entry.height
                            count_box = self.box_of_screen(
                                max(0, (entry.x - h) / self.width),
                                max(0, (entry.y - h / 2) / self.height),
                                min(1, (entry.x + entry.width + 4 * h) / self.width),
                                min(1, (entry.y + 3 * h) / self.height),
                            )
                            drink_done = bool(
                                self.ocr(
                                    match=re.compile(r"^\s*1\s*[/／]\s*1\s*$"),
                                    box=count_box,
                                    log=True,
                                )
                            )
                        if drink_done:
                            break
                if drink_done:
                    self.log_info("茶歇一刻 1/1：今日喝水已完成，跳过重复制作")
                    return True
                self.click_with_key("alt", result)
            else:
                return "entry"
            recipe_ready = select_dish is None or self.wait_ocr(
                match=main_btn, box=self.box.bottom_right, time_out=10, raise_if_not_found=False
            )
            if recipe_ready and select_dish is not None and not select_dish():
                return "dish"
            if recipe_ready and self.wait_click_ocr(match=main_btn, box=self.box.bottom_right, time_out=10):
                if need_extra_confirm:
                    # 同名菜品已生效时，“下一步”先弹出覆盖确认，尚未进入邀请页。
                    # 只处理带菜品覆盖文案的中央弹窗，避免误点其他“确认”。
                    overwrite_match = re.compile(
                        r"同名菜品已生效|覆\s*盖\s*已\s*生\s*效\s*菜\s*品|"
                        r"当前已有.+?生效中.*确认更换"
                    )
                    dialog_box = self.box_of_screen(0.25, 0.25, 0.75, 0.75)
                    if self.wait_ocr(match=overwrite_match, box=dialog_box, time_out=3, raise_if_not_found=False):
                        if not self.wait_click_ocr(
                            match=re.compile(r"^\s*确\s*认\s*$"),
                            box=dialog_box,
                            time_out=3,
                            raise_if_not_found=False,
                            after_sleep=0.5,
                        ):
                            return "confirm"
                        if not self.wait_until(
                            lambda: not self.ocr(match=overwrite_match, box=dialog_box),
                            time_out=3,
                            settle_time=0,
                            raise_if_not_found=False,
                        ):
                            return "confirm"
                else:
                    duplicate_result = self._skip_active_food_buff(
                        next_match=second_btn if main_btn == "下一步" else None
                    )
                    if duplicate_result is True:
                        return True
                    if duplicate_result is False:
                        return "confirm"
                    if main_btn == "制作":
                        confirm_match = re.compile(r"^\s*确\s*认\s*$")
                        if not self.wait_until(lambda: bool(self.ocr(match=confirm_match)), time_out=3, settle_time=0):
                            if not self.ocr(match="制作", box=self.box.bottom_right):
                                self.screenshot("food_make_unknown_page")
                                return "confirm"
                            if not self.wait_click_ocr(match="制作", box=self.box.bottom_right, time_out=2):
                                # 页面可能在重试前后推进；点击未命中时再确认一次结果页。
                                if not self.wait_until(
                                    lambda: bool(self.ocr(match=confirm_match)), time_out=3, settle_time=0
                                ):
                                    self.screenshot("food_make_retry_failed")
                                    return "confirm"
                            duplicate_result = self._skip_active_food_buff()
                            if duplicate_result is True:
                                return True
                            if duplicate_result is False:
                                return "confirm"
                            if not self.wait_until(
                                lambda: bool(self.ocr(match=confirm_match)), time_out=3, settle_time=0
                            ):
                                self.screenshot("food_make_not_advanced")
                                return "confirm"
                if not self.wait_click_ocr(match=second_btn, time_out=3, after_sleep=2):
                    self.screenshot("food_second_button_missing")
                    return "confirm"
                if need_extra_confirm:
                    self.wait_click_ocr(match="确认", time_out=3, after_sleep=1)
                food_result = self.skip_dialogs(
                    end_match=[*skip_end_match, return_cooking_match] if need_extra_confirm else skip_end_match,
                    time_out=60,
                    has_dialog=not need_extra_confirm,
                    raise_if_not_found=not need_extra_confirm,
                )
                if need_extra_confirm and not food_result:
                    self.screenshot("cooking_result_unknown")
                    return "confirm"
                if need_extra_confirm and (
                    any(return_cooking_match.search(getattr(box, "name", "")) for box in food_result or [])
                    or self.ocr(match=return_cooking_match, box=self.box.bottom)
                ):
                    cooking_failures += 1
                    self.log_warning(f"烹饪失败，第 {cooking_failures}/3 次")
                    if cooking_failures < 3:
                        for _ in range(3):
                            self.wait_click_ocr(
                                match=return_cooking_match,
                                box=self.box.bottom,
                                time_out=3,
                                raise_if_not_found=False,
                                after_sleep=1,
                            )
                            if self.wait_until(
                                lambda: not self.ocr(match=return_cooking_match, box=self.box.bottom),
                                time_out=3,
                                settle_time=0.3,
                            ):
                                if not self.wait_ocr(
                                    match=main_btn, box=self.box.bottom_right, time_out=5, raise_if_not_found=False
                                ):
                                    # 返回文字的短暂漏读不代表切页成功；仍在失败页时继续有限重试。
                                    retry_page = (
                                        self.wait_ocr(
                                            match=[return_cooking_match, re.compile(rf"^\s*{re.escape(main_btn)}\s*$")],
                                            box=self.box.bottom,
                                            time_out=2,
                                            raise_if_not_found=False,
                                        )
                                        or []
                                    )
                                    if any(return_cooking_match.search(getattr(box, "name", "")) for box in retry_page):
                                        continue
                                    if any(getattr(box, "name", "").strip() == main_btn for box in retry_page):
                                        retry_cooking = True
                                        break
                                    self.screenshot("cooking_retry_menu_missing")
                                    return "confirm"
                                retry_cooking = True
                                break
                        if retry_cooking:
                            continue
                        self.screenshot("cooking_return_blocked")
                    else:
                        self.screenshot("cooking_retry_exhausted")
                    # 连续失败或无法返回配方时退出结果页，避免阻塞后续日常。
                    for _ in range(3):
                        if self.is_free_layer(time_out=1):
                            break
                        if not self.wait_ocr(
                            match=return_cooking_match,
                            box=self.box.bottom,
                            time_out=3,
                            raise_if_not_found=False,
                        ):
                            continue
                        self.wait_click_ocr(
                            match=re.compile(r"^\s*确\s*认\s*$"),
                            box=self.box.bottom,
                            time_out=3,
                            raise_if_not_found=False,
                            after_sleep=1,
                        )
                        if self.is_free_layer(time_out=3):
                            break
                    if not self.is_free_layer(time_out=4):
                        self.screenshot("cooking_failed_result_blocked")
                    return "confirm"
                if skip_end_match == ["饮品加成"]:
                    if self._confirm_drink_result() is False:
                        self.log_error("饮品加成确认失败：结果页未关闭")
                        return "confirm"
                    return True
                if not self._confirm_meal_result():
                    self.log_error("用餐效果确认失败：未返回活动层")
                    return "confirm"
                return True
            else:
                # 限时等原入口重新可识别后才重试 Alt 点击；未知页不盲点。
                if entry_attempt < times and self.wait_ocr(match=entry_match, time_out=3):
                    continue
                else:
                    self.ocr(log=True, screenshot=True)
                    self.screenshot("food_main_button_missing")
                    self.back(after_sleep=2)
                    return "button"
        return "button"

    def go_drink(self, after_sleep=None):
        down_times = parse_time_option(self.config.get("喝水"))
        self.press_keys_sequence(["a", "w", "d"], down_times, sleep_between=0.5)
        if after_sleep and after_sleep > 0:
            self.sleep(after_sleep)

    def go_eat(self, after_sleep=None):
        down_time = float(self.config.get("吃饭"))
        self.press_keys_sequence(["s", "d"], [down_time, 0], sleep_between=1)
        if after_sleep and after_sleep > 0:
            self.sleep(after_sleep)

    def activity(self):
        activity_wuzi_names = [name.strip() for name in str(self.config.get("当前物资关卡名称")).split("-")]
        self.info_set("current_task", "activity")
        if to_activity_page := self.wait_click_ocr(
            match=["限时开启"], box=self.box.top_right, after_sleep=2, raise_if_not_found=False, time_out=4
        ):
            if activities := self.wait_ocr(match=["开启中"], box=self.box.bottom_left, time_out=4):
                activity_count = 0
                for activity in activities:
                    self.ensure_main()
                    self.click(to_activity_page, after_sleep=2)
                    self.click(activity)
                    if activity_count >= len(activity_wuzi_names):
                        activity_count -= 1
                    name_re = activity_wuzi_names[activity_count]
                    activity_count += 1
                    chapter_re = re.compile(rf"{re.escape(name_re)}[·・：]{chapter_suffix_re}")
                    to_clicks = self.wait_ocr_until_count(
                        match=[chapter_re], box=None, min_count=2, timeout=5, settle_time=2, log=True
                    )
                    if to_clicks:
                        up = None
                        middle = None
                        down = None
                        for click in to_clicks:
                            if up_chapter_re.search(click.name):
                                up = click
                            elif middle_chapter_re.search(click.name):
                                middle = click
                            elif down_chapter_re.search(click.name):
                                down = click

                        chapter_boxes = [box for box in (up, middle, down) if box]
                        wuzi_boxes = self.wait_ocr(
                            match=re.compile("物资"), box=None, time_out=4, settle_time=2, log=True
                        )
                        click_boxes = (
                            self._filter_boxes_near_candidates(chapter_boxes, wuzi_boxes) if wuzi_boxes else []
                        )

                        if not click_boxes:
                            click_boxes = chapter_boxes

                        click_boxes = sorted(click_boxes, key=self._chapter_click_order)

                        for chapter in click_boxes:
                            self.click(chapter, after_sleep=0.2)
                    elif to_clicks := self.wait_ocr(
                        match=["活动战役", re.compile("物资")],
                        box=self.box.bottom,
                        raise_if_not_found=False,
                        time_out=4,
                        settle_time=2,
                        log=True,
                    ):
                        self.click(to_clicks, after_sleep=2)
                    if to_clicks:
                        self.sleep(2)
                        if wu_zi := self.ocr(match=re.compile("物资"), box=self.box.bottom_right):
                            self.click(wu_zi, after_sleep=0.5)
                        battles = self.wait_ocr(match=map_re, time_out=4)
                        if battles:
                            self.click(battles[-1])
                            self.fast_combat(set_cost=1, battle_max=6, activity=True)
            else:
                self.log_info("找不到开启的活动")
        self.ensure_main()

    def find_activities(self):
        return self.wait_ocr(match=[activity_time_re], box=self.box.bottom_left, raise_if_not_found=False, time_out=4)

    def find_latest_activity(self):
        boxs = self.find_activities()

        def parse_time(name):
            match = activity_time_re.match(name)
            if match:
                days = int(match.group(1))
                hours = int(match.group(2))
                return days * 24 + hours
            return 0

        if not boxs:
            return None
        longest = max(boxs, key=lambda b: parse_time(b.name))
        return longest
