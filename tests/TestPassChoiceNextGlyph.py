"""November 8 full/crop OCR replay; all actions are simulated, never game I/O."""

from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import cv2
import numpy as np
from ok import Box

from src.tasks.daily.PassRewardTask import PassRewardTask
from src.tasks.FixedText import fixed_text_matches, normalize_text


ROOT = Path(__file__).parent / 'fixtures/pass_rewards/choice_next_20261108'
CAPTURES = json.loads((ROOT / 'captures.json').read_text(encoding='utf-8'))['captures']


def boxes(records):
    return [Box(row['x'], row['y'], row['width'], row['height'], name=row['name']) for row in records]


def replay(record):
    width, height = record['width'], record['height']
    frame = np.zeros((height, width, 3), np.uint8)
    x1, y1, x2, y2 = record['local_rect']
    panel = cv2.imread(str(ROOT / record['panel']))
    frame[y1:y2, x1:x2] = panel
    executor = SimpleNamespace(scene=None, debug=False, frame=frame,
                               method=SimpleNamespace(width=width, height=height),
                               device_manager=SimpleNamespace(supported_ratio=None))
    task = PassRewardTask(executor, None)
    task.config = dict(task.default_config)
    for name in ('sleep', 'click', 'scroll_relative', 'info_set', 'log_error', 'screenshot'):
        setattr(task, name, Mock())

    def read(*, frame=None, **kwargs):
        readings = [(record['local_rect'], record['local_raw_boxes']),
                    (record['action']['rect'], record['action']['native_boxes'])]
        for (left, top, right, bottom), labels in readings:
            crop = task.frame[top:bottom, left:right]
            enlarged = cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            if frame.shape == enlarged.shape:
                np.testing.assert_array_equal(frame, enlarged)
                return boxes(labels)
        raise AssertionError('Unexpected same-frame OCR crop')

    task.ocr = Mock(side_effect=read)
    return task, boxes(record['full_boxes'])


def extra(task, name, x=.5, y=.5):
    return Box((x-.025)*task.width, (y-.012)*task.height,
               .05*task.width, .024*task.height, name=name)


class TestPassChoiceNextGlyph(unittest.TestCase):
    def test_two_real_frames_recover_next_and_start_selecting_crystal(self):
        for record in CAPTURES:
            with self.subTest(source=record['source']):
                task, full = replay(record)
                original = [item.name for item in full]
                self.assertEqual(task._pass_choice_actions(full), [])
                state = {}
                self.assertEqual(task._pass_choice_step(full, state, float('inf')), 'handled')
                self.assertEqual(task._pass_choice_step(full, state, float('inf')), 'handled')
                self.assertEqual(task.click.call_args.args[0].name, '坍塌晶条')
                self.assertEqual(task.click.call_count, 1)
                self.assertEqual(state['page'], ('拂晓之光补给包', '1/2', '下一个'))
                self.assertEqual([item.name for item in full], original)
                self.assertTrue({'下ー个', '下-'} & {item['name'] for item in record['local_raw_boxes']})
                task.log_error.assert_not_called()

    def test_next_button_after_selection_uses_canonical_label_and_real_location(self):
        task, full = replay(CAPTURES[0])
        task._pass_choice_selected = Mock(return_value=True)  # Simulated selected state.
        state = {}
        for _ in range(2):
            self.assertEqual(task._pass_choice_step(full, state, float('inf')), 'handled')
        target = task.click.call_args.args[0]
        self.assertEqual(target.name, '下一个')
        self.assertAlmostEqual((target.x + target.width / 2) / task.width, .61243, delta=1/task.width)
        self.assertEqual(state['action_attempts'], 1)

    def test_mixed_glyphs_share_one_page_and_four_action_attempts(self):
        task, full = replay(CAPTURES[0])
        observed = task._pass_choice_observation(full)
        task._pass_choice_selected = Mock(return_value=True)
        state = {}
        for index in range(5):
            current = deepcopy(observed)
            for item in current:
                if item.name == '下一个' and index % 2:
                    item.name = '下ー个'
            self.assertEqual(task._pass_choice_step(current, state, float('inf')), 'handled')
        self.assertEqual(task._pass_choice_step(observed, state, float('inf')), 'failed')
        self.assertEqual(task.click.call_count, 4)
        self.assertEqual(state['pages'], 1)
        self.assertEqual(state['action_attempts'], 4)

    def test_full_and_crop_variants_of_same_control_do_not_duplicate_it(self):
        task, full = replay(CAPTURES[0])
        local = task._pass_choice_observation(full)
        action = task._pass_choice_actions(local)[0]
        # A later full frame sees the variant while the target needs a crop.
        current = [item for item in local if item.name not in ('坍塌晶条', '下一个')]
        current.append(Box(action.x, action.y, action.width, action.height, name='下ー个'))
        merged = task._pass_choice_observation(current)
        self.assertEqual(len(task._pass_choice_actions(merged)), 1)
        self.assertEqual(len(task._pass_find(merged, task.pass_choice_action_pattern)), 1)

    def test_variant_is_local_to_choice_actions_not_global_text_or_other_positions(self):
        task, _ = replay(CAPTURES[0])
        self.assertEqual(normalize_text('下ー个'), '下ー个')
        self.assertFalse(fixed_text_matches('下ー个', '下一个'))
        for text, x, y in (('下ー个', .5, .3), ('下ー个', .9, .75),
                           ('下一', .62, .74), ('下二个', .62, .74)):
            with self.subTest(text=text, x=x, y=y):
                self.assertEqual(task._pass_choice_actions([extra(task, text, x, y)]), [])

    def test_incomplete_panel_label_needs_successful_dedicated_action_read(self):
        task, full = replay(CAPTURES[1])
        read = task.ocr.side_effect

        def missing(*, frame=None, **kwargs):
            if frame.shape[0] < 1000:
                return []
            return read(frame=frame)

        task.ocr.side_effect = missing
        state = {}
        for _ in range(3):
            self.assertEqual(task._pass_choice_step(full, state, float('inf')), 'handled')
        task.click.assert_not_called()
        self.assertEqual(state['stable'], 0)

    def test_warning_found_only_in_action_crop_still_blocks_selection(self):
        for name in ('确认', '支付'):
            with self.subTest(name=name):
                task, full = replay(CAPTURES[1])
                read = task.ocr.side_effect

                def warning(*, frame=None, **kwargs):
                    result = read(frame=frame)
                    if frame.shape[0] < 1000:
                        result.append(Box(100, 100, 100, 50, name=name))
                    return result

                task.ocr.side_effect = warning
                self.assertEqual(task._pass_choice_step(full, {}, float('inf')), 'failed')
                task.click.assert_not_called()

    def test_known_cancel_does_not_require_a_readable_progress_action(self):
        for record in CAPTURES:
            task, full = replay(record)
            control = task._pass_choice_cancel_control(full)
            self.assertIsNotNone(control)
            self.assertEqual(control.name, '取消')
            task.click.assert_not_called()

    def test_cancel_does_not_click_ambiguous_unknown_or_overlaid_panels(self):
        task, full = replay(CAPTURES[0])
        for edit in ('unknown', 'titles', 'prompt', 'cancel', 'confirm', 'payment', 'notice', 'actions'):
            with self.subTest(edit=edit):
                current = deepcopy(full)
                if edit == 'unknown':
                    current = [item for item in current if item.name != '拂晓之光补给包']
                elif edit == 'titles':
                    for item in current:
                        if item.name == '拂晓之光补给包':
                            item.name += '标准武器自选礼箱'
                elif edit == 'prompt':
                    current = [item for item in current if item.name != '请在以上奖励中选择1项']
                elif edit == 'cancel':
                    current.append(extra(task, '取消', .4, .7))
                elif edit == 'actions':
                    current += [extra(task, '下一个', .61, .74), extra(task, '下ー个', .68, .74)]
                else:
                    current.append(extra(task, {'confirm': '确认', 'payment': '支付', 'notice': '公告'}[edit]))
                self.assertIsNone(task._pass_choice_cancel_control(current))
        task.click.assert_not_called()


if __name__ == '__main__':
    unittest.main()
