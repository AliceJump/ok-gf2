"""日常任务的各类奖励领取：邮件、委托、巡录、探索、闪耀星愿、社区每日。"""

import re


class DailyRewardMixin:
    def community_daily(self):
        user = self.config.get("用户名")
        pwd = self.config.get("密码")
        self.info_set("current_task", "community_daily")
        return self.run_community_flow(user, pwd)

    def mail(self):
        self.info_set("current_task", "mail")
        if self.is_adb():
            self.click(0.07, 0.63)
        else:
            self.click(0.06, 0.7)
        self.wait_click_ocr(
            match=["领取全部"], box=self.box.bottom_left, time_out=4, after_sleep=2, raise_if_not_found=False
        )
        self.ensure_main()

    def claim_quest(self):
        self.info_set("current_task", "claim_quest")
        if result := self.wait_ocr(match=re.compile("委托"), box=self.box._claim, raise_if_not_found=True):
            self.click_box_by_match_position(result, "委托", after_sleep=2)
            self.wait_click_ocr(
                match=[re.compile("领取")],
                box=self.box_of_screen(1423 / 1920, 939 / 1080, 1, 1),
                time_out=6,
                log=True,
                raise_if_not_found=False,
                after_sleep=2,
            )
            results = self.wait_ocr(match=["领取全部", "已全部领取"], box=self.box.left, time_out=15, log=True)
            # if results and results[0].name == '一键领取':
            if results:
                if results[0].name == "领取全部":
                    self.click(results[0])
                    self.wait_pop_up(time_out=4, count=1)
                elif results[0].name == "已全部领取":
                    pass
                else:
                    self.log_error("未知的领取状态")
            else:
                self.log_error("委托未领取")
        self.ensure_main()

    def xunlu(self):
        """检查每日行动与巡录奖励并保留无法确认的现场。"""
        self.info_set("current_task", "xunlu")
        self.info_set("每日行动", "未检查")
        self.info_set("巡录奖励", "未检查")
        box = self.wait_ocr(match=[re.compile(r"^巡录$")], box=self.box._xunlun, time_out=3, raise_if_not_found=False)
        if not box:
            self.log_info("未找到「巡录」入口，跳过")
            self.ensure_main()
            return False
        self.click_box_by_match_position(box, "巡录", after_sleep=2)
        # 预览页入口是可选的；通行证奖励页并不是每日行动页。
        if self.wait_click_ocr(
            match=[re.compile(r"^开启远航巡录$")],
            box=self.box.bottom_left,
            time_out=3,
            raise_if_not_found=False,
            after_sleep=2,
        ):
            self.log_info("已通过「开启远航巡录」进入大月卡主页")
        # 必须切换到沿途行动；两个页面都有“一键领取”，不能仅凭按钮判断。
        if not self.wait_click_ocr(
            match=[re.compile(r"^沿途行动$")], box=self.box.top, time_out=4, raise_if_not_found=False, after_sleep=1
        ):
            self.log_info("未找到「沿途行动」页签，巡录每日奖励未完成")
            self.ensure_main()
            return False
        if not self.wait_ocr(
            match=[re.compile(r"^每日行动$")], box=self.box.left, time_out=4, raise_if_not_found=False
        ):
            self.log_info("未确认进入每日行动页面，跳过领取")
            self.ensure_main()
            return False
        # 单项“领取”也在右下半屏，只匹配一键领取，避免仅领取一项就离开。
        # 分别确认行动里程和巡录道具，不能用行动按钮是否存在决定整项成败。
        action_box = self.box_of_screen(0.50, 0.50, 1, 1)
        # 兼容 OCR 漏掉首字“一”，仍排除单项“领取”；点击后复查共用此规则。
        claim_match = re.compile(r"^(?:一\s*)?键\s*领\s*取$")
        clicked = self.wait_click_ocr(
            match=[claim_match], box=action_box, time_out=4, raise_if_not_found=False, after_sleep=1
        )
        if clicked:
            # 行动里程直接入账：确认仍在行动页，且原先可见的领取按钮消失。
            for attempt in range(3):
                if not self.wait_ocr(
                    match=[re.compile(r"^每日行动$")], box=self.box.left, time_out=3, raise_if_not_found=False
                ):
                    action_result = "待核查"
                    break
                if not self.wait_ocr(match=[claim_match], box=action_box, time_out=2, raise_if_not_found=False):
                    # OCR 漏读也会表现为按钮消失；仍需预期页面的明确已领完证据。
                    action_result = True if self._xunlu_no_reward_status("action") == "当前无可领取项" else "待核查"
                    break
                if attempt == 2:
                    self.log_error("每日行动三次点击领取后按钮仍在，未确认领取完成")
                    action_result = False
                    break
                self.log_info(f"每日行动领取按钮仍在，重试 {attempt + 1}/2")
                if not self.wait_click_ocr(
                    match=[claim_match], box=action_box, time_out=2, raise_if_not_found=False, after_sleep=1
                ):
                    action_result = "待核查"
                    break
        else:
            action_result = self._xunlu_no_reward_status("action")
        self._record_xunlu_result("每日行动", action_result)
        # 先收集行动里程，再回到远航巡录页领取等级/盈余奖励。
        if not self._switch_xunlu_rewards_page():
            self.log_error("未能切换到远航巡录，奖励领取未完成")
            self._record_xunlu_result("巡录奖励", False)
            self.ensure_main()
            return False
        if self.wait_click_ocr(
            match=[claim_match],
            box=self.box_of_screen(0.50, 0.80, 1, 1),
            time_out=4,
            raise_if_not_found=False,
            after_sleep=1,
        ):
            reward_result = self._claim_xunlu_rewards()
        else:
            # 必须仍在巡录页；不能把错误页面上的按钮缺失当作已领取。
            if not self.wait_ocr(
                match=[re.compile(r"^大奖预览$|^通行证$")],
                box=self.box_of_screen(0, 0, 1, 1),
                time_out=3,
                raise_if_not_found=False,
            ):
                self.log_error("未确认巡录奖励页面，无法检查领取状态")
                reward_result = False
            else:
                reward_result = self._xunlu_no_reward_status("reward")
        self._record_xunlu_result("巡录奖励", reward_result)
        self.ensure_main()
        if action_result is False or reward_result is False:
            return False
        if action_result == "待核查" or reward_result == "待核查":
            return "待核查"
        return True

    def _xunlu_no_reward_status(self, expected_page):
        """两轮核验预期页面后，仅凭明确的无奖励提示确认状态。"""
        if expected_page not in {"action", "reward"}:
            raise ValueError(f"未知的巡录页面类型：{expected_page}")
        # 按钮缺失可能是 OCR 漏检；整屏的任意数字比值也不能证明奖励已领完。
        # 两次 OCR 都必须确认同一个预期页面，避免把另一页的无按钮状态误判为当前页已领取。
        page_markers = {
            "action": {"每日行动", "沿途行动"},
            "reward": {"通行证", "大奖预览"},
        }[expected_page]
        no_reward = re.compile(r"^\s*(?:已全部领取|全部已领取|暂无可领取奖励|无可领取奖励)\s*$")
        saw_explicit_no_reward = False
        for attempt in range(2):
            boxes = self.ocr(box=self.box_of_screen(0, 0, 1, 1), log=True)
            labels = [re.sub(r"\s+", "", box.name) for box in boxes]
            if any(re.fullmatch(r"(?:一)?键领取|领取|领取全部", label) for label in labels):
                return "待核查"
            # 奖励覆盖层优先于背景的已领完提示，未关闭弹窗时保留待核查现场。
            if any(
                not no_reward.fullmatch(label) and re.search(r"获得道具|领取奖励|补给包", label) for label in labels
            ):
                return "待核查"
            if not page_markers.issubset(labels):
                return "待核查"
            saw_explicit_no_reward |= any(no_reward.fullmatch(label) for label in labels)
            if attempt == 0:
                self.sleep(0.8)
        if saw_explicit_no_reward:
            return "当前无可领取项"
        return "待核查"

    def _record_xunlu_result(self, name, result):
        """记录领取证据或待核查结果，必要时保存现场截图。"""
        status = (
            "当前无可领取项"
            if result == "当前无可领取项"
            else "领取已确认／已无可领取奖励"
            if result is True
            else "执行失败"
            if result is False
            else "待核查：缺少领取结果证据"
        )
        self.info_set(name, status)
        self.log_info(f"{name}：{status}")
        if result == "待核查":
            self.screenshot(f"Xunlu_Uncertain_{name}")

    def _switch_xunlu_rewards_page(self):
        for attempt in range(3):
            self.log_info(f"切换远航巡录奖励页（第 {attempt + 1}/3 次）")
            self.wait_click_ocr(
                match=[re.compile(r"^远\s*航\s*巡\s*录$")],
                box=self.box_of_screen(0.25, 0, 0.65, 0.12),
                time_out=4,
                raise_if_not_found=False,
                after_sleep=1,
            )
            # 页签和一键领取在两个页面都存在，必须检查奖励页独有内容。
            if self.wait_ocr(
                match=[re.compile(r"^大\s*奖\s*预\s*览$|^通\s*行\s*证$")],
                box=self.box_of_screen(0, 0, 1, 1),
                time_out=4,
                raise_if_not_found=False,
            ):
                if not self.wait_ocr(
                    match=[re.compile(r"^每\s*日\s*行\s*动$")], box=self.box.left, time_out=1, raise_if_not_found=False
                ):
                    self.log_info("已确认进入远航巡录奖励页")
                    return True
            self.log_info("尚未确认进入巡录奖励页" + ("，重新点击页签" if attempt < 2 else "，停止重试"))
        return False

    def _claim_xunlu_rewards(self):
        # 自选补给包可能直接出现，也可能跟在普通奖励确认之后。
        # 两种补给包共用已有奖励选择，逐页选择后仍需确认获得道具。
        pack_title = re.compile(r"^\s*(?:拂\s*晓\s*之\s*光|破\s*晓\s*天\s*光)\s*补\s*给\s*包\s*$")
        reward_title = re.compile(r"^领取奖励$")
        # 「获得道具」是奖励到账的正面证据，缺少它不能判定领取成功。
        obtained_title = re.compile(r"^获得道具$")
        obtained = False
        for _ in range(8):
            titles = self.wait_ocr(
                match=[pack_title, reward_title, obtained_title],
                box=self.box_of_screen(0, 0, 1, 1),
                time_out=4,
                raise_if_not_found=False,
                log=True,
            )
            if not titles:
                if obtained:
                    return True
                self.log_info("未看到获得道具，巡录领取结果待核查")
                return "待核查"
            if any(obtained_title.search(title.name) for title in titles):
                obtained = True
                self.log_info("巡录已显示获得道具，确认奖励到账")
                self.click(0.5, 0.95, after_sleep=1)
                continue
            if any(pack_title.search(title.name) for title in titles):
                reward = self.config.get("拂晓之光补给包奖励", "数据链路")
                if not reward:
                    self.log_error("未配置拂晓之光补给包奖励，请手动选择")
                    return False
                reward_match = re.compile(r"^\s*" + r"\s*".join(re.escape(c) for c in reward) + r"\s*$")
                self.log_info(f"补给包本页选择奖励：{reward}")
                if not self.wait_click_ocr(
                    match=[reward_match],
                    box=self.box_of_screen(0.20, 0.32, 0.85, 0.56),
                    time_out=4,
                    raise_if_not_found=False,
                    after_sleep=0.5,
                ):
                    self.log_error(f"补给包未找到配置奖励「{reward}」，请手动选择")
                    return False
                # 点击“下一个”后重新识别弹窗并选择配置奖励，最后一页才开启。
                button = re.compile(r"^\s*(?:下\s*一\s*个|开\s*启)\s*$")
                button_box = self.box_of_screen(0.50, 0.67, 0.75, 0.86)
            else:
                button = re.compile(r"^确认$")
                button_box = self.box.bottom_right
            if not self.wait_click_ocr(
                match=[button], box=button_box, time_out=4, raise_if_not_found=False, after_sleep=1, log=True
            ):
                self.log_error("未找到巡录奖励弹窗操作按钮，领取未完成")
                return False
        self.log_error("巡录奖励弹窗连续出现或未关闭，请手动检查")
        return False

    def explore_claim(self):
        """领取后继续派遣；只有奖励状态和派遣结果都有明确证据才报告完成。"""
        self.info_set("current_task", "explore_claim")
        if not self.wait_click_ocr(
            match="限时开启", box=self.box.top_right, after_sleep=2, time_out=2, raise_if_not_found=False, log=True
        ):
            self.log_warning("未确认限时活动入口，探索领取待核查")
            self.screenshot("explore_entry_unconfirmed")
            self.ensure_main()
            return "待核查"
        if not self.wait_click_ocr(
            match=re.compile("边界推进"),
            box=self.box.top_right,
            after_sleep=6,
            time_out=2,
            raise_if_not_found=False,
            log=True,
        ):
            if self.wait_ocr(
                match=re.compile("危区探遗"), box=self.box.top_right, time_out=1, raise_if_not_found=False
            ):
                self.log_info("已确认国服活动入口调整为危区探遗，跳过探索领取")
                self.ensure_main()
                return "已跳过"
            self.log_warning("未找到边界推进入口，也未确认国服替代入口，探索领取待核查")
            self.screenshot("explore_entry_unconfirmed")
            self.ensure_main()
            return "待核查"
        if not self.wait_click_ocr(
            match=re.compile("采集"),
            box=self.box.bottom_right,
            after_sleep=2,
            time_out=2,
            raise_if_not_found=True,
            log=True,
        ):
            return
        claim_confirmed = bool(
            self.wait_ocr(
                match=re.compile(r"^\s*当前难度奖励已全部领取\s*$"),
                box=self.box.bottom_right,
                time_out=2,
                raise_if_not_found=False,
            )
        )
        if claim_confirmed:
            self.log_info("当前难度奖励已全部领取，继续核查派遣")
        else:
            if not self.wait_click_ocr(
                # 一键领取的首字横线可能漏识别；仍整段匹配，避免点击已领取说明。
                match=re.compile(r"^\s*(?:一?\s*键\s*)?领取\s*$"),
                box=self.box.bottom_right,
                time_out=2,
                raise_if_not_found=False,
                after_sleep=2,
                log=True,
            ):
                self.log_warning("未确认探索领取按钮或已领取状态，探索领取待核查")
                self.screenshot("explore_claim_unconfirmed")
                self.ensure_main()
                return "待核查"
            # wait_pop_up 不返回结果；点击框也不是到账证据，须先读取奖励提示。
            if self.wait_ocr(
                match=re.compile(r"^\s*获得道具\s*$"),
                box=self.box.top,
                time_out=3,
                raise_if_not_found=False,
            ):
                claim_confirmed = True
                self.back(after_sleep=1)
            else:
                claim_confirmed = bool(
                    self.wait_ocr(
                        match=re.compile(r"^\s*(?:当前难度奖励已全部领取|暂无可领取奖励|无可领取奖励)\s*$"),
                        box=self.box.bottom_right,
                        time_out=2,
                        raise_if_not_found=False,
                    )
                )
            # 空槽时领取按钮可能置灰，缺少奖励弹窗仍应继续尝试派遣。
        if not self.wait_click_ocr(
            match=re.compile("派遣"),
            box=self.box.bottom_right,
            after_sleep=0,
            time_out=2,
            raise_if_not_found=False,
            log=True,
        ):
            self.log_warning("未确认探索派遣入口，探索领取待核查")
            self.screenshot("explore_dispatch_unconfirmed")
            self.ensure_main()
            return "待核查"
        dispatch_confirmed = bool(
            self.wait_ocr(
                match=re.compile(r"^\s*派遣成功\s*$"),
                box=self.box.center,
                time_out=4,
                settle_time=0,
                raise_if_not_found=False,
            )
        )
        if not dispatch_confirmed:
            self.log_warning("未确认探索派遣结果，探索领取待核查")
            self.screenshot("explore_dispatch_result_unconfirmed")
        elif not claim_confirmed:
            self.log_warning("派遣已确认，但未确认探索领取结果或无奖励状态，探索领取待核查")
            self.screenshot("explore_claim_result_unconfirmed")
        if not dispatch_confirmed or not claim_confirmed:
            self.ensure_main()
            return "待核查"
        return True

    def star_wish(self):
        self.info_set("current_task", "star_wish")
        if not self.wait_click_ocr(
            match=[re.compile("闪耀星愿")],
            box=self.box_of_screen(0.036, 0.185, 0.229, 0.819),
            time_out=3,
            settle_time=0.5,
        ):
            self.ensure_main()
            return

        if not self.wait_click_ocr(
            match=["开始作战"], box=self.box.bottom_right, time_out=3, settle_time=0.5, after_sleep=0.5
        ):
            if self.wait_click_ocr(
                match=re.compile("一{0,1}键领取"),
                box=self.box.bottom_right,
                time_out=3,
                settle_time=0.5,
                after_sleep=0.5,
            ):
                self.wait_pop_up(count=1)
                self.ensure_main()
                return
            self.log_info("闪耀星愿未找到开始作战和一键领取，尝试跳过对话框后重试", notify=True)
            result = self.skip_dialogs(
                end_match=["开始作战"],
                end_box=self.box.bottom_right,
                time_out=30,
                has_dialog=True,
                raise_if_not_found=False,
            )
            if not result:
                self.ensure_main()
                return
            self.click_box(result, after_sleep=1)
        if self.wait_click_ocr(match=["取消"], time_out=1, after_sleep=0.5):
            self.ensure_main()
            return
        self.auto_battle(need_click_auto=True)
        self.wait_click_ocr(match=["自律"], box=self.box.bottom_right, after_sleep=0.5, settle_time=0.5)
        self.fast_combat(click_all=True, set_cost=1)
        self.ensure_main()
