"""Bounded guild / frontline flows with synthetic UI; never send game input."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok.task.exceptions import TaskDisabledException

from src.tasks.DailyTask import DailyTask


def label(text, zone="bottom_right"):
    return SimpleNamespace(name=text, zone=zone)


def screen(*labels):
    return [label(value) if isinstance(value, str) else value for value in labels]


def front(counter="2/2"):
    return screen(label(counter, "counter"), label("攻坚战", "top_right"))


def guild_page():
    return screen("要务", "补给", "尘烟前线")


class GuildFrames:
    _daily_step_failed = DailyTask._daily_step_failed

    def __init__(self, frames, *, enabled=True, combat=True):
        self.frames = frames
        self.index = self.refreshes = 0
        self.actions = []
        self.config = {"尘烟": enabled}
        self.box = SimpleNamespace(_group="group", bottom_right="bottom_right", top_right="top_right")
        self.box_of_screen = Mock(return_value="counter")
        self.info_set = Mock()
        self.log_info = Mock()
        self.log_error = Mock()
        self.screenshot = Mock()
        self.ensure_main = Mock()
        self.sleep = Mock()
        self.chenyan = Mock(return_value=True)
        self.auto_battle = Mock(side_effect=lambda **kw: self.battle(combat))
        self.choose_chenyan = Mock(side_effect=lambda tickets: self.battle(combat))

    @property
    def current(self):
        return self.frames[min(self.index, len(self.frames) - 1)]

    def next_frame(self):
        self.refreshes += 1
        return self.current

    def ocr(self, *, frame):
        if frame is not self.current:
            raise AssertionError("stale capture")
        return frame

    def wait_ocr(self, match, box=None, **_):
        return [item for item in self.current
                if (box is None or item.zone == box) and match.search(item.name)]

    def click(self, item, **_):
        self.actions.append(item.name)
        self.index += 1

    def back(self, **_):
        self.actions.append("back")
        self.index += 1

    def battle(self, result):
        self.actions.append("battle")
        self.index += 1
        return result

    def run_guild(self):
        return DailyTask.guild(self)

    def run_front(self):
        return DailyTask.chenyan(self)


def guild_claim_screens():
    return [screen(label("班组", "group")), guild_page(), screen("每日要务已完成"),
            guild_page(), screen("补给", "领取全部"), screen("获得道具", "点击空白处关闭"),
            screen("补给", "领取全部"), guild_page()]


def frontline_screens(*counters):
    frames = [guild_page(), front(counters[0])]
    for counter in counters[1:]:
        frames += [screen("开始作战"), screen("选择编队"), front(counter)]
    return frames + [guild_page()]


class TestGuild(unittest.TestCase):
    def test_completed_errand_and_claim_reward_return_true(self):
        flow = GuildFrames(guild_claim_screens())
        self.assertIs(flow.run_guild(), True)
        self.assertEqual(flow.actions, ["班组", "要务", "back", "补给", "领取全部", "点击空白处关闭", "back"])
        flow.auto_battle.assert_not_called()
        flow.chenyan.assert_called_once()
        flow.ensure_main.assert_called_once_with()

    def test_errand_requires_battle_success_and_explicit_daily_completion(self):
        frames = guild_claim_screens()
        frames[2:3] = [screen("开始作战"), screen("战斗中"), screen("每日要务已完成")]
        flow = GuildFrames(frames)
        self.assertIs(flow.run_guild(), True)
        flow.auto_battle.assert_called_once_with(end_match="每日要务已完成", end_box="bottom_right")
        self.assertEqual(flow.actions.count("开始作战"), 1)

    def test_empty_initial_or_errand_ocr_never_indexes_none(self):
        for frames in ([screen()], [screen(label("班组", "group")), screen()],
                       [screen(label("班组", "group")), guild_page(), screen()]):
            with self.subTest(frames=frames):
                flow = GuildFrames(frames)
                self.assertIs(flow.run_guild(), False)
                flow.auto_battle.assert_not_called()
                flow.ensure_main.assert_not_called()

    def test_not_joined_is_explicit_failure_without_application(self):
        flow = GuildFrames([screen(label("班组", "group")), screen("一键申请", "创建班组")])
        self.assertIs(flow.run_guild(), False)
        self.assertEqual(flow.actions, ["班组"])

    def test_daily_completion_does_not_depend_on_ocr_order(self):
        frames = guild_claim_screens()
        frames[2] = screen("开始作战", "每日要务已完成")
        flow = GuildFrames(frames)
        self.assertIs(flow.run_guild(), True)
        flow.auto_battle.assert_not_called()

    def test_failed_or_unconfirmed_combat_does_not_run_frontline(self):
        for result in (False, None):
            with self.subTest(result=result):
                flow = GuildFrames([screen(label("班组", "group")), guild_page(),
                                    screen("开始作战"), screen("战斗中"), screen("每日要务已完成")], combat=result)
                self.assertIs(flow.run_guild(), False)
                flow.chenyan.assert_not_called()

    def test_returning_start_button_without_daily_completion_is_failure(self):
        flow = GuildFrames([screen(label("班组", "group")), guild_page(), screen("开始作战"),
                            screen("战斗中"), screen("开始作战")])
        self.assertIs(flow.run_guild(), False)
        flow.chenyan.assert_not_called()
        self.assertEqual(flow.actions.count("开始作战"), 1)

    def test_frontline_failure_stops_before_supplies(self):
        flow = GuildFrames(guild_claim_screens())
        flow.chenyan.return_value = False
        self.assertIs(flow.run_guild(), False)
        self.assertNotIn("补给", flow.actions)

    def test_explicit_empty_supply_state_is_success(self):
        frames = guild_claim_screens()[:4] + [screen("补给", "暂无可领取补给"), guild_page()]
        flow = GuildFrames(frames)
        self.assertIs(flow.run_guild(), True)
        self.assertNotIn("领取全部", flow.actions)

    def test_missing_claim_button_does_not_mean_all_collected(self):
        flow = GuildFrames(guild_claim_screens()[:4] + [screen("补给")])
        self.assertIs(flow.run_guild(), False)
        self.assertNotIn("领取全部", flow.actions)

    def test_claim_without_reward_cannot_succeed_or_repeat(self):
        flow = GuildFrames(guild_claim_screens()[:5] + [screen("补给", "领取全部")])
        self.assertIs(flow.run_guild(), False)
        self.assertEqual(flow.actions.count("领取全部"), 1)

    def test_unrelated_popup_is_not_claim_result(self):
        flow = GuildFrames(guild_claim_screens()[:5] + [screen("提示", "点击空白处关闭")])
        self.assertIs(flow.run_guild(), False)
        self.assertNotIn("点击空白处关闭", flow.actions)

    def test_unknown_confirmation_blocks_background_supply_claim(self):
        for control in ("确认", "确定", "取消", "购买"):
            with self.subTest(control=control):
                flow = GuildFrames(guild_claim_screens()[:4] + [screen("补给", "领取全部", control)])
                self.assertIs(flow.run_guild(), False)
                self.assertNotIn("领取全部", flow.actions)

    def test_reward_covering_supply_page_cannot_succeed_or_repeat_close(self):
        popup = screen("获得道具", "点击空白处关闭", "补给", "领取全部")
        flow = GuildFrames(guild_claim_screens()[:5] + [popup, popup])
        self.assertIs(flow.run_guild(), False)
        self.assertEqual(flow.actions.count("点击空白处关闭"), 1)
        self.assertLess(flow.refreshes, 30)

    def test_cancellation_and_battle_errors_propagate(self):
        for error in (TaskDisabledException(), RuntimeError("战斗失败")):
            with self.subTest(error=type(error)):
                flow = GuildFrames([screen(label("班组", "group")), guild_page(), screen("开始作战")])
                flow.auto_battle.side_effect = error
                with self.assertRaises(type(error)) as raised:
                    flow.run_guild()
                self.assertIs(raised.exception, error)


class TestFrontline(unittest.TestCase):
    def test_disabled_switch_skips_without_capture_or_navigation(self):
        flow = GuildFrames([screen()], enabled=False)
        self.assertIs(flow.run_front(), True)
        self.assertEqual(flow.refreshes, 0)
        self.assertEqual(flow.actions, [])

    def test_zero_tickets_returns_without_starting_battle(self):
        flow = GuildFrames(frontline_screens("0/2"))
        self.assertIs(flow.run_front(), True)
        self.assertEqual(flow.actions, ["尘烟前线", "back"])
        flow.choose_chenyan.assert_not_called()

    def test_two_tickets_keep_existing_team_selection_arguments(self):
        flow = GuildFrames(frontline_screens("2/2", "1/2", "0/2"))
        self.assertIs(flow.run_front(), True)
        self.assertEqual([call.args[0] for call in flow.choose_chenyan.call_args_list], [2, 1])
        self.assertEqual(flow.actions.count("开始作战"), 2)

    def test_current_ticket_balance_is_never_replaced_with_two(self):
        flow = GuildFrames(frontline_screens("1/2", "0/2"))
        self.assertIs(flow.run_front(), True)
        flow.choose_chenyan.assert_called_once_with(1)

    def test_invalid_missing_and_ambiguous_initial_counters_do_not_start(self):
        counters = [[], [label("3/2", "counter")], [label("0/0", "counter")],
                    [label("0/2abc", "counter")], [label("-1/2", "counter")],
                    [label("2/2", "counter"), label("1/2", "counter")]]
        for boxes in counters:
            with self.subTest(counter=[box.name for box in boxes]):
                flow = GuildFrames([guild_page(), boxes + screen(label("攻坚战", "top_right"))])
                self.assertIs(flow.run_front(), False)
                self.assertEqual(flow.actions, ["尘烟前线"])
                flow.choose_chenyan.assert_not_called()

    def test_same_increased_or_changed_capacity_stops_after_one_battle(self):
        for before, after in (("2/2", "2/2"), ("1/2", "2/2"), ("2/2", "1/3")):
            with self.subTest(after=after):
                flow = GuildFrames(frontline_screens(before, after))
                self.assertIs(flow.run_front(), False)
                self.assertEqual(flow.choose_chenyan.call_count, 1)
                self.assertNotIn("back", flow.actions)

    def test_missing_post_battle_count_stops_without_index_error(self):
        flow = GuildFrames(frontline_screens("2/2", "未知"))
        self.assertIs(flow.run_front(), False)
        flow.choose_chenyan.assert_called_once_with(2)

    def test_defeat_or_unconfirmed_result_is_not_success_even_if_ticket_dropped(self):
        for result in (None, False):
            with self.subTest(result=result):
                flow = GuildFrames(frontline_screens("1/2", "0/2"), combat=result)
                self.assertIs(flow.run_front(), False)
                self.assertNotIn("back", flow.actions)

    def test_round_cap_does_not_spend_beyond_observed_balance(self):
        flow = GuildFrames(frontline_screens(*(f"{count}/11" for count in range(11, 0, -1))))
        self.assertIs(flow.run_front(), False)
        self.assertEqual(flow.choose_chenyan.call_count, 10)
        self.assertEqual(flow.choose_chenyan.call_args.args, (2,))

    def test_counter_must_be_in_original_narrow_ticket_region(self):
        flow = GuildFrames([guild_page(), screen(label("2/2", "top_right"), label("攻坚战", "top_right"))])
        self.assertIs(flow.run_front(), False)
        flow.box_of_screen.assert_called_once_with(0.89, 0.01, 0.99, 0.1)
        flow.choose_chenyan.assert_not_called()

    def test_expired_total_deadline_performs_no_action(self):
        flow = GuildFrames([guild_page()])
        with patch("src.tasks.DailyTask.time.monotonic", side_effect=[0, 1801]):
            self.assertIs(flow.run_front(), False)
        self.assertEqual(flow.actions, [])
        self.assertEqual(flow.refreshes, 0)

    def test_zero_balance_without_return_to_guild_is_failure(self):
        frames = frontline_screens("0/2")
        frames[-1] = screen()
        flow = GuildFrames(frames)
        self.assertIs(flow.run_front(), False)

    def test_frontline_cancellation_propagates_unchanged(self):
        flow = GuildFrames(frontline_screens("1/2", "0/2"))
        stopped = TaskDisabledException()
        flow.choose_chenyan.side_effect = stopped
        with self.assertRaises(TaskDisabledException) as raised:
            flow.run_front()
        self.assertIs(raised.exception, stopped)


if __name__ == "__main__":
    unittest.main()
