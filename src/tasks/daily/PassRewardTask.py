"""Collect daily actions and any available voyage-pass rewards."""

import time

from src.tasks.daily.DailyModule import DailyModule
from src.tasks.daily.defaults import DAWN_SUPPLY_REWARDS, PASS_REWARD_DEFAULTS
from src.tasks.PassRewardMixin import PassRewardMixin


class PassRewardTask(PassRewardMixin, DailyModule):
    pass_recovery_timeout = 30
    pass_recovery_attempts = 4

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '巡录领奖'
        self.description = '领取沿途行动与远航巡录奖励；自选补给包与自选武器均按下方配置选择'
        self.default_config.update(PASS_REWARD_DEFAULTS)
        self.config_type.update({
            '拂晓之光补给包奖励': {
                'type': 'drop_down',
                'options': list(DAWN_SUPPLY_REWARDS),
            },
        })
        self.config_description.update({
            '拂晓之光补给包奖励': '「拂晓之光补给包 / 破晓天光补给包」的自选奖励，默认坍塌晶条；从旧版升级时保留原配置',
            '标准武器自选': '紫色「标准武器自选礼箱」的武器名称，默认野兔；请填写游戏内完整名称',
            '远行守护自选': '金色「远行守护自选礼箱」的武器名称，默认绝密手稿；请填写游戏内完整名称',
        })

    def execute_module(self):
        self.sleep(0.01)
        self.next_frame()
        boxes = self._pass_choice_observation(self.ocr() or [])
        # Finish an already-open owned choice before any home recovery can
        # cancel it. Then check the other pass rewards as usual.
        choice = (self._pass_find(boxes, self.pass_choice_titles, (.28, .18, .74, .31))
                  and self._pass_find(boxes, '请在以上奖励中选择1项', (.32, .62, .70, .72)))
        if choice and self.collect_pass_level_rewards() is not True:
            return False
        self.ensure_main(recheck_time=2)
        result = self.collect_pass_rewards()
        return 'skipped' if result == 'skipped' else result is True

    def recover_failed_pass_rewards(self):
        """Cancel only the identified choice before verified home recovery.

        Some owned reward choices ignore ESC. Cancel their observed panel
        before returning home, without selecting or opening any reward.
        """
        deadline = time.monotonic() + self.pass_recovery_timeout
        attempts = 0
        while True:
            self.sleep(.01)
            self.next_frame()
            boxes = self._pass_choice_observation(self.ocr() or [])
            cancel = self._pass_choice_cancel_control(boxes)
            self.sleep(.01)
            if cancel is None:
                # A disappeared control is not itself navigation evidence.
                # Unknown overlays retain the normal bounded home recovery.
                return self.ensure_main() is True
            if attempts >= self.pass_recovery_attempts or time.monotonic() >= deadline:
                return self._pass_reward_failed('已知礼包取消后仍未关闭，未确认返回导航')
            self.click(cancel, after_sleep=1 if attempts == 0 else 1.5)
            attempts += 1
