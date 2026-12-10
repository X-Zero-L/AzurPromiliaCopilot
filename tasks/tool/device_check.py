import re
import time

import cv2
import numpy as np
from alasio.base.scheduler.task_entry import alasio_task
from alasio.logger import logger

from module.config.server import detect_server_from_package
from module.device.browser import read_session_meta
from module.device.screenshot import SCREEN_SIZE
from module.exception import GameNotRunningError, RequestHumanTakeover
from tasks.base.page import Page
from tasks.base.ui import UI


def evaluate_screenshot(cost):
    """
    Speed of a screenshot method, the grades of ALAS module/daemon/benchmark.py

    Args:
        cost (float): Seconds per screenshot

    Returns:
        str:
    """
    for limit, text in (
            (0.100, 'Ultra Fast'),
            (0.200, 'Very Fast'),
            (0.300, 'Fast'),
            (0.500, 'Medium'),
            (0.750, 'Slow'),
            (1.000, 'Very Slow'),
    ):
        if cost < limit:
            return text
    return 'Ultra Slow'


class DeviceCheck(UI):
    """
    A look at the device APC runs on, a tool like ALAS Benchmark: the device, the display, the game,
    the screenshot speed and whether APC knows the screen the game shows. It only reads, it never
    touches the game (on CloudWeb it opens the stream briefly if needed and closes it afterwards).
    """
    # Screenshots timed, the average is taken over the best of them (ALAS Benchmark: 15 / 80%)
    SCREENSHOT_TOTAL = 10
    SCREENSHOT_BEST = 8
    # Slower than this, every task waits noticeably for the screen
    SCREENSHOT_SLOW = 0.5

    @property
    def _is_cloud_web(self) -> bool:
        return bool(getattr(self.device, 'is_cloud_web', False))

    @property
    def _is_win_pc(self) -> bool:
        return bool(getattr(self.device, 'is_win_pc', False))

    def getprop(self, name):
        return self.device.adb_shell(['getprop', name]).strip()

    def check_device(self):
        """
        Returns:
            list[str]: Problems found
        """
        logger.hr('Device', level=2)
        if self._is_win_pc:
            logger.attr('Platform', 'win_pc (Windows PC Native Background Driver)')
            logger.attr('Serial', getattr(self.device, 'serial', 'pc:auto'))
            hwnd = getattr(self.device, 'hwnd', None)
            if hwnd:
                logger.attr('WindowHandle', hex(hwnd))
            return []
        if self._is_cloud_web:
            logger.attr('Platform', 'cloud_web (Web Cloud Game, no ADB required)')
            logger.attr(
                'CloudProvider',
                f'{getattr(self.device, "provider", "official")} ({getattr(self.device, "target_url", "")})',
            )
            logger.attr('Browser', self.device.browser_path)
            logger.attr('ProfileDir', self.device.profile_dir)
            meta = read_session_meta(self.config.config_name)
            if meta.get('logged_in'):
                logger.attr('CloudAccount', meta.get('uid_masked') or 'logged in')
                if meta.get('unlimited_card'):
                    logger.attr('UnlimitedCard', f'{meta.get("unlimited_days", 0)}d')
                logger.attr(
                    'CloudMinutes',
                    f'free={meta.get("free_minutes", 0)}, paid={meta.get("paid_minutes", 0)}',
                )
            else:
                logger.warning('No saved cloud login metadata found yet; verifying live session...')
            return []

        logger.attr('Serial', self.device.serial)
        logger.attr('Model', f'{self.getprop("ro.product.manufacturer")} {self.getprop("ro.product.model")}')
        logger.attr('Android', f'{self.getprop("ro.build.version.release")} (SDK {self.device.sdk_ver})')
        logger.attr('ABI', self.getprop('ro.product.cpu.abi'))
        return []

    def check_display(self):
        """
        Returns:
            list[str]: Problems found
        """
        logger.hr('Display', level=2)
        problems = []
        if self._is_win_pc:
            logger.attr('TargetSize', f'{SCREEN_SIZE[0]}x{SCREEN_SIZE[1]} (scaled from PC client area)')
        elif self._is_cloud_web:
            logger.attr('TargetSize', f'{SCREEN_SIZE[0]}x{SCREEN_SIZE[1]} (safeArea=0,0,1,1)')
        else:
            output = self.device.adb_shell('wm size; wm density')
            densities = []
            for line in output.splitlines():
                line = line.strip()
                if line:
                    logger.info(line)
                    m_den = re.search(r'(?:Physical|Override)\s+density:\s*(\d+)', line, re.I)
                    if m_den:
                        densities.append(int(m_den.group(1)))
            if densities:
                active_dpi = densities[-1]
                logger.attr('ActiveDPI', active_dpi)
                if active_dpi < 160 or active_dpi > 360:
                    logger.warning(
                        f'Unusual emulator DPI ({active_dpi}); 240 or 320 DPI at 1280x720 landscape is '
                        f'recommended for crisp 2D UI template recognition'
                    )
            logger.attr('Orientation', self.device.get_orientation())
            logger.info(
                'Graphics tip: disable emulator super-resolution / sharpening / color filters, and set '
                'in-game 画质=性能 & 自适应画质=关闭 (or run Tool -> 游戏设置一键校准 / GameSettings)'
            )

        try:
            image = self.device.screenshot()
        except RequestHumanTakeover as e:
            problems.append(str(e) or f'The resolution is not {SCREEN_SIZE[0]}x{SCREEN_SIZE[1]}')
            return problems
        except GameNotRunningError as e:
            problems.append(str(e))
            return problems
        height, width = image.shape[:2]
        if (width, height) != SCREEN_SIZE:
            problems.append(f'The screen is {width}x{height}, '
                            f'expected {SCREEN_SIZE[0]}x{SCREEN_SIZE[1]} landscape')
        if sum(cv2.mean(image)[:3]) < 1:
            problems.append('The screenshot is pure black; the game may still be loading or hidden')
        return problems

    def check_game(self):
        """
        Returns:
            list[str]: Problems found
        """
        logger.hr('Game', level=2)
        if self._is_win_pc:
            logger.attr('Package', getattr(self.device, 'package', 'win_pc'))
            if self.device.app_is_running():
                logger.info('The Windows PC client window is running')
            else:
                return ['Windows PC client window not found; start the game in Windowed or Borderless mode']
            return []
        if self._is_cloud_web:
            st = self.device.get_cloud_status()
            logger.attr('Package', self.device.package)
            logger.attr('VideoStream', f'{st.get("videoWidth", 0)}x{st.get("videoHeight", 0)}')
            logger.attr('ConnectionState', st.get('connectionState'))
            if st.get('hasVideo'):
                logger.info('The cloud game video stream is active')
            else:
                return ['Cloud game stream is not active']
            return []

        try:
            package = self.device.package
        except RequestHumanTakeover:
            # AppControl.package logged what it found
            return ['Azur Promilia is not installed, or several clients are: set Game.PackageName']
        logger.attr('Package', package)
        spec = detect_server_from_package(package)
        if spec is not None:
            logger.attr('ChannelServer', f'{spec.name} ({spec.name_en})')
        output = self.device.adb_shell(f'dumpsys package {package} | grep versionName')
        res = re.search(r'versionName=(\S+)', output)
        logger.attr('Version', res.group(1) if res else 'unknown')
        if self.device.app_is_running():
            logger.info('The game is in the foreground')
        elif self.device.app_process_alive():
            logger.info('The game runs in the background, the scheduler brings it to the front')
        else:
            logger.info('The game is not running, the scheduler starts it')
        return []

    def check_screenshot(self):
        """
        Time the screenshot method, as ALAS Benchmark does.

        Returns:
            list[str]: Problems found
        """
        logger.hr('Screenshot', level=2)
        if self._is_win_pc:
            logger.attr('ScreenshotMethod', 'WinPC (PrintWindow / WGC background capture)')
        elif self._is_cloud_web:
            logger.attr('ScreenshotMethod', 'CloudWeb (<video> canvas via CDP)')
        else:
            logger.attr('ScreenshotMethod', self.config.Emulator.ScreenshotMethod)
        costs = []
        for n in range(1, self.SCREENSHOT_TOTAL + 1):
            start = time.perf_counter()
            self.device.screenshot_method()
            cost = time.perf_counter() - start
            logger.attr(f'{n:02d}/{self.SCREENSHOT_TOTAL}', f'{cost:.3f}s')
            costs.append(cost)
        average = float(np.mean(sorted(costs)[:self.SCREENSHOT_BEST]))
        logger.attr('Screenshot', f'{average:.3f}s ({evaluate_screenshot(average)}), '
                                  f'best {self.SCREENSHOT_BEST} of {self.SCREENSHOT_TOTAL}')
        if average >= self.SCREENSHOT_SLOW:
            return [f'Screenshots are slow ({average:.3f}s), every task waits for the screen: '
                    f'close other programs or give the emulator/browser more CPU']
        return []

    def check_page(self):
        """
        Whether APC knows the screen the game shows, from one screenshot, without a click.

        Returns:
            list[str]: Problems found
        """
        logger.hr('Page', level=2)
        if not self.device.app_is_running():
            logger.info('The game is not in the foreground, no page to check')
            return []
        self.device.screenshot()
        name = self.page_name()
        if name:
            logger.attr('Page', name)
            return []
        # Not a problem by itself: cutscenes, loading screens and many menus are no page of APC,
        # the tasks close them on their way to a page they know
        logger.attr('Page', 'unknown')
        logger.info('APC does not know this screen, run the check again on the world HUD (the main page) '
                    'to see whether APC recognizes the game')
        return []

    def page_name(self):
        """
        Returns:
            str: Name of the page the current screenshot shows, '' if APC does not know it
        """
        for page in Page.iter_pages():
            if page.check_button is None:
                continue
            if self.ui_page_appear(page):
                return page.name
        return ''

    @alasio_task('DeviceCheck')
    def run(self):
        logger.hr('Device check', level=1)
        problems = []
        started_cloud = False
        try:
            problems += self.check_device()
            if self._is_cloud_web and not self.device.app_is_running():
                logger.info('Starting CloudWeb stream for device check...')
                self.device.app_start()
                started_cloud = True
            problems += self.check_display()
            problems += self.check_game()
            if not problems:
                problems += self.check_screenshot()
                problems += self.check_page()
        finally:
            if started_cloud and getattr(self.config.CloudGame, 'IdleExit', True):
                self.device.app_stop()

        logger.hr('Result', level=1)
        if problems:
            for problem in problems:
                logger.warning(problem)
            # The run ends as failed, the card of the tool says so
            raise RequestHumanTakeover(f'Device check found {len(problems)} problem(s)')
        logger.info('All checks passed')
