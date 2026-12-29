import base64
import hashlib
import json
import re
import time
from typing import ClassVar

import requests
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


class CommunityMixin:
    BASE_API = "https://gf2-bbs-api.exiliumgf.com"
    # Public protocol constant from the official community frontend, not an account credential.
    LOGIN_PROTOCOL_KEY = b"a86a86^oH$04r6A1"
    _PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
    _MD5_HEX_RE = re.compile(r"^[0-9a-fA-F]{32}$")
    _B64URL_RE = re.compile(r"^[A-Za-z0-9_-]{16,}={0,2}$")
    PROXIES: ClassVar[dict[str, str]] = {"http": "", "https": ""}
    COMMON_HEADERS: ClassVar[dict[str, str]] = {
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0",
    }

    @staticmethod
    def _is_ok(data: object) -> bool:
        return isinstance(data, dict) and str(data.get("Code")) == "0"

    @staticmethod
    def _parse_non_negative_int(value: object) -> int | None:
        if type(value) is int and value >= 0:
            return value
        if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 9:
            return int(value)
        return None

    # ================== 通用请求 ==================
    def request_json(
        self,
        method: str,
        url: str,
        headers: dict | None = None,
        data: dict | None = None,
    ) -> dict | None:
        try:
            resp = requests.request(
                method=method,
                url=url,
                headers=headers,
                data=json.dumps(data) if data is not None else None,
                timeout=15,
                proxies=self.PROXIES,
                allow_redirects=False,
            )
            payload = resp.json()
            return payload if resp.status_code == 200 and isinstance(payload, dict) else None
        except Exception as e:
            self.log_info("请求失败")
            self.log_info(f"请求方式: {method}")
            self.log_info(f"请求地址: {url}")
            self.log_info(f"错误信息: {e}")
            return None

    # ================== 登录 ==================
    @staticmethod
    def md5_hex(text: str) -> str:
        return hashlib.md5(text.encode("utf-8")).hexdigest()

    @classmethod
    def encode_login_field(cls, text: str) -> str:
        padder = padding.PKCS7(128).padder()
        padded = padder.update(text.encode("utf-8")) + padder.finalize()
        key = cls.LOGIN_PROTOCOL_KEY
        encryptor = Cipher(algorithms.AES(key), modes.CBC(key)).encryptor()
        encrypted = encryptor.update(padded) + encryptor.finalize()
        return base64.urlsafe_b64encode(encrypted).decode("ascii").rstrip("=")

    @classmethod
    def decode_login_field(cls, token: str) -> str | None:
        if not isinstance(token, str):
            return None
        stripped = token.strip()
        if not cls._B64URL_RE.fullmatch(stripped):
            return None
        unpadded = stripped.rstrip("=")
        if len(unpadded) % 4 == 1:
            return None
        try:
            raw = base64.urlsafe_b64decode(unpadded + "=" * (-len(unpadded) % 4))
            if len(raw) < 16 or len(raw) % 16 != 0:
                return None
            key = cls.LOGIN_PROTOCOL_KEY
            decryptor = Cipher(algorithms.AES(key), modes.CBC(key)).decryptor()
            padded = decryptor.update(raw) + decryptor.finalize()
            unpadder = padding.PKCS7(128).unpadder()
            plain = unpadder.update(padded) + unpadder.finalize()
            return plain.decode("utf-8")
        except Exception:
            return None

    @classmethod
    def _detect_login_source(cls, account: str) -> str:
        cleaned = account.strip()
        if "@" in cleaned:
            return "mail"
        if cls._PHONE_RE.fullmatch(cleaned):
            return "phone"
        decoded = cls.decode_login_field(cleaned)
        if decoded is not None and "@" in decoded:
            return "mail"
        return "phone"

    @classmethod
    def _encode_account_name(cls, account: str) -> str:
        cleaned = account.strip()
        if "@" not in cleaned and not cls._PHONE_RE.fullmatch(cleaned):
            decoded = cls.decode_login_field(cleaned)
            if decoded is not None and ("@" in decoded or cls._PHONE_RE.fullmatch(decoded)):
                return cleaned.rstrip("=")
        return cls.encode_login_field(cleaned)

    @classmethod
    def _encode_password_field(cls, password: str) -> str:
        cleaned = password.strip()
        decoded = cls.decode_login_field(cleaned)
        if decoded is not None and cls._MD5_HEX_RE.fullmatch(decoded):
            return cleaned.rstrip("=")
        if cls._MD5_HEX_RE.fullmatch(cleaned):
            return cls.encode_login_field(cleaned.lower())
        return cls.encode_login_field(cls.md5_hex(password))

    def login(self, account: str, password: str, source: str | None = None) -> str | None:
        self.log_info("开始登录")

        resolved_source = source or self._detect_login_source(account)
        url = f"{self.BASE_API}/login/account"
        payload = {
            "account_name": self._encode_account_name(account),
            "passwd": self._encode_password_field(password),
            "source": resolved_source,
        }

        headers = {
            **self.COMMON_HEADERS,
            "Content-Type": "application/json",
        }

        data = self.request_json("POST", url, headers, payload)
        if not data:
            self.log_info("登录失败：接口无返回")
            return None

        if self._is_ok(data):
            result = data.get("data")
            account_data = result.get("account") if isinstance(result, dict) else None
            token = account_data.get("token") if isinstance(account_data, dict) else None
            if isinstance(token, str) and token:
                self.log_info("登录成功，token 已获取")
                return token

        msg = data.get("Message") or data.get("msg")
        if isinstance(msg, str) and msg.strip():
            self.log_info(f"登录失败：{msg.strip()}")
        else:
            self.log_info("登录失败")
        return None

    # ================== 社区任务 ==================
    def _sign_in_request(self, auth_token: str, action: str) -> dict | None:
        headers = {**self.COMMON_HEADERS, "Authorization": auth_token, "Content-Type": "application/json"}
        return self.request_json("POST", f"{self.BASE_API}/community/task/{action}", headers, {})

    @classmethod
    def _read_sign_calendar(cls, calendar: object) -> str:
        if not isinstance(calendar, dict) or not isinstance(calendar.get("today_signed"), bool):
            raise ValueError("Invalid sign-in calendar")
        if calendar["today_signed"]:
            return "signed"

        count = cls._parse_non_negative_int(calendar.get("signed_count"))
        days = calendar.get("days")
        total_days = cls._parse_non_negative_int(calendar.get("total_days"))
        if not isinstance(days, list) or not days or count is None:
            raise ValueError("Invalid sign-in reward progress")
        upper_bound = max(len(days), total_days if total_days is not None else len(days))
        if count > upper_bound:
            raise ValueError("Invalid sign-in reward progress")
        return "claimable" if count < len(days) else "complete"

    def _get_sign_in_record(self, auth_token: str) -> tuple[str | None, dict[str, str]] | None:
        response = self._sign_in_request(auth_token, "sign_in_record")
        data = response.get("data") if self._is_ok(response) else None
        if not isinstance(data, dict):
            return None
        try:
            states = {"normal": self._read_sign_calendar(data.get("normal", data))}
            limited = data.get("limited")
            if isinstance(limited, dict):
                limited = limited.get("detail", limited)
            if limited is not None:
                states["limited"] = self._read_sign_calendar(limited)
        except ValueError:
            return None

        now_time = data.get("now_time")
        day = now_time.strip()[:10] if isinstance(now_time, str) and now_time.strip() else None
        return day, states

    def sign_in(self, auth_token: str) -> bool:
        labels = {"normal": "官网每日签到", "limited": "限时签到"}
        before = self._get_sign_in_record(auth_token)
        if before is None:
            self.log_info("无法读取官网签到记录，未提交签到")
            return False

        before_day, states = before
        pending = [key for key, state in states.items() if state == "claimable"]
        for key, state in states.items():
            if state == "signed":
                self.log_info(f"{labels[key]}：今日已签到")
            elif state == "complete":
                self.log_info(f"{labels[key]}：全部奖励已签完")
        if not pending:
            return True

        # The official page uses one request for both calendars. Even if the
        # response is lost or says “already signed”, verify via a fresh read.
        self._sign_in_request(auth_token, "common_sign_in")
        after = self._get_sign_in_record(auth_token)
        if after is None or (before_day is not None and after[0] != before_day):
            self.log_info("官网签到结果待确认，请查看官网签到记录")
            return False

        confirmed = True
        for key in pending:
            if after[1].get(key) == "signed":
                self.log_info(f"{labels[key]}成功：已核对官网记录")
            else:
                self.log_info(f"{labels[key]}未确认，请查看官网签到记录")
                confirmed = False
        return confirmed

    def get_current_task_list(self, auth_token: str) -> dict[str, tuple[int, int]] | None:
        url = f"{self.BASE_API}/community/task/get_current_task_list"
        headers = {**self.COMMON_HEADERS, "Authorization": auth_token}
        data = self.request_json("GET", url, headers)
        payload = data.get("data") if self._is_ok(data) else None
        daily_list = payload.get("daily_task") if isinstance(payload, dict) else None
        if not isinstance(daily_list, list):
            return None

        progress: dict[str, tuple[int, int]] = {}
        for item in daily_list:
            if not isinstance(item, dict):
                continue
            name = item.get("task_name")
            done = self._parse_non_negative_int(item.get("complete_count"))
            target = self._parse_non_negative_int(item.get("max_complete_count"))
            if not isinstance(name, str) or done is None or target is None:
                continue
            if "签到" in name:
                progress["sign"] = (done, target)
            elif "浏览" in name:
                progress["view"] = (done, target)
            elif "点赞" in name:
                progress["like"] = (done, target)
            elif "分享" in name:
                progress["share"] = (done, target)
        return progress or None

    def get_top_topic_ids(self, count: int) -> list[int]:
        self.log_info(f"获取热门帖子（数量: {count}）")

        url = (
            f"{self.BASE_API}/community/topic/list"
            "?sort_type=1&category_id=1&query_type=1"
            "&last_tid=0&pub_time=0&reply_time=0&hot_value=0"
        )
        active_token = getattr(self, "_active_auth_token", None)
        headers = {**self.COMMON_HEADERS, "Authorization": active_token} if active_token else self.COMMON_HEADERS

        data = self.request_json("GET", url, headers)
        payload = data.get("data") if self._is_ok(data) else None
        topic_list = payload.get("list", []) if isinstance(payload, dict) else []
        if not isinstance(topic_list, list):
            topic_list = []

        like_states: dict[int, bool] = {}
        ids: list[int] = []
        for item in topic_list:
            if not isinstance(item, dict):
                continue
            tid = self._parse_non_negative_int(item.get("topic_id"))
            if tid is None or tid <= 0 or tid in like_states:
                continue
            like_states[tid] = bool(item.get("is_like"))
            ids.append(tid)
            if len(ids) >= count:
                break

        self._topic_like_states = like_states
        self.log_info(f"获取到帖子 ID: {ids}")
        return ids

    def view_topic(self, auth_token: str, topic_id: int) -> bool:
        url = f"{self.BASE_API}/community/topic/{topic_id}?id={topic_id}"
        headers = {**self.COMMON_HEADERS, "Authorization": auth_token}
        data = self.request_json("GET", url, headers)
        if self._is_ok(data):
            self.log_info(f"已浏览帖子: {topic_id}")
            return True
        self.log_info(f"浏览帖子失败: {topic_id}")
        return False

    def like_topic(self, auth_token: str, topic_id: int) -> bool:
        url = f"{self.BASE_API}/community/topic/like/{topic_id}?id={topic_id}"
        headers = {**self.COMMON_HEADERS, "Authorization": auth_token}
        data = self.request_json("GET", url, headers)
        return self._is_ok(data)

    def ensure_like_once(self, auth_token: str, topic_id: int) -> bool:
        self.log_info(f"点赞帖子: {topic_id}")
        if not self.like_topic(auth_token, topic_id):
            self.log_info(f"点赞失败: {topic_id}")
            return False
        time.sleep(1.1)
        return self.like_topic(auth_token, topic_id)

    def share_topic(self, auth_token: str, topic_id: int) -> bool:
        self.log_info(f"尝试分享帖子: {topic_id}")

        url = f"{self.BASE_API}/community/topic/share/{topic_id}?id={topic_id}"
        headers = {**self.COMMON_HEADERS, "Authorization": auth_token}

        data = self.request_json("GET", url, headers)
        if self._is_ok(data):
            self.log_info(f"分享成功: {topic_id}")
            return True

        self.log_info(f"分享失败: {topic_id}")
        return False

    # ================== 兑换 ==================
    def get_exchange_list(self, auth_token: str) -> list[dict]:
        self.log_info("获取兑换列表")

        url = f"{self.BASE_API}/community/item/exchange_list"
        headers = {**self.COMMON_HEADERS, "Authorization": auth_token}

        data = self.request_json("GET", url, headers)
        payload = data.get("data") if self._is_ok(data) else None
        items = payload.get("list", []) if isinstance(payload, dict) else []
        if not isinstance(items, list):
            items = []

        self.log_info(f"可兑换项目数量: {len(items)}")
        return items

    def get_user_score(self, auth_token: str) -> int | None:
        self.log_info("查询当前积分")

        url = f"{self.BASE_API}/community/member/info"
        headers = {**self.COMMON_HEADERS, "Authorization": auth_token, "Content-Type": "application/json"}

        data = self.request_json("POST", url, headers=headers, data={})
        if not self._is_ok(data):
            self.log_info("获取积分失败")
            return None
        payload = data.get("data")
        user_data = payload.get("user") if isinstance(payload, dict) else None
        score = self._parse_non_negative_int(user_data.get("score")) if isinstance(user_data, dict) else None
        if score is None:
            self.log_info("获取积分失败")
            return None
        self.log_info(f"积分剩余:{score}")
        return score

    def exchange_item(self, auth_token: str, exchange_id: int) -> bool:
        url = f"{self.BASE_API}/community/item/exchange"
        headers = {
            **self.COMMON_HEADERS,
            "Authorization": auth_token,
            "Content-Type": "application/json",
        }

        data = self.request_json("POST", url, headers, {"exchange_id": exchange_id})
        return self._is_ok(data)

    def auto_exchange(self, auth_token: str):
        self.log_info("开始自动兑换")

        score = self.get_user_score(auth_token)
        if score is None:
            return

        items = self.get_exchange_list(auth_token)
        for item in items:
            if not isinstance(item, dict):
                continue
            exchange_id = self._parse_non_negative_int(item.get("exchange_id"))
            max_count = self._parse_non_negative_int(item.get("max_exchange_count"))
            used_count = self._parse_non_negative_int(item.get("exchange_count"))
            cost = self._parse_non_negative_int(item.get("use_score"))
            if exchange_id is None or max_count is None or used_count is None or cost is None:
                continue

            remain = max_count - used_count
            item_name = item.get("item_name")
            label = (
                f"{item_name} (exchange_id={exchange_id})"
                if isinstance(item_name, str) and item_name
                else f"exchange_id={exchange_id}"
            )

            self.log_info(f"兑换项目 {label}")
            self.log_info(f"已兑换 {used_count}/{max_count} 次，单次消耗 {cost}")

            # 情况 1：次数已用完
            if remain <= 0:
                self.log_info("已达到兑换上限，跳过该项目")
                continue

            max_by_score = remain if cost == 0 else score // cost
            times = min(remain, max_by_score)

            # 情况 2：积分不足
            if max_by_score <= 0:
                self.log_info(f"当前积分不足（需要 {cost}，剩余 {score}），跳过")
                continue

            # 情况 3：可兑换
            self.log_info(f"剩余可兑换次数 {remain}")
            self.log_info(f"本次计划兑换 {times} 次")

            for i in range(times):
                if not self.exchange_item(auth_token, exchange_id):
                    self.log_info("本次兑换失败，中断该项目")
                    break

                score -= cost
                self.log_info(f"兑换成功 {i + 1}/{times}，剩余积分 {score}")

    # ================== 主流程 ==================
    @staticmethod
    def _remaining_task_count(progress: dict[str, tuple[int, int]] | None, key: str, default: int) -> int:
        if progress is None or key not in progress:
            return default
        done, target = progress[key]
        return max(0, target - done)

    def daily_tasks(self, auth_token: str) -> bool:
        self.log_info("开始执行每日任务")
        self._active_auth_token = auth_token
        self._topic_like_states = {}
        try:
            signed = self.sign_in(auth_token)

            progress = self.get_current_task_list(auth_token)
            need_view = self._remaining_task_count(progress, "view", 3)
            need_like = self._remaining_task_count(progress, "like", 3)
            need_share = self._remaining_task_count(progress, "share", 1)

            if progress is not None and need_view == 0 and need_like == 0 and need_share == 0:
                self.log_info("社区浏览/点赞/分享每日任务今日已完成")
                return signed

            fetch_count = max(5, need_view + 2, need_like + 2, need_share + 1)
            topics = self.get_top_topic_ids(fetch_count)
            if not topics:
                self.log_info("未获取到可用帖子，跳过浏览/点赞/分享")
                return signed

            viewed = 0
            for tid in topics:
                if viewed >= need_view:
                    break
                if self.view_topic(auth_token, tid):
                    viewed += 1
                time.sleep(0.6)

            like_states: dict[int, bool] = getattr(self, "_topic_like_states", {})
            like_candidates = sorted(topics, key=lambda tid: bool(like_states.get(tid, False)))
            liked = 0
            for tid in like_candidates:
                if liked >= need_like:
                    break
                if self.ensure_like_once(auth_token, tid):
                    liked += 1
                time.sleep(1.2)

            shared = 0
            for tid in topics:
                if shared >= need_share:
                    break
                if self.share_topic(auth_token, tid):
                    shared += 1

            after_progress = self.get_current_task_list(auth_token) if progress is not None else None
            if after_progress is not None:
                summary = "，".join(
                    f"{label} {after_progress[k][0]}/{after_progress[k][1]}"
                    for k, label in (("view", "浏览"), ("like", "点赞"), ("share", "分享"))
                    if k in after_progress
                )
                if summary:
                    self.log_info(f"社区积分任务进度：{summary}")
            self.log_info("社区积分任务执行完毕")
            return signed
        finally:
            self._active_auth_token = None
            self._topic_like_states = {}

    def run_community_flow(self, user: str, pwd: str, *, auto_exchange: bool = True) -> bool:
        if not isinstance(user, str) or not user.strip() or not isinstance(pwd, str) or not pwd.strip():
            self.log_info("未配置社区账号或密码")
            return False

        user = user.strip()
        token = self.login(user, pwd, self._detect_login_source(user))

        if token:
            signed = self.daily_tasks(token)
            if auto_exchange:
                self.auto_exchange(token)
            return signed

        self.log_info("未登录")
        return False

    def main(self, user, pwd):
        return self.run_community_flow(user, pwd)
