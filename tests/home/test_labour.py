from alasio.testing.screenshot import image

from tasks.home.home import Home
from tasks.home.keywords import HomeBuilding
from tasks.home.labour import labour_demand, labour_next

ACCOUNT = ['工作台', '星辉矿场', '林果园', '共鸣石台', '烹饪锅', '风铜矿场', '熔炉', '元素石炉', '元素祭坛', '炼金台',
           '孵化桩', '投食点', '制革台', '纺车', '耕作小屋']


def buildings(names):
    return [next(b for b in HomeBuilding.instances.values() if b.cn == n) for n in names]


class TestPlan:
    def test_demand(self):
        demand = labour_demand(buildings(ACCOUNT))
        # 燃火 熔炉 烹饪锅, 手工 制革台 纺车 (工作台 excluded as zero-requirement station), 伐木 林果园,
        # 元素 石炉 炼金 共鸣 祭坛, the farm 2 耕作 + 1 浇水, 采矿 two mines, 照料 孵化桩 投食点
        assert demand == {1: 2, 2: 2, 3: 1, 4: 4, 5: 2, 6: 1, 7: 2, 9: 2}
        # the farm is not in the building list, it is there anyway
        assert labour_demand(buildings([n for n in ACCOUNT if n != '耕作小屋'])) == demand

    def test_demand_multi_copy_and_skip_zero_req_stations(self):
        # 3x 孵化桩 + 投食点 -> 4 照料; 2x 熔炉 + 2x 烹饪锅 -> 4 燃火; 2x 纺车 + 制革台 -> 3 手工;
        # duplicate 工作台 and 磨坊 add 0 mandatory 手工 places
        multi = buildings([
            '工作台', '工作台', '磨坊', '孵化桩', '孵化桩', '孵化桩', '投食点',
            '熔炉', '熔炉', '烹饪锅', '烹饪锅', '纺车', '纺车', '制革台',
        ])
        demand = labour_demand(multi)
        assert demand[9] == 4
        assert demand[1] == 4
        assert demand[2] == 3
        assert demand[5] == 2 and demand[6] == 1

    def test_next(self):
        demand = {1: 2, 2: 3, 3: 1, 4: 4, 5: 2, 6: 1, 7: 2, 9: 2}
        # the NUM column of the capture: 元素 3 for 4 places is the only type short
        counts = {1: 2, 2: 6, 3: 4, 4: 3, 5: 9, 6: 2, 7: 6, 9: 4, 11: 0}
        assert labour_next(demand, counts) == 4
        # every type covered: fewest spare kibo for its places, then essential priority (燃火 before 元素)
        assert labour_next(demand, {**counts, 4: 4}) == 1
        assert labour_next(demand, {**counts, 4: 5}) == 1
        assert labour_next({}, counts) is None


class TestPage:
    @image('home/labour_element.webp')
    def test_element(self, main: Home):
        assert main.labour_pool() == (22, 29)
        tiles = main.labour_tiles()
        assert len(tiles) == 13
        # the best three of 元素 are in the pool already (冰灵偶 27 added by hand), the first free one is next
        assert [(r, c) for r, c, pooled, busy in tiles if pooled] == [(0, 0), (0, 2), (0, 3)]
        assert [(r, c) for r, c, pooled, busy in tiles if not pooled and not busy][0] == (0, 1)

    @image('home/labour_wood.webp')
    def test_tags(self, main: Home):
        tiles = main.labour_tiles()
        busy = [(r, c) for r, c, pooled, b in tiles if b]
        assert (0, 2) in busy, 'a kibo of a battle squad'

    @image('home/labour_page.webp')
    def test_page(self, main: Home):
        from tasks.base.page import page_home_labour
        assert main.ui_get_current_page() == page_home_labour
        assert main.labour_pool() == (22, 29)
        assert main.labour_counts() == {1: 2, 2: 6, 3: 4, 4: 3, 5: 9, 6: 2, 7: 6, 9: 4, 11: 0}
        # 奇波小屋1号 unfiltered: a kibo of a riding squad and three on the ranch
        assert [busy for r, c, pooled, busy in main.labour_tiles()] == [True, True, True, True]

    @image('home/labour_filter_popup.webp')
    def test_filter_popup(self, main: Home):
        from assets.home.labour.asset import LABOUR_FILTER_CHECK
        from tasks.home.labour import OCR_FILTER_COUNT
        assert main.appear(LABOUR_FILTER_CHECK)
        assert OCR_FILTER_COUNT.ocr_single_line(main.device.image)[0::2] == (0, 9)

    @image('home/labour_filter_popup.webp')
    def test_filter_left_open(self, main: Home):
        # an interrupted run left the popup open: it is closed with its own X before anything else
        assert main.ui_additional()
        assert [str(c) for c in main.device.clicks] == ['LABOUR_FILTER_CLOSE']


class TestSwap:
    def test_swap(self):
        from tasks.home.labour import labour_swap
        # best first: a free kibo above the last pooled one swaps with it
        tiles = [(0, 0, True, False), (0, 1, False, False), (0, 2, True, False), (0, 3, False, False)]
        assert labour_swap(tiles) == ((0, 2), (0, 1))
        # busy kibo (ranch, squads) never come in
        tiles = [(0, 0, True, False), (0, 1, False, True), (0, 2, True, False)]
        assert labour_swap(tiles) is None
        # the pooled ones are the best already
        assert labour_swap([(0, 0, True, False), (0, 1, True, False), (0, 2, False, False)]) is None
        assert labour_swap([(0, 0, False, False)]) is None

    @image('home/labour_element.webp')
    def test_swap_element(self, main: Home):
        from tasks.home.labour import labour_swap
        # 元素: tiles 1 (29) and 3 ... the free 29 at (0, 1) ranks above the pooled (0, 2) and (0, 3)
        assert labour_swap(main.labour_tiles()) == ((0, 3), (0, 1))


class TestLabourDay:
    def test_day(self):
        from datetime import datetime
        from tasks.home.labour import labour_day
        # the game day starts at 04:00
        assert labour_day(datetime(2026, 12, 3, 3, 59)) == '2026-12-02'
        assert labour_day(datetime(2026, 12, 3, 4, 0)) == '2026-12-03'


class TestDialog:
    def test_unknown_is_cancelled(self):
        from tasks.home.labour import labour_dialog_safe
        # nothing is confirmed until a dialog is captured and understood
        assert not labour_dialog_safe('该奇波正在骑乘小队中，是否移出？')
        assert not labour_dialog_safe('')

    @image('home/labour_crowns.webp')
    def test_crowns_are_variants(self, main: Home):
        # a crown marks a 星彩 / 闪光 kibo (星彩浮云), not a squad: such kibo work like the others; a kibo of a squad
        # is refused by its confirm dialog, which is always cancelled
        tiles = {(r, c): (pooled, busy) for r, c, pooled, busy in main.labour_tiles()}
        assert tiles[(0, 0)] == (True, False)

    @image('home/labour_dialog_riding.webp')
    def test_squad_dialog(self, main: Home):
        # a kibo of the riding squad tapped for the labour: 当前奇波在坐骑编队中，是否确认切换 is never confirmed
        from assets.base.popup.asset import POPUP_CONFIRM
        from tasks.home.labour import OCR_LABOUR_DIALOG, SQUAD_DIALOG_WORDS, labour_dialog_safe
        assert main.appear(POPUP_CONFIRM)
        text = OCR_LABOUR_DIALOG.ocr_single_line(main.device.image)
        assert '编队' in text and any(w in text for w in SQUAD_DIALOG_WORDS)
        assert not labour_dialog_safe(text)


class TestFilterJP:
    @image('home/jp_labour_filter.webp')
    def test_filter_popup(self, main: Home):
        from assets.home.labour.asset import LABOUR_FILTER_CHECK, LABOUR_FILTER_CONFIRM
        from module.base.lang import set_game_lang
        set_game_lang('jp')
        try:
            assert main.appear(LABOUR_FILTER_CHECK) is True
            assert main.appear(LABOUR_FILTER_CONFIRM) is True
        finally:
            set_game_lang('cn')

    @image('home/jp_labour_filtered.webp')
    def test_filtered_grid(self, main: Home):
        from assets.home.labour.asset import LABOUR_FILTERED
        from module.base.lang import set_game_lang
        set_game_lang('jp')
        try:
            assert main.appear(LABOUR_FILTERED) is True
        finally:
            set_game_lang('cn')
