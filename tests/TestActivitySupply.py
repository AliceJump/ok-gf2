"""Supply flow contract with recorded stage-image strips and OCR frames."""

from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.DailyTask import DailyTask


WIDTH, HEIGHT = 1918, 1053


def label(name, x, y):
    return Box(round(x * WIDTH) - 30, round(y * HEIGHT) - 10, 60, 20, name=name)


@lru_cache(maxsize=2)
def stage_image(selected=False):
    frame = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
    name = 'activity_supply_selected.png' if selected else 'activity_supply_list.png'
    strip = cv2.imread(str(Path(__file__).parent / 'images' / name))
    if strip is None:
        raise AssertionError('Recorded supply image strip missing')
    frame[375:568] = strip
    return frame


def screen(boxes=(), *, selected=False):
    return (list(boxes), stage_image(selected))


def home():
    return screen([label('金翅雀与橄榄枝', .103, .158)])


def event(name='金翅雀与橄榄枝'):
    return screen([label(name, .188, .179), label('活动结束时间：2026.09.22/08:59', .117, .244),
                   label('挑战模式', .543, .877), label('物资模式', .677, .877),
                   label('剧情模式', .811, .877)])


def stages(*, selected=False, balance='3', prefix='CF'):
    boxes = [label('物资模式', .5, .074), label(prefix + '-1-3', .2151, .4858),
             label(prefix + '-1-4', .4494, .4872),
             label(prefix + '-1-5', .7164 if selected else .6835, .4872)]
    if balance is not None:
        boxes.append(label(balance, .964, .044))
    if selected:
        boxes += [label('挑战目标', .789, .244), label('消耗1', .7925, .878),
                  label('自律', .7967, .9326), label('挑战', .924, .9326)]
    return screen(boxes, selected=selected)


def modal(count='1', cost='1', balance='3', *, extra=()):
    boxes = [label('物资模式', .5, .074), label('自律准备', .5005, .238),
             label('自律作战次数', .5, .377), label('取消', .405, .735),
             label('确认', .615, .734), *extra]
    if count is not None:
        boxes.append(label(count, .4995, .418))
    if cost is not None:
        boxes.append(label('消耗' + cost, .5, .591))
    if balance is not None:
        boxes.append(label(balance, .9434, .042))
    return screen(boxes, selected=True)


def reward(*extra):
    return screen([label('获得道具', .5, .108), label('点击空白处关闭', .5, .895), *extra])


def sequence(*ending, balance='3', prefix='CF'):
    return [home(), event(), stages(balance=balance, prefix=prefix),
            stages(selected=True, balance=balance, prefix=prefix), modal(balance=balance),
            modal(balance, '-' + balance, balance), modal(balance, '-' + balance, balance),
            *(ending or (reward(), stages(balance='0', prefix=prefix)))]


class SupplyFrames:
    def __init__(self, frames):
        self.frames = frames
        self.index = -1
        self.events = []
        executor = SimpleNamespace(scene=None, method=SimpleNamespace(width=WIDTH, height=HEIGHT), frame=None,
                                   device_manager=SimpleNamespace(supported_ratio=None))
        self.task = DailyTask(executor, None)
        self.task.config = dict(self.task.default_config)
        self.task.ensure_main = Mock()
        self.task.is_main = Mock(return_value=True)
        self.task.next_frame = Mock(side_effect=self.advance)
        self.task.ocr = Mock(side_effect=self.ocr)
        self.task.click = Mock(side_effect=self.click)
        self.task.back = Mock()
        for name in ('sleep', 'info_set', 'log_error', 'log_info', 'screenshot'):
            setattr(self.task, name, Mock())

    def advance(self):
        self.index += 1
        self.task.executor.frame = self.frames[min(self.index, len(self.frames) - 1)][1]

    def ocr(self, *, box=None, **_):
        if self.index < 0:
            raise AssertionError('OCR must follow a fresh frame')
        boxes = self.frames[min(self.index, len(self.frames) - 1)][0]
        return self.task.find_boxes(boxes, boundary=box)

    def click(self, *args, **_):
        target = args[0].name if isinstance(args[0], Box) else args
        self.events.append((self.index, target))

    def run(self):
        return self.task.activity()

    @property
    def clicks(self):
        return [target for _, target in self.events]


class TestActivitySupply(unittest.TestCase):
    def test_verified_stage_all_count_cost_tickets_reward_and_zero(self):
        flow = SupplyFrames(sequence())
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks, ['金翅雀与橄榄枝', '物资模式', 'CF-1-5', '自律',
                                       (.65, .517), '确认', '点击空白处关闭'])
        self.assertEqual(flow.events[5][0], 6)
        flow.task.info_set.assert_any_call('活动自律次数', 3)
        self.assertEqual(flow.task.ensure_main.call_count, 2)
        for evidence in ('activity_supply_max_verified', 'activity_supply_rewards', 'activity_supply_zero_tickets'):
            flow.task.screenshot.assert_any_call(evidence)

    def test_all_uses_current_balance_without_hardcoded_three_cap(self):
        flow = SupplyFrames(sequence(balance='7'))
        self.assertIs(flow.run(), True)
        flow.task.info_set.assert_any_call('活动自律次数', 7)
        self.assertEqual(flow.clicks.count((.65, .517)), 1)

    def test_stage_identifier_prefix_is_not_hardcoded(self):
        flow = SupplyFrames(sequence(prefix='ZX'))
        self.assertIs(flow.run(), True)
        self.assertIn('ZX-1-5', flow.clicks)

    def test_home_must_be_confirmed_before_banner_click(self):
        flow = SupplyFrames(sequence())
        flow.task.is_main.return_value = False
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, [])

    def test_explicit_event_name_mismatch_does_not_enter_supplies(self):
        flow = SupplyFrames(sequence())
        flow.task.config['当前物资关卡名称'] = '其他活动'
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, [])

    def test_exact_configured_current_event_is_accepted(self):
        flow = SupplyFrames(sequence())
        flow.task.config['当前物资关卡名称'] = '金翅雀与橄榄枝'
        self.assertIs(flow.run(), True)

    def test_generic_event_or_story_button_does_not_authorize_navigation(self):
        flow = SupplyFrames([home(), screen([label('物资模式', .677, .877), label('剧情模式', .8, .87)])])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, ['金翅雀与橄榄枝'])

    def test_zero_ticket_on_known_supply_list_is_already_complete(self):
        flow = SupplyFrames([home(), event(), stages(balance='0')])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks, ['金翅雀与橄榄枝', '物资模式'])

    def test_zero_ticket_needs_two_clear_list_frames(self):
        flow = SupplyFrames([home(), event(), stages(balance='0'), stages(balance='1')])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.task.ensure_main.call_count, 1)

    def test_zero_ticket_under_unknown_modal_is_not_complete(self):
        boxes, frame = stages(balance='0')
        flow = SupplyFrames([home(), event(), (boxes + [label('确认', .6, .73)], frame)])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, ['金翅雀与橄榄枝', '物资模式'])

    def test_mode_label_and_zero_alone_are_not_a_supply_list(self):
        flow = SupplyFrames([home(), event(), screen([label('物资模式', .5, .074), label('0', .964, .044)])])
        self.assertIs(flow.run(), False)

    def test_unknown_list_balance_never_opens_stage_or_sweep(self):
        flow = SupplyFrames([home(), event(), stages(balance=None)])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, ['金翅雀与橄榄枝', '物资模式'])

    def test_slow_ticket_crop_cannot_click_stage_after_timeout(self):
        flow = SupplyFrames([home(), event(), stages(balance=None)])
        now = [0]

        def read(*, box=None, **kwargs):
            if box is not None:
                now[0] = 151
                return [label('3', .964, .044)]
            return flow.ocr(**kwargs)

        flow.task.ocr.side_effect = read
        with patch('src.tasks.ActivitySupplyMixin.time.monotonic', side_effect=lambda: now[0]):
            self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, ['金翅雀与橄榄枝', '物资模式'])

    def test_missing_checkmark_allows_bounded_probes_but_does_not_spend(self):
        bad = stages()
        flow = SupplyFrames([home(), event(), (bad[0], np.zeros_like(bad[1]))])
        self.assertIs(flow.run(), False)
        for stage in ('CF-1-5', 'CF-1-4', 'CF-1-3'):
            self.assertEqual(flow.clicks.count(stage), 4)
        self.assertNotIn('自律', flow.clicks)
        self.assertNotIn('确认', flow.clicks)

    def test_fresh_side_panel_can_open_preparation_without_cost_goals_or_selected_pointer(self):
        boxes, _ = stages(selected=True)
        boxes = [box for box in boxes if box.name not in ('消耗1', '挑战目标')]
        frames = sequence()
        frames[3] = (boxes + [label('消耗', .785, .875)], stage_image(False))
        flow = SupplyFrames(frames)
        flow.task._supply_selected = Mock(return_value=False)
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks.count('自律'), 1)
        self.assertEqual(flow.clicks.count('确认'), 1)

    def test_preexisting_sidebar_is_closed_before_any_sweep(self):
        detail = stages(selected=True)
        flow = SupplyFrames([home(), event(), detail, detail])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, ['金翅雀与橄榄枝', '物资模式'])
        self.assertEqual(flow.task.back.call_count, 4)

    def test_details_for_an_explicitly_different_stage_cannot_sweep(self):
        boxes, frame = stages(selected=True)
        boxes.append(label('CF-1-4', .81, .14))
        flow = SupplyFrames([home(), event(), stages(), (boxes, frame)])
        self.assertIs(flow.run(), False)
        self.assertNotIn('自律', flow.clicks)
        self.assertNotIn('确认', flow.clicks)

    def test_no_sweep_on_one_stage_probes_another(self):
        boxes, frame = stages(selected=True)
        blocked = ([box for box in boxes if box.name != '自律'], frame)
        detail = ([box for box in boxes if box.name != '挑战目标'] + [label('作战目标', .79, .244)], frame)
        flow = SupplyFrames([home(), event(), stages(), *([blocked] * 5), stages(), stages(),
                             detail, *sequence()[4:]])
        self.assertIs(flow.run(), True)
        self.assertIn('CF-1-5', flow.clicks)
        self.assertIn('CF-1-4', flow.clicks)
        self.assertEqual(flow.clicks.count('自律'), 1)
        self.assertEqual(flow.clicks.count('确认'), 1)

    def test_sweep_not_opening_preparation_tries_previous_bare_stage(self):
        def bare_stage_screen(pair):
            boxes, frame = pair
            for box in boxes:
                if box.name.startswith('CF-'):
                    box.name = box.name[3:]
            return boxes, np.zeros_like(frame)

        detail = bare_stage_screen(stages(selected=True))
        list_page = bare_stage_screen(stages())
        flow = SupplyFrames([home(), event(), list_page, *([detail] * 6), list_page, list_page,
                             detail, *sequence(reward(), bare_stage_screen(stages(balance='0')))[4:]])
        self.assertIs(flow.run(), True)
        attempts = [target for target in flow.clicks if target in ('1-3', '1-4', '1-5', '自律')]
        self.assertEqual(attempts, ['1-5', '自律', '自律', '自律', '自律', '1-4', '自律'])
        self.assertEqual(flow.clicks.count('确认'), 1)

    def test_rejected_stage_cannot_be_retried_with_changed_prefix_or_later_stage(self):
        flow = SupplyFrames([home()])
        flow.task._supply_rejected_stages = {'XX-1-4'}
        boxes, _ = stages()
        boxes.append(label('1-2', .12, .486))
        self.assertEqual(flow.task._supply_probe_stage(boxes).name, 'CF-1-3')

    def test_verified_list_can_try_its_only_readable_stage_with_no_check(self):
        layout, frame = stages()
        layout = [box for box in layout if not box.name.startswith('CF-')]
        layout.append(label('1-4', .44, .486))
        flow = SupplyFrames([home(), event(), (layout, np.zeros_like(frame)), *sequence()[3:]])
        self.assertIs(flow.run(), True)
        self.assertIn('1-4', flow.clicks)
        self.assertEqual(flow.clicks.count('确认'), 1)

    def test_unrequested_preparation_cannot_authorize_all_or_confirm(self):
        flow = SupplyFrames([home(), event(), stages(), modal()])
        self.assertIs(flow.run(), False)
        self.assertNotIn('自律', flow.clicks)
        self.assertNotIn((.65, .517), flow.clicks)
        self.assertNotIn('确认', flow.clicks)

    def test_missing_or_malformed_modal_values_never_press_all_or_confirm(self):
        for bad in (modal(count=None), modal(cost=None), modal(balance=None),
                    modal(balance='100'), modal(count='0'), modal(cost='2')):
            with self.subTest(labels=[box.name for box in bad[0]]):
                flow = SupplyFrames([*sequence()[:4], bad])
                self.assertIs(flow.run(), False)
                self.assertNotIn((.65, .517), flow.clicks)
                self.assertNotIn('确认', flow.clicks)

    def test_ambiguous_ticket_balance_never_confirms(self):
        bad = modal(extra=[label('9', .965, .044)])
        flow = SupplyFrames([*sequence()[:4], bad])
        self.assertIs(flow.run(), False)
        self.assertNotIn('确认', flow.clicks)

    def test_oversized_second_balance_cannot_be_ignored(self):
        bad = modal(extra=[label('100', .965, .044)])
        flow = SupplyFrames([*sequence()[:4], bad])
        self.assertIs(flow.run(), False)
        self.assertNotIn((.65, .517), flow.clicks)

    def test_ambiguous_full_header_is_not_overridden_by_crop(self):
        flow = SupplyFrames([screen()])
        flow.task.ocr.return_value = [label('3', .964, .044)]
        self.assertIsNone(flow.task._supply_tickets([label('3', .943, .04), label('9', .964, .044)]))
        flow.task.ocr.assert_not_called()

    def test_max_button_retries_are_bounded_when_counter_does_not_change(self):
        flow = SupplyFrames([*sequence()[:5], modal()])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks.count((.65, .517)), 4)
        self.assertNotIn('确认', flow.clicks)

    def test_cost_count_and_original_ticket_balance_must_agree(self):
        for bad in (modal('3', '2', '3'), modal('2', '3', '3'), modal('3', '3', '2'),
                    modal('4', '4', '4')):
            with self.subTest(labels=[box.name for box in bad[0]]):
                flow = SupplyFrames([*sequence()[:5], bad])
                self.assertIs(flow.run(), False)
                self.assertNotIn('确认', flow.clicks)

    def test_confirmation_requires_two_current_matching_frames(self):
        flow = SupplyFrames([*sequence()[:5], modal('3', '3'), modal('1', '1')])
        self.assertIs(flow.run(), False)
        self.assertNotIn('确认', flow.clicks)

    def test_purchase_dialog_is_cancelled_without_any_refill(self):
        flow = SupplyFrames([*sequence()[:5], modal(extra=[label('购买活动票券', .5, .50)])])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks[-1], '取消')
        self.assertNotIn('确认', flow.clicks)

    def test_reward_popup_without_zero_balance_is_not_success(self):
        flow = SupplyFrames(sequence(reward(), stages(selected=True, balance='1')))
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks.count('确认'), 1)

    def test_reward_sidebar_is_closed_once_before_reading_zero_tickets(self):
        flow = SupplyFrames(sequence(reward(), stages(selected=True, balance=None), stages(balance='0')))
        self.assertIs(flow.run(), True)
        flow.task.back.assert_called_once_with(after_sleep=0.5)
        flow.task.screenshot.assert_any_call('activity_supply_result_detail')
        self.assertEqual(flow.clicks.count('自律'), 1)
        self.assertEqual(flow.clicks.count('确认'), 1)

    def test_stuck_result_sidebar_retries_back_without_repeating_sweep(self):
        flow = SupplyFrames(sequence(reward(), stages(selected=True, balance=None)))
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.task.back.call_count, 4)
        self.assertEqual(flow.clicks.count('自律'), 1)
        self.assertEqual(flow.clicks.count('确认'), 1)

    def test_different_stage_sidebar_is_not_closed_after_rewards(self):
        flow = SupplyFrames(sequence(reward(), stages(selected=True, balance=None, prefix='ZX')))
        self.assertIs(flow.run(), False)
        flow.task.back.assert_not_called()

    def test_settlement_sidebar_without_selection_marker_can_only_close_not_resubmit(self):
        boxes, _ = stages(selected=True, balance=None)
        flow = SupplyFrames(sequence(reward(), (boxes, stage_image(False))))
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.task.back.call_count, 4)
        self.assertEqual(flow.clicks.count('自律'), 1)
        self.assertEqual(flow.clicks.count('确认'), 1)

    def test_zero_without_reward_popup_is_not_success(self):
        flow = SupplyFrames(sequence(stages(selected=True, balance='0')))
        self.assertIs(flow.run(), False)

    def test_unknown_page_after_reward_cannot_prove_zero(self):
        flow = SupplyFrames(sequence(reward(), screen([label('0', .964, .044)])))
        self.assertIs(flow.run(), False)

    def test_gained_currency_in_reward_popup_is_not_mistaken_for_payment(self):
        flow = SupplyFrames(sequence(reward(label('坍塌晶条', .5, .5)), stages(balance='0')))
        self.assertIs(flow.run(), True)

    def test_stuck_reward_closes_are_bounded(self):
        flow = SupplyFrames(sequence(reward()))
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks.count('点击空白处关闭'), 3)

    def test_cancellation_propagates_before_confirmation(self):
        flow = SupplyFrames(sequence())
        cancelled = TaskDisabledException()
        flow.task.next_frame.side_effect = cancelled
        with self.assertRaises(TaskDisabledException) as raised:
            flow.run()
        self.assertIs(raised.exception, cancelled)
        self.assertEqual(flow.clicks, [])

    def test_shape_match_rejects_red_rectangles_as_clear_stars(self):
        boxes, frame = stages()
        fake = np.zeros_like(frame)
        for x in (1212, 1240, 1269):
            fake[503:518, x:x + 21] = (0, 0, 255)
        flow = SupplyFrames([screen()])
        target = next(box for box in boxes if box.name == 'CF-1-5')
        self.assertIsNone(flow.task._supply_star_group(fake, target))


if __name__ == '__main__':
    unittest.main()
