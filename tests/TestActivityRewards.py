"""Leisure rewards from recorded icon crops and fresh simulated OCR frames."""

from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.ActivityRewardMixin import ActivityRewardMixin
from TestFoodStatus import StatusFrames, recorded_hud


WIDTH, HEIGHT = 1918, 1053


def label(name, x, y):
    return Box(x * WIDTH - 15, y * HEIGHT - 10, 30, 20, name=name)


def world():
    return [label('Esc', .028, .09), label('F1', .635, .092),
            label('F2', .705, .092), label('F3', .756, .092)]


def overlay():
    return world() + [label('逸趣事件', .20, .179), label('宜居值', .28, .18),
                      label('栽培', .362, .179)]


def page(*extra, progress='400/400', claim=None):
    boxes = overlay() + [label('?逸趣导算进度', .213, .257),
                         label('今日逸趣值', .446, .266), label('0/100', .815, .267)]
    if progress is not None:
        boxes += [label(progress, .358, .255)]
    boxes += [label(str(number), .197, y) for number, y in
              ((80, .413), (160, .504), (240, .595), (320, .687), (400, .782))]
    if claim:
        boxes += [label(claim, .27, .83)]
    return boxes + list(extra)


def popup(*, title='获得道具', close='点击空白处关闭'):
    return ([label(title, .5, .108)] if title else []) + ([label(close, .5, .90)] if close else [])


def claimed_image():
    path = Path(__file__).resolve().parents[1] / 'assets/images/daily_status/leisure_claimed_rewards.png'
    crop = cv2.imread(str(path))
    if crop is None:
        raise AssertionError('Missing recorded leisure rewards crop')
    frame = np.full((HEIGHT, WIDTH, 3), 45, dtype=np.uint8)
    frame[395:863, 485:740] = crop
    return frame


class RewardFrames(ActivityRewardMixin):
    width, height = WIDTH, HEIGHT

    def __init__(self, screens, image=None):
        self.screens = screens
        self.index = -1
        self.frame = claimed_image() if image is None else image
        self.events = []
        self.next_frame = Mock(side_effect=self.advance)
        self.ocr = Mock(side_effect=self.read)
        self.click = Mock(side_effect=lambda box, **kw: self.events.append(('click', box.name)))
        self.send_key = Mock(side_effect=lambda key, **kw: self.events.append(('key', key)))
        for name in ('sleep', 'info_set', 'log_error', 'screenshot', 'back'):
            setattr(self, name, Mock())

    def advance(self):
        self.index += 1

    def read(self, **kwargs):
        if self.index < 0:
            raise AssertionError('OCR requires a fresh frame')
        if 'frame' in kwargs:
            return []
        return self.screens[min(self.index, len(self.screens) - 1)]

    def run(self):
        return self.collect_activity_leisure_rewards()


class TestActivityRewards(unittest.TestCase):
    def test_fixed_page_claim_and_reward_labels_allow_ocr_decoration(self):
        populated = page(claim="【一键 领取】'")
        for box in populated:
            if box.name in ('逸趣事件', '?逸趣导算进度', '今日逸趣值'):
                box.name = '【 ' + box.name + ' 】'
        flow = RewardFrames([populated, popup(title="获得道具'", close='【点击空白处关闭】'), page()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.events, [('click', "【一键 领取】'"), ('click', '【点击空白处关闭】')])

    def test_claim_status_text_is_not_a_claim_control(self):
        for text in ('已领取', '未领取', '不可领取', '领取完成', '【一键领取已领取】'):
            with self.subTest(text=text):
                flow = RewardFrames([page(claim=text)])
                self.assertTrue(flow.run())
                self.assertEqual(flow.events, [])

    def test_real_task_world_plant_labels_open_f2_then_claim_without_reentry(self):
        floating = world() + [label('绿意栽培', .66, .63), label('种植', .70, .68)]
        frame = cv2.resize(recorded_hud('after_tea'), (WIDTH, HEIGHT))
        flow = StatusFrames([floating, floating, overlay(), page(claim='领取'),
                             popup(), page(), page()], image=frame, repeat=1)
        flow.task.ensure_main = Mock(side_effect=AssertionError('No home reentry for world labels'))
        flow.task.info_set = Mock()
        self.assertTrue(flow.task.collect_activity_leisure_rewards())
        flow.task.send_key.assert_called_once_with('f2', after_sleep=.4)
        self.assertEqual([call.args[0].name for call in flow.task.click.call_args_list],
                         ['逸趣事件', '领取', '点击空白处关闭'])
        flow.task.back.assert_called_once_with(after_sleep=.4)
        flow.task.ensure_main.assert_not_called()

    def test_real_task_panel_or_notice_cannot_reopen_f2_through_clear_hud(self):
        frame = cv2.resize(recorded_hud('after_tea'), (WIDTH, HEIGHT))
        for boxes in (world() + [label('今日逸趣值', .45, .27)],
                      overlay() + [label('系统公告', .5, .2)],
                      page(claim='领取') + [label('系统公告', .5, .2)],
                      world() + [label('确认', .65, .68)]):
            with self.subTest(labels=[box.name for box in boxes]):
                flow = StatusFrames([boxes], image=frame)
                flow.task.info_set = Mock()
                self.assertFalse(flow.task._leisure_is_world(boxes))
                self.assertFalse(flow.task.collect_activity_leisure_rewards())
                flow.task.send_key.assert_not_called()
                flow.task.click.assert_not_called()

    def test_already_claimed_checks_are_positive_evidence_without_claim_button(self):
        flow = RewardFrames([page()])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.events, [])
        self.assertEqual(flow.next_frame.call_count, 5)
        flow.back.assert_called_once_with(after_sleep=.4)
        flow.screenshot.assert_called_once_with('activity_leisure_no_pending_rewards')

    def test_world_opens_f2_and_explicitly_selects_event_tab(self):
        flow = RewardFrames([world(), world(), overlay(), page(), page()])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.events, [('key', 'f2'), ('click', '逸趣事件')])

    def test_event_tab_retries_when_first_click_is_swallowed(self):
        flow = RewardFrames([overlay(), overlay(), page()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.events, [('click', '逸趣事件')] * 2)
        self.assertEqual([call.kwargs['after_sleep'] for call in flow.click.call_args_list], [.4, 1.5])

    def test_event_tab_clicks_stop_after_four_failed_attempts(self):
        flow = RewardFrames([overlay()])
        self.assertFalse(flow.run())
        self.assertEqual(flow.events, [('click', '逸趣事件')] * 4)
        flow.back.assert_not_called()

    def test_f2_can_retry_if_the_game_stays_on_stable_world(self):
        flow = RewardFrames([world()] * 6 + [overlay(), page(), page()])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.events, [('key', 'f2'), ('key', 'f2'), ('click', '逸趣事件')])

    def test_f2_retries_are_bounded(self):
        flow = RewardFrames([world()])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [('key', 'f2')] * 3)
        self.assertLessEqual(flow.next_frame.call_count, flow.leisure_max_frames)

    def test_partial_overlay_prevents_repeated_f2_even_if_hotkeys_remain(self):
        partial = world() + [label('宜居度可提升', .28, .13)]
        flow = RewardFrames([world(), world(), partial, world()])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [('key', 'f2')])

    def test_menu_and_buttons_can_fade_in_on_separate_frames(self):
        partial = world() + [label('逸趣事件', .20, .179)]
        flow = RewardFrames([world(), world(), partial, overlay(), overlay(), page(), page()])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.events, [('key', 'f2'), ('click', '逸趣事件'), ('click', '逸趣事件')])

    def test_unknown_page_never_toggles_f2_or_claims(self):
        for boxes in ([], None, [label('F2', .705, .092)],
                      [label('一键领取', .27, .83)], [label('逸趣', .20, .179)]):
            with self.subTest(boxes=boxes):
                flow = RewardFrames([boxes])
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.events, [])

    def test_reward_is_claimed_once_then_popup_and_green_checks_are_verified(self):
        for button in ('一键领取', '键领取', '领取'):
            with self.subTest(button=button):
                flow = RewardFrames([overlay(), page(claim=button), popup(), page(), page()])
                self.assertIs(flow.run(), True)
                self.assertEqual(flow.events, [('click', '逸趣事件'), ('click', button),
                                               ('click', '点击空白处关闭')])

    def test_missing_popup_after_claim_is_not_success(self):
        flow = RewardFrames([overlay(), page(claim='一键领取'), page()])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [('click', '逸趣事件'), ('click', '一键领取')])

    def test_empty_page_after_reward_is_not_success(self):
        flow = RewardFrames([overlay(), page(claim='一键领取'), popup(), []])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [('click', '逸趣事件'), ('click', '一键领取'),
                                      ('click', '点击空白处关闭')])

    def test_persistent_claim_button_retries_four_times_then_reports_failure(self):
        flow = RewardFrames([overlay(), page(claim='一键领取')])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [('click', '逸趣事件')] + [('click', '一键领取')] * 4)
        flow.back.assert_not_called()

    def test_dropped_claim_click_is_retried_until_reward_feedback(self):
        flow = RewardFrames([page(claim='一键领取'), page(claim='一键领取'), popup(), page()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.events, [('click', '一键领取')] * 2 + [('click', '点击空白处关闭')])
        self.assertEqual([call.kwargs['after_sleep'] for call in flow.click.call_args_list], [1.0, 1.5, .4])

    def test_remaining_claim_after_first_reward_popup_is_processed(self):
        flow = RewardFrames([page(claim='一键领取'), popup(), page(claim='领取'), popup(), page()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.events, [('click', '一键领取'), ('click', '点击空白处关闭'),
                                       ('click', '领取'), ('click', '点击空白处关闭')])

    def test_each_earned_tier_claims_immediately_without_full_progress_or_daily_total(self):
        for progress in (80, 160, 240, 320, 340):
            for today in ('0/100', '100/100'):
                with self.subTest(progress=progress, today=today):
                    def tier_page(claim=None):
                        boxes = [box for box in page(progress=f'{progress}/400', claim=claim)
                                 if box.name != '0/100']
                        return boxes + [label(today, .815, .267)]
                    flow = RewardFrames([tier_page('一键领取'), popup(), tier_page('领取'),
                                         popup(), tier_page()],
                                        image=np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8))
                    flow._leisure_claimed_progress = Mock(
                        side_effect=AssertionError('Green checks must not gate a visible claim'))
                    click_frames = []
                    flow.click.side_effect = lambda box, **_: click_frames.append((flow.index, box.name))
                    self.assertTrue(flow.run())
                    self.assertEqual(click_frames, [(0, '一键领取'), (1, '点击空白处关闭'),
                                                    (2, '领取'), (3, '点击空白处关闭')])
                    flow._leisure_claimed_progress.assert_not_called()
                    flow.back.assert_called_once_with(after_sleep=.4)

    def test_second_claim_requires_its_own_reward_feedback(self):
        flow = RewardFrames([page(claim='一键领取'), popup(), page(claim='领取'), page()])
        self.assertFalse(flow.run())
        flow.back.assert_not_called()

    def test_claim_button_appearing_after_two_empty_frames_is_not_skipped(self):
        flow = RewardFrames([page(), page(), page(), page(claim='一键领取'), popup(), page()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.events, [('click', '一键领取'), ('click', '点击空白处关闭')])

    def test_post_reward_delayed_remaining_claim_is_not_skipped(self):
        flow = RewardFrames([page(claim='一键领取'), popup(), page(), page(), page(),
                             page(claim='领取'), popup(), page()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.events, [('click', '一键领取'), ('click', '点击空白处关闭'),
                                       ('click', '领取'), ('click', '点击空白处关闭')])

    def test_unknown_frame_interrupts_empty_page_stability(self):
        flow = RewardFrames([page()] * 4 + [[]] + [page()] * 4 + [[]])
        self.assertFalse(flow.run())
        flow.back.assert_not_called()

    def test_local_ocr_recovers_user_reported_button_position_without_fullscreen_text(self):
        # Synthetic OCR omission scenario; (424, 660) / (1493, 822) was
        # transcribed from the user's new Lv50/340 screenshot. This is not
        # recorded OCR and is not the separate 14:38 Lv60/390 log state.
        target = label('一键领取', 424 / 1493, 660 / 822)
        flow = RewardFrames([page(progress='340/400'), popup(), page(progress='340/400')])
        original_read = flow.read
        crops = []
        left, top = round(.15 * WIDTH), round(.73 * HEIGHT)
        def read_current_frame(**kwargs):
            if 'frame' not in kwargs:
                return original_read()
            crops.append(kwargs['frame'])
            if flow.index == 0:
                return [Box((target.x - left) * 2, (target.y - top) * 2,
                            target.width * 2, target.height * 2, name=target.name)]
            return []
        flow.ocr.side_effect = read_current_frame
        self.assertTrue(flow.run())
        self.assertEqual(flow.events, [('click', '一键领取'), ('click', '点击空白处关闭')])
        claimed_box = flow.click.call_args_list[0].args[0]
        self.assertAlmostEqual(claimed_box.x, target.x)
        self.assertAlmostEqual(claimed_box.y, target.y)
        self.assertEqual(crops[0].shape[:2],
                         (2 * (round(.89 * HEIGHT) - top), 2 * (round(.39 * WIDTH) - left)))

    def test_unknown_pages_and_visible_claims_do_not_request_local_ocr(self):
        for screen in ([], world(), overlay(), [label('一键领取', .284, .803)],
                       page(claim='一键领取'), page(label('确认', .65, .68)),
                       page(label('系统公告', .5, .2)), page() + popup()):
            with self.subTest(text=[box.name for box in screen]):
                flow = RewardFrames([screen])
                with patch('src.tasks.ActivityRewardMixin.enlarged_region') as local:
                    self.assertIs(flow._leisure_observation(screen), screen)
                    local.assert_not_called()

    def test_local_ocr_keeps_distinct_claims_ambiguous(self):
        flow = RewardFrames([page()])
        candidates = [label('一键领取', .20, .80), label('一键领取', .34, .80)]
        with patch('src.tasks.ActivityRewardMixin.enlarged_region', return_value=candidates):
            self.assertFalse(flow.run())
        self.assertEqual(flow.events, [])
        flow.back.assert_not_called()

    def test_local_ocr_deduplicates_same_control_without_erasing_warnings(self):
        original = page(label('消耗', .30, .78))
        target = label('一键领取', .284, .803)
        flow = RewardFrames([original])
        local = [target, target, label('支付', .28, .85)]
        with patch('src.tasks.ActivityRewardMixin.enlarged_region', return_value=local):
            observed = flow._leisure_observation(original)
        self.assertIn(original[-1], observed)
        self.assertEqual([box.name for box in observed].count('一键领取'), 1)
        self.assertIn('支付', [box.name for box in observed])

    def test_local_ocr_payment_or_popup_text_blocks_background_claim(self):
        for text in ('支付', '确认', '是否消耗50', '公告', '售价6元', '获得奖励'):
            with self.subTest(text=text):
                flow = RewardFrames([page()])
                local = [label('一键领取', .284, .803), label(text, .28, .84)]
                with patch('src.tasks.ActivityRewardMixin.enlarged_region', return_value=local):
                    self.assertFalse(flow.run())
                self.assertEqual(flow.events, [])
                flow.back.assert_not_called()

    def test_timeout_in_local_ocr_prevents_claim_input(self):
        flow = RewardFrames([page()])
        clock = [0]
        def expire_in_crop(*_):
            clock[0] = 61
            return [label('一键领取', .284, .803)]
        with patch('src.tasks.ActivityRewardMixin.time.monotonic', side_effect=lambda: clock[0]), \
                patch('src.tasks.ActivityRewardMixin.enlarged_region', side_effect=expire_in_crop):
            self.assertFalse(flow.run())
        self.assertEqual(flow.events, [])

    def test_cancellation_in_local_ocr_propagates_without_input(self):
        flow = RewardFrames([page()])
        with patch('src.tasks.ActivityRewardMixin.enlarged_region', side_effect=TaskDisabledException()):
            with self.assertRaises(TaskDisabledException):
                flow.run()
        self.assertEqual(flow.events, [])
        flow.screenshot.assert_not_called()

    def test_progress_change_restarts_empty_page_stability(self):
        flow = RewardFrames([page(progress='390/400')] * 4 + [page()] * 4 + [[]])
        self.assertFalse(flow.run())
        flow.back.assert_not_called()

    def test_claim_result_close_is_bounded_and_does_not_click_background(self):
        flow = RewardFrames([overlay(), page(claim='一键领取'), popup() + page(claim='一键领取')])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events.count(('click', '一键领取')), 1)
        self.assertEqual(flow.events.count(('click', '点击空白处关闭')), 3)

    def test_unrelated_or_incomplete_reward_overlay_blocks_background_controls(self):
        for modal in (popup(), popup(title=None), popup(close=None),
                      [label('确认', .5, .5)], [label('菜品档案', .5, .2)]):
            with self.subTest(modal=[box.name for box in modal]):
                flow = RewardFrames([page(claim='一键领取') + modal])
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.events, [])

    def test_ambiguous_claim_or_event_tab_is_not_clicked(self):
        ambiguous_page = page(label('一键领取', .3, .83), claim='一键领取')
        flow = RewardFrames([overlay(), ambiguous_page])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [('click', '逸趣事件')])
        flow = RewardFrames([page(label('逸趣事件', .21, .179))])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [])

    def test_stable_daily_page_without_claim_closes_without_checking_green_marks(self):
        frame = np.full((HEIGHT, WIDTH, 3), 45, dtype=np.uint8)
        flow = RewardFrames([page()], image=frame)
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.events, [])
        flow.back.assert_called_once_with(after_sleep=.4)

    def test_one_missing_check_prevents_all_claimed_status(self):
        frame = claimed_image()
        frame[803:843, 677:717] = 45
        flow = RewardFrames([page()], image=frame)
        self.assertIsNone(flow._leisure_claimed_progress(page()))

    def test_green_squares_and_grayscale_check_shapes_are_not_claimed_marks(self):
        for mode in ('green', 'gray'):
            with self.subTest(mode=mode):
                frame = claimed_image()
                if mode == 'green':
                    frame[416:456, 591:631] = (0, 220, 0)
                else:
                    frame = cv2.cvtColor(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
                flow = RewardFrames([page()], image=frame)
                self.assertIsNone(flow._leisure_claimed_progress(page()))

    def test_claimed_state_requires_correct_progress_page_and_all_milestone_rows(self):
        for missing in ('逸趣事件', '?逸趣导算进度', '今日逸趣值', '400/400', '80', '160', '240', '320', '400'):
            with self.subTest(missing=missing):
                boxes = [box for box in page() if box.name != missing]
                flow = RewardFrames([boxes])
                self.assertIsNone(flow._leisure_claimed_progress(boxes))

    def test_progress_counter_cannot_be_guessed_from_daily_counter(self):
        for progress in (None, '401/400', '400/500', '0/100'):
            with self.subTest(progress=progress):
                flow = RewardFrames([page(progress=progress)])
                self.assertIsNone(flow._leisure_claimed_progress(page(progress=progress)))

    def test_duplicate_progress_counter_is_unknown(self):
        boxes = page(label('400/400', .36, .265))
        flow = RewardFrames([boxes])
        self.assertIsNone(flow._leisure_claimed_progress(boxes))

    def test_future_unearned_tiers_do_not_need_claim_marks(self):
        frame = claimed_image()
        frame[485:, :] = 45
        flow = RewardFrames([page(progress='100/400')], image=frame)
        self.assertEqual(flow._leisure_claimed_progress(page(progress='100/400')), 100)
        self.assertIs(flow.run(), True)

    def test_zero_progress_is_positive_evidence_no_tier_is_earned(self):
        flow = RewardFrames([page(progress='0/400')], image=np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8))
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.events, [])
        flow.back.assert_called_once_with(after_sleep=.4)

    def test_a_single_complete_frame_followed_by_unknown_does_not_pass(self):
        flow = RewardFrames([overlay(), page(), []])
        self.assertIs(flow.run(), False)

    def test_scaled_recorded_checks_are_recognized(self):
        flow = RewardFrames([page()], image=cv2.resize(claimed_image(), (1534, 842)))
        self.assertEqual(flow._leisure_claimed_progress(page()), 400)

    def test_cancellation_propagates_without_failure_screenshot(self):
        flow = RewardFrames([page()])
        flow.next_frame.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            flow.run()
        flow.screenshot.assert_not_called()
        self.assertEqual(flow.events, [])

    def test_cancellation_during_reward_wait_does_not_repeat_claim(self):
        flow = RewardFrames([overlay(), page(claim='一键领取')])
        def cancel_after_claim(_):
            if ('click', '一键领取') in flow.events:
                raise TaskDisabledException()
        flow.sleep.side_effect = cancel_after_claim
        with self.assertRaises(TaskDisabledException):
            flow.run()
        self.assertEqual(flow.events, [('click', '逸趣事件'), ('click', '一键领取')])
        self.assertNotIn(('activity_leisure_failed',), [call.args for call in flow.screenshot.call_args_list])

    def test_cancellation_before_retry_does_not_send_the_next_claim(self):
        flow = RewardFrames([page(claim='一键领取')])
        checks = [0]
        def cancel_second_input(seconds):
            if seconds == .01:
                checks[0] += 1
                if checks[0] == 2:
                    raise TaskDisabledException()
        flow.sleep.side_effect = cancel_second_input
        with self.assertRaises(TaskDisabledException):
            flow.run()
        self.assertEqual(flow.events, [('click', '一键领取')])

    def test_deadline_before_retry_prevents_the_next_claim(self):
        flow = RewardFrames([page(claim='一键领取')])
        clock = [0]
        def expire_second_input(seconds):
            if seconds == .01 and flow.events:
                clock[0] = 61
        flow.sleep.side_effect = expire_second_input
        with patch('src.tasks.ActivityRewardMixin.time.monotonic', side_effect=lambda: clock[0]):
            self.assertFalse(flow.run())
        self.assertEqual(flow.events, [('click', '一键领取')])

    def test_deadline_after_ocr_prevents_input(self):
        flow = RewardFrames([page()])
        clock = [0]
        flow.ocr.side_effect = lambda: (clock.__setitem__(0, 61), page())[1]
        with patch('src.tasks.ActivityRewardMixin.time.monotonic', side_effect=lambda: clock[0]):
            self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [])

    def test_deadline_before_capture_prevents_capture(self):
        flow = RewardFrames([page()])
        with patch('src.tasks.ActivityRewardMixin.time.monotonic', side_effect=[0, 61]):
            self.assertIs(flow.run(), False)
        flow.next_frame.assert_not_called()
        self.assertEqual(flow.events, [])


if __name__ == '__main__':
    unittest.main()
