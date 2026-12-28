import math
import time
from types import SimpleNamespace

import pytest

from module.config.config_file import ConfigFile
from module.turns import Turn
from tasks.kibo.catch import KIBO_OVER
from tasks.kibo.catch_record import KiboCatchRecord
from tasks.kibo.collect import (
    EMPTY_RETRY, LOOK_SECONDS, MISSED_RETRY, MISSED_VISITS, CollectStop, collect_blockers, collect_stops,
    collect_value, collect_yield, stops_for_team)
from tasks.kibo.farm import WALK_RETRY, FarmState
from tasks.kibo.keywords import KiboSource, KiboSpecies
from tasks.kibo.keywords.pack import PACKS
from tasks.kibo.kibo import KiboCatch
from tasks.kibo.special import LEFT_SECONDS
from tasks.kibo.target import FIGHT_REBORN_SECONDS, LEVEL_MARGIN, LEVEL_UNSURE, camp_fights, near_camps

FRIS = 101000
# 丰饶谷地: 小岩蹄 / 重岩蹄 share camps; 环影猴 is a world boss only
SMALL, HEAVY, BOSS_ONLY = 500467, 500468, 500131


def stop(key, wants, position=(0., 0.), metres=60., plane=FRIS, occupancy=0.3):
    return CollectStop(key=key, kind='fight', species=KiboSpecies.instances[next(iter(wants))], plane=plane,
                       position=position, metres=metres, detail=key, wants=wants, occupancy=occupancy,
                       reborn_seconds=FIGHT_REBORN_SECONDS)


class TestStops:
    def test_shared_camps(self):
        stops = collect_stops({SMALL, HEAVY}, planes=(FRIS,))
        assert stops and all(s.plane == FRIS and set(s.wants) & {SMALL, HEAVY} for s in stops)
        assert any({SMALL, HEAVY} <= set(s.wants) for s in stops)
        assert len({s.key for s in stops}) == len(stops)

    def test_all_of_a_camp_are_there_at_once(self):
        # (696.9, 7.9): one 笑面蝠 and two 嘻哈蝠. Up to 0.4.38 a shared camp counted as half a chance for each
        stop_ = next(s for s in collect_stops({500181}, planes=(FRIS,)) if s.position == (696.9, 7.9))
        assert stop_.wants == {500180: 1, 500181: 1} and stop_.members == {500180: 2, 500181: 1}
        assert collect_value(stop_, {500181}, set(), 0.3) == pytest.approx(0.3 / LOOK_SECONDS)
        # Nothing never caught any more: both 嘻哈蝠 count, one 笑面蝠
        both, one = (collect_value(stop_, set(), {s}, 0.3) for s in (500180, 500181))
        assert both == pytest.approx(2 * one)

    def test_every_camp_has_its_members(self):
        # Data of one client without the other: python -m dev_tools.pack_extract
        camps = {(source.id, fight[4]) for source in KiboSource.instances.values() for fight in camp_fights(source)}
        assert camps and all(species in {m[0] for m in PACKS.get(group, ())} for species, group in camps)

    def test_random_camps(self):
        # 炎灼角羊 lives in random camps only, once 群星的试炼·一 is done
        ram, valley = 500039, 100000
        done, unknown, before = ({s.position: s.wants for s in collect_stops({ram}, planes=(valley,), trial=trial)
                                  if ram in s.wants} for trial in (True, None, False))
        assert len(done) >= 6 and done.keys() == unknown.keys() and before == {}
        assert {w[ram] for w in done.values()} == {1} and {w[ram] for w in unknown.values()} == {0.5}
        assert collect_blockers({ram}, [], False) == {ram: 'trial'}
        assert collect_blockers({ram}, [], True) == collect_blockers({ram}, []) == {ram: 'locked'}

    def test_half_a_camp_by_night(self):
        owl = KiboSpecies.find('夜猫鸮').id
        night = [s for s in collect_stops({owl}, planes=(100000,), trial=True) if s.wants[owl] == 0.5]
        assert night
        half = collect_value(night[0], {owl}, set(), 0.3) * LOOK_SECONDS
        assert half == pytest.approx(1 - 0.7 ** 0.5)

    def test_boss_only(self):
        stops = collect_stops({SMALL, BOSS_ONLY}, planes=(FRIS,))
        assert collect_blockers({SMALL, BOSS_ONLY}, stops) == {BOSS_ONLY: 'boss'}


class TestTeam:
    # 木兜兜, 林蓬蓬 and 森浮浮 of 迷迹森林: level 56 to 58 on the lowest map level, 67 to 70 on the next one
    LOG, TREE, FLOAT = 500516, 500517, 500518

    def stops(self):
        return collect_stops({self.LOG, self.TREE, self.FLOAT}, planes=(FRIS,))

    def test_the_team_can_take_it(self):
        stops = self.stops()
        assert stops_for_team(stops, None, {}) == stops
        assert stops_for_team(stops, 80, {FRIS: 3}) == stops
        assert not any(s.late for s in stops)

    def test_too_strong_ones_are_left(self):
        stops = self.stops()
        assert stops_for_team(stops, 40, {}) == []
        # The level of the map decides, unknown it is the lowest one
        assert len(stops_for_team(stops, 60, {})) == len(stops) and stops_for_team(stops, 55, {FRIS: 3}) == []

    def test_a_little_too_strong_comes_last(self):
        stops = self.stops()
        levels = [camp.level(0) for s in stops for camp in near_camps(s.target)]
        left = stops_for_team(stops, min(levels) - LEVEL_MARGIN - LEVEL_UNSURE, {})
        # Only the species that stands there at that level
        assert 0 < len(left) < len(stops) and all(s.late and s.wants for s in left)
        assert not any(s.late for s in stops_for_team(stops, max(levels) - LEVEL_MARGIN, {}))

    def test_no_plate_to_tell(self, monkeypatch):
        import tasks.kibo.collect as collect
        stops = self.stops()
        level = max(camp.level(0) for s in stops for camp in near_camps(s.target))
        team = level - LEVEL_MARGIN - 1
        monkeypatch.setattr(collect, 'PLATELESS_SPECIES', {self.TREE, self.FLOAT, self.LOG})
        assert len(stops_for_team(stops, team, {})) < len(stops) == len(stops_for_team(stops, team + 1, {}))


class TestValue:
    def test_more_species_first(self):
        one, two = stop('a', {SMALL: 1.}), stop('b', {SMALL: 1., HEAVY: 1.})
        first = {SMALL, HEAVY}
        assert collect_value(two, first, set(), 0.3, 30) > collect_value(one, first, set(), 0.3, 30)

    def test_never_caught_before_more(self):
        near, far = stop('a', {SMALL: 1.}), stop('b', {HEAVY: 1.})
        assert collect_value(far, {HEAVY}, {SMALL}, 0.3, 60) > collect_value(near, {HEAVY}, {SMALL}, 0.3, 20)
        assert collect_value(near, {HEAVY}, set(), 0.3) == 0

    def test_what_a_stop_brings(self):
        # 焰灵偶's camp of 12-26 00:16, 14 s of way: met 1.2 times a minute, and she was there for 121 s
        there, wanted = stop('a', {SMALL: 1.}), ({SMALL}, set(), 0.48, 14)
        caught, seconds = collect_yield(there, *wanted)
        assert 60 * collect_value(there, *wanted) == pytest.approx(1.2) and 50 < seconds < 55
        assert 60 * caught / seconds == pytest.approx(0.22, abs=0.01)
        # Nothing wanted there: only the way and the look
        assert collect_yield(there, {HEAVY}, set(), 0.48, 0.) == (0., LOOK_SECONDS)

    def test_the_region_that_gains_more(self):
        near, far = stop('a', {SMALL: 1.}), stop('b', {HEAVY: 1.})
        first = {SMALL, HEAVY}
        gains = {SMALL: 0.5, HEAVY: 1.6}
        assert collect_value(far, first, set(), 0.3, 60, gains) > collect_value(near, first, set(), 0.3, 20, gains)
        # One no region counts comes behind the average
        assert collect_value(near, first, set(), 0.3, 20, {HEAVY: 1.}) < collect_value(far, first, set(), 0.3, 20,
                                                                                       {HEAVY: 1.})
        # Catches two to five bring nothing there
        assert collect_value(near, set(), {SMALL}, 0.3, 20, gains) == collect_value(near, set(), {SMALL}, 0.3, 20)

    def test_travel(self):
        s = stop('a', {SMALL: 1.}, position=(12., 0.))
        assert s.way(FRIS, (0., 0.)) == pytest.approx((2.6, 2.6))
        assert s.way(100000, (0., 0.)) == pytest.approx((40., 10.))


def test_rare_kibo_is_no_stop():
    # 珍迹 is up to SpecialKibo.Rare, a plain throw at its spot is not
    from tasks.kibo.collect import collect_blockers, collect_stops
    from tasks.kibo.special import RARE_SPECIES
    assert collect_stops(RARE_SPECIES) == []
    assert collect_blockers(RARE_SPECIES, []) == {s: 'rare' for s in RARE_SPECIES}


class _Run(KiboCatch):
    """Walks and catches from a table: stop key -> kibo standing there"""
    def __init__(self, tmp_path, there):
        self.config = SimpleNamespace(is_template_config=True, config_name='t', GrowTeamLevel=SimpleNamespace(
            update=lambda: None, Value=0))
        self.minimap = SimpleNamespace(plane=FRIS, position=(0., 0.))
        self.unreachable = ()
        self._catch_record = KiboCatchRecord(ConfigFile('t', 'kibo_catch', folder=str(tmp_path)))
        self.there = there
        self.cards = 0
        self.visited = []
        self.looks = []

    def kibo_trial_done(self):
        return True

    def kibo_collect_state(self):
        return FarmState()

    def farm_goto_spot(self, spot):
        self.visited.append(spot.key)
        self.walk_given_up = 'no nearer' if spot.key in self.unreachable else ''
        return not self.walk_given_up

    def kibo_caught_add(self, spot, times=1):
        pass

    def farm_wild_spot(self, spot, goal=None, pack=False, **kwargs):
        self.looks.append(pack)
        here = self.there.get(spot.key, [])
        for ident in list(here):
            if (self._catch_record.count(ident) or 0) < goal:
                here.remove(ident)
                self.cards += 1
                self._catch_record.caught(ident)
                self.caught_kibo = KiboSpecies.instances[ident]
                return 'caught'
        return 'none'


class TestRun:
    @pytest.fixture
    def stops(self, monkeypatch):
        import tasks.kibo.collect as collect
        stops = [stop('near', {SMALL: 1.}, (10., 0.)), stop('far', {HEAVY: 1., SMALL: 1.}, (300., 0.))]
        monkeypatch.setattr(collect, 'collect_stops', lambda species, locked=(), planes=(), trial=None: list(stops))
        return stops

    def test_each_once(self, tmp_path, stops):
        run = _Run(tmp_path, {'near': [SMALL], 'far': [HEAVY, SMALL]})
        run.config.turn = Turn('KiboCollect')
        assert run.kibo_collect({SMALL, HEAVY}, goal=1) == 2
        assert run.config.turn.found == 2
        # 小岩蹄 had its catch at the first stop, no second card on it
        assert run.visited == ['near', 'far'] and run.cards == 2
        # Nothing left to look for at either, no look round after the catch
        assert run.looks == [False, False]
        # What attacks on the way and is not proven ordinary is not fought
        assert run.field_strict()

    def test_one_a_lock_showed_as_done_is_out_of_the_plan(self, tmp_path, stops):
        run = _Run(tmp_path, {})
        catch = run.farm_wild_spot

        def full(spot, goal=None, **kwargs):
            run._farm_full |= {SMALL}
            return catch(spot, goal=goal, **kwargs)
        run.farm_wild_spot = full
        assert run.kibo_collect({SMALL}, goal=1) == 0 and run.visited == ['near']
        # The stop with the other one is still walked to, for that one
        assert run.kibo_collect({SMALL, HEAVY}, goal=1) == 0 and run.visited == ['near', 'far']
        run._farm_full = {HEAVY}
        assert run.collect_species(stops[1], 1).id == SMALL

    @pytest.mark.parametrize('special', [True, False])
    def test_a_special_elite_at_the_stop(self, tmp_path, stops, special):
        """No task walks up to it: that is no stop out of reach, and it is not looked for again at once"""
        run, state = _Run(tmp_path, {'far': [HEAVY]}), FarmState()
        run.unreachable, run.FAILURES_IN_ROW = ('near',), 1
        run.kibo_collect_state = lambda: state
        run.special_elite_at = lambda plane, position: special and position == (10., 0.)
        assert run.kibo_collect({SMALL, HEAVY}, goal=1) == special
        assert run.visited == (['near', 'far'] if special else ['near'])
        if special:
            assert state.ready['near'] - time.time() == pytest.approx(LEFT_SECONDS, abs=30)

    def test_held_in_a_fight(self, tmp_path, stops):
        run = _Run(tmp_path, {'near': [SMALL], 'far': [HEAVY, SMALL]})
        heres, pick = [], run.collect_pick
        run.collect_pick = lambda *args: heres.append(args[6]) or pick(*args)
        look = run.farm_wild_spot

        def refused(spot, **kwargs):
            run.world_held = 'fight' if spot.key == 'near' else ''
            return 'refused' if spot.key == 'near' else look(spot, **kwargs)
        run.farm_wild_spot = refused
        assert run.kibo_collect({SMALL, HEAVY}, goal=1) == 2 and run.visited == ['near', 'far']
        # Not the plan before the first stop: where she stands is no start of the way to the second one
        assert heres[-2:] == [(0., 0.), None] or heres[-3:] == [(0., 0.), None, (0., 0.)]

    def test_more_on_the_way(self, tmp_path, stops):
        run = _Run(tmp_path, {'near': [SMALL], 'far': [HEAVY, SMALL]})
        run.config.turn = Turn('KiboCollect')
        assert run.kibo_collect({SMALL, HEAVY}, goal=5) == 2
        # The second one of a species is no find
        assert run.config.turn.found == 2 < run.cards
        assert run.cards == 3 and run._catch_record.count(SMALL) == 2
        # The short look after a catch
        assert run.looks == [False, True, False, True, True]

    def test_map_after_map(self, tmp_path, monkeypatch):
        import tasks.kibo.collect as collect
        stops = [stop('near', {SMALL: 1.}, (10., 0.)), stop('valley', {HEAVY: 1.}, plane=100000)]
        monkeypatch.setattr(collect, 'collect_stops', lambda species, locked=(), planes=(), trial=None: list(stops))
        run = _Run(tmp_path, {'near': [SMALL], 'valley': [HEAVY]})
        assert run.kibo_collect({SMALL, HEAVY}, goal=1, planes=(100000, FRIS)) == 2
        assert run.visited == ['valley', 'near']

    def test_far_stop_by_its_worth(self, tmp_path, monkeypatch):
        """A long walk has no rule against it: some species have far stops only"""
        import tasks.kibo.collect as collect
        stops = [stop('far', {SMALL: 3., HEAVY: 3.}, (400., 0.), metres=400.), stop('near', {SMALL: .1}, (20., 0.))]
        monkeypatch.setattr(collect, 'collect_stops', lambda species, locked=(), planes=(), trial=None: list(stops))
        for share, order in ((.1, ['far', 'near']), (1., ['near', 'far'])):
            stops[1].wants = {SMALL: share}
            run = _Run(tmp_path, {'near': [], 'far': []})
            run.kibo_collect({SMALL, HEAVY}, planes=(FRIS,))
            assert run.visited == order

    def test_visit_before_the_camp_is_back_teaches_nothing(self):
        state, camp, back = FarmState(now=0.), stop('a', {SMALL: 1.}), FIGHT_REBORN_SECONDS
        state.learn(camp, True, refill=back, now=20000.)
        state.learn(camp, False, refill=back, now=20000. + back / 2)
        assert state.learned == {'a': [1, 1]}
        state.learn(camp, False, refill=back, now=20000. + back)
        assert state.learned == {'a': [2, 1]}

    def test_often_visited_is_learnt_too(self):
        """The time runs from the last visit that counted, not from the last one"""
        state, camp, back = FarmState(now=0.), stop('a', {SMALL: 1.}), FIGHT_REBORN_SECONDS
        for k in range(14):
            state.learn(camp, False, refill=back, now=20000. + k * back / 4)
        assert state.learned == {'a': [4, 0]}

    def test_empty_looks_of_an_old_version(self, tmp_path):
        file = ConfigFile('t', 'kibo_collect', folder=str(tmp_path))
        file.save({'learned': {'a': [3, 0], 'b': [4, 1]}})
        state = FarmState(file)
        assert state.learned == {'b': [1, 1]}
        state.learn(stop('a', {SMALL: 1.}), False)
        state.save()
        assert FarmState(file).learned == {'a': [1, 0], 'b': [1, 1]}

    def test_camp_is_back_after_a_teleport(self, tmp_path, stops):
        """Ten minutes after the catch, but the client shows the kibo only after a teleport later than that"""
        run, state = _Run(tmp_path, {}), FarmState()
        now = time.time()
        for stop_ in stops:
            state.wait_respawn(stop_, stop_.back(now - 700))
        ready = lambda: run.collect_ready(stops, (FRIS,), state, {SMALL, HEAVY}, set())
        run._farm_synced_at = now - 300
        assert not ready()
        run._farm_synced_at = now - 50
        assert ready() == stops
        # A new run: other tasks moved her in between
        run._farm_synced_at = 0.
        assert ready() == stops

    def test_unreachable_for_the_day(self, tmp_path, stops):
        run = _Run(tmp_path, {'near': [SMALL], 'far': [HEAVY]})
        run.unreachable, state = ('near',), FarmState()
        run.kibo_collect_state = lambda: state
        run.kibo_collect({SMALL, HEAVY}, goal=1)
        # Once may be the host, again later. Twice is a bad way
        assert not state.unreachable and state.ready['near'] < time.time() + WALK_RETRY + 1
        state.ready.clear()
        run.kibo_collect({SMALL, HEAVY}, goal=1)
        assert state.unreachable == {'near'} and run.visited.count('near') == 2
        state.ready.clear()
        run.kibo_collect({SMALL, HEAVY}, goal=1)
        assert run.visited.count('near') == 2

    def test_near_only_teaches_nothing(self, tmp_path, stops):
        """Looked from 15 m, nothing seen: no word about the camp, but a second walk like that ends it for the day"""
        run, state = _Run(tmp_path, {}), FarmState()
        run.kibo_collect_state = lambda: state
        run.farm_near_only = True
        stops.pop()
        run.kibo_collect({SMALL})
        assert state.learned == {} and state.given_up == {'near': 1}
        run.farm_near_only = False
        state.ready.clear()
        run.kibo_collect({SMALL}, limit=1)
        assert state.learned == {'near': [1, 0]}

    def test_no_place_shows_the_camp(self, tmp_path, stops):
        """High above the ground: out of this round, and not a word about it in the memory"""
        run, state = _Run(tmp_path, {'far': [HEAVY]}), FarmState()
        run.kibo_collect_state = lambda: state
        walk = run.farm_goto_spot

        def goto(spot):
            run.kibo_no_stand = spot.key == 'near'
            return walk(spot) and not run.kibo_no_stand
        run.farm_goto_spot = goto
        run.kibo_collect({SMALL, HEAVY}, goal=1)
        assert run.visited.count('near') == 1 and 'far' in run.visited
        assert not {'near'} & (state.ready.keys() | state.learned.keys() | state.missed.keys() | state.given_up.keys())
        # Nothing else is left: the day is over for it, and the next round asks again
        stops.pop()
        run.visited.clear()
        assert run.kibo_collect({SMALL}, goal=1) == 0 and run.visited == ['near'] and run.collect_closed
        assert run.kibo_collect({SMALL}, goal=1) == 0 and run.visited == ['near', 'near']

    @pytest.mark.parametrize('unsure', [False, True])
    def test_a_camp_up_high_not_in_sight(self, tmp_path, stops, unsure):
        run, state = _Run(tmp_path, {}), FarmState()
        run.kibo_collect_state = lambda: state
        run.kibo_unsure = lambda: unsure
        stops.pop()
        run.kibo_collect({SMALL}, goal=1)
        # Empty is only what was in sight; both have their time until the next look
        assert state.learned == ({} if unsure else {'near': [1, 0]})
        assert 'near' in state.ready and not run.collect_closed

    def test_route_length(self, tmp_path, monkeypatch):
        """The straight line says near, the way is round a mountain. Planned once for the stops that come out first"""
        import tasks.kibo.collect as collect
        landing = SimpleNamespace(id=7, landing=(1000., 0.))
        stops = [stop(name, {SMALL: 1.}, (1000. + 20 * k, 50.), metres=60. + 6 * k)
                 for k, name in enumerate('abcdefgh')]
        for s in stops:
            s.landings = (landing,)
        planned = []

        def metres(plane, a, b):
            planned.append(b)
            return 900. if b == stops[0].position else 71.

        monkeypatch.setattr(collect, 'route_metres', metres)
        run, state = _Run(tmp_path, {}), FarmState()
        value = (stops, (FRIS,), state, {SMALL}, set(), 100000, None)
        assert run.collect_pick(*value).key == 'b' and len(planned) == 2
        # Known the next time
        assert run.collect_pick(*value).key == 'b' and len(planned) == 2
        assert state.ways == {'a@7': 900., 'b@7': 71.}

    def test_no_way_on_foot(self, tmp_path, monkeypatch):
        """No route from the landing: only for a mount that flies (101000 (-162, 238), 12-23)"""
        import tasks.kibo.collect as collect
        there = stop('a', {SMALL: 1.}, (30., 0.))
        there.teleport = SimpleNamespace(id=7, landing=(1000., 0.))
        there.landings = (there.teleport,)
        monkeypatch.setattr(collect, 'route_metres', lambda *args: math.inf)
        run, state = _Run(tmp_path, {}), FarmState()
        value = ([there], (FRIS,), state, {SMALL}, set(), FRIS, (0., 0.))
        assert run.collect_pick(*value) is None and state.ways == {'a@7': -1.}
        run.nav_fly_has_stamina = False
        assert run.collect_pick(*value) is there

    def test_fastest_map_first(self, tmp_path):
        run, state, valley = _Run(tmp_path, {}), FarmState(), 100000
        # One far stop for a new species, against five of one other species and two of a third on the other map
        far = [stop('far', {HEAVY: 1.}, metres=900.)]
        near = [stop(f'near{k}', {SMALL: 1.}, (30. * k, 0.), plane=valley) for k in range(5)]
        near += [stop(f'float{k}', {500518: 1.}, (30. * k, 40.), plane=valley) for k in range(2)]

        def order(stops, first, more=frozenset()):
            return run.collect_fastest(stops, (FRIS, valley), state, set(first), set(more))
        wanted = {HEAVY, SMALL, 500518}
        assert order(far + near, wanted) == (valley, FRIS)
        # A species is new once: five stops of one bring less than one stop each of five
        five = [500516, 500517, 500518, SMALL, HEAVY]
        each = [stop(f'near{k}', {s: 1.}, (30. * k, 0.), plane=valley) for k, s in enumerate(five)]
        assert 0 < run.collect_rate(near[:5], state, {SMALL}, set()) < run.collect_rate(each, state, set(five), set())
        assert run.collect_rate([], state, wanted, set()) == 0
        # Nothing new on the other map: it waits, whatever second catches it has
        assert order(far + near, {HEAVY}, {SMALL, 500518}) == (FRIS, valley)
        # Nothing new on either: by the second catches
        assert order(far + near, (), wanted) == (valley, FRIS)
        # Nothing at all: as the maps came
        assert order(far + near, ()) == (FRIS, valley)

    def test_run_starts_with_the_fastest_map(self, tmp_path, monkeypatch):
        import tasks.kibo.collect as collect
        stops = [stop('far', {HEAVY: 1.}, metres=900.), stop('near', {SMALL: 1.}, (10., 0.), plane=100000)]
        monkeypatch.setattr(collect, 'collect_stops', lambda species, locked=(), planes=(), trial=None: list(stops))
        for fastest, visited in ((False, ['far', 'near']), (True, ['near', 'far'])):
            run = _Run(tmp_path / str(fastest), {'near': [SMALL], 'far': [HEAVY]})
            run.kibo_collect({SMALL, HEAVY}, goal=1, planes=(FRIS, 100000), fastest=fastest)
            assert run.visited == visited

    def test_stops_with_the_last_places(self, tmp_path, stops, monkeypatch):
        import tasks.kibo.collect as collect
        run = _Run(tmp_path, {'near': [SMALL], 'far': [HEAVY]})
        monkeypatch.setattr(collect, 'kibo_room_special', lambda config: run.cards > 0)
        assert run.kibo_collect({SMALL, HEAVY}, goal=1) == 1
        assert run.visited == ['near'] and run.kibo_box_full

    def test_plan_in_the_log(self, tmp_path, stops, monkeypatch):
        lines = []
        monkeypatch.setattr('tasks.kibo.farm.logger.info', lines.append)
        run = _Run(tmp_path, {})
        run.collect_plan(stops, (FRIS,), FarmState(), {SMALL, HEAVY}, set())
        lines = [line for line in lines if line.startswith('Plan')]
        assert run.visited == [] and [line.split(',')[0] for line in lines] == [
            'Plan 1: 弗利斯城邦 near (10', 'Plan 2: 弗利斯城邦 far (300']
        assert 'way 2 s with 2 s of walk, chance 30%' in lines[0]

    def test_nothing_left(self, tmp_path, stops):
        run = _Run(tmp_path, {})
        for s in (SMALL, HEAVY):
            run._catch_record.set(s, 5)
        assert run.kibo_collect({SMALL, HEAVY}) == 0
        assert run.visited == []

    def test_in_sight_and_not_selected(self, tmp_path, stops):
        run, looks = _Run(tmp_path, {}), []

        def visit(*answers):
            looks[:] = answers

            def spot(*args, **kwargs):
                result, run.kibo_spot_sighted, run.knocked_out = looks.pop(0)
                run.caught_times, run.caught_kibo = 1, KiboSpecies.instances[SMALL]
                return result
            run.farm_wild_spot = spot
            return run.collect_visit(stops[0], card='cheapest', reserve=0, goal=1)
        # A second aim at once, and not an empty camp after it either
        assert visit(('none', True, 0), ('none', True, 0)) == 'missed' and not looks
        assert visit(('none', True, 0), ('none', False, 0)) == 'missed' and not looks
        run.collect_left = lambda stop, goal: (set(), set())
        assert visit(('none', True, 0), ('caught', True, 0)) == 'caught' and not looks
        # The one in sight had them all
        assert visit(('none', True, 0), ('full', True, 0), ('full', True, 0)) == 'none' and not looks
        # Nobody there, or she is down: one look
        assert visit(('none', False, 0)) == 'none' and visit(('none', True, 1)) == 'missed'

    @pytest.mark.parametrize('late', [True, False])
    def test_a_late_picture_tells_nothing_of_the_stop(self, tmp_path, stops, late):
        run, state = _Run(tmp_path, {}), FarmState()
        run.kibo_collect_state = lambda: state
        run.kibo_unsure = lambda: False

        def spot(*args, **kwargs):
            run.aim_late = late
            return 'none'
        run.farm_wild_spot = spot
        run.kibo_collect({SMALL, HEAVY})
        assert bool(state.learned) == (not late)

    @pytest.mark.parametrize('late, thrown, knocked, counts', [
        (True, [], 0, False), (False, [], 0, True),
        # A card that missed counts whatever ended the last aim, and so does a kibo that beat her
        (True, ['missed'], 0, True), (True, [], 1, True)])
    def test_seen_and_aimed_at_too_late(self, tmp_path, stops, late, thrown, knocked, counts, monkeypatch):
        """It is there, but no card missed it: no visit less today, and back soon"""
        import tasks.kibo.collect as collect
        run, state = _Run(tmp_path, {}), FarmState()
        run.kibo_collect_state = lambda: state
        run.kibo_unsure = lambda: False
        state.missed = {s.key: collect.MISSED_VISITS - 1 for s in stops}
        monkeypatch.setattr(run, 'collect_uncounted', lambda *args: 0 if counts else pytest.fail('nothing to count'))

        def visit(stop, **kwargs):
            run.aim_late, run._collect_thrown, run.knocked_out = late, thrown, knocked
            return 'missed'
        run.collect_visit = visit
        now = time.time()
        run.kibo_collect({SMALL, HEAVY})
        for s in stops:
            assert state.missed[s.key] == collect.MISSED_VISITS - (not counts)
            assert state.ready[s.key] - now == pytest.approx(
                collect.EMPTY_RETRY if counts else collect.MISSED_RETRY, abs=60)
            # The camp is not empty
            assert state.learned[s.key]

    def test_full_boxes_tell_nothing_of_the_stop(self, tmp_path, stops):
        run, state = _Run(tmp_path, {}), FarmState()
        run.kibo_collect_state = lambda: state
        run.farm_wild_spot = lambda *args, **kwargs: 'box_full'
        state.missed['near'] = 1
        run.kibo_collect({SMALL, HEAVY})
        assert run.visited == ['near'] and run.kibo_box_full
        assert not state.ready and not state.learned and state.missed == {'near': 1}

    @pytest.mark.parametrize('result', ['none', 'refused'])
    def test_a_bar_that_star_link_does_not_select(self, tmp_path, stops, result):
        # It may be an enemy beside an empty camp: one try, and neither a missed visit nor an empty camp
        run, state, tries = _Run(tmp_path, {}), FarmState(), []
        run.kibo_collect_state = lambda: state
        run.kibo_spot_bar, run.kibo_seen, run.knocked_out = True, False, 0
        run.farm_wild_spot = lambda *args, **kwargs: tries.append(1) or result
        state.missed['near'] = 1
        before = time.time()
        run.kibo_collect({SMALL, HEAVY})
        assert len(tries) == 2 and state.missed == {'near': 1, 'far': 0} and not state.learned
        assert all(before + EMPTY_RETRY <= ready <= time.time() + EMPTY_RETRY for ready in state.ready.values())
        # A card flew before the mode shut again: that was a kibo
        run.kibo_seen = True
        if result == 'refused':
            assert run.collect_visit(stops[0], card='cheapest', reserve=0, goal=1) == 'missed'

    def test_back_once_to_those_that_attack(self, tmp_path, stops, monkeypatch):
        # Their alarm is over 5 minutes later. The stop stays open for the day
        monkeypatch.setattr('tasks.kibo.collect.attackers_near', lambda plane, position: [1])
        run, state, waits = _Run(tmp_path, {}), FarmState(), []
        run.kibo_collect_state = lambda: state
        stops.pop()
        done = []

        def visit(stop, **kwargs):
            done.append(state.ready.pop('near', None))
            return 'bar'
        run.collect_visit = visit
        wait_kibo = state.wait_kibo

        def wait(stop, until):
            waits.append(until - time.time())
            wait_kibo(stop, time.time() - 1 if len(waits) < 3 else until)
        state.wait_kibo = wait
        run.kibo_collect({SMALL})
        assert waits == pytest.approx([MISSED_RETRY, EMPTY_RETRY, EMPTY_RETRY], abs=30)
        assert not state.missed.get('near') and not run.collect_closed

    def test_a_special_kibo_left_beside_the_stop(self, tmp_path, stops):
        run, state = _Run(tmp_path, {}), FarmState()
        run.kibo_collect_state = lambda: state
        run.farm_wild_spot = lambda *args, **kwargs: 'special'
        state.missed['near'] = 1
        before = time.time()
        run.kibo_collect({SMALL, HEAVY})
        # No missed visit and no empty camp, back once the special one no longer rests
        assert run.visited == ['near', 'far'] and state.missed == {'near': 1, 'far': 0} and not state.learned
        assert all(before + LEFT_SECONDS <= ready <= time.time() + LEFT_SECONDS for ready in state.ready.values())
        assert not run.collect_closed

    def test_too_strong_by_its_plate(self, tmp_path, stops):
        run, state = _Run(tmp_path, {}), FarmState()
        run.kibo_collect_state = lambda: state
        run.farm_wild_spot = lambda *args, **kwargs: 'strong'
        run.kibo_collect({SMALL, HEAVY})
        # Once a day, and not taken for an empty camp
        assert run.visited == ['near', 'far'] and state.missed == {'near': MISSED_VISITS, 'far': MISSED_VISITS}
        state.ready.clear()
        run.kibo_collect({SMALL, HEAVY})
        assert run.visited == ['near', 'far'] and run.collect_closed

    @pytest.mark.parametrize('result', KIBO_OVER)
    def test_no_card_for_the_one_there(self, tmp_path, stops, result):
        run, state = _Run(tmp_path, {}), FarmState()
        run.kibo_collect_state = lambda: state
        run.farm_wild_spot = lambda *args, **kwargs: result
        run.kibo_collect({SMALL, HEAVY})
        assert run.visited == ['near', 'far'] and state.missed == {'near': MISSED_VISITS, 'far': MISSED_VISITS}

    def test_closed_for_the_day(self, tmp_path, stops):
        run, state = _Run(tmp_path, {}), FarmState()
        run.kibo_collect_state = lambda: state
        state.missed['near'] = MISSED_VISITS
        # The other one was only empty, it is looked at again
        run.kibo_collect({SMALL, HEAVY})
        assert run.visited == ['far'] and not run.collect_closed
        # No way there on foot, or given up on it
        stops[1].metres = math.inf
        assert run.collect_all_closed(stops, state, {SMALL})
        stops[1].metres = 60.
        state.given_up['far'] = 2
        assert run.collect_all_closed(stops, state, {SMALL}) and not run.collect_all_closed(stops, state, {BOSS_ONLY})

    def test_a_little_too_strong_after_the_others(self, tmp_path, stops):
        run = _Run(tmp_path, {'near': [SMALL], 'far': [HEAVY, SMALL]})
        stops[0].late = True
        assert run.collect_ready(stops, (FRIS,), FarmState(), {SMALL, HEAVY}, set()) == stops[1:]
        assert run.collect_ready(stops[:1], (FRIS,), FarmState(), {SMALL, HEAVY}, set()) == stops[:1]

    def test_missed_again_and_again(self, tmp_path, stops):
        """A kibo no card catches: a few visits a day, not one every five minutes until the cards are gone"""
        run = _Run(tmp_path, {})
        state, waits = FarmState(), []
        run.kibo_collect_state = lambda: state
        run.collect_visit = lambda stop, **kwargs: 'missed'
        stops.pop()
        for _ in range(MISSED_VISITS + 2):
            before = time.time()
            run.kibo_collect({SMALL})
            waits.append(state.ready.pop('near', before) - before)
        assert run.visited == ['near'] * MISSED_VISITS
        # The real clock runs along: a slow machine may lose some seconds between the two looks at it
        assert waits == pytest.approx([MISSED_RETRY, EMPTY_RETRY, EMPTY_RETRY, 0, 0], abs=30)
