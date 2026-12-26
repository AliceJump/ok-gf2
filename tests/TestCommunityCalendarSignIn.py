from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, call, patch

from src.tasks.CommunityClient import CommunityMixin
from src.tasks.DailyTask import DailyTask
from src.tasks.daily.CommunityTask import (
    CommunityTask,
    mask_community_account,
    parse_community_accounts,
)
from src.tasks.daily.DailyRoutineTask import DailyRoutineTask

EXPECTED_LOGIN_BODY = {
    "account_name": "dAEh-x8mjMkixHvsCV1Zj_fiitolGsTRI_ocbPRDkdE",
    "passwd": "Ri0vaei1oyw4OyiGjv84hSWXfanshjQ2kHukspDk-tgjCqM8K5RfBLo0h8REO3mb",
    "source": "mail",
}


def calendar(signed=False, count=0, length=3):
    return {"today_signed": signed, "signed_count": count, "days": [{"day": i + 1} for i in range(length)]}


def record(normal, limited=None, day="2026-12-15"):
    return {"Code": "0", "data": {"normal": normal, "limited": limited, "now_time": f"{day} 12:00:00"}}


class Client(CommunityMixin):
    def __init__(self):
        self.request_json = MagicMock()
        self.log_info = MagicMock()


class TestCommunityCalendarSignIn(unittest.TestCase):
    def setUp(self):
        self.client = Client()

    def assert_actions(self, *actions):
        self.assertEqual(
            self.client.request_json.call_args_list,
            [
                call(
                    "POST",
                    f"{self.client.BASE_API}/community/task/{action}",
                    {
                        **self.client.COMMON_HEADERS,
                        "Authorization": "fixture-token",
                        "Content-Type": "application/json",
                    },
                    {},
                )
                for action in actions
            ],
        )

    def test_one_claim_confirms_both_calendars(self):
        self.client.request_json.side_effect = [
            record(calendar(), {"detail": calendar()}),
            {"Code": 0},
            record(calendar(True, 1), {"detail": calendar(True, 1)}),
        ]
        self.assertTrue(self.client.sign_in("fixture-token"))
        self.assert_actions("sign_in_record", "common_sign_in", "sign_in_record")
        self.client.log_info.assert_any_call("官网每日签到成功：已核对官网记录")
        self.client.log_info.assert_any_call("限时签到成功：已核对官网记录")

    def test_limited_still_claims_after_normal_already_signed(self):
        self.client.request_json.side_effect = [
            record(calendar(True, 1), calendar()),
            {"Code": 0},
            record(calendar(True, 1), calendar(True, 1)),
        ]
        self.assertTrue(self.client.sign_in("fixture-token"))
        self.assert_actions("sign_in_record", "common_sign_in", "sign_in_record")

    def test_already_signed_does_not_claim_twice(self):
        self.client.request_json.return_value = record(calendar(True, 1), calendar(True, 1))
        self.assertTrue(self.client.sign_in("fixture-token"))
        self.assert_actions("sign_in_record")

    def test_exhausted_and_unavailable_calendars_do_not_claim(self):
        self.client.request_json.return_value = record(calendar(False, 3), {"detail": None})
        self.assertTrue(self.client.sign_in("fixture-token"))
        self.assert_actions("sign_in_record")

    def test_flat_record_without_active_event(self):
        self.client.request_json.return_value = {"Code": 0, "data": calendar(True, 1)}
        self.assertTrue(self.client.sign_in("fixture-token"))
        self.assert_actions("sign_in_record")

    def test_success_response_with_limited_still_pending_is_not_success(self):
        self.client.request_json.side_effect = [
            record(calendar(), calendar()),
            {"Code": 0},
            record(calendar(True, 1), calendar()),
        ]
        self.assertFalse(self.client.sign_in("fixture-token"))
        self.assert_actions("sign_in_record", "common_sign_in", "sign_in_record")
        self.client.log_info.assert_any_call("限时签到未确认，请查看官网签到记录")

    def test_already_signed_response_only_counts_when_record_matches(self):
        self.client.request_json.side_effect = [
            record(calendar(), None),
            {"Code": 30010},
            record(calendar(True, 1), None),
        ]
        self.assertTrue(self.client.sign_in("fixture-token"))
        self.assert_actions("sign_in_record", "common_sign_in", "sign_in_record")

    def test_lost_response_never_resubmits_and_reads_status(self):
        self.client.request_json.side_effect = [
            record(calendar()),
            None,
            record(calendar(True, 1)),
        ]
        self.assertTrue(self.client.sign_in("fixture-token"))
        self.assert_actions("sign_in_record", "common_sign_in", "sign_in_record")

    def test_failed_status_or_malformed_calendar_never_claims(self):
        for bad in (None, {"Code": 10004}, record({"today_signed": False, "signed_count": 0})):
            with self.subTest(bad=bad):
                self.client.request_json.reset_mock(return_value=True)
                self.client.request_json.return_value = bad
                self.assertFalse(self.client.sign_in("fixture-token"))
                self.assert_actions("sign_in_record")

    def test_date_change_never_confirms_previous_claim(self):
        self.client.request_json.side_effect = [
            record(calendar()),
            {"Code": 0},
            record(calendar(True, 1), day="2026-12-16"),
        ]
        self.assertFalse(self.client.sign_in("fixture-token"))
        self.assert_actions("sign_in_record", "common_sign_in", "sign_in_record")

    def test_login_matches_official_wire_encoding(self):
        self.client.request_json.return_value = {"Code": 0, "data": {"account": {"token": "fixture-token"}}}
        self.assertEqual(self.client.login("example@example.com", "ExamplePass123", "mail"), "fixture-token")
        _, url, _, body = self.client.request_json.call_args.args
        self.assertEqual(url, f"{self.client.BASE_API}/login/account")
        # Independent OpenSSL AES + Python MD5 fixture for synthetic inputs.
        self.assertEqual(body, EXPECTED_LOGIN_BODY)

    def test_daily_entry_does_not_report_unverified_checkin_as_success(self):
        class DailyClient(Client):
            community_daily = DailyTask.community_daily

        client = DailyClient()
        client.config = {"用户名": "example@example.com", "密码": "fake"}
        client.info_set = MagicMock()
        client.login = MagicMock(return_value="fixture-token")
        client.request_json.return_value = None
        with (
            patch.object(client, "get_top_topic_ids", return_value=[]),
            patch.object(client, "auto_exchange") as exchange,
        ):
            self.assertFalse(client.community_daily())
        client.login.assert_called_once_with("example@example.com", "fake", "mail")
        exchange.assert_called_once_with("fixture-token")

    def test_login_supports_legacy_pre_encrypted_credentials_and_auto_detects_source(self):
        self.client.request_json.return_value = {"Code": 0, "data": {"account": {"token": "fixture-token"}}}
        token = self.client.login(
            EXPECTED_LOGIN_BODY["account_name"],
            EXPECTED_LOGIN_BODY["passwd"],
        )
        self.assertEqual(token, "fixture-token")
        _, _, _, body = self.client.request_json.call_args.args
        self.assertEqual(body, EXPECTED_LOGIN_BODY)
        self.assertEqual(self.client._detect_login_source(EXPECTED_LOGIN_BODY["account_name"]), "mail")

    def test_login_supports_phone_plaintext_and_md5_password(self):
        self.client.request_json.return_value = {"Code": "0", "data": {"account": {"token": "phone-token"}}}
        self.assertEqual(self.client.login("13800138000", "Pass1234"), "phone-token")
        _, _, _, body1 = self.client.request_json.call_args.args
        self.assertEqual(body1["source"], "phone")
        self.assertEqual(self.client.decode_login_field(body1["account_name"]), "13800138000")

        md5_pwd = self.client.md5_hex("Pass1234")
        self.assertEqual(self.client.login("13800138000", md5_pwd), "phone-token")
        _, _, _, body2 = self.client.request_json.call_args.args
        self.assertEqual(body2, body1)

    def test_limited_calendar_with_total_days_exceeding_reward_days_is_complete(self):
        limited_detail = {
            "total_days": 17,
            "signed_count": 8,
            "today_signed": False,
            "days": [{"day": i + 1} for i in range(7)],
        }
        self.client.request_json.side_effect = [
            record(calendar(False, 2, 31), {"detail": limited_detail}, day="2026-12-23"),
            {"Code": 0},
            record(calendar(True, 3, 31), {"detail": limited_detail}, day="2026-12-23"),
        ]
        self.assertTrue(self.client.sign_in("fixture-token"))
        self.assert_actions("sign_in_record", "common_sign_in", "sign_in_record")
        self.client.log_info.assert_any_call("限时签到：全部奖励已签完")
        self.client.log_info.assert_any_call("官网每日签到成功：已核对官网记录")

    def test_daily_tasks_skips_topic_actions_when_points_center_reports_complete(self):
        task_list_done = {
            "Code": 0,
            "data": {
                "daily_task": [
                    {"task_name": "每日签到", "complete_count": 1, "max_complete_count": 1},
                    {"task_name": "浏览帖子", "complete_count": 3, "max_complete_count": 3},
                    {"task_name": "点赞帖子", "complete_count": 3, "max_complete_count": 3},
                    {"task_name": "分享帖子", "complete_count": 1, "max_complete_count": 1},
                ]
            },
        }
        self.client.request_json.side_effect = [
            record(calendar(True, 2), calendar(True, 2)),
            task_list_done,
        ]
        with patch.object(self.client, "get_top_topic_ids") as fetch_topics:
            self.assertTrue(self.client.daily_tasks("fixture-token"))
            fetch_topics.assert_not_called()

    def test_daily_tasks_completes_only_remaining_deltas_and_prefers_unliked_topics(self):
        task_before = {
            "Code": 0,
            "data": {
                "daily_task": [
                    {"task_name": "浏览帖子", "complete_count": 2, "max_complete_count": 3},
                    {"task_name": "点赞帖子", "complete_count": 2, "max_complete_count": 3},
                    {"task_name": "分享帖子", "complete_count": 1, "max_complete_count": 1},
                ]
            },
        }
        task_after = {
            "Code": 0,
            "data": {
                "daily_task": [
                    {"task_name": "浏览帖子", "complete_count": 3, "max_complete_count": 3},
                    {"task_name": "点赞帖子", "complete_count": 3, "max_complete_count": 3},
                    {"task_name": "分享帖子", "complete_count": 1, "max_complete_count": 1},
                ]
            },
        }
        topics_resp = {
            "Code": 0,
            "data": {
                "list": [
                    {"topic_id": 101, "is_like": True},
                    {"topic_id": 202, "is_like": False},
                ]
            },
        }
        self.client.request_json.side_effect = [
            record(calendar(True, 2)),
            task_before,
            topics_resp,
            {"Code": 0},  # view 101
            {"Code": 0},  # like 202 (on)
            {"Code": 0},  # like 202 (off)
            task_after,
        ]
        with patch("src.tasks.CommunityClient.time.sleep"):
            self.assertTrue(self.client.daily_tasks("fixture-token"))

        urls = [c.args[1] for c in self.client.request_json.call_args_list]
        self.assertIn(f"{self.client.BASE_API}/community/topic/101?id=101", urls)
        self.assertEqual(urls.count(f"{self.client.BASE_API}/community/topic/like/202?id=202"), 2)
        self.assertNotIn(f"{self.client.BASE_API}/community/topic/like/101?id=101", urls)

    def test_auto_exchange_uses_request_json_and_handles_edge_cases(self):
        self.client.request_json.side_effect = [
            {"Code": "0", "data": {"user": {"score": 70}}},
            {
                "Code": "0",
                "data": {
                    "list": [
                        {
                            "exchange_id": 1,
                            "item_name": "情报拼图",
                            "max_exchange_count": 2,
                            "exchange_count": 0,
                            "use_score": 30,
                        },
                        {
                            "exchange_id": 2,
                            "item_name": "免费礼包",
                            "max_exchange_count": 1,
                            "exchange_count": 0,
                            "use_score": 0,
                        },
                        {
                            "exchange_id": 15,
                            "item_name": "二周年头像框",
                            "max_exchange_count": 1,
                            "exchange_count": 0,
                            "use_score": 2025,
                        },
                    ]
                },
            },
            {"Code": "0"},  # exchange 1 (#1)
            {"Code": "0"},  # exchange 1 (#2)
            {"Code": "0"},  # exchange 2 (0 cost)
        ]
        self.client.auto_exchange("fixture-token")
        exchange_calls = [
            c.args[3] for c in self.client.request_json.call_args_list if c.args[1].endswith("/community/item/exchange")
        ]
        self.assertEqual(exchange_calls, [{"exchange_id": 1}, {"exchange_id": 1}, {"exchange_id": 2}])


class TestCommunityTaskModule(unittest.TestCase):
    def _make_task(self, **cfg):
        executor = SimpleNamespace(scene=None, current_task=None)
        task = CommunityTask(executor, None)
        task.config = dict(task.default_config, **cfg)
        task.sleep = Mock()
        task.info_set = Mock()
        task.log_info = Mock()
        task.log_error = Mock()
        return task

    def test_parse_community_accounts_supports_primary_multiline_colons_and_dedupe(self):
        accounts = parse_community_accounts(
            "13800138000",
            "pass:with:colon",
            "# comment\n"
            "13800138000:duplicate\n"
            "example@example.com:mail:pass\n"
            "EXAMPLE@example.com:dup_case\n"
            "13900139000：cn_colon_pwd\n"
            "invalid_line_without_sep\n",
        )
        self.assertEqual(
            accounts,
            [
                ("13800138000", "pass:with:colon"),
                ("example@example.com", "mail:pass"),
                ("13900139000", "cn_colon_pwd"),
            ],
        )

    def test_mask_community_account_hides_middle_characters(self):
        self.assertEqual(mask_community_account("13800138000"), "138****8000")
        self.assertEqual(mask_community_account("example@example.com"), "ex***@example.com")
        self.assertEqual(mask_community_account("a@b.cn"), "a***@b.cn")

    def test_unconfigured_accounts_skip_cleanly(self):
        task = self._make_task()
        task.run_community_flow = Mock()
        self.assertEqual(task.execute_module(), "skipped")
        task.run_community_flow.assert_not_called()

    def test_multi_account_execution_honors_auto_exchange_toggle(self):
        task = self._make_task(
            用户名="13800138000",
            密码="p1",
            更多账号="example@example.com:p2",
            自动积分兑换=False,
        )
        task.run_community_flow = Mock(return_value=True)
        self.assertTrue(task.execute_module())
        self.assertEqual(
            task.run_community_flow.call_args_list,
            [
                call("13800138000", "p1", auto_exchange=False),
                call("example@example.com", "p2", auto_exchange=False),
            ],
        )

    def test_daily_routine_runs_community_daily_once_and_non_blocking_across_accounts(self):
        from TestDailyModules import RoutineScenario

        scenario = RoutineScenario(
            modules=DailyRoutineTask.modules,
            selected={
                "activity_checkins": False,
                "weekly_tasks": False,
                "activity_area": False,
                "native_loop": False,
                "event_supply": False,
                "community_daily": True,
                "supplemental_rewards": True,
                "pass_rewards": True,
            },
            outcomes={"community_daily": [False]},
        )
        scenario.task.config["自动切换账号"] = True
        switch_calls = 0

        def switch_once():
            nonlocal switch_calls
            switch_calls += 1
            if switch_calls == 1:
                scenario.task._current_account_uid = "200002"
                return True
            return "no_more_accounts"

        scenario.task.switch_to_next_saved_account = Mock(side_effect=switch_once)
        self.assertTrue(scenario.task.execute_module())
        self.assertEqual(scenario.executed.count("community_daily"), 1)
        self.assertEqual(scenario.executed.count("supplemental_rewards"), 2)
        self.assertEqual(scenario.executed.count("pass_rewards"), 2)
        self.assertEqual(scenario.task.account_results[0]["module_results"]["community_daily"], "skipped")
        self.assertEqual(scenario.task.account_results[1]["module_results"]["community_daily"], "skipped")
        self.assertIn("已在首轮完成", scenario.task.account_results[1]["module_details"]["community_daily"])

