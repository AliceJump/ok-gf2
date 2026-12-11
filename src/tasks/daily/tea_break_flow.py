"""活动层茶歇一刻（喝水）扩展：选当期特饮、按需补买解锁秘方并挑选未完成话题。"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path
from time import monotonic

import cv2
import numpy as np
from ok.task.exceptions import (
    CaptureException,
    FinishedException,
    HotkeyConfigException,
    TaskDisabledException,
)
from ok.util.file import ensure_dir_for_file, get_relative_path

from src.core.exceptions import SessionStopException

_STOP_EXCEPTIONS = (
    CaptureException,
    FinishedException,
    HotkeyConfigException,
    TaskDisabledException,
    SessionStopException,
)

ARROW_IMAGE = Path(get_relative_path("assets", "tea_break", "down_arrow.png"))
TOPIC_HISTORY_PATH = Path(get_relative_path("configs", "tea_break_topics.json"))

TEA_TITLE = re.compile(r"茶\s*歇\s*一\s*刻")
SHOP_TAB = (0.018, 0.804, 0.125, 0.869)
SHOP_TAB_HIGHLIGHT = (0.030, 0.810, 0.034, 0.856)
FIRST_PRODUCT = (0.163, 0.106, 0.315, 0.376)
DRINK_LIST_HEADER = (0.018, 0.076, 0.17, 0.151)
DRINK_TITLE = (0.776, 0.164, 0.9, 0.223)
DRINK_ACTION = (0.763, 0.89, 0.984, 0.981)
DRINK_INFO = (0.763, 0.752, 0.977, 0.830)
MATERIAL_TITLE = (0.766, 0.584, 0.972, 0.636)
MATERIAL_FIRST = (0.774, 0.637, 0.96, 0.712)
MATERIAL_COUNT = (0.774, 0.678, 0.813, 0.711)
MATERIAL_CHECK = (0.930, 0.655, 0.957, 0.693)
MODAL = (0.23, 0.22, 0.77, 0.80)
MODAL_BUTTONS = (0.38, 0.44, 0.79, 0.79)
RECIPE_REWARD_TITLE = (0.43, 0.083, 0.57, 0.14)
RECIPE_REWARD_DISMISS = (0.43, 0.87, 0.57, 0.93)
RECIPE_REWARD_HEADER = re.compile(r"^\s*获\s*得\s*道\s*具\s*$")
UNLOCK_SUCCESS_TITLE = (0.44, 0.225, 0.56, 0.29)
UNLOCK_SUCCESS_DRINK = (0.42, 0.48, 0.58, 0.55)
UNLOCK_SUCCESS_DISMISS = (0.43, 0.908, 0.57, 0.965)
UNLOCK_SUCCESS_HEADER = re.compile(r"^\s*解\s*锁\s*成\s*功\s*$")
CLICK_BLANK_CLOSE = re.compile(r"^\s*点\s*击\s*空\s*白\s*处\s*关\s*闭\s*$")
OPTION_ROWS = ((0.275, 0.365), (0.44, 0.53), (0.61, 0.70))
SLOT_ORDER = (
    ("right", 3),
    ("left", 1),
    ("left", 2),
    ("left", 3),
    ("right", 1),
    ("right", 2),
)
DIALOGUE_CONTROLS = (0.824, 0.01, 0.995, 0.085)
DIALOGUE_SUBTITLE = (0.29, 0.851, 0.71, 0.906)


def slot_priority(item):
    """按特殊话题优先、再按固定槽位顺序排序候选话题卡片。"""
    side, row, state = item[0], item[1], item[2]
    rank = SLOT_ORDER.index((side, row)) if (side, row) in SLOT_ORDER else len(SLOT_ORDER)
    return (state != "special", rank, side, row)


class TeaBlocked(RuntimeError):
    """茶歇流程遇到无法确认的界面或前置条件不足时抛出的受阻异常。"""


def compact(text):
    """去除识别文本中的空白和标点，仅保留字词本身用于稳定比对。"""
    return re.sub(r"[^\w]", "", text)


def crop(frame, bounds):
    """按归一化坐标裁剪帧图像。"""
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = bounds
    return frame[round(y1 * height) : round(y2 * height), round(x1 * width) : round(x2 * width)]


def _hsv_fraction(frame, bounds, lower, upper):
    hsv = cv2.cvtColor(crop(frame, bounds), cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, lower, upper)
    return cv2.countNonZero(mask) / mask.size


def warm_fraction(frame, bounds):
    """计算区域内暖色（橙黄高亮）像素占比。"""
    return _hsv_fraction(frame, bounds, (4, 80, 155), (39, 255, 255))


def green_fraction(frame, bounds):
    """计算区域内绿色（已完成徽标）像素占比。"""
    return _hsv_fraction(frame, bounds, (38, 60, 100), (88, 255, 255))


def _card_regions(left, top, dx, dy):
    return {
        "body": (left + 0.55 * dx, top + 0.33 * dy, left + 0.88 * dx, top + 0.67 * dy),
        "left_icon": (left + 0.02 * dx, top + 0.15 * dy, left + 0.18 * dx, top + 0.85 * dy),
        "right_badge": (left + 0.84 * dx, top + 0.12 * dy, left + 0.98 * dx, top + 0.88 * dy),
        "card_inner": (left + 0.03 * dx, top + 0.12 * dy, left + 0.97 * dx, top + 0.88 * dy),
    }


def find_arrow(frame, arrow):
    """在底部对白提示区匹配向下推进箭头，返回中心像素坐标。"""
    bounds = (0.486, 0.946, 0.514, 0.981)
    height, width = frame.shape[:2]
    area = cv2.cvtColor(crop(frame, bounds), cv2.COLOR_BGR2GRAY)
    scale = height / 1440
    size = (max(1, round(arrow.shape[1] * scale)), max(1, round(arrow.shape[0] * scale)))
    if size[0] > area.shape[1] or size[1] > area.shape[0]:
        return None
    template = cv2.resize(arrow, size, interpolation=cv2.INTER_AREA)
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
    if score >= 0.8:
        return round(width * bounds[0]) + x + size[0] // 2, round(height * bounds[1]) + y + size[1] // 2
    return None


def option_cards(frame):
    """识别对白界面左右六张话题选项卡片及其状态（done/special/available/dim）。"""
    height, width = frame.shape[:2]
    cards = []
    for side, x1, x2 in (("left", 0.047, 0.354), ("right", 0.646, 0.958)):
        for row, (y1, y2) in enumerate(OPTION_ROWS, 1):
            region = crop(frame, (x1, y1, x2, y2))
            offset_x, offset_y = round(x1 * width), round(y1 * height)
            for threshold in (188, 143, 105, 72):
                # 逐档降低阈值以兼容暗色卡片及低蓝色分量的暖色特殊卡片。
                mask = cv2.inRange(region, (threshold,) * 3, (255,) * 3)
                if threshold == 72:
                    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
                    mask = cv2.bitwise_or(mask, cv2.inRange(hsv, (4, 80, 155), (39, 255, 255)))
                _, _, components, _ = cv2.connectedComponentsWithStats(mask)
                component = next(
                    (
                        (x, y, w, h)
                        for x, y, w, h, area in components[1:]
                        if 0.18 * width <= w <= 0.246 * width
                        and 0.044 * height <= h <= 0.078 * height
                        and area >= 0.68 * w * h
                    ),
                    None,
                )
                if component is None:
                    continue
                x, y, w, h = component
                left, top = (offset_x + x) / width, (offset_y + y) / height
                dx, dy = w / width, h / height
                regions = _card_regions(left, top, dx, dy)
                body = regions["body"]
                median = np.median(crop(frame, body).reshape(-1, 3), axis=0)
                done = green_fraction(frame, regions["right_badge"]) >= 0.08
                special = (not done) and (
                    warm_fraction(frame, regions["left_icon"]) >= 0.15 or warm_fraction(frame, body) >= 0.65
                )
                # 实测可选普通卡片底色约为 RGB(230, 230, 230)。
                neutral = min(median) >= 218 and np.ptp(median) <= 22
                state = "done" if done else "special" if special else "available" if neutral else "dim"
                cards.append((side, row, state, (left, top, left + dx, top + dy)))
                break
    return cards


def resolve_tea_account_key(task) -> str:
    """提取当前任务的稳定账号标识，单账号时回退为 'default'。"""
    account_id = str(getattr(task, "current_account_id", "") or "").strip()
    if account_id:
        return account_id
    user = str(getattr(task, "current_user", "") or "").strip()
    return user or "default"


def _resolve_arrow_path(arrow_image: str | Path | None = None) -> Path:
    if arrow_image is not None:
        return Path(arrow_image)
    if ARROW_IMAGE.is_file():
        return ARROW_IMAGE
    return Path(__file__).resolve().parents[3] / "assets" / "tea_break" / "down_arrow.png"


class TeaTopicStore:
    """按账号与饮品隔离持久化茶歇话题选择记录的原子 JSON 存储。"""

    def __init__(self, path: str | Path | None = None, *, warn=None):
        self.path = Path(path) if path is not None else TOPIC_HISTORY_PATH
        self._warn = warn
        self._lock = threading.Lock()

    @staticmethod
    def _now_iso() -> str:
        return datetime.now().astimezone().isoformat(timespec="seconds")

    @staticmethod
    def _empty_store() -> dict:
        return {"schema_version": 1, "accounts": {}}

    def _backup_corrupt(self) -> str:
        backup_path = self.path.with_name(f"{self.path.name}.corrupt")
        try:
            os.replace(self.path, backup_path)
            return str(backup_path)
        except OSError:
            return str(self.path)

    def _load_unlocked(self) -> dict:
        if not self.path.exists():
            return self._empty_store()
        try:
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            backup = self._backup_corrupt()
            if callable(self._warn):
                self._warn(f"茶歇话题记录损坏，已重置（原文件：{backup}）：{error}")
            return self._empty_store()

        if not isinstance(data, dict) or not isinstance(data.get("accounts"), dict):
            backup = self._backup_corrupt()
            if callable(self._warn):
                self._warn(f"茶歇话题记录格式异常，已重置（原文件：{backup}）")
            return self._empty_store()

        accounts: dict[str, dict[str, dict[str, dict]]] = {}
        for account_key, drinks in data["accounts"].items():
            if not isinstance(account_key, str) or not isinstance(drinks, dict):
                continue
            cleaned_drinks: dict[str, dict[str, dict]] = {}
            for drink, topics in drinks.items():
                if not isinstance(drink, str) or not isinstance(topics, dict):
                    continue
                cleaned_topics: dict[str, dict] = {}
                for topic, record in topics.items():
                    if isinstance(topic, str) and isinstance(record, dict):
                        cleaned_topics[topic] = dict(record)
                if cleaned_topics:
                    cleaned_drinks[drink] = cleaned_topics
            if cleaned_drinks:
                accounts[account_key] = cleaned_drinks
        return {"schema_version": 1, "accounts": accounts}

    def _save_unlocked(self, data: dict) -> None:
        ensure_dir_for_file(str(self.path))
        tmp_path = self.path.with_name(f"{self.path.name}.tmp")
        with open(tmp_path, "w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False, indent=2)
            fp.flush()
            os.fsync(fp.fileno())
        os.replace(tmp_path, self.path)

    def get_drink_records(self, account_key: str, drink: str) -> dict[str, dict]:
        """读取指定账号与饮品的全部话题记录副本。"""
        with self._lock:
            data = self._load_unlocked()
            records = data["accounts"].get(account_key, {}).get(drink, {})
            return {topic: dict(record) for topic, record in records.items()}

    def reserve_fresh(self, account_key: str, drink: str, topic: str, side: str, row: int) -> None:
        """在点击前占位未尝试过的话题与槽位，避免半途中断后重复误判。"""
        with self._lock:
            data = self._load_unlocked()
            drink_records = data["accounts"].setdefault(account_key, {}).setdefault(drink, {})
            for existing_topic, record in drink_records.items():
                if record.get("side") == side and record.get("row") == row:
                    raise TeaBlocked(f"{side} {row} 区域已有点击记录，等待手动核对")
                if existing_topic == topic:
                    raise TeaBlocked(f"{topic} 已有点击记录，等待手动核对")
            drink_records[topic] = {
                "attempted_at": self._now_iso(),
                "confirmed_at": None,
                "side": side,
                "row": row,
            }
            self._save_unlocked(data)

    def record_reuse(self, account_key: str, drink: str, topic: str, side: str, row: int) -> None:
        """在全部话题已完成后复用话题时更新最近一次尝试时间。"""
        with self._lock:
            data = self._load_unlocked()
            drink_records = data["accounts"].setdefault(account_key, {}).setdefault(drink, {})
            existing = drink_records.get(topic)
            if isinstance(existing, dict):
                existing["attempted_at"] = self._now_iso()
                existing["side"] = side
                existing["row"] = row
            else:
                drink_records[topic] = {
                    "attempted_at": self._now_iso(),
                    "confirmed_at": None,
                    "side": side,
                    "row": row,
                }
            self._save_unlocked(data)

    def confirm(self, account_key: str, drink: str, topic: str, side: str, row: int) -> None:
        """在对白切换确认后落盘确认时间戳。"""
        with self._lock:
            data = self._load_unlocked()
            drink_records = data["accounts"].setdefault(account_key, {}).setdefault(drink, {})
            existing = drink_records.get(topic)
            now = self._now_iso()
            if isinstance(existing, dict):
                existing["confirmed_at"] = now
                existing["side"] = side
                existing["row"] = row
            else:
                drink_records[topic] = {
                    "attempted_at": now,
                    "confirmed_at": now,
                    "side": side,
                    "row": row,
                }
            self._save_unlocked(data)


class TeaBreak:
    """封装茶歇一刻的特饮选择、秘方购买解锁与话题推进逻辑。"""

    def __init__(
        self,
        task,
        *,
        auto_buy_recipe: bool = False,
        history_path: str | Path | None = None,
        arrow_image: str | Path | None = None,
    ):
        self.task = task
        self.auto_buy_recipe = auto_buy_recipe
        self.history_path = Path(history_path) if history_path is not None else TOPIC_HISTORY_PATH
        self.arrow_image = _resolve_arrow_path(arrow_image)

    def read(self, bounds, match=None, frame=None):
        """在指定归一化区域执行 OCR。"""
        x, y, to_x, to_y = bounds
        return self.task.ocr(x=x, y=y, to_x=to_x, to_y=to_y, match=match, frame=frame)

    def wait(self, condition, timeout, reason):
        """等待条件满足，超时则抛出带原因的 TeaBlocked。"""
        result = self.task.wait_until(condition, time_out=timeout, settle_time=0)
        if not result:
            raise TeaBlocked(reason)
        return result

    def one(self, bounds, match, frame=None):
        """仅当区域内恰好命中 1 个 OCR 框时返回该框。"""
        boxes = self.read(bounds, match, frame)
        return boxes[0] if len(boxes) == 1 else None

    def click(self, point, *coordinates, **kwargs):
        """执行点击；若输入层显式返回 False 则及时受阻。"""
        if self.task.click(point, *coordinates, **kwargs) is False:
            name = kwargs.get("name") or getattr(point, "name", "")
            raise TeaBlocked(f"拒绝点击：{name}" if name else "拒绝点击")

    def click_relative(self, x, y, name, after_sleep=0):
        """按相对坐标比例换算为客户区像素后点击。"""
        self.click(round(self.task.width * x), round(self.task.height * y), name=name, after_sleep=after_sleep)

    def open_recipe_tab(self):
        """通过 F6 打开商店并切换至「定向调整」页签。"""
        shop_marker = (0.034, 0.130, 0.135, 0.195)
        self.task.send_key("f6", down_time=0.15)

        def shop_tab():
            frame = self.task.frame
            if self.read(shop_marker, "当季风潮", frame):
                return self.one(SHOP_TAB, "定向调整", frame)
            return None

        def selected():
            frame = self.task.frame
            return warm_fraction(frame, SHOP_TAB_HIGHLIGHT) > 0.35 and self.one(SHOP_TAB, "定向调整", frame)

        self.wait(shop_tab, 8, "未确认 F6 商店和定向调整页签")
        for alt in (False, True):
            if selected():
                return
            tab = self.wait(shop_tab, 2, "切换前未确认定向调整页签仍可见")
            # 悬停片刻确保商店侧栏接收指针移动事件后再点击。
            x = round(self.task.width * 0.073)
            y = round(tab.y + tab.height / 2)
            self.task.move(x, y)
            self.task.sleep(0.25)
            if selected():
                return
            if not shop_tab():
                raise TeaBlocked("移动指针后未确认仍在 F6 商店")
            self.click(x, y, name="定向调整", alt=alt)
            if self.task.wait_until(selected, time_out=3, settle_time=0):
                return
            if not alt:
                self.task.log_info("茶歇：定向调整首点未切换，改用 Alt 点击重试")
        raise TeaBlocked("定向调整点击及 Alt 重试后，仍未确认已切到商品页")

    def dismiss_and_wait(
        self,
        *,
        initial_target,
        still_showing,
        find_dismiss,
        done,
        reason,
        label,
        settle=0.9,
        attempts=3,
        wait_each=2.5,
        allow_back=True,
    ):
        """待提示弹层渐入动画稳定后关闭并校验退回目标界面，必要时重试或按 ESC。"""
        if settle > 0:
            self.task.sleep(settle)
        if result := done():
            return result
        target = initial_target
        for attempt in range(1, attempts + 1):
            frame = self.task.frame
            if not still_showing(frame):
                break
            if allow_back and attempt == attempts:
                self.task.log_info(f"茶歇：{label}点击未关闭，改用 ESC 重试（第 {attempt}/{attempts} 次）")
                self.task.back()
            else:
                fresh = find_dismiss(frame)
                if fresh is not None:
                    target = fresh
                if attempt > 1:
                    self.task.log_info(f"茶歇：{label}仍未关闭，重试点击（第 {attempt}/{attempts} 次）")
                self.click(target)
            if result := self.task.wait_until(done, time_out=wait_each, settle_time=0):
                return result
        return self.wait(done, 3, reason)

    def buy_recipe(self, drink):
        """前往 F6 商店购买当期特饮对应的专属秘方后退回活动层。"""
        self.open_recipe_tab()
        current = self.wait(
            lambda: self.one((0.178, 0.276, 0.305, 0.321), re.compile(r".{2,}[·・.\s]?秘\s*方\s*$")),
            5,
            "定向调整第一格未识别到秘方",
        )
        title = compact(current.name)
        if title != drink + "秘方":
            raise TeaBlocked(f"商店首格 {current.name} 与当期特饮 {drink} 不符")
        receipt_kind, receipt_box = "done", None

        def modal_receipt_button(frame):
            receipt = " ".join(box.name for box in self.read(MODAL, frame=frame))
            if title in compact(receipt) and re.search(r"获\s*得\s*(?:道\s*具|物\s*品)|购买成功", receipt):
                return True, self.one(MODAL_BUTTONS, re.compile(r"^\s*确\s*认\s*$"), frame)
            return False, None

        if self.read(FIRST_PRODUCT, re.compile(r"售\s*罄|限\s*购\s*0|已\s*购\s*买")):
            self.task.log_info(f"茶歇：商店已无可购买的 {current.name}")
        else:
            self.wait(
                lambda: self.read(FIRST_PRODUCT, re.compile(r"限\s*购\s*1\b")),
                3,
                "第一格秘方的限购数量无法确认",
            )
            self.click(current)
            purchase = self.wait(
                lambda: self.modal_button(title, re.compile(r"购\s*买|兑\s*换"), r"确认|购买|兑换"),
                6,
                f"未确认 {current.name} 的购买弹窗",
            )
            self.click(purchase)

            def purchased():
                frame = self.task.frame
                if self.read(RECIPE_REWARD_TITLE, RECIPE_REWARD_HEADER, frame):
                    if dismiss := self.one(RECIPE_REWARD_DISMISS, CLICK_BLANK_CLOSE, frame):
                        return ("reward", dismiss)
                    return None
                matched_modal, confirm = modal_receipt_button(frame)
                if matched_modal:
                    return ("modal", confirm) if confirm else ("done", None)
                if (
                    self.one(SHOP_TAB, "定向调整", frame)
                    and self.read(FIRST_PRODUCT, re.compile(r"售\s*罄|限\s*购\s*0|已\s*购\s*买"), frame)
                    and any(compact(box.name) == title for box in self.read(FIRST_PRODUCT, frame=frame))
                ):
                    return ("done", None)
                return None

            receipt_kind, receipt_box = self.wait(purchased, 8, f"{current.name} 已提交购买，待确认结果")
            self.task.log_info(f"茶歇：{current.name} 已出现购买结果，回水吧核对专属秘方")

        def after_receipt():
            frame = self.task.frame
            if self.read(RECIPE_REWARD_TITLE, RECIPE_REWARD_HEADER, frame):
                return None
            if self.modal_button(title, re.compile(r"购\s*买|兑\s*换"), r"确认|购买|兑换", frame=frame):
                return "detail"
            if warm_fraction(frame, SHOP_TAB_HIGHLIGHT) > 0.35 and self.one(SHOP_TAB, "定向调整", frame):
                return "catalog"
            return None

        if receipt_kind == "reward":
            page = self.dismiss_and_wait(
                initial_target=receipt_box,
                still_showing=lambda frame: bool(self.read(RECIPE_REWARD_TITLE, RECIPE_REWARD_HEADER, frame)),
                find_dismiss=lambda frame: self.one(RECIPE_REWARD_DISMISS, CLICK_BLANK_CLOSE, frame),
                done=after_receipt,
                reason="关闭到账页后未确认已回到商店",
                label="到账页",
                allow_back=True,
            )
        elif receipt_kind == "modal":
            page = self.dismiss_and_wait(
                initial_target=receipt_box,
                still_showing=lambda frame: modal_receipt_button(frame)[1] is not None,
                find_dismiss=lambda frame: modal_receipt_button(frame)[1],
                done=after_receipt,
                reason="关闭到账页后未确认已回到商店",
                label="购买结果弹窗",
                allow_back=False,
            )
        else:
            page = self.wait(after_receipt, 5, "关闭到账页后未确认已回到商店")

        if page == "detail":
            self.task.back()
            self.wait(lambda: after_receipt() == "catalog", 5, "关闭秘方详情后未确认已回到商店")
        self.task.back()
        self.wait(lambda: self.task.is_free_layer(time_out=0.1), 8, "离开商店后未回到活动层")

    def leave_water_bar(self):
        """从饮品解锁材料页或水吧列表退回活动层。"""
        self.task.back()

        def after_back():
            if self.task.is_free_layer(time_out=0.1):
                return "layer"
            if (
                not self.read(MATERIAL_TITLE, "解锁所需道具")
                and self.read(DRINK_LIST_HEADER, "经典饮品")
                and self.read(DRINK_INFO, "水吧详情")
            ):
                return "list"
            return None

        if self.wait(after_back, 6, "退出解锁页后未确认水吧或活动层") == "list":
            self.task.back()
            self.wait(lambda: self.task.is_free_layer(time_out=0.1), 8, "退出水吧后未回到活动层")

    def modal_button(self, title, context, buttons, frame=None):
        """仅当弹窗文案同时包含目标名称与语义上下文时返回匹配按钮。"""
        text = " ".join(box.name for box in self.read(MODAL, frame=frame))
        if title in compact(text) and context.search(text):
            return self.one(MODAL_BUTTONS, re.compile(rf"^\s*(?:{buttons})\s*$"), frame=frame)
        return None

    def select_drink(self, expected):
        """在水吧选中「当期特饮」首格并核对饮品名与操作按钮。"""
        heading = self.wait(
            lambda: self.one((0.018, 0.13, 0.23, 0.84), "当期特饮"),
            8,
            "水吧未识别到当期特饮",
        )
        y = (heading.y + heading.height) / self.task.height + 0.09
        if y > 0.92 or not self.read(DRINK_LIST_HEADER, "经典饮品"):
            raise TeaBlocked("未确认当期特饮首格在可见的水吧内")
        self.click_relative(0.057, y, "当期特饮首格", after_sleep=0.7)

        def current_selection():
            action = self.one(DRINK_ACTION, re.compile(r"^\s*(?:制\s*作|未\s*解\s*锁)\s*$"))
            titles = [
                compact(box.name)
                for box in self.read(DRINK_TITLE)
                if re.fullmatch(r"[\u4e00-\u9fff]{2,12}", compact(box.name))
            ]
            if action and len(titles) == 1 and (not expected or expected == titles[0]):
                return titles[0], action
            return None

        return self.wait(current_selection, 6, "当期特饮名称或操作按钮无法确认")

    def read_recipe_inventory(self, drink):
        """打开「饮品解锁」材料页并读取当前特饮专属秘方的持有数量。"""
        unlock = self.wait(lambda: self.one(DRINK_INFO, "饮品解锁"), 4, "未找到饮品解锁入口")
        self.click(unlock)
        self.wait(lambda: self.one(MATERIAL_TITLE, "解锁所需道具"), 6, "未确认饮品解锁材料页")
        material = self.wait(
            lambda: next((box for box in self.read(MATERIAL_FIRST) if compact(box.name) == drink + "秘方"), None),
            4,
            "未确认第一项是当前饮品专属秘方",
        )
        count = self.wait(
            lambda: self.one(MATERIAL_COUNT, re.compile(r"^\s*\d+\s*[/／]\s*1\s*$")),
            4,
            "未读到专属秘方数量",
        )
        return material, int(re.split(r"[/／]", count.name, maxsplit=1)[0])

    def unlock(self, drink, material):
        """勾选专属秘方并完成饮品解锁，最终返回可点击的「制作」按钮。"""
        if warm_fraction(self.task.frame, MATERIAL_CHECK) < 0.20:
            self.click(material)
            self.wait(
                lambda: warm_fraction(self.task.frame, MATERIAL_CHECK) >= 0.20,
                4,
                "未确认已勾选当前饮品的专属秘方",
            )
        button = self.wait(
            lambda: self.one(DRINK_ACTION, re.compile(r"^\s*解\s*锁\s*$")),
            5,
            "专属秘方就绪后未出现解锁按钮",
        )
        self.click(button)

        def drink_action(frame):
            if not self.read(MATERIAL_TITLE, "解锁所需道具", frame) and any(
                compact(box.name) == drink for box in self.read(DRINK_TITLE, frame=frame)
            ):
                return self.one(DRINK_ACTION, re.compile(r"^\s*(?:制\s*作|已\s*获\s*得)\s*$"), frame)
            return None

        def unlock_result():
            frame = self.task.frame
            if self.read(UNLOCK_SUCCESS_TITLE, UNLOCK_SUCCESS_HEADER, frame):
                if any(compact(box.name) == drink for box in self.read(UNLOCK_SUCCESS_DRINK, frame=frame)):
                    close = self.one(UNLOCK_SUCCESS_DISMISS, CLICK_BLANK_CLOSE, frame)
                    return ("unlocked", close) if close else None
                return None
            action = drink_action(frame)
            return ("action", action) if action else None

        def after_unlock():
            if result := unlock_result():
                return result
            confirm = self.modal_button(drink + "秘方", re.compile(r"解\s*锁|消\s*耗"), r"确认|解锁")
            return ("confirm", confirm) if confirm else None

        state, next_button = self.wait(after_unlock, 8, "待确认专属秘方解锁结果")
        if state == "confirm":
            self.click(next_button)
            state, next_button = self.wait(unlock_result, 8, "确认后未识别到当前饮品的解锁结果")
        if state == "unlocked":
            self.task.log_info(f"茶歇：已识别 {drink} 解锁成功，关闭提示")
            _, next_button = self.dismiss_and_wait(
                initial_target=next_button,
                still_showing=lambda frame: bool(self.read(UNLOCK_SUCCESS_TITLE, UNLOCK_SUCCESS_HEADER, frame)),
                find_dismiss=lambda frame: self.one(UNLOCK_SUCCESS_DISMISS, CLICK_BLANK_CLOSE, frame),
                done=lambda: result if (result := unlock_result()) and result[0] == "action" else None,
                reason="关闭解锁提示后未识别到同一饮品的操作页",
                label=f"{drink}解锁提示",
                allow_back=True,
            )
        if compact(next_button.name) == "制作":
            return next_button

        self.task.log_info(f"茶歇：{drink} 已获得，退出详情页后重新选择当期特饮")
        self.task.back()

        def after_detail():
            frame = self.task.frame
            if self.read(DRINK_LIST_HEADER, "经典饮品", frame) and self.read(DRINK_INFO, "水吧详情", frame):
                return "list"
            if self.task.is_free_layer(time_out=0.1):
                return "layer"
            return None

        page = self.wait(after_detail, 8, "退出已获得详情后未确认水吧或活动层")
        selected = self.select_drink(drink) if page == "list" else self.open_tea(TEA_TITLE, expected=drink)
        if selected is None:
            return None
        _, make = selected
        if compact(make.name) != "制作":
            raise TeaBlocked(f"{drink} 已获得，返回水吧后仍未识别到制作按钮")
        return make

    def dialogue_topics(self, frame):
        """提取画面中的话题选项卡片及高置信度中文标题。"""
        cards = option_cards(frame)
        labeled = []
        for side, row, state, (x1, y1, x2, y2) in cards:
            ocr_x2 = min(x2 - 0.015, x1 + 0.82 * (x2 - x1))
            boxes = self.read((x1 + 0.03, y1 + 0.005, ocr_x2, y2 - 0.005), frame=frame)
            if len(boxes) != 1 or boxes[0].confidence < 0.85:
                continue
            label = compact(boxes[0].name)
            if re.fullmatch(r"[\u4e00-\u9fff]{3,14}", label):
                labeled.append((side, row, state, label, (x1, y1, x2, y2)))
        return cards, labeled

    def dialogue_controls(self, frame):
        """确认右上角「自动」「跳过」对白控件存在。"""
        controls = {compact(box.name) for box in self.read(DIALOGUE_CONTROLS, frame=frame)}
        return {"自动", "跳过"} <= controls

    def dialogue_subtitle(self, frame):
        """读取底部对白字幕文本，用于确认点击话题后是否切句。"""
        subtitle = compact("".join(box.name for box in self.read(DIALOGUE_SUBTITLE, frame=frame)))
        return subtitle if re.search(r"[\u4e00-\u9fff]{4,}", subtitle) else None

    def drink_result(self, frame):
        """检测「饮品加成」结算页与「确认」按钮。"""
        return self.read((0.40, 0.30, 0.70, 0.382), "饮品加成", frame) and self.one(
            (0.60, 0.645, 0.78, 0.718),
            re.compile(r"^\s*确\s*认\s*$"),
            frame,
        )

    def choose_dialogue_topic(self, store: TeaTopicStore, account_key: str, drink: str, labeled, subtitle):
        """结合视觉状态与账号级历史记录选择话题并校验对白切换。"""
        records = store.get_drink_records(account_key, drink)
        used_topics = set(records.keys())
        used_slots = {
            (record.get("side"), record.get("row"))
            for record in records.values()
            if record.get("side") and record.get("row") is not None
        }
        confirmed_topics = {topic for topic, record in records.items() if record.get("confirmed_at")}
        confirmed_slots = {
            (record.get("side"), record.get("row"))
            for record in records.values()
            if record.get("confirmed_at") and record.get("side") and record.get("row") is not None
        }

        fresh = [item for item in labeled if item[2] in ("special", "available")]
        done_cards = [item for item in labeled if item[2] == "done"]
        clickable = fresh + done_cards
        eligible = [item for item in fresh if (item[0], item[1]) not in used_slots and item[3] not in used_topics]
        all_completed = (
            len(clickable) >= 4
            and all(record.get("confirmed_at") for record in records.values())
            and (bool(done_cards) or bool(records))
            and all(
                item[2] == "done" or (item[0], item[1]) in confirmed_slots or item[3] in confirmed_topics
                for item in clickable
            )
        )
        reusing = False
        if eligible:
            side, row, state, label, (x1, y1, x2, y2) = min(eligible, key=slot_priority)
            # 在点击前先占位，避免对白已推进但结果尚未回读时中断导致重复尝试。
            store.reserve_fresh(account_key, drink, label, side, row)
        elif all_completed:
            reusing = True
            side, row, state, label, (x1, y1, x2, y2) = min(clickable, key=slot_priority)
            store.record_reuse(account_key, drink, label, side, row)
        else:
            raise TeaBlocked("没有可确认且未尝试过的茶歇话题，等待手动选择")

        self.click_relative((x1 + x2) / 2, (y1 + y2) / 2, label)
        if reusing:
            self.task.log_info(f"茶歇：{drink} 全部话题已完成，容错复用 {label}（{side} {row} {state}）")
        else:
            self.task.log_info(f"茶歇：已点击 {drink} · {label}（{side} {row} {state}），等待对白切换")

        def started():
            current = self.task.frame
            if self.drink_result(current):
                return True
            if not self.dialogue_controls(current) or len(option_cards(current)) >= 4:
                return False
            after = self.dialogue_subtitle(current)
            return bool(after and after != subtitle)

        self.wait(started, 10, f"{label} 点击后未确认对白切换，已保留点击记录")
        store.confirm(account_key, drink, label, side, row)
        self.task.log_info(f"茶歇：已确认 {drink} · {label} 切换对白")

    def dialogue(self, drink):
        """打开当前账号的话题记录存储并推进茶歇对白直至确认饮品加成。"""
        store = TeaTopicStore(
            self.history_path,
            warn=getattr(self.task, "log_warning", None),
        )
        account_key = resolve_tea_account_key(self.task)
        return self.advance_dialogue(drink, store, account_key=account_key)

    def advance_dialogue(self, drink, store: TeaTopicStore, *, account_key: str = "default"):
        """推进茶歇对白、选出唯一话题并交由原生方法确认饮品加成页。"""
        if not self.arrow_image.is_file():
            raise TeaBlocked("无法读取对白箭头样本")
        arrow = cv2.imdecode(np.frombuffer(self.arrow_image.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
        if arrow is None:
            raise TeaBlocked("无法读取对白箭头样本")
        chosen = False
        confirmed_make = False
        deadline = monotonic() + 150
        next_click = monotonic() + 3
        previous_menu = None
        while monotonic() < deadline:
            frame = self.task.frame
            if self.dialogue_controls(frame):
                cards, labeled = self.dialogue_topics(frame)
                if len(cards) >= 4 or labeled:
                    menu = tuple(item[:4] for item in labeled)
                    if (
                        not chosen
                        and len(menu) >= 4
                        and len(menu) == len(cards)
                        and len({item[3] for item in menu}) == len(menu)
                        and menu == previous_menu
                        and (subtitle := self.dialogue_subtitle(frame))
                    ):
                        self.choose_dialogue_topic(store, account_key, drink, labeled, subtitle)
                        chosen = True
                        next_click = monotonic() + 3
                    previous_menu = menu
                else:
                    previous_menu = None
                    if (
                        monotonic() >= next_click
                        and (point := find_arrow(frame, arrow))
                        and self.read(DIALOGUE_SUBTITLE, frame=frame)
                    ):
                        self.click(*point, name="茶歇对白向下箭头")
                        next_click = monotonic() + 3
            elif self.drink_result(frame):
                if not chosen:
                    self.task.log_warning("茶歇：已到饮品加成，本轮未识别到可选话题")
                self.task.log_info("茶歇：已到饮品加成，交回原生确认")
                # 给结算结果页留出短暂停顿，减少过早点击被动画吞掉导致的重试。
                self.task.sleep(0.7)
                if not self.task._confirm_drink_result():
                    raise TeaBlocked("饮品加成确认后未返回活动层")
                return True
            else:
                previous_menu = None
                if not confirmed_make and (
                    confirm := self.modal_button(drink, re.compile(r"制\s*作|饮\s*用|享\s*用"), r"确认")
                ):
                    self.click(confirm)
                    confirmed_make = True
                    next_click = monotonic() + 3
            self.task.sleep(0.6)
        raise TeaBlocked("对白未在时限内到达已确认的饮品加成")

    def open_tea(self, entry_match, expected=None):
        """在活动层定位茶歇一刻入口，已 1/1 时返回 None，否则打开水吧选中当期特饮。"""
        entries = self.wait(
            lambda: self.task.wait_ocr(match=entry_match, time_out=1),
            5,
            "未找到茶歇一刻入口",
        )
        entry = next((box for box in entries if TEA_TITLE.search(box.name)), None)
        if entry is None:
            raise TeaBlocked("未确认茶歇一刻入口")
        h = entry.height
        count_box = self.task.box_of_screen(
            max(0, (entry.x - h) / self.task.width),
            max(0, (entry.y - h / 2) / self.task.height),
            min(1, (entry.x + entry.width + 4 * h) / self.task.width),
            min(1, (entry.y + 3 * h) / self.task.height),
        )
        if re.search(r"1\s*[/／]\s*1\s*$", entry.name) or self.task.ocr(
            match=re.compile(r"^\s*1\s*[/／]\s*1\s*$"),
            box=count_box,
        ):
            self.task.log_info("茶歇一刻 1/1：今日喝水已完成，跳过重复制作")
            return None
        self.task.click_with_key("alt", entry, after_sleep=0.5)
        return self.select_drink(expected)

    def prepare_make(self, entry_match, drink, action):
        """确保当期特饮处于可制作状态；未解锁时按开关补买秘方并解锁。"""
        if compact(action.name) == "制作":
            return action
        material, count = self.read_recipe_inventory(drink)
        if count:
            return self.unlock(drink, material)

        if not self.auto_buy_recipe:
            self.leave_water_bar()
            raise TeaBlocked(f"{drink} 尚未解锁且专属秘方为 0/1，未开启「茶歇自动购买特饮秘方」")
        if callable(getattr(self.task, "is_adb", None)) and self.task.is_adb():
            self.leave_water_bar()
            raise TeaBlocked("ADB 模式暂不支持自动按 F6 打开商店补买秘方")

        self.task.log_info(f"茶歇：{drink} 尚未解锁，专属秘方为 0/1，前往商店补买")
        self.leave_water_bar()
        self.buy_recipe(drink)
        selected = self.open_tea(entry_match, expected=drink)
        if selected is None:
            return None
        _, action = selected
        if compact(action.name) == "制作":
            return action
        material, count = self.read_recipe_inventory(drink)
        if not count:
            raise TeaBlocked(f"回到水吧后仍未持有 {drink} 专属秘方")
        self.task.log_info(f"茶歇：已在水吧确认持有 {drink} 专属秘方 {count}/1")
        return self.unlock(drink, material)

    def run(self, enter_func, entry_match):
        """执行完整茶歇流程：移动定位 → 选中特饮 → 准备制作 → 对白选话题 → 确认返回。"""
        frame = self.task.frame
        if (
            frame is None
            or frame.shape[:2] != (self.task.height, self.task.width)
            or abs(self.task.width / self.task.height - 16 / 9) > 0.06
        ):
            raise TeaBlocked("茶歇画面与游戏客户区尺寸不匹配，或画面不是 16:9")
        enter_func(after_sleep=1)
        selected = self.open_tea(entry_match)
        if selected is None:
            return True
        drink, action = selected
        action = self.prepare_make(entry_match, drink, action)
        if action is None:
            return True
        self.click(action)
        duplicate = self.task._skip_active_food_buff()
        if duplicate is True:
            return True
        if duplicate is False:
            raise TeaBlocked("已有同名饮品增益，未确认已退出覆盖提示")
        return self.dialogue(drink)


def run_tea_break_flow(task, *, enter_func, entry_match):
    """接入活动层日常的茶歇入口；受阻时截图并记为待核查，不阻断后续日常。"""
    cfg = getattr(task, "config", None)
    auto_buy = bool(cfg.get("茶歇自动购买特饮秘方", False)) if isinstance(cfg, dict) else False
    try:
        return TeaBreak(task, auto_buy_recipe=auto_buy).run(enter_func, entry_match)
    except _STOP_EXCEPTIONS:
        raise
    except TeaBlocked as error:
        task.info_set("茶歇", str(error))
        task.log_warning(f"茶歇流程未完成（待核查）：{error}")
        try:
            task.screenshot("tea_break_blocked")
        except _STOP_EXCEPTIONS:
            raise
        except Exception as screenshot_error:
            task.log_warning(f"茶歇：保存受阻截图失败，{screenshot_error}")
        return "待核查"
