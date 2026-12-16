import unittest
from unittest.mock import MagicMock, call, patch

from src.tasks.CommunityClient import CommunityMixin
from src.tasks.daily.daily_reward_mixin import DailyRewardMixin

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
        class DailyClient(Client, DailyRewardMixin):
            pass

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
