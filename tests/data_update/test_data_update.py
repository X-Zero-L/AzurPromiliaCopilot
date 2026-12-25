from types import SimpleNamespace

from alasio.testing.screenshot import image

from tasks.base.page import page_bag, page_shop
from tasks.data_update import data_update as module
from tasks.data_update.data_update import OCR_SHOP_CRYSTAL, DataUpdate, has_shop_crystal_icon
from tasks.planner.stock import OCR_BAG_UNI, parse_uni


class TestDataUpdate:
    @image('item/bag.webp')
    def test_bag(self, main: DataUpdate):
        assert main.ui_get_current_page() == page_bag
        assert OCR_BAG_UNI.ocr_single_line(main.device.image) == 437242
        # Left pill on page_bag is the 9-element particle total, not 秘虹晶
        assert not has_shop_crystal_icon(main.device.image)
        cards = main.bag_cards_get(wait_stable=False)
        assert cards[1000002] == 73 and cards[1000003] == 4 and cards[1000091] == 1

    @image('planner/bag_sub_1.webp')
    def test_bag_uni_abbreviated_1m(self, main: DataUpdate):
        assert OCR_BAG_UNI.ocr_single_line(main.device.image) == 1_000_000

    @image('freebies/shop_featured.webp')
    def test_shop_featured_crystal(self, main: DataUpdate):
        assert main.ui_get_current_page() == page_shop
        assert has_shop_crystal_icon(main.device.image)
        assert OCR_SHOP_CRYSTAL.ocr_single_line(main.device.image) == 3525

    @image('shop/mall_featured_daily.webp')
    def test_shop_daily_crystal(self, main: DataUpdate):
        assert has_shop_crystal_icon(main.device.image)
        assert OCR_SHOP_CRYSTAL.ocr_single_line(main.device.image) == 3485

    @image('shop/mall_track_return.webp')
    def test_shop_track_crystal(self, main: DataUpdate):
        assert has_shop_crystal_icon(main.device.image)
        assert OCR_SHOP_CRYSTAL.ocr_single_line(main.device.image) == 3485

    @image('shop/mall_crisis.webp')
    def test_shop_crisis_does_not_match_crystal_icon(self, main: DataUpdate):
        # 资源交换 shows 钥晶片 in the same top-right slot; must not be read as 秘虹晶
        assert not has_shop_crystal_icon(main.device.image)

    def test_parse_uni_abbreviations(self):
        assert parse_uni('437242') == 437242
        assert parse_uni('1m') == 1_000_000
        assert parse_uni('1.5m') == 1_500_000
        assert parse_uni('500k') == 500_000
        assert parse_uni('12.5万') == 125_000
        # Must not treat letters separated from digits (e.g. '2eme') as '2m'
        assert parse_uni('2eme') != 2_000_000

    @image('crisis/catalog.webp')
    def test_crisis_keys(self, main: DataUpdate):
        # 晶钥石 8/10, 异辉晶钥石 2/5
        assert main.ticket_read(411) == 8
        assert main.ticket_read(412) == 2

    @image('base/menu.webp')
    def test_menu_is_not_bag(self, main: DataUpdate):
        assert not main.ui_page_appear(page_bag)

    def test_bag_uni_keeps_dashboard_when_unreadable(self, monkeypatch):
        written = []

        def read(uni):
            monkeypatch.setattr(module, 'OCR_BAG_UNI', SimpleNamespace(ocr_single_line=lambda image: uni))
            main = object.__new__(DataUpdate)
            main.loop = lambda **_: range(3)
            main.device = SimpleNamespace(image=None)
            main.config = SimpleNamespace(Uni=SimpleNamespace(set=lambda v: written.append(('uni', v))))
            return main.bag_uni_get()

        assert read(0) == 0
        assert written == []
        assert read(500) == 500
        assert written == [('uni', 500)]

    def test_shop_crystal_write_and_guards(self, monkeypatch):
        written = []

        def read(crystal, icon=True):
            monkeypatch.setattr(module, 'has_shop_crystal_icon', lambda image: icon)
            monkeypatch.setattr(module, 'OCR_SHOP_CRYSTAL', SimpleNamespace(ocr_single_line=lambda image: crystal))
            main = object.__new__(DataUpdate)
            main.loop = lambda **_: range(2)
            main.device = SimpleNamespace(image=None)
            main.appear = lambda asset: False
            main.config = SimpleNamespace(Crystal=SimpleNamespace(set=lambda v: written.append(('crystal', v))))
            return main.shop_crystal_get()

        # Missing icon (e.g. 资源交换 tab) or unreadable OCR keeps the last dashboard value
        assert read(692, icon=False) == -1
        assert read(-1, icon=True) == -1
        assert written == []
        # Spent to the last one is a number like any other
        assert read(0, icon=True) == 0
        assert read(5815, icon=True) == 5815
        assert written == [('crystal', 0), ('crystal', 5815)]

    def test_shop_crystal_switches_from_wrong_tab(self, monkeypatch):
        written = []
        switched = []
        state = {'on_featured': False}

        class FakeTab:
            def click(self, target, main):
                switched.append(('click', target))
                state['on_featured'] = True
                return True

            def handle_swipe(self, target, main):
                switched.append(('swipe', target))
                return False

        class ImmediateTimer:
            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                return self

            def reached(self):
                return True

            def reset(self):
                return self

        monkeypatch.setattr(module, 'SHOP_TAB', FakeTab())
        monkeypatch.setattr(module, 'Timer', ImmediateTimer)
        monkeypatch.setattr(module, 'has_shop_crystal_icon', lambda image: state['on_featured'])
        monkeypatch.setattr(module, 'OCR_SHOP_CRYSTAL', SimpleNamespace(ocr_single_line=lambda image: 5815))

        main = object.__new__(DataUpdate)
        main.loop = lambda **_: range(3)
        main.device = SimpleNamespace(image=None)
        main.appear = lambda asset: True
        main.config = SimpleNamespace(Crystal=SimpleNamespace(set=lambda v: written.append(('crystal', v))))

        assert main.shop_crystal_get() == 5815
        assert switched == [('click', '新星优荐')]
        assert written == [('crystal', 5815)]
