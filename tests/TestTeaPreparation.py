"""Locked-drink recovery against saved graphics and simulated UI transitions."""

from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.FoodStatusMixin import FoodStatusMixin
from src.tasks.TeaPreparation import ensure_tea_available, first_favorite_drink
from TestActivityLayer import FoodFrames, screen


POSITIONS = {'经典饮品': (.06, .105), '饮品解锁': (.92, .785),
             '未解锁': (.88, .932), '确定': (.9, .79), '确认': (.9, .79),
             '制作': (.88, .932), '材料不足': (.8, .5), '需要支付坍塌晶条': (.8, .5)}


def card_frame():
    crop = cv2.imread(str(Path(__file__).parent / 'fixtures/tea_preparation/favorite_cards.png'))
    frame = np.zeros((1007, 1918, 3), np.uint8)
    frame[:crop.shape[0], :crop.shape[1]] = crop
    return frame


class Preparation:
    width, height = 1918, 1007
    _food_find = FoodStatusMixin._food_find

    def __init__(self, pages):
        self.pages = pages
        self.index = 0
        self.now = 0
        self.frame = card_frame()
        self.actions = []
        self.info_set = Mock()
        self.next_frame = Mock()

    def ocr(self):
        return [Box(round(POSITIONS.get(text, (.8, .4))[0] * self.width) - 30,
                    round(POSITIONS.get(text, (.8, .4))[1] * self.height) - 10,
                    60, 20, name=text)
                for text in self.pages[min(self.index, len(self.pages) - 1)]]

    def sleep(self, seconds):
        self.now += seconds

    def click(self, target, **kwargs):
        self.actions.append(target.name)
        self.index += 1
        self.sleep(kwargs.get('after_sleep', 0))

    def back(self, **kwargs):
        self.actions.append('esc')
        self.index += 1
        self.sleep(kwargs.get('after_sleep', 0))

    def run(self):
        with patch('src.tasks.TeaPreparation.time.monotonic', side_effect=lambda: self.now):
            return ensure_tea_available(self)


LOCKED = ('经典饮品', '未解锁', '饮品解锁')
READY = ('经典饮品', '制作')


class TestTeaPreparation(unittest.TestCase):
    def test_available_drink_leaves_existing_make_flow_in_charge(self):
        task = Preparation([READY])
        self.assertTrue(task.run())
        self.assertEqual(task.actions, [])

    def test_unlock_secondary_confirmation_then_make(self):
        task = Preparation([LOCKED, ('饮品解锁', '确定'), READY])
        self.assertTrue(task.run())
        self.assertEqual(task.actions, ['饮品解锁', '确定'])

    def test_lost_unlock_and_confirm_clicks_are_retried(self):
        task = Preparation([LOCKED, LOCKED, ('饮品解锁', '确定'),
                            ('饮品解锁', '确定'), READY])
        self.assertTrue(task.run())
        self.assertEqual(task.actions, ['饮品解锁', '饮品解锁', '确定', '确定'])

    def test_disabled_unlock_falls_back_to_first_star_in_same_menu(self):
        task = Preparation([LOCKED, LOCKED, LOCKED, LOCKED, READY])
        self.assertTrue(task.run())
        self.assertEqual(task.actions, ['饮品解锁'] * 3 + ['首个星标饮品'])

    def test_insufficient_unlock_returns_one_level_then_chooses_favorite(self):
        task = Preparation([LOCKED, ('饮品解锁', '材料不足', '确定'), LOCKED, READY])
        self.assertTrue(task.run())
        self.assertEqual(task.actions, ['饮品解锁', 'esc', '首个星标饮品'])

    def test_paid_unlock_never_confirms(self):
        task = Preparation([LOCKED, ('饮品解锁', '需要支付坍塌晶条', '确定'), LOCKED, READY])
        self.assertTrue(task.run())
        self.assertEqual(task.actions, ['饮品解锁', 'esc', '首个星标饮品'])

    def test_foreign_confirmation_without_unlock_is_not_clicked(self):
        task = Preparation([('确定',)])
        self.assertFalse(task.run())
        self.assertEqual(task.actions, [])

    def test_failed_favorite_is_bounded(self):
        task = Preparation([LOCKED])
        self.assertFalse(task.run())
        self.assertEqual(task.actions.count('饮品解锁'), 3)
        self.assertEqual(task.actions.count('首个星标饮品'), 3)

    def test_no_star_never_clicks_an_arbitrary_first_card(self):
        task = Preparation([LOCKED])
        task.frame[:] = 0
        self.assertFalse(task.run())
        self.assertEqual(task.actions, ['饮品解锁'] * 3)

    def test_cancel_and_deadline_after_ocr_prevent_click(self):
        task = Preparation([LOCKED])
        task.sleep = Mock(side_effect=TaskDisabledException())
        with self.assertRaises(TaskDisabledException):
            task.run()
        self.assertEqual(task.actions, [])
        task = Preparation([LOCKED])
        original = task.ocr

        def slow_ocr():
            task.now = 31
            return original()

        task.ocr = slow_ocr
        self.assertFalse(task.run())
        self.assertEqual(task.actions, [])

    def test_saved_star_selects_leftmost_first_row_across_uniform_scales(self):
        frame = card_frame()
        for scale in (.67, 1, 1.5, 2):
            with self.subTest(scale=scale):
                resized = cv2.resize(frame, None, fx=scale, fy=scale)
                target = first_favorite_drink(resized)
                self.assertIsNotNone(target)
                x = (target.x + target.width / 2) / scale
                y = (target.y + target.height / 2) / scale
                self.assertTrue(80 <= x <= 135 and 195 <= y <= 240,
                                'Click must be inside the first cup image, away from its star')

    def test_star_shape_without_yellow_favorite_marker_is_rejected(self):
        frame = card_frame()
        frame = cv2.cvtColor(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        self.assertIsNone(first_favorite_drink(frame))

    def test_dimmed_background_star_does_not_authorize_a_card_click(self):
        for dim in (.3, .5, .7):
            with self.subTest(dim=dim):
                self.assertIsNone(first_favorite_drink((card_frame() * dim).astype(np.uint8)))

    def test_unlock_runs_through_real_food_flow_and_retains_final_hud_check(self):
        task = FoodFrames([screen('茶歇一刻 0/1', world=True), screen(*LOCKED),
                           screen('饮品解锁', '确定'), screen(*READY), screen('确认'),
                           screen('饮品加成', '确认'), screen(world=True)])
        original = task.ocr

        def positioned():
            boxes = original()
            for box in boxes:
                if box.name in POSITIONS and box.name != '确认':
                    x, y = POSITIONS[box.name]
                    box.x, box.y = round(task.width * x) - 30, round(task.height * y) - 10
            return boxes

        task.ocr = positioned
        task.frame = card_frame()
        self.assertTrue(task.run())
        self.assertEqual(task.actions, [('key', 'f'), ('click', '饮品解锁'), ('click', '确定'),
                                       ('click', '制作'), ('click', '确认'), ('click', '确认')])
        self.assertEqual(task.food_daily_status.call_count, 2)

    def test_background_make_under_secondary_confirmation_is_not_ready(self):
        task = Preparation([LOCKED, ('经典饮品', '制作', '确定'), READY])
        self.assertTrue(task.run())
        self.assertEqual(task.actions, ['饮品解锁', '确定'])

    def test_locked_menu_with_background_make_does_not_report_ready(self):
        task = Preparation([(*LOCKED, '制作')])
        self.assertFalse(task.run())
        self.assertEqual(task.actions.count('饮品解锁'), 3)
        self.assertEqual(task.actions.count('首个星标饮品'), 3)

    def test_secondary_insufficient_materials_vetoes_background_make(self):
        task = Preparation([LOCKED, ('经典饮品', '制作', '材料不足'), LOCKED, READY])
        self.assertTrue(task.run())
        self.assertEqual(task.actions, ['饮品解锁', 'esc', '首个星标饮品'])

    def test_secondary_missing_confirmation_never_accepts_background_make(self):
        task = Preparation([LOCKED, ('经典饮品', '制作'), LOCKED, READY])
        self.assertTrue(task.run())
        self.assertEqual(task.actions, ['饮品解锁', 'esc', '首个星标饮品'])

    def test_make_without_classic_menu_or_outside_action_region_is_not_ready(self):
        task = Preparation([('制作',)])
        self.assertFalse(task.run())
        self.assertEqual(task.actions, [])
        task = Preparation([READY])
        read = task.ocr

        def wrong_position():
            result = read()
            next(box for box in result if box.name == '制作').y = 400
            return result

        task.ocr = wrong_position
        self.assertFalse(task.run())
        self.assertEqual(task.actions, [])


if __name__ == '__main__':
    unittest.main()
