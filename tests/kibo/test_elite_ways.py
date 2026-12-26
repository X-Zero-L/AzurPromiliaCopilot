"""
A way of a task to an elite of the open world ends outside its alarm until a look showed no special kibo there. 12-26
07:10 a 星彩 elite: all four tasks that go to elites would have landed beside it, with the own kibo out.
"""
from types import SimpleNamespace

import numpy as np
import pytest

from module.config.config import Config
from tasks.kibo import special
from tasks.kibo.special import ELITE_LAND, ELITE_OFF
from tasks.kibo.special_record import PLACE_TRIES, SpecialPlaces
from tasks.map.control.control import MapControl
from tasks.map.control.waypoint import KeepOff, Waypoint
from tasks.map.route.planner import RouteStop
from tasks.map.world.world import World
from tasks.world.keywords import WorldBoss
from tests.kibo.test_special import tmp_places

ELITE = WorldBoss.find('蓝羽西格尼')
KEEP = KeepOff(ELITE.position, ELITE_OFF, ELITE_LAND)
END = Waypoint(ELITE.position, threshold=3.)


class Task(World):
    """
    Args:
        sign (bool): If the marker of a special kibo shows at the look
        state (str): What the button of the own kibo shows
    """

    def __init__(self, sign=False, state='out', here=(200., 300.), plane=ELITE.plane_id):
        super().__init__(Config('template'), device=SimpleNamespace(
            image=np.zeros((720, 1280, 3), np.uint8), screenshot=lambda: None))
        self.sign, self.state, self.log, self.results = sign, state, [], []
        self.__dict__['minimap'] = SimpleNamespace(plane=plane, position=here, observer=None)
        self._special_armed = True

    def is_in_main(self):
        return True

    def ensure_on_foot(self):
        self.log.append('foot')

    def follower_state(self):
        return self.state

    def follower_set(self, out):
        self.log.append('out' if out else 'away')
        self.state = 'out' if out else 'away'

    def is_special_marker(self):
        return self.sign


@pytest.fixture(autouse=True)
def walks(monkeypatch):
    """The walk itself, written down: where to and what it keeps off"""
    monkeypatch.setattr(special, '_ELITE_LOOKS', {})
    monkeypatch.setattr(special, '_LEFT', [])
    monkeypatch.setattr(special, '_FOLLOWER_DUE', [])

    def goto(self, *waypoints):
        self.log.append(([tuple(w.position) for w in waypoints], waypoints[-1].keep_off))
        if self.results:
            return self.results.pop(0)
        end = waypoints[-1]
        self.minimap.position = tuple(end.position) if end.keep_off is None else (ELITE.position[0] + ELITE_OFF, 308.)
        return ['arrive'] * len(waypoints)

    monkeypatch.setattr(MapControl, 'goto', goto)
    return tmp_places(monkeypatch)


def test_a_look_before_the_last_metres():
    main = Task()
    # Two corners outside, one inside
    via = [(100., 300.), (60., 308.), (30., 309.)]
    assert main.goto(*via, END) == ['arrive'] * 4
    first, *look, last = main.log
    assert first == ([*via, ELITE.position], KEEP) and look == ['foot', 'away']
    assert last == ([via[-1], ELITE.position], None)
    # It comes out after the next teleport, the fight is without it
    assert special._FOLLOWER_DUE


def test_one_look_an_hour():
    main = Task()
    main.goto(END)
    main.log, main.minimap.position = [], (200., 300.)
    assert main.goto(END) == ['arrive'] and main.log == [([ELITE.position], None)]
    special._ELITE_LOOKS[ELITE.id] -= special.ELITE_SECONDS + 1
    main.log, main.minimap.position = [], (200., 300.)
    main.goto(END)
    assert main.log[0][1] == KEEP


def test_a_special_one_shows():
    main = Task(sign=True)
    assert main.goto((100., 300.), END) == ['arrive', 'is_special_marker']
    assert len([step for step in main.log if isinstance(step, tuple)]) == 1
    # Looked at again on the next way
    assert not special._ELITE_LOOKS


def test_it_is_seen_or_a_fight_begins_on_the_way():
    main = Task()
    main.results = [['arrive', 'is_world_combat']]
    assert main.goto((100., 300.), END) == ['arrive', 'is_world_combat'] and len(main.log) == 1


@pytest.mark.parametrize('kept', ['row', 'over', 'left'])
def test_no_way_to_a_special_one(kept):
    """Left there by a try before: no task walks up to it, special_go_back() does"""
    main = Task()
    if kept == 'left':
        special.special_left_add(ELITE.plane_id, ELITE.position)
    else:
        places = SpecialPlaces.for_config(main.config)
        row = places.add(ELITE.plane_id, (21., 311.))
        row['tries'] = PLACE_TRIES if kept == 'over' else 1
        places.save()
    assert main.goto((100., 300.), END) == ['special'] and not main.log
    # The catcher goes there, with the distance of its own ways
    main._special_way = True
    assert main.goto(END) == ['arrive']


@pytest.mark.parametrize('change', [
    dict(here=(40., 308.)), dict(plane=100000), dict(armed=False), dict(watch=False), dict(end=(60., 308.))])
def test_other_ways_are_as_they_were(change):
    main = Task(here=change.get('here', (200., 300.)), plane=change.get('plane', ELITE.plane_id))
    main._special_armed, main.SPECIAL_WATCH = change.get('armed', True), change.get('watch', True)
    end = Waypoint(change.get('end', ELITE.position), threshold=3.)
    assert main.goto(end) == ['arrive'] and main.log == [([tuple(end.position)], None)]


def test_one_without_a_special_form():
    boss = WorldBoss.find('巨刺凶鸟')
    main = Task(plane=boss.plane_id)
    main.goto(Waypoint(boss.position, threshold=3.))
    assert main.log == [([boss.position], None)]


@pytest.mark.parametrize('state, steps', [('away', ['foot']), ('', ['foot'])])
def test_the_own_kibo_stays_as_it_is(state, steps):
    main = Task(state=state)
    main.goto(END)
    assert [step for step in main.log if isinstance(step, str)] == steps and not special._FOLLOWER_DUE


@pytest.mark.parametrize('sign', [False, True])
def test_the_walk_of_a_route(monkeypatch, sign):
    """WorldFight, WorldExplore, the farms and BossDaily all come here"""
    main = Task(sign=sign)
    monkeypatch.setattr(main, 'world_walk_floor_height', lambda plane, position, height: height)
    monkeypatch.setattr(main, 'world_pocket_corridor', lambda *args: None)
    handled = []

    def handle():
        # Left there: no second way up to it
        handled.append(1)
        special.special_left_add(ELITE.plane_id, ELITE.position)
        return False

    monkeypatch.setattr(main, 'handle_special_marker', handle)
    handle.__name__ = 'handle_special_marker'
    result = main.route_walk([], RouteStop(tuple(ELITE.position), 'elite'))
    assert result == ('special' if sign else 'arrive') and len(handled) == sign
