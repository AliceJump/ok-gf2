"""Configuration defaults shared by daily modules and their startup migration."""

WISHLIST_WEEKDAYS = ('周一', '周二', '周三', '周四', '周五', '周六', '周日')
DAWN_SUPPLY_REWARDS = (
    '坍塌晶条',
    '数据链路',
    '增域存量条T2',
    '大容量内存条',
    '转录导体·序三',
    '萨狄斯金',
)

DAILY_ROUTINE_DEFAULTS = {
    '限时活动签到': True,
    '周常任务': True,
    '活动区日常': True,
    '游戏自主循环': True,
    '活动物资': True,
    # Official web/community HTTP API sign-in; opt-in after configuring accounts.
    '社区与官网签到': False,
    # Adding a module must not opt existing users into extra game actions.
    '邮件与免费礼包': False,
    '巡录领奖': True,
    # Explicitly requested for this two-saved-account workflow. This is a
    # routine control, not a separately selected game/resource module.
    '自动切换账号': True,
}

EVENT_REWARD_DEFAULTS = {}

WEEKLY_TASK_DEFAULTS = {
    '执行日期': '周一',
    '商店心愿单购买': True,
    '首领挑战': True,
    '峰值推定': True,
}

ACTIVITY_AREA_DEFAULTS = {
    '茶歇一刻': True,
    '美味烹调': True,
    '栽培与浇水': True,
    '逸趣奖励': True,
}

NATIVE_LOOP_DEFAULTS = {}
EVENT_SUPPLY_DEFAULTS = {'活动名称关键词': '', '未通关关卡自动挑战': False}
COMMUNITY_TASK_DEFAULTS = {
    '用户名': '',
    '密码': '',
    '更多账号': '',
    '自动积分兑换': True,
}
PASS_REWARD_DEFAULTS = {
    '拂晓之光补给包奖励': '坍塌晶条',
    '标准武器自选': '野兔',
    '远行守护自选': '绝密手稿',
}
SUPPLEMENTAL_REWARD_DEFAULTS = {
    '邮件': True,
    '助战奖励': True,
    '每日免费礼包': True,
    '每周免费礼包': True,
}

DAILY_MODULE_DEFAULTS = {
    'DailyRoutineTask': DAILY_ROUTINE_DEFAULTS,
    'EventRewardTask': EVENT_REWARD_DEFAULTS,
    'WeeklyTask': WEEKLY_TASK_DEFAULTS,
    'ActivityAreaTask': ACTIVITY_AREA_DEFAULTS,
    'NativeLoopTask': NATIVE_LOOP_DEFAULTS,
    'EventSupplyTask': EVENT_SUPPLY_DEFAULTS,
    'CommunityTask': COMMUNITY_TASK_DEFAULTS,
    'SupplementalRewardTask': SUPPLEMENTAL_REWARD_DEFAULTS,
    'PassRewardTask': PASS_REWARD_DEFAULTS,
}
