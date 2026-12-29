"""Sweep transitions with real OCR filtering and no window/input backend."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.BaseGfTask import BaseGfTask


def label(name, x=1000, y=500):
    return Box(x, y, 100, 25, name=name)


def modal(resource='25/180', *, confirm_x=1150):
    boxes = [label('确认', confirm_x, 750), label('取消', 700, 750)]
    if resource is not None:
        boxes.append(label(resource, 1730, 25))
    return boxes


def stage(resource='5/180'):
    boxes = [label('自律', 1650, 920)]
    if resource is not None:
        boxes.append(label(resource, 1730, 25))
    return boxes


def reward_popup():
    return [label('获得道具', 850, 200), label('点击空白处关闭', 850, 950)]


class FastFrames:
    def __init__(self, frames):
        self.frames = frames
        self.index = -1
        self.events = []
        executor = SimpleNamespace(scene=None, method=SimpleNamespace(width=1920, height=1080),
                                   device_manager=SimpleNamespace(supported_ratio=None))
        self.task = BaseGfTask(executor, None)
        self.task.next_frame = Mock(side_effect=self.advance)
        self.task.ocr = Mock(side_effect=self.ocr)
        self.task.wait_click_ocr = Mock(return_value=[label('自律', 1650, 920)])
        # BaseGfTask.click returns None, including on successful input.
        self.task.click = Mock(side_effect=lambda *args, **kw: self.events.append((self.index, args)))
        for name in ('sleep', 'info_set', 'info_incr', 'log_error', 'log_info', 'screenshot'):
            setattr(self.task, name, Mock())
        for name in ('enter_fast_disassemble', 'fast_disassemble_loop'):
            setattr(self.task, name, Mock(side_effect=AssertionError('No automatic item deletion')))

    def advance(self):
        self.index += 1
        return self.index

    def ocr(self, *, match=None, box=None, **kwargs):
        if self.index < 0:
            raise AssertionError('OCR must follow a fresh frame')
        boxes = self.frames[min(self.index, len(self.frames) - 1)]
        return self.task.find_boxes(boxes, match=match, boundary=box)

    @property
    def clicked_text(self):
        return [args[0].name for _, args in self.events if isinstance(args[0], Box)]

    @property
    def adjustments(self):
        return [args for _, args in self.events if not isinstance(args[0], Box)]


class TestFastCombat(unittest.TestCase):
    def test_returns_observed_balance_instead_of_arithmetic_estimate(self):
        final_modal = modal(confirm_x=1200)
        fixture = FastFrames([modal(), modal(), final_modal, reward_popup(), stage('4/180')])
        self.assertEqual(fixture.task.fast_combat(set_cost=10, battle_max=2), 4)
        self.assertEqual(fixture.adjustments, [(0.616, 0.52)])
        self.assertEqual(fixture.clicked_text, ['确认', '点击空白处关闭'])
        self.assertIs(fixture.events[1][1][0], final_modal[0])
        fixture.task.info_set.assert_any_call('remaining_stamina', 4)
        self.assertFalse(any(call.args == ('remaining_stamina', 5)
                             for call in fixture.task.info_set.call_args_list))

    def test_preserves_integer_and_spaced_fraction_resource_formats(self):
        for initial, final in (('10', '0'), (' 10 / 180 ', ' 0 / 180 ')):
            with self.subTest(format=initial):
                fixture = FastFrames([modal(initial), modal(initial), reward_popup(), stage(final)])
                self.assertEqual(fixture.task.fast_combat(set_cost=10), 0)

    def test_insufficient_resources_cancel_and_return_observed_balance(self):
        for amount in (0, 9):
            with self.subTest(amount=amount):
                fixture = FastFrames([modal(str(amount)), stage(str(amount))])
                self.assertEqual(fixture.task.fast_combat(set_cost=10), amount)
                self.assertEqual(fixture.clicked_text, ['取消'])
                self.assertEqual(fixture.adjustments, [])

    def test_unknown_or_ambiguous_resource_never_defaults_to_one(self):
        cases = [modal(None), modal('invalid'), modal('0/0'),
                 modal() + [Box(1840, 25, 50, 25, name='999')]]
        for frame in cases:
            with self.subTest(resource=[box.name for box in frame]):
                fixture = FastFrames([frame])
                with self.assertRaisesRegex(RuntimeError, '体力或票券'):
                    fixture.task.fast_combat(set_cost=1)
                fixture.task.click.assert_not_called()
                fixture.task.screenshot.assert_called_once()

    def test_non_modal_page_cannot_be_confirmed(self):
        fixture = FastFrames([stage('100/180') + [label('确认')]])
        with self.assertRaisesRegex(RuntimeError, '自律准备弹窗'):
            fixture.task.fast_combat(set_cost=10)
        fixture.task.click.assert_not_called()

    def test_next_step_reloads_controls_before_confirmation(self):
        next_step = label('下一步', 1500, 800)
        final_modal = modal('10', confirm_x=1220)
        fixture = FastFrames([[next_step], modal('10'), final_modal, reward_popup(), stage('0')])
        self.assertEqual(fixture.task.fast_combat(set_cost=10), 0)
        self.assertEqual(fixture.clicked_text, ['下一步', '确认', '点击空白处关闭'])
        self.assertIs(fixture.events[1][1][0], final_modal[0])

    def test_click_all_and_activity_keep_existing_max_slider_semantics(self):
        for options in ({'click_all': True}, {'activity': True}):
            with self.subTest(options=options):
                fixture = FastFrames([modal('3'), modal('3'), modal('3'), reward_popup(), stage('1')])
                self.assertEqual(fixture.task.fast_combat(set_cost=1, battle_max=1, **options), 1)
                self.assertEqual(fixture.adjustments, [(0.65, 0.52)])

    def test_directional_stage_retains_supplied_plus_coordinates(self):
        fixture = FastFrames([modal('60'), modal('60'), modal('60'), reward_popup(), stage('0')])
        self.assertEqual(fixture.task.fast_combat(set_cost=30, plus_x=0.69, plus_y=0.59), 0)
        self.assertEqual(fixture.adjustments, [(0.69, 0.59)])

    def test_disappearing_dialog_prevents_slider_and_stale_confirm_clicks(self):
        for frames, expected_adjustments in (([modal(), stage()], 0),
                                              ([modal(), modal(), stage()], 1)):
            with self.subTest(after_adjustments=expected_adjustments):
                fixture = FastFrames(frames)
                with self.assertRaisesRegex(RuntimeError, '自律准备弹窗'):
                    fixture.task.fast_combat(set_cost=10, battle_max=2)
                self.assertEqual(len(fixture.adjustments), expected_adjustments)
                self.assertNotIn('确认', fixture.clicked_text)

    def test_refill_requests_are_cancelled_without_confirming_payment(self):
        refill = modal() + [label('坍塌晶条', 900, 400)]
        for frames in ([refill], [modal(), modal(), refill], [modal('10'), modal('10'), refill]):
            with self.subTest(frames=len(frames), resource=frames[0][-1].name):
                fixture = FastFrames(frames)
                with self.assertRaisesRegex(RuntimeError, '补充资源请求'):
                    fixture.task.fast_combat(set_cost=10, battle_max=2)
                self.assertEqual(fixture.clicked_text[-1], '取消')
                # Any initial sweep confirmation happened before the refill;
                # the refill frame itself receives only a cancellation.
                refill_actions = [args[0].name for index, args in fixture.events
                                  if index == len(frames) - 1 and isinstance(args[0], Box)]
                self.assertEqual(refill_actions, ['取消'])

    def test_inventory_block_is_not_auto_disassembled_or_stale_confirmed(self):
        blocked = [label('前往', 1150, 750), label('取消', 700, 750)]
        fixture = FastFrames([modal('10'), modal('10'), blocked])
        with self.assertRaisesRegex(RuntimeError, '前往处理提示'):
            fixture.task.fast_combat(set_cost=10)
        self.assertEqual(fixture.clicked_text, ['确认'])
        fixture.task.enter_fast_disassemble.assert_not_called()
        fixture.task.fast_disassemble_loop.assert_not_called()

    def test_close_prompt_without_resource_progress_is_not_success(self):
        fixture = FastFrames([modal('10'), modal('10'), reward_popup(), stage('10')])
        with self.assertRaisesRegex(RuntimeError, '资源未减少'):
            fixture.task.fast_combat(set_cost=10)
        self.assertEqual(fixture.clicked_text.count('确认'), 1)

    def test_error_popup_and_decreased_counter_are_not_reward_evidence(self):
        popup = [label('自律失败'), label('点击空白处关闭', 850, 950)]
        fixture = FastFrames([modal('10'), modal('10'), popup, stage('0')])
        with self.assertRaisesRegex(RuntimeError, '未确认奖励关闭'):
            fixture.task.fast_combat(set_cost=10)
        self.assertEqual(fixture.clicked_text, ['确认', '点击空白处关闭'])
        self.assertFalse(any(call.args[0] == 'remaining_stamina'
                             for call in fixture.task.info_set.call_args_list))

    def test_currency_name_in_verified_rewards_is_not_a_refill_request(self):
        popup = reward_popup() + [label('坍塌晶条', 850, 500)]
        fixture = FastFrames([modal('10'), modal('10'), popup, stage('0')])
        self.assertEqual(fixture.task.fast_combat(set_cost=10), 0)
        self.assertEqual(fixture.clicked_text, ['确认', '点击空白处关闭'])

    def test_reward_overlay_is_closed_before_trusting_underlying_stage(self):
        fixture = FastFrames([modal('10'), modal('10'), reward_popup() + stage('0'), stage('0')])
        self.assertEqual(fixture.task.fast_combat(set_cost=10), 0)
        self.assertEqual(fixture.index, 3)
        self.assertEqual(fixture.clicked_text, ['确认', '点击空白处关闭'])

    def test_post_sweep_resource_must_also_be_observed(self):
        fixture = FastFrames([modal('10'), modal('10'), reward_popup(), stage(None)])
        with self.assertRaisesRegex(RuntimeError, '无法唯一识别'):
            fixture.task.fast_combat(set_cost=10)
        self.assertFalse(any(call.args[0] == 'remaining_stamina'
                             for call in fixture.task.info_set.call_args_list))

    def test_stuck_result_is_bounded_and_does_not_repeat_confirm(self):
        fixture = FastFrames([modal('10')])
        with self.assertRaisesRegex(RuntimeError, '未确认奖励关闭'):
            fixture.task.fast_combat(set_cost=10)
        self.assertEqual(fixture.clicked_text, ['确认'])
        self.assertLessEqual(fixture.task.next_frame.call_count, 42)

    def test_stuck_close_prompt_has_a_small_retry_limit(self):
        fixture = FastFrames([modal('10'), modal('10'), reward_popup()])
        with self.assertRaisesRegex(RuntimeError, '奖励浮层未关闭'):
            fixture.task.fast_combat(set_cost=10)
        self.assertEqual(fixture.clicked_text.count('点击空白处关闭'), 3)

    def test_deadline_prevents_late_confirmation(self):
        fixture = FastFrames([modal('10')])
        with patch('src.tasks.BaseGfTask.time.monotonic', side_effect=[0, 0, 91]):
            with self.assertRaisesRegex(RuntimeError, '超时'):
                fixture.task.fast_combat(set_cost=10)
        fixture.task.click.assert_not_called()

    def test_resource_ocr_crossing_deadline_cannot_lead_to_confirmation(self):
        fixture = FastFrames([modal('10')])
        clock = [0]
        read_ocr = fixture.ocr

        def delayed_resource_read(**kwargs):
            boxes = read_ocr(**kwargs)
            if kwargs.get('box') is not None:
                clock[0] = 91
            return boxes

        fixture.task.ocr.side_effect = delayed_resource_read
        with patch('src.tasks.BaseGfTask.time.monotonic', side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(RuntimeError, '超时'):
                fixture.task.fast_combat(set_cost=10)
        fixture.task.click.assert_not_called()

    def test_invalid_cost_and_limits_fail_before_input(self):
        for kwargs in ({'set_cost': 0}, {'set_cost': None}, {'set_cost': True},
                       {'set_cost': 1, 'battle_max': 0}):
            with self.subTest(options=kwargs):
                fixture = FastFrames([modal()])
                with self.assertRaises(ValueError):
                    fixture.task.fast_combat(**kwargs)
                fixture.task.wait_click_ocr.assert_not_called()
                fixture.task.click.assert_not_called()

    def test_cancellation_is_not_replaced_by_failure_or_retried(self):
        for exception_type in (TaskDisabledException, FinishedException):
            for operation in ('wait_click_ocr', 'next_frame', 'ocr', 'click', 'sleep'):
                with self.subTest(error=exception_type.__name__, operation=operation):
                    fixture = FastFrames([modal('10')])
                    cancellation = exception_type()
                    getattr(fixture.task, operation).side_effect = cancellation
                    with self.assertRaises(exception_type) as raised:
                        fixture.task.fast_combat(set_cost=10)
                    self.assertIs(raised.exception, cancellation)
                    fixture.task.screenshot.assert_not_called()
                    fixture.task.log_error.assert_not_called()


if __name__ == '__main__':
    unittest.main()
