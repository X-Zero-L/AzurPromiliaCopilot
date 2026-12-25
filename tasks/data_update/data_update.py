import numpy as np
from alasio.base.image.imfile import crop
from alasio.base.scheduler.task_entry import alasio_task
from alasio.base.timer import Timer
from alasio.logger import logger

from assets.freebies.asset import SHOP_CHECK
from module.base.button import ClickButton
from tasks.base.page import page_bag, page_crisis, page_shop, page_weekly_remnant
from tasks.crisis.crisis import Crisis
from tasks.freebies.shop import SHOP_TAB
from tasks.kibo.keywords import StarlinkCardKind
from tasks.kibo.stock import BAG_GRID_AREA, CardStockRecord, scan_bag_cards
from tasks.planner.stock import OCR_BAG_UNI
from tasks.shop.ui import PriceBarOcr
from tasks.weekly.weekly import Weekly

# Red 秘虹晶 (Currency_1) diamond icon and amount at the top right of 商城, left of the '+' button.
# On page_bag the left pill at (915, 24, 1012, 54) is the total of all 9 elemental particles (元素微粒),
# not 秘虹晶; 秘虹晶 is not shown on page_bag.
SHOP_CRYSTAL_ICON_AREA = (950, 22, 984, 52)
SHOP_CRYSTAL_ICON_RED_MIN = 120
OCR_SHOP_CRYSTAL = PriceBarOcr((982, 24, 1072, 52), name='OCR_SHOP_CRYSTAL')


def has_shop_crystal_icon(image):
    """
    True if the red 秘虹晶 diamond sits at the top-right currency slot of 商城.
    Guards against tabs such as 资源交换 that show 钥晶片 / 晦影星沙 in the same slot.
    """
    patch = crop(image, SHOP_CRYSTAL_ICON_AREA, copy=False)
    if patch.size == 0:
        return False
    rgb = patch.astype(np.int16)
    red = (rgb[..., 0] > 150) & (rgb[..., 0] - rgb[..., 1] > 65) & (rgb[..., 0] - rgb[..., 2] > 55)
    return int(red.sum()) >= SHOP_CRYSTAL_ICON_RED_MIN


class DataUpdate(Weekly, Crisis):
    def bag_uni_get(self, skip_first_screenshot=True):
        """
        Read 尤尼 from the top right of 背包 and write it to the dashboard.

        Returns:
            int: uni, 0 if not readable: the dashboard keeps its last value

        Pages:
            in: page_bag
        """
        uni = 0
        for _ in self.loop(skip_first=skip_first_screenshot, timeout=2):
            # The pill fades in with the page
            uni = OCR_BAG_UNI.ocr_single_line(self.device.image)
            if uni > 0:
                break
        logger.attr('Uni', uni)
        if not uni:
            logger.warning('Uni of the bag not readable, the dashboard keeps the last one')
            return 0
        self.config.Uni.set(uni)
        return uni

    def shop_crystal_get(self, skip_first_screenshot=True):
        """
        Read 秘虹晶 from the top right of 商城 and write it to the dashboard.
        If 商城 is already open on a tab that does not show 秘虹晶 (e.g. 资源交换), switches to 新星优荐 first.

        Returns:
            int: crystal, -1 if not readable: the dashboard keeps its last value

        Pages:
            in: page_shop
        """
        crystal = -1
        tab_wait = Timer(2.0, count=4).start()
        switch_retry = Timer(1.5, count=2)
        switches = 0
        for _ in self.loop(skip_first=skip_first_screenshot, timeout=8):
            image = self.device.image
            if has_shop_crystal_icon(image):
                crystal = OCR_SHOP_CRYSTAL.ocr_single_line(image)
                if crystal >= 0:
                    break
                continue
            # Wait past the opening curtain wipe before deciding the current tab lacks 秘虹晶
            if tab_wait.reached() and switches < 3 and switch_retry.reached() and self.appear(SHOP_CHECK):
                if SHOP_TAB.click('新星优荐', self) or SHOP_TAB.handle_swipe('新星优荐', self):
                    switches += 1
                    switch_retry.reset()
        logger.attr('Crystal', crystal)
        if crystal < 0:
            logger.warning('Crystal of the shop not readable, the dashboard keeps the last one')
            return -1
        self.config.Crystal.set(crystal)
        return crystal

    def bag_cards_get(self, wait_stable=True):
        """
        Scan page_bag sub-tab 1 (道具) for starlink card icons and save counts to CardStockRecord.

        Returns:
            dict[int, int]: {common_item_id: count}

        Pages:
            in: page_bag, tab 道具
        """
        if wait_stable:
            self.wait_until_stable(
                ClickButton(BAG_GRID_AREA, name='BAG_GRID'),
                timer=Timer(0.3, count=1),
                timeout=Timer(2, count=4),
            )
        counts = scan_bag_cards(self.device.image)
        names = {c.item: c.cn for c in StarlinkCardKind.instances.values() if c.item}
        logger.attr('BagCards', {names.get(k, k): v for k, v in counts.items() if v > 0})
        record = CardStockRecord.for_config(self.config)
        record.update_counts(counts, full=True)
        record.save()
        return counts

    @alasio_task('DataUpdate')
    def run(self):
        """
        Read what the dashboard shows and no task reads on its way:
        Uni and cards in the bag, 秘虹晶 in the shop, stamina and weekly claims on the weekly catalog,
        keys on the crisis catalog.
        """
        self.combat_leftover()

        self.ui_ensure(page_bag)
        self.bag_uni_get()
        self.bag_cards_get()

        self.ui_ensure(page_shop)
        self.shop_crystal_get()

        self.ui_ensure(page_weekly_remnant)
        self.stamina_get()
        self.weekly_remain_get()

        self.ui_ensure(page_crisis)
        self.ticket_get(currency=411)
        self.ticket_get(currency=412)

        self.config.task_delay(server_update=True)
