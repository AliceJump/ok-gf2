"""Multiple supply entries through the real navigation and sweep state machine.

The locked initial/turning chapter overview is recorded OCR. Renamed chapters,
extra buttons, dates and AF-2-* labels are explicitly synthetic scenarios;
the sweep still uses the recorded white-star and selected-stage image strips.
No game input or real second-chapter sweep is performed by these tests.
"""

import unittest

from ok.task.exceptions import FinishedException, TaskDisabledException

from TestActivitySupply import SupplyFrames, event, home, label, screen, stages
from TestActivitySupplySynapse import (
    HEIGHT, WIDTH, SynapseFlow, capture, full_sequence, synthetic_zero,
)


LEFT_CHAPTER = '旅程上册'
RIGHT_CHAPTER = '黎明后记'


def chapter_overview(*, dates=None, closed=()):
    """Keep the real event identity and replace only its chapter cards."""
    overview = capture('event')
    overview.boxes = [box for box in overview.boxes
                      if box.y < HEIGHT * .10 or box.name in ('静默突触', '突触网络')]
    for index, (name, x) in enumerate(((LEFT_CHAPTER, .17), (RIGHT_CHAPTER, .73))):
        overview.boxes += [label(name, x, .87), label('剧情0%物资100%', x, .91)]
        if dates:
            overview.boxes.append(label(dates[index], x, .94))
        if index in closed:
            overview.boxes.append(label('未开启', x + .06, .87))
    return overview


def rename_chapter(frame, name, *, number=2):
    for boxes in (frame.boxes, *frame.crops.values()):
        for box in boxes:
            box.name = box.name.replace('静默突触·初篇', name)
            box.name = box.name.replace('AF-1-', f'AF-{number}-').replace('AS-1-', f'AS-{number}-')
    return frame


def zero_ticket_chapter_flow(overview, selected):
    return SynapseFlow([capture('home'), overview,
                        rename_chapter(capture('chapter'), selected),
                        rename_chapter(synthetic_zero(), selected)])


def mode_buttons(name, *, dates=None, closed=()):
    entries = [label(name, .28, .72), label(name, .72, .72)]
    boxes = list(entries)
    for index, x in enumerate((.28, .72)):
        if dates:
            boxes.append(label(dates[index], x, .78))
        if index in closed:
            boxes.append(label('未开放', x, .68))
    return entries, boxes


def ordinary_mode_flow(*, dates=None, closed=()):
    entries, buttons = mode_buttons('物资模式', dates=dates, closed=closed)
    boxes, _ = event()
    overview = screen([box for box in boxes if box.name != '物资模式'] + buttons)
    return SupplyFrames([home(), overview, stages(balance='0')]), entries


def chapter_mode_flow(*, dates=None, closed=()):
    entries, buttons = mode_buttons('物资', dates=dates, closed=closed)
    chapter = capture('chapter')
    chapter.boxes += buttons
    # These synthetic buttons replace the recorded lower-right tab; leave no
    # unrelated third open entry in its crop when both replacements are shut.
    chapter.crops['tabs'] = []
    return SynapseFlow([capture('home'), capture('event'), chapter, synthetic_zero()]), entries


class TestActivitySupplyEntryFlow(unittest.TestCase):
    def test_recorded_locked_turning_chapter_falls_back_to_initial_chapter(self):
        frames = full_sequence()
        self.assertIn('静默突触·转篇', [box.name for box in frames[1].boxes])
        self.assertTrue(any(box.name == '未开启' and .70 < box.x / WIDTH < .75
                            for box in frames[1].boxes))
        flow = SynapseFlow(frames)
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks, ['静默突触', '静默突触·初篇', '物资', 'AF-1-5',
                                       '自律', (.65, .517), '确认', '点击空白处关闭'])
        flow.screenshot.assert_any_call('activity_supply_zero_tickets')

    def test_arbitrary_chapter_names_use_newer_date_over_right_hand_position(self):
        flow = zero_ticket_chapter_flow(
            chapter_overview(dates=('10.01-11.03', '09.22-11.03')), LEFT_CHAPTER)
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks, ['静默突触', LEFT_CHAPTER, '物资'])
        self.assertNotIn(RIGHT_CHAPTER, flow.clicks)

    def test_undated_arbitrary_chapters_select_rightmost_open_entry(self):
        flow = zero_ticket_chapter_flow(chapter_overview(), RIGHT_CHAPTER)
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks, ['静默突触', RIGHT_CHAPTER, '物资'])

    def test_newest_closed_chapter_falls_back_to_previous_open_entry(self):
        flow = zero_ticket_chapter_flow(
            chapter_overview(dates=('09.22-11.03', '10.01-11.03'), closed=(1,)), LEFT_CHAPTER)
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks, ['静默突触', LEFT_CHAPTER, '物资'])

    def test_all_closed_entries_do_not_click_chapter_or_supply_buttons(self):
        chapter_cards = SynapseFlow([capture('home'), chapter_overview(closed=(0, 1))])
        ordinary, _ = ordinary_mode_flow(closed=(0, 1))
        inner, _ = chapter_mode_flow(closed=(0, 1))
        # Hold the observed closed page; a later scripted frame cannot imply
        # successful entry when no eligible button was clicked.
        ordinary.frames = ordinary.frames[:2]
        inner.frames = inner.frames[:3]
        for name, flow, expected in (
                ('chapters', chapter_cards, ['静默突触']),
                ('ordinary modes', ordinary, ['金翅雀与橄榄枝']),
                ('chapter modes', inner, ['静默突触', '静默突触·初篇'])):
            with self.subTest(layout=name):
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.clicks, expected)

    def test_wrong_chapter_after_entry_never_authorizes_its_mode_or_stages(self):
        for wrong_page in ('chapter', 'list'):
            with self.subTest(page=wrong_page):
                frames = [capture('home'), chapter_overview()]
                if wrong_page == 'list':
                    frames.append(rename_chapter(capture('chapter'), RIGHT_CHAPTER))
                frames.append(rename_chapter(capture(wrong_page), LEFT_CHAPTER))
                flow = SynapseFlow(frames)
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.clicks, ['静默突触', RIGHT_CHAPTER]
                                 + (['物资'] if wrong_page == 'list' else []))
                self.assertNotIn('AF-2-5', flow.clicks)
                self.assertNotIn('确认', flow.clicks)

    def test_ordinary_activity_multiple_supply_buttons_honor_dates_position_and_closed_badges(self):
        for dates, closed, chosen in (
                (('10.01-11.03', '09.22-11.03'), (), 0),
                (None, (), 1),
                (('09.22-11.03', '10.01-11.03'), (1,), 0)):
            with self.subTest(dates=dates, closed=closed):
                flow, entries = ordinary_mode_flow(dates=dates, closed=closed)
                self.assertIs(flow.run(), True)
                self.assertEqual(flow.clicks, ['金翅雀与橄榄枝', '物资模式'])
                self.assertIs(flow.task.click.call_args_list[1].args[0], entries[chosen])

    def test_chapter_multiple_supply_buttons_honor_dates_position_and_closed_badges(self):
        for dates, closed, chosen in (
                (('10.01-11.03', '09.22-11.03'), (), 0),
                (None, (), 1),
                (('09.22-11.03', '10.01-11.03'), (1,), 0)):
            with self.subTest(dates=dates, closed=closed):
                flow, entries = chapter_mode_flow(dates=dates, closed=closed)
                self.assertIs(flow.run(), True)
                self.assertEqual(flow.clicks, ['静默突触', '静默突触·初篇', '物资'])
                self.assertIs(flow.click.call_args_list[2].args[0], entries[chosen])
                self.assertNotIn((2, 'tabs'), flow.crop_reads)

    def test_supply_explanation_does_not_block_cropped_real_chapter_button(self):
        chapter = capture('chapter')
        chapter.boxes.append(label('物资说明', .70, .50))
        flow = SynapseFlow([capture('home'), capture('event'), chapter, synthetic_zero()])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks, ['静默突触', '静默突触·初篇', '物资'])
        self.assertIn((2, 'tabs'), flow.crop_reads)
        self.assertIs(flow.click.call_args_list[2].args[0],
                      next(box for box in chapter.crops['tabs'] if box.name == '物资'))

    def test_newer_renamed_chapter_af_2_stages_complete_reward_and_zero_balance(self):
        frames = full_sequence()
        frames[1] = chapter_overview(dates=('09.22-11.03', '10.01-11.03'))
        for frame in frames[2:]:
            rename_chapter(frame, RIGHT_CHAPTER)
        flow = SynapseFlow(frames)
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks, ['静默突触', RIGHT_CHAPTER, '物资', 'AF-2-5',
                                       '自律', (.65, .517), '确认', '点击空白处关闭'])
        self.assertEqual([index for index, text in flow.events if text == '确认'], [7])
        flow.info_set.assert_any_call('活动自律次数', 3)
        flow.info_set.assert_any_call('活动自律', '已使用现有活动票并确认余额0')
        flow.back.assert_called_once()
        for evidence in ('activity_supply_rewards', 'activity_supply_zero_tickets'):
            flow.screenshot.assert_any_call(evidence)

    def test_cancellation_before_new_entry_click_propagates_without_later_inputs(self):
        for exception_type in (TaskDisabledException, FinishedException):
            for kind in ('chapter', 'ordinary'):
                with self.subTest(exception=exception_type.__name__, layout=kind):
                    flow = (zero_ticket_chapter_flow(chapter_overview(), RIGHT_CHAPTER)
                            if kind == 'chapter' else ordinary_mode_flow()[0])
                    task = flow if kind == 'chapter' else flow.task
                    cancelled = exception_type()

                    def checkpoint(seconds):
                        if seconds == .01 and flow.index == 1:
                            raise cancelled

                    task.sleep.side_effect = checkpoint
                    with self.assertRaises(exception_type) as raised:
                        flow.run()
                    self.assertIs(raised.exception, cancelled)
                    self.assertEqual(flow.clicks, ['静默突触' if kind == 'chapter' else '金翅雀与橄榄枝'])
                    task.back.assert_not_called()
                    task.ensure_main.assert_called_once()


if __name__ == '__main__':
    unittest.main()
