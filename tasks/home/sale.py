"""Sell the guide's boosted finished goods through 货品出售 (JP 商品の売却)."""
import re
import unicodedata
from dataclasses import dataclass
from functools import cache

from alasio.base.timer import Timer
from alasio.logger import logger

from assets.base.page.asset import MENU_CLOSE
from assets.base.popup.asset import POPUP_CONFIRM
from assets.home.hub.asset import HOME_GOTO_SALE
from assets.home.sale.asset import (
    SALE_CHECK, SALE_CONFIRM, SALE_MAX_MODE, SALE_REPORT_CLOSE, SALE_SORT_OFF, SALE_TITLE)
from module.base.button import ClickButton
from module.ocr.keyword import normalize
from module.ocr.ocr import Digit, DigitCounter, Ocr
from tasks.base.page import page_home
from tasks.home.advanced_planner import load_advanced_data
from tasks.home.base import HomeUI, known_player_level
from tasks.home.cook import GUIDE_GOLD_DISHES
from tasks.home.keywords import HomeCooking, HomeOrder, HomeProduct, HomeSellPrice

# Cards of the stock panel 我的背包, two columns: name, 数量N at the top right, unit price below the name
OCR_SALE_STOCK = Ocr((425, 175, 880, 585), name='OCR_HOME_SALE_STOCK')
# Cart total above 预计收入, right-aligned against the coin icon (the icon reads as 0, the box stops before it)
OCR_SALE_INCOME = Digit((1040, 120, 1190, 160), name='OCR_HOME_SALE_INCOME')
# Bottom right 本周获取上限：0/10000000 (JP 今週の獲得上限), right-aligned
OCR_SALE_WEEK = DigitCounter((940, 678, 1240, 703), name='OCR_HOME_SALE_WEEK')
# The stock list, for drags and settling
SALE_STOCK = ClickButton((437, 165, 870, 585), name='HOME_SALE_STOCK')
# Distance between the two card columns
SALE_CARD_PITCH = 220
WEEKLY_SALE_CAP = 10_000_000
# The label 数量N of a card, from the top left of its name
SALE_COUNT = (140, -9, 210, 11)
GUIDE_SALE_VIEWS = 8
GUIDE_SALE_STACKS = 4
# With goods given: every good of theirs may be in stock and go at its base price before the week ends
LOOP_SALE_VIEWS = 16
LOOP_SALE_STACKS = 12
REGEX_QUANTITY = re.compile(r'数量[:：]?(\d+)')
# The dialog after 出售, the game's notice_exchange_sell_immediately: 是否确认出售选中的货品？ /
# 選択した商品を売却しますか？ Any other dialog is cancelled, notice_exchange_sell_base_material too:
# 确定售卖基础素材么 / 基本素材を売却しますか？
OCR_SALE_DIALOG = Ocr((300, 320, 980, 410), name='OCR_HOME_SALE_DIALOG')
SALE_DIALOG_WORDS = ('出售选中', '商品を売却しますか')
# A stack the senior orders ask for is sold only when it holds this many orders' worth
SALE_ORDER_KEEP = 5


def sale_text(text):
    return re.sub(r'[\s,，]', '', unicodedata.normalize('NFKC', text))


def sale_name(text):
    """
    A goods name to compare, without the (han)dakuten of JP kana: OCR reads パ as バ (普通のペペバウダー).
    The card's price has to agree as well, names that differ only there never meet.
    """
    return ''.join(c for c in unicodedata.normalize('NFD', normalize(text)) if c not in '\u3099\u309a')


@cache
def guide_dishes():
    """
    Returns:
        set[tuple[str, int]]: (table, id) of the gold dishes of the guide, every star
    """
    return {('common_item', item) for ident in GUIDE_GOLD_DISHES for _, _, item in HomeCooking.find(ident).variants}


@cache
def guide_sale_prices():
    """Prices by the item name in every language of the game (CN and JP names never meet on one screen)"""
    dishes = guide_dishes()
    # 硬木, 坚岩 and the boards are made at the same bench. They are materials: the game asks another question for them,
    # which is cancelled, and nothing else would be sold on that visit
    materials = {(table, item) for r in HomeProduct.all() for table, item, _ in r.materials}
    crafts = {r.output[:2] for r in HomeProduct.all() if r.tab == '1008' and r.output[0] == 'common_item'} - materials
    return {name: price for price in HomeSellPrice.all()
            if price.item in dishes or price.item in crafts
            for name in map(sale_name, price.normalized.values())}


# Item type of the 异化作物 (耀目的金麦...): "不可食用，但能够高价出售", no recipe, order or quest takes them
SELL_ONLY_TYPE = 358


@cache
def sell_only_prices():
    """Prices of the goods that are only for sale, by the item name in every language of the game"""
    from tasks.item.keywords import Item
    out = {}
    for price in HomeSellPrice.all():
        if not price.item or price.item[0] != 'common_item':
            continue
        item = Item.find_or_none(price.item[1])
        if item is not None and item.type == SELL_ONLY_TYPE:
            for name in map(sale_name, price.normalized.values()):
                out[name] = price
    return out


@cache
def sale_order():
    """
    Returns:
        dict[str, int]: Name -> its place in the stock list, where the goods go by home_exchange_item.sortord: foods,
            dishes, flours, handicrafts, then the raw goods. With 按涨幅进行排序 the marked-up ones come first and the
            rest after them, both in this order (every visit of 12-24 and 12-25)
    """
    order = {('common_item', item['item_id']): item['sort'] for item in load_advanced_data()['exchange_items']
             if item['item_type'] == 3}
    return {name: order[price.item[:2]] for price in HomeSellPrice.all() if price.item and price.item[:2] in order
            for name in map(sale_name, price.normalized.values())}


def sale_goods(guide=True, surplus=False):
    """
    Args:
        guide (bool): The guide's boosted gold dishes and handicrafts, sold at the boosted price only
        surplus (bool): The goods only for sale (耀目 crops), sold at any price the card shows, boosted or not

    Returns:
        dict[str, tuple[HomeSellPrice, bool]]: Normalized name -> (price, if the base price is accepted too)
    """
    goods = {}
    if surplus:
        goods.update({name: (price, True) for name, price in sell_only_prices().items()})
    if guide:
        goods.update({name: (price, False) for name, price in guide_sale_prices().items()})
    return goods


def sale_boosted_price(price):
    return (135 * price + 99) // 100


def sale_dialog_known(text):
    """
    Args:
        text (str): Text of the dialog after 出售

    Returns:
        bool: If it asks to confirm the sale of the goods in the cart
    """
    text = normalize(text)
    return any(word in text for word in SALE_DIALOG_WORDS)


@cache
def order_goods(player_level):
    """
    The goods the senior orders ask for at a level: 23 彩窗装饰 are 260000 coins as an order and 23000 in the sale.

    Args:
        player_level (int): 星识等级, 0 if unknown

    Returns:
        dict[tuple[str, int], int]: (table, id) -> the most one order asks
    """
    out = {}
    for order in HomeOrder.instances.values():
        if order.level < 3 or (player_level and len(order.player_levels) == 2 and not
                               order.player_levels[0] <= player_level <= order.player_levels[1]):
            continue
        for table, ident, amount in order.needs:
            out[table, ident] = max(out.get((table, ident), 0), amount)
    return out


@dataclass(frozen=True)
class SaleOffer:
    name: str
    count: int
    unit_price: int
    button: ClickButton
    # (table, id) of the good
    item: tuple = ()

    @property
    def proceeds(self):
        return self.count * self.unit_price


def sale_week(image, expected=None):
    """
    Args:
        image (np.ndarray):
        expected (int): What the counter should show, read with its cap before (and the sale since then)

    Returns:
        int | None: Coins the sales took this week, None if the counter is not read with its 10000000 cap. The
            expected count also counts with a zero of the cap dropped: on a still page that repeats on every frame
            (live 12-23: 651074/1000000 six times, nothing was sold)
    """
    current, _, total = OCR_SALE_WEEK.ocr_single_line(image)
    if total == WEEKLY_SALE_CAP and current <= WEEKLY_SALE_CAP:
        return current
    if expected is not None and current == expected and total == WEEKLY_SALE_CAP // 10:
        return current
    return None


def sale_stock(rows, goods, image=None):
    """
    Read a card only when its exact name, quantity and unit price agree: the marked-up price or the base price.

    Args:
        rows (list[BoxedResult]):
        goods (dict): sale_goods()
        image: To read the 数量 of a card on its own if it is not in the rows, None to leave the card out

    Returns:
        list[SaleOffer]: The cards of these goods
    """
    stock = []
    for row in rows:
        x1, y1, x2, y2 = row.box
        name, _, quantity = sale_text(row.ocr_text).partition('数量')
        price, _ = goods.get(sale_name(name), (None, False))
        if price is None or price.price <= 0:
            continue
        height = max(y2 - y1, 12)
        if not quantity:
            counts = [match[1] for cell in rows if x2 <= cell.box[0] < x1 + SALE_CARD_PITCH
                      and abs(cell.box[1] - y1) <= height
                      and (match := REGEX_QUANTITY.fullmatch(sale_text(cell.ocr_text)))]
            if len(counts) != 1 and image is not None:
                # the detector passes over a short one, 数量2
                area = tuple(int(v + d) for v, d in zip((x1, y1, x1, y1), SALE_COUNT))
                text = sale_text(Ocr(area, name='OCR_HOME_SALE_COUNT').ocr_single_line(image))
                counts = [match[1] for match in [REGEX_QUANTITY.fullmatch(text)] if match]
            if len(counts) != 1:
                continue
            quantity = counts[0]
        quantity = quantity.lstrip(':')
        if not quantity.isdecimal() or len(quantity) > 6:
            continue
        count = int(quantity)
        shown = {sale_text(cell.ocr_text) for cell in rows
                 if x1 - 14 <= cell.box[0] < x1 + SALE_CARD_PITCH / 2 and y2 < cell.box[1] <= y2 + 4 * height}
        units = sale_boosted_price(price.price), price.price
        unit_price = next((unit for unit in units if str(unit) in shown), 0)
        if unit_price and count:
            stock.append(SaleOffer(price.cn, count, unit_price, ClickButton(row.box, name='HOME_SALE_ITEM'),
                                   tuple(price.item[:2])))
    return stock


def sale_choice(stock, remaining, goods, keep=None):
    """
    Args:
        stock (list[SaleOffer]): sale_stock()
        remaining (int): Coins the weekly cap still takes
        goods (dict): sale_goods()
        keep (dict): order_goods(), a stack under SALE_ORDER_KEEP orders' worth stays

    Returns:
        list[SaleOffer]: The stacks to sell, the one worth the most first: at the marked-up price, or for the goods
            that go at any, the base price as well
    """
    keep = keep or {}
    rules = {price.cn: (price.price, base_ok) for price, base_ok in goods.values()}
    offers = []
    for offer in stock:
        base, base_ok = rules.get(offer.name, (offer.unit_price, False))
        if offer.unit_price == base and not base_ok or offer.count < SALE_ORDER_KEEP * keep.get(offer.item, 0):
            continue
        if offer.proceeds <= remaining:
            offers.append(offer)
    return sorted(offers, key=lambda offer: -offer.proceeds)


def sale_offers(rows, remaining, goods=None, keep=None):
    """
    Returns:
        list[SaleOffer]: sale_choice() of the cards in view, of the guide's goods if none are given
    """
    if goods is None:
        goods = {name: (price, False) for name, price in guide_sale_prices().items()}
    return sale_choice(sale_stock(rows, goods), remaining, goods, keep)


def sale_names(rows):
    """
    Returns:
        list[str]: sale_name() of every text in view, the ones that name a good are among them
    """
    return [sale_name(sale_text(row.ocr_text).partition('数量')[0]) for row in rows]


def sale_place(rows, by_boost):
    """
    Args:
        rows (list[BoxedResult]):
        by_boost (bool): With 按涨幅进行排序 on

    Returns:
        tuple[bool, int]: How far the stock list was read: (past the marked-up goods, place in sale_order())
    """
    order = sale_order()
    if by_boost:
        goods = {name: (price, True) for price in HomeSellPrice.all() if price.item
                 for name in map(sale_name, price.normalized.values()) if name in order}
        places = [(card.unit_price == goods[sale_name(card.name)][0].price, order[sale_name(card.name)])
                  for card in sale_stock(rows, goods)]
    else:
        places = [(False, order[name]) for name in sale_names(rows) if name in order]
    return max(places, default=(False, 0))


class HomeSale(HomeUI):
    sale_list_read = False

    def is_in_sale(self):
        return self.appear(SALE_CHECK) and self.appear(SALE_TITLE)

    def sale_used(self, skip_first=True, expected=None):
        """
        Args:
            skip_first (bool):
            expected (int): See sale_week()

        Returns:
            int | None: The week's sales off the counter, read again on a few frames (the counter fades in after the
                page, OCR drops a zero of 10000000 at times), None if it is never read with its cap
        """
        for _ in self.loop(skip_first=skip_first, timeout=3):
            if self.handle_sale_report():
                continue
            used = sale_week(self.device.image, expected=expected)
            if used is not None:
                return used
        logger.warning('Weekly sale counter not read')
        return None

    def handle_sale_report(self):
        """
        The 财报 (market report) of the day, it covers 货品出售 on its first open of a game day and slides in a moment
        after the page.

        Returns:
            bool: If closed
        """
        if self.appear_then_click(SALE_REPORT_CLOSE, interval=2):
            logger.info('Close the market report')
            return True
        return False

    def sale_open(self):
        self.ui_ensure(page_home)
        if not self.appear_then_click(HOME_GOTO_SALE, interval=2):
            logger.warning('货品出售 entry not found in the home hub')
            return False
        # The 财报 of the day slides in over the page a moment after it (12-21: the page was taken, the report came
        # on top and stayed open after Home, HomeCook found no page under it): the page is taken once it stayed
        confirm = Timer(1.5, count=3).start()
        for _ in self.loop(timeout=10):
            if self.handle_sale_report():
                confirm.reset()
                continue
            if not self.is_in_sale():
                confirm.reset()
                continue
            if confirm.reached():
                return True
        logger.warning('货品出售 did not open')
        return False

    def sale_one(self, offer, used):
        logger.info(f'Sale: {offer.count} x {offer.name} at {offer.unit_price}')
        # the stack is tapped on the sale page only, a page that left (a popup, the hub) is not tapped into
        for _ in self.loop(skip_first=False, timeout=3):
            if not self.is_in_sale():
                return False
            if self.click_interval(offer.button, interval=2):
                break
        else:
            return False
        for _ in self.loop(timeout=5):
            if not self.is_in_sale() or sale_week(self.device.image, expected=used) != used:
                continue
            if OCR_SALE_INCOME.ocr_single_line(self.device.image) != offer.proceeds:
                continue
            if self.appear_then_click(SALE_CONFIRM, interval=2):
                break
        else:
            logger.warning(f'Guide sale preview was not verified for {offer.name}')
            return False
        # Before 12-22 the dialog was taken for an unknown one and cancelled: not one sale went through since the
        # guide mode was there, a million coins of goods lay in stock
        unknown = Timer(1.5, count=3)
        after = used + offer.proceeds
        # The counter moves before 获得 comes or behind it. Live 12-25 18:37 and 18:40 it was read 0.6 s before, the
        # sale was done, and the next look at the counter found 获得 over it: one stack a visit
        moved, closed = Timer(2, count=3), False
        for _ in self.loop(timeout=20):
            # 获得 lies over the page and its counter (live 12-22: a sale of 316980 was not seen under it). It is
            # tapped only while its own text shows, so no tap falls through to the page
            if self.handle_reward():
                closed = True
                continue
            if self.appear(POPUP_CONFIRM):
                text = OCR_SALE_DIALOG.ocr_dialog(self.device.image)
                if sale_dialog_known(text):
                    self.handle_popup_confirm()
                    continue
                # its text fades in
                unknown.start()
                if unknown.reached():
                    logger.warning(f'Unexpected confirmation during guide sale of {offer.name}: {text}')
                    self.bug_capture('sale_dialog')
                    self.handle_popup_cancel()
                    return False
                continue
            if sale_week(self.device.image, expected=after) == after:
                moved.start()
                if closed or moved.reached():
                    return True
        if moved.started():
            return True
        logger.warning(f'Guide sale receipt unconfirmed: {offer.name}, {offer.count}, expected {offer.proceeds}')
        return False

    def sale_sort_by_boost(self):
        """
        Turn on 按涨幅进行排序, the boosted goods come first.

        Returns:
            bool: If the list was re-sorted
        """
        if not self.appear(SALE_SORT_OFF):
            return False
        self.device.click(SALE_SORT_OFF)
        for _ in self.loop(timeout=3):
            if not self.appear(SALE_SORT_OFF):
                break
        self.wait_until_stable(SALE_STOCK)
        return True

    def sale_seen(self, stock):
        """
        The goods in view of the stock list, for those who keep count.

        Args:
            stock (list[SaleOffer]): sale_stock()
        """

    def sell_guide_goods(self, guide=True, surplus=False, goods=None, whole=False):
        """
        The list is read until each good that may go was seen or its place is passed. Goods that go marked up only end
        with the first card at its base price: 12-26 and 12-27 up to 15 views were read after the last sale.

        Args:
            guide (bool): Sell the guide's boosted gold dishes and handicrafts
            surplus (bool): Sell the goods only for sale (耀目 crops), Home.SellSurplus
            goods (dict | None): More of them, as sale_goods() gives them. The list is not sorted by mark-up if one of
                them may go at its base price: marked up or not, they come before the raw goods
            whole (bool): Read on to the place of the last one of `goods` also if none is marked up, to count them

        Returns:
            int: Coins of the verified sales. `sale_list_read` tells if nothing is left to look for: the list was read
                to its end, or the week is full
        """
        self.sale_list_read = False
        if not self.sale_open():
            return 0
        given = bool(goods)
        views, stacks = (LOOP_SALE_VIEWS, LOOP_SALE_STACKS) if given else (GUIDE_SALE_VIEWS, GUIDE_SALE_STACKS)
        goods = {**sale_goods(guide=guide, surplus=surplus), **(goods or {})}
        # Taken for sorted: a good that goes at its base price would come after every marked-up one
        sorted_by_boost = given and (whole or any(base_ok for _, base_ok in goods.values()))
        order = sale_order()
        # name -> (at the base price too, its place): the last place it may stand at
        unread = {price.cn: (base_ok or whole, order.get(sale_name(price.cn), 999))
                  for price, base_ok in goods.values()}
        keep = order_goods(known_player_level(getattr(self, 'config', None), default=0))
        sold = 0
        total = 0
        used = None
        # Views of the stock list read, the first one is on screen; sold stacks are counted apart, so a list with
        # nothing to sell ends after so many views instead of dragging until the repeated-click guard
        view = 1
        for _ in range(views + stacks):
            used = self.sale_used(skip_first=False, expected=used)
            image = self.device.image
            if not self.is_in_sale() or used is None:
                break
            if used >= WEEKLY_SALE_CAP:
                self.sale_list_read = True
                break
            if OCR_SALE_INCOME.ocr_single_line(image) != 0 or not self.appear(SALE_MAX_MODE):
                logger.info('Guide sale needs an empty cart in 最大模式')
                break
            if not sorted_by_boost:
                sorted_by_boost = True
                if self.sale_sort_by_boost():
                    continue
            rows = OCR_SALE_STOCK.detect_and_ocr(image)
            stock = sale_stock(rows, {**sale_goods(), **goods}, image)
            self.sale_seen(stock)
            by_boost = not self.appear(SALE_SORT_OFF)
            place, read = sale_place(rows, by_boost), {offer.name for offer in stock}
            # in view but not read: its price is below the edge, the next view shows it
            cut = {goods[name][0].cn for name in sale_names(rows) if name in goods}
            unread = {name: (base_ok, last) for name, (base_ok, last) in unread.items()
                      if name not in read and (name in cut or place <= (by_boost and base_ok, last))}
            offers = sale_choice(stock, WEEKLY_SALE_CAP - used, goods, keep)
            if offers:
                if not self.sale_one(offers[0], used):
                    break
                sold += 1
                total += offers[0].proceeds
                used += offers[0].proceeds
                if sold >= stacks:
                    break
                self.device.screenshot()
                continue
            if not unread or view >= views:
                logger.info('Every good that may go was read or passed' if not unread
                            else 'No guide goods to sell in the stock list')
                self.sale_list_read = True
                break
            x = (SALE_STOCK.area[0] + SALE_STOCK.area[2]) // 2
            self.device.drag((x, 520), (x, 300), name='HOME_SALE_DRAG')
            self.wait_until_stable(SALE_STOCK)
            # the views are counted, more of them than the click guard lets pass
            self.device.click_record_remove('HOME_SALE_DRAG')
            view += 1
        for _ in self.loop(skip_first=False, timeout=5):
            if self.ui_page_appear(page_home):
                break
            if self.handle_sale_report():
                continue
            self.appear_then_click(MENU_CLOSE, interval=2)
        logger.attr('GuideSale', f'{sold} stacks, {total} coins verified')
        return total
