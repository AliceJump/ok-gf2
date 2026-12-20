"""Official-loop behavior with simulated fresh frames; no game input."""

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import TaskDisabledException
from src.tasks.DailyTask import DailyTask
from src.tasks.PopupRecoveryMixin import PopupRecoveryMixin


def label(name, x=0.5, y=0.5):
    return Box(x * 1920 - 15, y * 1080 - 10, 30, 20, name=name)


def home():
    return [label('委托', 0.72, 0.92)]


def commission(*extra, entrance=True):
    return [label('每日订单', 0.6, 0.1),
            *([label('自主循环', 0.15, 0.9)] if entrance else []), *extra]


def loop_page(*extra, start=True):
    return [label('自主循环', 0.15, 0.1),
            *([label('开始循环', 0.2, 0.85)] if start else []), *extra]


def summary(*extra, confirm=True):
    return [label('循环结束', 0.5, 0.1),
            *([label('确认', 0.5, 0.9)] if confirm else []),
            label('调度室', 0.30, 0.30), label('96', 0.46, 0.322), *extra]


def recorded_summary(name):
    path = Path(__file__).resolve().parent / 'fixtures/auto_loop' / (name + '.ocr.json')
    rows = json.loads(path.read_text(encoding='utf-8'))
    return [label(row['text'], *row['center']) for row in rows]


class Frames:
    def __init__(self, frames, *, dismiss_end_on_confirm=True):
        self.frames = frames
        self.index = -1
        self.events = []
        self.after_ocr = None
        self.dismiss_end_on_confirm = dismiss_end_on_confirm
        self.result_closed = False
        executor = SimpleNamespace(scene=None, frame=None, method=SimpleNamespace(width=1920, height=1080),
                                   device_manager=SimpleNamespace(supported_ratio=None))
        self.task = DailyTask(executor, None)
        self.task.config = dict(self.task.default_config, **{'自主循环': True})
        for name in ('sleep', 'ensure_main', 'info_set', 'log_error', 'screenshot'):
            setattr(self.task, name, Mock())
        self.task.ensure_main.return_value = True
        self.task.next_frame = Mock(side_effect=self.next_frame)
        self.task.ocr = Mock(side_effect=self.ocr)
        self.task.click = Mock(side_effect=self.click)
        for name in ('find_feature', 'click_relative', 'send_key', 'back'):
            setattr(self.task, name, Mock(side_effect=AssertionError('Unexpected game input: ' + name)))

    def next_frame(self):
        self.index += 1

    def ocr(self, **kwargs):
        if self.index < 0:
            raise AssertionError('OCR needs a fresh frame')
        if self.after_ocr:
            self.after_ocr()
        if self.result_closed:
            return home()
        return self.frames[min(self.index, len(self.frames) - 1)]

    def click(self, box, **kwargs):
        self.events.append((self.index, box))
        if (self.dismiss_end_on_confirm and '确认' in box.name
                and (box.y + box.height / 2) / 1080 > .85):
            self.result_closed = True

    @property
    def clicked(self):
        return [box.name for _, box in self.events]


class TestAutoLoop(unittest.TestCase):
    def test_recognized_loop_entry_consumes_shared_login_probe_before_result_return(self):
        running = [label('循环进行中——', .5, .93)]
        for first in (loop_page(), running, summary()):
            with self.subTest(first=[box.name for box in first]):
                flow = Frames([first, running, summary(), summary()])
                session = {'pending': True}
                flow.task._home_login_session = session
                flow.task._home_startup_pending = True
                flow.task._home_login_pending = True
                def returned_home(**kwargs):
                    self.assertFalse(session['pending'])
                    self.assertFalse(flow.task._home_startup_pending)
                    self.assertFalse(flow.task._home_login_pending)
                    return True
                flow.task.ensure_main.side_effect = returned_home
                self.assertTrue(flow.task.auto_loop())
                flow.task.ensure_main.assert_called_once()

    def test_unknown_resume_page_does_not_consume_unattempted_login_entry(self):
        flow = Frames([[]])
        flow.task._home_login_session = session = {'pending': True}
        self.assertIsNone(flow.task.try_resume_native_loop())
        self.assertTrue(session['pending'])
        flow.task.ensure_main.assert_not_called()

    @staticmethod
    def allow_notice_recovery(flow):
        inputs = []

        def click(target, *args, **kwargs):
            if args:
                inputs.append(('blank', flow.index, target, args[0], kwargs['after_sleep']))
            else:
                flow.click(target, **kwargs)

        flow.task.click = Mock(side_effect=click)
        flow.task.back = Mock(side_effect=lambda **kwargs: inputs.append(('esc', flow.index, kwargs['after_sleep'])))
        return inputs

    def test_delayed_notice_never_exposes_background_loop_controls(self):
        notice = label('系统公告', .5, .2)
        running = [label('循环进行中', .5, .93)]
        flow = Frames([[notice, *loop_page()], [notice, *loop_page()], loop_page(),
                       [notice, *running], running, summary(), summary()])
        inputs = self.allow_notice_recovery(flow)
        self.assertTrue(flow.task.auto_loop())
        self.assertEqual(flow.clicked, ['开始循环', '确认'])
        self.assertEqual([index for index, _ in flow.events], [2, 6])
        clicks = PopupRecoveryMixin.popup_blank_clicks
        self.assertEqual([action[1] for action in inputs], [0] * clicks + [1] * clicks)
        self.assertTrue(all(action[2:] == (.995, .005, .08) for action in inputs))

    def test_notice_budget_is_shared_across_start_monitor_and_cancellation_propagates(self):
        notice = [label('游戏公告', .5, .2), *loop_page()]
        limit = PopupRecoveryMixin.popup_recovery_limit
        prefix = PopupRecoveryMixin.popup_blank_rounds
        flow = Frames([notice] * prefix + [loop_page()] + [notice] * (limit - prefix + 1))
        inputs = self.allow_notice_recovery(flow)
        self.assertFalse(flow.task.auto_loop())
        self.assertEqual(flow.clicked, ['开始循环'])
        self.assertEqual(flow.task._loop_notice_attempts, limit)
        self.assertEqual(sum(action[0] == 'blank' for action in inputs), prefix * PopupRecoveryMixin.popup_blank_clicks)
        self.assertEqual(sum(action[0] == 'esc' for action in inputs), limit - prefix)
        for method in ('click', 'back'):
            with self.subTest(cancel=method):
                flow = Frames([notice])
                self.allow_notice_recovery(flow)
                cancelled = TaskDisabledException()
                setattr(flow.task, method, Mock(side_effect=cancelled))
                with self.assertRaises(TaskDisabledException) as raised:
                    flow.task.auto_loop()
                self.assertIs(raised.exception, cancelled)
                self.assertEqual(flow.clicked, [])

    def test_notice_escape_reenters_parent_pages_without_restarting_a_started_loop(self):
        notice = [label('游戏公告', .5, .2)]
        notices = [notice] * (PopupRecoveryMixin.popup_blank_rounds + 1)
        running = [label('循环进行中', .5, .93)]
        cases = (
            ('opening', [home(), commission(), *notices, home(), commission(), loop_page(), summary(), summary()],
             ['委托', '自主循环', '委托', '自主循环', '开始循环', '确认']),
            ('monitoring', [loop_page(), *notices, home(), commission(), loop_page(), running, summary(), summary()],
             ['开始循环', '委托', '自主循环', '确认']),
            ('results', [loop_page(), summary(), *notices, home(), commission(), summary()],
             ['开始循环', '委托', '自主循环', '确认']),
        )
        for stage, frames, actions in cases:
            with self.subTest(stage=stage):
                flow = Frames(frames)
                self.allow_notice_recovery(flow)
                self.assertIs(flow.task.auto_loop(), True)
                self.assertEqual(flow.clicked, actions)
                self.assertEqual(flow.task._loop_reentries, 1)
        exit_popup = [label('是否退出游戏？'), label('确认'), label('取消', .35, .6)]
        flow = Frames([loop_page(), exit_popup, summary(), summary()])
        self.allow_notice_recovery(flow)
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['开始循环', '取消', '确认'])

    def test_notice_reentry_is_bounded_and_resume_probe_does_not_navigate(self):
        notice = [label('游戏公告', .5, .2)]
        frames = ([loop_page(start=False)] + [notice] * PopupRecoveryMixin.popup_blank_rounds
                  + [notice, home(), commission(), loop_page(start=False)] * 4)
        flow = Frames(frames)
        self.allow_notice_recovery(flow)
        self.assertIs(flow.task.auto_loop(), False)
        self.assertEqual(flow.clicked, ['委托', '自主循环'] * 3)
        self.assertEqual(flow.task._loop_reentries, 3)
        self.assertLess(flow.task.next_frame.call_count, 30)
        flow = Frames([notice] * (PopupRecoveryMixin.popup_blank_rounds + 1) + [home()])
        self.allow_notice_recovery(flow)
        self.assertIsNone(flow.task.try_resume_native_loop())
        self.assertEqual(flow.clicked, [])
        flow = Frames([loop_page(start=False)] + [notice] * (PopupRecoveryMixin.popup_blank_rounds + 1) + [home()])
        self.allow_notice_recovery(flow)
        original = flow.task.click.side_effect
        cancelled = TaskDisabledException()
        def click(target, *args, **kwargs):
            if not args:
                raise cancelled
            return original(target, *args, **kwargs)
        flow.task.click.side_effect = click
        with self.assertRaises(TaskDisabledException) as caught:
            flow.task.auto_loop()
        self.assertIs(caught.exception, cancelled)
        flow.task.screenshot.assert_not_called()

    def test_running_status_clears_pending_notice_route_without_resetting_budget(self):
        notice = [label('系统公告')]
        count = PopupRecoveryMixin.popup_blank_rounds + 1
        running = [label('循环进行中——')]
        flow = Frames([loop_page(), *([notice] * count), running, home(), commission(),
                       running, summary(), summary()])
        self.allow_notice_recovery(flow)
        self.assertTrue(flow.task.auto_loop())
        self.assertEqual(flow.clicked, ['开始循环', '确认'])
        self.assertEqual(flow.task._loop_notice_attempts, count)
        self.assertEqual(flow.task._loop_reentries, 0)

    def test_recorded_end_pages_resume_cleanup_without_starting_or_first_returning_home(self):
        for name in ('result_top', 'result_bottom', 'result_already_cycled', 'result_apostrophe_20261003'):
            with self.subTest(capture=name):
                end = recorded_summary(name)
                flow = Frames([end])
                def recover(**kwargs):
                    self.assertEqual(flow.clicked, ['确认'])
                    return True
                flow.task.ensure_main.side_effect = recover
                self.assertIs(flow.task.gongongqu(), True)
                self.assertEqual(flow.clicked, ['确认'])
                self.assertEqual(flow.events[0][0], 1, 'Confirmation must use a second fresh frame')
                flow.task.ensure_main.assert_called_once()
                flow.task.screenshot.assert_not_called()

    def test_end_title_uses_header_keyword_without_requiring_exact_ocr_label(self):
        for title in ('循环结束', '循环结束_', '循环结束＿', '循环结束—',
                      '循环结束：', '循环结束:', '—循环结束：_', '循环结束 ：',
                      "循环结束'", '循环结束’', '「循环结束」', '循 环 结 束',
                      "_循 环结束’", '循环结束（奖励已领取）', '循环结束：奖励统计'):
            with self.subTest(title=title):
                end = summary()
                end[0].name = title
                flow = Frames([end])
                self.assertIs(flow.task.auto_loop(), True)
                self.assertEqual(flow.clicked, ['确认'])
        for title in ('未循环结束', '是否循环结束', '循环结束失败',
                      '循环结束：失败', '是否：循环结束'):
            with self.subTest(title=title):
                end = summary()
                end[0].name = title
                flow = Frames([end])
                self.assertIs(flow.task.auto_loop(), False)
                self.assertEqual(flow.clicked, [])
                flow.task.ensure_main.assert_not_called()

    def test_end_title_in_result_body_is_not_a_terminal_header(self):
        end = summary()
        end[0] = label('循环结束_', 0.5, 0.4)
        flow = Frames([end])
        self.assertIs(flow.task.auto_loop(), False)
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()

    def test_confirmation_keyword_ignores_ocr_decoration_in_result_button(self):
        for name in ('确认_', '确认。', '点击确认', '确 认'):
            with self.subTest(name=name):
                end = summary()
                end[1].name = name
                flow = Frames([end])
                # Model the same known button closing even if OCR inserted a space.
                def click(box, **kwargs):
                    flow.events.append((flow.index, box))
                    flow.result_closed = True
                flow.task.click.side_effect = click
                self.assertIs(flow.task.auto_loop(), True)
                self.assertEqual(flow.clicked, [name])
                flow.task.ensure_main.assert_called_once()

    def test_current_end_title_and_confirm_do_not_require_optional_result_rows(self):
        flow = Frames([[label('循环结束_', 0.5, 0.065), label('确认', 0.51, 0.912)]])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['确认'])
        self.assertEqual(flow.events[0][0], 1)
        flow.task.ensure_main.assert_called_once()

    def test_result_rows_can_be_missing_misaligned_or_newly_added(self):
        cases = ([label('96', 0.46, 0.32)], [label('调度室', 0.3, 0.3)],
                 [label('调度室', 0.3, 0.3), label('96', 0.46, 0.7)],
                 [label('调度室', 0.1, 0.3), label('96', 0.46, 0.32)],
                 [label('新周常首领', 0.3, 0.3), label('今日已循环', .5, .3)])
        for content in cases:
            with self.subTest(content=[box.name for box in content]):
                flow = Frames([[label('循环结束_', .5, .065), label('确认', .51, .912), *content]])
                self.assertIs(flow.task.auto_loop(), True)
                self.assertEqual(flow.clicked, ['确认'])
                flow.task.ensure_main.assert_called_once()

    def test_result_explicit_claimed_status_can_replace_a_quantity(self):
        end = [label('循环结束_', .5, .065), label('契合度提升', .31, .70),
               label('契合度已领取', .51, .704), label('确认', .51, .912)]
        flow = Frames([end])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['确认'])

    def test_current_end_page_is_rechecked_before_any_confirmation(self):
        flow = Frames([recorded_summary('result_bottom'), []])
        self.assertIs(flow.task.auto_loop(), False)
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()

    def test_resumed_end_page_waits_for_bottom_confirmation(self):
        title = [label('循环结束_', .5, .065)]
        flow = Frames([title, title, recorded_summary('result_bottom')])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['确认'])
        self.assertEqual(flow.events[0][0], 2)

    def test_end_title_can_change_from_underscore_to_apostrophe_on_fresh_frame(self):
        first, next_result = summary(), summary()
        first[0].name = '循环结束_'
        next_result[0].name = "循环结束'"
        flow = Frames([first, next_result])
        self.assertIs(flow.task.try_resume_native_loop(), True)
        self.assertEqual(flow.clicked, ['确认'])
        self.assertEqual(flow.events[0][0], 1)

    def test_confirmation_can_appear_after_twelve_frames_and_one_minute(self):
        flow = Frames([summary(confirm=False)] * 72 + [summary()])
        clock = SimpleNamespace(now=0)
        flow.task.sleep.side_effect = lambda seconds: setattr(clock, 'now', clock.now + seconds)
        with patch('src.tasks.NativeLoopMixin.time.monotonic', side_effect=lambda: clock.now):
            self.assertIs(flow.task.auto_loop(), True)
        self.assertGreater(clock.now, 60)
        self.assertLess(clock.now, 120)
        self.assertEqual(flow.clicked, ['确认'])
        self.assertEqual(flow.events[0][0], 72)
        flow.task.ensure_main.assert_called_once()

    def test_missing_confirmation_uses_two_minute_budget_without_navigation(self):
        flow = Frames([summary(confirm=False)])
        clock = SimpleNamespace(now=0)
        flow.task.sleep.side_effect = lambda seconds: setattr(clock, 'now', clock.now + seconds)
        with patch('src.tasks.NativeLoopMixin.time.monotonic', side_effect=lambda: clock.now):
            self.assertIs(flow.task.auto_loop(), False)
        self.assertGreaterEqual(clock.now, 120)
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()
        flow.task.back.assert_not_called()

    def test_result_confirmation_can_succeed_after_more_than_four_dropped_clicks(self):
        flow = Frames([summary()] * 8 + [home(), home()], dismiss_end_on_confirm=False)
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['确认'] * 7)
        self.assertEqual(flow.index, 9)
        flow.task.ensure_main.assert_called_once()

    def test_local_ocr_restores_missing_title_or_confirmation_from_current_frame(self):
        for missing in ('title', 'confirm', 'both'):
            with self.subTest(missing=missing):
                end = summary()
                if missing in ('title', 'both'):
                    end[0].name = '循环结'
                if missing in ('confirm', 'both'):
                    end[1].name = '确'
                flow = Frames([summary(), end])
                observed_frames = []

                def local(task, region):
                    observed_frames.append(flow.index)
                    if flow.result_closed:
                        return []
                    if region == (.35, .02, .65, .13):
                        return [label("循环结束'", .5, .065)]
                    if region == (.38, .86, .64, .97):
                        return [label('确认', .5, .91)]
                    self.fail('Unexpected result OCR region')

                with patch('src.tasks.NativeLoopMixin.enlarged_region', side_effect=local):
                    self.assertIs(flow.task.auto_loop(), True)
                self.assertEqual(flow.clicked, ['确认'])
                self.assertEqual(flow.events[0][0], 1)
                self.assertIn(1, observed_frames)
                flow.task.ensure_main.assert_called_once()

    def test_local_confirmation_ocr_never_discards_foreground_modal_controls(self):
        for overlay in ('取消', '确定', '购买', '充值', '消耗坍塌晶条', '确认'):
            with self.subTest(overlay=overlay):
                flow = Frames([summary(label(overlay, .5, .5), confirm=False)])
                with patch('src.tasks.NativeLoopMixin.enlarged_region',
                           return_value=[label('确认', .5, .91)]):
                    self.assertIs(flow.task.auto_loop(), False)
                self.assertEqual(flow.clicked, [])
                flow.task.ensure_main.assert_not_called()

    def test_local_ocr_does_not_authorize_unrelated_button_or_misplaced_target(self):
        for local in ([label('确认', .5, .5)], [label('确定', .5, .91)],
                      [label('确认购买', .5, .91)], [label('确认', .5, .91), label('确认', .6, .91)]):
            with self.subTest(local=[box.name for box in local]):
                flow = Frames([summary(confirm=False)])
                with patch('src.tasks.NativeLoopMixin.enlarged_region', return_value=local):
                    self.assertIs(flow.task.auto_loop(), False)
                self.assertEqual(flow.clicked, [])
                flow.task.ensure_main.assert_not_called()

    def test_local_ocr_cannot_click_after_crossing_result_deadline(self):
        for missing in ('title', 'confirm'):
            with self.subTest(missing=missing):
                end = summary()
                end[0 if missing == 'title' else 1].name = '未读完整'
                flow = Frames([end])
                clock = SimpleNamespace(now=0)

                def local(task, region):
                    clock.now = 120
                    return [label('循环结束', .5, .065), label('确认', .5, .91)]

                with patch('src.tasks.NativeLoopMixin.time.monotonic', side_effect=lambda: clock.now), \
                        patch('src.tasks.NativeLoopMixin.enlarged_region', side_effect=local):
                    self.assertIs(flow.task._loop_finish_results(), False)
                self.assertEqual(flow.clicked, [])
                flow.task.ensure_main.assert_not_called()

    def test_cancellation_during_local_result_ocr_sends_no_clicks(self):
        flow = Frames([summary(confirm=False)])
        cancelled = TaskDisabledException()
        with patch('src.tasks.NativeLoopMixin.enlarged_region', side_effect=cancelled):
            with self.assertRaises(TaskDisabledException) as caught:
                flow.task._loop_finish_results()
        self.assertIs(caught.exception, cancelled)
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()
        flow.task.screenshot.assert_not_called()

    def test_result_success_requires_strict_true_navigation_confirmation(self):
        for returned in (False, None, 1, 'completed'):
            with self.subTest(returned=returned):
                flow = Frames([summary()])
                flow.task.ensure_main.return_value = returned
                self.assertIs(flow.task.auto_loop(), False)
                self.assertEqual(flow.clicked, ['确认'])
                self.assertFalse(any(args == ('自主循环', '已确认循环结束并回到主页')
                                     for args, _ in flow.task.info_set.call_args_list))

    def test_recorded_20261002_colon_title_enters_result_confirmation(self):
        end = recorded_summary('result_colon_20261002')
        self.assertEqual(end[0].name, '循环结束：')
        flow = Frames([end])
        flow.task._loop_open_page = Mock(side_effect=AssertionError('Existing result must not navigate'))
        self.assertIs(flow.task.try_resume_native_loop(), True)
        self.assertEqual(flow.clicked, ['确认'])
        self.assertEqual(flow.events[0][0], 1)
        self.assertEqual(flow.index, 3)
        flow.task.ensure_main.assert_called_once()

    def test_end_confirmation_retries_fresh_controls_then_observes_closed_page(self):
        first, second = summary(), summary()
        second[1] = label('确认', .60, .91)
        flow = Frames([first, first, second, second, second, home(), home()],
                      dismiss_end_on_confirm=False)

        def recover(**kwargs):
            self.assertEqual(flow.index, 6)
            self.assertEqual(flow.clicked, ['确认'] * 4)
            return True

        flow.task.ensure_main.side_effect = recover
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual([index for index, _ in flow.events], [1, 2, 3, 4])
        self.assertIs(flow.events[0][1], first[1])
        self.assertIs(flow.events[1][1], second[1])
        self.assertEqual([call.kwargs['after_sleep'] for call in flow.task.click.call_args_list],
                         [1.0, 1.5, 1.5, 1.5])
        flow.task.screenshot.assert_called_once_with('loop_result_unclosed_after_3_clicks')
        flow.task.ensure_main.assert_called_once()

    def test_end_confirmation_that_never_closes_retries_until_deadline(self):
        flow = Frames([summary()], dismiss_end_on_confirm=False)
        clock = SimpleNamespace(now=0)
        flow.task.sleep.side_effect = lambda seconds: setattr(clock, 'now', clock.now + seconds)

        def click(box, **kwargs):
            flow.click(box, **kwargs)
            clock.now += kwargs.get('after_sleep', 0)

        flow.task.click.side_effect = click
        with patch('src.tasks.NativeLoopMixin.time.monotonic', side_effect=lambda: clock.now):
            self.assertIs(flow.task.auto_loop(), False)
        self.assertGreater(len(flow.clicked), 4)
        self.assertTrue(all(name == '确认' for name in flow.clicked))
        self.assertGreaterEqual(clock.now, 120)
        self.assertLess(clock.now, 122)
        flow.task.ensure_main.assert_not_called()
        flow.task.back.assert_not_called()
        self.assertEqual([call.args[0] for call in flow.task.screenshot.call_args_list],
                         ['loop_result_unclosed_after_3_clicks', 'daily_自主循环_failed'])

    def test_stalled_result_recovers_input_once_then_uses_a_new_frame(self):
        end, moved = summary(), summary()
        moved[1] = label('确认', .60, .91)
        flow = Frames([end] * 5 + [moved, home(), home()], dismiss_end_on_confirm=False)
        recover = Mock(return_value=True)
        flow.task.executor.interaction = SimpleNamespace(recover_stalled_menu=recover)
        self.assertIs(flow.task.auto_loop(), True)
        recover.assert_called_once_with()
        self.assertEqual([index for index, _ in flow.events], [1, 2, 3, 5])
        self.assertIs(flow.events[-1][1], moved[1])
        flow.task.screenshot.assert_called_once_with('loop_result_unclosed_after_3_clicks')

    def test_input_recovery_does_not_renew_result_budget_or_repeat_reset(self):
        flow = Frames([summary()], dismiss_end_on_confirm=False)
        recover = Mock(return_value=True)
        flow.task.executor.interaction = SimpleNamespace(recover_stalled_menu=recover)
        clock = SimpleNamespace(now=0)
        flow.task.sleep.side_effect = lambda seconds: setattr(clock, 'now', clock.now + seconds)

        def click(box, **kwargs):
            flow.click(box, **kwargs)
            clock.now += kwargs.get('after_sleep', 0)

        flow.task.click.side_effect = click
        with patch('src.tasks.NativeLoopMixin.time.monotonic', side_effect=lambda: clock.now):
            self.assertIs(flow.task.auto_loop(), False)
        recover.assert_called_once_with()
        self.assertGreaterEqual(clock.now, 120)
        self.assertLess(clock.now, 122)
        flow.task.ensure_main.assert_not_called()

    def test_input_recovery_cannot_click_through_returned_running_overlay(self):
        end = summary()
        flow = Frames([end] * 4 + [[label('循环进行中——'), *end]], dismiss_end_on_confirm=False)
        recover = Mock(return_value=True)
        flow.task.executor.interaction = SimpleNamespace(recover_stalled_menu=recover)
        self.assertIsNone(flow.task._loop_finish_results())
        recover.assert_called_once_with()
        self.assertEqual(len(flow.clicked), 3)
        flow.task.ensure_main.assert_not_called()

    def test_input_recovery_failure_or_cancellation_never_clicks_again(self):
        for mode in ('failed', 'cancelled'):
            with self.subTest(mode=mode):
                flow = Frames([summary()], dismiss_end_on_confirm=False)
                cancelled = TaskDisabledException()
                recover = Mock(return_value=False, side_effect=cancelled if mode == 'cancelled' else None)
                flow.task.executor.interaction = SimpleNamespace(recover_stalled_menu=recover)
                if mode == 'cancelled':
                    with self.assertRaises(TaskDisabledException) as caught:
                        flow.task.auto_loop()
                    self.assertIs(caught.exception, cancelled)
                else:
                    self.assertIs(flow.task.auto_loop(), False)
                recover.assert_called_once_with()
                self.assertEqual(len(flow.clicked), 3)
                flow.task.ensure_main.assert_not_called()

    def test_header_ocr_gap_after_confirm_does_not_authorize_navigation(self):
        end = summary()
        flow = Frames([end, end, [end[1]], [end[1]], end, home(), home()],
                      dismiss_end_on_confirm=False)
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual([index for index, _ in flow.events], [1, 4])
        self.assertEqual(flow.index, 6)
        flow.task.ensure_main.assert_called_once()

    def test_running_overlay_after_confirmation_returns_to_read_only_monitoring(self):
        end = summary()
        running = [label('循环进行中——'), *end]
        flow = Frames([end, end, running, running, end, end, home(), home()],
                      dismiss_end_on_confirm=False)
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual([index for index, _ in flow.events], [1, 5])
        self.assertEqual(flow.index, 7)
        flow.task.ensure_main.assert_called_once()
        flow.task.back.assert_not_called()

    def test_end_confirmation_retries_share_one_two_minute_deadline(self):
        flow = Frames([summary()], dismiss_end_on_confirm=False)
        clock = SimpleNamespace(now=0)
        flow.after_ocr = lambda: setattr(clock, 'now', clock.now + 40)
        with patch('src.tasks.NativeLoopMixin.time.monotonic', side_effect=lambda: clock.now):
            self.assertIs(flow.task._loop_finish_results(), False)
        self.assertEqual(clock.now, 120)
        self.assertEqual(flow.clicked, ['确认'] * 2)
        flow.task.ensure_main.assert_not_called()
        self.assertIn('结果确认超时', flow.task.log_error.call_args.args[0])

    def test_cancellation_before_result_retry_sends_no_more_clicks(self):
        flow = Frames([summary()], dismiss_end_on_confirm=False)
        cancelled = TaskDisabledException()

        def cancel_before_retry(*args):
            if flow.index == 2:
                raise cancelled

        flow.task.sleep.side_effect = cancel_before_retry
        with self.assertRaises(TaskDisabledException) as caught:
            flow.task.auto_loop()
        self.assertIs(caught.exception, cancelled)
        self.assertEqual(flow.clicked, ['确认'])
        flow.task.ensure_main.assert_not_called()
        flow.task.screenshot.assert_not_called()

    def test_unknown_confirm_in_center_does_not_close_end_results(self):
        end = summary(confirm=False) + [label('确认', .5, .5)]
        flow = Frames([end])
        self.assertIs(flow.task.auto_loop(), False)
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()

    def test_resuming_running_loop_never_uses_background_start_or_unrelated_confirmation(self):
        for indicator in ('循环进行中', '循环进行中一', '循环进行中一—'):
            with self.subTest(indicator=indicator):
                running = loop_page(label(indicator, .5, .93))
                other_confirm = loop_page(label('确认', .5, .5))
                end = recorded_summary('result_bottom')
                flow = Frames([running, other_confirm, [], end, end])
                self.assertIs(flow.task.auto_loop(), True)
                self.assertEqual(flow.clicked, ['确认'])
                self.assertEqual(flow.events[0][0], 4)
                flow.task.ensure_main.assert_called_once()

    def test_running_indicator_seen_after_page_title_prevents_late_restart(self):
        end = recorded_summary('result_top')
        flow = Frames([loop_page(start=False), loop_page(label('循环进行中一_', .5, .93)), end, end])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['确认'])

    def test_long_boss_fight_exceeds_old_time_and_frame_limits_then_finishes(self):
        for entry in ('auto_loop', 'try_resume_native_loop'):
            with self.subTest(entry=entry):
                running = recorded_summary('running_boss')
                end = recorded_summary('result_colon_20261002')
                flow = Frames([running] * 750 + [end, end])
                clock = SimpleNamespace(now=0)
                flow.after_ocr = lambda: setattr(clock, 'now', clock.now + 3)
                with patch('src.tasks.NativeLoopMixin.time.monotonic', side_effect=lambda: clock.now):
                    self.assertIs(getattr(flow.task, entry)(), True)
                self.assertGreater(clock.now, 2200)
                self.assertEqual(flow.clicked, ['确认'])
                self.assertEqual(flow.events[0][0], 751)
                flow.task.ensure_main.assert_called_once()
                flow.task.screenshot.assert_not_called()

    def test_running_marker_anywhere_in_screen_or_merged_text_prevents_input(self):
        for x, y, text in ((.1, .1, '循环进行中——'), (.8, .5, '循环 进行中＿'),
                           (.9, .9, '循环进行中——停止循环')):
            with self.subTest(marker=text):
                running = [label(text, x, y), *summary(), label('系统公告')]
                flow = Frames([running, running, summary(), summary()])
                self.assertTrue(flow.task.auto_loop())
                self.assertEqual(flow.clicked, ['确认'])
                self.assertEqual(flow.events[0][0], 3)
                flow.task.back.assert_not_called()
                self.assertEqual(flow.task._loop_notice_attempts, 0)

    def test_lost_status_budget_resets_only_on_valid_running_frame(self):
        running = [label('循环进行中', .5, .93)]
        clock = SimpleNamespace(now=0)
        flow = Frames([running] * 750 + [[]] * 599 + [running] + [[]] * 599 + [summary(), summary()])
        with patch('src.tasks.NativeLoopMixin.time.monotonic', side_effect=lambda: clock.now):
            self.assertTrue(flow.task.auto_loop())
        self.assertEqual(flow.clicked, ['确认'])
        flow = Frames([running] * 750 + [[]])
        with patch('src.tasks.NativeLoopMixin.time.monotonic', return_value=0):
            self.assertFalse(flow.task.auto_loop())
        self.assertEqual(flow.task.next_frame.call_count, 1350)
        self.assertEqual(flow.clicked, [])

    def test_lost_status_timeout_is_measured_since_last_running_frame(self):
        flow = Frames([[label('循环进行中')], []])
        clock = SimpleNamespace(now=0)
        flow.task.sleep.side_effect = lambda seconds: setattr(clock, 'now', clock.now + 150)
        with patch('src.tasks.NativeLoopMixin.time.monotonic', side_effect=lambda: clock.now):
            self.assertFalse(flow.task.auto_loop())
        self.assertLess(flow.task.next_frame.call_count, 10)
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()

    def test_long_running_loop_still_responds_to_cancellation(self):
        flow = Frames([[label('循环进行中——')]])
        cancelled = TaskDisabledException()
        def cancel_after_long_wait(*args):
            if flow.index >= 750:
                raise cancelled
        flow.task.sleep.side_effect = cancel_after_long_wait
        with self.assertRaises(TaskDisabledException) as caught:
            flow.task.auto_loop()
        self.assertIs(caught.exception, cancelled)
        self.assertEqual(flow.clicked, [])
        flow.task.screenshot.assert_not_called()

    def test_confirmed_stall_reports_failure_without_leaving_game_loop(self):
        flow = Frames([[label('循环进行中——')]])
        with patch('src.tasks.NativeLoopMixin.NativeLoopProgressTracker') as tracker_class:
            tracker = tracker_class.return_value
            tracker.due.return_value = True
            tracker.observe.return_value = True
            tracker.evidence = {'elapsed': 300, 'sample_count': 6}
            self.assertFalse(flow.task.auto_loop())
        self.assertEqual(flow.clicked, [])
        flow.task.back.assert_not_called()
        flow.task.ensure_main.assert_not_called()
        flow.task.screenshot.assert_called_once_with('daily_自主循环_failed')

    def test_transient_unknown_screen_resets_stall_evidence(self):
        running = [label('循环进行中——')]
        flow = Frames([running, running, [], running, summary(), summary()])
        with patch('src.tasks.NativeLoopMixin.NativeLoopProgressTracker') as tracker_class:
            tracker = tracker_class.return_value
            tracker.due.return_value = True
            tracker.observe.return_value = False
            self.assertTrue(flow.task.auto_loop())
            self.assertEqual(tracker.observe.call_count, 2)
            self.assertEqual(tracker.reset.call_count, 2)
        self.assertEqual(flow.clicked, ['确认'])

    def test_running_overlay_during_result_recheck_resumes_waiting(self):
        running = [label('循环进行中——'), *summary()]
        flow = Frames([summary(), running, running, summary(), summary()])
        self.assertTrue(flow.task.auto_loop())
        self.assertEqual(flow.clicked, ['确认'])
        self.assertEqual(flow.events[0][0], 4)

    def test_result_with_an_additional_center_confirmation_is_not_clicked(self):
        flow = Frames([summary(label('确认', .5, .5))])
        self.assertFalse(flow.task.auto_loop())
        self.assertEqual(flow.clicked, [])

    def test_legacy_diagnostic_entry_is_a_thin_wrapper(self):
        for result in (True, False, None):
            with self.subTest(result=result):
                flow = Frames([])
                flow.task.auto_loop = Mock(return_value=result)
                self.assertIs(flow.task.gongongqu(), result)
                flow.task.auto_loop.assert_called_once_with()
                flow.task.next_frame.assert_not_called()
                flow.task.ensure_main.assert_not_called()
                self.assertEqual(flow.clicked, [])

    def test_daily_steps_enter_official_loop_immediately_after_activity_floor(self):
        flow = Frames([])
        steps = flow.task.daily_steps()
        names = [name for name, _ in steps]
        self.assertEqual(names[names.index('活动层') + 1], '自主循环')
        self.assertEqual(dict(steps)['自主循环'], flow.task.auto_loop)
        self.assertNotIn('公共区/调度室', names)

    def test_disabled_loop_does_not_read_navigate_or_change_config(self):
        flow = Frames([])
        flow.task.config['自主循环'] = False
        before = dict(flow.task.config)
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.task.config, before)
        flow.task.next_frame.assert_not_called()
        flow.task.ensure_main.assert_not_called()
        flow.task.info_set.assert_called_once_with('自主循环', '按配置跳过')
        self.assertEqual(flow.clicked, [])

    def test_current_loop_page_starts_without_recovering_home_or_opening_sorting(self):
        first = loop_page(label('任务排序', 0.8, 0.8))
        flow = Frames([first, [], summary(), summary()])
        before = dict(flow.task.config)
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['开始循环', '确认'])
        self.assertIs(flow.events[0][1], first[1])
        self.assertEqual(flow.task.config, before)
        flow.task.ensure_main.assert_called_once()

    def test_current_commission_page_opens_loop_without_recovering_home(self):
        flow = Frames([commission(), loop_page(), summary(), summary()])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['自主循环', '开始循环', '确认'])
        flow.task.ensure_main.assert_called_once()

    def test_home_commission_header_and_buttons_can_fade_in_separately(self):
        flow = Frames([home(), [], commission(entrance=False), commission(entrance=False),
                       commission(), loop_page(start=False), [], loop_page(), summary(), summary()])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['委托', '自主循环', '开始循环', '确认'])
        flow.task.ensure_main.assert_called_once()

    def test_unknown_initial_page_recovers_home_once(self):
        flow = Frames([[], [], [], [], home(), commission(), loop_page(), summary(), summary()])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.task.ensure_main.call_count, 2)
        self.assertEqual(flow.clicked, ['委托', '自主循环', '开始循环', '确认'])

    def test_unknown_initial_page_has_a_bounded_recovery(self):
        flow = Frames([[]])
        self.assertIs(flow.task.auto_loop(), False)
        flow.task.ensure_main.assert_called_once()
        self.assertEqual(flow.clicked, [])
        self.assertLessEqual(flow.task.next_frame.call_count, 40)

    def test_initial_title_waits_for_start_without_leaving_loop(self):
        flow = Frames([loop_page(start=False), [], loop_page(start=False),
                       loop_page(), summary(), summary()])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['开始循环', '确认'])
        flow.task.ensure_main.assert_called_once()

    def test_visible_first_use_sorting_is_confirmed_once_without_touching_queue(self):
        sorting = loop_page(label('确认排序', 0.2, 0.85), label('调度室', 0.4, 0.3), start=False)
        flow = Frames([sorting, sorting, [], loop_page(), summary(), summary()])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['确认排序', '开始循环', '确认'])
        flow.task.ensure_main.assert_called_once()

    def test_unchanged_sorting_is_not_clicked_twice_or_called_successful(self):
        flow = Frames([loop_page(label('确认排序', 0.2, 0.85), start=False)])
        self.assertIs(flow.task.auto_loop(), False)
        self.assertEqual(flow.clicked, ['确认排序'])
        flow.task.ensure_main.assert_not_called()
        self.assertLessEqual(flow.task.next_frame.call_count, 20)

    def test_visible_start_without_title_can_be_used_directly(self):
        flow = Frames([[label('开始循环', 0.2, 0.85)], summary(), summary()])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['开始循环', '确认'])
        flow.task.ensure_main.assert_called_once()

    def test_repeated_home_or_commission_page_has_four_bounded_attempts(self):
        for frame, expected in ((home(), ['委托'] * 4), (commission(), ['自主循环'] * 4)):
            with self.subTest(expected=expected):
                flow = Frames([frame])
                self.assertIs(flow.task.auto_loop(), False)
                self.assertEqual(flow.clicked, expected)
                self.assertLessEqual(flow.task.next_frame.call_count, 40)

    def test_missing_commission_entrance_does_not_recover_home_or_click_other_cards(self):
        flow = Frames([commission(label('前往', 0.2, 0.6), entrance=False)])
        self.assertIs(flow.task.auto_loop(), False)
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()

    def test_ambiguous_start_or_entrance_never_chooses_first(self):
        for frame in (loop_page(label('开始循环', 0.3, 0.85)),
                      commission(label('自主循环', 0.3, 0.9))):
            with self.subTest(labels=[box.name for box in frame]):
                flow = Frames([frame])
                self.assertIs(flow.task.auto_loop(), False)
                self.assertEqual(flow.clicked, [])
                flow.task.ensure_main.assert_not_called()

    def test_unknown_overlay_blocks_background_inputs(self):
        for overlay in ('确认', '确定', '取消', '点击空白处关闭', '获得道具'):
            for frame in (loop_page(label(overlay)), commission(label(overlay)), [label(overlay)]):
                with self.subTest(overlay=overlay, labels=[box.name for box in frame]):
                    flow = Frames([frame])
                    self.assertIs(flow.task.auto_loop(), False)
                    self.assertEqual(flow.clicked, [])
                    flow.task.ensure_main.assert_not_called()

    def test_start_button_in_unknown_region_is_not_clicked(self):
        flow = Frames([[label('开始循环', 0.8, 0.1)]])
        self.assertIs(flow.task.auto_loop(), False)
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()

    def test_initial_confirmation_is_not_terminal_confirmation(self):
        confirm = loop_page(label('确认', 0.5, 0.5), label('取消', 0.3, 0.5), start=False)
        end = summary()
        flow = Frames([loop_page(), confirm, confirm, [], end, end])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['开始循环', '确认', '确认'])
        self.assertIs(flow.events[-1][1], end[1])

    def test_consumption_confirmation_is_not_clicked(self):
        for warning in ('坍塌晶条', '购买', '充值'):
            with self.subTest(warning=warning):
                modal = loop_page(label('确认'), label(warning, 0.5, 0.4), start=False)
                flow = Frames([loop_page(), modal])
                self.assertIs(flow.task.auto_loop(), False)
                self.assertEqual(flow.clicked, ['开始循环'])

    def test_unrelated_confirm_during_loop_is_not_clicked(self):
        flow = Frames([loop_page(), [label('确认')], summary(), summary()])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['开始循环', '确认'])

    def test_running_loop_does_not_send_dispatch_or_combat_inputs(self):
        running = [label(name) for name in ('领取', '再次派遣', '调度收益', '资源生产', '收取',
                                          '开始作战', '任务完成', '继续前进')]
        flow = Frames([loop_page(), running, running, summary(), summary()])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['开始循环', '确认'])

    def test_end_without_confirmation_or_disappeared_summary_is_not_success(self):
        for tail in ([summary(confirm=False)], [summary(confirm=False), []],
                     [summary(label('确认', 0.6, 0.9))], [summary(label('获得道具'))]):
            with self.subTest(tail=len(tail)):
                flow = Frames([loop_page()] + tail)
                self.assertIs(flow.task.auto_loop(), False)
                self.assertEqual(flow.clicked, ['开始循环'])
                flow.task.ensure_main.assert_not_called()

    def test_end_confirmation_can_fade_in_after_title(self):
        flow = Frames([loop_page(), summary(confirm=False), summary(confirm=False), summary()])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['开始循环', '确认'])

    def test_end_consumption_overlay_is_not_confirmed(self):
        flow = Frames([loop_page(), summary(), summary(label('购买'))])
        self.assertIs(flow.task.auto_loop(), False)
        self.assertEqual(flow.clicked, ['开始循环'])

    def test_never_ending_loop_is_bounded_without_restarting(self):
        for running in (None, [], loop_page()):
            with self.subTest(running=running):
                flow = Frames([loop_page(), running])
                self.assertIs(flow.task.auto_loop(), False)
                self.assertEqual(flow.clicked, ['开始循环'])
                self.assertLessEqual(flow.task.next_frame.call_count, 601)

    def test_deadline_crossed_during_ocr_prevents_click(self):
        flow = Frames([loop_page()])
        clock = SimpleNamespace(now=0)
        flow.after_ocr = lambda: setattr(clock, 'now', 661)
        with patch('src.tasks.DailyTask.time.monotonic', side_effect=lambda: clock.now):
            self.assertIs(flow.task.auto_loop(), False)
        self.assertEqual(flow.clicked, [])

    def test_expired_deadline_prevents_capture_and_click(self):
        flow = Frames([loop_page()])
        with patch('src.tasks.DailyTask.time.monotonic', return_value=5):
            self.assertIsNone(flow.task._loop_read_screen(5))
            self.assertIs(flow.task._loop_click_unique(loop_page(), '开始循环', 5), False)
        flow.task.next_frame.assert_not_called()
        self.assertEqual(flow.clicked, [])

    def test_cancellation_propagates_without_failure_screenshot(self):
        for method in ('gongongqu', 'auto_loop'):
            with self.subTest(method=method):
                flow = Frames([loop_page()])
                error = TaskDisabledException()
                flow.task.next_frame.side_effect = error
                with self.assertRaises(TaskDisabledException) as caught:
                    getattr(flow.task, method)()
                self.assertIs(caught.exception, error)
                flow.task.screenshot.assert_not_called()

    def test_cancellation_while_loop_runs_propagates_without_further_input(self):
        flow = Frames([loop_page()])
        flow.task.sleep.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            flow.task.auto_loop()
        self.assertEqual(flow.clicked, ['开始循环'])
        flow.task.screenshot.assert_not_called()

    def test_recovery_error_after_loop_is_not_swallowed(self):
        flow = Frames([loop_page(), summary(), summary()])
        flow.task.ensure_main.side_effect = RuntimeError('home failure')
        with self.assertRaisesRegex(RuntimeError, 'home failure'):
            flow.task.auto_loop()

    def test_deadline_crossed_during_final_recovery_is_not_success(self):
        flow = Frames([loop_page(), summary(), summary()])
        clock = SimpleNamespace(now=0)
        flow.task.ensure_main.side_effect = lambda **kw: setattr(clock, 'now', 661)
        with patch('src.tasks.DailyTask.time.monotonic', side_effect=lambda: clock.now):
            self.assertIs(flow.task.auto_loop(), False)


if __name__ == '__main__':
    unittest.main()
