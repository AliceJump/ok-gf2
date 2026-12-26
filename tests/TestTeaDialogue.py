"""Tea's timed UI transitions with real topic recognition, no game input."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.FoodStatusMixin import FoodStatusMixin
from src.tasks.TeaDialogue import TeaDialogue
from TestTeaTopicRecognition import blank, topic, WIDTH, HEIGHT


def label(name, x=.5, y=.4):
    return Box(int(x * WIDTH) - 45, int(y * HEIGHT) - 12, 90, 24, name=name)


class TeaFlow(FoodStatusMixin):
    width, height = WIDTH, HEIGHT

    def __init__(self, *, topic_delay=6., choice_accept=1, no_topics=False,
                 unskippable=False, all_read=False, hidden=True, start_verb=None):
        self.clock = SimpleNamespace(now=0.)
        self.phase = 'consume' if start_verb else 'intro'
        self.start_verb = start_verb
        self.topic_delay = topic_delay
        self.choice_accept = choice_accept
        self.no_topics = no_topics
        self.unskippable = unskippable
        self.all_read, self.hidden = all_read, hidden
        self.transition = None
        self.frame_number = 0
        self.actions = []
        self.choice_clicks = 0
        self.boxes = []
        self.overlay = None
        self.info_set = Mock()
        self.screenshot = Mock()
        self.log_error = Mock()
        self.is_adb = Mock(return_value=False)
        self.back = Mock(side_effect=AssertionError('Tea animation must not use ESC'))

    def sleep(self, seconds):
        self.clock.now += seconds

    def next_frame(self):
        self.frame_number += 1
        self.clock.now += .02
        if self.transition and self.clock.now >= self.transition[0]:
            self.phase = self.transition[1]
            self.transition = None
        self.frame = blank()
        self.boxes = []
        if self.phase == 'consume':
            self.boxes = [label(self.start_verb, .75, .8)]
        elif self.phase in ('intro', 'waiting', 'talk'):
            self.boxes = [label('自动', .88, .04)]
            if not self.unskippable:
                self.boxes += [label('跳过', .96, .04)]
            elif self.transition is None:
                self.transition = (self.clock.now + 4, 'topics' if self.phase == 'intro' else 'result')
        elif self.phase == 'topics':
            self.boxes = [label('跳过', .96, .04),
                          topic(self.frame, .14, .30, name='关于作战', color=(175, 175, 175)),
                          topic(self.frame, .72, .30, name='关于力气',
                                color=(175, 175, 175) if self.all_read else (70, 70, 70))]
            if self.hidden:
                self.boxes.append(topic(self.frame, .14, .64, name='秘密话题', color=(65, 180, 220)))
        elif self.phase == 'result':
            self.boxes = [label('饮品加成', .45, .34), label('确认', .69, .68)]
        elif self.phase == 'world':
            self.boxes = [label('Esc', .03, .08)]
        if self.overlay:
            self.boxes += [label(self.overlay)]

    def ocr(self):
        return self.boxes

    def _food_is_world(self, boxes):
        return self.phase == 'world' and not self.overlay

    def click(self, box, *, after_sleep=0):
        self.actions.append((box.name, self.clock.now, self.frame_number))
        if box.name == self.start_verb:
            self.phase = 'intro'
        elif box.name == '跳过':
            if self.phase == 'intro':
                self.phase = 'waiting'
                if not self.no_topics:
                    self.transition = (self.clock.now + self.topic_delay, 'topics')
            else:
                self.phase = 'result'
        elif box.name in ('秘密话题', '关于作战', '关于力气'):
            self.choice_clicks += 1
            if self.choice_accept is not None and self.choice_clicks >= self.choice_accept:
                self.phase = 'talk'
                if self.unskippable:
                    self.transition = (self.clock.now + 5, 'result')
        elif box.name == '确认':
            self.phase = 'world'
        self.sleep(after_sleep)

    def run(self):
        with patch('src.tasks.FoodStatusMixin.time.monotonic', side_effect=lambda: self.clock.now):
            return self._food_finish_result(is_drink=True)

    @property
    def clicks(self):
        return [event[0] for event in self.actions]


class TestTeaDialogue(unittest.TestCase):
    def test_decorated_consume_button_is_accepted_before_existing_dialogue_flow(self):
        flow = TeaFlow(start_verb="【 品尝 】'")
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ["【 品尝 】'", '跳过', '秘密话题', '跳过', '确认'])

    def test_drink_state_is_not_a_consume_button(self):
        for state in ('今日已饮用', '今日未饮用', '不可饮用'):
            with self.subTest(state=state):
                flow = TeaFlow()
                tea = TeaDialogue(flow, deadline=100)
                flow.frame = blank()
                self.assertEqual(tea.step([label(state, .75, .8)], 0), 'handled')
                self.assertEqual(flow.clicks, [])

    def test_decorated_skip_and_owned_confirmation_remain_actionable(self):
        flow = TeaFlow()
        tea = TeaDialogue(flow, deadline=100)
        with patch('src.tasks.TeaDialogue.time.monotonic', side_effect=lambda: flow.clock.now):
            self.assertEqual(tea.skip([label('【跳过动画】', .96, .04)], 0, after_topic=False), 'handled')
            result = tea.skip_confirmation([label('是否跳过本段动画？'),
                                            label("【 确认 】'", .65, .67), label('取消', .35, .67)])
        self.assertEqual(result, 'handled')
        self.assertEqual(flow.clicks, ['【跳过动画】', "【 确认 】'"])

    def test_first_skip_waits_for_topics_then_hidden_choice_before_second_skip(self):
        flow = TeaFlow(topic_delay=9)
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ['跳过', '秘密话题', '跳过', '确认'])
        self.assertGreater(flow.actions[1][1] - flow.actions[0][1], 9)
        self.assertEqual(len(set(e[2] for e in flow.actions)), len(flow.actions))

    def test_dark_unused_beats_previously_read_gray(self):
        flow = TeaFlow(hidden=False)
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ['跳过', '关于力气', '跳过', '确认'])

    def test_natural_unskippable_animation_still_selects_and_finishes(self):
        flow = TeaFlow(unskippable=True)
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ['秘密话题', '确认'])

    def test_dropped_topic_click_retries_same_option_before_any_second_skip(self):
        flow = TeaFlow(choice_accept=2)
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ['跳过', '秘密话题', '秘密话题', '跳过', '确认'])
        self.assertGreaterEqual(flow.actions[2][1] - flow.actions[1][1], 1.5)

    def test_four_unaccepted_topic_clicks_fall_back_to_daily_completion(self):
        flow = TeaFlow(choice_accept=None)
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ['跳过'] + ['秘密话题'] * 4 + ['跳过', '确认'])
        flow.info_set.assert_any_call('茶歇话题', '话题点击未确认，继续茶歇收尾')

    def test_no_topics_waits_fifteen_seconds_before_falling_back(self):
        flow = TeaFlow(no_topics=True)
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ['跳过', '跳过', '确认'])
        self.assertGreaterEqual(flow.actions[1][1] - flow.actions[0][1], 15)
        flow.info_set.assert_any_call('茶歇话题', '等待后未识别到话题，继续原茶歇流程')

    def test_all_read_topics_do_not_block_daily_or_claim_new_achievement(self):
        flow = TeaFlow(all_read=True, hidden=False)
        self.assertTrue(flow.run())
        self.assertEqual(flow.choice_clicks, 1)
        self.assertTrue(any('未确认新话题' in str(c.args) for c in flow.info_set.call_args_list))

    def test_optional_consume_verbs_before_dialogue(self):
        for verb in ('饮用', '品尝', '享用'):
            with self.subTest(verb=verb):
                flow = TeaFlow(start_verb=verb)
                self.assertTrue(flow.run())
                self.assertEqual(flow.clicks, [verb, '跳过', '秘密话题', '跳过', '确认'])

    def test_notice_payment_exit_and_unknown_confirm_block_background_choices(self):
        for title in ('系统公告', '是否退出游戏？', '支付100', '确认'):
            with self.subTest(title=title):
                flow = TeaFlow()
                flow.phase = 'topics'
                flow.overlay = title
                self.assertFalse(flow.run())
                self.assertEqual(flow.clicks, [])
                self.assertLess(flow.clock.now, 121)

    def test_cancellation_before_input_propagates_without_click(self):
        flow = TeaFlow()
        original = flow.sleep
        def sleep(seconds):
            if seconds == .01:
                raise TaskDisabledException()
            original(seconds)
        flow.sleep = sleep
        with self.assertRaises(TaskDisabledException):
            flow.run()
        self.assertEqual(flow.clicks, [])

    def test_own_skip_confirmation_is_handled_before_cancel_guard(self):
        flow = TeaFlow()
        control = TeaDialogue(flow, deadline=120)
        control.pending_skip = True
        boxes = [label('是否跳过本段动画？'), label('取消', .35, .7), label('确认', .65, .7)]
        with patch('src.tasks.TeaDialogue.time.monotonic', return_value=0):
            self.assertEqual(control.skip_confirmation(boxes), 'handled')
        self.assertEqual(flow.clicks, ['确认'])
        control.pending_skip = False
        self.assertIsNone(control.skip_confirmation(boxes))

    def test_skip_confirmation_with_cancel_button_completes_through_food_flow(self):
        flow = TeaFlow()
        capture, click = flow.next_frame, flow.click
        def next_frame():
            capture()
            if flow.phase == 'skip_confirmation':
                flow.boxes = [label('是否跳过本段动画？'), label('取消', .35, .7), label('确认', .65, .7)]
        def click_with_confirmation(box, *, after_sleep=0):
            if flow.phase == 'intro' and box.name == '跳过':
                click(box, after_sleep=after_sleep)
                flow.phase, flow.transition = 'skip_confirmation', None
            elif flow.phase == 'skip_confirmation' and box.name == '确认':
                click(box, after_sleep=after_sleep)
                flow.phase = 'waiting'
                flow.transition = (flow.clock.now + 3, 'topics')
            else:
                click(box, after_sleep=after_sleep)
        flow.next_frame, flow.click = next_frame, click_with_confirmation
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ['跳过', '确认', '秘密话题', '跳过', '确认'])

    def test_rank_changes_do_not_prevent_stable_topic_detection(self):
        flow = TeaFlow()
        flow.phase = 'topics'
        flow.hidden = False
        capture = flow.next_frame
        def next_frame():
            capture()
            if flow.phase == 'topics':
                flow.boxes = [label('跳过', .96, .04),
                              topic(flow.frame, .14, .30, name='关于作战',
                                    color=(65, 65, 65) if flow.frame_number % 2 else (85, 85, 85)),
                              topic(flow.frame, .72, .30, name='关于力气', color=(75, 75, 75))]
        flow.next_frame = next_frame
        self.assertTrue(flow.run())
        self.assertEqual(flow.choice_clicks, 1)

    def test_all_locked_topics_are_never_clicked(self):
        flow = TeaFlow()
        flow.phase = 'topics'
        capture = flow.next_frame
        def next_frame():
            capture()
            if flow.phase == 'topics':
                flow.boxes = [label('跳过', .96, .04), topic(flow.frame, .14, .30, name='未解锁话题')]
        flow.next_frame = next_frame
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ['跳过', '确认'])

    def test_flickering_topic_ocr_has_its_own_fallback_deadline(self):
        flow = TeaFlow()
        flow.phase = 'topics'
        capture = flow.next_frame
        def next_frame():
            capture()
            if flow.phase == 'topics' and flow.frame_number % 2:
                flow.boxes = [box for box in flow.boxes if box.name != '关于力气']
        flow.next_frame = next_frame
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ['跳过', '确认'])
        self.assertLess(flow.clock.now, 15)
        flow.info_set.assert_any_call('茶歇话题', '话题识别或点击未稳定，继续茶歇收尾')

    def test_deadline_expiring_before_click_does_not_send_input(self):
        flow = TeaFlow()
        flow.next_frame()
        control = TeaDialogue(flow, deadline=1)
        with patch('src.tasks.TeaDialogue.time.monotonic', return_value=2):
            self.assertEqual(control.step(flow.boxes, 0), 'failed')
        self.assertEqual(flow.clicks, [])


if __name__ == '__main__':
    unittest.main()
