"""Visit the activity area once for all selected daily actions."""

from contextlib import nullcontext

from src.tasks.ActivityAreaMixin import ActivityAreaMixin
from src.tasks.ActivityCornerNavigationMixin import ActivityCornerNavigationMixin
from src.tasks.ActivityRewardMixin import ActivityRewardMixin
from src.tasks.CultivationMixin import CultivationMixin
from src.tasks.FoodStatusMixin import FoodStatusMixin
from src.tasks.FoodResultRecognition import food_result_control
from src.tasks.daily.DailyModule import DailyModule
from src.tasks.daily.defaults import ACTIVITY_AREA_DEFAULTS


class ActivityAreaTask(ActivityCornerNavigationMixin, ActivityAreaMixin, FoodStatusMixin, CultivationMixin,
                       ActivityRewardMixin, DailyModule):
    popup_blank_rounds = 0
    popup_recovery_limit = 8
    home_prefer_escape = True
    actions = (('茶歇一刻', 'tea'), ('美味烹调', 'meal'),
               ('栽培与浇水', 'cultivation'), ('逸趣奖励', 'leisure'))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '活动区日常'
        self.description = '一次进入活动区，完成所选餐饮、栽培和逸趣领奖，再回主页'
        self.default_config.update(ACTIVITY_AREA_DEFAULTS)
        self.config_description.update({
            '茶歇一刻': '向前靠墙后向右微调；饮用时优先未聊话题，仅寻路需要复位时返回导航重进',
            '美味烹调': '核对今日餐饮状态，只做每日首次免费的常规菜品',
            '栽培与浇水': '从 F2 栽培前往，完成浇水并领取可领奖励',
            '逸趣奖励': '核对并领取活动区逸趣奖励',
        })

    def _activity_area_entered(self):
        self._activity_route_requires_reentry = False
        self._tea_entry_ready = not (getattr(self, '_activity_recovery_touched', False)
                                    or getattr(self, '_activity_world_recovery_used_input', False))

    def _activity_area_anchor_invalidated(self):
        self._tea_entry_ready = False

    def go_drink(self, after_sleep=None):
        from_entry = getattr(self, '_tea_entry_ready', False)
        self._activity_area_anchor_invalidated()
        return self.navigate_activity_station('茶歇一刻', from_entry=from_entry)

    def go_eat(self, after_sleep=None):
        from_entry = getattr(self, '_tea_entry_ready', False)
        self._activity_area_anchor_invalidated()
        return self.navigate_activity_station('美味烹调', from_entry=from_entry)

    def execute_module(self):
        self._activity_area_anchor_invalidated()
        self._home_activity_context = False
        self._activity_recovery_touched = False
        self.activity_area_retries_exhausted = False
        self.sleep(0.01)
        selected = [key for option, key in self.actions if self.config.get(option) is True]
        if not selected:
            self.info_set(self.name, '未完成：未选择活动区项目')
            return False
        # Inspect the current activity HUD before sending any navigation input.
        # An existing world permits F2 work, but does not grant a fresh walking
        # anchor: food navigation will reset its position if it needs to walk.
        self.next_frame()
        boxes = self.ocr() or []
        food_kind, _ = food_result_control(boxes, self.width, self.height)
        # Fixed panel labels and their positions distinguish a current menu
        # from activity wording in a login notice or navigation description.
        food_menu = bool(
            self._food_find(boxes, r'经典饮品|当前饮品|常规菜品|邀请人形',
                            (0, 0, 1, .5))
            and self._food_find(boxes, r'制作|下一步|确认邀请|今日已饮用',
                                (0, .5, 1, 1)))
        leave_prompt = bool(self._food_find(boxes, r'是否离开活动[层区]',
                                            (.2, .2, .8, .75)))
        start_in_activity = (self._food_is_world(boxes) or self._home_activity_menu(boxes)
                             or bool(food_kind) or food_menu or leave_prompt)
        if not start_in_activity:
            self.ensure_main(recheck_time=2)
        else:
            self._home_activity_context = True
        self._activity_recovery_touched = False
        try:
            backend = getattr(getattr(self, 'executor', None), 'interaction', None)
            scope = getattr(backend, 'activity_input_scope', None)
            with scope() if callable(scope) else nullcontext():
                return self.run_activity_area(selected, max_retries=3,
                                              start_in_world=start_in_activity) is True
        finally:
            # No position/camera assumption survives completion or cancellation.
            self._activity_area_anchor_invalidated()
            self._home_activity_context = False
