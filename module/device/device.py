import collections
import itertools
import os
import traceback

from alasio.base.timer import Timer
from alasio.logger import logger

from module.base.button import get_button
from module.device.app_control import AppControl
from module.device.control import Control
from module.device.screenshot import Screenshot
from module.exception import GameNotRunningError, GameStuckError, GameTooManyClickError


def show_function_call():
    """
    Log the call stack, so a stuck report tells which state loop was waiting
    """
    stack = traceback.extract_stack()[:-2]
    rows = []
    for filename, line, function, _ in stack:
        filename = os.path.basename(filename)
        rows.append((filename, f'L{line}', function if function.startswith('<') else f'{function}()'))
    width_file = max(len(row[0]) for row in rows)
    width_line = max(len(row[1]) for row in rows)
    text = ''.join(f'\n{file.rjust(width_file)} {line.rjust(width_line)} {func}' for file, line, func in rows)
    logger.info('Function calls:' + text)


class StuckAndClickMixin:
    """
    Stuck-wait and repeated-click guards shared by Android ADB Device and CloudWebDevice.
    """
    detect_record = set()
    click_record = collections.deque(maxlen=30)
    stuck_timer = Timer(60, count=60).start()
    stuck_timer_long = Timer(300, count=300).start()
    # Buttons the game legitimately keeps on screen for a long time (loading, combat)
    stuck_long_wait_list = ['LOGIN_LOADING', 'COMBAT_AUTO_ON', 'COMBAT_PAUSE', 'RESOURCE_DOWNLOADING']

    def on_task_switch(self):
        self.stuck_record_clear()
        self.click_record_clear()

    def stuck_record_add(self, button):
        self.detect_record.add(str(button))

    def stuck_record_clear(self):
        self.detect_record = set()
        self.stuck_timer.reset()
        self.stuck_timer_long.reset()

    def stuck_record_check(self):
        """
        Raises:
            GameStuckError:
            GameNotRunningError:
        """
        reached = self.stuck_timer.reached()
        reached_long = self.stuck_timer_long.reached()

        if not reached:
            return False
        if not reached_long:
            for button in self.stuck_long_wait_list:
                if button in self.detect_record:
                    return False

        show_function_call()
        logger.warning('Wait too long')
        logger.warning(f'Waiting for {self.detect_record}')
        self.stuck_record_clear()

        if self.app_is_running():
            raise GameStuckError('Wait too long')
        else:
            raise GameNotRunningError('Game died')

    def handle_control_check(self, button):
        self.stuck_record_clear()
        self.click_record_add(button)
        self.click_record_check()

    def click_record_add(self, button):
        self.click_record.append(str(button))

    def click_record_clear(self):
        self.click_record.clear()

    def click_record_remove(self, button):
        """
        Remove a button from `click_record`

        Args:
            button (Asset | Button | ClickButton | str): As clicked, or the name in the record

        Returns:
            int: Number of button removed
        """
        # The record keeps the name of the runtime button (click() takes get_button()), an Asset prints otherwise
        name = button if isinstance(button, str) else str(get_button(button))
        removed = 0
        for _ in range(self.click_record.maxlen):
            try:
                self.click_record.remove(name)
                removed += 1
            except ValueError:
                break
        return removed

    def click_record_check(self):
        """
        Raises:
            GameTooManyClickError:
        """
        first15 = itertools.islice(self.click_record, 0, 15)
        count = collections.Counter(first15).most_common(2)
        if not count:
            return
        if count[0][1] >= 12:
            show_function_call()
            logger.warning(f'Too many click for a button: {count[0][0]}')
            logger.warning(f'History click: {[str(prev) for prev in self.click_record]}')
            self.click_record_clear()
            raise GameTooManyClickError(f'Too many click for a button: {count[0][0]}')
        if len(count) >= 2 and count[0][1] >= 6 and count[1][1] >= 6:
            show_function_call()
            logger.warning(f'Too many click between 2 buttons: {count[0][0]}, {count[1][0]}')
            logger.warning(f'History click: {[str(prev) for prev in self.click_record]}')
            self.click_record_clear()
            raise GameTooManyClickError(f'Too many click between 2 buttons: {count[0][0]}, {count[1][0]}')

    def disable_stuck_detection(self):
        """
        Disable stuck detection and its handler. Usually uses in semi auto and debugging.
        """
        logger.info('Disable stuck detection')

        def empty_function(*arg, **kwargs):
            return False

        self.click_record_check = empty_function
        self.stuck_record_check = empty_function


class Device(StuckAndClickMixin, Screenshot, Control, AppControl):
    is_cloud_web = False
    is_win_pc = False

    def __init__(self, config):
        super().__init__(config)
        self.detect_record = set()
        self.click_record = collections.deque(maxlen=30)
        self.stuck_timer = Timer(60, count=60).start()
        self.stuck_timer_long = Timer(300, count=300).start()
        self.screenshot_interval_set()

    def screenshot(self):
        """
        Returns:
            np.ndarray:
        """
        self.stuck_record_check()
        return super().screenshot()

    def on_idle(self):
        # Release the touch stream, the connection is rebuilt on next use
        self.maatouch_release()
        super().on_idle()

    def reconnect(self):
        self.adb_reconnect()

    def app_start(self):
        super().app_start()
        self.stuck_record_clear()
        self.click_record_clear()

    def app_stop(self):
        super().app_stop()
        self.stuck_record_clear()
        self.click_record_clear()


def create_device(config):
    """
    Instantiate the configured device backend:
    - `Game.Platform == 'cloud_web'` -> CloudWebDevice (browser CDP, no ADB required)
    - `Game.Platform in ('win_pc', 'windows_pc', 'pc')` or `Emulator.Serial` prefixed
      with `pc:` / `win:` -> WindowsPCDevice (native Win32 background driver)
    - `Game.Platform == 'android'` (default) -> Device (direct TCP ADB + MaaTouch)
    """
    platform = str(getattr(config, 'Game_Platform', 'android') or 'android').strip().lower()
    if platform == 'cloud_web':
        from module.device.cloud_web import CloudWebDevice
        return CloudWebDevice(config)
    serial = str(getattr(config, 'Emulator_Serial', '') or '').strip().lower()
    if platform in ('win_pc', 'windows_pc', 'pc') or serial.startswith(('pc:', 'win:')):
        from module.device.win_pc import WindowsPCDevice
        return WindowsPCDevice(config)
    return Device(config)
