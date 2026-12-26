import numpy as np
import pytest
from alasio.testing.screenshot_device import ScreenshotDevice

from module.config.config import Config
from tasks.combat import boss_count, elite_needs, world_fight
from tasks.combat.elite_fights import KEPT, LOST_AGAIN_DAYS, LOST_DAYS, EliteFights
from tasks.combat.field import FieldCombat
from tasks.combat.world_fight import (
    FIGHT_SECONDS, WORLD_FIGHT_PLANES, WorldFight, WorldFightOver, elite_boss, elite_options)
from tasks.daily.activity import QuestRow
from tasks.daily.keywords import ActivityQuest
from tasks.kibo.farm import BOSS_DAILY_LIMIT, BossDailyRecord
from tasks.map.route.record import RouteRecord
from tasks.map.world.world import DONE, FAILED, RouteRun, World
from tasks.planner.model import Need, Plan
from module.config.config_file import ConfigFile


class TestWorldFight:
    def test_elites(self):
        names = {b.name: b.cn for b in elite_options()}
        assert names['WorldBoss_1001017'] == '钻山蜥'
        assert names['WorldBoss_1001010'] == '菜鸡'
        assert all(b.kind == 'elite' for b in elite_options())
        # Both maps, and every one has a name on both clients: its bar is read
        assert {b.plane_id for b in elite_options()} == set(WORLD_FIGHT_PLANES)
        assert all(b.cn and b.jp for b in elite_options())

    def test_hooks(self):
        # The field fight answers the interruptions of the world navigation
        assert WorldFight.is_world_combat is FieldCombat.is_world_combat
        assert WorldFight.handle_world_combat is FieldCombat.handle_world_combat
        # WorldFight remembers a fight on the way near the elite
        assert WorldFight.handle_walk_combat is not FieldCombat.handle_walk_combat
        assert World.is_world_combat is not FieldCombat.is_world_combat


class StubWorldFight(WorldFight):
    """WorldFight without the device: the activity page gives `quests`, each fight gives `results`"""

    def __init__(self, quests=None, results=()):
        super().__init__(config=Config('template', task='WorldFight'),
                         device=ScreenshotDevice(np.zeros((720, 1280, 3), dtype=np.uint8)))
        self.quests = quests or {}
        self.results = list(results)
        self.fights = []
        self.provokes = []
        # If the bar of the elite was shown in a fight that is won
        self.met = True
        self.clears = BossDailyRecord(None, readonly=True)
        self.delays = []
        self.teleport_locked = set()
        self.fight_record = EliteFights(None, readonly=True)
        # Level of each map, None for one that is not open
        self.maps = {100000: 1, 101000: 2}
        self.world_fight_levels = dict(self.maps)
        # {WorldBoss id: fights left today by its panel}, the rest is not readable
        self.panels = {}
        self.looks = []

    def boss_count_look(self, boss, prior=None):
        self.looks.append(boss.id)
        return self.panels.get(boss.id)

    def bigmap_detail_close(self):
        pass

    def bigmap_plane_set(self, plane):
        return self.maps[getattr(plane, 'id', plane)] is not None

    def map_level_get(self, plane):
        return self.maps[plane]

    def world_fight_fights(self):
        return self.fight_record

    def activity_tab_set(self, tab):
        pass

    def activity_sweep(self, tab):
        return self.quests.get(tab, [])

    def world_fight_team_ok(self):
        return True

    def world_fight_clears(self):
        return self.clears

    def field_boss_met(self, boss):
        return self.met

    def field_fight(self, timeout=240, skip_first_screenshot=True, provoke=False):
        result = self.results.pop(0) if self.results else 'none'
        self.fights.append(result)
        self.provokes.append(provoke)
        return result

    def ui_goto_main(self):
        pass


def row(name, current, state):
    quest = ActivityQuest.find(name)
    return QuestRow(title=quest.cn, current=current, total=quest.target, state=state, button=None, quest=quest)


@pytest.fixture
def stub(monkeypatch):
    main = StubWorldFight()
    monkeypatch.setattr(type(main.config.WorldFightToday), 'update', lambda self: None)
    monkeypatch.setattr(type(main.config.GrowTeamLevel), 'update', lambda self: None)
    main.config.GrowTeamLevel.Value = 90
    return main


class TestWorldFightNeed:
    def test_quests_left(self, stub):
        # Nothing done yet today, one elite this week: the weekly asks for two more
        stub.quests = {'daily': [row('ActivityQuest_11', 0, 'goto')],
                       'weekly': [row('ActivityQuest_1009', 1, 'goto')]}
        assert stub.world_fight_quests_left() == 2
        # The daily done (a 危机讨伐 boss), the weekly claimed
        stub.quests = {'daily': [row('ActivityQuest_11', 1, 'claimable')],
                       'weekly': [row('ActivityQuest_1009', 3, 'claimed')]}
        assert stub.world_fight_quests_left() == 0
        # A quest not found on the page: one elite to be sure
        stub.quests = {'daily': [], 'weekly': [row('ActivityQuest_1009', 3, 'claimed')]}
        assert stub.world_fight_quests_left() == 1

    def test_run_nothing_left(self, stub):
        stub.quests = {'daily': [row('ActivityQuest_11', 1, 'claimed')],
                       'weekly': [row('ActivityQuest_1009', 3, 'claimed')]}
        stub.world_fight_hunt = lambda need, record=None: pytest.fail('no hunt when nothing is left')
        stub.run()
        assert stub.fights == []

    def test_run_extra(self, stub):
        # Quests done, two more a day for the drops, one beaten today already
        stub.quests = {'daily': [row('ActivityQuest_11', 1, 'claimed')],
                       'weekly': [row('ActivityQuest_1009', 3, 'claimed')]}
        stub.config.WorldFight.Count = 2
        stub.config.WorldFightToday.set(1)
        wanted = []
        stub.world_fight_hunt = lambda need, record=None: wanted.append(need) or need
        stub.run()
        assert wanted == [1]


class TestWorldFightRoute:
    def test_plans(self, stub, tmp_path):
        record = RouteRecord(ConfigFile('apc', 'route', folder=str(tmp_path)))
        legs = stub.world_fight_legs(record)
        targets = [(plane, t) for plane, leg in legs for t in leg.targets]
        # The ten elites of 新芽山谷 and the eight of 弗利斯城邦, at their spawners
        assert [sum(plane == one for plane, _ in targets) for one in WORLD_FIGHT_PLANES] == [10, 8]
        assert all(t.reborn == '6|60' and elite_boss(t).plane_id == plane for plane, t in targets)
        # One without clears left today is not there
        stub.clears.add(1001017, BOSS_DAILY_LIMIT)
        refs = {t.ref for _, leg in stub.world_fight_legs(record) for t in leg.targets}
        assert len(refs) == 17 and 9002 not in refs

    def test_elites_without_fights_left(self, stub, tmp_path, monkeypatch):
        # Asked at the teleport of each leg: an elite with 0 left is not walked to, its neighbour still is
        monkeypatch.setattr(boss_count, 'RESET_QUIET', 0)  # Not asked in the minutes after 04:00
        record = RouteRecord(ConfigFile('apc', 'route', folder=str(tmp_path)))
        legs = [[elite_boss(t).id for t in leg.targets] for _, leg in stub.world_fight_legs(record)]
        pair = next(leg for leg in legs if len(leg) == 2)
        alone = next(leg[0] for leg in legs if len(leg) == 1)
        stub.panels = {pair[0]: 0, alone: 0, pair[1]: 2}
        fought = []

        def route_run(plan, handler, record=None):
            run = RouteRun()
            for leg in plan.legs:
                stub.bigmap_on_teleport(leg.teleport)
                fought.append([elite_boss(t).id for t in leg.targets])
                run.done += len(leg.targets)
            return run

        monkeypatch.setattr(stub, 'route_run', route_run)
        stub.world_fight_hunt(99, record=record)
        assert sorted(fought) == sorted(left for leg in legs if (left := [i for i in leg if stub.panels.get(i) != 0]))
        # Each looked at once, the neighbour not again when its leg is planned anew
        assert sorted(stub.looks) == sorted(i for leg in legs for i in leg)
        assert stub.clears.remaining(alone) == 0 and stub.clears.remaining(pair[1]) == 2

    def test_stop(self, stub, tmp_path):
        record = RouteRecord(ConfigFile('apc', 'route', folder=str(tmp_path)))
        stops = [s for _, leg in stub.world_fight_legs(record) for s in leg.stops if s.target is not None]
        stub.world_fight_record = record
        stub.world_fight_need = 2
        stub.world_fight_wins = 0
        stub.results = ['none', 'win', 'win']
        # Not there (respawning, or walked to the wrong place): the route goes on
        assert stub.world_fight_stop(stops[0]) == FAILED
        assert stub.world_fight_stop(stops[1]) == DONE
        # Enough: the route stops
        with pytest.raises(WorldFightOver):
            stub.world_fight_stop(stops[2])
        assert stub.world_fight_wins == 2
        assert stub.config.WorldFightToday.Value == 2
        # The clears of the day are shared with the farms
        assert sum(stub.clears.counts.values()) == 2
        # At its spot an elite is provoked (field_fight's own kibo guard still applies)
        assert stub.provokes == [True, True, True]

    def test_win_over_something_else(self, stub, tmp_path):
        # A camp near the elite, which is not there: at its spot and on the way to it
        record = RouteRecord(ConfigFile('apc', 'route', folder=str(tmp_path)))
        stops = [s for _, leg in stub.world_fight_legs(record) for s in leg.stops if s.target is not None]
        stub.world_fight_record = record
        stub.world_fight_need = 1
        stub.world_fight_wins = 0
        stub.met = False
        stub.results = ['win', 'win', 'none']
        assert stub.world_fight_stop(stops[0]) == FAILED
        stub.world_fight_walking = stops[1]
        stub.minimap.position = stops[1].target.position
        assert stub.handle_walk_combat()
        assert stub.world_fight_stop(stops[1]) == FAILED
        assert stub.world_fight_wins == 0 and not stub.clears.counts

    def test_stop_retreat(self, stub, tmp_path):
        record = RouteRecord(ConfigFile('apc', 'route', folder=str(tmp_path)))
        stops = [s for _, leg in stub.world_fight_legs(record) for s in leg.stops if s.target is not None]
        stub.world_fight_record = record
        stub.world_fight_need = 1
        stub.results = ['retreat']
        with pytest.raises(WorldFightOver):
            stub.world_fight_stop(stops[0])
        # Not to that one again for some days, the next run goes to others
        lost = elite_boss(stops[0].target)
        assert stub.fight_record.left_until(lost.id)
        assert lost.id not in {elite_boss(t).id for _, leg in stub.world_fight_legs(record) for t in leg.targets}

    def test_beaten_on_way(self, stub, tmp_path):
        record = RouteRecord(ConfigFile('apc', 'route', folder=str(tmp_path)))
        stops = [s for _, leg in stub.world_fight_legs(record) for s in leg.stops if s.target is not None]
        stub.world_fight_record = record
        stub.world_fight_need = 2
        stub.world_fight_wins = 0
        # The elite met the character 8 m before its spawner, nothing left there
        stub.results = ['win', 'none']
        stub.world_fight_walking = stops[0]
        x, z = stops[0].target.position
        stub.minimap.position = (x + 8., z)
        assert stub.handle_walk_combat()
        assert stub.world_fight_stop(stops[0]) == DONE
        assert stub.world_fight_wins == 1
        # A fight far from the next elite is not counted
        stub.results = ['win', 'none']
        stub.world_fight_walking = stops[1]
        x, z = stops[1].target.position
        stub.minimap.position = (x + 60., z)
        assert stub.handle_walk_combat()
        assert stub.world_fight_stop(stops[1]) == FAILED

    def test_elite_elements_set_and_cleared(self, stub, tmp_path):
        # Known elites pass their game-data element ids to CombatController, cleared afterwards
        record = RouteRecord(ConfigFile('apc', 'route', folder=str(tmp_path)))
        stops = [s for _, leg in stub.world_fight_legs(record) for s in leg.stops if s.target is not None]
        by_group = {s.target.ref: s for s in stops}
        seen = []

        def capture_fight(timeout=240, skip_first_screenshot=True, provoke=False):
            seen.append(stub.combat_enemy_elements())
            return 'win'

        stub.field_fight = capture_fight
        stub.world_fight_record = record
        stub.world_fight_need = 5
        stub.world_fight_wins = 0

        # 钻山蜥 (9002) = 地 (3,), 音霸蛙 (9009) = 风+雷 (2, 7)
        assert stub.world_fight_stop(by_group[9002]) == DONE
        assert stub.world_fight_stop(by_group[9009]) == DONE
        assert stub.combat_enemy_elements() == ()

        # Walk combat near 音霸蛙 sets its elements, far from the elite keeps ()
        stub.world_fight_walking = by_group[9009]
        x, z = by_group[9009].target.position
        stub.minimap.position = (x + 5., z)
        stub.handle_walk_combat()
        stub.minimap.position = (x + 80., z)
        stub.handle_walk_combat()
        assert seen == [(3,), (2, 7), (2, 7), ()]
        assert stub.combat_enemy_elements() == ()


class TestWorldFightConfirm:
    def test_unconfirmed_win(self, stub):
        # The fight ended with nothing on screen, but the daily quest still asks for its elite: again in an hour
        left = iter([1, 1])
        stub.world_fight_quests_left = lambda: next(left)
        stub.world_fight_hunt = lambda need, record=None: need
        delays = []
        stub.config.task_delay = lambda **kwargs: delays.append(kwargs)
        stub.config.task_call = lambda *args, **kwargs: None
        stub.run()
        assert delays == [{'minute': 60, 'server_update': True}]

    def test_confirmed_win(self, stub):
        left = iter([1, 0])
        stub.world_fight_quests_left = lambda: next(left)
        stub.world_fight_hunt = lambda need, record=None: need
        delays = []
        stub.config.task_delay = lambda **kwargs: delays.append(kwargs)
        stub.config.task_call = lambda *args, **kwargs: None
        stub.run()
        assert delays == [{'server_update': True}]


class TestTwoMaps:
    def route(self, stub, record, need, monkeypatch):
        """
        Returns:
            list[int]: Elites fought, in their order
        """
        fought = []

        def leg_run(plane, leg, record):
            run = RouteRun()
            for target in leg.targets:
                fought.append(elite_boss(target).id)
                run.done += 1
                if len(fought) >= need:
                    raise WorldFightOver('enough')
            return run

        monkeypatch.setattr(stub, 'world_fight_leg', leg_run)
        stub.minimap.plane = 100000
        stub.world_fight_hunt(need, record=record)
        return fought

    def route_places(self, stub, record, monkeypatch, lacks):
        monkeypatch.setattr(world_fight, 'elite_lacks', lambda config: lacks)
        return self.route(stub, record, 99, monkeypatch)

    @pytest.fixture
    def record(self, tmp_path):
        return RouteRecord(ConfigFile('apc', 'route', folder=str(tmp_path)))

    def test_one_order(self, stub, record, monkeypatch):
        """Not map after map: the nearest one of the other map comes before the far ones of this map"""
        fought = self.route(stub, record, 99, monkeypatch)
        planes = [100000 if elite < 1010000 else 101000 for elite in fought]
        assert len(fought) == 18 and planes != sorted(planes)
        # 蓝羽西格尼 stands 79 m from a teleport
        assert fought.index(1011005) < 8

    @pytest.mark.parametrize('choice, first', [('100000_first', 100000), ('101000_first', 101000)])
    def test_one_map_first(self, stub, record, monkeypatch, choice, first):
        stub.config.WorldFight.Map = choice
        fought = self.route(stub, record, 99, monkeypatch)
        planes = [100000 if elite < 1010000 else 101000 for elite in fought]
        assert len(fought) == 18 and planes == sorted(planes, key=lambda plane: plane != first)

    def test_what_the_plan_lacks(self, stub, record, monkeypatch):
        """森境鹿 drops 细密软绒, 醇厚的奶 and wood particles: it comes earlier than by its way alone"""
        lacks = {('common_item', 308010): 5, ('currency', 706): 700, ('common_item', 302012): 60}
        before = self.route_places(stub, record, monkeypatch, {})
        after = self.route_places(stub, record, monkeypatch, lacks)
        assert after.index(1011010) < before.index(1011010)

    def test_a_map_not_open(self, stub, record, monkeypatch):
        stub.maps[101000] = None
        stub.config.WorldFight.Map = '101000_first'
        fought = self.route(stub, record, 99, monkeypatch)
        assert len(fought) == 10 and max(fought) < 1010000

    def test_measured_seconds_count(self, stub, record, monkeypatch):
        first, *_ = self.route(stub, record, 1, monkeypatch)
        stub.fight_record.won(first, FIGHT_SECONDS * 6)
        assert self.route(stub, record, 99, monkeypatch)[0] != first

    def test_too_strong(self, stub, record):
        """Team 60: at map level I the ten are up to 48, at II the eight 56 to 70"""
        stub.config.GrowTeamLevel.Value = 60

        def there():
            return {elite_boss(t).cn for _, leg in stub.world_fight_legs(record) for t in leg.targets}

        assert len(there()) == 17 and '利牙虎' not in there() and '猎燃狂鲨' not in there() or len(there()) == 16
        stub.config.WorldFight.LevelAbove = 10
        assert len(there()) == 18
        stub.config.WorldFight.LevelAbove = 0
        assert {'蓝晶刺', '森境鹿'} <= there() and not {'羊面悍狼', '环影猴', '利牙虎', '猎燃狂鲨'} & there()
        # Beaten at that level before
        stub.fight_record.won(1011012, 50., level=64)
        assert '环影猴' in there()
        # The map is one level up now
        stub.world_fight_levels[101000] = 3
        assert '环影猴' not in there()

    @pytest.mark.parametrize('team, level', [(None, 2), (20, 0)])
    def test_not_known(self, stub, record, team, level):
        """Neither the team nor the level of the map: tried, a loss tells"""
        stub.config.GrowTeamLevel.Value = team or 0
        stub.world_fight_levels = {101000: level}
        assert sum(len(leg.targets) for _, leg in stub.world_fight_legs(record)) == 8

    def test_none_left(self, stub, record):
        """Not again every hour"""
        stub.world_fight_quests_left = lambda: 1
        stub.config.GrowTeamLevel.Value = 1
        delays = []
        stub.config.task_delay = lambda **kwargs: delays.append(kwargs)
        stub.run()
        assert delays == [{'server_update': True}] and not stub.fights


class TestEliteFights:
    # 12-26 12:00 and the days after, server time
    NOW = 1798257600.

    def fights(self, tmp_path):
        return EliteFights(ConfigFile('apc', 'elite_fights', folder=str(tmp_path)))

    def test_lost(self, tmp_path):
        self.fights(tmp_path).lost(1011012, now=self.NOW)
        fights = self.fights(tmp_path)
        assert fights.left_until(1011012, now=self.NOW) and not fights.left_until(1011005, now=self.NOW)
        assert fights.left_until(1011012, now=self.NOW + (LOST_DAYS - 1) * 86400)
        assert not fights.left_until(1011012, now=self.NOW + LOST_DAYS * 86400)
        # Lost again: longer
        fights.lost(1011012, now=self.NOW + LOST_DAYS * 86400)
        assert fights.left_until(1011012, now=self.NOW + (LOST_DAYS + LOST_AGAIN_DAYS - 1) * 86400)
        fights.won(1011012, 40., level=64)
        assert not self.fights(tmp_path).left_until(1011012, now=self.NOW)

    def test_seconds(self, tmp_path):
        fights = self.fights(tmp_path)
        assert fights.seconds(1011012, 60.) == 60. and fights.level(1011012) == 0
        for seconds in (500., 60., 36., 48.):
            fights.won(1011012, seconds, level=54)
        fights = self.fights(tmp_path)
        assert fights.seconds(1011012, 60.) == 48. and fights.level(1011012) == 54
        assert len(fights.rows[1011012]['seconds']) == KEPT


class TestEliteNeeds:
    @pytest.fixture
    def target(self, stub, tmp_path):
        record = RouteRecord(ConfigFile('apc', 'route', folder=str(tmp_path)))
        return {elite_boss(t).cn: t for _, leg in stub.world_fight_legs(record) for t in leg.targets}

    def test_every_elite_drops_something(self, target):
        assert len(target) == 18
        for one in target.values():
            boss = elite_boss(one)
            assert len(boss.drops) >= 2 and all(amount > 0 for *_, amount in boss.drops)
            assert not elite_needs.elite_needed(one, boss, {})

    def test_share(self, target):
        deer = target['森境鹿']
        needed = elite_needs.elite_needed(deer, elite_boss(deer), {
            ('common_item', 302012): 3, ('common_item', 302019): 90, ('currency', 706): 700, ('currency', 700): 700})
        # Six of 302012 a fight, half of them are needed. Its particles are wood, no earth
        assert needed == {('common_item', 302012): .5, ('common_item', 302019): 1., ('currency', 706): 1.}

    @pytest.mark.parametrize('age, lacks', [(0, {('common_item', 302015): 40}), (4 * 86400, {})])
    def test_plan(self, stub, monkeypatch, age, lacks):
        """Not by a plan that is no longer kept, and particles as ParticleFarm has them"""
        plan = Plan(time=1_798_000_000, needs=[Need(('common_item', 302015), 50, '末音', 'gear', short=40),
                                               Need(('currency', 706), 900, '末音', 'star', short=900)])
        monkeypatch.setattr(elite_needs, 'plan_load', lambda config: plan)
        monkeypatch.setattr(elite_needs, 'particle_need', lambda config, now=None: None)
        assert elite_needs.elite_lacks(stub.config, now=plan.time + age) == lacks
        monkeypatch.setattr(elite_needs, 'particle_need', lambda config, now=None: {706: 700})
        assert elite_needs.elite_lacks(stub.config, now=plan.time + age) == (
            {**lacks, ('currency', 706): 700} if lacks else {})
