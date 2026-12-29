"""Continuous PC movement with prompt release even during blocked capture."""

from contextlib import contextmanager
import math
import threading
import time

from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.ActivityNavigationMixin import _ActivityNavigationFailed


class _ActivityHoldInterrupted(_ActivityNavigationFailed):
    """A paused hold cannot resume: its position and duration are no longer known."""


class _ActivityUserTakeover(_ActivityHoldInterrupted):
    """Let the user keep the foreground game until they resume the assistant."""


class _ActivityKeyHold:
    poll_seconds = 0.02

    def __init__(self, task, backend, key, *, deadline=None):
        self.task = task
        self.executor = task.executor
        self.owner = getattr(self.executor, 'current_task', None)
        self.backend = backend
        self.key = key
        self.deadline = deadline
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._worker = None
        self._pressed = False
        self._movement_session = None
        self._interrupted = self._release_error = None
        self._takeover_paused = False

    def _interrupt_reason(self):
        # Do not call SDK sleep/check_enabled here: the former blocks for an
        # entire pause and the latter can wait or mutate current_task.
        exit_event = getattr(self.executor, 'exit_event', None)
        if exit_event is not None and exit_event.is_set():
            return FinishedException()
        current = getattr(self.executor, 'current_task', None)
        if self.owner is not None and (current is not self.owner or not self.owner._enabled):
            return TaskDisabledException()
        if (getattr(self.executor, 'paused', False)
                or (current is not None and current.paused)):
            return _ActivityHoldInterrupted('持续按键因暂停中断；恢复后需重新确认当前位置')
        try:
            taken_over = self.backend.activity_movement_taken_over(self._movement_session)
        except Exception as error:
            reason = _ActivityNavigationFailed('无法检查游戏前后台状态，已停止持续移动')
            reason.add_note('Foreground check failed: ' + repr(error))
            return reason
        if taken_over:
            return _ActivityUserTakeover('游戏已切回前台，已松开方向键和Alt并暂停；继续助手后重新确认路线')
        if self.deadline is not None and time.monotonic() >= self.deadline:
            return _ActivityNavigationFailed('持续按键达到时限，已停止移动')
        return None

    def _release_locked(self):
        # Mark each output before calling it so cleanup remains exactly once
        # even if the backend raises after partially sending a Windows message.
        error = None
        # Release movement first; the backend keeps Alt through settling, then
        # lifts it immediately before focus cleanup while Unity can accept UP.
        if self._pressed:
            self._pressed = False
            try:
                self.backend.do_send_key_up(self.key)
            except BaseException as release_error:
                error = release_error
        session, self._movement_session = self._movement_session, None
        try:
            self.backend.end_activity_movement(session)
        except BaseException as cleanup_error:
            if error is None:
                error = cleanup_error
            else:
                error.add_note('Movement cleanup also failed: ' + repr(cleanup_error))
        if error is not None:
            raise error

    def _check_locked(self):
        if self._interrupted is None:
            self._interrupted = self._interrupt_reason()
        if self._interrupted is not None:
            self._stop.set()
            try:
                self._release_locked()
            except BaseException as error:
                self._release_error = error
                self._interrupted.add_note('Movement release also failed: ' + repr(error))
            if (isinstance(self._interrupted, _ActivityUserTakeover)
                    and self._release_error is None and not self._takeover_paused):
                self._takeover_paused = True
                # Only request pause after releasing every owned input. SDK
                # pause signals the UI and wakes capture waits; do not perform
                # any SDK sleep in this watcher thread.
                try:
                    self.executor.pause()
                except Exception as error:
                    # A UI/pause failure must not turn takeover into an
                    # ordinary recoverable route failure which sends ESC.
                    if self.owner is not None:
                        self.owner._enabled = False
                    self._interrupted = TaskDisabledException()
                    self._interrupted.add_note('Pause for manual takeover failed: ' + repr(error))
                    return self._interrupted
                log = getattr(self.task, 'log_info', None)
                if callable(log):
                    log(str(self._interrupted))
        return self._interrupted

    def _raise_interruption(self, reason):
        if isinstance(reason, _ActivityUserTakeover):
            if self._release_error is not None:
                raise self._release_error
            # Block the task thread at the SDK pause gate, with no held key.
            # Otherwise the ordinary failed-route handler could immediately
            # ESC out, reenter the room and steal control back from the user.
            self.task.sleep(0.01)
        raise reason

    def _watch(self):
        # A screenshot/OCR call can block in the SDK's pause wait. Release on
        # this small watcher rather than waiting for the task thread to return.
        while True:
            interval = self.poll_seconds
            if self.deadline is not None:
                interval = min(interval, max(0, self.deadline - time.monotonic()))
            if self._stop.wait(interval):
                return
            with self._lock:
                if self._check_locked() is not None:
                    return

    def start(self):
        with self._lock:
            reason = self._check_locked()
            if reason is not None:
                self._raise_interruption(reason)
            self._movement_session = self.backend.begin_activity_movement()
            # Activation has a short settle time. Recheck before pressing a
            # key if cancellation, pause or the hard deadline arrived there.
            reason = self._check_locked()
            if reason is not None:
                self._raise_interruption(reason)
            self._pressed = True
            self.backend.do_send_key_down(self.key)
        self._worker = threading.Thread(target=self._watch, name='ActivityKeyRelease', daemon=True)
        self._worker.start()

    def checkpoint(self):
        with self._lock:
            reason = self._check_locked()
            release_error = self._release_error
        if reason is not None:
            self._raise_interruption(reason)
        if release_error is not None:
            raise release_error

    def wait(self, seconds):
        if not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds < 0:
            raise ValueError('持续按键等待时间无效')
        deadline = time.monotonic() + seconds
        while True:
            self.checkpoint()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            # This wait never invokes SDK sleep_check or any mouse operation.
            time.sleep(min(self.poll_seconds, remaining))

    def close(self):
        self._stop.set()
        try:
            with self._lock:
                self._release_locked()
        finally:
            if self._worker is not None:
                self._worker.join(timeout=0.25)


class ActivityContinuousInputMixin:
    @contextmanager
    def _corner_hold_key(self, key, *, deadline=None):
        """Hold once; pause/cancel releases and permanently invalidates this hold.

        While inside, use hold.wait/checkpoint rather than SDK sleep. Check
        before and after capture/OCR; the watcher releases during blocking work.
        An optional monotonic deadline also releases during blocked capture.
        The caller must re-observe position after an interrupted context.
        """
        from src.interaction.Gf2Interaction import Gf2Interaction

        if key not in ('m', 'w', 's', 'd'):
            raise ValueError('活动区导航按键超出允许范围')
        if deadline is not None and (not isinstance(deadline, (int, float)) or not math.isfinite(deadline)):
            raise ValueError('持续按键截止时间无效')
        if self.__dict__.get('_corner_active_hold') is not None:
            raise _ActivityNavigationFailed('活动区持续按键尚未释放，拒绝叠加输入')
        self.sleep(0.01)
        self.executor.reset_scene()
        backend = self.executor.interaction
        if not isinstance(backend, Gf2Interaction):
            raise _ActivityNavigationFailed('当前输入方式不支持保持镜头的活动区导航')
        hold = _ActivityKeyHold(self, backend, key, deadline=deadline)
        self._corner_active_hold = hold
        primary_error = None
        try:
            hold.start()
            yield hold
            hold.checkpoint()
        except BaseException as error:
            primary_error = error
            raise
        finally:
            try:
                hold.close()
            except BaseException as cleanup_error:
                if primary_error is None:
                    raise
                primary_error.add_note('Movement cleanup also failed: ' + repr(cleanup_error))
            finally:
                self._corner_active_hold = None
        self.sleep(0.01)
