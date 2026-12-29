"""Game key messages and bounded activity input with pointer restoration."""

import logging
import math
import threading
import time
from contextlib import contextmanager

import win32api
import win32con

from ok.device.interaction_methods.genshin import GenshinInteraction
from src.interaction.foreground_scroll import scroll_in_foreground

logger = logging.getLogger(__name__)


class Gf2Interaction(GenshinInteraction):
    keyboard_activation_seconds = 0.15
    keyboard_release_seconds = 0.15
    ui_key_minimum_seconds = 0.2
    mouse_move_seconds = 0.05
    mouse_minimum_seconds = 0.12
    mouse_release_seconds = 0.08
    foreground_resync_delay_seconds = 0.05
    foreground_alt_wait_timeout = 0.5
    foreground_alt_poll_seconds = 0.02
    ui_keys = frozenset((ord('F'), ord('M'), win32con.VK_F2, win32con.VK_ESCAPE))
    movement_keys = frozenset((ord('W'), ord('S'), ord('D')))

    def __init__(self, capture, hwnd_window):
        self._key_lock = threading.RLock()
        self._resync_lock = threading.Lock()
        self._resync_pending = False
        self._synthetic_focus_dirty = False
        self._held_keys = {}
        self._public_keys = set()
        self._keyboard_active = False
        self._keyboard_closed = False
        self._activity_movement = None
        self._activity_input_depth = 0
        self._activity_alt_owned = False
        self._menu_pointer = None
        self._last_mouse_position = 0
        self._sent_key_codes = set()
        super().__init__(capture, hwnd_window)

    def _physical_alt_down(self):
        try:
            return bool(win32api.GetAsyncKeyState(win32con.VK_MENU) & 0x8000)
        except Exception:
            return False

    def _wait_for_physical_alt_release(self):
        deadline = time.monotonic() + self.foreground_alt_wait_timeout
        while self._physical_alt_down() and time.monotonic() < deadline:
            if self._keyboard_closed or not self.hwnd_window.is_foreground():
                return False
            time.sleep(self.foreground_alt_poll_seconds)
        return not self._physical_alt_down()

    def _post_active_messages(self):
        # Match Windows' native activation order: app active -> window active -> focus.
        self._synthetic_focus_dirty = True
        self._attempt_input_cleanup((
            lambda: self.post(win32con.WM_ACTIVATEAPP, 1, 0),
            lambda: self.post(win32con.WM_ACTIVATE, win32con.WA_ACTIVE, 0),
            lambda: self.post(win32con.WM_SETFOCUS, 0, 0),
        ))

    def _release_game_input_messages(self):
        # These are messages to the game HWND only; never touch system-wide keys or cursor.
        keys = sorted((self.ui_keys | self.movement_keys | self._sent_key_codes)
                      - {win32con.VK_MENU}) + [win32con.VK_MENU]
        releases = [lambda key=key: self.post(
            win32con.WM_KEYUP, key, self._key_lparam(key) | (1 << 30) | (1 << 31))
            for key in keys]
        releases.extend(lambda button=button: self.post(button, 0, self._last_mouse_position)
                        for button in (win32con.WM_LBUTTONUP, win32con.WM_RBUTTONUP,
                                       win32con.WM_MBUTTONUP))
        self._attempt_input_cleanup(releases)

    def _resync_foreground_locked(self):
        """Repair Unity focus/Alt desync after background synthetic focus + real Alt+Tab."""
        if (self._keyboard_closed or not self._synthetic_focus_dirty
                or self.has_pending_input() or not self.hwnd_window.is_foreground()):
            return False
        needs_reactivation = False
        primary_error = None
        try:
            self._release_game_input_messages()
            needs_reactivation = True
            self._post_inactive_messages()
            time.sleep(self.mouse_move_seconds)
            if not self.hwnd_window.is_foreground():
                needs_reactivation = False
                return False
            self._post_active_messages()
            needs_reactivation = False
            time.sleep(self.foreground_resync_delay_seconds)
            if not self.hwnd_window.is_foreground():
                self._post_inactive_messages()
                return False
            self._synthetic_focus_dirty = False
            return True
        except BaseException as error:
            primary_error = error
            raise
        finally:
            if needs_reactivation:
                try:
                    if self.hwnd_window.is_foreground():
                        self._post_active_messages()
                        if not self.hwnd_window.is_foreground():
                            self._post_inactive_messages()
                except BaseException as cleanup_error:
                    if primary_error is None:
                        raise
                    primary_error.add_note('Foreground resync cleanup also failed: ' + repr(cleanup_error))

    def _run_foreground_resync(self):
        try:
            if self._keyboard_closed or not self._synthetic_focus_dirty:
                return
            time.sleep(self.foreground_resync_delay_seconds)
            if self._keyboard_closed or not self._synthetic_focus_dirty:
                return
            if not self.hwnd_window.is_foreground():
                return
            self._wait_for_physical_alt_release()
            with self._key_lock:
                self._resync_foreground_locked()
        except BaseException:
            logger.debug('前台切入焦点重同步未完成', exc_info=True)
        finally:
            with self._resync_lock:
                self._resync_pending = False

    def on_visible(self, visible):
        # When no background synthetic focus was sent, visibility is capture
        # bookkeeping only and must not touch Unity's focus or default camera.
        # After background synthetic focus/blur, Alt+Tabbing back into Unity can
        # leave clicks/keys unresponsive until a clean focus cycle runs.
        if not visible or self._keyboard_closed or not self._synthetic_focus_dirty:
            return
        with self._resync_lock:
            if self._resync_pending:
                return
            self._resync_pending = True
        thread = threading.Thread(
            target=self._run_foreground_resync,
            name='gf2-foreground-resync',
            daemon=True,
        )
        thread.start()

    @contextmanager
    def activity_input_scope(self):
        """Mark activity UI input; entering an idle scope sends no input."""
        with self._key_lock:
            self._activity_input_depth += 1
        primary_error = None
        try:
            yield
        except BaseException as error:
            primary_error = error
            raise
        finally:
            with self._key_lock:
                self._activity_input_depth -= 1
                if (not self._activity_input_depth and self._activity_movement is None
                        and not self._keyboard_active and self._menu_pointer is None):
                    try:
                        # A failed Alt KEYUP retains ownership. Give it one
                        # final release attempt before leaving this module.
                        self._release_activity_alt()
                    except BaseException as cleanup_error:
                        if primary_error is None:
                            raise
                        primary_error.add_note('Activity scope cleanup also failed: ' + repr(cleanup_error))

    def _hold_activity_alt(self):
        # This is a message to this game HWND, never a system-wide modifier.
        # Ownership is recorded first so a partly delivered DOWN is released.
        if not self._activity_alt_owned and win32con.VK_MENU not in self._held_keys:
            self._activity_alt_owned = True
            self.do_send_key_down('alt')

    def _release_activity_alt(self):
        if self._activity_alt_owned:
            self.do_send_key_up('alt')
            self._activity_alt_owned = False

    def has_pending_input(self):
        """Do not continue recovery/account switching with an owned input."""
        with self._key_lock:
            return bool(self._held_keys or self._public_keys or self._activity_movement
                        or self._keyboard_active or self._activity_alt_owned
                        or self._menu_pointer is not None)

    def _reject_unowned_input(self):
        if (self._activity_movement is None and not self._keyboard_active
                and not self._public_keys and self._menu_pointer is None
                and (self._held_keys or self._activity_alt_owned)):
            raise RuntimeError('游戏输入尚未释放，停止发送新的按键或点击')

    def operate(self, fun, block=False):
        """Run menu input without locking the user's keyboard or pointer."""
        with self._key_lock:
            self._reject_unowned_input()
            if self._activity_movement is not None:
                raise RuntimeError('活动区移动尚未释放，不能同时操作菜单')
            return self._operate_menu(fun)

    def _operate_menu(self, fun):
        if self.hwnd_window.is_foreground():
            if self._synthetic_focus_dirty and not self.has_pending_input():
                self._wait_for_physical_alt_release()
                if self.hwnd_window.is_foreground():
                    self._resync_foreground_locked()
            return fun()
        previous_pointer = self._menu_pointer
        pointer = {'original': win32api.GetCursorPos(), 'owned': None}
        self._menu_pointer = pointer
        activated = False
        primary_error = None
        try:
            # The SDK passes block=True for clicks/scrolls. Deliberately do
            # not call BlockInput: normal UI actions must not freeze desktop
            # input, even briefly, and no movement path needs it either.
            if not self._keyboard_active and previous_pointer is None:
                activated = True
                self.activate()
            return fun()
        except BaseException as error:
            primary_error = error
            raise
        finally:
            # Restore only a position we actually set and still own. A user
            # moving the desktop pointer during the action takes precedence.
            cleanup = []
            if activated:
                cleanup.append(self.deactivate)
            cleanup.extend((lambda: time.sleep(.02),
                            lambda: self._restore_background_pointer(pointer)))
            cleanup_error = None
            for finish in cleanup:
                try:
                    finish()
                except BaseException as error:
                    if cleanup_error is None:
                        cleanup_error = error
            self._menu_pointer = previous_pointer
            if cleanup_error is not None:
                if primary_error is None:
                    raise cleanup_error
                primary_error.add_note('Input cleanup also failed: ' + repr(cleanup_error))

    def _restore_background_pointer(self, pointer):
        owned = pointer['owned']
        if owned is None or self.hwnd_window.is_foreground():
            return
        # A background game does not imply that we still own the desktop
        # mouse. Never rewind movement the user made in another application.
        if win32api.GetCursorPos() != owned:
            return
        if not self.hwnd_window.is_foreground():
            win32api.SetCursorPos(pointer['original'])

    def _own_pointer_target(self, x, y):
        pointer = self._menu_pointer
        if pointer is None:
            return
        current = win32api.GetCursorPos()
        expected = pointer['owned'] if pointer['owned'] is not None else pointer['original']
        if current != expected:
            # Activation or the user may already have moved the pointer.
            # This click borrows its latest position, not a stale snapshot.
            pointer['original'] = current
        pointer['owned'] = self.capture.get_abs_cords(x, y)

    def make_mouse_position(self, x, y):
        # The SDK really positions the desktop cursor for explicit points.
        # Its default-center path only packs a client coordinate and does not
        # own the cursor. Keep both behaviours, while tracking explicit moves.
        if x >= 0:
            self._own_pointer_target(x, y)
        return super().make_mouse_position(x, y)

    def do_scroll(self, x, y, scroll_amount):
        self._own_pointer_target(x, y)
        return super().do_scroll(x, y, scroll_amount)

    def scroll(self, x, y, scroll_amount):
        """Temporarily foreground for verified real wheel input, then restore desktop."""
        with self._key_lock:
            self._reject_unowned_input()
            if self._activity_movement is not None:
                raise RuntimeError('活动区移动尚未释放，不能同时滚动列表')
            return scroll_in_foreground(self.hwnd_window.hwnd, x, y, scroll_amount)

    def activate(self):
        # Menus and keyboard recovery must agree on Unity's focus state.
        # The SDK's WA_ACTIVE-only path cannot repair a prior KILLFOCUS.
        self._activate_keyboard()

    def deactivate(self):
        self._deactivate_keyboard()

    def _key_code(self, key):
        value = self.get_key_by_str(key)
        if not isinstance(value, int) or value < 0:
            raise ValueError('无法映射游戏按键：' + str(key))
        # VkKeyScan includes modifier flags in its high byte. Keyboard wParam
        # takes only the virtual key; this API sends keys, not typed text.
        return value & 0xff

    def do_click(self, x=-1, y=-1, move_back=False, name=None, down_time=0.02,
                 move=True, key="left"):
        """Give Unity separate frames for pointer movement, down and up."""
        buttons = {
            'left': (win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, win32con.WM_LBUTTONUP),
            'right': (win32con.WM_RBUTTONDOWN, win32con.MK_RBUTTON, win32con.WM_RBUTTONUP),
            'middle': (win32con.WM_MBUTTONDOWN, win32con.MK_MBUTTON, win32con.WM_MBUTTONUP),
        }
        if not isinstance(key, str) or key not in buttons:
            raise ValueError('游戏鼠标按键无效：' + str(key))
        if (isinstance(down_time, bool) or not isinstance(down_time, (int, float))
                or not math.isfinite(down_time) or down_time < 0):
            raise ValueError('游戏鼠标按下时间无效')
        duration = max(down_time, self.mouse_minimum_seconds)
        button_down, button_mask, button_up = buttons[key]
        click_pos = self.make_mouse_position(x, y)
        self._last_mouse_position = click_pos
        self.post(win32con.WM_MOUSEMOVE, 0, click_pos)
        time.sleep(self.mouse_move_seconds)
        primary_error = None
        try:
            # The SDK posts DOWN and UP together, then sleeps. Unity can
            # consume both in one frame and miss the click entirely.
            self.post(button_down, button_mask, click_pos)
            time.sleep(duration)
        except BaseException as error:
            primary_error = error
            raise
        finally:
            # A post may fail after delivery. Still release and allow a game
            # frame before the menu transaction restores the desktop pointer.
            cleanup_error = None
            for finish in (lambda: self.post(button_up, 0, click_pos),
                           lambda: time.sleep(self.mouse_release_seconds)):
                try:
                    finish()
                except BaseException as error:
                    if cleanup_error is None:
                        cleanup_error = error
                    else:
                        cleanup_error.add_note('Mouse cleanup also failed: ' + repr(error))
            if cleanup_error is not None:
                if primary_error is None:
                    raise cleanup_error
                primary_error.add_note('Mouse cleanup also failed: ' + repr(cleanup_error))

    @staticmethod
    def _key_lparam(vk_code):
        # MAPVK_VK_TO_VSC_EX preserves the E0 prefix for right Ctrl/Alt,
        # navigation keys, etc. lParam has a separate extended-key bit.
        scan = win32api.MapVirtualKey(vk_code, 4)
        if not scan:
            raise ValueError('无法映射游戏按键扫描码：' + str(vk_code))
        extended = (1 << 24) if scan & 0xff00 == 0xe000 else 0
        return 1 | ((scan & 0xff) << 16) | extended

    def _key_duration(self, key, down_time):
        if (not isinstance(down_time, (int, float))
                or not math.isfinite(down_time) or down_time < 0):
            raise ValueError('游戏按键持续时间无效')
        return (max(down_time, self.ui_key_minimum_seconds)
                if self._key_code(key) in self.ui_keys else down_time)

    def _activate_keyboard(self):
        # Use the same HWND as the key messages. Unlike the SDK's separate
        # PostMessageInteraction.post(), this post propagates output errors.
        self.hwnd_window.to_handle_mute = False
        # Confirmed by the 2026-09-27 background F2 probe: WA_ACTIVE alone
        # does not make Unity process the key. These are window messages,
        # never the system SetFocus/SetForegroundWindow APIs.
        self._post_active_messages()
        if ((self._activity_movement is not None or self._activity_input_depth)
                and not self.hwnd_window.is_foreground()):
            # Unity must first receive focus so it accepts Alt, but the old
            # activation settle must not run with its pointer still captured.
            self._hold_activity_alt()
        time.sleep(self.keyboard_activation_seconds)

    def _deactivate_keyboard(self):
        error = None
        try:
            try:
                # Keyup has already been posted. The background ESC probe
                # needs one more game frame before focus messages are removed.
                time.sleep(self.keyboard_release_seconds)
            except BaseException as wait_error:
                error = wait_error
            foreground = False
            try:
                foreground = self.hwnd_window.is_foreground()
            except BaseException as focus_error:
                error = error or focus_error
            try:
                # Unity may discard a KEYUP delivered after KILLFOCUS. Release
                # our modifier while it still processes keyboard messages,
                # then immediately post the inactive sequence below. Keep all
                # settling before this release: never leave an active game
                # waiting with its pointer recaptured after Alt is lifted.
                self._release_activity_alt()
            except BaseException as cleanup_error:
                if error is None:
                    error = cleanup_error
                else:
                    error.add_note('Activity Alt cleanup also failed: ' + repr(cleanup_error))
            if not foreground:
                try:
                    self._post_inactive_messages()
                except BaseException as cleanup_error:
                    if error is None:
                        error = cleanup_error
                    else:
                        error.add_note('Focus cleanup also failed: ' + repr(cleanup_error))
                try:
                    # A real focus change may interleave even with the short
                    # message sequence. Repair once if it happened mid-post.
                    if self.hwnd_window.is_foreground():
                        self._activate_keyboard()
                        # Bound the correction: if the user switches away
                        # during that settle, finish inactive once, without
                        # chasing further rapid foreground changes in a loop.
                        if not self.hwnd_window.is_foreground():
                            self._attempt_input_cleanup((self._release_activity_alt,
                                                         self._post_inactive_messages))
                        else:
                            self._synthetic_focus_dirty = False
                except BaseException as focus_error:
                    if error is None:
                        error = focus_error
                    else:
                        error.add_note('Foreground resync also failed: ' + repr(focus_error))
        finally:
            self.hwnd_window.to_handle_mute = True
            # Retry a failed release, or release an Alt acquired by the one
            # corrective activation above. No system-wide modifier is touched.
            try:
                self._release_activity_alt()
            except BaseException as cleanup_error:
                if error is None:
                    error = cleanup_error
                else:
                    error.add_note('Activity Alt cleanup also failed: ' + repr(cleanup_error))
        if error is not None:
            raise error

    def _post_inactive_messages(self):
        # Match Windows' native deactivation order: window inactive -> app inactive -> kill focus.
        self._synthetic_focus_dirty = True
        self._attempt_input_cleanup((
            lambda: self.post(win32con.WM_ACTIVATE, win32con.WA_INACTIVE, 0),
            lambda: self.post(win32con.WM_ACTIVATEAPP, 0, 0),
            lambda: self.post(win32con.WM_KILLFOCUS, 0, 0),
        ))

    @staticmethod
    def _attempt_input_cleanup(actions):
        error = None
        for action in actions:
            try:
                action()
            except BaseException as cleanup_error:
                if error is None:
                    error = cleanup_error
                else:
                    error.add_note('Input cleanup also failed: ' + repr(cleanup_error))
        if error is not None:
            raise error

    def recover_stalled_menu(self):
        """One bounded HWND-only reset, called only for a verified stuck menu."""
        with self._key_lock:
            if (self._keyboard_closed or self._activity_movement is not None
                    or self._held_keys or self._public_keys or self._keyboard_active
                    or self._activity_alt_owned or self._menu_pointer is not None):
                raise RuntimeError('已有输入会话或输入已关闭，不能恢复菜单')
            primary_error = None
            needs_foreground_activation = False
            try:
                self._release_game_input_messages()
                time.sleep(self.mouse_release_seconds)
                needs_foreground_activation = True
                self._post_inactive_messages()
                time.sleep(self.mouse_move_seconds)
                self._activate_keyboard()
                needs_foreground_activation = False
                return True
            except BaseException as error:
                primary_error = error
                raise
            finally:
                def finish_focus():
                    try:
                        try:
                            foreground = self.hwnd_window.is_foreground()
                        except BaseException as focus_error:
                            try:
                                self._deactivate_keyboard()
                            except BaseException as cleanup_error:
                                focus_error.add_note('Recovery focus cleanup also failed: '
                                                     + repr(cleanup_error))
                            raise
                        if foreground:
                            # An interrupted reset must not leave the user's real
                            # foreground window with a synthetic inactive state.
                            if needs_foreground_activation:
                                self._activate_keyboard()
                                if not self.hwnd_window.is_foreground():
                                    self._deactivate_keyboard()
                                else:
                                    self._synthetic_focus_dirty = False
                            else:
                                self._synthetic_focus_dirty = False
                        else:
                            self._deactivate_keyboard()
                    finally:
                        self.hwnd_window.to_handle_mute = True

                try:
                    # This reset posts HWND messages and never positions the
                    # desktop mouse, so it has no pointer position to restore.
                    self._attempt_input_cleanup((finish_focus, self._release_activity_alt))
                except BaseException as cleanup_error:
                    if primary_error is None:
                        raise
                    primary_error.add_note('Menu recovery cleanup also failed: ' + repr(cleanup_error))

    def _finish_public_keys(self):
        if self._keyboard_active and not (self._public_keys - self.movement_keys):
            self._keyboard_active = False
            self._deactivate_keyboard()

    def begin_activity_movement(self):
        """Activate only for one held movement, never merely on world entry.

        Alt keeps Unity from capturing the user's pointer during background
        movement. A foreground game only needs the direction key.
        The lock is released before the hold so its watcher can end the session.
        """
        with self._key_lock:
            if self._keyboard_closed:
                raise RuntimeError('输入已关闭，不能开始活动区移动')
            if (self._activity_movement is not None or self._held_keys or self._keyboard_active
                    or self._activity_alt_owned or self._menu_pointer is not None):
                raise RuntimeError('已有输入尚未释放，不能叠加活动区移动')
            background = not self.hwnd_window.is_foreground()
            session = (object(), background)
            self._activity_movement = session
            try:
                if background:
                    self._activate_keyboard()
            except BaseException as error:
                try:
                    self.end_activity_movement(session)
                except BaseException as cleanup_error:
                    error.add_note('Movement activation cleanup also failed: ' + repr(cleanup_error))
                raise
            return session

    def end_activity_movement(self, session):
        """Idempotent cleanup, callable by the task, watcher or shutdown."""
        with self._key_lock:
            if session is None or session is not self._activity_movement:
                return
            self._activity_movement = None
            background = session[1]
            if not background:
                self._release_activity_alt()
                return
            try:
                foreground = self.hwnd_window.is_foreground()
            except BaseException as error:
                # If current focus is unknown, still revoke our activation,
                # but do not restore a desktop coordinate into a possible
                # foreground game window.
                try:
                    self._deactivate_keyboard()
                except BaseException as cleanup_error:
                    error.add_note('Movement cleanup also failed: ' + repr(cleanup_error))
                raise
            if foreground:
                # Real user activation supersedes our background activation.
                # Keyup has already happened; do not steal focus or rotate
                # the camera by restoring the old desktop pointer position.
                self.hwnd_window.to_handle_mute = True
                self._release_activity_alt()
                return
            self._deactivate_keyboard()

    def activity_movement_taken_over(self, session):
        """A real foreground change ends a movement started in background.

        Sending activation messages does not change the real foreground HWND.
        This check therefore does not mistake our own focus messages for a
        user's Alt+Tab, and it never reads or releases the physical Alt key.
        """
        with self._key_lock:
            return (session is not None and session is self._activity_movement
                    and session[1] and self.hwnd_window.is_foreground())

    def do_send_key_down(self, key):
        vk_code = self._key_code(key)
        with self._key_lock:
            if self._keyboard_closed:
                raise RuntimeError('输入已关闭，不能再次按下游戏按键')
            previous = self._held_keys.get(vk_code)
            lparam = previous if previous is not None else self._key_lparam(vk_code)
            # Record before posting so a partially sent key can still be
            # released by the caller's finally or by executor shutdown.
            self._held_keys[vk_code] = lparam
            self._sent_key_codes.add(vk_code)
            self.post(win32con.WM_KEYDOWN, vk_code,
                      lparam | ((1 << 30) if previous is not None else 0))

    def _release_key(self, vk_code):
        lparam = self._held_keys.get(vk_code)
        if lparam is not None:
            self.post(win32con.WM_KEYUP, vk_code, lparam | (1 << 30) | (1 << 31))
            # Retain failed releases so shutdown/finally can retry a keyup
            # which may never have reached the game.
            self._held_keys.pop(vk_code, None)

    def do_send_key_up(self, key):
        with self._key_lock:
            self._release_key(self._key_code(key))

    def do_send_key(self, key, down_time=0.02):
        duration = self._key_duration(key, down_time)
        try:
            self.do_send_key_down(key)
            time.sleep(duration)
        finally:
            self.do_send_key_up(key)

    def send_key_down(self, key):
        vk_code = self._key_code(key)
        with self._key_lock:
            self._reject_unowned_input()
            if self._keyboard_closed:
                raise RuntimeError('输入已关闭，不能再次按下游戏按键')
            if self._activity_movement is not None:
                raise RuntimeError('活动区移动尚未释放，不能叠加其他按键')
            try:
                # Raw public movement stays focus-free. Activity navigation
                # explicitly owns a bounded begin/end_activity_movement pair.
                # Short UI keys retain their verified background activation.
                if (vk_code not in self.movement_keys
                        and not (self._public_keys - self.movement_keys)):
                    if not self.hwnd_window.is_foreground():
                        # Set before posting: activation can fail after delivery.
                        self._keyboard_active = True
                        self._activate_keyboard()
                    elif self._synthetic_focus_dirty and not self.has_pending_input():
                        self._wait_for_physical_alt_release()
                        if self.hwnd_window.is_foreground():
                            self._resync_foreground_locked()
                self._public_keys.add(vk_code)
                if vk_code != win32con.VK_MENU or not self._activity_alt_owned:
                    self.do_send_key_down(key)
            except BaseException as error:
                try:
                    self.send_key_up(key)
                except BaseException as cleanup_error:
                    error.add_note('Keyboard activation cleanup also failed: ' + repr(cleanup_error))
                raise

    def send_key_up(self, key):
        vk_code = self._key_code(key)
        with self._key_lock:
            try:
                if vk_code != win32con.VK_MENU or not self._activity_alt_owned:
                    self.do_send_key_up(key)
            finally:
                self._public_keys.discard(vk_code)
                self._finish_public_keys()

    def send_key(self, key, down_time=0.02):
        duration = self._key_duration(key, down_time)
        self.send_key_down(key)
        primary_error = None
        try:
            # The old SDK sent keyup immediately for short taps and slept
            # afterward. Keep the key down for its actual requested duration.
            time.sleep(duration)
        except BaseException as error:
            primary_error = error
            raise
        finally:
            try:
                self.send_key_up(key)
            except BaseException as cleanup_error:
                if primary_error is None:
                    raise
                primary_error.add_note('Keyboard cleanup also failed: ' + repr(cleanup_error))

    def on_destroy(self):
        # Never bring the game to the foreground or activate it on app exit.
        # The lock also prevents a concurrent hold watcher from double release.
        with self._key_lock:
            self._keyboard_closed = True
            error = None
            for vk_code in reversed(tuple(self._held_keys)):
                if vk_code == win32con.VK_MENU and self._activity_alt_owned:
                    continue
                try:
                    self._release_key(vk_code)
                except BaseException as release_error:
                    if error is None:
                        error = release_error
            try:
                self.end_activity_movement(self._activity_movement)
            except BaseException as cleanup_error:
                if error is None:
                    error = cleanup_error
                else:
                    error.add_note('Movement shutdown cleanup also failed: ' + repr(cleanup_error))
            self._public_keys.clear()
            try:
                if self._activity_alt_owned:
                    self._finish_public_keys()
                else:
                    self._keyboard_active = False
            except BaseException as cleanup_error:
                if error is None:
                    error = cleanup_error
                else:
                    error.add_note('Keyboard shutdown cleanup also failed: ' + repr(cleanup_error))
            try:
                self._release_activity_alt()
            except BaseException as cleanup_error:
                if error is None:
                    error = cleanup_error
                else:
                    error.add_note('Alt shutdown cleanup also failed: ' + repr(cleanup_error))
            self.hwnd_window.to_handle_mute = True
            if error is not None:
                raise error
