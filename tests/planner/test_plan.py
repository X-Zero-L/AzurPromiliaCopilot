"""
The growth plan from fixtures of the account (the team of 2026-12-04: 涂山小玉 Lv60, 末音 Lv54, the avatar Lv51 at
星识等级 30) and of the stages, without a device.
"""
import json

import pytest

from tasks.dungeon.keywords import DailyDungeon
from tasks.grow.keywords import Gear, GearQuality, GrowLine, RuneBox, RuneRecipe, Soul, TalentRank, TalentRune
from tasks.planner.farm import (
    Source, best_source, closes, daily_sources, eta_text, farm_days, farm_next, fight_difficulty, item_days,
    need_reason, prices, source_of)
from tasks.planner.model import (
    AVATAR, EXP, FRUIT, UNI, CharacterState, GearState, Need, Plan, SoulState, StarState, Targets, allocate,
    auto_order, bill_gear, bill_level, bill_star, character_bill, character_steps, held_covers, item_amount, item_key,
    level_cap, next_level_cap,
    order_needs, plan_needs, soul_target)
from tasks.planner.report import dashboard_values, held_lines
from tasks.planner.stock import stock_scan_items
from tasks.weekly.keywords import WeeklyBoss

ESSENCE = ('common_item', 1600033)


def soul_of(rarity):
    return min((s for s in Soul.instances.values() if s.rarity == rarity), key=lambda s: s.id)


def team():
    """The team as Grow read it on 12-04 after its run, the weakest first"""
    return [
        CharacterState(name=AVATAR, level=51, exp=3720, kibo=50, row=2, hp=5146,
                       soul=SoulState(soul=soul_of(4).id, level=40, exp=0, cap=50)),
        CharacterState(name='末音', level=54, exp=120, kibo=50, row=1, hp=4117,
                       soul=SoulState(soul=soul_of(3).id, level=30, exp=0, cap=50)),
        CharacterState(name='涂山小玉', level=60, exp=0, kibo=50, row=0, hp=4500,
                       soul=SoulState(soul=soul_of(2).id, level=50, exp=0, cap=50)),
    ]


class TestBill:
    def test_caps(self):
        # 星识 30: characters and kibo to Lv60, 61-70 need 星识 40
        assert level_cap(30) == 60
        assert level_cap(25) == 50
        assert next_level_cap(30) == 70
        assert level_cap(30, GrowLine.kibo()) == 60

    def test_level(self):
        # 末音 Lv54 120/6100 -> 60: 6100 + 6400 + 6700 + 7000 + 7300 + 7600 - 120
        assert bill_level(team()[1], 60) == [(EXP, 40980), (UNI, 8196)]
        assert bill_level(team()[0], 60) == [(EXP, 53880), (UNI, 10776)]
        assert bill_level(team()[2], 60) == []

    def test_soul_breakthrough(self):
        soul = soul_of(4)
        # Rank 2 (cap 50) -> 3 (cap 60) costs 12500 尤尼 and needs 星识 30; rank 3 -> 4 needs 星识 40
        assert soul_target(soul, 50, 30) == (60, 12500)
        assert soul_target(soul, 50, 25) == (50, 0)
        assert soul_target(soul, 30, 30) == (60, 10000 + 12500)

    def test_character(self):
        bill = character_bill(team()[1], Targets(), 30)
        assert bill['level'] == [(EXP, 40980), (UNI, 8196)]
        line = soul_of(3).line
        assert bill['soul'][0] == (EXP, line.exp_to(30, 0, 60))
        assert bill['kibo'] == [(FRUIT, GrowLine.kibo().exp_to(50, 0, 60))]
        # The levels 61-70 for later: from the cap of 星识 30 to the one of 星识 40
        assert bill['next'][0] == (EXP, GrowLine.hero().exp_to(60, 0, 70))

    def test_capped_member(self):
        bill = character_bill(team()[2], Targets(), 30)
        assert 'level' not in bill
        # Its 灵子 at 50 / 50 passes to rank 3 at 星识 30
        assert bill['soul'][0] == (EXP, soul_of(2).line.exp_to(50, 0, 60))

    def test_set_level(self):
        bill = character_bill(team()[1], Targets(level=56, soul=False, kibo=False), 30)
        assert bill == {'level': [(EXP, 6100 + 6400 - 120),
                                  (UNI, int((6100 + 6400 - 120) * GrowLine.hero().gold_per_exp))]}

    def test_gold_per_exp_from_data(self):
        assert GrowLine.hero().gold_per_exp == 0.2
        assert GrowLine.kibo().gold_per_exp == 0
        # Kibo levelling asks for no 尤尼 while gold_per_exp is 0
        bill = character_bill(team()[1], Targets(level=54, soul=False, next_cap=False), 30)
        assert bill == {'kibo': [(FRUIT, GrowLine.kibo().exp_to(50, 0, 60))]}

    def test_gear(self):
        ring = Gear.find('卓行先锋之戒')
        armor = Gear.find('见习猎人轻甲')
        state = CharacterState(
            name='末音', level=60, exp=0,
            gear=(
                GearState(slot=5, gear=ring.id, level=0, quality=GearQuality.find('精良').id),
                GearState(slot=2, gear=armor.id, level=0, quality=GearQuality.find('新手').id),
            ),
        )
        got = dict(bill_gear(state))
        expected = {}
        for piece, level in ((ring, 0), (armor, 0)):
            for k, v in piece.cost(level).items():
                expected[k] = expected.get(k, 0) + v
        assert got == expected
        bill = character_bill(state, Targets(soul=False, kibo=False, star=False, next_cap=False), 30)
        assert set(bill) == {'gear'}

    def test_star_and_recipes(self):
        # 末音 at rank 3 (1 rune left in rank 3): Lv50 stops after rank 4; Lv60 enters rank 5 and stops before rank 6
        slotted = (True, True, True, True, False)
        state = CharacterState(name='末音', level=54, exp=0, star=StarState(rank=3, slotted=slotted))
        at_50 = dict(bill_star(state, 50))
        at_60 = dict(bill_star(state, 60))
        at_70 = dict(bill_star(state, 70))
        at_80 = dict(bill_star(state, 80))
        ranks = {r.rank: r for r in TalentRank.of(109001)}
        # Rank 3 5th rune: 蝶影幻梦·烁 (1531014), Rank 3->4 (8000 Uni) + Rank 4 runes + Rank 4->5 (Lv60)
        assert at_50[('common_item', ranks[3].rune_keywords[4].item)] == 1
        assert ('common_item', ranks[5].rune_keywords[0].item) not in at_50
        assert at_60[('common_item', ranks[5].rune_keywords[0].item)] == 1
        assert ('common_item', 1505002) not in at_70  # Rank 6->7 boss mat requires Lv80
        assert ('common_item', ranks[6].rune_keywords[0].item) in at_70
        assert ('common_item', 1505002) in at_80       # Lv80 enters rank 7 via 6->7 breakthrough cost
        assert ('common_item', ranks[7].rune_keywords[0].item) in at_80

        # What the bag has for a rune: selectable RuneBox and RuneRecipe upward craft
        wolf_mid = TalentRune.find('狼神之影·烁')
        wolf_low = TalentRune.find('狼神之影·荧')
        assert RuneRecipe.find(wolf_mid.item).materials == (('common_item', wolf_low.item, 5),)
        box = RuneBox.find('初级星赐启辉礼盒')
        assert ('common_item', wolf_low.item, 1) in box.contents

        needs = [Need(item=('common_item', wolf_mid.item), amount=2, owner='末音', part='star')]
        # Direct 1x 狼神之影·烁 + craft 1x from (3x 荧 + 2x 初级礼盒)
        stock = {('common_item', wolf_mid.item): 1, ('common_item', wolf_low.item): 3, ('common_item', box.id): 2}
        allocate(needs, stock)
        assert needs[0].short == 1 and held_covers(needs, stock)[needs[0].item][0] == 1

        # Incomplete craft materials leave stock untouched for downstream needs
        needs2 = [
            Need(item=('common_item', wolf_mid.item), amount=1, owner='末音', part='star'),
            Need(item=('common_item', wolf_low.item), amount=4, owner='末音', part='star'),
        ]
        allocate(needs2, {('common_item', wolf_low.item): 4})
        assert needs2[0].short == 1
        assert needs2[1].short == 0
        assert held_covers(needs2, {('common_item', wolf_low.item): 4}) == {}

    # 12-25: 铁鬃统御·辉 for two characters, 6 高级首领星赐秘礼 and 6 铁鬃统御·烁 in the bag. What becomes of them is up
    # to BagBox, only the rune itself counts
    @pytest.mark.parametrize('owned, short', [({}, [1, 1]), ({'铁鬃统御·辉': 1}, [0, 1]), ({'铁鬃统御·辉': 2}, [0, 0])])
    def test_cover_only_what_is_there(self, owned, short):
        needs, stock = self.boar(owned)
        allocate(needs, stock)
        assert [n.short for n in needs] == short

    def boar(self, owned):
        stock = {('common_item', TalentRune.find('铁鬃统御·烁').item): 6,
                 ('common_item', RuneBox.find('高级首领星赐秘礼').id): 6}
        stock.update({('common_item', TalentRune.find(name).item): n for name, n in owned.items()})
        item = ('common_item', TalentRune.find('铁鬃统御·辉').item)
        return [Need(item=item, amount=1, owner=owner, part='star') for owner in ('兰香子', AVATAR)], stock

    def test_held_lines(self):
        needs, stock = self.boar({})
        allocate(needs, stock)
        asked = []

        def why(item, ways):
            asked.append((item, [way for way, _, _ in ways]))
            return 'Kept'
        assert held_lines(Plan(needs=needs, stock=stock), why) == [
            '铁鬃统御·辉: 2 could come from the bag, 高级首领星赐秘礼 (1 for one, 6 owned) or 铁鬃统御·烁 '
            '(6 for one, 6 owned). Kept']
        box = 'common_item', RuneBox.find('高级首领星赐秘礼').id
        small = 'common_item', TalentRune.find('铁鬃统御·烁').item
        assert asked == [(needs[0].item, [box, small])]
        # One box and too few smaller runes: promised to one character only
        stock.update({box: 1, small: 5})
        allocate(needs, stock)
        assert held_lines(Plan(needs=needs, stock=stock), why) == [
            '铁鬃统御·辉: 1 could come from the bag, 高级首领星赐秘礼 (1 for one, 1 owned). Kept']
        # Smaller ones only
        stock.update({box: 0, small: 6})
        assert held_lines(Plan(needs=needs, stock=stock), why) == [
            '铁鬃统御·辉: 1 could come from the bag, 铁鬃统御·烁 (6 for one, 6 owned). Kept']
        # Nothing of it there, or nothing short
        assert held_lines(Plan(needs=needs, stock={}), why) == []
        needs, stock = self.boar({'铁鬃统御·辉': 2})
        allocate(needs, stock)
        assert held_lines(Plan(needs=needs, stock=stock), why) == []

    def test_items(self):
        assert item_key(('common_item', 400002, 4)) == EXP
        assert item_amount(('common_item', 400002, 4)) == 8000
        assert item_key(('common_item', 402001, 1)) == FRUIT
        assert item_key(('currency', 2, 15500)) == UNI
        assert item_amount(('currency', 2, 15500)) == 15500


class TestOrder:
    def test_auto_order(self):
        # The weakest first: the lowest level
        assert [s.name for s in auto_order(team()[::-1])] == [AVATAR, '末音', '涂山小玉']

    def test_auto_parts_first(self):
        states = team()
        needs = plan_needs(states, [Targets()] * 3, 30, 'auto', stock={})
        # The levels of the team before any 灵子, the 灵子 before the kibo, the next cap last
        parts = [(n.part, n.owner) for n in needs if n.item == EXP]
        assert parts[:2] == [('level', AVATAR), ('level', '末音')]
        assert parts[2][0] == 'soul'
        assert parts[-1][0] == 'next'
        weights = [n.weight for n in needs]
        assert weights[0] == 1.0
        assert weights == sorted(weights, reverse=True) or all(n.part == 'next' for n in needs if n.weight < 0.01)

    def test_custom_character_first(self):
        needs = plan_needs(team(), [Targets(next_cap=False)] * 3, 30, 'custom', stock={})
        owners = [n.owner for n in needs]
        # One character's whole bill before the next one
        assert owners.index('末音') > max(i for i, o in enumerate(owners) if o == AVATAR)

    def test_allocate(self):
        needs = order_needs([('a', {'level': [(EXP, 1000)]}), ('b', {'level': [(EXP, 3000)]})], 'auto')
        allocate(needs, {EXP: 1500})
        assert [n.short for n in needs] == [0, 2500]


SILVER = DailyDungeon.find('银光闪闪')
CRYSTAL = DailyDungeon.find('结晶萃取')
FORGE = DailyDungeon.find('千锤百炼')


def sources():
    return [source_of(SILVER, 3), source_of(CRYSTAL, 3), source_of(FORGE, 3)]


class TestFarm:
    def test_source(self):
        crystal = sources()[1]
        assert crystal.cost == 30
        assert crystal.drop(EXP) == 10400
        assert crystal.text == '结晶萃取 III'
        # DailyStage.gear & WeeklyStage.rewards from feat-grow-data
        thunder = DailyDungeon.find('苍雷之卫')
        thunder_1 = source_of(thunder, 1)
        assert thunder_1.cost == 40
        assert 1220111 in thunder_1.gear
        boss = source_of(WeeklyBoss.find('暗焰兽'), 3)
        assert boss.cost == 40
        assert boss.drop(('common_item', 1505002)) == 2

    def test_difficulty(self):
        silver = DailyDungeon.find('银光闪闪')
        # 星识 30 opens III (2004#25), not IV (2004#35)
        assert fight_difficulty(silver, 30) == 3
        assert fight_difficulty(silver, 30, 'II') == 2
        assert fight_difficulty(silver, 40) == 4
        # Two difficulties lower after lost fights
        assert fight_difficulty(silver, 30, cap=1) == 1
        assert fight_difficulty(silver, 30, cap=0) is None
        # player_level 0 falls back to difficulty I, while > 0 enforces unlock condition
        boss = DailyDungeon.find('无惧之战砧')
        assert fight_difficulty(boss, 5) is None
        assert fight_difficulty(boss, 0) == 1

    def test_exp_short(self):
        # The account on 12-04: the team needs 94860 exp to Lv60, the bag has 4500
        needs = plan_needs(team(), [Targets(soul=False, kibo=False, next_cap=False)] * 3, 30, 'auto',
                           stock={EXP: 4500, UNI: 937161})
        assert sum(n.short for n in needs if n.item == EXP) == 94860 - 4500
        assert all(n.short == 0 for n in needs if n.item == UNI)
        source, value = best_source(sources(), needs)
        assert source.stage is CRYSTAL
        # The whole drop is needed at weight 1
        assert value == pytest.approx(1.0)
        found = farm_next(sources(), needs, stamina=240)
        # 8 claims of the 240 stamina of a day, all of them for the levels
        assert found[0].stage is CRYSTAL and found[1] == 8
        # The bag's 4500 went to the weakest first
        assert need_reason(found[0], found[2]).startswith(f'结晶萃取 III: {AVATAR} level 角色经验 short 49380')

    def test_switch_when_closed(self):
        needs = [Need(item=EXP, amount=20800, owner='a', part='level', weight=1.0, short=20800),
                 Need(item=ESSENCE, amount=30, owner='a', part='gear', weight=0.5, short=30)]
        found = farm_next(sources(), needs, stamina=240)
        # Two claims close the experience, then the 灵粹 is worth more
        assert found[0].stage is CRYSTAL and found[1] == 2
        assert farm_next(sources(), needs[1:], stamina=240)[0].stage is FORGE

    def test_uni_short(self):
        needs = [Need(item=UNI, amount=100000, owner='a', part='gear', weight=1.0, short=50000)]
        assert best_source(sources(), needs)[0].stage is SILVER

    def test_nothing_short(self):
        needs = [Need(item=EXP, amount=1000, owner='a', part='level', short=0)]
        assert best_source(sources(), needs) is None
        assert farm_next(sources(), needs, stamina=240) is None

    def test_no_source(self):
        needs = [Need(item=('common_item', 302011), amount=10, owner='a', part='gear', short=10)]
        assert best_source(sources(), needs) is None
        assert farm_days(sources(), needs) == [-1]

    def test_days(self):
        needs = [Need(item=EXP, amount=94860, owner='a', part='level', weight=1.0, short=90360),
                 Need(item=ESSENCE, amount=30, owner='b', part='gear', weight=0.5, short=30)]
        days = farm_days(sources(), needs)
        # 9 claims of 结晶萃取 (8 a day), then 10 of 千锤百炼
        assert days[0] == pytest.approx(1.1, abs=0.05)
        assert days[1] == pytest.approx(2.4, abs=0.1)
        assert item_days(needs, days)[EXP] == days[0]
        assert eta_text(days[0]) == f'{days[0]:g}d'
        assert eta_text(-1) == '-'

    def test_weekly(self):
        boss = Source(stage=SILVER, difficulty=3, cost=40, drops=((EXP, 2000),))
        needs = [Need(item=EXP, amount=2000, owner='a', part='level', short=2000)]
        # The weekly claims at the start of the week close it on day 0
        assert farm_days([], needs, weekly=[(boss, 1)]) == [0]

    def test_prices(self):
        price = prices(sources())
        assert price[EXP] == pytest.approx(30 / 10400)
        assert price[UNI] == pytest.approx(30 / 21000)

    def test_closes_in_order(self):
        needs = [Need(item=EXP, amount=6000, owner='a', part='level', short=6000),
                 Need(item=EXP, amount=6000, owner='b', part='level', short=6000)]
        assert [(n.owner, amount) for n, amount in closes(sources()[1], needs)] == [('a', 6000), ('b', 4400)]


class TestPlanFile:
    def test_round_trip(self):
        needs = plan_needs(team(), [Targets()] * 3, 30, 'auto', stock={EXP: 4500, UNI: 937161})
        plan = Plan(time=1, player_level=30, mode='auto', characters=team(), needs=needs,
                    stock={EXP: 4500, UNI: 937161})
        again = Plan.from_json(plan.to_json())
        assert again == plan
        assert again.characters[0].soul.cap == 50

    def test_take(self):
        needs = [Need(item=EXP, amount=6000, owner='a', part='level', short=6000),
                 Need(item=EXP, amount=6000, owner='b', part='level', short=6000)]
        plan = Plan(needs=needs, stock={EXP: 500})
        plan.take(EXP, 10400)
        assert [n.short for n in plan.needs] == [0, 1600]
        assert plan.shortfall() == {EXP: 1600}
        # All of it is in the bag, also what closed a need
        assert plan.stock == {EXP: 10900}
        plan.take(EXP, 2000)
        assert plan.shortfall() == {} and plan.stock == {EXP: 12900}
        rows = plan.rows()
        assert rows[EXP].need == 12000

    def test_round_trip_with_star_and_gear(self):
        ring = Gear.find('卓行先锋之戒')
        chars = team()
        chars[0].star = StarState(rank=3, slotted=(True, False, True, False, True))
        chars[0].gear = (GearState(slot=5, gear=ring.id, level=2, quality=3),)
        targets = [Targets()] * 3
        needs = plan_needs(chars, targets, 30, 'auto', stock={})
        plan = Plan(time=1, player_level=30, mode='auto', characters=chars, targets=targets, needs=needs, stock={})
        again = Plan.from_json(plan.to_json())
        assert again == plan
        assert again.characters[0].star.slotted == (True, False, True, False, True)
        assert again.characters[0].gear[0].gear == ring.id

        # Scan list includes gear/star/craft items while skipping sub-tab-1 RuneBox
        bills = [character_bill(c, t, 30) for c, t in zip(chars, targets)]
        scan_ids = {it.id for it in stock_scan_items(bills)}
        assert ring.cost(2)[('common_item', 1600031)] > 0 and 1600031 in scan_ids
        wolf_mid = TalentRune.find('狼神之影·烁')
        assert TalentRune.find('狼神之影·荧').item in scan_ids or wolf_mid.item in scan_ids

    def test_dashboard_negative_eta_propagation(self):
        # If one farmable item returns -1 (beyond horizon), overall and owner ETA must stay '-'
        needs = [
            Need(item=EXP, amount=10000000, owner='末音', part='level', short=10000000),
            Need(item=UNI, amount=21000, owner='末音', part='level', short=21000),
        ]
        plan = Plan(player_level=30, characters=[team()[1]], targets=[Targets()], needs=needs, stock={})
        srcs = sources()
        days = farm_days(srcs, needs, horizon=1)
        assert days == [-1.0, 0.1]
        dash = dashboard_values(plan, srcs, days)
        assert dash['PlanOverall']['Eta'] == '-'
        assert dash['PlanCharacter1']['Eta'] == '末音 -'

    def test_daily_sources_unlocks_lower_tier_gear_essence_before_higher_tiers(self):
        # At 星识 38, 千锤百炼 IV unlocks (`凝聚/涌动/萦光`, zero `普通的灵粹 1600031`).
        # `daily_sources(38)` must include `千锤百炼 II` for `普通的灵粹`, and `farm_next` must prioritize
        # `千锤百炼 II` while +0..+2 gear is still gated on `普通的灵粹`.
        srcs = daily_sources(38, 'highest')
        forge_diffs = [s.difficulty for s in srcs if s.stage is FORGE]
        assert forge_diffs == [4, 2]
        needs = [
            Need(item=('common_item', 1600031), amount=30, owner='末音', part='gear', weight=0.5, short=30),
            Need(item=('common_item', 1600032), amount=20, owner='末音', part='gear', weight=0.5, short=20),
            Need(item=('common_item', 1600033), amount=20, owner='末音', part='gear', weight=0.5, short=20),
            Need(item=('common_item', 1600034), amount=20, owner='末音', part='gear', weight=0.5, short=20),
        ]
        pick = farm_next(srcs, needs, stamina=240)
        assert pick is not None
        assert pick[0].stage is FORGE and pick[0].difficulty == 2


def test_kibo_scan_items(monkeypatch):
    # The kibo plan's materials on the material sub tab are counted too, its boxes and eggs are elsewhere
    from tasks.kibo_planner import model
    from tasks.planner.stock import kibo_scan_items
    rows = [model.KiboBillRow(item=item, have=0, need=1, short=1) for item in (
        ('common_item', 1760000), ('common_item', 1720001), ('common_item', 2200054), ('common_item', 2300000),
        ('exp', 'kibo'))]
    monkeypatch.setattr(model, 'kibo_plan_load', lambda config: model.KiboPlan(rows=rows))
    assert [item.id for item in kibo_scan_items(None)] == [1760000, 1720001, 2200054]


class TestGuideOrder:
    """Grow.GearOrder = guide: the steps of the guides instead of one part to its end after the other"""
    SQUAD = ('源千代', '兰香子', '星临者')
    # 行旅磨锋: 汹潮 the ring; 霜雪万年: a weapon of 兰香子's element, not of 源千代's
    RING, ICE_WEAPON = 1372011, 1468811

    def member(self, name, gear, soul=80, row=0):
        return CharacterState(name=name, level=80, exp=0, row=row, gear=tuple(gear),
                              soul=SoulState(soul=10021, level=soul, exp=0, cap=80),
                              star=StarState(rank=1, slotted=(True,) * 5))

    def steps(self, state, squad=SQUAD):
        return character_steps(state, Targets(next_cap=False, squad=squad), 55)

    def test_soul_goal(self):
        soul = soul_of(4)
        # The breakthrough to the cap 60 is paid for Lv60, the one behind it is not
        assert soul_target(soul, 50, 55, goal=60) == (60, 12500)
        assert soul_target(soul, 80, 55, goal=60) == (60, 0)

    def test_steps_add_up(self):
        state = self.member('兰香子', [GearState(slot=5, gear=self.RING, level=2)], soul=40)
        state.soul.cap = 50
        steps = self.steps(state)
        bill = character_bill(state, Targets(next_cap=False), 55)
        for part in ('soul', 'star'):
            total = {}
            for owner, items in steps.values():
                for item, amount in items if owner == part else ():
                    total[item] = total.get(item, 0) + amount
            assert total == dict(bill[part])
        assert dict(steps['star_rank'][1]) == {UNI: 4000}
        assert steps['soul_first'][1] and steps['soul'][1]

    def test_gear_of_the_plan_goes_on(self):
        # The ring of 行旅磨锋 is what 兰香子 keeps: +8 first, then with the rest to +12
        steps = self.steps(self.member('兰香子', [GearState(slot=5, gear=self.RING, level=2)]))
        ring = Gear.find(self.RING)
        assert dict(steps['gear_first'][1]) == ring.cost(2, 8)
        assert dict(steps['gear'][1]) == ring.cost(8)
        assert 'gear_carry' not in steps

    def test_gear_to_be_replaced_stops(self):
        # The ice weapon is none 源千代 keeps, the damage dealer still gets it to +8 while she has no other
        steps = self.steps(self.member('源千代', [GearState(slot=1, gear=self.ICE_WEAPON, level=1)]))
        assert dict(steps['gear_first'][1]) == Gear.find(self.ICE_WEAPON).cost(1, 8)
        assert 'gear_carry' not in steps and 'gear' not in steps
        # 兰香子 keeps it, a supporter's weapon waits for the rest
        steps = self.steps(self.member('兰香子', [GearState(slot=1, gear=self.ICE_WEAPON, level=1)]))
        assert 'gear_first' not in steps
        assert dict(steps['gear'][1]) == Gear.find(self.ICE_WEAPON).cost(1)

    def test_damage_dealer_in_her_set(self):
        # 暗华缭乱 + 藏锋破势, what gear_plan() names for 源千代: weapon, 头饰 and 手饰 to +8, to +12, then the rest
        worn = [1468011, 1461711, 1461811, 1462011, 1462311]
        gear = [GearState(slot=Gear.find(i).slot, gear=i, quality=3) for i in worn]
        steps = self.steps(self.member('源千代', gear))

        def bill(pieces, start, goal=None):
            total = {}
            for piece in pieces:
                for item, amount in Gear.find(piece).cost(start, goal).items():
                    total[item] = total.get(item, 0) + amount
            return total

        key, spare = [1468011, 1462011, 1462311], [1461711, 1461811]
        assert dict(steps['gear_first'][1]) == bill(key, 0, 8)
        assert dict(steps['gear_carry'][1]) == bill(key, 8, 12)
        last = bill(key, 12)
        for item, amount in bill(spare, 0).items():
            last[item] = last.get(item, 0) + amount
        assert dict(steps['gear'][1]) == last

    @pytest.mark.parametrize('mode', ['auto', 'custom'])
    def test_order(self, mode):
        states = [self.member('兰香子', [GearState(slot=5, gear=self.RING)], soul=70),
                  self.member('源千代', [GearState(slot=5, gear=self.RING)], soul=70, row=1)]
        needs = plan_needs(states, [Targets(next_cap=False, squad=self.SQUAD)] * 2, 55, mode, {}, order='guide')
        groups = list(dict.fromkeys((n.weight, n.owner, n.part) for n in needs))
        assert [w for w, _, _ in groups] == sorted((w for w, _, _ in groups), reverse=True)
        a, b = '兰香子', '源千代'
        if mode == 'auto':
            # The damage dealer's gear before that of the others, the other parts in the order of the plan
            expected = [(a, 'star'), (b, 'star'), (b, 'gear'), (a, 'gear'), (a, 'star'), (b, 'star'), (a, 'soul'),
                        (b, 'soul'), (a, 'gear')]
        else:
            expected = [(a, 'star'), (a, 'gear'), (a, 'star'), (a, 'soul'), (b, 'star'), (b, 'gear'), (b, 'star'),
                        (b, 'soul'), (a, 'gear')]
        assert [(owner, part) for _, owner, part in groups] == expected

    def test_squad_survives_the_file(self):
        plan = Plan(targets=[Targets(squad=self.SQUAD)])
        assert Plan.from_json(json.loads(json.dumps(plan.to_json()))).targets == plan.targets
        # A plan saved before there was a squad
        assert Plan.from_json({'targets': [{'level': 60}]}).targets == [Targets(level=60)]
