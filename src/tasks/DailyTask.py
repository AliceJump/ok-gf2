import re
from src.tasks.FixedText import fixed_pattern, fixed_text_matches, normalize_text
import time
from ok import Logger, Box
from src.tasks.BaseGfTask import BaseGfTask, pop_ups, stamina_re, map_re
from src.tasks.CommunityClient import CommunityMixin
from src.tasks.CultivationMixin import CultivationMixin
from src.tasks.FoodStatusMixin import FoodStatusMixin
from src.tasks.ActivityRewardMixin import ActivityRewardMixin
from src.tasks.ActivitySupplyMixin import ActivitySupplyMixin
from src.tasks.RewardMixin import RewardMixin
from src.tasks.ShopRewardMixin import ShopRewardMixin
from src.tasks.PassRewardMixin import PassRewardMixin
from src.tasks.NativeLoopMixin import NativeLoopMixin
from src.tasks.ActivityAreaMixin import ActivityAreaMixin
from src.image.hsv_config import HSVRange as hR

logger = Logger.get_logger(__name__)

activity_time_re = re.compile(r'^(\d+)\s*(?:天|days?)\s*(\d+)\s*(?:小时|hours?)', re.I)


class DailyTask(NativeLoopMixin, ActivityAreaMixin, CommunityMixin, CultivationMixin, FoodStatusMixin, ActivityRewardMixin, ActivitySupplyMixin, RewardMixin, ShopRewardMixin, PassRewardMixin, BaseGfTask):
    # The native queue owns these even when the user deliberately deselects
    # one inside the game. Never spend resources by silently filling it in.
    auto_loop_manual_steps = frozenset(('自动刷体力', '竞技场', '班组', '助战奖励', '动态祝福', '领任务'))
    auto_loop_manual_status = '由游戏内自主循环处理（沿用游戏队列）'
    auto_loop_basic_steps = ('活动层', '自主循环', '活动自律', '大月卡')
    auto_loop_other_status = '自主循环基础流程未包含（保留原选项）'

    def wait_ocr_until_count(self, match, box=None, min_count=2, timeout=5, interval=0.5, **kwargs):
        """
        固定时间内循环OCR，检测到对象数>=min_count立即返回，否则超时。
        """
        start_time = time.time()
        while True:
            results = self.wait_ocr(match=match, box=box, raise_if_not_found=False, time_out=interval, **kwargs)
            if results and len(results) >= min_count:
                return results
            if time.time() - start_time >= timeout:
                return results  # 可能为None或不足min_count

    def __init__(self, *args, **kwargs):
        """
            该模块总启动配置
        """
        super().__init__(*args, **kwargs)
        self.name = "一键日常"
        self.description = "自主循环模式按活动层、游戏循环、活动物资、巡录的顺序运行"
        self.support_schedule_task = True
        self._init_default_config()
        self._init_stamina_options()
        self._init_default_config_group()
        self.add_exit_after_config()

    def _init_default_config(self):
        """

            输入框和选择框配置

        """
        self.config_description.update({
            '已确认启用游戏内全局自动功能': (
                '运行前必须先在游戏内开启全局自动战斗\n'
                '（设置 → 其他 → 自动战斗设置），开启后勾选本项'
            ),
            '当前物资关卡名称': (
                '默认自动识别主页当前主活动；进入当前画面中最高已三星的物资关\n'
                '若明确填写活动名称，必须与进入后的活动标题一致'
            ),
            '用户名': '使用账户密码方式登录网页社区时(不是直接的手机号或邮箱)\n account 请求负载中的 account_name 的值',
            '密码': '使用账户密码方式登录网页社区时(不是直接的密码)\n account 请求负载中的 passwd 的值',
            '喝水': (
                '活动层喝水动作的按键时长，格式：a键时长-w键时长-d键时长\n'
                '例：1.087-1.4-0.5'
            ),
            '吃饭': (
                '活动层吃饭动作的按键时长，格式：时长（秒）\n'
                '例：1.0'
            ),
            '社区每日': '自动完成社区每日任务（需填写用户名和密码）',
            '邮件': '自动领取邮件中的所有奖励',
            '助战奖励': '领取个人信息页的助战人形奖励',
            '动态祝福': '给好友/班组动态一键祝福',
            '情报/战前补给': '自动领取活动页面中的情报补给奖励',
            '战前补给': '自动领取活动页面中的战前补给奖励',
            '闪耀星愿': '自动完成活动页面中的闪耀星愿关卡',
            '活动自律': (
                '进入主页当前主活动，选择当前画面中最高已三星的物资关\n'
                '按 ALL 使用现有活动票，不额外购买票券'
            ),
            '活动层': '依次完成喝水、吃饭、栽培浇水及种植奖励、逸趣奖励领取',
            '自主循环': (
                '开启后使用四段基础流程：活动层 → 自主循环 → 最新活动物资 → 巡录\n'
                '仍遵循活动层、活动自律和大月卡各自的开关；其他支线保留选项但不执行\n'
                '游戏内循环沿用已保存的队列\n'
                '调度、体力、竞技场、班组、助战、祝福和日常任务奖励由游戏队列处理\n'
                '不会补做游戏队列中未勾选的项目；关闭自主循环后按原项目开关运行'
            ),
            '购买免费礼包': '自动购买商城中的免费礼包',
            '商店心愿单购买': (
                '自动在各商店（家具/班组/调度/讯段/心智/人形堆栈）中\n'
                '一键购买心愿单商品'
            ),
            "尘烟": '需开启班组项',
            '领任务': '自动领取委托中的每日任务奖励',
            '大月卡': '自动领取巡录（大月卡）的每日沿途行动奖励',
            '探索领取': '自动领取边界推进探索区域的采集与派遣奖励'
        })
        for key in (*self.auto_loop_manual_steps, '体力本', '刷钱本', '尘烟'):
            description = self.config_description.get(key)
            self.config_description[key] = ((description + '\n') if description else '') + (
                '开启自主循环后：' + self.auto_loop_manual_status)
        for key in ('社区每日', '邮件', '情报和战前补给', '购买免费礼包', '探索领取', '闪耀星愿'):
            description = self.config_description.get(key)
            self.config_description[key] = ((description + '\n') if description else '') + (
                '开启自主循环后：' + self.auto_loop_other_status)
        self.default_config.update({
            '已确认启用游戏内全局自动功能': False,
            '当前物资关卡名称': '自动识别主页主活动',
            '体力本': "军备解析",
            '用户名': "",
            '密码': "",
            '喝水': '1.087-1.4-0.5',
            '吃饭': '1.0',
            '活动层': True,
            '自主循环': False,
            '活动自律': True,
            '大月卡': True,
            "社区每日": False,
            '邮件': True,
            '助战奖励': False,
            '动态祝福': False,
            '情报和战前补给': True,
            '闪耀星愿': False,
            '购买免费礼包': True,
            '商店心愿单购买': True,
            '自动刷体力': True,
            '刷钱本': False,
            '竞技场': True,
            '班组': True,
            '尘烟': True,
            '领任务': True,
            '探索领取': True
        })

    def _init_stamina_options(self):
        """

            下拉框配置

        """
        self.stamina_options = ['军备解析', '深度搜索', '决策构象', '定向']
        self.config_type["体力本"] = {'type': "drop_down", 'options': self.stamina_options}

    def _init_default_config_group(self):
        """
            配置组，开启自主循环后会跳过的项目

        """
        self.default_config_group.update({
            "社区每日": ["用户名", "密码"],
            "活动自律": ["当前物资关卡名称"],
            "活动层": ["喝水", "吃饭"],
            "购买免费礼包": ["商店心愿单购买"],
            "自动刷体力": ["体力本", "刷钱本"],
            "班组": ["尘烟"],
        })
        for group, keys in self.default_config_group.items():
            self.config_type.update({group: {'sub_configs': {True: keys}}})

    def daily_steps(self):
        """Complete catalog; native mode runs only its four basic steps."""
        return [
            ("社区每日", self.community_daily),
            ('邮件', self.mail),
            ('情报和战前补给', self.activities),
            ('活动层', self.free_time_layer),
            ('自主循环', self.auto_loop),
            ('购买免费礼包', self.shopping),
            ('活动自律', self.activity),
            ('自动刷体力', self.battle),
            ('竞技场', self.arena),
            ('班组', self.guild),
            ('探索领取', self.explore_claim),
            ('闪耀星愿', self.star_wish),
            ('助战奖励', self.collect_support_rewards),
            ('动态祝福', self.collect_friend_blessings),
            ('领任务', self.claim_quest),
            ('大月卡', self.xunlu),
        ]

    def run(self):
        if self.requires_auto_battle() and not self.config.get('已确认启用游戏内全局自动功能'):
            self.confirm_auto_battle_up()
        failed_tasks = []
        unverified_tasks = []
        selected = 0
        auto_skipped = 0
        login_pending = True
        native_mode = bool(self.config.get('自主循环'))
        for key, func in self.daily_steps():
            if native_mode and key in self.auto_loop_manual_steps:
                self.info_set(key, self.auto_loop_manual_status)
                auto_skipped += 1
                continue
            if native_mode and key not in self.auto_loop_basic_steps:
                self.info_set(key, self.auto_loop_other_status)
                auto_skipped += 1
                continue
            if not self.config.get(key):
                self.info_set(key, '按配置跳过')
                continue
            selected += 1
            self.info_set(key, '进行中')
            if key != '社区每日':
                self.ensure_main(recheck_time=2, login_probe=login_pending)
                login_pending = False
            result = func()  # Exceptions and cancellation must propagate.
            if result is False:
                self.info_set(key, '未完成')
                failed_tasks.append(key)
            elif result is True:
                self.info_set(key, '已确认完成')
            else:
                # Legacy methods often return None on both success and failure.
                # Keep these visible until each gains an observed postcondition.
                self.info_set(key, '已执行，完成状态未确认')
                unverified_tasks.append(key)

        if failed_tasks or unverified_tasks:
            parts = []
            if failed_tasks:
                parts.append('未完成：' + '、'.join(failed_tasks))
            if unverified_tasks:
                parts.append('完成状态未确认：' + '、'.join(unverified_tasks))
            raise RuntimeError('一键日常尚未验收完成；' + '；'.join(parts))
        else:
            message = ('所选日常已完成' if selected else
                       '所选项目均已按配置跳过' if auto_skipped else '未选择日常项目')
            self.log_info(message, notify=True)

    def explore_claim(self):
        self.info_set('current_task', 'explore_claim')
        if not self.wait_click_ocr(match='限时开启', box=self.box.top_right, after_sleep=2, time_out=2,
                                   raise_if_not_found=True, log=True):
            return
        if not self.wait_click_ocr(match=re.compile('边界推进'), box=self.box.top_right, after_sleep=6, time_out=2,
                                   raise_if_not_found=True, log=True):
            return
        if not self.wait_click_ocr(match=re.compile('采集'), box=self.box.bottom_right, after_sleep=2, time_out=2,
                                   raise_if_not_found=True, log=True):
            return
        if not self.wait_click_ocr(match=re.compile('领取'), box=self.box.bottom_right, time_out=2,
                                   raise_if_not_found=True, after_sleep=2, log=True):
            return
        self.wait_pop_up(count=1)
        if not self.wait_click_ocr(match=re.compile('派遣'), box=self.box.bottom_right, after_sleep=2, time_out=2,
                                   raise_if_not_found=False, log=True):
            return

    def community_daily(self):
        user = self.config.get('用户名')
        pwd = self.config.get('密码')
        self.info_set('current_task', 'community_daily')
        return self.run_community_flow(user, pwd)

    def requires_auto_battle(self):
        if self.config.get('自主循环'):
            return True
        return any(self.config.get(key) for key in ('活动自律', '班组', '闪耀星愿', '自动刷体力', '竞技场'))

    def confirm_auto_battle_up(self):
        """
        确认启用游戏内的全局自动战斗
        如果未启用，抛出异常提醒用户
        """
        raise Exception(
            "请先确认启用游戏内的全局自动战斗(设置->其他->自动战斗设置),"
            "然后勾选本软件内一键日常内的确认项"
        )


    def activities(self):
        self.info_set('current_task', 'activity_stamina')
        self.wait_click_ocr(match=['活动'], box=self.box._activities, after_sleep=0.5, raise_if_not_found=True)
        reward_activities = ['情报补给', '战前补给']
        for reward_activity in reward_activities:
            if self.wait_click_ocr(match=reward_activity, box=self.box.left, time_out=3, raise_if_not_found=False):
                deadline = time.monotonic() + 90
                for _ in range(12):
                    if time.monotonic() >= deadline:
                        return self._daily_step_failed('情报和战前补给', '领取超时')
                    self.next_frame()
                    if not self.wait_click_ocr(match=fixed_pattern('领取'), box=self.box.right,
                                               time_out=3, raise_if_not_found=False, after_sleep=0.2):
                        break
                    self.wait_pop_up(time_out=6, count=1)
                else:
                    return self._daily_step_failed('情报和战前补给', '领取达到次数上限，页面可能没有推进')
        self.ensure_main()
        # An absent claim button alone does not prove the supply is complete.

    def _daily_step_failed(self, label, reason):
        self.info_set(label, '未完成：' + reason)
        self.log_error(f'{label}：{reason}')
        self.screenshot('daily_' + label + '_failed')
        return False

    def star_wish(self):
        self.info_set('current_task', 'star_wish')
        if not self.wait_click_ocr(match=[re.compile("闪耀星愿")], box=self.box_of_screen(0.036, 0.185, 0.229, 0.819), time_out=3, settle_time=0.5):
            self.ensure_main()
            return

        if not self.wait_click_ocr(match=['开始作战'], box=self.box.bottom_right, time_out=3, settle_time=0.5,
                                   after_sleep=0.5):
            if self.wait_click_ocr(match=re.compile("一{0,1}键领取"), box=self.box.bottom_right, time_out=3, settle_time=0.5,
                                   after_sleep=0.5):
                self.wait_pop_up(count=1)
                self.ensure_main()
                return
            self.log_info('闪耀星愿未找到开始作战和一键领取，尝试跳过对话框后重试', notify=True)
            result = self.skip_dialogs(end_match=['开始作战'], end_box=self.box.bottom_right, time_out=30,
                                       has_dialog=True, raise_if_not_found=False)
            if not result:
                self.ensure_main()
                return
            self.click_box(result, after_sleep=1)
        if self.wait_click_ocr(match=['取消'], time_out=1, after_sleep=0.5):
            self.ensure_main()
            return
        self.auto_battle(need_click_auto=True)
        self.wait_click_ocr(match=['自律'], box=self.box.bottom_right, after_sleep=0.5, settle_time=0.5)
        self.fast_combat(click_all=True, set_cost=1)
        self.ensure_main()

    def claim_quest(self):
        self.info_set('current_task', 'claim_quest')
        if result := self.wait_ocr(match=re.compile('委托'), box=self.box._claim, raise_if_not_found=True):
            self.click_box_by_match_position(result, "委托", after_sleep=2)
            self.wait_click_ocr(match=[re.compile('领取')], box=self.box_of_screen(1423/1920,939/1080,1,1), time_out=6,
                                log=True,raise_if_not_found=False, after_sleep=2)
            results = self.wait_ocr(match=['领取全部', '已全部领取'], box=self.box.left, time_out=15, log=True)
            # if results and results[0].name == '一键领取':
            if results:
                if fixed_text_matches(results[0].name, '领取全部'):
                    self.click(results[0])
                    self.wait_pop_up(time_out=4, count=1)
                elif fixed_text_matches(results[0].name, '已全部领取'):
                    pass
                else:
                    self.log_error("未知的领取状态")
            else:
                self.log_error("委托未领取")
        self.ensure_main()

    def mail(self):
        return self.collect_mail_rewards()

    def xunlu(self):
        return self.collect_pass_rewards()

    def _box_center_ratio(self, box):
        return (
            (box.x + box.width / 2) / self.width,
            (box.y + box.height / 2) / self.height,
        )

    def _filter_boxes_near_candidates(
            self, row_boxes, candidate_boxes, max_x_distance=0.15, max_y_distance=0.06
    ):
        filtered = []
        for row_box in row_boxes:
            row_x, row_y = self._box_center_ratio(row_box)
            for candidate in candidate_boxes:
                candidate_x, candidate_y = self._box_center_ratio(candidate)
                x_distance = abs(row_x - candidate_x)
                y_distance = abs(row_y - candidate_y)
                if x_distance <= max_x_distance and y_distance <= max_y_distance:
                    filtered.append(row_box)
                    break

        return filtered

    def _chapter_click_order(self, box):
        if re.search("下[篇筒]", box.name):
            return 0
        if re.search("中[篇筒]", box.name):
            return 1
        if re.search("上[篇筒]", box.name):
            return 2
        return 3

    def activity(self):
        return self.collect_current_activity_supplies()

    def find_activities(self):
        return self.wait_ocr(match=[activity_time_re], box=self.box.bottom_left,
                             raise_if_not_found=False, time_out=4)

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


    def shopping(self):
        deadline = time.monotonic() + 150
        if not self._shop_collect_selected_gifts(deadline=deadline):
            return False
        if self.config.get('商店心愿单购买') and not self.buy_others(deadline=deadline):
            return False
        self.ensure_main()
        self.info_set('购买免费礼包', '每日与每周免费礼包已确认完成')
        return True

    def buy_others(self, *, deadline=None):
        if not self.config.get('商店心愿单购买'):
            return True
        self.info_set('current_task', '心愿单购买')
        deadline = deadline if deadline is not None else time.monotonic() + 90
        if not self._shop_click(r'易物所', deadline):
            return self._daily_step_failed('商店心愿单购买', '未确认易物所入口')
        others_list = ['家具商店', '班组商店', '调度商店', '讯段交易', '心智统合', '人形堆栈']
        for other in others_list:
            if not self._shop_click(re.escape(other), deadline, (0, 0, 0.4, 1)):
                return self._daily_step_failed('商店心愿单购买', f'{other}：未确认入口')
            empty = False
            for boxes in self._shop_frames(deadline):
                # A title in the content pane, not one of the persistent sidebar
                # tabs, is required before considering this store's wishlist.
                if self._shop_find(boxes, re.escape(other), (0.25, 0, 1, 0.3)) is None:
                    continue
                if self._shop_find(boxes, r'(心愿单暂无商品|心愿单为空|暂无可购买的心愿单商品)',
                                   (0.25, 0.2, 1, 0.9)) is not None:
                    empty = True
                    break
                entry = self._shop_find(boxes, r'(心愿单购买|购买心愿单)', (0.5, 0.5, 1, 1))
                if entry is not None:
                    self.click(entry, after_sleep=0.5)
                    # Neither this checkout nor Maa's general bulk exchange
                    # pipeline has verified currency/list evidence. Preserve
                    # the existing selection; stop at the current confirmation
                    # for a screenshot, without guessing an icon or quantity.
                    for _ in self._shop_frames(deadline, limit=1):
                        pass
                    return self._daily_step_failed(
                        '商店心愿单购买', f'{other}：待核实当前心愿单清单、价格和币种，未确认购买')
            if not empty:
                return self._daily_step_failed('商店心愿单购买', f'{other}：未确认心愿单入口或明确空状态')
        self.info_set('商店心愿单购买', '六个商店均无待购买心愿单商品')
        return True

    def arena(self):
        if self.config.get('自主循环'):
            self.ensure_main()
            return
        self.info_set('current_task', 'arena')
        self.wait_click_ocr(match=re.compile('战役推进'), box=self.box.top_right, after_sleep=1,
                            raise_if_not_found=True)
        self.wait_ocr(match=re.compile('补给作战'), box=self.box.top_right, raise_if_not_found=True)
        self.sleep(1)
        self.click_relative(0.89, 0.05)  # 模拟战斗
        self.wait_click_ocr(match=['实兵演习'], box=self.box.bottom, after_sleep=0.5, raise_if_not_found=True)
        self.wait_pop_up(time_out=15, count=1)
        remaining_count = self.arena_remaining()
        if remaining_count > 1:
            self.wait_click_ocr_with_pop_up("进攻", box=self.box.bottom_right)
            self.sleep(2)
            self.challenge_arena_opponent()
            self.back()
            self.sleep(1)
        # if count > 0:
        #     self.click_relative(0.34 if self.is_adb() else 0.26, 0.89, after_sleep=0.5)
        #     if not self.wait_ocr(match=['演习补给'], box=self.box.top, time_out=4):
        #         self.wait_pop_up(time_out=4)
        if self.wait_click_ocr(match=['周期奖励'], box=self.box.left, after_sleep=1, raise_if_not_found=True):
            self.wait_click_ocr(match=[re.compile('键领取')], after_sleep=1, raise_if_not_found=False)
        self.ensure_main()

    def bingqi(self):
        if self.config.get('自主循环'):
            self.ensure_main()
            return
        self.info_set('current_task', 'bingqi')
        self.wait_click_ocr(match=re.compile('战役推进'), box=self.box.top_right, after_sleep=1,
                            raise_if_not_found=True)
        self.wait_ocr(match=re.compile('补给作战'), box=self.box.top_right, raise_if_not_found=True)
        self.sleep(1)
        self.click_relative(0.90, 0.05, after_sleep=0.95)  # 补给
        self.click_relative(0.98, 0.49, after_sleep=0.52)
        self.wait_ocr(match='防御阵容', box=self.box.right, time_out=30,
                      post_action=lambda: self.click_relative(0.5, 0.5, after_sleep=2))
        while self.find_top_right_count():
            self.info_incr('bingqi')
            self.wait_click_ocr(match=['匹配'], box=self.box.bottom, after_sleep=0.5, raise_if_not_found=True)
            self.auto_battle(end_match='匹配')
            self.sleep(2)
        self.ensure_main()

    def guild(self):
        self.info_set('current_task', 'guild')

        def read(pattern, box=None, timeout=8):
            self.next_frame()
            return self.wait_ocr(match=re.compile(pattern), box=box, time_out=timeout,
                                 raise_if_not_found=False) or []

        def click_one(pattern, box=None):
            boxes = read(pattern, box)
            if len(boxes) != 1:
                return False
            self.click(boxes[0], after_sleep=0.6)
            return True

        def named(boxes, pattern):
            return [box for box in boxes if re.search(pattern, normalize_text(box.name))]

        if not click_one(r'班组', self.box._group):
            return self._daily_step_failed('班组', '未确认班组入口')
        entry = read(r'(要务|未加入班组|尚未加入班组|申请加入|一键申请|创建班组)')
        if named(entry, r'(未加入班组|尚未加入班组|申请加入|一键申请|创建班组)'):
            return self._daily_step_failed('班组', '尚未加入班组')
        errands = named(entry, r'要务')
        if len(errands) != 1:
            return self._daily_step_failed('班组', '未确认每日要务入口')
        self.click(errands[0], after_sleep=0.6)
        state = read(r'(开始作战|每日要务已完成)', self.box.bottom_right)
        if named(state, r'每日要务已完成'):
            self.log_info('每日要务已完成')
        else:
            start = named(state, r'开始作战')
            if len(start) != 1:
                return self._daily_step_failed('班组', '未确认每日要务状态')
            self.click(start[0], after_sleep=0.6)
            if self.auto_battle(end_match='每日要务已完成', end_box=self.box.bottom_right) is not True:
                return self._daily_step_failed('班组', '每日要务战斗未完成')
            if not read(r'每日要务已完成', self.box.bottom_right, timeout=15):
                return self._daily_step_failed('班组', '战斗后未确认每日要务已完成')
        self.back(after_sleep=0.8)
        if not read(r'(要务|补给|尘烟前线|前线)', self.box.bottom_right):
            return self._daily_step_failed('班组', '每日要务后未回到班组页')
        if self.chenyan() is not True:
            return self._daily_step_failed('班组', '尘烟前线未完成')
        if not click_one(r'补给', self.box.bottom_right):
            return self._daily_step_failed('班组', '未确认班组补给入口')

        claimed = reward_closed = supplied = False
        # Maa's "领取全部 not found" branch does not prove completion. Read an
        # explicit empty state, or observe this claim's reward and return page.
        for _ in range(12):
            frame = self.next_frame()
            if frame is None:
                self.sleep(0.35)
                continue
            boxes = self.ocr(frame=frame) or []
            reward = named(boxes, r'(获得道具|获得奖励)')
            close = named(boxes, r'(点击空白处关闭|点击空白关闭|点击屏幕任意位置继续|点击任意位置继续)')
            if reward or close:
                if claimed and reward and len(close) == 1 and not reward_closed:
                    self.click(close[0], after_sleep=0.5)
                    reward_closed = True
                self.sleep(0.35)
                continue
            if not named(boxes, r'补给'):
                self.sleep(0.35)
                continue
            if named(boxes, r'(确认|确定|购买|取消)'):
                return self._daily_step_failed('班组', '补给页出现未识别确认弹窗')
            if claimed and reward_closed:
                supplied = True
                break
            empty = named(boxes, r'(今日补给已领取|补给已全部领取|暂无可领取补给|无可领取补给)')
            if not claimed and empty:
                supplied = True
                break
            claim = [box for box in boxes if fixed_text_matches(box.name, '领取全部')]
            if len(claim) == 1 and not claimed:
                self.click(claim[0], after_sleep=0.5)
                claimed = True
            self.sleep(0.35)
        if not supplied:
            return self._daily_step_failed('班组', '未确认补给奖励或明确无可领取状态')
        self.back(after_sleep=0.8)
        if not read(r'(要务|补给|尘烟前线|前线)', self.box.bottom_right):
            return self._daily_step_failed('班组', '补给结束后未回到班组页')
        self.ensure_main()
        self.info_set('班组', '每日要务、所选尘烟及补给已确认完成')
        return True

    def chenyan(self):
        if not self.config.get('尘烟'):
            self.info_set('尘烟', '已按配置跳过')
            return True
        self.info_set('current_task', 'chenyan')
        deadline = time.monotonic() + 1800
        counter_box = self.box_of_screen(0.89, 0.01, 0.99, 0.1)

        def read(pattern, box, timeout=8):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return []
            self.next_frame()
            boxes = self.wait_ocr(match=re.compile(pattern), box=box, time_out=min(timeout, remaining),
                                  raise_if_not_found=False) or []
            return boxes if time.monotonic() < deadline else []

        def click_one(pattern, box):
            boxes = read(pattern, box)
            if len(boxes) != 1:
                return False
            self.click(boxes[0], after_sleep=0.6)
            return True

        def tickets_now():
            boxes = read(r'^\s*\d+\s*/\s*\d+\s*$', counter_box, timeout=5)
            if len(boxes) != 1:
                return None
            match = re.fullmatch(r'(\d+)/(\d+)', re.sub(r'\s+', '', boxes[0].name or ''))
            if match is None:
                return None
            current, total = map(int, match.groups())
            return (current, total) if total > 0 and 0 <= current <= total else None

        if not click_one(r'(尘烟前线|前线)', self.box.bottom_right):
            return self._daily_step_failed('尘烟', '未确认前线入口')
        counter = tickets_now()
        if counter is None:
            return self._daily_step_failed('尘烟', '未识别唯一有效票数，不使用默认次数')
        tickets, capacity = counter
        # The observed initial balance is the spending limit; ten is only a
        # loop safety cap, never a replacement balance or a refill instruction.
        for _ in range(min(tickets, 10)):
            if tickets == 0:
                break
            if time.monotonic() >= deadline:
                return self._daily_step_failed('尘烟', '前线战斗达到总时间上限')
            self.info_set('chenyan tickets', tickets)
            if not click_one(r'攻坚战', self.box.top_right):
                return self._daily_step_failed('尘烟', '未确认攻坚战入口')
            if not click_one(r'开始作战', self.box.bottom_right):
                return self._daily_step_failed('尘烟', '未确认开始作战按钮')
            # Preserve the existing tickets==2 / other-balance team selection.
            if self.choose_chenyan(tickets) is not True:
                return self._daily_step_failed('尘烟', '未确认本次作战胜利与结算')
            updated = tickets_now()
            if updated is None:
                return self._daily_step_failed('尘烟', '结算后票数识别失败，停止重复作战')
            remaining, new_capacity = updated
            if new_capacity != capacity or remaining >= tickets:
                return self._daily_step_failed('尘烟', '票数未下降或计数上限变化，停止重复作战')
            tickets = remaining
        if tickets != 0:
            return self._daily_step_failed('尘烟', '达到作战次数上限，仍有剩余票数')
        self.back(after_sleep=0.8)
        if not read(r'(要务|补给|尘烟前线|前线)', self.box.bottom_right):
            return self._daily_step_failed('尘烟', '票数已用尽但未回到班组页')
        self.info_set('尘烟', '已确认票数为 0 并返回班组页')
        return True

    def choose_chenyan(self, tickets):
        existing = self.ocr(box=self.box_of_screen(0.61, 0.69, 0.88, 0.83), match=re.compile(r"^\d+$"))
        for exist in existing:
            self.click_box(exist, after_sleep=0.1)
        self.click_relative(0.28, 0.35, after_sleep=0.2)
        self.click_relative(0.21, 0.64, after_sleep=0.2)
        self.click_relative(0.28, 0.35, after_sleep=0.2)
        if tickets == 2:
            self.click_relative(0.16, 0.47, after_sleep=0.2)  # 编队1
        else:
            self.click_relative(0.16, 0.56, after_sleep=0.2)  # 编队2
        x_start = 0.06
        step = (0.24 - 0.03) / 3
        for i in range(4):
            self.click_relative(x_start + step * i, 0.45, after_sleep=0.2)

        self.wait_click_ocr(match='助战', box=self.box.bottom_right, settle_time=1, after_sleep=1,
                            raise_if_not_found=True)
        priority = ['威玛西娜', '可露凯', '夏安', '罗蕾莱', '春田', '莱妮', '妮基塔', '玛绮朵', '洛贝拉', '托洛洛',
                    '琼玖']
        selected = False
        my_chars = []

        for name, m in [(i, self.get_role_by_name(i)) for i in priority]:
            self.wait_click_ocr(match=m, time_out=2, after_sleep=2)

            chars = self.ocr(0.18, 0.27, 0.82, 0.79, match=re.compile(r'^\D*$'))
            solved_chars = [char for char in chars if char.name == name]

            if not solved_chars:
                continue

            self.click(solved_chars[0], after_sleep=1)

            join = self.ocr(match='入队', box=self.box.bottom_right)
            if not join:
                continue

            self.click_box(join, after_sleep=1)

            if self.ocr(box=self.box.bottom_right, match="确认"):
                my_chars.append(name)
                self.back(after_sleep=1)
                self.log_info(f'duplicate char {my_chars}')
            else:
                selected = True
                break
        if not selected:
            self.log_info('no priority char joined, fallback start')

            attr_order = ['物理', '酸蚀', '浊刻', '燃烧', '冷凝', '电导']

            for attr in attr_order:
                self.wait_click_ocr(match=attr, time_out=2, after_sleep=2)

                chars = self.ocr(
                    0.18, 0.27, 0.82, 0.79,
                    match=re.compile(r'^\D*$')
                )

                for char in chars:
                    if char.name in my_chars:
                        continue

                    self.click(char, after_sleep=1)

                    join = self.ocr(match='入队', box=self.box.bottom_right)
                    if not join:
                        continue

                    self.click_box(join, after_sleep=1)

                    if self.ocr(box=self.box.bottom_right, match="确认"):
                        my_chars.append(char.name)
                        self.back(after_sleep=1)
                        self.log_info(f'duplicate char {char.name}')
                    else:
                        self.log_info(f'fallback joined char: {char.name}')
                        selected = True
                        break

                if selected:
                    break

        self.wait_click_ocr(match='确定', box=self.box.bottom_right)
        return self.auto_battle('开始作战', self.box.bottom_right)

    def wait_click_ocr_with_pop_up(self, match, box=None):
        if self.wait_until(lambda: self.do_wait_pop_up_and_click(match, box), time_out=10, raise_if_not_found=True):
            self.sleep(0.5)
            return True
        return None

    def do_wait_pop_up_and_click(self, match, box):
        boxes = self.ocr()
        if self.find_boxes(boxes, pop_ups):
            self.back(after_sleep=2)
            return False
        elif click := self.find_boxes(boxes, match):
            if click := find_boxes_within_boundary(click, self.get_box_by_name(box)):
                self.click(click)
                return True
            return None
        return None

    def wait_ocr_with_possible_pop_up(self, match, box=None, raise_if_not_found=True,
                                      time_out=30):
        if self.wait_until(lambda: self.do_wait_pop_up_and_click(match, box), time_out=time_out,
                           raise_if_not_found=raise_if_not_found):
            self.sleep(0.5)
            return True
        return None

    def do_wait_ocr_with_possible_pop_up(self, match, box):
        boxes = self.ocr()
        if self.find_boxes(boxes, pop_ups):
            self.back(after_sleep=2)
            return False
        elif click := self.find_boxes(boxes, match):
            if box:
                return find_boxes_within_boundary(click, self.get_box_by_name(box))
            else:
                return click
        return None

    def _daily_resource_count(self, label):
        self.next_frame()
        # Do not also pass box='top_right': the framework would replace these
        # coordinates with the whole quadrant, including unrelated counters.
        results = self.ocr(0.89, 0.01, 0.99, 0.1,
                           match=re.compile(r'^\s*\d+\s*/\s*\d+\s*$')) or []
        if len(results) == 1:
            counter = re.fullmatch(r'\s*(\d+)\s*/\s*(\d+)\s*', results[0].name)
            if counter and int(counter[2]) > 0:
                return int(counter[1])
        self._daily_step_failed(label, '无法唯一识别右上角资源数量')
        raise RuntimeError('无法确认' + label + '，停止当前步骤')

    def arena_remaining(self):
        return self._daily_resource_count('剩余演习次数')

    def challenge_arena_opponent(self):
        challenged = 0
        waited_pop_up = False
        while True:
            remaining_count = self.arena_remaining()
            self.log_info(f'challenge_arena_opponent remaining_count {remaining_count}')
            if remaining_count <= 1:
                self.log_info(f'challenge arena complete {remaining_count}')
                break
            boxes = self.ocr(0, 0.51, 0.94, 0.59, match=re.compile(r"^[1-9]\d*$"))
            if len(boxes) < 3:
                if not waited_pop_up:
                    waited_pop_up = True
                    self.wait_pop_up(time_out=15) and self.wait_pop_up(time_out=15) and self.wait_pop_up(time_out=15)
                    continue
                else:
                    raise Exception("找不到五个演习对手")
            self.log_info(f'arena opponents {boxes}')
            for box in boxes:
                if remaining_count - challenged <= 1:
                    self.log_info(f'challenged enough return {remaining_count} {challenged}')
                    return challenged
                if int(box.name) < 5000:
                    search_success = box.copy()
                    search_success.width = self.width_of_screen(0.17)
                    search_success.height = self.height_of_screen(0.15)
                    search_success.y -= search_success.height
                    if not self.ocr(match=re.compile('挑战'), box=search_success, log=True):
                        self.log_info(f'challenge opponent {box.name}')
                        self.click(box)
                        self.wait_click_ocr(match=['进攻'], box=self.box.bottom_right, after_sleep=0.5,
                                            raise_if_not_found=True)
                        self.auto_battle(end_match='刷新')
                        self.sleep(3)
                        challenged += 1
                        continue
            if self.ocr(match=['刷新消耗'], box=self.box.bottom_right):
                self.log_info(f'no refresh count remains')
                return challenged
            self.wait_click_ocr(match='刷新', box=self.box.bottom_right, after_sleep=2, raise_if_not_found=True)
        return challenged

    def battle(self):
        if self.config.get('自主循环'):
            self.ensure_main()
            return
        self.info_set('current_task', 'battle')
        self.wait_click_ocr(match=re.compile('战役推进'), box=self.box.top_right, after_sleep=0.5,
                            raise_if_not_found=True)
        self.wait_ocr(match=re.compile('补给作战'), box=self.box.top_right, raise_if_not_found=True)
        self.click_relative(0.78, 0.05)
        if self.is_adb():
            self.swipe_relative(0.8, 0.6, 0.5, 0.6, duration=1)
        self.sleep(1)
        remaining = self._daily_resource_count('剩余体力')
        if self.config.get('刷钱本'):
            self.wait_click_ocr(match=['标准同调'], box=self.box.right, after_sleep=0.5, raise_if_not_found=True)
            if remaining >= 20:
                self.fast_combat(battle_max=4, set_cost=20)
                observed = self._daily_resource_count('剩余体力')
                if observed >= remaining:
                    return self._daily_step_failed('自动刷体力', '刷钱本后体力未减少，停止重复自律')
                remaining = observed
            self.back(after_sleep=1)
        target = self.config.get('体力本')
        cost_dict = {"深度搜索": 10, "军备解析": 10, "决策构象": 20, "定向精研": 30}
        min_stamina = cost_dict.get(target, 30)
        if remaining >= min_stamina:
            ding_xiang = self.stamina_options.index(target) >= 3
            if ding_xiang:
                target = '定向精研'
            self.wait_click_ocr(match=target, settle_time=1, after_sleep=0.5, raise_if_not_found=True, log=True)
            # if ding_xiang:
            #     self.wait_click_ocr(match=re.compile(self.config.get('体力本')),
            #                         box=self.box_of_screen(0.01, 0.21, 0.73, 0.31),
            #                         settle_time=0.5,
            #                         after_sleep=0.5, log=True,
            #                         raise_if_not_found=True)
            deadline = time.monotonic() + 300
            for _ in range(30):
                if remaining < min_stamina:
                    break
                if time.monotonic() >= deadline:
                    return self._daily_step_failed('自动刷体力', '刷体力超时')
                if ding_xiang:
                    self.fast_combat(plus_x=0.69, plus_y=0.59, set_cost=cost_dict[target])
                else:
                    self.fast_combat(set_cost=cost_dict[target])
                # fast_combat's return value is an estimate, sometimes also a
                # failure sentinel. Only a fresh observed count proves progress.
                observed = self._daily_resource_count('剩余体力')
                if observed >= remaining:
                    return self._daily_step_failed('自动刷体力', '体力未减少，停止重复自律')
                remaining = observed
            if remaining >= min_stamina:
                return self._daily_step_failed('自动刷体力', '刷体力达到次数上限')
        self.ensure_main()
        return True


def sort_characters_by_priority(chars, priority):
    """
    Sorts a list of character objects based on their 'char_name' attribute,
    according to a priority list.

    Characters whose 'char_name' attribute appears in the priority list are
    placed at the front, sorted by their order within the priority list.
    Characters not in the priority list retain their original order.

    Args:
        chars: A list of character objects, where each object has a 'char_name' attribute (string).
        priority: A list of character names (strings) representing the priority order.

    Returns:
        A new list of character objects, sorted according to the priority.  The
        original `chars` list is not modified.
    """

    priority_map = {name: index for index, name in enumerate(priority)}
    sorted_chars = []

    for i, the_char in enumerate(chars):  # Use enumerating to get the original index
        char_name = the_char.name.lower()
        if char_name in priority_map:
            sorted_chars.append((priority_map[char_name], i, the_char))  # (priority_index, original_index, char_object)
        else:
            sorted_chars.append((len(priority), i, the_char))  # (lowest_priority, original_index, char_object)

    sorted_chars.sort()  # Sort the list of tuples

    return [char_object for _, _, char_object in sorted_chars]  # Extract the character objects


def find_boxes_within_boundary(
        boxes: list["Box"],
        boundary_box: "Box",
        sort: bool = False
) -> list["Box"]:
    """
    查找完全包含在边界框内的框。
    """

    if not boxes or not boundary_box:
        return []

    # 计算边界框四个边
    bx1 = boundary_box.x
    by1 = boundary_box.y
    bx2 = boundary_box.x + boundary_box.width
    by2 = boundary_box.y + boundary_box.height

    result = []

    for box in boxes:
        x1 = box.x
        y1 = box.y
        x2 = box.x + box.width
        y2 = box.y + box.height

        # 完全包含判断
        if x1 >= bx1 and y1 >= by1 and x2 <= bx2 and y2 <= by2:
            result.append(box)

    if sort:
        # 从上到下，再从左到右
        result.sort(key=lambda b: (b.y, b.x))

    return result
