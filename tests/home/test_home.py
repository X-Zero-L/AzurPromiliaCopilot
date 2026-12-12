from alasio.testing.screenshot import image

from assets.home.cook.asset import COOK_START
from assets.home.farm.asset import FARM_COLLECT, SEED_DEPOSIT, SEED_SLOT_EMPTY
from assets.home.hub.asset import HOME_COLLECT, HOME_COLLECT_RANCH
from tasks.base.page import (
    page_home, page_home_building, page_home_cook, page_home_farm, page_home_food, page_home_order, page_home_seed,
    page_main, page_menu)
from tasks.home.panel import OCR_PANEL_STOCK
from tasks.home.feed import OCR_FOOD_SATIETY
from tasks.home.home import Home
from tasks.home.keywords import HomeSeed
from tasks.home.order import OCR_ORDER_COIN, OCR_ORDER_COUNT


WHEAT = HomeSeed.find('普通金麦种子')


def ocr(main, o):
    return o.ocr_single_line(main.device.image)


class TestPage:
    @image('base/menu.webp')
    def test_menu_entry(self, main: Home):
        from assets.home.hub.asset import MENU_GOTO_HOME
        assert main.appear(MENU_GOTO_HOME)
        assert main.ui_get_current_page() == page_menu

    @image('home/hub.webp')
    def test_hub(self, main: Home):
        assert main.ui_get_current_page() == page_home
        assert main.appear(HOME_COLLECT)
        assert main.appear(HOME_COLLECT_RANCH)
        assert main.get_hub_satiety() == (25, 12100)
        assert main.get_hub_chips() == {'workers': 3, 'plots': 12, 'pasture': 3}

    @image('home/hub_low_food.webp')
    def test_hub_low_food(self, main: Home):
        assert main.ui_get_current_page() == page_home

    @image('home/order_top.webp')
    def test_order(self, main: Home):
        assert main.ui_get_current_page() == page_home_order

    @image('home/food.webp')
    def test_food(self, main: Home):
        assert main.ui_get_current_page() == page_home_food

    @image('home/farm_ready.webp')
    def test_farm(self, main: Home):
        assert main.ui_get_current_page() == page_home_farm

    @image('home/seed_empty.webp')
    def test_seed(self, main: Home):
        assert main.ui_get_current_page() == page_home_seed

    @image('home/building.webp')
    def test_building(self, main: Home):
        assert main.ui_get_current_page() == page_home_building

    @image('home/cook_finished.webp')
    def test_cook(self, main: Home):
        assert main.ui_get_current_page() == page_home_cook

    @image('home/harvest.webp')
    def test_harvest_is_not_a_page(self, main: Home):
        for page in (page_main, page_menu, page_home):
            assert not main.ui_page_appear(page)
        assert main.handle_home_popup()

    @image('home/upgrade.webp')
    def test_upgrade(self, main: Home):
        assert not main.ui_page_appear(page_home)
        assert main.handle_home_popup()


class TestOrder:
    @image('home/order_top.webp')
    def test_top(self, main: Home):
        assert ocr(main, OCR_ORDER_COIN) == 22890
        assert ocr(main, OCR_ORDER_COUNT) == (8, 7, 15)
        buttons = main.iter_order_submit()
        assert len(buttons) == 1
        x, y = buttons[0].button.center()
        assert abs(x - 936) < 10 and abs(y - 392) < 10

    @image('home/order_bottom.webp')
    def test_bottom(self, main: Home):
        buttons = main.iter_order_submit()
        assert len(buttons) == 1
        x, y = buttons[0].button.center()
        assert abs(x - 1138) < 10 and abs(y - 571) < 10


class TestFeed:
    @image('home/food.webp')
    def test_food(self, main: Home):
        assert ocr(main, OCR_FOOD_SATIETY) == (25, 12375, 12400)


class TestFarm:
    @image('home/farm_ready.webp')
    def test_ready(self, main: Home):
        assert main.appear(FARM_COLLECT)

    @image('home/farm_empty.webp')
    def test_empty(self, main: Home):
        assert not main.appear(FARM_COLLECT)

    @image('home/seed_empty.webp')
    def test_seed_empty(self, main: Home):
        assert main.appear(SEED_SLOT_EMPTY)
        assert main.get_seed_stock(main.find_seed(WHEAT)) == 448
        assert not main.appear(SEED_DEPOSIT)

    @image('home/seed_queued.webp')
    def test_seed_queued(self, main: Home):
        assert not main.appear(SEED_SLOT_EMPTY)
        assert main.get_seed_stock(main.find_seed(WHEAT)) == 432

    @image('home/seed_quantity.webp')
    def test_seed_quantity(self, main: Home):
        assert main.ui_get_current_page() == page_home_seed
        assert main.appear(SEED_DEPOSIT)
        assert main.get_seed_card() == WHEAT


class TestCook:
    @image('home/cook_finished.webp')
    def test_finished(self, main: Home):
        rows = main.panel_finished_rows()
        assert len(rows) == 1
        x, y = rows[0].button.center()
        assert abs(x - 316) < 8 and abs(y - 386) < 8
        assert main.panel_idle_rows() == 3
        assert main.appear(COOK_START)
        assert ocr(main, OCR_PANEL_STOCK) == 0
        # the quantity row of a dish, 12 px above the one of goods
        assert main.panel_quantity_row() == 549
        assert ocr(main, main.panel_quantity_ocr(549)) == 1
        assert main.panel_materials([4]) == [(5, 4)]

    @image('home/cook_idle.webp')
    def test_idle(self, main: Home):
        assert main.panel_finished_rows() == []
        assert main.panel_idle_rows() == 4
        # read as "974" on the plain area
        assert main.panel_materials([4]) == [(9, 4)]

    @image('home/cook_idle_2.webp')
    def test_idle_2(self, main: Home):
        assert ocr(main, OCR_PANEL_STOCK) == 2
        # read as "7674" on the plain area
        assert main.panel_materials([4]) == [(76, 4)]


class TestLive:
    @image('home/hub_wide_satiety.webp')
    def test_hub_wide_satiety(self, main: Home):
        # 2000/18700 is wider than the counter used to be, the old box read "2000/1870"
        assert main.ui_get_current_page() == page_home
        assert main.get_hub_satiety() == (2000, 18700)
        assert main.get_hub_chips() == {'workers': 8, 'plots': 32, 'pasture': 9}

    @image('home/hub_no_basket.webp')
    def test_hub_no_basket(self, main: Home):
        # the baskets are gone when there is nothing to collect
        assert main.ui_get_current_page() == page_home
        assert not main.appear(HOME_COLLECT)
        assert not main.appear(HOME_COLLECT_RANCH)
        assert main.get_hub_satiety() == (50, 17700)

    @image('home/cook_tab_all.webp')
    def test_recipe_grid(self, main: Home):
        from tasks.home.keywords import HomeCooking
        biscuit = HomeCooking.find('小份波波饼')
        assert not main.panel_selected(biscuit.cn)
        assert main.panel_selected(HomeCooking.find('玉米煎饼').cn)
        # 全部, the second of the five tabs
        from tasks.home.cook import COOK_TAB_ALL, COOK_TABS
        from tasks.home.panel import PanelTabs
        assert PanelTabs(COOK_TABS).get(main) == COOK_TAB_ALL
        cell = main.panel_recipe_cell(biscuit.cn)
        x, y = cell.button.center()
        assert abs(x - 429) < 20 and abs(y - 475) < 25
        # a caption merged with its neighbour by the detector
        cell = main.panel_recipe_cell('红萝排骨汤')
        x, _ = cell.button.center()
        assert abs(x - 745) < 25

    @image('home/food_fed.webp')
    def test_food_fed(self, main: Home):
        assert ocr(main, OCR_FOOD_SATIETY)[::2] == (500, 17700)

    @image('home/order_none.webp')
    def test_order_none(self, main: Home):
        assert main.ui_get_current_page() == page_home_order
        assert main.iter_order_submit() == []
        assert ocr(main, OCR_ORDER_COIN) == 81090
        assert ocr(main, OCR_ORDER_COUNT)[::2] == (7, 15)


class TestHubJP:
    @image('home/jp_hub.webp')
    def test_chips(self, main: Home):
        from module.base.lang import set_game_lang
        set_game_lang('jp')
        try:
            assert main.get_hub_chips()['workers'] == 13
        finally:
            set_game_lang('cn')
