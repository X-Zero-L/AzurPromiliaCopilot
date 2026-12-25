import os

import pytest
from alasio.base.image.imfile import image_load

from module.config.config import Config
from tasks.grow import wear
from tasks.grow.gear import GEAR_SLOT_IDS
from tasks.grow.grow import Grow
from tasks.grow.keywords import Gear
from tasks.grow.wear import (
    GearOffer, REPLACE_LIST, cell_is_gear, cell_rarity, cell_worn, gear_icons, replace_cells, replace_page, wear_picks)
from tasks.planner.gear import GearPlan
from tasks.planner.model import GearState
from tests.jp_util import jp  # noqa: F401
from tests.sim import SimDevice

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# 头饰: 截岳力 +0 史诗 is the first loose one, one more is worn
SHORT = 'planner/gear_replace_short.webp'
JP_HEAD, JP_HAND = 'planner/jp_replace_swap.webp', 'planner/jp_replace_tab_HAND.webp'


def frame(name):
    return image_load(os.path.join(ROOT, 'collection', name))


def named(cn):
    return Gear.find(cn)


class TestList:
    def test_every_piece_has_a_picture(self):
        assert sum(len(gear_icons(slot)) for slot in GEAR_SLOT_IDS) == len(Gear.instances) == 147

    @pytest.mark.parametrize('name, pieces', [
        (SHORT, [('望月之芳', 1), ('断空印记', 1), ('截岳力', 1), ('截岳力', 0), ('卓行先锋耳饰', 1),
                 ('历战勇士耳饰', 0)]),
        (JP_HEAD, [('朝雾蒸', 1), ('树海同契', 1), ('翠华响', 1), ('裂隙', 0), ('赤焰融星', 0), ('望月之芳', 0),
                   ('激流', 0), ('断空印记', 0), ('激流', 0)]),
        (JP_HAND, [('云霞涌', 1), ('青藤礼赞', 1), ('琉璃卷云', 1), ('碎雪之晶', 0), ('寒日照', 0), ('火华之绽', 0),
                   ('青流华', 0), ('汹潮', 0), ('鸣霆余烬', 0)]),
    ])
    def test_cells(self, name, pieces):
        image = frame(name)
        cells = replace_cells(image)
        assert len(cells) == 12
        for cell, (cn, worn) in zip(cells, pieces):
            assert cell_is_gear(image, cell, named(cn)), cn
            assert cell_worn(image, cell) == bool(worn), cn
            # The first one is selected, its frame shines over the color
            assert cell_rarity(image, cell) == (None if cell == cells[0] and name != JP_HEAD else named(cn).rarity) \
                or name == JP_HEAD and cell == cells[1]

    def test_page(self):
        image = frame(SHORT)
        offers, drawn, more = replace_page(image, named('截岳力'))
        # 4th cell; the one before it has a portrait. The page ends with pieces of a lower rarity
        assert [(o.level, o.quality) for o in offers] == [(0, 4)] and drawn and not more
        x1, y1, x2, y2 = offers[0].button.area
        assert ((x1 + x2) // 2, (y1 + y2) // 2) == (158, 298)
        # Worn by others only, not there, and more of its rarity may follow
        assert replace_page(image, named('断空印记')) == ([], True, False)
        assert replace_page(image, named('裂隙')) == ([], True, False)
        assert replace_page(image, named('巡林者耳饰'))[2] is True
        offers, _, more = replace_page(frame(JP_HAND), named('青流华'))
        assert [o.level for o in offers] == [8, 0] and more
        assert offers[0].quality == offers[1].quality == 4

    def test_not_drawn(self):
        # The cells come before their pictures: not the same as not there
        image = frame(SHORT).copy()
        image[266:306, 128:190] = image[180, 114]
        assert replace_page(image, named('截岳力')) == ([], False, False)


def offers(*pieces):
    return {named(cn).slot: GearOffer(named(cn).id, level, 3, None) for cn, level in pieces}


def worn(*pieces):
    return tuple(GearState(named(cn).slot, named(cn).id, level, 3) for cn, level in pieces)


class TestPicks:
    """源千代 in the squad of 12-25: 燃铁之响 and four of 行旅磨锋 worn, 藏锋破势 planned"""
    PLAN = GearPlan(pieces={named(cn).slot: named(cn) for cn in (
        '暗华缭乱', '勇者的锐意', '勇者的篇章', '彼岸之影', '散月之华')}, set=9, game_set=9, weapons=(1468011,))
    WORN = (('燃铁之响', 8), ('未竟的征途', 5), ('未尽的荒路', 5), ('激流', 9), ('汹潮', 12))
    NEW = (('暗华缭乱', 0), ('勇者的锐意', 0), ('勇者的篇章', 0), ('彼岸之影', 0), ('散月之华', 0))

    def test_whole_set(self):
        assert wear_picks(worn(*self.WORN), self.PLAN, offers(*self.NEW)) == [1, 2, 3, 4, 5]

    def test_set_effect_kept(self):
        # One of the new set breaks up four of the old for nothing, two bring 2 + 2 for the 4
        assert wear_picks(worn(*self.WORN), self.PLAN, offers(*self.NEW[:2])) == [1]
        assert wear_picks(worn(*self.WORN), self.PLAN, offers(*self.NEW[:3])) == [1, 2, 3]
        # Of three only two: 3 + 1 is one effect of two
        assert wear_picks(worn(*self.WORN), self.PLAN, offers(*self.NEW[1:4])) == [2, 3]
        # Nothing worn: whatever there is
        assert wear_picks((), self.PLAN, offers(self.NEW[4])) == [5]

    def test_planned_set_with_a_higher_level(self):
        plan = GearPlan(pieces={5: named('散月之华')}, set=9, game_set=11, weapons=())
        assert wear_picks(worn(('汹潮', 12)), plan, offers(('散月之华', 0))) == []
        assert wear_picks(worn(('汹潮', 0)), plan, offers(('散月之华', 0))) == [5]


class WearSim(SimDevice):
    """装备替换 of 头饰: a tap on the 4th cell shows 截岳力 with 替换, which puts it on or asks"""
    asks = stays = selected = on = asking = False

    def __init__(self, clock):
        self.list, self.popup = frame(SHORT), frame('base/popup_confirm.webp')
        self.offer = self.list.copy()
        self.offer[640:700, 900:1080] = frame('planner/soul_replace_empty.webp')[640:700, 900:1080]
        super().__init__(clock)

    def render(self):
        return self.popup if self.asking else self.offer if self.selected and not self.on else self.list

    def on_click(self, button):
        if button.name == 'REPLACE_CELL':
            assert button.area == (133, 273, 183, 323)
            self.selected = True
        elif button.name == 'REPLACE_EQUIP':
            self.asking = self.asks
            self.on = not self.asks and not self.stays
        elif button.name == 'POPUP_CANCEL':
            self.asking = False


@pytest.fixture
def main(clock, monkeypatch):
    main = Grow(Config('template'), device=WearSim(clock))
    monkeypatch.setattr(main.config.Grow, 'GearEquip', 'plan')
    ring, plan = named('截岳力'), GearPlan(pieces={4: named('截岳力')}, set=1)
    monkeypatch.setattr(wear, 'gear_plan', lambda name, squad, level: plan)
    monkeypatch.setattr(main, 'grow_gear_read', lambda rows: {0: ('源千代', worn(('望月之芳', 1)))})
    monkeypatch.setattr(main, 'gear_title_read', lambda: (ring.cn, 0) if main.device.selected else ('望月之芳', 1))
    main.opened = []
    monkeypatch.setattr(main, 'character_show', main.opened.append)
    monkeypatch.setattr(main, 'soul_replace_open', lambda: True)
    monkeypatch.setattr(main, 'gear_leave', lambda: main.opened.append('left'))
    main.gear_pages = {0: {4: main.device.list}}
    return main


class TestWear:
    def test_put_on(self, main):
        assert main.grow_gear_wear([0], 60) == {}
        assert [(p.gear, p.level, p.quality) for p in main.gear_worn[0]] == [(named('截岳力').id, 0, 4)]
        assert main.raised == {0} and main.opened == [0, 'left']
        assert [c.name for c in main.device.clicks] == ['REPLACE_CELL', 'REPLACE_EQUIP']

    def test_only_noted(self, main, monkeypatch):
        # The default: nothing is opened for it
        monkeypatch.setattr(main.config.Grow, 'GearEquip', 'empty')
        assert main.grow_gear_wear([0], 60) == {'源千代': ['截岳力']}
        assert main.opened == [] and main.device.clicks == []

    def test_question(self, main):
        main.device.asks = True
        assert main.grow_gear_wear([0], 60) == {'源千代': ['截岳力']}
        names = [c.name for c in main.device.clicks]
        assert 'POPUP_CONFIRM' not in names and names.count('REPLACE_EQUIP') == 1
        assert not main.gear_worn and main.opened == [0, 'left']

    def test_not_taken(self, main):
        main.device.stays = True
        assert main.grow_gear_wear([0], 60) == {'源千代': ['截岳力']}
        assert [c.name for c in main.device.clicks].count('REPLACE_EQUIP') == wear.WEAR_PRESSES

    def test_not_in_the_bag(self, main, monkeypatch):
        # The page seen before says it all: 裂隙 is not there, and what follows has a lower rarity
        monkeypatch.setattr(wear, 'gear_plan', lambda *args: GearPlan(pieces={4: named('裂隙')}))
        assert main.grow_gear_wear([0], 60) == {}
        assert main.opened == []


class ListSim(SimDevice):
    """Two pages of 手饰, the wanted one on the second"""
    page = 0

    def __init__(self, clock):
        first = frame(JP_HAND)
        second = first.copy()
        x1, y1, x2, y2 = REPLACE_LIST.area
        # The first page without its loose 汹潮
        first[366:474, 215:328] = first[366:474, 328:441]
        self.pages = [first, second]
        super().__init__(clock)

    def render(self):
        return self.pages[self.page]

    def on_drag(self, p1, p2):
        self.page = min(max(self.page + (1 if p2[1] < p1[1] else -1), 0), 1)


@pytest.mark.usefixtures('jp')
def test_scrolled(clock):
    main = Grow(Config('template'), device=ListSim(clock))
    offer = main.gear_offer_find(named('汹潮'))
    assert main.device.page == 1 and offer.level == 0
    # Not there: to the end of the list, that is where a drag moves nothing
    main.device.page = 0
    main.device.drags.clear()
    assert main.gear_offer_find(named('历战勇士之戒')) is None
    assert len(main.device.drags) == 2
