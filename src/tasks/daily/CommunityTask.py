"""Official web/community daily & limited check-in, points tasks, and exchange via HTTP API."""

import re

from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.CommunityClient import CommunityMixin
from src.tasks.daily.DailyModule import DailyModule
from src.tasks.daily.defaults import COMMUNITY_TASK_DEFAULTS

_PHONE_RE = re.compile(r"^1[3-9]\d{9}$")


def mask_community_account(account: str) -> str:
    """Mask phone/email/token identifiers before showing them in UI status or logs."""
    cleaned = (account or "").strip()
    if not cleaned:
        return "***"
    if _PHONE_RE.fullmatch(cleaned):
        return f"{cleaned[:3]}****{cleaned[-4:]}"
    if "@" in cleaned:
        local, domain = cleaned.split("@", 1)
        prefix = local[:2] if len(local) >= 2 else local[:1]
        return f"{prefix}***@{domain}"
    if len(cleaned) <= 4:
        return "*" * len(cleaned)
    return f"{cleaned[:3]}***{cleaned[-2:]}"


def parse_community_accounts(primary_user, primary_pwd, extra_accounts="") -> list[tuple[str, str]]:
    """Collect deduplicated (account, password) pairs from primary fields and multi-line text."""
    entries: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add_pair(raw_user, raw_pwd):
        if not isinstance(raw_user, str) or not isinstance(raw_pwd, str):
            return
        user = raw_user.strip()
        pwd = raw_pwd.strip()
        if not user or not pwd:
            return
        dedupe_key = user.lower() if "@" in user else user
        if dedupe_key in seen:
            return
        seen.add(dedupe_key)
        entries.append((user, pwd))

    add_pair(primary_user, primary_pwd)

    if isinstance(extra_accounts, str):
        for raw_line in extra_accounts.replace("\r\n", "\n").split("\n"):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            parts = None
            for sep in ("\t", ":", "："):
                if sep in line:
                    parts = line.split(sep, 1)
                    break
            if parts is None:
                continue
            add_pair(parts[0], parts[1])

    return entries


class CommunityTask(CommunityMixin, DailyModule):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "社区与官网签到"
        self.description = (
            "直连散爆官网/社区 HTTP 接口（无需打开网页），自动完成官网月度每日签到、"
            "官网限时签到、社区每日积分任务与可选积分兑换，支持配置多账号"
        )
        self.default_config.update(COMMUNITY_TASK_DEFAULTS)
        self.config_type.update({
            "更多账号": {"type": "text_edit"},
        })
        self.config_description.update({
            "用户名": "官服散爆账号（手机号或邮箱，兼容旧版加密 account_name）",
            "密码": "对应密码（直接填明文密码即可，兼容旧版 MD5/加密 passwd）",
            "更多账号": "可选多账号配置：每行一个 账号:密码（支持多个官服账号一次全部签到并兑换，# 开头为注释）",
            "自动积分兑换": "开启后在每日任务完成后自动使用社区积分兑换商店物品（发至游戏邮箱）",
        })
        self._last_community_summary = None

    def execute_module(self):
        self.sleep(0.01)
        self._last_community_summary = None
        self.info_set("current_task", "community_daily")
        accounts = parse_community_accounts(
            self.config.get("用户名", ""),
            self.config.get("密码", ""),
            self.config.get("更多账号", ""),
        )
        if not accounts:
            message = "未配置社区账号或密码，跳过"
            self._last_community_summary = message
            self.info_set(self.name, message)
            self.log_info(f"{self.name}：{message}")
            return "skipped"

        auto_exchange = self.config.get("自动积分兑换", True) is True
        succeeded = 0
        failed_labels = []
        total = len(accounts)

        for idx, (account, password) in enumerate(accounts, 1):
            self.sleep(0.01)
            masked = mask_community_account(account)
            self.log_info(f"{self.name}：开始处理账号 {idx}/{total}（{masked}）")
            try:
                ok = self.run_community_flow(account, password, auto_exchange=auto_exchange) is True
            except (TaskDisabledException, FinishedException):
                raise
            except Exception as error:
                self.log_error(f"{self.name}：账号 {masked} 执行异常：{error}")
                ok = False
            if ok:
                succeeded += 1
            else:
                failed_labels.append(masked)

        if not failed_labels:
            message = (
                "官网签到与社区任务已完成"
                if total == 1
                else f"全部 {total} 个账号官网签到与社区任务已完成"
            )
            self._last_community_summary = message
            self.info_set(self.name, message)
            self.log_info(f"{self.name}：{message}")
            return True

        failed_text = "、".join(failed_labels)
        message = f"部分或全部账号未确认完成（成功 {succeeded}/{total}，失败：{failed_text}）"
        self._last_community_summary = message
        self.info_set(self.name, message)
        self.log_error(f"{self.name}：{message}")
        return False
