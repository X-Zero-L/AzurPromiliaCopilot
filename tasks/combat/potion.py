import re

from alasio.base.timer import Timer
from alasio.logger import logger

from assets.combat.potion.asset import ITEM_USE, USE_CHECK, USE_CLOSE, USE_CONFIRM
from module.base.button import ClickButton
from module.ocr.keyword import names_of, normalize
from module.ocr.ocr import Digit, DigitCounter, Ocr
from tasks.base.page import page_bag
from tasks.base.ui import UI
from tasks.item.icon import SCALE_BAG, ItemIcon, item_find
from tasks.item.keywords import Item

# 原初水滴, restores 60 stamina, never expires
POTION = ItemIcon(Item.find(100000))
# 凝萃原初水滴, the same but it vanishes after a while. Items 100010 to 100012 share the picture
POTION_EXPIRING = ItemIcon(Item.find(100010))
# Stamina one potion gives
POTION_STAMINA = 60
# Natural regeneration stops here, potions can go beyond it
STAMINA_CAP = 300
STAMINA_TOTAL = 300
# Item grid of the bag
BAG_GRID = ClickButton((100, 130, 900, 680), name='BAG_GRID')
# Name of the selected item on the panel at the right of the bag
OCR_PANEL_NAME = Ocr((950, 228, 1222, 258), name='OCR_BAG_ITEM_NAME')

# The use dialog of an item
# Its name
OCR_USE_NAME = Ocr((522, 214, 800, 246), name='OCR_USE_NAME')
# Stamina "21/300" at the top right, right of the drop icon
OCR_USE_STAMINA = DigitCounter((1150, 24, 1250, 54), name='OCR_USE_STAMINA')
# Time left before the item vanishes "12天3小时", only on items that expire
OCR_USE_EXPIRE = Ocr((184, 494, 276, 518), name='OCR_USE_EXPIRE')
# Quantity between - and +
OCR_USE_QUANTITY = Digit((640, 467, 726, 495), name='OCR_USE_QUANTITY')
USE_PLUS = ClickButton((782, 469, 806, 493), name='USE_PLUS')
USE_MINUS = ClickButton((559, 469, 583, 493), name='USE_MINUS')


def parse_expire(text):
    """
    Args:
        text (str): Time left of an expiring item, e.g. "12天3小时", "5小时20分", "36分钟"

    Returns:
        float | None: Hours, None if the text is not a time
    """
    text = text.replace(' ', '')
    hours = 0.
    found = False
    for pattern, scale in ((r'(\d+)[天日]', 24), (r'(\d+)(?:小?时|時間)', 1), (r'(\d+)分', 1 / 60)):
        res = re.search(pattern, text)
        if res:
            hours += int(res.group(1)) * scale
            found = True
    return hours if found else None


def potion_plan(stamina, need, expiring, expiring_soon, normal,
                use_expiring, use_normal, normal_reserve, daily_limit, used_today):
    """
    How many potions to use now.

    Potions about to expire are used whatever the stamina and the daily limit are, they would be
    lost otherwise. The others are used when the stamina is short of one more run, the expiring
    ones first, up to the stamina cap, the reserve of 原初水滴 and the daily limit.

    Args:
        stamina (int | None): Current stamina, None if unknown
        need (int): Stamina that one more run needs, with what the user keeps
        expiring (int): 凝萃原初水滴 in the bag
        expiring_soon (int): Those of them that expire within the hours the user set
        normal (int): 原初水滴 in the bag
        use_expiring (str): do_not_use, before_expire, when_short
        use_normal (str): do_not_use, when_short
        normal_reserve (int): 原初水滴 to keep
        daily_limit (int): Potions per day, 0 for no limit
        used_today (int):

    Returns:
        tuple[int, int]: (凝萃原初水滴 to use, 原初水滴 to use)
    """
    plan_expiring = 0
    if use_expiring in ('before_expire', 'when_short'):
        plan_expiring = min(expiring_soon, expiring)
    if stamina is None:
        return plan_expiring, 0

    stamina += plan_expiring * POTION_STAMINA
    if stamina >= need:
        return plan_expiring, 0
    want = (STAMINA_CAP - stamina) // POTION_STAMINA
    if daily_limit > 0:
        want = min(want, daily_limit - used_today - plan_expiring)
    if want <= 0:
        return plan_expiring, 0

    more = 0
    if use_expiring == 'when_short':
        more = min(want, expiring - plan_expiring)
        want -= more
    plan_normal = 0
    if use_normal == 'when_short':
        plan_normal = max(min(want, normal - normal_reserve), 0)
    return plan_expiring + more, plan_normal


class StaminaPotion(UI):
    def potion_scan(self):
        """
        Find the stamina potions in the bag, read how many there are and write it to the dashboard.

        Returns:
            dict[ItemIcon, int]: Potion: count. A potion that is not in the bag is not in the dict.

        Pages:
            in: page_bag, tab 道具
        """
        potions = {}
        found = item_find(self.device.image, [POTION, POTION_EXPIRING], tuple(BAG_GRID.area), SCALE_BAG)
        for icon, button in found.items():
            x1, y1, x2, y2 = button.area
            x, y = (x1 + x2) // 2, (y1 + y2) // 2
            # The count is on the dark bar under the icon
            count = Digit((x - 42, y + 40, x + 42, y + 61), name='PotionCount').ocr_single_line(self.device.image)
            potions[icon] = count
        logger.attr('Potion', {icon.item.cn: count for icon, count in potions.items()})
        with self.config.batch_set():
            self.config.Potion.set(potions.get(POTION, 0))
            self.config.PotionExpiring.set(potions.get(POTION_EXPIRING, 0))
        return potions

    def potion_bag_enter(self):
        """
        Pages:
            in: Any
            out: page_bag, item grid loaded
        """
        self.ui_ensure(page_bag)
        # The grid fades in with the page
        self.wait_until_stable(BAG_GRID)

    def is_potion_selected(self, icon):
        """
        Returns:
            bool: If the item panel of the bag shows this potion
        """
        name = OCR_PANEL_NAME.ocr_single_line(self.device.image)
        return normalize(name) in names_of(icon.item.cn)

    def potion_use_enter(self, icon):
        """
        Open the use dialog of a potion.

        Args:
            icon (ItemIcon): POTION or POTION_EXPIRING

        Returns:
            bool: False if the potion is not in the bag

        Pages:
            in: page_bag
            out: use dialog of the potion
        """
        logger.info(f'Potion use enter: {icon.item.cn}')
        # The dialog slides in, its name is cut on the first frames
        settle = Timer(0.6, count=2)
        for _ in self.loop():
            if self.appear(USE_CHECK):
                if not settle.started():
                    settle.start()
                if not settle.reached():
                    continue
                name = OCR_USE_NAME.ocr_single_line(self.device.image).replace(' ', '')
                if normalize(name) in names_of(icon.item.cn):
                    return True
                # The dialog of another item, never use what was not asked for
                logger.warning(f'Use dialog of {name!r}, close it')
                if self.appear_then_click(USE_CLOSE, interval=2):
                    continue
                continue
            settle.clear()
            if not self.ui_page_appear(page_bag):
                if self.ui_additional():
                    continue
                continue
            if self.is_potion_selected(icon):
                if self.appear_then_click(ITEM_USE, interval=2):
                    continue
                continue
            button = icon.find(self.device.image, tuple(BAG_GRID.area), SCALE_BAG)
            if button is None:
                logger.info(f'No {icon.item.cn} in the bag')
                return False
            self.click_interval(button, interval=2)
        return False

    def potion_use_read(self):
        """
        Returns:
            tuple[int | None, float | None]: Stamina, and the hours left of an expiring potion
                (None on a potion that does not expire)

        Pages:
            in: use dialog
        """
        current, _, total = OCR_USE_STAMINA.ocr_single_line(self.device.image)
        stamina = current if total == STAMINA_TOTAL else None
        if stamina is not None:
            self.config.Stamina.set(stamina, error='cap')
        hours = parse_expire(OCR_USE_EXPIRE.ocr_single_line(self.device.image))
        logger.attr('Stamina', stamina)
        logger.attr('PotionExpireHours', hours)
        return stamina, hours

    def potion_use_close(self):
        """
        Pages:
            in: use dialog
            out: page_bag
        """
        for _ in self.loop():
            if not self.appear(USE_CHECK) and self.ui_page_appear(page_bag):
                break
            if self.appear(USE_CHECK) and self.appear_then_click(USE_CLOSE, interval=2):
                continue

    def potion_use_confirm(self, quantity):
        """
        Set the quantity and use the potions.

        Args:
            quantity (int): At least 1

        Returns:
            int: Potions used

        Pages:
            in: use dialog
            out: page_bag
        """
        logger.info(f'Potion use: {quantity}')
        # The dialog opens at 1, + stops at what is owned
        self.ui_ensure_index(quantity, letter=OCR_USE_QUANTITY, next_button=USE_PLUS, prev_button=USE_MINUS,
                             skip_first_screenshot=True)
        current = OCR_USE_QUANTITY.ocr_single_line(self.device.image)
        if not 0 < current <= quantity:
            # Unreadable, or more than asked for and - did not take it
            logger.warning(f'Potion quantity {current} of {quantity}, use nothing')
            self.potion_use_close()
            return 0

        # 使用 -> 获得 popup -> bag
        used = False
        for _ in self.loop():
            if self.handle_reward():
                used = True
                continue
            if used and self.ui_page_appear(page_bag):
                break
            if self.appear(USE_CHECK) and self.appear_then_click(USE_CONFIRM, interval=3):
                continue
        self.config.PotionUsedToday.add(current)
        return current

    def potion_run(self, need):
        """
        Use stamina potions as the settings allow.

        Args:
            need (int): Stamina that one more run needs, with what the user keeps

        Returns:
            int: Potions used

        Pages:
            in: Any
            out: page_bag, or untouched if the settings use no potion
        """
        conf = self.config.StaminaPotion
        if conf.Expiring == 'do_not_use' and conf.Normal == 'do_not_use':
            return 0
        logger.hr('Stamina potion', level=2)
        self.config.PotionUsedToday.update()
        self.potion_bag_enter()
        potions = self.potion_scan()
        expiring = potions.get(POTION_EXPIRING, 0)
        normal = potions.get(POTION, 0)
        used = 0

        # 凝萃原初水滴: one at a time while it is about to expire, the timer is of the oldest one,
        # then what the shortage asks for
        while conf.Expiring != 'do_not_use' and expiring > 0:
            if not self.potion_use_enter(POTION_EXPIRING):
                break
            stamina, hours = self.potion_use_read()
            soon = hours is not None and hours <= conf.ExpireHours
            quantity, _ = potion_plan(
                stamina, need, expiring=expiring, expiring_soon=1 if soon else 0, normal=0,
                use_expiring=conf.Expiring, use_normal='do_not_use', normal_reserve=0,
                daily_limit=conf.DailyLimit, used_today=self.config.PotionUsedToday.Value)
            if soon:
                quantity = 1
            if quantity <= 0:
                self.potion_use_close()
                break
            done = self.potion_use_confirm(quantity)
            used += done
            expiring -= done
            if not soon or not done:
                break

        # 原初水滴
        if conf.Normal != 'do_not_use' and normal > conf.NormalReserve:
            if self.potion_use_enter(POTION):
                stamina, _ = self.potion_use_read()
                _, quantity = potion_plan(
                    stamina, need, expiring=0, expiring_soon=0, normal=normal,
                    use_expiring='do_not_use', use_normal=conf.Normal, normal_reserve=conf.NormalReserve,
                    daily_limit=conf.DailyLimit, used_today=self.config.PotionUsedToday.Value)
                if quantity > 0:
                    used += self.potion_use_confirm(quantity)
                else:
                    self.potion_use_close()

        if used:
            self.device.screenshot()
            self.potion_scan()
        logger.attr('PotionUsed', used)
        return used
