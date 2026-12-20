"""Closed badges stay with their mode card, including saved 4K OCR jitter."""

import json
from pathlib import Path
import unittest

from ok import Box

from src.tasks.SupplyEntrySelection import select_supply_entry


FIXTURE = Path(__file__).parent / 'fixtures/activity_supply/heatdeath/captures.json'


def capture():
    data = json.loads(FIXTURE.read_text(encoding='utf-8'))['captures']['event']
    boxes = [Box(item['x'], item['y'], item['width'], item['height'], name=item['name'])
             for item in data['full_boxes']]
    return data['width'], data['height'], boxes


def shifted(boxes, name, dx=0, dy=0):
    return [Box(b.x + (dx if b.name == name else 0),
                b.y + (dy if b.name == name else 0), b.width, b.height, name=b.name)
            for b in boxes]


def label(text, x, y):
    return Box(x - 50, y - 15, 100, 30, name=text)


class TestActivitySupplyModeOwnership(unittest.TestCase):
    def test_actual_heatdeath_challenge_closed_badge_does_not_close_supplies(self):
        width, height, boxes = capture()
        for jitter in (0, 5, 10, 20):
            with self.subTest(jitter=jitter):
                observed = shifted(boxes, '未开启', dx=jitter)
                result = select_supply_entry(observed, width, height)
                self.assertIsNotNone(result)
                self.assertEqual(result.name, '物资模式')

    def test_actual_supply_badge_still_blocks_its_own_card(self):
        width, height, boxes = capture()
        # Explicitly synthetic counterfactual: move the closed badge from
        # challenge to the supply progress position in the saved observation.
        observed = shifted(boxes, '未开启', dx=521)
        self.assertIsNone(select_supply_entry(observed, width, height))

    def test_story_closed_badge_stays_with_right_hand_story_card(self):
        width, height, boxes = capture()
        observed = shifted(boxes, '未开启', dx=1045)
        # Make the mark marginally close enough to supplies for the previous
        # supply-only ownership rule to pick it up.
        observed = shifted(observed, '未开启', dx=-20)
        self.assertEqual(select_supply_entry(observed, width, height).name, '物资模式')

    def test_closed_supply_falls_back_to_other_supply_even_with_mode_titles(self):
        open_entry, closed_entry = label('物资模式', 300, 620), label('物资模式', 1380, 620)
        boxes = [open_entry, closed_entry, label('挑战模式', 1150, 620),
                 label('剧情模式', 1640, 620), label('未开放', 1380, 680)]
        self.assertIs(select_supply_entry(boxes, 1920, 1080), open_entry)

    def test_mode_title_at_different_row_cannot_steal_closed_supply_badge(self):
        supply = label('物资模式', 1380, 620)
        boxes = [supply, label('剧情模式', 1380, 700), label('未开放', 1380, 680)]
        self.assertIsNone(select_supply_entry(boxes, 1920, 1080))

    def test_mode_description_or_progress_is_not_an_ownership_control(self):
        supply = label('物资模式', 1380, 620)
        for text in ('剧情模式说明', '挑战模式奖励', '剧情模式100%'):
            with self.subTest(text=text):
                boxes = [supply, label(text, 1370, 630), label('未开放', 1370, 680)]
                self.assertIsNone(select_supply_entry(boxes, 1920, 1080))

    def test_newest_supply_date_still_outranks_position_and_latter_part(self):
        newer, older = label('物资模式', 300, 620), label('物资模式', 1380, 620)
        boxes = [newer, older, label('挑战模式·下篇', 1380, 450),
                 label('10.28-11.24', 300, 680), label('10.01-11.24', 1380, 680)]
        self.assertIs(select_supply_entry(boxes, 1920, 1080), newer)

    def test_closed_badge_embedded_in_supply_label_still_blocks(self):
        boxes = [label('物资模式未开启', 1380, 620), label('挑战模式', 1150, 620)]
        self.assertIsNone(select_supply_entry(boxes, 1920, 1080))


if __name__ == '__main__':
    unittest.main()
