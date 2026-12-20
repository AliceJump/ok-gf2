"""Battle-state regression tests; no game/window/input backend is created."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import FinishedException, TaskDisabledException
from src.tasks.BaseGfTask import BaseGfTask


def label(name, x=0.8, y=0.8):
    return Box(x * 1920 - 20, y * 1080 - 12, 40, 24, name=name)


def frame(*names):
    return [label(name) for name in names]


class BattleFrames:
    def __init__(self, frames):
        self.frames = frames
        self.index = -1
        self.events = []
        self.after_ocr = None
        executor = SimpleNamespace(scene=None, method=SimpleNamespace(width=1920, height=1080),
                                   device_manager=SimpleNamespace(supported_ratio=None))
        self.task = BaseGfTask(executor, None)
        self.task.next_frame = Mock(side_effect=self.advance)
        self.task.ocr = Mock(side_effect=self.ocr)
        self.task.click = Mock(side_effect=lambda box, **kwargs: self.events.append((self.index, box)))
        self.task.click_relative = Mock()
        self.task.is_adb = Mock(return_value=False)
        for name in ('sleep', 'info_set', 'log_error', 'log_info', 'screenshot'):
            setattr(self.task, name, Mock())
        self.task.skip_dialogs = Mock(side_effect=AssertionError('No unbounded nested dialogue waiter'))

    def advance(self):
        self.index += 1

    def ocr(self, **kwargs):
        if self.index < 0:
            raise AssertionError('OCR requires a fresh frame')
        if self.after_ocr:
            self.after_ocr()
        return self.frames[min(self.index, len(self.frames) - 1)]

    @property
    def clicked(self):
        return [box.name for _, box in self.events]


class TestAutoBattle(unittest.TestCase):
    def test_win_then_current_confirmation_and_landing_return_true(self):
        current_confirm = frame('确认')
        flow = BattleFrames([frame('作战开始'), frame('行动结束'), frame('任务完成'),
                             current_confirm, frame('每日要务已完成')])
        self.assertIs(flow.task.auto_battle(), True)
        self.assertEqual(flow.clicked, ['作战开始', '任务完成', '确认'])
        self.assertIs(flow.events[-1][1], current_confirm[0])
        flow.task.click_relative.assert_not_called()

    def test_result_with_confirmation_does_not_click_background_victory_title(self):
        flow = BattleFrames([frame('对战胜利', '确认结算'), frame('开始作战')])
        self.assertIs(flow.task.auto_battle(), True)
        self.assertEqual(flow.clicked, ['确认结算'])

    def test_reward_overlay_is_closed_before_underlying_landing(self):
        flow = BattleFrames([frame('任务完成', '点击空白处关闭', '每日要务已完成'),
                             frame('每日要务已完成')])
        self.assertIs(flow.task.auto_battle(), True)
        self.assertEqual(flow.clicked, ['点击空白处关闭'])
        self.assertEqual(flow.index, 1)

    def test_all_loss_labels_raise_without_confirming_or_continuing(self):
        for loss in ('任务失败', '战斗失败', '对战失败'):
            with self.subTest(loss=loss):
                flow = BattleFrames([frame(loss, '确认', '继续前进')])
                with self.assertRaisesRegex(RuntimeError, loss):
                    flow.task.auto_battle()
                self.assertEqual(flow.clicked, [])

    def test_failure_has_priority_over_win_and_end_match(self):
        flow = BattleFrames([frame('任务完成', '战斗失败', '刷新')])
        with self.assertRaisesRegex(RuntimeError, '战斗失败'):
            flow.task.auto_battle(end_match='刷新')
        self.assertEqual(flow.clicked, [])

    def test_none_or_unknown_confirm_or_landing_cannot_claim_a_win(self):
        for boxes in (None, [], frame('确认'), frame('开始作战'), frame('刷新')):
            with self.subTest(labels=boxes):
                flow = BattleFrames([boxes])
                with self.assertRaisesRegex(RuntimeError, '次数上限'):
                    flow.task.auto_battle(end_match='刷新')
                self.assertEqual(flow.clicked, [])
                self.assertLessEqual(flow.task.next_frame.call_count, 900)

    def test_end_match_must_be_observed_after_win(self):
        flow = BattleFrames([frame('任务完成', '确认'), frame('开始作战')])
        with self.assertRaisesRegex(RuntimeError, '次数上限'):
            flow.task.auto_battle(end_match='刷新')
        self.assertEqual(flow.clicked, ['确认'])

    def test_regex_list_end_match_keeps_callers_list_unmodified(self):
        import re
        ending = [re.compile(r'^\d-\d$'), '匹配']
        flow = BattleFrames([frame('任务完成', '确认'), frame('3-2')])
        self.assertIs(flow.task.auto_battle(end_match=ending), True)
        self.assertEqual(len(ending), 2)
        self.assertEqual(ending[1], '匹配')

    def test_end_box_is_respected(self):
        flow = BattleFrames([frame('任务完成', '确认'), [label('刷新', 0.1, 0.1)]])
        with self.assertRaisesRegex(RuntimeError, '次数上限'):
            flow.task.auto_battle(end_match='刷新', end_box=flow.task.box.bottom_right)

    def test_continue_without_observed_win_never_starts_another_stage(self):
        flow = BattleFrames([frame('继续前进')])
        with self.assertRaisesRegex(RuntimeError, '未观察到胜利'):
            flow.task.auto_battle()
        self.assertEqual(flow.clicked, [])

    def test_stage_continuation_is_iterative_and_final_stage_must_win(self):
        flow = BattleFrames([frame('任务完成', '继续前进'), frame('作战开始'),
                             frame('行动结束'), frame('对战胜利', '确认'), frame('匹配')])
        self.assertIs(flow.task.auto_battle(end_match='匹配'), True)
        self.assertEqual(flow.clicked, ['继续前进', '作战开始', '确认'])

    def test_continue_has_eight_stage_limit_without_ninth_click(self):
        sequence = []
        for _ in range(8):
            sequence.extend([frame('行动结束'), frame('任务完成', '继续前进')])
        flow = BattleFrames(sequence)
        with self.assertRaisesRegex(RuntimeError, '8关上限'):
            flow.task.auto_battle()
        self.assertEqual(flow.clicked.count('继续前进'), 7)

    def test_unchanged_continue_control_is_not_clicked_again(self):
        for stuck in (frame('继续前进'), frame('任务完成', '继续前进')):
            with self.subTest(stuck=[box.name for box in stuck]):
                flow = BattleFrames([frame('任务完成', '继续前进'), stuck])
                with self.assertRaisesRegex(RuntimeError, '继续前进后页面未推进'):
                    flow.task.auto_battle()
                self.assertEqual(flow.clicked, ['继续前进'])
                self.assertLessEqual(flow.task.next_frame.call_count, 11)

    def test_loading_transition_can_prove_next_stage_before_its_win(self):
        flow = BattleFrames([frame('任务完成', '继续前进'), frame('资源加载中'),
                             frame('任务完成', '确认'), frame('自律')])
        self.assertIs(flow.task.auto_battle(), True)
        self.assertEqual(flow.clicked, ['继续前进', '确认'])

    def test_unchanged_start_control_is_not_clicked_again(self):
        flow = BattleFrames([frame('作战开始')])
        with self.assertRaisesRegex(RuntimeError, '作战开始后页面未推进'):
            flow.task.auto_battle()
        self.assertEqual(flow.clicked, ['作战开始'])

    def test_unchanged_victory_banner_and_confirmation_are_bounded(self):
        flow = BattleFrames([frame('任务完成')])
        with self.assertRaisesRegex(RuntimeError, '胜利结果页面未推进'):
            flow.task.auto_battle()
        self.assertEqual(flow.clicked.count('任务完成'), 3)
        flow = BattleFrames([frame('任务完成', '确认')])
        with self.assertRaisesRegex(RuntimeError, '确认达到次数上限'):
            flow.task.auto_battle()
        self.assertEqual(flow.clicked.count('确认'), 12)

    def test_duplicate_operation_targets_are_not_arbitrarily_selected(self):
        for boxes in (frame('作战开始', '作战开始'), frame('任务完成', '确认', '确认'),
                      frame('任务完成', '继续前进', '继续前进')):
            flow = BattleFrames([boxes])
            with self.assertRaisesRegex(RuntimeError, '目标缺失或不唯一'):
                flow.task.auto_battle()
            self.assertEqual(flow.clicked, [])

    def test_auto_control_is_toggled_at_most_once_per_stage(self):
        flow = BattleFrames([frame('行动结束'), frame('行动结束'), frame('行动完成'),
                             frame('任务完成', '确认'), frame('自律')])
        self.assertIs(flow.task.auto_battle(need_click_auto=True), True)
        flow.task.click_relative.assert_called_once_with(0.88, 0.04, after_sleep=0.7)

    def test_auto_control_can_be_requested_for_each_explicit_next_stage(self):
        flow = BattleFrames([frame('行动结束'), frame('任务完成', '继续前进'),
                             frame('行动结束'), frame('任务完成', '确认'), frame('自律')])
        self.assertIs(flow.task.auto_battle(need_click_auto=True), True)
        self.assertEqual(flow.task.click_relative.call_count, 2)

    def test_unknown_popup_blocks_start_and_auto_toggle(self):
        flow = BattleFrames([frame('作战开始', '确认')])
        with self.assertRaisesRegex(RuntimeError, '未知提示遮挡'):
            flow.task.auto_battle(need_click_auto=True)
        self.assertEqual(flow.clicked, [])
        flow.task.click_relative.assert_not_called()

    def test_cancel_or_alternate_confirm_blocks_background_start_auto_and_landing(self):
        for control in ('取消', '确定'):
            for background in ('作战开始', '行动结束'):
                with self.subTest(control=control, background=background):
                    flow = BattleFrames([frame(background, control)])
                    with self.assertRaisesRegex(RuntimeError, '未知取消/确定提示'):
                        flow.task.auto_battle(need_click_auto=True)
                    self.assertEqual(flow.clicked, [])
                    flow.task.click_relative.assert_not_called()
            flow = BattleFrames([frame('任务完成', '确认'), frame('每日要务已完成', control)])
            with self.assertRaisesRegex(RuntimeError, '未知取消/确定提示'):
                flow.task.auto_battle()
            self.assertEqual(flow.clicked, ['确认'])
            self.assertFalse(any(call.args == ('自动战斗', '已确认胜利并返回目标页面')
                                 for call in flow.task.info_set.call_args_list))
        flow = BattleFrames([frame('行动结束', '确认')])
        with self.assertRaises(RuntimeError):
            flow.task.auto_battle(need_click_auto=True)
        flow.task.click_relative.assert_not_called()

    def test_deployment_confirmation_needs_current_start_and_is_not_repeated(self):
        prompt = frame('还有可部署人形', '确认')
        flow = BattleFrames([prompt])
        with self.assertRaisesRegex(RuntimeError, '部署提示缺少'):
            flow.task.auto_battle()
        self.assertEqual(flow.clicked, [])
        flow = BattleFrames([frame('作战开始'), prompt])
        with self.assertRaisesRegex(RuntimeError, '确认后未消失'):
            flow.task.auto_battle()
        self.assertEqual(flow.clicked, ['作战开始', '确认'])

    def test_contextual_deployment_and_skip_confirmations_may_have_cancel(self):
        flow = BattleFrames([frame('作战开始'), frame('还有可部署人形', '确认', '取消'),
                             frame('行动结束'), frame('任务完成', '确认'), frame('开始作战')])
        self.assertIs(flow.task.auto_battle(), True)
        self.assertEqual(flow.clicked, ['作战开始', '确认', '确认'])
        flow = BattleFrames([frame('是否跳过本段动画', '确认', '取消'),
                             frame('任务完成', '确认'), frame('开始作战')])
        self.assertIs(flow.task.auto_battle(has_dialog=True), True)
        self.assertEqual(flow.clicked, ['确认', '确认'])

    def test_consumption_confirmation_is_not_accepted_as_settlement(self):
        flow = BattleFrames([frame('任务完成', '确认', '购买')])
        with self.assertRaisesRegex(RuntimeError, '消费或补充资源'):
            flow.task.auto_battle()
        self.assertEqual(flow.clicked, [])

    def test_dialogue_uses_visible_skip_and_contextual_confirmation(self):
        flow = BattleFrames([frame('跳过动画'), frame('是否跳过本段动画', '确认'),
                             frame('作战开始'), frame('任务完成', '确认'), frame('扩编实练')])
        self.assertIs(flow.task.auto_battle(has_dialog=True, has_dialog_behind_start=True), True)
        self.assertEqual(flow.clicked, ['跳过动画', '确认', '作战开始', '确认'])

    def test_unknown_dialogue_never_uses_a_guessed_corner(self):
        flow = BattleFrames([frame('未知对话')])
        with self.assertRaises(RuntimeError):
            flow.task.auto_battle(has_dialog=True)
        self.assertEqual(flow.clicked, [])
        flow.task.click_relative.assert_not_called()

    def test_dialogue_retry_limit_is_finite(self):
        flow = BattleFrames([frame('跳过')])
        with self.assertRaisesRegex(RuntimeError, '剧情操作达到次数上限'):
            flow.task.auto_battle(has_dialog=True)
        self.assertEqual(flow.clicked.count('跳过'), 12)

    def test_deadline_crossed_during_ocr_prevents_late_input_or_success(self):
        for boxes in (frame('作战开始'), frame('任务完成', '确认')):
            flow = BattleFrames([boxes])
            clock = SimpleNamespace(now=0)
            flow.after_ocr = lambda: setattr(clock, 'now', 901)
            with patch('src.tasks.BaseGfTask.time.monotonic', side_effect=lambda: clock.now):
                with self.assertRaisesRegex(RuntimeError, '900秒总时限'):
                    flow.task.auto_battle()
            self.assertEqual(flow.clicked, [])

    def test_entry_deadline_does_not_wait_full_battle_budget(self):
        flow = BattleFrames([None])
        clock = SimpleNamespace(now=0)
        flow.after_ocr = lambda: setattr(clock, 'now', 121)
        with patch('src.tasks.BaseGfTask.time.monotonic', side_effect=lambda: clock.now):
            with self.assertRaisesRegex(RuntimeError, '未确认作战开始或战斗画面'):
                flow.task.auto_battle()
        self.assertEqual(flow.task.next_frame.call_count, 1)

    def test_framework_cancellation_propagates_without_failure_conversion(self):
        for exception in (TaskDisabledException(), FinishedException()):
            for operation in ('next_frame', 'ocr', 'click'):
                with self.subTest(exception=type(exception).__name__, operation=operation):
                    flow = BattleFrames([frame('作战开始')])
                    getattr(flow.task, operation).side_effect = exception
                    with self.assertRaises(type(exception)) as caught:
                        flow.task.auto_battle()
                    self.assertIs(caught.exception, exception)
                    flow.task.screenshot.assert_not_called()


if __name__ == '__main__':
    unittest.main()
