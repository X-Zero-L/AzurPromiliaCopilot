import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from alasio.base.image.imfile import image_load
from alasio.testing.screenshot import image

from assets.base.popup.asset import POPUP_CONFIRM
from assets.home.farm.asset import AUTO_SEED, AUTO_SEED_ON, HIGH_STAR_SEED, HIGH_STAR_SEED_ON
from assets.home.hub.asset import HOME_GOTO_SALE
from assets.home.sale.asset import (
    SALE_CHECK, SALE_CONFIRM, SALE_MAX_MODE, SALE_REPORT_CLOSE, SALE_SORT_OFF, SALE_TITLE)
from module.base.button import ClickButton, get_button
from module.base.lang import set_game_lang
from module.config.config import Config
from tasks.base.page import page_home
from tasks.home.base import coin_plausible
from tasks.home.home import Home
from tasks.home.keywords import HomeOrder, HomeSellPrice
from tasks.home.order import OCR_ORDER_COIN
from tasks.home.sale import (OCR_SALE_DIALOG, sale_dialog_known,
    OCR_SALE_INCOME, OCR_SALE_STOCK, order_goods, sale_boosted_price, sale_choice, sale_goods, sale_name, sale_offers,
    sale_order, sale_place, sale_stock, sale_week)
from tests.jp_util import jp_only
from tests.sim import GuardDevice, SimDevice


def collection(name):
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(root, 'collection', name)


class SaleSim(SimDevice):
    """The hub, a tap on 货品出售, its page for a moment, then the 财报 of the day over it until its X"""
    frames = {
        'hub': 'home/hub.webp',
        'page': 'home/sale_empty.webp',
        'report': 'home/sale_report_left_open.webp',
    }

    def __init__(self, clock=None):
        self.state = 'hub'
        self.shots = 0
        self.images = {k: image_load(collection(v)) for k, v in self.frames.items()}
        super().__init__(clock)

    def render(self):
        if self.state == 'page' and self.shots == 2:
            self.state = 'report'
        return self.images[self.state]

    def screenshot(self):
        self.shots += 1
        return super().screenshot()

    def on_click(self, button):
        if button.name == 'HOME_GOTO_SALE':
            self.state, self.shots = 'page', 0
        elif button.name == 'SALE_REPORT_CLOSE':
            self.state, self.shots = 'page', 3


@pytest.fixture
def jp():
    set_game_lang('jp')
    yield
    set_game_lang('cn')


class TestSaleCN:
    @image('home/sale_report.webp')
    def test_report_covers_the_page(self, main: Home):
        assert main.appear(SALE_REPORT_CLOSE) is True
        assert main.is_in_sale() is False

    @image('home/sale_report.webp')
    def test_settlement_report_shifted_close_x(self, main: Home, monkeypatch):
        # 出货结算 (shipment settlement) carries the same round X at (1147, 42, 1175, 70),
        # 58 px left and 10 px above the daily 财报 X at (1205, 52, 1233, 80).
        img = main.device.image.copy()
        close_patch = img[47:85, 1200:1238].copy()
        img[47:85, 1200:1238] = img[47:85, 1100:1138]
        img[37:75, 1142:1180] = close_patch
        main.device.set_image(img)

        assert main.appear(SALE_REPORT_CLOSE) is True
        clicked = []
        monkeypatch.setattr(main.device, 'click', lambda button: clicked.append((str(button), tuple(button.button))))
        assert main.handle_sale_report() is True
        assert len(clicked) == 1
        assert clicked[0][0] == 'SALE_REPORT_CLOSE'
        x1, y1, x2, y2 = clicked[0][1]
        assert abs((x1 + x2) / 2 - 1161) <= 3 and abs((y1 + y2) / 2 - 56) <= 3

        # Left open after Home: ui_get_current_page() must also close it via SALE_REPORT_CLOSE
        clicked.clear()
        main.interval_clear(SALE_REPORT_CLOSE)
        frames = iter([img, image_load(collection('home/hub.webp'))])
        monkeypatch.setattr(main.device, 'screenshot', lambda: main.device.set_image(next(frames)) or main.device.image)
        assert main.ui_get_current_page(skip_first_screenshot=False) == page_home
        assert [name for name, _ in clicked] == ['SALE_REPORT_CLOSE']

    @image('home/sale_report_left_open.webp')
    def test_report_left_open_is_closed_from_any_page(self, main: Home, monkeypatch):
        # 12-21 05:00 stuck frame: Home took the page before the report came over it and left it open, HomeCook's
        # ui_ensure found no page. Its round X is closed like the X of a page now.
        assert main.appear(SALE_REPORT_CLOSE) is True
        clicks = []
        monkeypatch.setattr(main.device, 'click', lambda button: clicks.append(str(button)))
        frames = iter([main.device.image, image_load(collection('home/hub.webp'))])
        monkeypatch.setattr(main.device, 'screenshot', lambda: main.device.set_image(next(frames)) or main.device.image)
        assert main.ui_get_current_page(skip_first_screenshot=False) == page_home
        assert clicks == ['SALE_REPORT_CLOSE']

    def test_report_after_the_page(self, clock):
        # The page shows a moment before the report slides over it: sale_open() takes the page once it stayed
        device = SaleSim(clock)
        main = Home(Config('template', task='Home'), device=device)
        main.ui_ensure = lambda page: None
        assert main.sale_open() is True
        assert [str(b) for b in device.clicks] == ['HOME_GOTO_SALE', 'SALE_REPORT_CLOSE']
        assert device.state == 'page'

    @image('home/sale_empty.webp')
    def test_page(self, main: Home):
        assert main.is_in_sale() is True
        assert main.appear(SALE_REPORT_CLOSE) is False
        assert main.appear(SALE_MAX_MODE) is True
        assert main.appear(SALE_SORT_OFF) is True
        assert main.appear(SALE_CONFIRM) is True
        assert sale_week(main.device.image) == 0
        assert OCR_SALE_INCOME.ocr_single_line(main.device.image) == 0

    @image('home/sale_empty.webp')
    def test_short_counts(self, main: Home):
        # the detector passes over 数量2 and 数量9. Live 12-25 16:17 no stack of 金麦腿扒千层 had a count that way
        goods = {sale_name(price.cn): (price, True) for price in map(HomeSellPrice.find, ('古力炉', '雕花首饰盒'))}
        rows = OCR_SALE_STOCK.detect_and_ocr(main.device.image)
        rows = [row for row in rows if row.ocr_text not in ('数量2', '数量9')]
        assert sale_stock(rows, goods) == []
        stock = sale_stock(rows, goods, main.device.image)
        assert {(o.name, o.count, o.unit_price) for o in stock} == {('古力炉', 2, 275), ('雕花首饰盒', 9, 200)}
        # each at its base price: only the one that goes at any
        goods[sale_name('古力炉')] = HomeSellPrice.find('古力炉'), False
        assert [o.name for o in sale_choice(stock, 10_000_000, goods)] == ['雕花首饰盒']
        # not a good of the choice, or no room left in the week
        assert sale_choice(stock, 10_000_000, {}) == [] and sale_choice(stock, 1799, goods) == []

    @image('home/sale_million.webp')
    def test_place(self, main: Home):
        # not sorted by mark-up: 森镜木鼓 and 轻羽冠 at the end of the view, whatever their price
        rows = OCR_SALE_STOCK.detect_and_ocr(main.device.image)
        assert main.appear(SALE_SORT_OFF) is True
        assert sale_place(rows, by_boost=False) == (False, sale_order()[sale_name('森镜木鼓')])
        assert sale_place([], by_boost=False) == (False, 0)

    @image('home/scene_leave_dialog.webp')
    def test_dialog_text(self, main: Home):
        # one short line in the middle of the dialog, as 是否确认出售选中的货品. Read as a single line of the whole area
        # 是否 came out as 是百 and the sale was cancelled (12-22)
        text = OCR_SALE_DIALOG.ocr_dialog(main.device.image)
        assert text.startswith('是否要离开家园') and not sale_dialog_known(text)
        assert sale_dialog_known('是否确认出售选中的货品？')
        assert sale_dialog_known('選択した商品を売却しますか？')
        # Raw materials in the cart: not what this sells, cancelled in both languages
        assert not sale_dialog_known('确定售卖基础素材么，加工后产品会获得更多收益')
        assert not sale_dialog_known('基本素材を売却しますか？加工後の製品はより高い利益を得られます。')

    @image('home/sale_dialog.webp')
    def test_sale_dialog(self, main: Home):
        # live 12-22, the dialog the first sale was confirmed on
        assert main.appear(POPUP_CONFIRM) is True
        assert sale_dialog_known(OCR_SALE_DIALOG.ocr_dialog(main.device.image))

    @image('home/sale_million.webp')
    def test_after_the_sale(self, main: Home):
        # 806482 + 316980 coins are shown as 1m at the place the order board has them too, Digit read 1
        assert sale_week(main.device.image) == 316980
        assert OCR_ORDER_COIN.ocr_single_line(main.device.image) == 1_000_000

    @image('home/fruit_clear_dialog.webp')
    def test_dialog_lines(self, main: Home):
        text = OCR_SALE_DIALOG.ocr_dialog(main.device.image)
        assert text.startswith('是否确认铲除') and text.endswith('播种')

    @image('home/farm_auto_seed.webp')
    def test_farm_auto_seed_on(self, main: Home):
        assert main.appear(AUTO_SEED) is True
        assert main.appear(AUTO_SEED_ON) is True

    @image('home/seed_high_star_off.webp')
    def test_seed_high_star_off(self, main: Home):
        assert main.appear(HIGH_STAR_SEED) is True
        assert main.appear(HIGH_STAR_SEED_ON) is False
        # the tick box right of the label, the same place on both servers
        assert get_button(HIGH_STAR_SEED).button == (1140, 510, 1172, 542)


@pytest.mark.usefixtures('jp')
class TestSaleJP:
    @image('home/jp_hub_sale.webp')
    def test_hub_entry(self, main: Home):
        assert jp_only(main, HOME_GOTO_SALE)

    @image('home/jp_sale_report.webp')
    def test_report_covers_the_page(self, main: Home):
        assert main.appear(SALE_REPORT_CLOSE) is True
        assert main.is_in_sale() is False

    @image('home/jp_sale_empty.webp')
    def test_page(self, main: Home):
        assert jp_only(main, SALE_CHECK, SALE_TITLE, SALE_MAX_MODE, SALE_SORT_OFF, SALE_CONFIRM)
        assert sale_week(main.device.image) == 0
        assert OCR_SALE_INCOME.ocr_single_line(main.device.image) == 0

    @image('home/jp_sale_sorted.webp')
    def test_sorted(self, main: Home):
        assert main.is_in_sale() is True
        assert main.appear(SALE_SORT_OFF) is False

    @image('home/jp_sale_cart.webp')
    def test_cart(self, main: Home):
        # 普通のポポクッキー（小） x345 at 18; the empty-cart hint stays while the cart holds something
        assert OCR_SALE_INCOME.ocr_single_line(main.device.image) == 6210
        assert sale_week(main.device.image) == 0

    @image('home/jp_sale_sorted.webp')
    def test_offers_read_jp_names(self, main: Home, monkeypatch):
        # 普通のペペパウダー x384, 54 boosted to 73 on the card, OCR reads it 普通のペペバウダー.
        # Not a guide good: offered as one to test the card parser
        price = HomeSellPrice.find('普通のペペパウダー')
        monkeypatch.setattr('tasks.home.sale.guide_sale_prices',
                            lambda: {sale_name(name): price for name in price.normalized.values()})
        assert sale_boosted_price(price.price) == 73
        offers = sale_offers(OCR_SALE_STOCK.detect_and_ocr(main.device.image), 10_000_000)
        assert [(o.name, o.count, o.unit_price) for o in offers] == [('普通派派粉', 384, 73)]
        # sorted by mark-up: all in view are marked up, the last price that is not cut off is the one of 硬い木板
        rows = OCR_SALE_STOCK.detect_and_ocr(main.device.image)
        assert sale_place(rows, by_boost=True) == (False, sale_order()[sale_name('硬い木板')])
        # nothing fits under the weekly cap that is left
        assert sale_offers(OCR_SALE_STOCK.detect_and_ocr(main.device.image), 73 * 384 - 1) == []

    @image('home/jp_farm_auto_seed.webp')
    def test_farm_auto_seed_on(self, main: Home):
        assert jp_only(main, AUTO_SEED, AUTO_SEED_ON)

    @image('home/jp_farm_auto_seed_off.webp')
    def test_farm_auto_seed_off(self, main: Home):
        assert main.appear(AUTO_SEED) is True
        assert main.appear(AUTO_SEED_ON) is False
        # the 开启 half of the JP switch, right of the longer label
        assert get_button(AUTO_SEED).button == (427, 583, 478, 602)

    @image('home/jp_seed_high_star_off.webp')
    def test_seed_high_star_off(self, main: Home):
        assert jp_only(main, HIGH_STAR_SEED)
        assert main.appear(HIGH_STAR_SEED_ON) is False

    @image('home/jp_seed_high_star_on.webp')
    def test_seed_high_star_on(self, main: Home):
        assert main.appear(HIGH_STAR_SEED) is True
        assert main.appear(HIGH_STAR_SEED_ON) is True


def test_no_goods_ends_after_the_view_cap(monkeypatch):
    # PR #63: nothing to sell reads GUIDE_SALE_VIEWS views (GUIDE_SALE_VIEWS - 1 drags), closes and returns 0
    from types import SimpleNamespace

    from tasks.home import sale

    main = sale.HomeSale.__new__(sale.HomeSale)
    drags = []
    main.device = SimpleNamespace(image=None, drag=lambda *a, **kw: drags.append(kw.get('name')),
                                  screenshot=lambda: None, click_record_remove=lambda name: 1)
    monkeypatch.setattr(sale.HomeSale, 'sale_open', lambda self: True)
    monkeypatch.setattr(sale.HomeSale, 'sale_used', lambda self, skip_first=True, expected=None: 0)
    monkeypatch.setattr(sale.HomeSale, 'is_in_sale', lambda self: True)
    monkeypatch.setattr(sale.HomeSale, 'sale_sort_by_boost', lambda self: False)
    monkeypatch.setattr(sale.HomeSale, 'appear', lambda self, button, *a, **kw: button is sale.SALE_MAX_MODE)
    monkeypatch.setattr(sale.HomeSale, 'wait_until_stable', lambda self, button: None)
    monkeypatch.setattr(sale.HomeSale, 'ui_page_appear', lambda self, page: True)
    monkeypatch.setattr(sale.HomeSale, 'loop', lambda self, **kw: iter([None]))
    monkeypatch.setattr(sale.OCR_SALE_INCOME, 'ocr_single_line', lambda image: 0)
    monkeypatch.setattr(sale.OCR_SALE_STOCK, 'detect_and_ocr', lambda image: [])
    assert main.sell_guide_goods() == 0
    assert drags == ['HOME_SALE_DRAG'] * (sale.GUIDE_SALE_VIEWS - 1)


def test_sell_only_goods():
    from tasks.home.sale import sale_goods, sell_only_prices
    names = {price.cn for price in sell_only_prices().values()}
    assert '耀目的金麦' in names and '耀目的金沙南瓜' in names
    # no food, flour or handicraft is only for sale
    assert not any(not name.startswith('耀目的') for name in names)
    goods = sale_goods(guide=False, surplus=True)
    assert goods and all(base_ok for _, base_ok in goods.values())
    assert sale_goods(guide=False, surplus=False) == {}


def test_offers_base_price(monkeypatch):
    # a sell-only good takes its base price as well as the boosted one, a guide good only the boosted one
    from types import SimpleNamespace
    price = HomeSellPrice.find('耀目的金麦')

    def rows(unit):
        return [SimpleNamespace(box=(440, 180, 600, 200), ocr_text='耀目的金麦数量12'),
                SimpleNamespace(box=(440, 210, 500, 228), ocr_text=str(unit))]

    goods = {sale_name(price.cn): (price, True)}
    assert [(o.count, o.unit_price) for o in sale_offers(rows(700), 10_000_000, goods)] == [(12, 700)]
    assert [(o.count, o.unit_price) for o in sale_offers(rows(945), 10_000_000, goods)] == [(12, 945)]
    goods = {sale_name(price.cn): (price, False)}
    assert sale_offers(rows(700), 10_000_000, goods) == []


class TestOrderGoods:
    """v0.4.11 read a field the orders did not have: the scheduler stopped at the first sale of a known 星识等级"""

    @pytest.mark.parametrize('level', range(0, 81, 5))
    def test_every_level(self, level):
        assert all(amount > 0 for amount in order_goods(level).values())

    def test_level_picks_the_orders(self):
        # 高级 orders for 星识 45 and up are not on the board at 20
        assert set(order_goods(20)) < set(order_goods(0))
        assert order_goods(55) and order_goods(55) != order_goods(20)

    def test_orders_have_their_levels(self):
        for order in HomeOrder.instances.values():
            assert order.player_levels == () or len(order.player_levels) == 2 and \
                order.player_levels[0] <= order.player_levels[1], order


@pytest.mark.parametrize('level', [0, 20, 55])
def test_a_sale_from_start_to_end(monkeypatch, level):
    # the whole sale at a known 星识等级: a good no order asks for is sold, a small stack of an order good stays
    from types import SimpleNamespace

    import tasks.home.sale as sale
    guide = {price.item[:2]: price for price in sale.guide_sale_prices().values()}
    wanted = order_goods(level)
    ordered = next(price for item, price in guide.items() if order_goods(55).get(item))
    free = next(price for item, price in guide.items() if item not in order_goods(0))
    stock = {free: 3, ordered: 1}
    kept = sale.SALE_ORDER_KEEP * wanted.get(ordered.item[:2], 0) > 1
    assert kept or level == 20

    def rows(image):
        out = []
        for y, (price, count) in zip((180, 280), stock.items()):
            out.append(SimpleNamespace(box=(440, y, 600, y + 20), ocr_text=f'{price.cn}数量{count}'))
            out.append(SimpleNamespace(box=(440, y + 30, 500, y + 48),
                                       ocr_text=str(sale.sale_boosted_price(price.price))))
        return out

    def sale_one(self, offer, used):
        assert offer.count == stock.pop(HomeSellPrice.find(offer.name))
        return True

    main = sale.HomeSale.__new__(sale.HomeSale)
    main.config = SimpleNamespace()
    main.device = SimpleNamespace(image=None, drag=lambda *a, **kw: None, screenshot=lambda: None,
                                  click_record_remove=lambda name: 1)
    monkeypatch.setattr(sale, 'known_player_level', lambda config, default=999: level)
    monkeypatch.setattr(sale.HomeSale, 'sale_open', lambda self: True)
    monkeypatch.setattr(sale.HomeSale, 'sale_used', lambda self, skip_first=True, expected=None: 0)
    monkeypatch.setattr(sale.HomeSale, 'is_in_sale', lambda self: True)
    monkeypatch.setattr(sale.HomeSale, 'sale_sort_by_boost', lambda self: False)
    monkeypatch.setattr(sale.HomeSale, 'sale_one', sale_one)
    monkeypatch.setattr(sale.HomeSale, 'appear', lambda self, button, *a, **kw: button is sale.SALE_MAX_MODE)
    monkeypatch.setattr(sale.HomeSale, 'wait_until_stable', lambda self, button: None)
    monkeypatch.setattr(sale.HomeSale, 'ui_page_appear', lambda self, page: True)
    monkeypatch.setattr(sale.HomeSale, 'loop', lambda self, **kw: iter([None]))
    monkeypatch.setattr(sale.OCR_SALE_INCOME, 'ocr_single_line', lambda image: 0)
    monkeypatch.setattr(sale.OCR_SALE_STOCK, 'detect_and_ocr', rows)
    assert main.sell_guide_goods() >= 3 * sale.sale_boosted_price(free.price)
    assert set(stock) == ({ordered} if kept else set())


@pytest.mark.parametrize('before', [False, True])
def test_sale_under_the_reward_page(monkeypatch, before):
    # live 12-22: after 确认 the page 获得 lay over the counter, the sale of 316980 was taken for a failed one
    # live 12-25: the counter had moved before 获得 came, which then lay over the next stack
    from types import SimpleNamespace

    from assets.base.popup.asset import GET_REWARD
    from tasks.home import sale

    main = sale.HomeSale.__new__(sale.HomeSale)
    clicks = []
    state = {'page': 'sale', 'frames': 0}
    shows = {'sale': (SALE_CHECK, SALE_TITLE), 'cart': (SALE_CHECK, SALE_TITLE, SALE_CONFIRM),
             'dialog': (POPUP_CONFIRM,), 'opening': (), 'reward': (GET_REWARD,), 'closing': (),
             'sold': (SALE_CHECK, SALE_TITLE, SALE_CONFIRM)}
    shows['moved'] = shows['sold']
    after = {'HOME_SALE_ITEM': 'cart', 'SALE_CONFIRM': 'dialog', 'POPUP_CONFIRM': 'moved' if before else 'opening',
             'GET_REWARD': 'closing'}

    def click(button):
        assert button.name in after and state['page'] != 'sold', button
        clicks.append(button.name)
        state['page'] = after[button.name]

    def loop(self, skip_first=True, timeout=0):
        for _ in range(12):
            # the pages that only fade pass by themselves
            passes = {'opening': 'reward', 'closing': 'sold', 'moved': 'reward'}
            state['page'] = passes.get(state['page'], state['page']) \
                if state['frames'] % 3 == 2 else state['page']
            state['frames'] += 1
            yield

    def appear(self, button, *args, **kwargs):
        return button in shows[state['page']]

    def appear_then_click(self, button, interval=0):
        if appear(self, button):
            click(button)
            return True
        return False

    main.device = SimpleNamespace(image=None)
    monkeypatch.setattr(sale.HomeSale, 'loop', loop)
    monkeypatch.setattr(sale.HomeSale, 'appear', appear)
    monkeypatch.setattr(sale.HomeSale, 'appear_then_click', appear_then_click)
    monkeypatch.setattr(sale.HomeSale, 'click_interval', lambda self, button, interval: click(button) or True)
    week = {'sale': 0, 'cart': 0, 'sold': 316980, 'moved': 316980}
    monkeypatch.setattr(sale, 'sale_week', lambda image, expected=None: week.get(state['page']))
    monkeypatch.setattr(sale.OCR_SALE_INCOME, 'ocr_single_line', lambda image: 316980)
    monkeypatch.setattr(sale.OCR_SALE_DIALOG, 'ocr_dialog', lambda image: '是否确认出售选中的货品?')
    offer = SimpleNamespace(name='灵角摆饰', count=1174, unit_price=270, proceeds=316980,
                            button=ClickButton((580, 280, 700, 320), name='HOME_SALE_ITEM'))
    assert main.sale_one(offer, 0) is True
    # 获得 is tapped once, and nothing after it
    assert clicks == ['HOME_SALE_ITEM', 'SALE_CONFIRM', 'POPUP_CONFIRM', 'GET_REWARD'] and state['page'] == 'sold'


def test_sale_without_the_reward_page(monkeypatch, clock):
    # the counter proves the sale, 获得 is waited for but not needed
    from tasks.home import sale
    main = sale.HomeSale.__new__(sale.HomeSale)
    main.device = SimpleNamespace(image=None)
    state = {'week': 0}

    def loop(self, skip_first=True, timeout=0):
        for _ in range(int(timeout / 0.3)):
            clock.tick(0.3)
            yield

    def confirm(self, button, interval=0):
        if button is not sale.SALE_CONFIRM:
            return False
        state['week'] = 5000
        return True

    monkeypatch.setattr(sale.HomeSale, 'loop', loop)
    monkeypatch.setattr(sale.HomeSale, 'is_in_sale', lambda self: True)
    monkeypatch.setattr(sale.HomeSale, 'handle_reward', lambda self: False)
    monkeypatch.setattr(sale.HomeSale, 'appear', lambda self, button, *a, **kw: False)
    monkeypatch.setattr(sale.HomeSale, 'appear_then_click', confirm)
    monkeypatch.setattr(sale.HomeSale, 'click_interval', lambda self, button, interval: True)
    monkeypatch.setattr(sale, 'sale_week', lambda image, expected=None: state['week'])
    monkeypatch.setattr(sale.OCR_SALE_INCOME, 'ocr_single_line', lambda image: 5000)
    offer = SimpleNamespace(name='古力炉', count=1, unit_price=5000, proceeds=5000, button=None)
    before = clock.perf_counter()
    assert main.sale_one(offer, 0) is True
    assert 2 <= clock.perf_counter() - before < 4


class TestCoins:
    @pytest.mark.parametrize('text, coins', [
        ('806482', 806482), ('1m', 1_000_000), ('1.2m', 1_100_000), ('1.1M', 1_000_000), ('12m', 11_000_000),
        ('49.6万', 495_000), ('112万', 1_110_000), ('1.0K', 1000), ('1,123,462', 1123462),
        ('', 0), ('m', 0), ('1x', 0), ('806 482', 806482)])
    def test_at_least(self, text, coins):
        assert OCR_ORDER_COIN.format_result(text) == coins

    def test_a_fall_nobody_paid_for(self):
        now = datetime(2026, 12, 22, 10, 28, tzinfo=timezone.utc)
        hour = timedelta(hours=1)
        assert not coin_plausible(806482, now - hour, 1, now)
        assert not coin_plausible(806482, now - hour, 0, now)
        assert coin_plausible(1123462, now - hour, 1_000_000, now)
        assert coin_plausible(806482, now - hour, 306482, now)
        assert coin_plausible(806482, now - hour, 5_000_000, now)
        # a small balance may be spent, an old one too: the record is not stuck on it
        assert coin_plausible(15000, now - hour, 20, now)
        assert coin_plausible(806482, now - 25 * hour, 1200, now)
        assert coin_plausible(0, None, 22890, now)

    def test_the_board_keeps_the_last_read(self, monkeypatch):
        main = Home(Config('template', task='Home'), device=SimpleDevice())
        main.config.HomeCoin.set(806482)
        for text, noted in (('1', 806482), ('806000', 806000), ('1m', 1_000_000)):
            coins = OCR_ORDER_COIN.format_result(text)
            monkeypatch.setattr(OCR_ORDER_COIN, 'ocr_single_line', lambda image, c=coins: c)
            main.get_order_coin()
            assert main.config.HomeCoin.Value == noted


class SimpleDevice:
    image = None


def test_week_cap_misread(monkeypatch):
    from tasks.home import sale
    # live 12-23 16:14: the page stood still, the cap read 1000000 on six frames in a row and nothing was sold
    reads = {'text': (651074, 348926, 1000000)}
    monkeypatch.setattr(sale.OCR_SALE_WEEK, 'ocr_single_line', lambda image: reads['text'])
    assert sale.sale_week(None) is None
    assert sale.sale_week(None, expected=651074) == 651074
    # another count is not taken without its cap
    assert sale.sale_week(None, expected=609872) is None
    reads['text'] = (609872, 9390128, 10000000)
    assert sale.sale_week(None, expected=651074) == 609872


def test_order_of_the_list():
    # the visit of 12-25 16:17 with 金麦, 金沙南瓜 and 矿 marked up, one of each part of the list
    names = ('普通金麦腿扒千层', '普通金麦面粉', '浮音风铃', '轻羽冠', '公正之仪摆件', '彩窗装饰', '风铜锭', '青铜锭',
             '镜铁锭', '空铁锭', '风铜矿', '闪锡矿', '镜铁矿', '空铁矿', '普通金麦', '耀目的金麦')
    places = [sale_order()[sale_name(name)] for name in names]
    assert places == sorted(places)
    # the finished goods come before every material, 硬木 and 坚岩 of the same bench are none of them
    assert max(sale_order()[name] for name in sale_goods()) < sale_order()[sale_name('风铜锭')]
    assert not {sale_name(name) for name in ('硬木', '坚岩', '软木板', '硬木板')} & set(sale_goods())
    assert {sale_name(name) for name in ('苗鸡木雕', '森镜木鼓', '古力炉', '旋转小马音乐盒')} <= set(sale_goods())


class SalePage(GuardDevice):
    """The stock list, two cards a view, and what is sold of it. Its click record is the one of a real device"""

    def __init__(self, monkeypatch, cards, sorted_=False, cut=False):
        import tasks.home.sale as sale
        super().__init__()
        # The price of the lower card is below the edge
        self.cut = cut
        self.cards = [(HomeSellPrice.find(name), up) for name, up in cards]
        self.top, self.used, self.sold, self.seen = 0, 0, [], []
        self.sorted = sorted_
        self.main = main = sale.HomeSale.__new__(sale.HomeSale)
        main.device = self
        main.sale_seen = lambda stock: self.seen.extend(o.name for o in stock)
        monkeypatch.setattr(sale, 'known_player_level', lambda config, default=999: 0)
        for name, value in (('sale_open', True), ('is_in_sale', True), ('wait_until_stable', None),
                            ('ui_page_appear', True)):
            monkeypatch.setattr(sale.HomeSale, name, lambda self, *a, value=value, **kw: value)
        monkeypatch.setattr(sale.HomeSale, 'sale_used', lambda _, **kw: self.used)
        monkeypatch.setattr(sale.HomeSale, 'sale_sort_by_boost', lambda _: self.sort())
        monkeypatch.setattr(sale.HomeSale, 'sale_one', lambda _, offer, used: self.sell(offer))
        monkeypatch.setattr(sale.HomeSale, 'appear', lambda _, button, *a, **kw: button is sale.SALE_MAX_MODE or (
            button is sale.SALE_SORT_OFF and not self.sorted))
        monkeypatch.setattr(sale.HomeSale, 'loop', lambda _, **kw: iter([None]))
        monkeypatch.setattr(sale.OCR_SALE_INCOME, 'ocr_single_line', lambda image: 0)
        monkeypatch.setattr(sale.OCR_SALE_STOCK, 'detect_and_ocr', self.rows)

    def on_drag(self, p1, p2):
        self.top += 1

    def sort(self):
        self.sorted = True
        self.cards.sort(key=lambda card: not card[1])
        return True

    def sell(self, offer):
        self.sold.append((offer.name, offer.unit_price))
        self.cards = [card for card in self.cards if card[0].cn != offer.name]
        self.used += offer.proceeds
        return True

    def rows(self, image):
        out = []
        for y, (price, up) in zip((180, 280), self.cards[self.top:]):
            out.append(SimpleNamespace(box=(440, y, 600, y + 20), ocr_text=f'{price.cn}数量700'))
            text = str(sale_boosted_price(price.price) if up else price.price)
            if y == 180 or not self.cut:
                out.append(SimpleNamespace(box=(440, y + 30, 500, y + 48), ocr_text=text))
        return out


def goods_of(**names):
    return {sale_name(name): (HomeSellPrice.find(name), base_ok) for name, base_ok in names.items()}


class TestWalk:
    # as the game lists them: dish, flour, 32, 32, 33, then the raw goods
    LIST = [('普通暖洋洋炖菜', False), ('普通金麦面粉', True), ('森镜木鼓', False), ('轻羽冠', True), ('古力炉', False),
            ('风铜锭', True), ('风铜矿', True), ('普通金麦', True), ('普通红茄', False)]

    def test_goods_of_the_loop(self, monkeypatch):
        page = SalePage(monkeypatch, self.LIST)
        goods = goods_of(普通暖洋洋炖菜=False, 森镜木鼓=True, 轻羽冠=False, 古力炉=False)
        total = page.main.sell_guide_goods(guide=False, goods=goods)
        # the base price only where it may, the dish waits for its day
        assert page.sold == [('森镜木鼓', 200), ('轻羽冠', 281)] and total == 700 * 481
        assert not page.sorted and page.main.sale_list_read
        # what is left in the list was counted, and nothing after the last good was looked at
        assert {'普通暖洋洋炖菜', '古力炉'} <= set(page.seen) and page.top == 1

    @pytest.mark.parametrize('sorted_, drags', [(False, 4), (True, 1)])
    def test_good_that_is_not_there(self, monkeypatch, sorted_, drags):
        # 灵角摆饰 is not in stock: the list ends behind its place, not after all of its views
        page = SalePage(monkeypatch, self.LIST, sorted_=sorted_)
        if sorted_:
            page.sort()
        assert page.main.sell_guide_goods(guide=False, goods=goods_of(灵角摆饰=not sorted_)) == 0
        assert page.main.sale_list_read and page.top == drags

    @pytest.mark.parametrize('sorted_', [False, True])
    def test_marked_up_only(self, monkeypatch, sorted_):
        # 12-27 07:24: both marked-up stacks were sold, then 13 more views to the last handicraft at its base price
        goods = goods_of(普通暖洋洋炖菜=False, 森镜木鼓=False, 轻羽冠=False, 古力炉=False, 灵角摆饰=False)
        tops = []
        for whole in (False, True):
            page = SalePage(monkeypatch, [(name, up and name in ('普通金麦面粉', '轻羽冠')) for name, up in self.LIST],
                            sorted_=sorted_)
            if sorted_:
                page.sort()
            page.main.sell_guide_goods(guide=False, goods=goods, whole=whole)
            assert page.sold == [('轻羽冠', 281)] and page.main.sale_list_read
            tops.append(page.top)
            # All of them are counted when that is wanted
            assert ({'普通暖洋洋炖菜', '森镜木鼓', '古力炉'} <= set(page.seen)) is whole
        assert tops[0] < tops[1]

    def test_base_price_behind_the_marked_up(self, monkeypatch):
        # the game was left with the sort on: the good that goes at any price is behind every marked-up one
        page = SalePage(monkeypatch, self.LIST, sorted_=True)
        page.sort()
        page.main.sell_guide_goods(guide=False, goods=goods_of(森镜木鼓=True))
        assert page.sold == [('森镜木鼓', 200)]

    def test_guide_mode(self, monkeypatch):
        # sorted, marked up only, and no longer read to the last view once the handicrafts are passed
        page = SalePage(monkeypatch, self.LIST)
        page.main.sell_guide_goods()
        assert page.sorted and page.sold == [('轻羽冠', 281)]
        assert page.main.sale_list_read and page.top == 0

    def test_the_end_of_a_visit(self, monkeypatch):
        page = SalePage(monkeypatch, self.LIST)
        goods = goods_of(古力炉=True)
        # the week is full: nothing left to look for. An unread count is no end
        for used, read in ((None, False), (10_000_000, True)):
            page.used = used
            assert page.main.sell_guide_goods(guide=False, goods=goods) == 0
            assert page.main.sale_list_read is read
        # the page did not open
        monkeypatch.setattr('tasks.home.sale.HomeSale.sale_open', lambda self: False)
        assert page.main.sell_guide_goods(guide=False, surplus=True) == 0
        assert not page.main.sale_list_read

    def test_views_run_out(self, monkeypatch):
        # 15 drags of one name in a row: the click guard raises at the 12th if they stay in the record
        page = SalePage(monkeypatch, [('普通暖洋洋炖菜', False)] * 99)
        assert page.main.sell_guide_goods(guide=False, goods=goods_of(古力炉=True)) == 0
        assert page.main.sale_list_read and page.top == 15

    def test_card_at_the_edge(self, monkeypatch):
        # 森镜木鼓 is in the lower row without its price, beside it 古力炉 of a later place: the next view reads it
        page = SalePage(monkeypatch, self.LIST, cut=True)
        view = page.rows

        def beside(image):
            out = view(image)
            if page.top == 1:
                out.append(SimpleNamespace(box=(660, 280, 720, 300), ocr_text='古力炉数量7'))
            return out

        monkeypatch.setattr('tasks.home.sale.OCR_SALE_STOCK.detect_and_ocr', beside)
        page.main.sell_guide_goods(guide=False, goods=goods_of(森镜木鼓=True))
        assert page.sold == [('森镜木鼓', 200)] and page.top == 2
