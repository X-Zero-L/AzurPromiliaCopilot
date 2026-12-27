"""
家园循环模式 at work (tasks/home/loop/run.py): the rows it fills, what it sells, and that it does nothing unless it is
on
"""
import time
from collections import Counter
from types import SimpleNamespace

import pytest

from tasks.home.base import home_guide_leads
from tasks.home.cook import GUIDE_BISCUIT, KITCHEN_ID, HomeCook
from tasks.home.farm import GUIDE_CROPS
from tasks.home.keywords import HomeCooking, HomeFood, HomeProduct, HomeSeed
from tasks.home.loop import notes, run
from tasks.home.loop.catalog import home_catalog, seed_crops
from tasks.home.loop.day import home_stock, sold_goods
from tasks.home.loop.economy import PLOT_USE, SaleRule
from tasks.home.loop.run import HomeLoopRun
from tasks.home.loop.state import HomeState
from tasks.home.mill import MILL_ID, HomeMill
from tasks.home.panel import DISH_QUALITIES, OCR_PANEL_NAME
from tasks.home.sale import SaleOffer, sale_name

HOUR = 3600
SMELTER, WORKSHOP = 2020, 2023
# 镜铁锭: 3 镜铁矿 and 木炭; 坚岩砖: 3 坚岩
INGOT, INGOT_KEY = HomeProduct.find(304003), 'common_item:353002'
ORE, CHARCOAL, ROCK = 303004, 350006, 301001
# 5 锋锐利喙 and an ingot are a 锋喙契印
BEAK = 302020
PLENTY = {ORE: 5000, CHARCOAL: 5000, ROCK: 5000, BEAK: 5000}
# 铁艺花园雕塑 and the order of 38
STATUE, STATUES = 'common_item:1200008', 1104061


class Hands:
    """The buildings of the list: rows, and what is started in them"""
    rows = 4
    # What produce_recipe() returns first: so many made at most, None if the start is not confirmed
    most = 10 ** 6

    def __init__(self):
        self.done = []
        self.free = {}
        self.device = SimpleNamespace(screenshot=lambda: None)
        self.produce_made = 0

    def produce_rest(self, reserves, reserve):
        return []

    def building_list_open(self):
        self.done.append('list')

    def building_layout(self):
        slots = {SMELTER: [5], WORKSHOP: [2]}
        return SimpleNamespace(slots_of=lambda building: slots.get(building, []))

    def building_goto(self, building):
        return building.id

    def produce_open_tile(self, building, tile):
        self.done.append(building.id)
        self.open = building.id

    def panel_idle_rows(self):
        return self.free.get(self.open, self.rows)

    def panel_finish_times(self):
        return [600] * (self.rows - self.panel_idle_rows())

    def produce_recipe(self, building, recipe, want, reserve, reserves=None, guide=False, amount=None):
        assert want is None and guide
        self.done.append((recipe.id, amount))
        self.reserves = reserves
        if self.most is None:
            return None, None, []
        self.free[self.open] = self.panel_idle_rows() - 1
        return min(amount, self.most), None, [(5000, need) for _, _, need in recipe.materials]

    def ui_goto(self, page):
        self.done.append('back')

    def cook_stock_seen(self, recipe, quality, stock):
        pass

    def sale_seen(self, stock):
        pass

    def sale_one(self, offer, used):
        return True


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setattr(notes, 'HomeState', lambda config: HomeState('test', folder=str(tmp_path)))
    for module in (notes, run):
        monkeypatch.setattr(module, 'known_player_level', lambda config, default=0: 55)
    monkeypatch.setattr('tasks.home.building.BuildingLayoutRecord.for_config',
                        lambda config: SimpleNamespace(slots={5: SMELTER, 2: WORKSHOP}))
    monkeypatch.setattr(HomeLoopRun, 'loop_records', lambda self: None)
    # without a kitchen and a farm there is no food, and nothing is made
    monkeypatch.setattr(HomeLoopRun, 'loop_placed', lambda self: {SMELTER: 1, WORKSHOP: 1, 2027: 1})
    monkeypatch.setattr(HomeLoopRun, 'loop_plots', lambda self: 80)
    monkeypatch.setattr(HomeLoopRun, 'loop_foods', lambda self: None)

    def make(mode='run', guide=False, hands=Hands, recipe=None, **switches):
        values = {('Home', 'HomeLoop', 'Mode'): mode, ('Home', 'Home', 'CoinGuide'): guide,
                  ('HomeProduce', 'Scheduler', 'Enable'): True, ('HomeCook', 'HomeCook', 'Recipe'): recipe}
        values.update({('HomeProduce', 'HomeProduce', key): value for key, value in switches.items()})
        main = type('Task', (HomeLoopRun, hands), {})()
        main.config = SimpleNamespace(
            is_template_config=False, config_name='test', task='HomeProduce',
            HomeCook=SimpleNamespace(MaterialReserve=0), HomeMill=SimpleNamespace(CropReserve=100),
            HomeWheat=SimpleNamespace(set=lambda _: None),
            cross_get=lambda task, group, arg, default=None: values.get((task, group, arg), default))
        main.loop_begin()
        return main

    return make


def stock(main, counts):
    now = int(time.time())
    for ident, value in counts.items():
        main.loop_state.note_count(f'common_item:{ident}', value, now=now)
    for building in (SMELTER, WORKSHOP):
        main.loop_state.note_rows(building, [], 4, now=now)


class TestProduction:
    @pytest.mark.parametrize('mode', ['off', 'dry_run'])
    def test_not_on(self, make, mode):
        main = make(mode)
        if main.loop_state is not None:
            stock(main, PLENTY)
        assert main.produce_rest({}, 100) == []
        assert main.done == []

    def test_rows_are_filled(self, make):
        main = make()
        stock(main, PLENTY)
        finish = main.produce_rest({('common_item', ORE): 38}, 100)
        # the smelter only: the workshop waits for its ingots, the kitchen has a task of its own
        assert main.done[:2] == ['list', SMELTER] and main.done[-1] == 'back'
        batches = main.done[2:-1]
        assert {product for product, _ in batches} == {INGOT.id, 306002}
        assert 0 < len(batches) <= 4 and len(finish) == len(batches)
        assert all(HomeProduct.find(product).limit >= amount > 0 for product, amount in batches)
        assert main.produce_made == sum(amount for _, amount in batches)
        # what the orders still take, and what the player keeps of every good no building makes
        assert main.reserves[('common_item', ORE)] == 38
        assert main.reserves[('common_item', BEAK)] == 100

    def test_what_a_batch_takes(self, make, monkeypatch):
        lines = []
        monkeypatch.setattr(run.logger, 'attr', lambda name, text: lines.append(f'[{name}] {text}'))
        main = make()
        stock(main, PLENTY)
        main.produce_rest({('common_item', ORE): 38}, 100)
        lines = [line for line in lines if line.startswith('[LoopBatch]')]
        assert len(lines) == len(main.done) - 3
        assert any('镜铁矿 5000 - ' in line and 'keeps 38' in line for line in lines)

    @pytest.mark.parametrize('beaks, crafts', [(138, False), (5000, True)])
    def test_reserve_is_kept(self, make, beaks, crafts):
        main = make()
        stock(main, {353002: 5000, BEAK: beaks})
        main.produce_rest({('common_item', BEAK): 38}, 100)
        # 锋喙契印
        assert (800028 in [step[0] for step in main.done if isinstance(step, tuple)]) == crafts

    def test_unconfirmed_start_is_the_last(self, make):
        main = make()
        main.most = None
        stock(main, PLENTY)
        main.produce_rest({}, 100)
        assert len([step for step in main.done if isinstance(step, tuple)]) == 1
        assert main.produce_made == 0 and main.done[-1] == 'back'

    def test_fault_of_the_plan(self, make, monkeypatch):
        main = make()
        monkeypatch.setattr(notes, 'loop_day', lambda *args, **kwargs: {}['x'])
        assert main.produce_rest({}, 100) == [] and main.loop_sale_goods() == {}
        assert main.done == []


class TestSale:
    dishes = {star + dish for star in ('普通', '优质', '卓越', '完美', '臻品')
              for dish in ('暖洋洋炖菜', '金麦腿扒千层')}

    def names(self, main):
        return {price.cn: usual for price, usual in main.loop_sale_goods().values()}

    def test_handicrafts(self, make):
        main = make()
        stock(main, {1200008: 100, 1200028: 400, 353005: 900})
        sold = self.names(main)
        # materials stay. Nobody counted the gold dishes: marked up they go, and the walk counts them
        assert self.dishes <= set(sold) and not any(sold[name] for name in self.dishes)
        assert set(sold) - self.dishes == {'铁艺花园雕塑', '新芽塔香'}
        assert all(name == sale_name(name) for name in main.loop_sale_goods())
        # of an order on the board
        main.loop_state.note_board([(STATUES, [100], [38])])
        assert set(self.names(main)) - self.dishes == {'新芽塔香'}

    def test_surplus_once_a_day(self, make, monkeypatch):
        def sell(self, **kwargs):
            self.sale_list_read = self.whole
            return 0

        monkeypatch.setattr(Hands, 'sell_guide_goods', sell, raising=False)
        monkeypatch.setattr(Hands, 'whole', True, raising=False)
        assert make('off').loop_surplus_due()
        main = make()
        main.sell_guide_goods(guide=False, surplus=False, goods={})
        assert main.loop_surplus_due()
        # the page did not open, or the visit ended before the list did: the next one tries again
        main.whole = False
        main.sell_guide_goods(guide=False, surplus=True)
        assert main.loop_surplus_due()
        main.whole = True
        main.sell_guide_goods(guide=False, surplus=True)
        assert not main.loop_surplus_due()
        main.loop_state.save()
        assert not make().loop_surplus_due()
        monkeypatch.setattr(run, 'server_day', lambda: '2099-01-01')
        assert make().loop_surplus_due()

    def test_all_goods_are_counted_once_a_day(self, make, monkeypatch):
        asked = []

        def sell(self, whole=False, **kwargs):
            asked.append(whole)
            self.sale_list_read = self.read
            return 0

        monkeypatch.setattr(Hands, 'sell_guide_goods', sell, raising=False)
        monkeypatch.setattr(Hands, 'read', False, raising=False)
        main = make()
        # The first visit was cut short, the second read the list
        main.sell_guide_goods(guide=False, goods={'x': None})
        main.read = True
        main.sell_guide_goods(guide=False, goods={'x': None})
        main.sell_guide_goods(guide=False, goods={'x': None})
        assert asked == [True, True, False]
        main.loop_state.save()
        assert make().loop_state.sale_day == run.server_day()
        # Without the goods of the loop there is nothing to count for it
        make('off').sell_guide_goods(guide=True)
        assert asked[-1] is False

    def test_dishes(self, make):
        # the gold dishes of every star, with the guide mode or without; the food of the player stays
        main = make()
        stock(main, {9001401: 10, 9001405: 3, 9002601: 0, 9000401: 500})
        assert set(self.names(main)) == {name for name in self.dishes if name.endswith('炖菜')}
        # days without a 行情 for them: at the base price too
        main.loop_state.waits = {'common_item:9001401': int(time.time()) - 4 * 86400}
        assert all(self.names(main).values())
        # the log says why
        rule = main.loop_today().sales['common_item:9001401']
        assert rule.why.startswith('waited 4.0 of 2.7') and rule.usual == 13
        # sold: the next ones wait again
        offer = SaleOffer('普通暖洋洋炖菜', 10, 2240, None, ('common_item', 9001401))
        main.sale_one(offer, 0)
        assert main.loop_state.waits == {} and main.loop_income == 22400
        assert not any(self.names(main).values())

    @pytest.mark.parametrize('own', [{'recipe': 'HomeCooking_1010'}, {'foods': [9001402]}])
    def test_dishes_of_the_player(self, make, own, monkeypatch):
        # the dish picked by name and the food of the table are not sold and not made for the sale, counted or not
        monkeypatch.setattr(HomeLoopRun, 'loop_table_foods', lambda self: own.get('foods', []))
        main = make(recipe=own.get('recipe'))
        for count in (None, 400):
            if count:
                stock(main, {9001401: count, 9001403: count})
            assert set(self.names(main)) == {name for name in self.dishes if name.endswith('千层')}
            assert main.loop_today().sales == {}

    def test_what_the_pages_count(self, make):
        main = make()
        stew = HomeCooking.find(1010)
        main.cook_stock_seen(stew, 2, 30)
        main.cook_stock_seen(stew, 0, 99)
        main.sale_seen([SaleOffer('普通暖洋洋炖菜', 12, 2240, None, ('common_item', 9001401))])
        state = main.loop_state
        assert (state.count('common_item:9001402'), state.count('common_item:9001401')) == (30, 12)
        assert main.loop_today().sales['common_item:9001401'] == SaleRule(42, 0)
        # with the mode off nothing is noted
        main = make('off')
        main.cook_stock_seen(stew, 2, 30)
        main.sale_seen([])

    def test_the_next_week_is_measured(self, make, monkeypatch):
        # the end of a week with a stock above the limit: early only by what was really made
        reads = {'days': 2.}
        monkeypatch.setattr(notes, 'HomeDaily', lambda config: SimpleNamespace(
            measured=lambda now, begun, handed: ({'800008': 10 ** 5}, {}, reads['days']), eats=lambda now: 1.))
        monkeypatch.setattr('tasks.home.loop.day.week_start', lambda now: now - 160 * HOUR)
        main = make()
        stock(main, {1200008: 3000})
        assert self.names(main)['铁艺花园雕塑'] is False
        assert main.loop_today().week.made is None
        reads['days'] = 4.
        assert self.names(main)['铁艺花园雕塑'] is True
        day = main.loop_today()
        assert day.week.over > 0 and day.sales[STATUE].why.startswith('no room in the next week')

    def test_waiting_since(self, make):
        state = make().loop_state
        state.note_waiting({'a': 1, 'b': 1}, {'a': 1, 'b': 1}, now=100)
        # b is not for sale now, c is new, a goes on; one in doubt too
        state.note_waiting({'a': 1, 'c': 1}, {'a': 1, 'b': 0, 'c': 1}, now=200)
        assert state.waits == {'a': 100, 'c': 200}
        state.note_waiting({}, {'c': 0}, now=300)
        assert state.waits == {'a': 100}
        state.save()
        assert make().loop_state.waits == {'a': 100}

    def test_the_days_away_are_not_waited(self, make):
        state, day = make().loop_state, 86400
        state.note_visit(10 * day)
        state.waits = {'a': 8 * day, 'b': 10 * day}
        # a visit a day: every one is a chance
        state.note_back(11 * day)
        assert state.waits == {'a': 8 * day, 'b': 10 * day}
        # ten days without one: they had two days and none, and today
        state.note_back(20 * day)
        assert state.waits == {'a': 17 * day, 'b': 19 * day}
        # the visit broke off before it was noted
        state.note_back(20 * day)
        assert max(state.waits.values()) == 20 * day
        # nothing was ever noted
        empty = make().loop_state
        empty.note_back(20 * day)
        assert empty.waits == {}


class Stove(HomeCook, HomeMill):
    """The panels of the kitchen and the mill: what the bag has of each star, and what is started"""
    sure = True
    # Dishes the list does not have
    unknown = ()

    def __init__(self):
        self.bag, self.idle, self.high = Counter(), 4, False
        self.started, self.cards = [], 0
        self.device = SimpleNamespace(image=self, screenshot=lambda: None)

    def panel_select(self, name, **kwargs):
        self.dish = next(dish for dish in HomeCooking.all() if dish.cn == name)
        self.looked = [*getattr(self, 'looked', ()), name]
        return name not in self.unknown

    cook_select = panel_select

    def panel_is_locked(self):
        return False

    def panel_idle_rows(self):
        return self.idle

    def panel_finish_times(self):
        return [60] * (4 - self.idle)

    def panel_quality_preference(self, high):
        self.high = high
        return True

    def ingredients(self):
        """The best star there is of each, or the lowest"""
        return [([item for item in m.items if self.bag[item]] or m.items[:1])[-1 if self.high else 0]
                for m in self.dish.materials]

    def quality(self):
        # the average as the game counts it (calculateFoodGrade), the rest is the chance of one more
        stars = [(m.items.index(item) + 1, m.amount) for m, item in zip(self.dish.materials, self.ingredients())
                 if len(m.items) > 1]
        return sum(star * amount for star, amount in stars) // sum(amount for _, amount in stars) if stars else 0

    def name(self):
        star = self.quality()
        return (DISH_QUALITIES[star - 1] if star else '') + self.dish.cn

    def panel_card(self, needs, quantity=True):
        self.cards += 1
        return 0, [(self.bag[item], need) for item, need in zip(self.ingredients(), needs)]

    def panel_material_stars(self, count):
        return [m.items.index(item) + 1 if len(m.items) > 1 else 0
                for m, item in zip(self.dish.materials, self.ingredients())]

    def panel_set_quantity(self, quantity):
        self.amount = quantity
        return True

    def panel_start(self, retry=True):
        assert not retry
        self.started.append((self.dish.cn, self.quality(), self.amount))
        if not self.sure:
            return False
        for item, material in zip(self.ingredients(), self.dish.materials):
            self.bag[item] -= material.amount * self.amount
        self.idle -= 1
        return True


class TestKitchen:
    STEW = HomeCooking.find(1010)
    # 普通玉米粉, 普通红茄酱, 普通狼椒粉, 普通糖心包菜 of the first star
    PLAIN = {m.items[0]: 400 for m in STEW.materials}
    BEST = {m.items[4]: 40 for m in STEW.materials}

    @pytest.fixture
    def cook(self, make, monkeypatch):
        monkeypatch.setattr(OCR_PANEL_NAME, 'ocr_single_line', Stove.name)

        def cook(bag, dish=self.STEW, amount=50, feed=(), kept=None, stock=None, idle=4, rate=1000):
            main = make(hands=Stove)
            main.bag.update(bag)
            main.loop_station, main.mill_started, main.idle = KITCHEN_ID, [], idle
            main.loop_reserves = kept or {}
            product = dish.variants[0][1]
            main.loop_doing = SimpleNamespace(plan=SimpleNamespace(feed=feed, rate={str(product): rate}), orders=[],
                                              stock=stock or {}, blind=[], hours=6)
            recipe = SimpleNamespace(product=product, output=f'common_item:{dish.variants[0][2]}', limit=500, amount=1,
                                     key=str(product))
            main.sum = main.loop_rows([(recipe, amount)], main.loop_flour if dish.id >= 1028 and dish.id < 1034 else
                                      main.loop_dish)
            return main
        return cook

    def test_best_star_first(self, cook):
        # 40 红茄酱 of ★5 make 10, what is left of the other three makes 10 of (5 x 6 + 4) / 10 stars
        both = {**self.PLAIN, **self.BEST}
        assert cook(both, amount=50).started == [('暖洋洋炖菜', 5, 10), ('暖洋洋炖菜', 3, 10), ('暖洋洋炖菜', 1, 30)]
        # of the last row they would take a fifth, that is no row, a third is one
        assert cook(both, amount=50, idle=1).started == [('暖洋洋炖菜', 1, 50)]
        assert cook(both, amount=30, idle=1).started == [('暖洋洋炖菜', 5, 10)]
        # nothing but the best, even for a small row
        main = cook(self.BEST, amount=50)
        assert main.started == [('暖洋洋炖菜', 5, 10)] and main.sum == 10

    def test_better_stars_go_together(self, cook):
        corn, tomato, pepper, cabbage = (m.items for m in self.STEW.materials)
        # what is left of the best comes first, 4 红茄酱 make one dish: the game shows the next star only then. (5 x 4 +
        # 3 x 2 + 2) / 10 is 2.8
        bag = {**self.PLAIN, tomato[4]: 4, tomato[3]: 40, corn[2]: 100}
        assert cook(bag, amount=50).started == [('暖洋洋炖菜', 3, 1), ('暖洋洋炖菜', 2, 10), ('暖洋洋炖菜', 1, 39)]
        # 1.4 stars are one star and a chance of two, more than the plain dish
        main = cook({**self.PLAIN, corn[2]: 40}, amount=50)
        assert main.started == [('暖洋洋炖菜', 1, 20), ('暖洋洋炖菜', 1, 30)]
        assert main.bag[corn[2]] == 0

    def test_every_batch_gets_a_row(self, cook):
        main = cook({}, amount=0)
        main.bag.update({**self.PLAIN, **self.BEST})
        product = self.STEW.variants[0][1]
        recipe = SimpleNamespace(product=product, output='common_item:9001401', limit=50, key=str(product))
        assert main.loop_rows([(recipe, 50), (recipe, 20), (recipe, 5)], main.loop_dish) == 45
        assert [row[1:] for row in main.started] == [(5, 10), (3, 10), (1, 20), (1, 5)]
        # the last one cannot start: its row goes to what is left of the first
        main.idle, main.started = 3, []
        main.bag.update(self.BEST)
        locked = SimpleNamespace(product=0, output='', limit=50, key='0')
        assert main.loop_rows([(recipe, 40), (recipe, 5), (locked, 5)], main.loop_dish) == 45
        assert [row[1:] for row in main.started] == [(5, 10), (3, 5), (1, 30)]
        # the food of the table does not wait for the others
        product = HomeCooking.find(GUIDE_BISCUIT).variants[0][1]
        biscuit = SimpleNamespace(product=product, output='common_item:9002901', key=str(product))
        main.idle, main.started, main.loop_doing.plan.feed = 2, [], {biscuit.output: 1}
        main.bag.update({400101: 40, 400102: 400})
        assert main.loop_rows([(biscuit, 100), (recipe, 5)], main.loop_dish) == 100
        assert main.started == [('小份波波饼', 1, 10), ('小份波波饼', 2, 90)]

    def pot(self, make, monkeypatch, bag, wanted):
        """A pot, and a plan that wants [(dish, amount)], the first ones for the free rows"""
        monkeypatch.setattr(OCR_PANEL_NAME, 'ocr_single_line', Stove.name)
        main = make(hands=Stove)
        main.bag.update(bag)
        main.loop_station, main.asked = 10001, []
        main.loop_doing = SimpleNamespace(plan=SimpleNamespace(feed=(), rate={}), orders=[], stock={}, hours=6)
        dishes = {name: next(dish for dish in HomeCooking.all() if dish.cn == name) for name, _ in wanted}
        plan = [(SimpleNamespace(product=dishes[name].variants[0][1], key=str(dishes[name].variants[0][1]),
                                 output=f'common_item:{dishes[name].variants[0][2]}', limit=50, amount=1), amount)
                for name, amount in wanted]

        def batches(task):
            main.asked.append(task)
            return {10001: [(r, n) for r, n in plan if r.key not in main.loop_refused
                            and dishes_begun(main)[r.key] == 0][:main.idle]}

        def dishes_begun(main):
            return Counter(dict(main.loop_begun))

        monkeypatch.setattr(main, 'loop_batches', batches)
        return main

    # live 12-26 13:01: what the plan had for the four rows of the pot, and what was next
    WANTED = [('小份波波饼', 11), ('飞燕舒芙蕾', 2), ('奶香薯泥', 7), ('红茄烘蛋', 10), ('红萝排骨汤', 50)]
    # 普通金麦, 飞燕花, 新鲜的蛋, 醇厚的奶, one 普通新月薯泥, 普通脆心红萝, 新鲜的兽肉
    BAG = {400101: 2819, 314003: 30, 308009: 4173, 308010: 31000, 1400201: 1, 400401: 4306, 308000: 5800}

    def test_dead_batches_give_their_rows(self, make, monkeypatch):
        monkeypatch.setattr(Stove, 'unknown', ('红茄烘蛋',))
        dishes = {dish.cn: dish for dish in HomeCooking.all()}
        assert all(self.BAG[m.items[0]] >= 50 * m.amount for m in dishes['红萝排骨汤'].materials)
        main = self.pot(make, monkeypatch, self.BAG, self.WANTED)
        rows = main.loop_batches('HomeCook')[10001]
        assert [run._dish(recipe).cn for recipe, _ in rows] == [name for name, _ in self.WANTED[:4]]
        made = main.loop_rows(rows, main.loop_dish, task='HomeCook')
        # a dish without stars is one as well, the row of the two that cannot start goes to the fifth
        assert main.started == [('小份波波饼', 1, 11), ('飞燕舒芙蕾', 0, 2), ('红萝排骨汤', 1, 50)] and made == 63
        assert main.asked == ['HomeCook'] * 2 and main.idle == 1
        # asked once more, not on and on
        main = self.pot(make, monkeypatch, {}, self.WANTED)
        assert main.loop_rows(main.loop_batches('HomeCook')[10001], main.loop_dish, task='HomeCook') == 0
        assert main.asked == ['HomeCook'] * 2
        # all of them began: the plan has nothing to say to the row that stays free
        main = self.pot(make, monkeypatch, self.BAG, self.WANTED[:2])
        assert main.loop_rows(main.loop_batches('HomeCook')[10001], main.loop_dish, task='HomeCook') == 13
        assert main.asked == ['HomeCook'] and main.idle == 2

    def test_unconfirmed_start_ends_the_station(self, make, monkeypatch):
        monkeypatch.setattr(Stove, 'unknown', ('小份波波饼',))
        monkeypatch.setattr(Stove, 'sure', False)
        main = self.pot(make, monkeypatch, self.BAG, self.WANTED)
        main.loop_rows(main.loop_batches('HomeCook')[10001], main.loop_dish, task='HomeCook')
        assert len(main.started) == 1 and main.asked == ['HomeCook']

    def test_recipe_that_is_not_there(self, make, monkeypatch):
        # 红茄烘蛋 is learned from an item: 30 to 40 s through the whole list, on every visit
        monkeypatch.setattr(Stove, 'unknown', ('红茄烘蛋',))
        egg = str(next(dish for dish in HomeCooking.all() if dish.cn == '红茄烘蛋').variants[0][1])
        now = int(time.time())

        def visit():
            main = self.pot(make, monkeypatch, self.BAG, [('红茄烘蛋', 10)])
            main.loop_rows(main.loop_batches('HomeCook')[10001], main.loop_dish, task='HomeCook')
            main.loop_state.save()
            return main.loop_state.locked

        # one look may be wrong, the second in a row counts
        assert visit() == {egg: 0}
        assert now <= visit()[egg] <= time.time()
        # there it is
        monkeypatch.setattr(Stove, 'unknown', ())
        assert visit() == {}
        # cooked this week: the list was misread, however often
        monkeypatch.setattr(Stove, 'unknown', ('红茄烘蛋',))
        monkeypatch.setattr(run.HomeDaily, 'measured', lambda self, now: ({egg: 20}, {}, 1.))
        assert visit() == {} == visit()

    def test_food_of_the_lowest_star(self, cook):
        biscuit = HomeCooking.find(GUIDE_BISCUIT)
        main = cook({400101: 200, 400105: 4000}, biscuit, amount=70, feed={'common_item:9002901': 1})
        assert main.started == [('小份波波饼', 1, 50), ('小份波波饼', 5, 20)]
        # what is left of each star is in the record
        assert [main.loop_state.count(f'common_item:{item}') for item in (400101, 400105)] == [0, 3920]
        assert main.loop_state.rows_left(KITCHEN_ID, time.time()) == [(biscuit.variants[0][1], 50),
                                                                      (biscuit.variants[0][1], 20)]

    def test_unconfirmed_start(self, cook, monkeypatch):
        monkeypatch.setattr(Stove, 'sure', False)
        assert len(cook(self.PLAIN, amount=100).started) == 1

    def test_what_is_kept(self, cook):
        cabbage = self.STEW.materials[3].items
        kept = {f'common_item:{cabbage[0]}': 380}
        assert cook(self.PLAIN, kept=kept).started == [('暖洋洋炖菜', 1, 10)]
        # enough of another star is kept
        assert cook(self.PLAIN, kept=kept, stock={f'common_item:{cabbage[0]}': 780}).started == [('暖洋洋炖菜', 1, 50)]

    def test_flour(self, cook):
        tomato = HomeCooking.find(1031)
        first, best = tomato.materials[0].items[0], tomato.materials[0].items[4]
        # CropReserve is of all stars together
        crops = {f'common_item:{first}': 3000}
        assert cook({first: 2968, best: 32}, tomato, amount=400, stock=crops, idle=1).started == [('红茄酱', 1, 400)]
        # a few of the best get the last row if the 红茄酱 there is lasts until the next visit
        there = {**crops, 'common_item:1400401': 500}
        assert cook({first: 2968, best: 32}, tomato, amount=400, stock=there, idle=1).started == [('红茄酱', 5, 10)]
        assert cook({first: 2968, best: 32}, tomato, amount=400, stock=there, idle=1, rate=1001).started == [
            ('红茄酱', 1, 400)]
        assert cook({first: 2968, best: 32}, tomato, amount=400, stock=crops).started == [
            ('红茄酱', 5, 10), ('红茄酱', 1, 390)]
        assert cook({first: 2700, best: 300}, tomato, amount=400, stock=crops).started == [
            ('红茄酱', 5, 100), ('红茄酱', 1, 300)]
        assert cook({best: 130}, tomato, amount=400).started == [('红茄酱', 5, 10)]
        assert cook({first: 100}, tomato, amount=400).started == []

    def kitchen(self, make, monkeypatch, counts):
        """A homestead of a pot, a kitchen and a mill, its bag as `counts` has it and the record as `stock()` left it"""
        monkeypatch.setattr(HomeLoopRun, 'loop_placed', lambda self: dict.fromkeys((10001, KITCHEN_ID, MILL_ID), 1))
        monkeypatch.setattr(HomeLoopRun, 'loop_foods', lambda self: [9002901])
        monkeypatch.setattr(OCR_PANEL_NAME, 'ocr_single_line', Stove.name)
        main = make(hands=Stove)
        main.bag.update(counts)
        main.opened, main.cook_open = [], lambda ident: main.opened.append(ident) or setattr(
            main, 'loop_station', ident) or setattr(main, 'idle', 4) or True
        main.panel_collect = lambda: 0
        monkeypatch.setattr(run, 'needs_save', lambda config, source, short, crops=None: None)
        return main

    def test_dish_nobody_read(self, make, monkeypatch):
        # 糖心包菜 and 金麦 are in no card of the mill: the plan knows none until the card of the dish was open once.
        # Then it cooks on the same visit
        wheat, cabbage = 400101, self.STEW.materials[3].items[0]
        main = self.kitchen(make, monkeypatch, {**self.PLAIN, wheat: 400})
        stock(main, {item: 400 for item in self.PLAIN if item != cabbage})
        for building in (10001, KITCHEN_ID, MILL_ID):
            main.loop_state.note_rows(building, [], 4)
        batches = main.loop_batches('HomeCook')
        looks = main.loop_looks()
        assert [dish.id for dish in looks[10001]] == [GUIDE_BISCUIT] and self.STEW in looks[KITCHEN_ID]
        assert not {GUIDE_BISCUIT, self.STEW.id} & {
            run._dish(recipe).id for rows in batches.values() for recipe, _ in rows}
        main.loop_cook(batches)
        assert main.opened == [10001, KITCHEN_ID]
        assert {'小份波波饼', '暖洋洋炖菜'} <= {name for name, _, _ in main.started}
        assert not {f'common_item:{item}' for item in (wheat, cabbage)} & set(main.loop_doing.blind)

    def test_look_first(self, make, monkeypatch):
        # live 12-25 14:06: the card of the kitchen raised the plan to 100 biscuits, the pot was closed by then
        wheat, cabbage = 400101, self.STEW.materials[3].items[0]
        main = self.kitchen(make, monkeypatch, {**self.PLAIN, wheat: 400})
        stock(main, {wheat: 400, **{item: 400 for item in self.PLAIN if item != cabbage}})
        for building in (10001, KITCHEN_ID, MILL_ID):
            main.loop_state.note_rows(building, [], 4)
        main.loop_cook(main.loop_batches('HomeCook'))
        assert main.opened == [KITCHEN_ID, 10001]

    def picks(self, make, monkeypatch, counts, **settings):
        """kitchen() with HomeLoop.Foods auto"""
        main = self.kitchen(make, monkeypatch, counts)
        monkeypatch.setattr(HomeLoopRun, 'loop_foods', notes.HomeLoopNotes.loop_foods)
        monkeypatch.setattr(HomeLoopRun, 'loop_group_on', lambda self, task, group: settings.get('feed', True))
        values = {('HomeLoop', 'Foods'): settings.get('foods', 'auto'),
                  ('HomeFeed', 'Foods'): settings.get('table', ('HomeFood_9002901',)),
                  ('HomeCook', 'Recipe'): settings.get('recipe', 'HomeCooking_1051'),
                  ('HomeLoop', 'KeepDishes'): settings.get('keep', ())}
        get = main.config.cross_get
        main.config.cross_get = lambda task, group, arg, default=None: values[group, arg] if (
            group, arg) in values else get(task, group, arg, default)
        for building in (10001, KITCHEN_ID, MILL_ID):
            main.loop_state.note_rows(building, [], 4)
        return main

    def test_foods(self, make, monkeypatch):
        biscuit, bread, gold = 9002901, 9000101, 9001401
        foods = self.picks(make, monkeypatch, {}).loop_foods()
        assert foods[0] == biscuit and bread in foods
        # 暖洋洋炖菜 is for the sale
        assert gold not in foods and len(foods) == len(set(foods)) > 100
        # the dish the player cooks by name is theirs, unless it is for the table too
        name = next(dish.name for dish in HomeCooking.all() if dish.variants[0][2] == bread)
        assert bread not in self.picks(make, monkeypatch, {}, recipe=name).loop_foods()
        assert bread in self.picks(make, monkeypatch, {}, recipe=name, table=('HomeFood_9000101',)).loop_foods()
        assert self.picks(make, monkeypatch, {}, foods='allowed').loop_foods() == [biscuit]
        assert self.picks(make, monkeypatch, {}, feed=False).loop_foods() == []
        # what is picked is no reason to keep a gold dish from the sale
        assert f'common_item:{gold}' not in self.picks(make, monkeypatch, {}).loop_own_food()

    def test_dishes_to_keep(self, make, monkeypatch):
        # 友爱团子, 幸运甜糕 and a gold dish, every quality of them
        cake, gold = 'HomeCooking_1035', 'HomeCooking_1010'
        kept = {f'common_item:{item}' for item in (9006301, 9006401, 9001401)}
        every = {*range(9006301, 9006306), *range(9006401, 9006406)}
        assert every <= set(self.picks(make, monkeypatch, {}).loop_foods())
        for keep in (('HomeCooking_1034', cake, gold), f'HomeCooking_1034 > {cake} > {gold}'):
            main = self.picks(make, monkeypatch, {}, keep=keep)
            assert not every & set(main.loop_foods())
            assert kept <= main.loop_own_food() and kept <= main.loop_no_food()
        # the plan of the last visit wanted it, the player keeps it since
        main.loop_state.day_plan = {'feed': {'common_item:9006401': 5, 'common_item:9000101': 5}}
        assert [food.id for food in main.feed_allowed_foods() if food.id in every] == []
        assert 9000101 in [food.id for food in main.feed_allowed_foods()]
        # allowed on the table by hand it goes there
        main = self.picks(make, monkeypatch, {}, keep=(cake,), table=('HomeFood_9006401',))
        assert main.loop_foods()[0] == 9006401
        assert not {f'common_item:{item}' for item in (9001401, 9006301)} & main.loop_own_food()

    def test_kept_by_default(self):
        from module.config.home.home_model import HomeLoop
        assert [HomeCooking.find(name).cn for name in HomeLoop().KeepDishes] == ['友爱团子', '幸运甜糕']

    def test_cards_of_what_nobody_read(self, make, monkeypatch):
        main = self.picks(make, monkeypatch, {})
        stock(main, {item: 400 for item in self.PLAIN})
        main.loop_doing = main.loop_work()
        shown = [{item for item, _ in recipe.materials} for recipe in main.loop_food_looks()]
        assert len(shown) == run.LOOKS
        # each of them shows something the ones before did not
        seen = set(f'common_item:{item}' for item in self.PLAIN) | {
            recipe.output for recipe in main.loop_doing.catalog.recipes.values()}
        for items in shown:
            assert items - seen
            seen |= items

        # a card that could not be read is not opened again at once
        first = main.loop_food_looks()[0]
        main.loop_state.looks[str(run._dish(first).id)] = int(time.time())
        assert first not in main.loop_food_looks()
        # three or four visits read them all
        opened, visits = set(), 0
        while cards := main.loop_food_looks():
            visits += 1
            for item in {item for recipe in cards for item, _ in recipe.materials}:
                main.loop_state.note_count(item, 5)
                opened.add(item)
        # 醇厚的奶, 新鲜的禽肉, 白糖: on the cards of food alone
        assert {'common_item:308010', 'common_item:308003', 'common_item:360004'} <= opened and visits < 5
        assert self.picks(make, monkeypatch, {}, foods='allowed').loop_food_looks() == []

    def test_card_of_what_was_sown(self, make, monkeypatch):
        # 0 金沙南瓜 at the first look: the plan makes no 圆滚滚南瓜包 without, and sown ones are on no other card
        main = self.picks(make, monkeypatch, {})
        pumpkin, buns = 'common_item:400901', 'common_item:9003601'
        day = main.loop_doing = main.loop_work()
        now = int(time.time())
        items = {item for recipe in day.catalog.recipes.values() for item, _ in recipe.materials}
        for item in items:
            main.loop_state.note_count(item, 0 if item == pumpkin else 500, now=now - 3 * HOUR)
            day.stock[item] = 0 if item == pumpkin else 500
        day.plan.feed = {buns: 100}
        assert main.loop_food_looks() == []
        main.loop_state.counts[pumpkin].time -= 6 * HOUR
        assert [recipe.output for recipe in main.loop_food_looks()] == [buns]
        day.stock[pumpkin] = 200
        assert main.loop_food_looks() == []

    def test_goods_of_an_event(self, make, monkeypatch):
        # 5 白糖 bought for an event are not cooked away, what is there beyond them is
        main = self.picks(make, monkeypatch, {})
        for amount, kept, spare in ((5, 5, 0), (900, 5, 895), (5, 0, 5)):
            main.loop_state.note_count('common_item:360004', amount, due=900)
            main.loop_events = {'common_item:360004': kept}
            main.loop_doing = main.loop_work()
            assert main.loop_spare(360004, amount, 0) == spare

    def test_card_of_a_count_in_doubt(self, make, monkeypatch):
        # live 12-26: 500 蜜汁 from the order board, 1.2万 on the first card: no count before a second look
        main = self.picks(make, monkeypatch, {})
        honey, now = 'common_item:360005', int(time.time())
        items = {item for recipe in main.loop_work().catalog.recipes.values() for item, _ in recipe.materials}
        for item in items:
            main.loop_state.note_count(item, 500, now=now - 12 * HOUR)
        main.loop_doing = main.loop_work()
        assert main.loop_food_looks() == []
        assert not main.loop_state.note_count(honey, 12000)
        day = main.loop_doing = main.loop_work()
        assert honey in day.blind
        [shown] = main.loop_food_looks()
        assert honey in {item for item, _ in shown.materials}
        # not again at once: every card that shows it was opened just now
        for recipe in day.catalog.recipes.values():
            if honey in {item for item, _ in recipe.materials} and (dish := run._dish(recipe)) is not None:
                main.loop_state.looks[str(dish.id)] = now
        assert main.loop_food_looks() == []
        assert main.loop_state.note_count(honey, 12000) and honey not in main.loop_work().blind
        # a crop with one of its stars in doubt has the others in the plan
        main.loop_state.looks.clear()
        wheat = main.loop_state.counts['common_item:400101']
        main.loop_state.note_count('common_item:400102', 300)
        wheat.doubt = 9000
        main.loop_doing = main.loop_work()
        assert main.loop_food_looks() == []

    def test_food_of_the_plan_on_the_table(self, make, monkeypatch):
        main = self.picks(make, monkeypatch, {})
        main.loop_state.day_plan = {'feed': {'common_item:9003601': 80., 'common_item:9002901': 200.}}
        biscuit = HomeFood.find(9002901)
        monkeypatch.setattr(Stove, 'feed_allowed_foods', lambda self: [biscuit], raising=False)
        foods = [food.id for food in main.feed_allowed_foods()]
        # every quality of it, after what the player allows
        assert foods[0] == 9002901 and set(range(9003601, 9003606)) <= set(foods) and len(foods) == 10
        # picked by name since the plan was made: theirs
        name = next(dish.name for dish in HomeCooking.all() if dish.variants and dish.variants[0][2] == 9003601)
        main = self.picks(make, monkeypatch, {}, recipe=name)
        main.loop_state.day_plan = {'feed': {'common_item:9003601': 80.}}
        assert main.feed_allowed_foods() == [biscuit]
        main = self.picks(make, monkeypatch, {}, foods='allowed')
        main.loop_state.day_plan = {'feed': {'common_item:9003601': 80.}}
        assert main.feed_allowed_foods() == [biscuit]

    def test_seeds_of_the_plan(self, make, monkeypatch):
        main = self.picks(make, monkeypatch, {})
        pumpkin = next(seed for seed in HomeSeed.all() if seed.cn == '普通金沙南瓜种子')
        monkeypatch.setattr(Stove, 'farm_sown', lambda self, seed, amount: None, raising=False)
        monkeypatch.setattr(Stove, 'farm_seedless', lambda self, crops: None, raising=False)
        main.loop_state.day_plan = {'seeds': {'common_item:400901': 32, 'common_item:400101': 250}}

        def wanted():
            # 0 for the crops with a slot of their own if they wait in the queue, none of them the guide's
            extra = main.farm_extra_crops()
            assert len(extra) >= 5 and not set(extra) & set(GUIDE_CROPS)
            return {crop: amount for crop, amount in extra.items() if amount}

        # 金麦 is a crop of the guide, which sows all it has
        assert wanted() == {pumpkin.crop_id: 32}
        main.farm_sown(pumpkin, 30)
        assert wanted() == {pumpkin.crop_id: 2}
        # noted at once, a visit that breaks off would sow them again
        assert notes.HomeState(main.config).sown == {run.server_day(): {str(pumpkin.crop_id): 30}}
        main.farm_seedless({pumpkin.crop_id})
        assert wanted() == {}
        main.loop_state.seedless = {'2026-12-01': [pumpkin.crop_id]}
        main.farm_sown(pumpkin, 2)
        assert wanted() == {}
        # the next game day wants its own
        main.loop_state.sown = {'2026-12-01': main.loop_state.sown[run.server_day()]}
        assert main.farm_extra_crops()[pumpkin.crop_id] == 32
        # the crops of the guide take most of a small farm, and all of a smaller one
        for plots, most in ((68, range(1, 31)), (40, range(0, 1)), (0, range(0, 1))):
            monkeypatch.setattr(HomeLoopRun, 'loop_plots', lambda self, plots=plots: plots)
            assert main.farm_extra_crops().get(pumpkin.crop_id, 0) in most
        monkeypatch.setattr(HomeLoopRun, 'loop_plots', lambda self: 80)
        for settings in ({'foods': 'allowed'}, {'mode': 'dry_run'}):
            other = self.picks(make, monkeypatch, {}, **settings)
            other.loop_state.day_plan = main.loop_state.day_plan
            if 'mode' in settings:
                monkeypatch.setattr(HomeLoopRun, 'loop_leads', lambda self: False)
            assert other.farm_extra_crops() == {}

    @pytest.mark.parametrize('plots', [70, 80, 94])
    def test_free_plots_are_given_once(self, make, monkeypatch, plots):
        # 60 of each crop a day: four visits gave 898 seeds to the 232 free plot hours of 70 plots
        main = self.picks(make, monkeypatch, {})
        monkeypatch.setattr(Stove, 'farm_sown', lambda self, seed, amount: None, raising=False)
        monkeypatch.setattr(Stove, 'farm_seedless', lambda self, crops: None, raising=False)
        monkeypatch.setattr(HomeLoopRun, 'loop_plots', lambda self: plots)
        crops = seed_crops(59)
        main.loop_state.day_plan = {'seeds': dict.fromkeys(crops, 60)}
        seeds = {HomeSeed.find(crop.seed).crop_id: crop for crop in crops.values()}
        free = plots * 24 * PLOT_USE - sum(
            crop.seeds * crop.hours for ident, crop in seeds.items() if ident in GUIDE_CROPS)
        given = []
        for _ in range(4):
            sown = {crop: amount for crop, amount in main.farm_extra_crops().items() if amount}
            given.append(sum(amount * seeds[crop].hours for crop, amount in sown.items()))
            for crop, amount in sown.items():
                # a part of them each time, as when the queue has few slots
                main.farm_sown(HomeSeed.find(seeds[crop].seed), max(amount // 2, 1))
        used = sum(amount * seeds[int(crop)].hours for crop, amount in main.loop_state.sown[run.server_day()].items())
        assert 0 < used <= free
        assert free >= given[0] > given[1] > given[2] > given[3]

    def test_crops_of_the_plan(self, make, monkeypatch):
        # a farm without the guide mode sows what is short
        main = self.kitchen(make, monkeypatch, {})
        stock(main, {400101: 40, 400301: 10 ** 6})
        assert main.loop_batches('HomeCook') is not None
        crops = main.loop_crops()
        assert crops['common_item', 400101] > 100 and ('common_item', 400301) not in crops
        # 红茄 is in the plan too, nobody read how many there are
        assert 'common_item:400501' in main.loop_doing.blind and ('common_item', 400501) not in crops

    # live 12-26, the plan at the end of the visits: 普通红茄酱, 普通狼椒粉, 普通派派粉 for the mill, 普通奶香薯泥 and
    # 普通红萝排骨汤 for the pot, 普通暖洋洋炖菜 for the kitchen
    DAY_COINS = 2400731
    WORTH = {'common_item:1400401': 598.35, 'common_item:1400301': 269.27, 'common_item:1400601': 11.25,
             'common_item:9001001': 838.71, 'common_item:9002501': 200.56, 'common_item:9001401': 3024.}
    ENDS = [('10:57', 'HomeCook', {1400401: 186, 1400301: 75, 1400601: 218, 9001001: 5}, ['HomeMill']),
            # an hour later it would be called again, if it had not come
            ('11:41', 'HomeProduce', {1400401: 199, 1400301: 86, 9002501: 50}, []),
            ('13:03', 'HomeCook', {1400401: 224, 1400301: 106, 9002501: 50}, ['HomeMill']),
            # 50 红萝排骨汤 and a few 薯泥 are no visit
            ('14:32', 'HomeProduce', {9001001: 9, 9002501: 50}, []),
            ('15:53', 'Home', {9001001: 12, 9002501: 50, 9001401: 60, 1400501: 190}, ['HomeCook'])]

    @staticmethod
    def day(start, worth, coins):
        makers = {recipe.output: recipe for recipe in home_catalog(
            55, {10001: 1, KITCHEN_ID: 1, MILL_ID: 1}, sells=sold_goods()).recipes.values()}
        rows = [(makers[f'common_item:{item}'], amount) for item, amount in start.items()]
        return SimpleNamespace(start=[(recipe.key, amount) for recipe, amount in rows],
                               catalog=SimpleNamespace(recipes={recipe.key: recipe for recipe, _ in rows}),
                               plan=SimpleNamespace(worth=worth, coins=coins))

    def caller(self, make, mode='run', enabled=True):
        main = make(mode, hands=Stove)
        main.called = []
        main.config.HomeLevel = SimpleNamespace(Value=0)
        main.config.task_call = lambda task, force_call=True: main.called.append((task, force_call)) or enabled
        return main

    def test_stations_that_wait_are_called(self, make):
        main = self.caller(make)
        for clock, task, start, calls in self.ENDS:
            now = int(time.mktime(time.strptime(f'2026-12-26 {clock}', '%Y-%m-%d %H:%M')))
            main.called = []
            main.loop_call(task, self.day(start, self.WORTH, self.DAY_COINS), now)
            assert main.called == [(name, False) for name in calls], clock

    def test_who_is_not_called(self, make):
        sauce = self.day({1400401: 500}, self.WORTH, self.DAY_COINS)
        now = int(time.time())
        # the task that ends had its chance, a mode that only looks calls nobody
        for main, task in ((self.caller(make), 'HomeMill'), (self.caller(make, 'dry_run'), 'Home')):
            main.loop_call(task, sauce, now)
            assert main.called == []
        # a plan without a price knows no worth
        main = self.caller(make)
        main.loop_call('Home', self.day({1400401: 500}, {}, 0), now)
        assert main.called == []
        # switched off by the player: not noted as called
        main = self.caller(make, enabled=False)
        main.loop_call('Home', sauce, now)
        assert main.called == [('HomeMill', False)] and main.loop_state.called == {}

    def test_called_at_the_end_of_a_visit(self, make, monkeypatch):
        monkeypatch.setattr(HomeLoopRun, 'loop_placed', lambda self: {MILL_ID: 1, KITCHEN_ID: 1})
        monkeypatch.setattr(HomeLoopRun, 'loop_mines', lambda self: None)
        main = self.caller(make)
        stock(main, {item: 4000 for item in self.PLAIN})
        for building in (MILL_ID, KITCHEN_ID):
            main.loop_state.note_rows(building, [], 4)
        assert main.loop_end('Home') is not None
        assert main.called == [('HomeCook', False)]
        # it is kept, the task that starts next reads it
        assert set(self.caller(make).loop_state.called) == {'HomeCook'}

    def test_nothing_to_plan(self, make, monkeypatch):
        # a plan without the level makes nothing: the mode the player has on cooks
        monkeypatch.setattr(notes, 'known_player_level', lambda config, default=0: 0)
        main = self.kitchen(make, monkeypatch, {})
        assert main.loop_batches('HomeCook') is None and main.loop_doing is None

    @pytest.mark.parametrize('mode', ['off', 'dry_run'])
    def test_not_on(self, make, mode):
        assert make(mode, hands=Stove).loop_batches('HomeCook') is None

    def test_fault_of_the_plan(self, make, monkeypatch):
        # the mode the player has on cooks
        monkeypatch.setattr(notes, 'loop_day', lambda *args, **kwargs: {}['x'])
        assert make(hands=Stove).loop_batches('HomeCook') is None

    def test_batches(self, make, monkeypatch):
        monkeypatch.setattr(HomeLoopRun, 'loop_placed', lambda self: {MILL_ID: 1, KITCHEN_ID: 1})
        main = make(hands=Stove)
        crops = {HomeCooking.find(flour).materials[0].items[0]: 3000 for flour in (1030, 1031, 1032)}
        stock(main, {item: 40 for item in self.PLAIN} | crops)
        for building in (MILL_ID, KITCHEN_ID):
            main.loop_state.note_rows(building, [], 4)
        cook, mill = main.loop_batches('HomeCook'), main.loop_batches('HomeMill')
        assert set(cook) == {KITCHEN_ID} and set(mill) == {MILL_ID}
        assert self.STEW.variants[0][1] in {recipe.product for recipe, _ in cook[KITCHEN_ID]}


class TestState:
    def test_rows(self, tmp_path):
        state = HomeState('test', folder=str(tmp_path))
        now = int(time.time())
        state.note_count(INGOT_KEY, 50, now=now)
        for amount in (100, 40):
            state.note_started(SMELTER, INGOT.id, amount, INGOT.time, now=now)
        first, second = INGOT.time * 100, INGOT.time * 40
        assert state.rows_left(SMELTER, now) == [(INGOT.id, 100), (INGOT.id, 40)]
        assert state.rows_free(SMELTER, 4, now) == 2
        assert state.expected(INGOT_KEY, now) == 50
        later = now + first + second / 2
        assert state.rows_left(SMELTER, later) == [(INGOT.id, 40)]
        assert state.rows_free(SMELTER, 4, later) == 3
        assert state.expected(INGOT_KEY, later) == 150
        end = now + first + second + 1
        assert state.rows_left(SMELTER, end) == [] and state.rows_free(SMELTER, 4, end) == 4
        assert state.expected(INGOT_KEY, end) == 190
        assert state.expected(f'common_item:{ORE}', end) is None

    def test_queue_of_the_player(self, tmp_path):
        # not started here: known by its free rows until it is done
        state = HomeState('test', folder=str(tmp_path))
        now = int(time.time())
        state.note_rows(SMELTER, [600, 1200], 4, now=now)
        assert state.rows_free(SMELTER, 4, now) == 2
        assert state.rows_free(SMELTER, 4, now + 1300) == 4

    def test_orders_of_the_player(self, tmp_path):
        state = HomeState('test', folder=str(tmp_path))
        state.note_board([(STATUES, [0], [38])])
        now = int(time.time())
        assert state.board_needs() == {STATUE: 38}
        assert [coins for _, _, coins in home_stock(state, now, {}, 0).orders] == [260000]
        assert len(home_stock(state, now, {}, 0, ranks=[3]).orders) == 1
        assert home_stock(state, now, {}, 0, ranks=[1, 2]).orders == []


class Table(Stove):
    """The food page of a home whose player allows the biscuit"""
    BISCUIT = HomeFood.find('普通小份波波饼')

    def feed_allowed_foods(self):
        return [self.BISCUIT]

    def feed_target(self):
        return 6640

    def table_hours(self):
        return 5.

    def food_ready(self):
        return None

    def food_laid(self, food, satiety):
        pass

    def food_out(self, foods):
        pass


class TestTable:
    KEY = f'common_item:{Table.BISCUIT.id}'

    def test_fuller_than_the_others(self, make):
        main = make(hands=Table)
        main.loop_state.table_max = 30700
        assert main.feed_target() == 23025
        main.loop_state.table_max = 8000
        assert main.feed_target() == 6640
        assert make('dry_run', hands=Table).feed_target() == 6640

    def test_food_on_the_table_is_out_of_the_bag(self, make):
        main = make(hands=Table)
        main.loop_state.note_count(self.KEY, 129)
        main.food_laid(main.BISCUIT, 5500)
        assert main.loop_state.count(self.KEY) == 29
        # seen to be gone, whatever the record says
        main.loop_state.note_count(self.KEY, 900, due=900)
        main.loop_doing = SimpleNamespace()
        main.food_out([main.BISCUIT])
        assert main.loop_state.count(self.KEY) == 0
        off = make('off', hands=Table)
        off.food_laid(off.BISCUIT, 5500)
        off.food_out([off.BISCUIT])

    def test_no_look_for_nothing(self, make):
        main = make(hands=Table)
        # nobody read it, or no batch of the plan went before
        assert main.loop_food_left()
        product = HomeCooking.find(GUIDE_BISCUIT).variants[0][1]
        key = str(product)
        main.loop_doing = SimpleNamespace(catalog=SimpleNamespace(
            recipes={key: SimpleNamespace(output=self.KEY)}))
        assert main.loop_food_left()
        main.loop_state.note_count(self.KEY, 0)
        assert not main.loop_food_left()
        # what this visit put in the pot is not done
        main.loop_batch(10001, product, 100, 10)
        assert not main.loop_food_left()
        # of an earlier one something may be
        main.loop_begun = []
        assert main.loop_food_left()
        assert make('dry_run', hands=Table).loop_food_left()

    def test_food_done_while_home_feeds(self, make):
        # Home looks for food first, takes the biscuits out of the pot after that and calls HomeCook
        main = make(hands=Table)
        product = HomeCooking.find(GUIDE_BISCUIT).variants[0][1]
        main.loop_state.note_count(self.KEY, 0)
        main.loop_state.note_started(10001, product, 100, 10, now=int(time.time()) - 2 * HOUR)
        main.food_out([main.BISCUIT])
        assert main.loop_state.count(self.KEY) is None
        main.loop_doing = SimpleNamespace(catalog=SimpleNamespace(recipes={}))
        assert main.loop_food_left()

    def test_next_visit_by_the_plan(self, make):
        main = make(hands=Table)
        assert main.table_hours() == 5 and main.food_ready() is None
        main.loop_doing = main.loop_planned = SimpleNamespace(lasts=.4, coming=22000, ready=1900, use=12000, hours=8)
        assert main.table_hours() == .4 and main.food_ready() == 1900
        # food for less than two hours is no visit
        main.loop_planned.coming = 2900
        assert main.food_ready() is None


def test_ranks(make):
    assert make().loop_ranks() == [3, 2, 1]
    assert make(Orders='high > normal').loop_ranks() == [3, 1]
    assert make(Orders=['middle']).loop_ranks() == [2]


def test_who_leads(make):
    assert home_guide_leads(make('off', guide=True).config)
    assert home_guide_leads(make('dry_run', guide=True).config)
    assert not home_guide_leads(make('run', guide=True).config)
    assert not home_guide_leads(make('off').config)
