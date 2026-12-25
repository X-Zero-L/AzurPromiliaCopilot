import os
from dataclasses import asdict

import numpy as np
import pytest
from alasio.base.image.imfile import image_load

from module.config.config import Config
from tasks.grow import wear
from tasks.grow.character import Stats
from tasks.grow.gear import GEAR_SLOT_IDS
from tasks.grow.grow import Grow
from tasks.grow.keywords import Gear
from tasks.grow.wear import (
    REPLACE_LIST, cell_is_gear, cell_rarity, cell_worn, gear_icons, gear_same, gear_text, gear_wanted, replace_cells,
    replace_page)
from tasks.planner.gear import GearPlan
from tasks.planner.gear_value import Choice, Move, Outlook
from tasks.planner.model import UNI, GearState
from tests.jp_util import jp  # noqa: F401
from tests.sim import GuardDevice

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# 头饰: 截岳力 +0 史诗 is the first loose one, one more is worn
SHORT = 'planner/gear_replace_short.webp'
JP_HEAD, JP_HAND = 'planner/jp_replace_swap.webp', 'planner/jp_replace_tab_HAND.webp'


def frame(name):
    return image_load(os.path.join(ROOT, 'collection', name))


def named(cn):
    return Gear.find(cn)


def piece(cn, level=0, quality=3):
    return GearState(named(cn).slot, named(cn).id, level, quality)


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
        offers, drawn, below = replace_page(image, [named('截岳力')])
        # 4th cell; the one before it has a portrait. The page ends with pieces of a lower rarity
        assert [offer.piece for offer in offers] == [piece('截岳力', 0, 4)] and drawn and below == 2
        assert offers[0].cell == (158, 298) and offers[0].button.area == (133, 273, 183, 323)
        # Worn by others only, and not there
        assert replace_page(image, [named('断空印记'), named('裂隙')]) == ([], True, 2)
        offers, _, below = replace_page(frame(JP_HAND), [named('青流华')])
        assert [offer.piece for offer in offers] == [piece('青流华', 8, 4), piece('青流华', 0, 4)] and below == 3

    def test_not_drawn(self):
        # The cells come before their pictures: not the same as not there
        image = frame(SHORT).copy()
        image[266:306, 128:190] = image[180, 114]
        assert replace_page(image, [named('截岳力')]) == ([], False, 2)


class TestWanted:
    def test_wanted(self):
        plan = GearPlan(pieces={1: named('无瑕重刃'), 4: named('负岳之印'), 5: named('磐途遗痕')}, set=11)
        wanted = gear_wanted([((piece('汹潮', 12), piece('负岳之印')), plan),
                              ((), GearPlan(pieces={5: named('散月之华')}, set=9))])
        # The 负岳之印 of the plan is worn. A weapon has no set
        assert list(wanted) == [1, 5] and wanted[1] == ([named('无瑕重刃')], [])
        names, others = wanted[5]
        assert names == [named('磐途遗痕'), named('散月之华')]
        assert named('汹潮') in others and not set(names) & set(others) and {g.set for g in others} <= {9, 11}

    def test_texts(self):
        assert gear_text(piece('汹潮', 12)) == '汹潮 +12 精良' and gear_text(piece('汹潮', 0, 0)) == '汹潮 +0'
        assert gear_text(None) == gear_text(GearState(5, 0)) == 'nothing'
        assert gear_same(piece('汹潮', 3), piece('汹潮', 3, 0)) and not gear_same(piece('汹潮', 3), piece('汹潮', 3, 4))


RING, WORN = piece('截岳力', 0, 4), piece('望月之芳', 1)


class WearSim(GuardDevice):
    """装备替换 of 头饰: a tap on the 4th cell shows 截岳力 with 替换, which puts it on or asks"""
    # What goes wrong: a question, 替换 does nothing, the tap does nothing, somebody took it since
    asks = stays = dead = taken = False
    selected = on = asking = False
    # Screenshots the button 卸下 of the piece before stays after the tap
    late = 0

    def __init__(self, clock):
        self.list, self.popup = frame(SHORT), frame('base/popup_confirm.webp')
        self.offer = self.list.copy()
        self.offer[640:700, 900:1080] = frame('planner/soul_replace_empty.webp')[640:700, 900:1080]
        super().__init__(clock)

    def render(self):
        if self.asking:
            return self.popup
        if self.selected and self.late:
            self.late -= 1
            return self.list
        if not self.selected or self.on:
            return self.list
        if self.taken:
            # The portrait of the first cell on the 4th
            image = self.offer.copy()
            image[331:353, 184:203] = image[211:233, 184:203]
            return image
        return self.offer

    def on_click(self, button):
        if button.name == 'REPLACE_CELL':
            assert button.area == (133, 273, 183, 323)
            self.selected = not self.dead
        elif button.name == 'REPLACE_EQUIP':
            self.asking = self.asks
            self.on = not self.asks and not self.stays
        elif button.name == 'POPUP_CANCEL':
            self.asking = False


def choices(better):
    """A gear_choices() that takes the first loose piece, or would not"""
    def gear_choices(wearers, loose, stock, guide=True):
        return [Choice(moves=(Move(0, own),), levels=(3,), outlook=Outlook(1.2 if better else 0.9, {'源千代': 0.95}))
                for own in loose[:1]]
    return gear_choices


@pytest.fixture
def main(clock, monkeypatch):
    main = Grow(Config('template'), device=WearSim(clock))
    monkeypatch.setattr(main.config.Grow, 'GearEquip', 'plan')
    plan = GearPlan(pieces={4: named('截岳力')}, set=1)
    monkeypatch.setattr(wear, 'gear_plan', lambda name, squad, level: plan)
    monkeypatch.setattr(wear, 'gear_choices', choices(better=True))
    monkeypatch.setattr(wear, 'next_choice', lambda wearers, loose: None)
    monkeypatch.setattr(main, 'grow_gear_read', lambda rows: {0: ('源千代', (WORN,))})
    monkeypatch.setattr(main, 'gear_page_stats', lambda row: Stats(13095, 1866, 355))
    monkeypatch.setattr(main, 'gear_title_read', lambda: ('截岳力', 0) if main.device.selected else ('望月之芳', 1))
    main.opened = []
    monkeypatch.setattr(main, 'character_show', main.opened.append)
    monkeypatch.setattr(main, 'soul_replace_open', lambda: True)
    monkeypatch.setattr(main, 'gear_leave', lambda: main.opened.append('left'))
    main.gear_pages = {0: {4: main.device.list}}
    return main


def clicks(main):
    return [button.name for button in main.device.clicks]


class TestWear:
    def test_put_on(self, main):
        assert main.grow_gear_wear([0], 60) == {}
        assert main.gear_worn[0] == (RING,)
        assert main.raised == {0} and main.opened == [0, 'left']
        assert clicks(main) == ['REPLACE_CELL', 'REPLACE_EQUIP']

    def test_only_noted(self, main, monkeypatch):
        # The default: nothing is opened for it
        monkeypatch.setattr(main.config.Grow, 'GearEquip', 'empty')
        left = main.grow_gear_wear([0], 60)
        assert left['pieces'] == {'源千代': ['截岳力']}
        assert left['better'] == {'damage': 1.2, 'who': '源千代', 'hp': 0.95, 'pieces': ['截岳力']}
        assert main.opened == [] and clicks(main) == []

    def test_weaker(self, main, monkeypatch):
        # Nothing changes, and what the next step lacks is not spent on other gear
        small = 'common_item', 1600031
        monkeypatch.setattr(wear, 'gear_choices', choices(better=False))
        monkeypatch.setattr(wear, 'next_choice', lambda wearers, loose: Choice(
            moves=(Move(0, loose[0]),), levels=(3,), outlook=Outlook(1.1, {'源千代': 1.0})))
        monkeypatch.setattr(main, 'gear_stock', lambda: {small: 4})
        left = main.grow_gear_wear([0], 60)
        assert left['whole']['damage'] == 0.9 and 'better' not in left
        assert left['next']['pieces'] == ['截岳力 +3'] and left['next']['missing'] == {'普通的灵粹': 10}
        # What was never in a bill of the Planner is not known to be missing. Once Grow has told, it is in one
        assert left['next']['unread'] and left['next']['waits'] == {'源千代': [(asdict(RING), 3)]}
        assert 'gear' in main.grow_short
        assert main.opened == [] and clicks(main) == []
        row, slot, kept = main.gear_wait
        assert (row, slot) == (0, 4) and small in kept

    def test_its_turn(self, main, monkeypatch):
        # Only what comes behind the waiting piece leaves its materials alone
        small, raised = ('common_item', 1600031), []
        plan = GearPlan(pieces={1: named('暗华缭乱'), 4: named('彼岸之影')}, set=9, weapons=(named('暗华缭乱').id,))
        monkeypatch.setattr('tasks.grow.grow.gear_plan', lambda name, squad, level: plan)
        monkeypatch.setattr(main, 'grow_gear_read', lambda rows: {
            0: ('源千代', (piece('暗华缭乱'), piece('激流'))), 1: ('兰香子', (piece('汹潮'),))})
        monkeypatch.setattr(main, 'gear_enhance', lambda row, slot, *a, **k: raised.append((row, slot)) or 0)
        main.gear_wait = 0, 4, {small}
        order = [(row, own and own.slot, goal) for row, own, goal in main.grow_gear_plan([0, 1], 60)]
        assert order[:4] == [(0, 1, 8), (0, None, 0), (0, 4, 8), (1, 5, 8)]
        main.grow_gear_guide([0, 1], 60)
        assert raised == [(0, GEAR_SLOT_IDS.index(1))]
        # 尤尼 short: nothing behind it, as with a piece that is worn
        main.gear_wait, main.gear_items_short = (0, 4, {UNI}), set()
        raised.clear()
        main.grow_gear_guide([0, 1], 60)
        assert raised == [(0, GEAR_SLOT_IDS.index(1))]
        # Without one as before
        main.gear_wait, main.gear_items_short = None, set()
        raised.clear()
        main.grow_gear_guide([0, 1], 60)
        assert raised == [(row, GEAR_SLOT_IDS.index(slot)) for row, slot in ((0, 1), (0, 4), (1, 5))]

    def test_member_not_read(self, main, monkeypatch):
        monkeypatch.setattr(main, 'grow_gear_read', lambda rows: {0: ('源千代', (WORN,)), 1: ('末音', None)})
        assert main.grow_gear_wear([0, 1], 60) == {} and main.opened == []
        # Nor one whose name was not read
        monkeypatch.setattr(main, 'grow_gear_read', lambda rows: {0: ('源千代', (WORN,))})
        assert main.grow_gear_wear([0, 1], 60) == {} and main.opened == []

    @pytest.mark.parametrize('wrong, taps, presses', [
        ('asks', 1, 1), ('stays', 1, wear.WEAR_PRESSES), ('dead', wear.CELL_TAPS, 0), ('taken', 1, 0)])
    def test_not_put_on(self, main, wrong, taps, presses):
        setattr(main.device, wrong, True)
        left = main.grow_gear_wear([0], 60)
        # It lies there still, for the next run
        assert left['pieces'] == {'源千代': ['截岳力']} and left['better']
        names = clicks(main)
        assert (names.count('REPLACE_CELL'), names.count('REPLACE_EQUIP')) == (taps, presses)
        assert 'POPUP_CONFIRM' not in names
        assert not main.gear_worn and main.raised == set() and main.opened == [0, 'left']

    def test_slot_not_empty(self, main, monkeypatch):
        # Read as empty before, but the tab opens with a piece that can be taken off
        monkeypatch.setattr(main, 'grow_gear_read', lambda rows: {0: ('源千代', ())})
        assert main.grow_gear_wear([0], 60)['pieces'] and clicks(main) == []

    def test_not_in_the_bag(self, main, monkeypatch):
        # The page seen before says it all: 裂隙 is not there, and what follows has a lower rarity
        monkeypatch.setattr(wear, 'gear_plan', lambda *args: GearPlan(pieces={4: named('裂隙')}))
        assert main.grow_gear_wear([0], 60) == {}
        assert main.opened == []

    def test_all_or_nothing(self, main, monkeypatch):
        # 星临者 is to take what 源千代 takes off. It is refused, so she gets it back
        worn = []

        def put_on(own, old):
            if own == piece('激流', 9) and old == piece('朝雾蒸', 2):
                return False
            worn.append((gear_text(old), gear_text(own)))
            return True

        monkeypatch.setattr(main, 'gear_put_on', put_on)
        wearers = [wear.wearers_of([(row, name, (own,), GearPlan(), Stats(9000, 1300, 300))], [name])[0]
                   for row, name, own in ((0, '源千代', piece('激流', 9)), (2, '星临者', piece('朝雾蒸', 2)))]
        choice = Choice(moves=(Move(0, piece('彼岸之影')), Move(1, piece('激流', 9))), levels=(0, 9))
        assert main.gear_wear_choice(wearers, choice) is False
        assert worn == [('激流 +9 精良', '彼岸之影 +0 精良'), ('彼岸之影 +0 精良', '激流 +9 精良')]
        # What they wear is read again
        assert main.gear_worn == {}
        assert main.opened == [0, 'left', 2, 'left', 0, 'left']

    def test_empty_slot_last(self, main, monkeypatch):
        worn = []
        monkeypatch.setattr(main, 'gear_put_on', lambda own, old: worn.append(own.slot) or True)
        wearer = wear.wearers_of([(0, '源千代', (piece('激流', 9),), GearPlan(), Stats(9000, 1300, 300))], ['源千代'])
        choice = Choice(moves=(Move(0, piece('暗华缭乱')), Move(0, piece('彼岸之影'))), levels=(0, 0))
        assert main.gear_wear_choice(wearer, choice) and worn == [4, 1]
        assert main.gear_worn[0] == (piece('暗华缭乱'), piece('彼岸之影'))

    def test_name_before_the_button(self, main):
        # The name is the new one already, the button still 卸下 of the piece before: not worn yet
        main.device.late = 2
        assert main.gear_put_on(RING, WORN) and clicks(main) == ['REPLACE_CELL', 'REPLACE_EQUIP']


class ListSim(GuardDevice):
    """手饰: two rows of worn ones, `blocks` times five rows of others, then two rows of loose ones"""
    ROW, TOP = 120, 120
    blocks = 1

    def __init__(self, clock, blocks=1):
        x1, self.y1, x2, self.y2 = REPLACE_LIST.area
        self.columns = slice(x1, x2)
        self.page = frame(JP_HAND)
        self.offset = 0

        def row(image, index):
            y = (178, 298, 417, 537)[index] - 58
            return image[y:y + self.ROW, self.columns]

        head, short = frame(JP_HEAD), frame(SHORT)
        others = [row(head, 0), row(head, 1), row(head, 2), row(short, 0), row(short, 1)]
        self.strip = np.concatenate([row(self.page, 0), row(self.page, 1), *others * blocks, row(self.page, 2),
                                     row(self.page, 3)])
        self.end = len(self.strip) - (self.y2 - self.y1)
        super().__init__(clock)

    def render(self):
        image = self.page.copy()
        image[self.y1:self.y2, self.columns] = self.strip[self.offset:self.offset + self.y2 - self.y1]
        return image

    def on_drag(self, p1, p2):
        self.offset = int(np.clip(self.offset + p1[1] - p2[1], 0, self.end))


@pytest.mark.usefixtures('jp')
class TestScrolled:
    def test_to_the_end(self, clock):
        # More drags than the click record of a device allows on a list that stands still
        main = Grow(Config('template'), device=ListSim(clock, blocks=9))
        found = main.gear_offers_find(5, [named('汹潮')], [named('青流华')])
        assert main.device.offset == main.device.end and len(main.device.drags) > 12
        assert sorted((Gear.find(p.gear).cn, p.level) for p in found) == [('汹潮', 0), ('青流华', 0), ('青流华', 8)]

    def test_no_further_than_its_rarity(self, clock):
        main = Grow(Config('template'), device=ListSim(clock))
        # 碎雪之晶 is on the first page. The next one ends with a row of a lower rarity: no more of them behind it
        found = main.gear_offers_find(5, [named('碎雪之晶')])
        assert [p.level for p in found] == [0]
        assert len(main.device.drags) == 1 and main.device.offset < main.device.end

    def test_from_the_top_again(self, clock):
        main = Grow(Config('template'), device=ListSim(clock))
        ring = main.gear_offers_find(5, [named('汹潮')])[0]
        # Seen on the page in sight
        main.device.drags.clear()
        assert main.gear_offer_find(ring).piece == ring and not main.device.drags
        main.device.offset = 0
        first = main.gear_offers_find(5, [named('碎雪之晶')])[0]
        assert main.gear_offer_find(first).cell == (158, 298) and main.device.offset == 0
        main.device.drags.clear()
        assert main.gear_offer_find(ring).piece == ring and main.device.offset > 0
        assert main.gear_offer_find(piece('历战勇士之戒')) is None
