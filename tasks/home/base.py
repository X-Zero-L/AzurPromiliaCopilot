import re

from alasio.logger import logger

from assets.home.hub.asset import HARVEST_CHECK, HARVEST_CLOSE, UPGRADE_CHECK
from assets.home.labour.asset import LABOUR_FILTER_CHECK
from module.base.button import ClickButton
from module.ocr.ocr import Digit, DigitCounter, Ocr
from tasks.base.ui import UI
from tasks.home.keywords import HomeLevel
from tasks.home.needs import needs_save

# Satiety counter above the 奇波餐桌 button of the hub, "550/12400". It is centred, more digits widen it both ways
OCR_HUB_SATIETY = DigitCounter((816, 565, 922, 591), name='OCR_HUB_SATIETY')
# Chips at the top left of the hub while something is free: "未派驻:3" "未开垦:12" "未放养:3"
OCR_HUB_CHIPS = Ocr((20, 85, 230, 240), name='OCR_HUB_CHIPS')
HUB_CHIPS = {'未派驻': 'workers', '未开垦': 'plots', '未放养': 'pasture'}
# JP: 未派遣:13 seen live; the other two chips are read as the words the game would use (they show only while
# something is free, none was free to see)
HUB_CHIPS_JP = {'未派遣': 'workers', '未開墾': 'plots', '未開拓': 'plots', '未耕作': 'plots',
                '未放牧': 'pasture', '未放養': 'pasture', '未飼育': 'pasture'}
# The X of the filter popup of 劳作管理
LABOUR_FILTER_CLOSE = ClickButton((1222, 105, 1255, 138), name='LABOUR_FILTER_CLOSE')
# Level badge on top of the 收获物品 receipt
OCR_HOME_LEVEL = Digit((610, 72, 670, 118), name='OCR_HOME_LEVEL')


def home_arg(config, group, arg, default):
    """
    An arg of a group of the Home task, also for the tasks of its chores (HomeCook plans with the feeding of Home)

    Args:
        config (Config):
        group (str): e.g. 'HomeFeed'
        arg (str): e.g. 'TargetSatiety'
        default: If the arg can not be read
    """
    if config.task == 'Home':
        return getattr(getattr(config, group), arg)
    return config.cross_get('Home', group, arg, default=default)


def home_hours(config):
    """
    Returns:
        int: Hours between two runs of the Home task (Home.RunInterval)
    """
    return home_arg(config, 'Home', 'RunInterval', 4)


def known_player_level(config, default=999):
    """
    Last known account 星识等级 from Planner or KiboPlanner state files.
    Returns `default` when unknown so callers do not falsely hide unlocked goods.
    """
    if config is None or getattr(config, 'is_template_config', False):
        return default
    from tasks.planner.model import plan_load
    plan = plan_load(config)
    if plan is not None and plan.player_level > 0:
        return int(plan.player_level)
    from tasks.kibo_planner.model import kibo_plan_load
    kplan = kibo_plan_load(config)
    if kplan is not None and kplan.player_level > 0:
        return int(kplan.player_level)
    return default


class HomeUI(UI):
    # chips and table satiety of the hub read on this run, see home_state()
    hub_chips = {}
    hub_satiety = (0, 0)
    # raw materials the chores of the run are short of, (table, id) -> amount, for Gather
    home_needs = None

    def on_page(self, page):
        """
        For the state loops of a chore: whether the screen is on `page`, handling
        the popups when it is not.

        Returns:
            bool: If on the page
        """
        if self.ui_page_appear(page):
            return True
        self.ui_additional()
        return False

    def handle_home_popup(self, interval=2):
        """
        The popups of the homestead: the 收获物品 receipt after collecting and the
        家园等级提升 popup that may follow it.

        Returns:
            bool: If clicked
        """
        if self.appear(HARVEST_CHECK) and self.appear_then_click(HARVEST_CLOSE, interval=interval):
            logger.info('Close harvest receipt')
            self.record_home_level()
            return True
        if self.appear_then_click(UPGRADE_CHECK, interval=interval):
            logger.info('Close homestead level up')
            return True
        # the filter of 劳作管理 left open by an interrupted run covers the page and its return arrow
        if self.appear(LABOUR_FILTER_CHECK, interval=interval):
            logger.info('Close the labour filter')
            self.device.click(LABOUR_FILTER_CLOSE)
            return True
        return False

    def ui_additional(self):
        if self.handle_home_popup():
            return True
        return super().ui_additional()

    def get_hub_satiety(self):
        """
        Pages:
            in: page_home

        Returns:
            tuple[int, int]: (current, capacity), (0, 0) if unreadable
        """
        current, _, total = OCR_HUB_SATIETY.ocr_single_line(self.device.image)
        return current, total

    def get_hub_chips(self):
        """
        Pages:
            in: page_home

        Returns:
            dict[str, int]: Free worker places, empty plots, free pasture places
                ('workers', 'plots', 'pasture'), 0 for a chip that does not show
        """
        out = dict.fromkeys(HUB_CHIPS.values(), 0)
        for result in OCR_HUB_CHIPS.detect_and_ocr(self.device.image):
            chips = {**HUB_CHIPS, **HUB_CHIPS_JP}
            res = re.search('(' + '|'.join(chips) + r')\D*(\d+)', result.ocr_text)
            if res:
                out[chips[res.group(1)]] = int(res.group(2))
        logger.attr('HubChips', out)
        return out

    def record_home_level(self):
        """
        The level badge of the 收获物品 receipt: the home level decides the plots, the workers and the table.

        Pages:
            in: the 收获物品 receipt
        """
        level = OCR_HOME_LEVEL.ocr_single_line(self.device.image)
        if 0 < level <= 100 and level != self.config.HomeLevel.Value:
            self.config.HomeLevel.set(level)

    def home_level(self):
        """
        Returns:
            HomeLevel | None: The level last read on a receipt
        """
        return HomeLevel.find_or_none(f'HomeLevel_{self.config.HomeLevel.Value}')

    def home_state(self):
        """
        Read the chips of the hub, the free places the chores plan with, and record the use of the plots
        and the workers.

        Returns:
            dict[str, int]: See get_hub_chips()

        Pages:
            in: page_home
        """
        self.hub_chips = self.get_hub_chips()
        self.hub_satiety = self.get_hub_satiety()
        self.record_satiety(*self.hub_satiety)
        level = self.home_level()
        if level is not None:
            self.config.HomePlots.set(max(level.plots - self.hub_chips['plots'], 0), level.plots)
            self.config.HomeWorkers.set(max(level.worker_max - self.hub_chips['workers'], 0), level.worker_max)
        return self.hub_chips

    def home_needs_save(self, source, make=None, reserve=None):
        """
        Write what the chores of this task are short of into the needs file (tasks/home/needs.py), Gather brings
        the raw materials of it; call Gather if anything is.

        Args:
            source (str): 'home' or 'orders'
            make (dict[tuple[str, int], int] | None): Products the forge/construct lack, for HomeProduce
            reserve (dict[tuple[str, int], int] | None): Total quantities reserved for forge/construct
        """
        if self.home_needs is None or self.config.is_template_config:
            return
        short = {key: amount for key, amount in self.home_needs.items() if amount > 0}
        needs_save(self.config, source, short, make=make, reserve=reserve)
        logger.attr('HomeNeeds', {f'{t}:{i}': n for (t, i), n in sorted(short.items())})
        if short:
            self.config.task_call('Gather', force_call=False)

    def bug_capture(self, name):
        """
        Keep the screen of something that went wrong, UID masked: log/bug/<name>_<time>.webp

        Args:
            name (str):
        """
        import os
        import time
        from alasio.base.image.imfile import image_save
        from alasio.ext import env
        image = self.device.image.copy()
        image[694:720, 100:240] = 0
        folder = os.path.join(str(env.PROJECT_ROOT), 'log', 'bug')
        os.makedirs(folder, exist_ok=True)
        file = os.path.join(folder, f'{name}_{time.strftime("%Y%m%d_%H%M%S")}.webp')
        image_save(file, image)
        logger.warning(f'Bug capture: {file}')

    def record_satiety(self, current, total):
        if total > 0 and current <= total:
            self.config.HomeSatiety.set(current, total)
