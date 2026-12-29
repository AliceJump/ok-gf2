"""Supply-entry selection: recorded single tab and explicitly synthetic layouts.

Multi-entry geometry, date ranges and badges below are synthetic regression
scenarios, not evidence that a second live event phase has been swept.
"""

import json
from pathlib import Path
import unittest

from ok import Box

from src.tasks.SupplyEntrySelection import select_supply_entry


WIDTH, HEIGHT = 1920, 1080


def label(name, x, y, *, width=.10, height=.025):
    """Synthetic box positioned by normalized centre coordinates."""
    return Box(round((x - width / 2) * WIDTH), round((y - height / 2) * HEIGHT),
               round(width * WIDTH), round(height * HEIGHT), name=name)


class TestActivitySupplyEntries(unittest.TestCase):
    def choose(self, *boxes, candidates=None):
        return select_supply_entry(boxes, WIDTH, HEIGHT, candidates=candidates)

    def test_recorded_synapse_tab_is_still_selected(self):
        data = json.loads((Path(__file__).parent / 'images' / 'activity_supply_synapse_ocr.json')
                          .read_text(encoding='utf-8'))
        records = data['captures']['chapter']['records']
        boxes = [Box(item['x'], item['y'], item['width'], item['height'], name=item['name'])
                 for item in records['full'] + records['tabs']]
        target = next(box for box in boxes if box.name == '物资')
        self.assertIs(select_supply_entry(boxes, data['width'], data['height']), target)

    def test_rightmost_same_row_wins_without_dates(self):
        left, right = label('物资模式', .25, .60), label('物资模式', .75, .60)
        self.assertIs(self.choose(right, left), right)

    def test_small_baseline_offset_still_uses_rightmost(self):
        left, right = label('物资模式', .25, .918), label('物资模式', .75, .895)
        self.assertIs(self.choose(right, left), right)

    def test_lower_row_takes_priority_over_right_column(self):
        top, bottom = label('物资模式', .75, .35), label('物资模式', .25, .65)
        self.assertIs(self.choose(bottom, top), bottom)

    def test_newer_date_overrides_bottom_right_position(self):
        new, old = label('物资模式', .25, .35), label('物资模式', .75, .65)
        self.assertIs(self.choose(old, new, label('09.22 - 11.03', .25, .40),
                                  label('09.01-10.10', .75, .70)), new)

    def test_equal_dates_use_position(self):
        left, right = label('物资模式', .25, .60), label('物资模式', .75, .60)
        self.assertIs(self.choose(left, right, label('09.22-11.03', .25, .65),
                                  label('09.22-11.03', .75, .65)), right)

    def test_known_date_outranks_an_entry_with_missing_date(self):
        left, right = label('物资模式', .25, .60), label('物资模式', .75, .60)
        self.assertIs(self.choose(left, right, label('09.22-11.03', .25, .65)), left)

    def test_newer_date_outranks_proximity_to_latter_challenge(self):
        new, old = label('物资模式', .25, .60), label('物资模式', .75, .60)
        self.assertIs(self.choose(new, old, label('挑战模式·下篇', .75, .44),
                                  label('10.01-11.03', .25, .65),
                                  label('09.22-11.03', .75, .65)), new)

    def test_known_date_outranks_undated_latter_challenge_entry(self):
        dated, undated = label('物资模式', .25, .60), label('物资模式', .75, .60)
        self.assertIs(self.choose(dated, undated, label('挑战模式·下篇', .75, .44),
                                  label('09.22-11.03', .25, .65)), dated)

    def test_latter_challenge_proximity_outranks_bottom_right_position(self):
        near, far = label('物资模式', .25, .50), label('物资模式', .75, .70)
        self.assertIs(self.choose(near, far, label('挑战模式·下篇', .25, .40)), near)

    def test_equal_dates_use_latter_challenge_proximity_before_position(self):
        near, far = label('物资模式', .25, .50), label('物资模式', .75, .70)
        self.assertIs(self.choose(near, far, label('挑战模式·下篇', .25, .40),
                                  label('09.22-11.03', .25, .55),
                                  label('09.22-11.03', .75, .75)), near)

    def test_nearest_entry_to_latter_challenge_wins(self):
        near, far = label('物资模式', .55, .55), label('物资模式', .75, .65)
        self.assertIs(self.choose(near, far, label('挑战模式·下篇', .50, .45)), near)

    def test_latter_challenge_supports_adjacent_split_ocr(self):
        near, far = label('物资模式', .25, .50), label('物资模式', .75, .70)
        for title in ('挑战模式', '挑战模式・'):
            with self.subTest(title=title):
                self.assertIs(self.choose(near, far, label(title, .25, .37),
                                          label('下篇', .25, .41)), near)

    def test_current_overview_vertical_gap_is_within_latter_challenge_neighborhood(self):
        left, right = label('任意旧章节', .10, .918), label('任意新章节', .73, .895)
        self.assertIs(self.choose(left, right, label('挑战模式·下篇', .91, .675),
                                  candidates=[left, right]), right)

    def test_closed_entry_near_latter_challenge_falls_back(self):
        open_entry, closed_entry = label('物资模式', .25, .50), label('物资模式', .75, .70)
        self.assertIs(self.choose(open_entry, closed_entry, label('挑战模式·下篇', .75, .55),
                                  label('未开放', .75, .75)), open_entry)

    def test_unrelated_or_distant_latter_part_does_not_change_position_order(self):
        left, right = label('物资模式', .25, .60), label('物资模式', .75, .60)
        for markers in ((label('下篇', .25, .50),),
                        (label('剧情模式', .25, .47), label('下篇', .25, .50)),
                        (label('挑战模式·下篇', .50, .10),),
                        (label('挑战模式·上篇', .25, .50),)):
            with self.subTest(markers=[box.name for box in markers]):
                self.assertIs(self.choose(left, right, *markers), right)

    def test_invalid_date_is_not_a_newer_period(self):
        left, right = label('物资模式', .25, .60), label('物资模式', .75, .60)
        for invalid in ('13.01-13.10', '09.31-10.10', '00.22-11.03', '02.30-03.10'):
            with self.subTest(invalid=invalid):
                self.assertIs(self.choose(left, right, label(invalid, .25, .65),
                                          label('09.01-09.10', .75, .65)), right)

    def test_cross_year_dates_order_january_after_december(self):
        january, december = label('物资模式', .25, .60), label('物资模式', .75, .60)
        self.assertIs(self.choose(january, december, label('01.05-01.20', .25, .65),
                                  label('12.20-01.20', .75, .65)), january)

    def test_explicit_year_and_time_are_honored(self):
        new, old = label('物资模式', .25, .60), label('物资模式', .75, .60)
        self.assertIs(self.choose(new, old, label('2027.01.05/09:00-2027.02.01/04:59', .25, .65),
                                  label('2026.12.20/09:00-2027.02.01/04:59', .75, .65)), new)

    def test_yearless_range_can_follow_explicit_december(self):
        new, old = label('物资模式', .25, .60), label('物资模式', .75, .60)
        self.assertIs(self.choose(new, old, label('01.05-02.01', .25, .65),
                                  label('2026.12.20-2027.02.01', .75, .65)), new)

    def test_selection_does_not_require_today_inside_period(self):
        new, old = label('物资模式', .25, .60), label('物资模式', .75, .60)
        self.assertIs(self.choose(new, old, label('2024.09.22-2024.10.03', .25, .65),
                                  label('2024.09.01-2024.10.03', .75, .65)), new)

    def test_full_width_spacing_and_dash_variants(self):
        new, old = label('物资模式', .25, .60), label('物资模式', .75, .60)
        for text in ('０９．２２ － １１．０３', '09.22—11.03', '09.22～11.03', '09.22至11.03'):
            with self.subTest(text=text):
                self.assertIs(self.choose(new, old, label(text, .25, .65),
                                          label('09.01-10.03', .75, .65)), new)

    def test_closed_newest_falls_back_to_old_open_entry(self):
        old, new = label('物资模式', .25, .60), label('物资模式', .75, .60)
        for status in ('未开启', '未开放', '未开', '暂未开放', '尚未开启', '未解锁'):
            with self.subTest(status=status):
                self.assertIs(self.choose(old, new, label('09.01-11.03', .25, .65),
                                          label('09.22-11.03', .75, .65),
                                          label(status, .75, .56)), old)

    def test_both_closed_yields_no_target(self):
        old, new = label('物资模式', .25, .60), label('物资模式', .75, .60)
        self.assertIsNone(self.choose(old, new, label('未开启', .25, .65), label('未开', .75, .65)))

    def test_status_belongs_only_to_nearest_candidate(self):
        left, right = label('物资模式', .40, .60), label('物资模式', .60, .60)
        self.assertIs(self.choose(left, right, label('未开启', .49, .65)), right)

    def test_distant_status_does_not_block_supply(self):
        entry = label('物资模式', .25, .60)
        self.assertIs(self.choose(entry, label('未开放', .60, .60), label('未开启', .25, .35)), entry)

    def test_unrelated_chapter_status_does_not_block_first_chapter(self):
        first = label('静默突触·初篇', .10, .918)
        third = label('静默突触·转篇', .731, .895)
        boxes = [first, third, label('剧情0%物资100%', .10, .94),
                 label('09.22-11.03', .10, .96), label('未开启', .277, .94),
                 label('未开启', .731, .94)]
        self.assertIs(self.choose(*boxes, candidates=[first, third]), first)

    def test_explicit_candidates_accept_caller_verified_chapter_names(self):
        first, third = label('静默突触·初篇', .10, .90), label('静默突触·转篇', .73, .90)
        self.assertIs(self.choose(first, third, candidates=[first, third]), third)
        self.assertIsNone(self.choose(first, third))

    def test_explicit_candidates_exclude_page_title(self):
        title, entry = label('物资模式', .50, .08), label('物资模式', .25, .60)
        self.assertIs(self.choose(title, entry, candidates=[entry]), entry)
        self.assertIsNone(self.choose(title, entry, candidates=[]))

    def test_progress_shop_and_explanation_are_not_buttons(self):
        entry = label('物资模式', .25, .50)
        for text in ('剧情0%物资100%', '物资100%', '物资说明', '物资兑换', '物资商店',
                     '获取物资', '物资消耗', '物资奖励', '物资掉落详情'):
            with self.subTest(text=text):
                self.assertIs(self.choose(entry, label(text, .75, .75)), entry)

    def test_short_supply_button_labels_are_supported(self):
        for text in ('物资', '物资模式', '物资关卡', '物资作战', '初篇·物资', '物资Ⅱ'):
            with self.subTest(text=text):
                entry = label(text, .50, .60)
                self.assertIs(self.choose(entry), entry)

    def test_embedded_date_and_closed_status(self):
        open_entry = label('物资模式09.01-11.03', .25, .60)
        closed_entry = label('物资模式09.22-11.03未开启', .75, .60)
        self.assertIs(self.choose(open_entry, closed_entry), open_entry)

    def test_ambiguous_equal_distance_badge_is_not_shared(self):
        left, right = label('物资模式', .40, .60), label('物资模式', .60, .60)
        # Exact pixel midpoint avoids a rounding bias in the synthetic box.
        badge = label('未开启', .50, .65)
        self.assertIs(self.choose(left, right, badge), right)

    def test_conflicting_nearby_dates_use_spatial_fallback(self):
        left, right = label('物资模式', .25, .60), label('物资模式', .75, .60)
        self.assertIs(self.choose(left, right, label('09.22-11.03', .25, .64),
                                  label('10.01-11.03', .25, .67),
                                  label('09.01-11.03', .75, .65)), right)

    def test_empty_observation_and_invalid_dimensions(self):
        self.assertIsNone(self.choose())
        entry = label('物资', .50, .60)
        self.assertIsNone(select_supply_entry([entry], 0, HEIGHT))
        self.assertIsNone(select_supply_entry([entry], WIDTH, -1))

    def test_geometry_is_resolution_independent(self):
        for scale in (.5, 1, 2):
            with self.subTest(scale=scale):
                old, new = label('物资', .25, .60), label('物资', .75, .60)
                badge = label('未开启', .75, .65)
                for box in (old, new, badge):
                    for field in ('x', 'y', 'width', 'height'):
                        setattr(box, field, getattr(box, field) * scale)
                self.assertIs(select_supply_entry([old, new, badge], WIDTH * scale, HEIGHT * scale), old)


if __name__ == '__main__':
    unittest.main()
