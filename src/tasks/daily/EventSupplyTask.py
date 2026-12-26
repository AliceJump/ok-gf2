"""Spend existing event tickets with the game's maximum-count control."""

from src.tasks.ActivitySupplyMixin import ActivitySupplyMixin
from src.tasks.daily.DailyModule import DailyModule
from src.tasks.daily.defaults import EVENT_SUPPLY_DEFAULTS


class EventSupplyTask(ActivitySupplyMixin, DailyModule):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '活动物资'
        self.description = '从限时开启菜单识别开放活动，使用最大现有票数自律并确认奖励'
        self.default_config.update(EVENT_SUPPLY_DEFAULTS)
        self.config_description['活动名称关键词'] = (
            '可选，留空自动选择；多个活动同时开启时可填写名称的一部分，例如静默突触。'
            '仅选择开启中且名称匹配的活动，未匹配时不进入其他活动。'
        )
        self.config_description['未通关关卡自动挑战'] = (
            '默认关闭。优先自律带通关标记的关卡；没有可自律关卡时，允许挑战已解锁关卡。'
            '使用游戏已保存的队伍和全局自动战斗设置，不购买活动票；战斗后重新检查票数。'
        )

    def _supply_open_event(self, deadline):
        # Older module files can still contain a migrated activity name. It
        # never authorizes or restricts automatic discovery from the menu.
        return self._supply_open_current_event(deadline)

    def execute_module(self):
        self.sleep(0.01)
        # This flow already verifies/re-enters home before opening the event.
        return self.collect_current_activity_supplies() is True
