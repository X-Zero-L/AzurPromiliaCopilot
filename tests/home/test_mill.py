"""
The mill (tasks/home/mill.py): the recipes from the game data, what to grind row by row, the card of a mill recipe read
on the live panel (普通玉米粉 selected, 9055 普通丰盈玉米, the four rows idle).
"""
import math
import os

import pytest

from alasio.base.image.imfile import image_load
from alasio.testing.screenshot_device import ScreenshotDevice

from module.config.config import Config
from tasks.home import mill
from tasks.home.cook import GUIDE_BISCUIT, cook_recipes
from tasks.home.keywords import HomeCooking, HomeFood
from tasks.home.panel import OCR_PANEL_NAME, OCR_PANEL_STOCK
from tasks.home.mill import (
    CROPS, MILL_BATCH, HomeMill, MillCard, card_quality, mill_crop_short, mill_multi_quality, mill_plan,
    mill_queue_seconds, mill_recipes)

FOLDER = os.path.join(os.path.dirname(__file__), '..', '..', 'collection', 'home')

RECIPES = {r.cn: r for r in mill_recipes()}
WHEAT = RECIPES['金麦面粉']
POTATO = RECIPES['新月薯泥']
PEPPER = RECIPES['狼椒粉']
TOMATO = RECIPES['红茄酱']
CORN = RECIPES['玉米粉']
PEPE = RECIPES['派派粉']
SALT = RECIPES['盐']


def frame(name):
    return image_load(os.path.join(FOLDER, f'{name}.webp'))


class TestRecipes:
    def test_mill_recipes(self):
        # the seven of the panel seen live
        assert list(RECIPES) == ['金麦面粉', '新月薯泥', '狼椒粉', '红茄酱', '玉米粉', '派派粉', '盐']

    def test_salt(self):
        # 盐 (353006) from 3 尘石 (301000), one quality, sells for 1 under its 3 尘石 of 1
        assert (SALT.inputs, SALT.outputs, SALT.need, SALT.time) == ((301000,), (353006,), 3, 3)
        card = MillCard(SALT, 1, 0, 32000)
        assert (card.crop, card.flour, card.gain) == (301000, 353006, -2)
        assert 301000 not in CROPS and 400101 in CROPS

    def test_salt_stock_only(self):
        cards = [MillCard(SALT, 1, 0, 32000)]
        assert [n for _, n in mill_plan(cards, rows=4, target=100, keep=200)] == [100]
        assert mill_plan([MillCard(SALT, 1, 100, 32000)], rows=4, target=100, keep=200) == []

    def test_not_cooked_in_the_pot(self):
        pot = cook_recipes()
        assert not set(mill_multi_quality()) & set(pot)
        assert [r.cn for r in mill_multi_quality()] == list(RECIPES)[:6]
        assert HomeCooking.find('小份波波饼') in pot

    def test_items(self):
        # 3 普通丰盈玉米 (400301) make 1 普通玉米粉 (1400501), 臻品 to 臻品
        card = MillCard(CORN, 1, stock=0, owned=0)
        assert (card.crop, card.flour, card.need) == (400301, 1400501, 3)
        assert (MillCard(CORN, 5, 0, 0).crop, MillCard(CORN, 5, 0, 0).flour) == (400305, 1400505)

    def test_gain(self):
        # 普通红茄酱 72 for 3 普通红茄 of 16, 普通金麦面粉 9 for 3 普通金麦 of 2
        assert MillCard(TOMATO, 1, 0, 0).gain == 24
        assert MillCard(WHEAT, 1, 0, 0).gain == 3

    def test_quality(self):
        assert card_quality('普通玉米粉') == 1
        assert card_quality('臻品金麦面粉') == 5
        assert card_quality('上質なコーンミール') == 2
        assert card_quality('玉米粉') == 1


class TestPlan:
    # the account seen live: no flour, 5324 金麦, 542 新月薯, 456 狼椒, 457 红茄, 9055 玉米, 24 派派
    cards = [
        MillCard(WHEAT, 1, 0, 5324), MillCard(POTATO, 1, 0, 542), MillCard(PEPPER, 1, 0, 456),
        MillCard(TOMATO, 1, 0, 457), MillCard(CORN, 1, 0, 9055), MillCard(PEPE, 1, 0, 24),
    ]

    def test_targets_first(self):
        plan = mill_plan(self.cards, rows=4, target=100, keep=100)
        # the furthest below the target first, every one 100 short: the order of the cards; 派派 has no spare crop
        assert [(c.recipe.cn, n) for c, n in plan] == [
            ('金麦面粉', 100), ('新月薯泥', 100), ('狼椒粉', 100), ('红茄酱', 100)]

    def test_keep_and_crops(self):
        # 456 狼椒 keeping 100: 118 flours at most
        plan = mill_plan([MillCard(PEPPER, 1, 0, 456)], rows=4, target=200, keep=100)
        assert [n for _, n in plan] == [100, 18]

    def test_stock_reached(self):
        cards = [MillCard(CORN, 1, 150, 9055)]
        assert mill_plan(cards, rows=4, target=100, keep=100, filler=False) == []
        # filler: the spare corn fills every row
        assert [n for _, n in mill_plan(cards, rows=4, target=100, keep=100)] == [MILL_BATCH] * 4

    def test_filler_best_gain(self):
        cards = [MillCard(WHEAT, 1, 500, 32000), MillCard(TOMATO, 1, 500, 457), MillCard(CORN, 1, 500, 9055)]
        plan = mill_plan(cards, rows=3, target=100, keep=100)
        # 红茄酱 gains 24 a flour, 玉米粉 6, 金麦面粉 3
        assert [(c.recipe.cn, n) for c, n in plan] == [('红茄酱', 100), ('红茄酱', 19), ('玉米粉', 100)]

    def test_blocked(self):
        # 金麦 the cooking pot is short of is never ground
        plan = mill_plan(self.cards[:1], rows=4, target=100, keep=100, blocked={400101})
        assert plan == []

    def test_per_item_target_and_keep(self):
        plan = mill_plan(self.cards[:2], rows=4, target={1400101: 30, 1400201: 0}, keep={400101: 5224, 400201: 0},
                         filler=False)
        assert [(c.recipe.cn, n) for c, n in plan] == [('金麦面粉', 30)]

    def test_live_run(self):
        # 12-17 live: 2200 satiety, the kibo eat 1200 until the next feed (feed target 1800 less its 600 production
        # buffer): 1000 flours allowed, the four rows of 100 take the first cards
        plan = mill_plan(self.cards, rows=4, target=100, keep=100, satiety=1000)
        assert [n for _, n in plan] == [100] * 4

    def test_crop_short(self):
        # 12-17 live: only 派派 lacks crops (24 owned, 100 flours + 100 kept); 9970 玉米 held back by satiety is not
        # short of crops
        cards = self.cards[:4] + [MillCard(CORN, 1, 0, 9970), MillCard(PEPE, 1, 0, 24)]
        flours = {c.flour: 100 for c in cards}
        crops = {c.crop: 100 for c in cards}
        assert mill_crop_short(cards, flours, crops) == {('common_item', 401001): 376}
        assert mill_crop_short(cards, flours, crops, blocked={401001}) == {}
        # 新月薯 after its row: 242 left, 100 flours in stock
        assert mill_crop_short([MillCard(POTATO, 1, 100, 242)], {1400201: 100}, {400201: 100}) == {}

    def test_satiety(self):
        plan = mill_plan(self.cards, rows=4, target=100, keep=100, satiety=150)
        assert [n for _, n in plan] == [100, 50]
        assert mill_plan(self.cards, rows=4, target=100, keep=100, satiety=0) == []

    def test_queue_seconds(self):
        plan = [(MillCard(CORN, 1, 0, 0), 100), (MillCard(CORN, 1, 0, 0), 100), (MillCard(CORN, 1, 0, 0), 50)]
        # live: four rows of 100 started on an idle mill, the first one 1 min 22 s left, the others 等待中
        assert mill_queue_seconds([], [82, 60, 60], plan) == 82 + 123
        # rows working before: the time of the recipe, 3 s a flour
        assert mill_queue_seconds([120], [120, 60, 60, 60], plan) == 120 + 750
        assert mill_queue_seconds([300], [300], []) == 300
        assert mill_queue_seconds([], [], []) == 0


class TestCard:
    def test_card(self):
        main = HomeMill(Config('template'), device=ScreenshotDevice(frame('mill_card_corn')))
        assert main.panel_selected(CORN.cn)
        assert main.panel_idle_rows() == 4
        assert main.panel_finish_times() == []
        assert main.panel_quantity_row()
        assert OCR_PANEL_STOCK.ocr_single_line(main.device.image) == 0
        assert main.panel_materials([3]) == [(9055, 3)]
        assert card_quality(OCR_PANEL_NAME.ocr_single_line(main.device.image)) == 1

    def test_full_queue(self, monkeypatch):
        main = HomeMill(Config('template'), device=ScreenshotDevice(frame('mill_card_corn')))
        monkeypatch.setattr(main, 'mill_open', lambda: True)
        monkeypatch.setattr(main, 'panel_idle_rows', lambda: 0)
        # Back when the queue is done, not at once for finished rows the game does not give
        for finish, more in (([0, 30, 90, 150], True), ([0, 0, 0, 0], False)):
            monkeypatch.setattr(main, 'panel_finish_times', lambda: finish)
            assert main.mill() == finish
            assert main.mill_more is more

    def test_guide_goes_by_the_name_of_the_card(self, monkeypatch):
        # the switch does not turn over: 优先低品质食材 stays, the name says the crop is plain
        main = HomeMill(Config('template'), device=ScreenshotDevice(frame('mill_card_corn')))
        asked = []
        monkeypatch.setattr(main, 'panel_select', lambda name, grid=True: True)
        monkeypatch.setattr(main, 'panel_quality_preference', lambda high: asked.append(high) or False)
        monkeypatch.setattr(main, 'panel_card', lambda needs: (0, [(9055, 3)]))
        monkeypatch.setattr(main, 'panel_is_locked', lambda: False)
        card = main.mill_card(TOMATO, guide=True)
        assert card.quality == 1 and card.owned == 9055 and asked == [True]
        # plain crops are for 红茄酱 and 派派粉 only
        assert main.mill_card(PEPE, guide=True) is not None
        assert main.mill_card(CORN, guide=True) is None


class GuideMill:
    """
    The mill of the guide over a stock: star -> crops of each flour. The card shows the best or the lowest star that
    makes one, a started row takes its crops.
    """

    def __init__(self, monkeypatch, crops, flours=None, satiety=3500, needs=(), plain=False):
        # plain flour in stock
        self.flours = flours or {}
        self.crops = {recipe: dict(stars) for recipe, stars in crops.items()}
        self.ground = []
        self.cards = []
        self.selected = None
        self.amount = 0
        self.main = main = HomeMill(Config('template'), device=ScreenshotDevice(frame('mill_card_corn')))
        main.hub_satiety = (satiety, 10000)
        monkeypatch.setattr(main.device, 'screenshot', lambda: main.device.image)
        monkeypatch.setattr(mill, 'home_coin_guide', lambda config: True)
        monkeypatch.setattr(mill, 'home_plain_dishes', lambda config: plain)
        monkeypatch.setattr(mill, 'known_player_level', lambda config, default=0: 60)
        monkeypatch.setattr(mill, 'other_needs', lambda config: set(needs))
        for name, value in {
            'mill_open': lambda: True, 'panel_finish_times': lambda: [], 'panel_idle_rows': lambda: 4,
            'feed_target': lambda: 0, 'mill_card': self.card, 'panel_quantity_min': lambda: True,
            'panel_set_quantity': self.quantity, 'panel_start': self.start}.items():
            monkeypatch.setattr(main, name, value)

    def card(self, recipe, guide=False, high=True):
        stars = [star for star, owned in self.crops.get(recipe, {}).items() if owned >= 3]
        if not stars:
            return None
        star = max(stars) if high else min(stars)
        self.cards.append((recipe.cn, star))
        if star == 1 and recipe.outputs[0] not in self.main.mill_plain_flours():
            return None
        self.selected = recipe, star
        stock = self.flours.get(recipe, 0) if star == 1 else 0
        return MillCard(recipe, star, stock, self.crops[recipe][star], high=high)

    def quantity(self, n):
        self.amount = n
        return True

    def start(self, retry=True):
        recipe, star = self.selected
        self.crops[recipe][star] -= 3 * self.amount
        if star == 1:
            self.flours[recipe] = self.flours.get(recipe, 0) + self.amount
        self.ground.append((recipe.cn, star, self.amount))
        return True


class TestGuideStars:
    # the stock of 12-23 19:42: ★5 at the reserve of 100 each star keeps, thousands of plain crops behind it
    STOCK = {WHEAT: {5: 116, 1: 6385}, POTATO: {5: 8, 1: 2000}, PEPPER: {4: 49, 1: 900}, TOMATO: {4: 78, 1: 1769},
             CORN: {5: 112, 1: 1858}, PEPE: {5: 31, 1: 3128}}

    def test_plain_crops_behind_a_kept_star(self, monkeypatch):
        sim = GuideMill(monkeypatch, self.STOCK, flours={TOMATO: 111})
        sim.main.mill()
        # ★5 above its reserve first, then the plain flour there is less of; the others stay at their best star
        first = [('金麦面粉', 5, 5), ('玉米粉', 5, 4)]
        assert sim.ground == first + [('派派粉', 1, 100)] * 2
        assert sim.crops[PEPE] == {5: 31, 1: 2528}
        # the backlog waits for the next visit of Home
        assert sim.main.mill_more is False
        sim.main.mill()
        assert sim.ground[4:] == [('红茄酱', 1, 100)] * 4
        assert sim.crops[TOMATO] == {4: 78, 1: 569}
        assert sim.crops[WHEAT] == {5: 101, 1: 6385}

    def test_every_star_keeps_the_reserve(self, monkeypatch):
        sim = GuideMill(monkeypatch, {TOMATO: {4: 78, 1: 250}, PEPE: {5: 100, 1: 101}})
        sim.main.mill()
        assert sim.ground == [('红茄酱', 1, 50)]
        assert sim.crops == {TOMATO: {4: 78, 1: 100}, PEPE: {5: 100, 1: 101}}

    def test_best_star_with_some_to_spare_goes_first(self, monkeypatch):
        sim = GuideMill(monkeypatch, {PEPE: {5: 142, 1: 3128}})
        sim.main.mill()
        assert sim.ground == [('派派粉', 5, 14)]
        # one look more a flour only when it is needed
        assert sim.cards == [('派派粉', 5)] * 2

    def test_plain_crops_of_the_other_flours_stay(self, monkeypatch):
        sim = GuideMill(monkeypatch, {WHEAT: {5: 100, 1: 6385}, CORN: {5: 85, 1: 1858}, POTATO: {1: 2000}})
        sim.main.mill()
        assert sim.ground == []
        assert ('金麦面粉', 1) not in sim.cards

    def test_crop_something_is_short_of(self, monkeypatch):
        # 401001: plain 派派, 400504: 红茄 of ★4
        sim = GuideMill(monkeypatch, {TOMATO: {4: 400, 1: 400}, PEPE: {5: 31, 1: 3128}}, needs=(401001, 400504))
        sim.main.mill()
        assert sim.ground == [('红茄酱', 1, 100)]
        assert sim.crops[PEPE] == {5: 31, 1: 3128}

    def test_plain_dishes(self, monkeypatch):
        # the setting: every plain crop, the flour for the fewest dishes first, 玉米粉 and 金麦面粉 are there already
        flours = {CORN: 3554, WHEAT: 1251, POTATO: 147, PEPPER: 120, TOMATO: 119}
        sim = GuideMill(monkeypatch, {**self.STOCK, WHEAT: {5: 100, 1: 6385}, CORN: {5: 100, 1: 1858}},
                        flours=dict(flours), plain=True)
        for _ in range(4):
            sim.main.mill()
        assert [row[0] for row in sim.ground[:4]] == ['派派粉'] * 4
        assert {star for _, star, _ in sim.ground} == {1}
        assert sim.flours[CORN] == flours[CORN] and sim.flours[WHEAT] == flours[WHEAT]
        # no more than 100 of each dish take
        assert sim.flours[PEPE] == sim.flours[TOMATO] == sim.flours[POTATO] == 400
        assert sim.flours[PEPPER] == 200

    @pytest.mark.parametrize('pot, kept', [(0, 100), (300, 300)])
    def test_plain_wheat_is_kept_for_the_biscuits(self, monkeypatch, pot, kept):
        # the pot cooks only of what is above HomeCook.MaterialReserve
        sim = GuideMill(monkeypatch, {WHEAT: {1: 900}}, plain=True)
        monkeypatch.setattr(sim.main.config, 'cross_get', lambda task, group, arg, default=None: {
            'MaterialReserve': pot, 'TargetStock': 20}.get(arg, default))
        monkeypatch.setattr(sim.main, 'feed_target', lambda: 2750)
        food = HomeFood.find(HomeCooking.find(GUIDE_BISCUIT).variants[0][2]).pet_satiety
        biscuits = max(20, math.ceil(2 * 2750 / food))
        sim.main.mill()
        assert sim.crops[WHEAT][1] == 900 - (900 - kept - 4 * biscuits) // 3 * 3

    def test_satiety_is_the_limit(self, monkeypatch):
        sim = GuideMill(monkeypatch, self.STOCK, satiety=120)
        sim.main.mill()
        assert sum(n for _, _, n in sim.ground) == 120

    def test_ground_at_the_star_planned(self, monkeypatch):
        # the row is opened with the preference its card was read with, not with the best star again
        sim = GuideMill(monkeypatch, {PEPE: {5: 31, 1: 3128}})
        asked = []
        card = sim.card
        monkeypatch.setattr(sim.main, 'mill_card', lambda recipe, guide=False, high=True: (
            asked.append((recipe, high)) or card(recipe, guide=guide, high=high)))
        sim.main.mill()
        assert [high for recipe, high in asked if recipe is PEPE] == [True, False] + [False] * 4
        assert sim.ground == [('派派粉', 1, 100)] * 4
