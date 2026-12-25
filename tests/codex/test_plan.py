import json

from module.config.config_file import ConfigFile
from tasks.codex.keywords import EggHatch
from tasks.codex.plan import LABOUR_PRIORITY, egg_gains, egg_rank, hatch_card, labour_best, labour_order
from tasks.codex.record import CodexRecord
from tasks.kibo.card import CARDS
from tasks.kibo.keywords import KiboEgg
from tasks.shop.keywords import Shop_130100
from tasks.shop.planner import Offer, plan_purchase

WOLF, BEAVER, CALF, FOX = (KiboEgg.find(e) for e in ('小雪狼蛋', '河狸仔蛋', '焰哞哞蛋', '小芽狐蛋'))
DAWN = KiboEgg.find('曦光之蛋')
RANDOM = KiboEgg.find(20101001)  # 普通的恩赞奇波蛋
FIRE = KiboEgg.find(30102001)  # 普通奇波蛋·火
HINT = KiboEgg.find(40003001)  # 灼华之蛋 (闪耀的奇波蛋·火 before 12-17), 有概率孵化出青华幼狐
SPARROW = KiboEgg.find('火花雀蛋')


def record(collected):
    r = CodexRecord(ConfigFile('apc', 'codex', folder='/nonexistent'))
    r.update(collected, now=1)
    return r


class TestData:
    def test_hatch(self):
        assert EggHatch.find(WOLF.id).species == (500020,) and EggHatch.find(WOLF.id).sure
        assert len(EggHatch.find(DAWN.id).species) == 6 and EggHatch.find(DAWN.id).sure
        assert EggHatch.find(HINT.id).species == (500609,) and not EggHatch.find(HINT.id).sure
        assert EggHatch.find(RANDOM.id).species == ()
        # 苗鸡 has a special variant of the same name, the egg hatches the plain one
        assert EggHatch.find('苗鸡蛋').species == (500023,)

    def test_shop(self):
        eggs = [g for g in Shop_130100.goods if g.item[0] == 'pet_egg']
        assert [g.cn for g in eggs] == ['小雪狼蛋', '河狸仔蛋', '焰哞哞蛋', '小芽狐蛋']
        assert all(g.cost == ('common_item', 502002, 75) and g.limit == 2 and g.refresh == (5, '1') for g in eggs)
        assert [EggHatch.find(g.item[1]).species for g in eggs] == [(500020,), (500261,), (500244,), (500258,)]

    def test_labour(self):
        # 40-60 in 伐木 / 浇水 / 燃火 / 耕作
        assert [labour_best(s) for s in (500020, 500261, 500244, 500258)] == [60, 60, 60, 60]
        assert labour_best(198003) == 0


class TestEggGains:
    def test_open_species(self):
        # 燃喵 and 稚牙虎 of 弗利斯城邦 were never star-linked, 稚牙虎 brings its region more
        gains = egg_gains({500214: 0.8, 500254: 1.1})
        fire, ice, water = (KiboEgg.find_all(f'普通奇波蛋·{element}') for element in '火冰水')
        assert gains[ice[0].id] > gains[fire[0].id] > 0 and water[0].id not in gains
        # Nothing on the card tells the egg of 新芽山谷 from the one of 弗利斯城邦
        assert len(ice) == 2 and gains[ice[0].id] == gains[ice[1].id]
        assert egg_gains({}) == {}

    def test_only_equal_eggs_change(self):
        r = record([])
        gains = egg_gains({500254: 1.})
        ice = KiboEgg.find_all('普通奇波蛋·冰')[0]
        rich = KiboEgg.find('稀有的丰壤奇波蛋')
        assert sorted([FIRE, ice], key=lambda e: egg_rank(e, r)) == [FIRE, ice]
        assert sorted([FIRE, ice], key=lambda e: egg_rank(e, r, gains=gains)) == [ice, FIRE]
        # Rarity, a named species and the plan of the player stay before it
        eggs = [RANDOM, ice, rich, HINT, SPARROW, WOLF]
        plain = sorted(eggs, key=lambda e: egg_rank(e, r)[:5])
        assert [egg_rank(e, r, gains=gains)[:5] for e in sorted(eggs, key=lambda e: egg_rank(e, r, gains=gains))] == [
            egg_rank(e, r)[:5] for e in plain]
        assert egg_rank(FIRE, r, priority={FIRE.id: 1.}, gains=gains) < egg_rank(ice, r, priority={FIRE.id: 1.},
                                                                              gains=gains)


class TestEggRank:
    def test_order(self):
        # the codex has 小芽狐 and 火花雀 but not 河狸仔 nor 小雪狼
        r = record([500258, 500156])
        eggs = [RANDOM, FIRE, HINT, SPARROW, FOX, BEAVER, WOLF, DAWN]
        ranked = sorted(eggs, key=lambda e: egg_rank(e, r))
        # missing species first: 曦光之蛋 (six species the codex lacks, labour up to 75), then 河狸仔 (浇水, the most
        # wanted work type) and 小雪狼 (伐木), both 40-60; then the strong labour one the codex has
        assert ranked[:3] == [DAWN, BEAVER, WOLF]
        assert ranked[3] == FOX
        assert ranked[4] == SPARROW
        assert ranked[5] == HINT
        assert ranked[6:] == [FIRE, RANDOM]

    def test_unknown_codex(self):
        # never read: nothing counts as missing, labour first
        r = CodexRecord(ConfigFile('apc', 'codex', folder='/nonexistent'))
        assert sorted([RANDOM, SPARROW, WOLF], key=lambda e: egg_rank(e, r)) == [WOLF, SPARROW, RANDOM]


class TestHatchCard:
    def test_cheapest_above_reserve(self):
        white, green, green2, blue = CARDS[0], CARDS[1], CARDS[2], CARDS[3]
        assert hatch_card({white: 0, green: 69, blue: 52}, reserve=20) == green
        assert hatch_card({white: 25, green: 69}, reserve=20) == white
        assert hatch_card({green: 20, green2: 30}, reserve=20) == green2

    def test_never_strong_cards(self):
        purple, gold = CARDS[5], CARDS[8]
        assert hatch_card({purple: 40, gold: 40}, reserve=0) is None
        assert hatch_card({}, reserve=0) is None


class TestLabourOrder:
    def test_no_file(self, tmp_path):
        assert labour_order(file=ConfigFile('none', 'labour', folder=str(tmp_path))) == LABOUR_PRIORITY

    def test_short_first(self, tmp_path):
        # HomeLabour's file: 伐木 has 2 places and 0 kibo, 耕作 3 places 2 kibo; 浇水 is covered
        file = tmp_path / 'apc.labour.json'
        file.write_text(json.dumps({'version': 1, 'time': 1, 'types': {
            '6': {'name': '浇水', 'places': 1, 'pool': 2}, '3': {'name': '伐木', 'places': 2, 'pool': 0},
            '5': {'name': '耕作', 'places': 3, 'pool': 2}}}), encoding='utf-8')
        order = labour_order(file=ConfigFile('apc', 'labour', folder=str(tmp_path)))
        assert order[:2] == (3, 5) and order[2:] == tuple(t for t in LABOUR_PRIORITY if t not in (3, 5))
        # then 小雪狼 (伐木) comes first of the shop eggs
        r = record([500258, 500020, 500261, 500244])
        offers = [Offer(g, 2) for g in Shop_130100.goods if g.item[0] == 'pet_egg']
        plan = plan_purchase(offers, balance=150, steady=False, filter_text='eggs', record=r, labour=order)
        assert [(g.cn, n) for g, n in plan] == [('小雪狼蛋', 2)]


class TestEggPriorityHook:
    def test_egg_rank_priority_preserves_codex_first_and_boosts_goal_eggs(self):
        from tasks.codex.keywords import EggHatch

        # 小浮蝶蛋 (30004001) vs 小雪狼蛋 (30004004)
        butterfly_egg = KiboEgg.instances[30004001]
        wolf_egg = KiboEgg.instances[30004004]
        butterfly_sp = EggHatch.instances[30004001].species[0]
        wolf_sp = EggHatch.instances[30004004].species[0]
        # Both already in codex -> wolf beats butterfly by labour score normally
        r = record([butterfly_sp, wolf_sp])
        assert egg_rank(wolf_egg, r) < egg_rank(butterfly_egg, r)
        # With KiboPlanner egg_priority favoring butterfly egg, butterfly outranks generic wolf
        pri = {30004001: 15.0}
        assert egg_rank(butterfly_egg, r, priority=pri) < egg_rank(wolf_egg, r, priority=pri)
        assert egg_rank(butterfly_egg, r, priority=pri)[0] == 0.5
        # Missing codex sure egg keeps tier 0 cleanly ahead of non-missing prioritized egg
        r2 = record([butterfly_sp])
        assert egg_rank(wolf_egg, r2, priority=pri)[0] == 0
        assert egg_rank(wolf_egg, r2, priority=pri) < egg_rank(butterfly_egg, r, priority=pri)

    def test_home_hatch_loads_kibo_planner_egg_priority(self, tmp_path, monkeypatch):
        from alasio.ext.path import PathStr
        from module.config.config import Config
        from tasks.home.hatch import HomeHatch
        from tasks.kibo_planner.model import KiboPlan, kibo_plan_save

        monkeypatch.setattr('module.config.config_file.env.PROJECT_ROOT', PathStr(str(tmp_path)))
        (tmp_path / 'config').mkdir()
        cfg = Config('template', task='HomeHatch')
        cfg.config_name = 'hatch_kp'
        cfg.is_template_config = False
        cfg.auto_save = False
        kibo_plan_save(cfg, KiboPlan(egg_priority={30004001: 12.0}))
        hatch = HomeHatch(config=cfg, device=object(), task='HomeHatch')
        assert hatch.hatch_egg_priority() == {30004001: 12.0}
