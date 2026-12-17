"""用重叠视野的编号和位置跟踪关卡，分开记录点击、已发起和已确认。"""

from collections import Counter
from enum import Enum, auto

from src.tasks.map_cards import State, same_view


class VisitResult(Enum):
    """详情操作的结果。发起流程后还需要回图确认首通。"""

    STARTED = auto()
    NO_REWARD = auto()
    UNCERTAIN = auto()


def _shift(previous, current, direction, tolerance, returning=False):
    """用共同关卡估算位移。无法对齐时返回 None，和确认原地未动区分开。"""
    before = Counter(c.name for c in previous if c.name and not c.edge)
    after = Counter(c.name for c in current if c.name and not c.edge)
    if returning and before and after and before.keys().isdisjoint(after):
        # 连续前进可能跳过整屏。不能用一个未读到编号的图标把两张图拼起来。
        return None
    offsets = []
    for old in previous:
        for new in current:
            if old.edge or new.edge or abs(old.center[1] - new.center[1]) > tolerance:
                continue
            if old.name and new.name and old.name != new.name:
                continue
            if old.lock and new.lock:
                dx = old.lock[0] - new.lock[0]
            elif (old.lock and not old.lock_zone) or (new.lock and not new.lock_zone):
                # 单独的挂锁与编号中心不在同一点，不能直接用两者估算拖动量。
                continue
            else:
                dx = old.center[0] - new.center[0]
            if direction * dx >= -tolerance:
                unique = old.name and old.name == new.name and before[old.name] == after[old.name] == 1
                offsets.append((dx, bool(unique)))
    if not offsets:
        return None

    def rank(pair):
        dx, _ = pair
        close = [(abs(delta - dx), same) for delta, same in offsets if abs(delta - dx) <= tolerance]
        # 等距排列时，下一关可能接近上一关原来的位置。优先选整行位移更一致的匹配。
        return sum(s for _, s in close), len(close), -sum(d for d, _ in close), -abs(dx)

    best = max(offsets, key=rank)
    shift, _ = best
    unique, count, *_ = rank(best)
    if not unique and count < 2 and abs(shift) > tolerance:
        return None
    return 0 if abs(shift) <= tolerance else shift


class MapProgress:
    """同一关最多两次常规选关、一次分区补试。发起后只能只读复核。"""

    NORMAL_ATTEMPTS = 2
    VERIFY_ATTEMPTS = 2

    def __init__(self):
        self.passed = set()
        self.started = set()
        self._confirmed_by_detail = set()
        self._verification_attempts = Counter()
        self.attempts = Counter()
        self.pending = {}
        self._last = []
        self._offset = 0
        self._names = {}
        self._anchors = {}
        self._locks = {}
        self._keys = {}

    @property
    def completed(self):
        return len(self.passed & self.started)

    def key(self, card):
        return self._keys.get(card.center, card.center)

    def confirm(self, key):
        self.passed.add(key)
        self.pending.pop(key, None)

    def record(self, key, outcome: VisitResult):
        """详情超时只消耗对应的尝试次数，不构成首通证据。"""
        if key in self.started:
            self._verification_attempts[key] += 1
        else:
            self.attempts[key] += 1
        if outcome == VisitResult.NO_REWARD:
            self._confirmed_by_detail.add(key)
            self.confirm(key)
        elif outcome == VisitResult.STARTED:
            self.started.add(key)

    def observe(self, cards, direction=0, tolerance=16, *, returning=False):
        """跟踪关卡位置，点击只用新画面的坐标。"""
        shift = _shift(self._last, cards, direction, tolerance, returning)
        stationary = not returning and not shift and (not direction or same_view(self._last, cards, tolerance))
        if shift is None and not stationary:
            # 旧坐标已失效。保留各关的记录，回查到同一关时仍能清除旧的挂锁记录。
            self._anchors.clear()
            self._locks.clear()
            self._offset = 0
        shift = shift or 0
        self._offset += shift
        # 原地等待详情失败后，OCR 抖动不能重置同一位置的重试上限。
        # 只有尚未发起操作、也没有首通证据的记录可以这样更正编号。
        retries = set()
        if stationary:
            retries = {
                k for k in self._keys.values() if self.attempts[k] and k not in self.started and k not in self.passed
            }
        self._last = cards
        self._keys = {}
        tracked = Counter(self._names.values())
        visible = Counter(c.name for c in cards)
        named = {name: k for k, name in self._names.items() if name and tracked[name] == visible[name] == 1}
        available = set(self._anchors).difference(named.values())
        for card in cards:
            key = named.get(card.name)
            if card.edge and card.state != State.LOCKED:
                # 明确属于已知关卡的勾可以解除待查，但不使用残缺坐标定位。
                if card.state == State.PASSED and key is not None:
                    self.confirm(key)
                continue
            x, y = card.center
            x += self._offset
            if key is None:
                key = self._match_position(card, available, retries, tolerance)
            if key is None:
                # 新关即便与旧关坐标完全相同，也必须有自己的操作记录。
                key = len(self._names)
            available.discard(key)
            self._names[key] = card.name or self._names.get(key, "")
            self._anchors[key] = (x, y, card.w)
            self._keys[card.center] = key
            if card.lock:
                self._locks[key] = (card.lock[0] + self._offset, card.lock[1])
            else:
                self._locks.pop(key, None)
            if card.state == State.PASSED:
                self.confirm(key)
                continue
            if card.state == State.LOCKED:
                # 即使之前检查过同一位置，新的挂锁也表示仍有前置未过。
                self.passed.discard(key)
                self._confirmed_by_detail.discard(key)
                reason = "前置未过"
            elif key in self.passed and key in self._confirmed_by_detail and card.state == State.OPEN:
                self.pending.pop(key, None)
                continue
            elif key in self.passed:
                reason = "与此前首通标记冲突"
            elif key in self.started:
                reason = "回图后未确认首通"
            elif self.attempts[key] > self.NORMAL_ATTEMPTS:
                reason = "分区复查后仍未能进入"
            elif self.attempts[key] == self.NORMAL_ATTEMPTS:
                reason = "等待分区复查后补试"
            else:
                reason = card.reason or "等待处理"
            self.pending[key] = f"{card.name or '关卡'}（{reason}，最近位置{card.center}）"
        return shift

    def _match_position(self, card, available, retries, tolerance):
        """缺号或重号时，按同一视野内的位置或挂锁匹配，每个旧位置只用一次。"""
        x, y = card.center
        x += self._offset
        nearby = []
        for key in available:
            px, py, width = self._anchors[key]
            different = card.name and self._names[key] and card.name != self._names[key]
            if different and (key not in retries or card.state != State.OPEN):
                continue
            if abs(py - y) <= tolerance and abs(px - x) <= max(tolerance, min(width, card.w) / 2):
                nearby.append(key)
            elif not different and key in self._locks:
                # 半张卡只看到锁，拖动后才读到编号。
                lx, ly = self._locks[key]
                lx -= self._offset
                if card.lock:
                    if abs(lx - card.lock[0]) <= tolerance and abs(ly - card.lock[1]) <= tolerance:
                        nearby.append(key)
                elif card.lock_zone:
                    left, top, right, bottom = card.lock_zone
                    if left <= lx < right and top <= ly <= bottom:
                        nearby.append(key)
        return min(nearby, key=lambda k: abs(self._anchors[k][0] - x), default=None)

    def target(self, cards, *, verify=False):
        for card in sorted(cards, key=lambda item: (item.x, item.y)):
            if card.state != State.OPEN or card.edge:
                continue
            key = self.key(card)
            if key in self.passed:
                continue
            if key in self.started:
                if verify and self._verification_attempts[key] < self.VERIFY_ATTEMPTS:
                    return card
                continue
            # 原地两次未进入，先处理其他关卡。仅在分区复查拿到新坐标后再试一次。
            if self.attempts[key] < self.NORMAL_ATTEMPTS or (verify and self.attempts[key] == self.NORMAL_ATTEMPTS):
                return card
        return None

    def blocked(self, reason):
        details = "、".join(self.pending.values())
        return RuntimeError(f"推图未完成，已确认首通 {self.completed} 个。{reason}。未确认项：{details or '地图边界'}")
