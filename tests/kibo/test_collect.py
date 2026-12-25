import math
import time
from types import SimpleNamespace

import pytest

from module.config.config_file import ConfigFile
from tasks.kibo.catch_record import KiboCatchRecord
from tasks.kibo.collect import (
    EMPTY_RETRY, LOOK_SECONDS, MISSED_RETRY, MISSED_VISITS, CollectStop, collect_blockers, collect_stops,
    collect_value, stops_for_team)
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
        monkeypatch.setattr(collect, 'collect_stops', lambda species, locked=(), planes=(): list(stops))
        return stops

    def test_each_once(self, tmp_path, stops):
        run = _Run(tmp_path, {'near': [SMALL], 'far': [HEAVY, SMALL]})
        assert run.kibo_collect({SMALL, HEAVY}, goal=1) == 2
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

    def test_more_on_the_way(self, tmp_path, stops):
        run = _Run(tmp_path, {'near': [SMALL], 'far': [HEAVY, SMALL]})
        assert run.kibo_collect({SMALL, HEAVY}, goal=5) == 2
        assert run.cards == 3 and run._catch_record.count(SMALL) == 2
        # The short look after a catch
        assert run.looks == [False, True, False, True, True]

    def test_map_after_map(self, tmp_path, monkeypatch):
        import tasks.kibo.collect as collect
        stops = [stop('near', {SMALL: 1.}, (10., 0.)), stop('valley', {HEAVY: 1.}, plane=100000)]
        monkeypatch.setattr(collect, 'collect_stops', lambda species, locked=(), planes=(): list(stops))
        run = _Run(tmp_path, {'near': [SMALL], 'valley': [HEAVY]})
        assert run.kibo_collect({SMALL, HEAVY}, goal=1, planes=(100000, FRIS)) == 2
        assert run.visited == ['valley', 'near']

    def test_far_stop_by_its_worth(self, tmp_path, monkeypatch):
        """A long walk has no rule against it: some species have far stops only"""
        import tasks.kibo.collect as collect
        stops = [stop('far', {SMALL: 3., HEAVY: 3.}, (400., 0.), metres=400.), stop('near', {SMALL: .1}, (20., 0.))]
        monkeypatch.setattr(collect, 'collect_stops', lambda species, locked=(), planes=(): list(stops))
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

    def test_plan_in_the_log(self, tmp_path, stops, monkeypatch):
        lines = []
        monkeypatch.setattr('tasks.kibo.farm.logger.info', lines.append)
        run = _Run(tmp_path, {})
        run.collect_plan(stops, (FRIS,), FarmState(), {SMALL, HEAVY}, set())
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
            waits.append(round(state.ready.pop('near', before) - before))
        assert run.visited == ['near'] * MISSED_VISITS
        assert waits == [MISSED_RETRY, EMPTY_RETRY, EMPTY_RETRY, 0, 0]
