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
from tasks.home.keywords import HomeCooking, HomeProduct
from tasks.home.loop import notes, run
from tasks.home.loop.day import home_stock
from tasks.home.loop.run import HomeLoopRun
from tasks.home.loop.state import HomeState
from tasks.home.mill import MILL_ID, HomeMill
from tasks.home.panel import DISH_QUALITIES, OCR_PANEL_NAME
from tasks.home.sale import sale_name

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


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setattr(notes, 'HomeState', lambda config: HomeState('test', folder=str(tmp_path)))
    monkeypatch.setattr(notes, 'known_player_level', lambda config, default=0: 55)
    monkeypatch.setattr('tasks.home.building.BuildingLayoutRecord.for_config',
                        lambda config: SimpleNamespace(slots={5: SMELTER, 2: WORKSHOP}))
    monkeypatch.setattr(HomeLoopRun, 'loop_records', lambda self: None)
    # without a kitchen and a farm there is no food, and nothing is made
    monkeypatch.setattr(HomeLoopRun, 'loop_placed', lambda self: {SMELTER: 1, WORKSHOP: 1, 2027: 1})
    monkeypatch.setattr(HomeLoopRun, 'loop_plots', lambda self: 80)
    monkeypatch.setattr(HomeLoopRun, 'loop_foods', lambda self: None)

    def make(mode='run', guide=False, hands=Hands, **switches):
        values = {('Home', 'HomeLoop', 'Mode'): mode, ('Home', 'Home', 'CoinGuide'): guide,
                  ('HomeProduce', 'Scheduler', 'Enable'): True}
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
    def names(self, main):
        return {price.cn: usual for price, usual in main.loop_sale_goods().values()}

    def test_handicrafts(self, make):
        main = make()
        stock(main, {1200008: 100, 1200028: 400, 353005: 900})
        sold = self.names(main)
        # materials stay
        assert set(sold) == {'铁艺花园雕塑', '新芽塔香'}
        assert all(name == sale_name(name) for name in main.loop_sale_goods())
        # of an order on the board
        main.loop_state.note_board([(STATUES, [100], [38])])
        assert set(self.names(main)) == {'新芽塔香'}

    def test_dishes(self, make):
        # the gold dishes of every star, with the guide mode or without; the food of the player stays
        main = make()
        stock(main, {9001401: 10, 9001405: 3, 9000401: 500})
        dishes = {'普通暖洋洋炖菜', '优质暖洋洋炖菜', '卓越暖洋洋炖菜', '完美暖洋洋炖菜', '臻品暖洋洋炖菜'}
        assert set(self.names(main)) == dishes


class Stove(HomeCook, HomeMill):
    """The panels of the kitchen and the mill: what the bag has of each star, and what is started"""
    sure = True

    def __init__(self):
        self.bag, self.idle, self.high = Counter(), 4, False
        self.started, self.cards = [], 0
        self.device = SimpleNamespace(image=self, screenshot=lambda: None)

    def panel_select(self, name, **kwargs):
        self.dish = next(dish for dish in HomeCooking.all() if dish.cn == name)
        return True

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
        return sum(star * amount for star, amount in stars) // sum(amount for _, amount in stars)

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
        monkeypatch.setattr(OCR_PANEL_NAME, 'ocr_single_line',
                            lambda panel: DISH_QUALITIES[panel.quality() - 1] + panel.dish.cn)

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
        recipe = SimpleNamespace(product=product, output='common_item:9001401', limit=50)
        assert main.loop_rows([(recipe, 50), (recipe, 20), (recipe, 5)], main.loop_dish) == 45
        assert [row[1:] for row in main.started] == [(5, 10), (3, 10), (1, 20), (1, 5)]
        # the last one cannot start: its row goes to what is left of the first
        main.idle, main.started = 3, []
        main.bag.update(self.BEST)
        locked = SimpleNamespace(product=0, output='', limit=50)
        assert main.loop_rows([(recipe, 40), (recipe, 5), (locked, 5)], main.loop_dish) == 45
        assert [row[1:] for row in main.started] == [(5, 10), (3, 5), (1, 30)]
        # the food of the table does not wait for the others
        biscuit = SimpleNamespace(product=HomeCooking.find(GUIDE_BISCUIT).variants[0][1], output='common_item:9002901')
        main.idle, main.started, main.loop_doing.plan.feed = 2, [], {biscuit.output: 1}
        main.bag.update({400101: 40, 400102: 400})
        assert main.loop_rows([(biscuit, 100), (recipe, 5)], main.loop_dish) == 100
        assert main.started == [('小份波波饼', 1, 10), ('小份波波饼', 2, 90)]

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
        monkeypatch.setattr(OCR_PANEL_NAME, 'ocr_single_line',
                            lambda panel: DISH_QUALITIES[panel.quality() - 1] + panel.dish.cn)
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

    def test_crops_of_the_plan(self, make, monkeypatch):
        # a farm without the guide mode sows what is short
        main = self.kitchen(make, monkeypatch, {})
        stock(main, {400101: 40, 400301: 10 ** 6})
        assert main.loop_batches('HomeCook') is not None
        crops = main.loop_crops()
        assert crops['common_item', 400101] > 100 and ('common_item', 400301) not in crops
        # 红茄 is in the plan too, nobody read how many there are
        assert 'common_item:400501' in main.loop_doing.blind and ('common_item', 400501) not in crops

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


def test_ranks(make):
    assert make().loop_ranks() == [3, 2, 1]
    assert make(Orders='high > normal').loop_ranks() == [3, 1]
    assert make(Orders=['middle']).loop_ranks() == [2]


def test_who_leads(make):
    assert home_guide_leads(make('off', guide=True).config)
    assert home_guide_leads(make('dry_run', guide=True).config)
    assert not home_guide_leads(make('run', guide=True).config)
    assert not home_guide_leads(make('off').config)
