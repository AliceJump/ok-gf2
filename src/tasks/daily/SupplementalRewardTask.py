"""Optional mail, support rewards, and free shop gifts, independent of the native game queue."""

from src.tasks.daily.DailyModule import DailyModule
from src.tasks.daily.defaults import SUPPLEMENTAL_REWARD_DEFAULTS
from src.tasks.RewardMixin import RewardMixin
from src.tasks.ShopRewardMixin import ShopRewardMixin


class SupplementalRewardTask(RewardMixin, ShopRewardMixin, DailyModule):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '邮件与免费礼包'
        self.description = '领取所选邮件附件、助战奖励及每日/每周补给箱，不进入游戏自主循环'
        self.default_config.update(SUPPLEMENTAL_REWARD_DEFAULTS)
        self.config_description.update({
            '邮件': '最多尝试领取3次，无响应跳过后继续',
            '助战奖励': '进入个人信息页领取助战人形奖励，收益为0时跳过',
            '每日免费礼包': '仅领取确认页明确免费或零价的每日补给箱',
            '每周免费礼包': '仅领取确认页明确免费或零价的每周补给箱',
        })

    def execute_module(self):
        self.sleep(0.01)
        mail = self.config.get('邮件') is True
        support = self.config.get('助战奖励') is True
        daily = self.config.get('每日免费礼包') is True
        weekly = self.config.get('每周免费礼包') is True
        if not (mail or support or daily or weekly):
            self.info_set(self.name, '未完成：未选择任何领奖项目')
            return False
        skipped = []
        # Future hook: once a livestream/preview redemption code source exists,
        # redeem pending codes right before collect_mail_rewards() so rewards are
        # claimed in the same pass.
        if mail:
            if self.collect_mail_rewards() is not True:
                return False
            if getattr(self, '_mail_skip_reason', None):
                skipped.append(self._mail_skip_reason)
        else:
            self.info_set('邮件', '按配置跳过')
        if support:
            self.sleep(0.01)
            if self.collect_support_rewards() is not True:
                return False
        else:
            self.info_set('助战奖励', '按配置跳过')
        if daily or weekly:
            self.sleep(0.01)
            if self.collect_free_shop_gifts(daily=daily, weekly=weekly) is not True:
                return False
            if weekly and getattr(self, '_weekly_gift_skip_reason', None):
                skipped.append(self._weekly_gift_skip_reason)
        else:
            self.info_set('购买免费礼包', '按配置跳过')
        if skipped:
            all_skipped = len(skipped) == sum((mail, support, daily, weekly))
            self.info_set(self.name, ('' if all_skipped else '其余所选项已确认，') + '；'.join(skipped))
            if all_skipped:
                return 'skipped'
        return True
