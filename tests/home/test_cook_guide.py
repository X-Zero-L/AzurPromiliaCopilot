from types import SimpleNamespace

import pytest

from tasks.home import cook as cook_mod
from tasks.home.cook import COOKING_POT_ID as POT, GUIDE_BISCUIT, GUIDE_GOLD_DISHES, KITCHEN_ID as KITCHEN
from tasks.home.home import HomeCook
from tasks.home.keywords import HomeCooking
from tasks.home.panel import DISH_QUALITIES, PANEL_ROWS


class Kitchen(HomeCook):
    """
    The pot and the kitchen of 家园币攻略模式 without their pictures: rows in use, the bag, the buildings opened. A
    batch takes the biscuits missing, or two dishes as long as the bag has any.
    """

    def __init__(self, stock=0, wheat=4000, dishes=0, busy=None, biscuits=None, pot=True):
        self.config = SimpleNamespace(HomeCook=SimpleNamespace(TargetStock=20))
        # 3672 of satiety for a feed: 147 biscuits for two on an empty table
        self.hub_satiety = (0, 30700)
        self.stock, self.wheat = stock, wheat
        self.dishes = dict.fromkeys(GUIDE_GOLD_DISHES, dishes)
        self.busy = {POT: 0, KITCHEN: 0, **(busy or {})}
        self.biscuits = {POT: 0, KITCHEN: 0, **(biscuits or {})}
        self.pot = pot
        self.opened = []
        self.batches = []

    def feed_target(self):
        return 3672

    def cook_is_absent(self, building_id):
        return building_id == POT and not self.pot

    def cook_open(self, building_id=None):
        if self.cook_is_absent(building_id):
            return False
        self.opened.append(building_id)
        return True

    def panel_collect(self):
        return 0

    def panel_idle_rows(self):
        return PANEL_ROWS - self.busy[self.opened[-1]]

    def panel_finish_times(self):
        return [600] * self.busy[self.opened[-1]]

    def cook_guide_queued_biscuits(self):
        return self.biscuits[self.opened[-1]]

    def cook_guide_batch(self, recipe, target=None):
        if recipe.id == GUIDE_BISCUIT:
            batch = min(100, self.wheat // 4, target - self.stock)
            if batch <= 0:
                self.cook_settled = True
                return 0
            name = 'biscuit'
        else:
            batch = min(2, self.dishes[recipe.id])
            if batch <= 0:
                return 0
            self.dishes[recipe.id] -= batch
            name = recipe.id
        self.busy[self.opened[-1]] += 1
        self.batches.append((self.opened[-1], name, batch))
        return batch


class TestCookGuide:
    @pytest.fixture(autouse=True)
    def account(self, monkeypatch):
        monkeypatch.setattr(cook_mod, 'home_arg', lambda config, group, arg, default=None: True)
        monkeypatch.setattr(cook_mod, 'known_player_level', lambda config, default=0: 60)
        monkeypatch.setattr(cook_mod, 'needs_save', lambda *args: None)

    def test_each_building_once(self):
        # production 12-25: the kitchen was opened to count its biscuits and again for its dishes, 81 s
        main = Kitchen(dishes=2)
        started, finish = main.cook_guide()
        first, second = GUIDE_GOLD_DISHES
        assert main.opened == [KITCHEN, POT]
        assert main.batches == [(KITCHEN, first, 2), (KITCHEN, second, 2), (POT, 'biscuit', 100)]
        assert started == 104 and len(finish) == 3

    @pytest.mark.parametrize('bag', [{'stock': 200}, {'wheat': 3}])
    def test_nothing_to_cook(self, bag):
        # enough in the bag, or no wheat: that is no different in the kitchen
        main = Kitchen(**bag)
        assert main.cook_guide() == (0, [])
        assert main.opened == [KITCHEN, POT]

    def test_queued_in_the_kitchen(self):
        main = Kitchen(biscuits={KITCHEN: 150})
        assert main.cook_guide() == (0, [])
        assert main.opened == [KITCHEN]
        main = Kitchen(biscuits={KITCHEN: 100})
        main.cook_guide()
        assert main.batches == [(POT, 'biscuit', 47)]

    def test_pot_is_full(self):
        # the row that waited for it takes the biscuits
        main = Kitchen(dishes=20, busy={POT: 4})
        main.cook_guide()
        assert main.opened == [KITCHEN, POT, KITCHEN]
        assert [name for _, name, _ in main.batches] == [
            GUIDE_GOLD_DISHES[0], GUIDE_GOLD_DISHES[1], GUIDE_GOLD_DISHES[0], 'biscuit']

    def test_row_not_needed(self):
        # the pot took the biscuits, the dishes go on in turn
        main = Kitchen(dishes=20)
        main.cook_guide()
        assert main.opened == [KITCHEN, POT, KITCHEN]
        assert [name for building, name, _ in main.batches if building == KITCHEN] == list(GUIDE_GOLD_DISHES) * 2

    def test_no_pot(self):
        main = Kitchen(dishes=2, pot=False)
        main.cook_guide()
        assert main.opened == [KITCHEN]
        assert [name for _, name, _ in main.batches] == ['biscuit', *GUIDE_GOLD_DISHES]


class Card(HomeCook):
    """One dish: what the bag has of its ingredients at the best stars and at the lowest, the star each makes"""

    def __init__(self, best, lowest):
        self.config = SimpleNamespace(HomeCook=SimpleNamespace(MaterialReserve=0))
        self.cards = {True: best, False: lowest}
        self.high = False
        self.amount = 0
        self.started = []
        self.device = SimpleNamespace(image=self)

    def cook_select(self, name):
        return True

    def panel_is_locked(self):
        return False

    def panel_quality_preference(self, high):
        self.high = high
        return True

    def panel_card(self, needs, quantity=True):
        return 0, [(owned, need) for owned, need in zip(self.cards[self.high][1], needs)]

    def panel_material_stars(self, count):
        return [0] * count

    def panel_set_quantity(self, n):
        self.amount = n
        return True

    def panel_start(self, retry=True):
        self.started.append((self.cards[self.high][0], self.amount))
        return True


class TestPlainDishes:
    # 金麦腿扒千层: 4 派派粉, 6 金麦面粉, 4 新月薯泥, 1 新鲜的兽肉
    @pytest.mark.parametrize('best, lowest, plain, started', [
        # the author's rule: two stars at least
        ((1, (100, 1251, 147, 5452)), (1, (100, 1251, 147, 5452)), False, []),
        ((1, (100, 1251, 147, 5452)), (1, (100, 1251, 147, 5452)), True, [(1, 25)]),
        # the better dish goes first, whatever the setting
        ((2, (100, 22, 147, 5452)), (1, (100, 1251, 147, 5452)), False, [(2, 3)]),
        ((2, (100, 22, 147, 5452)), (1, (100, 1251, 147, 5452)), True, [(2, 3)]),
        # its 金麦面粉 is used up
        ((2, (100, 4, 147, 5452)), (1, (100, 1251, 147, 5452)), False, []),
        ((2, (100, 4, 147, 5452)), (1, (100, 1251, 147, 5452)), True, [(1, 25)]),
        ((1, (3, 1251, 147, 5452)), (1, (3, 1251, 147, 5452)), True, []),
    ])
    def test_dish(self, monkeypatch, best, lowest, plain, started):
        main = Card(best, lowest)
        monkeypatch.setattr(cook_mod, 'home_plain_dishes', lambda config: plain)
        monkeypatch.setattr(cook_mod.OCR_PANEL_NAME, 'ocr_single_line',
                            lambda card: DISH_QUALITIES[card.cards[card.high][0] - 1] + '金麦腿扒千层')
        assert main.cook_guide_batch(HomeCooking.find(GUIDE_GOLD_DISHES[0])) == sum(n for _, n in started)
        assert main.started == started
