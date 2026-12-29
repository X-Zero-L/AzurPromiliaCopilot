"""Standing outside of the alarm of kibo that attack by themselves"""
import math
from dataclasses import replace
from functools import partial
from types import SimpleNamespace

import numpy as np
import pytest

from tasks.combat.field import SHUT_STEP_TURNS, FieldCombat
from tasks.kibo import kibo as kibo_module
from tasks.kibo import stand as stand_module
from tasks.kibo.farm import STAND_BLOCKED, FarmSpot, KiboFarmMixin
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.kibo import CROSSHAIR, KiboCatch
from tasks.kibo.plate import KiboPlate
from tasks.kibo.stand import (
    STAND_HEIGHT, STEP_METRES, Stand, attackers, attackers_near, camp_stand, ground_heights, is_dry, is_sight_free,
    is_step_free, outside_metres)
from tasks.map.minimap.minimap import MinimapResult, MinimapTracker
from tasks.map.route.planner import RouteStop
from tasks.map.route.target import RouteTarget
from tasks.map.route.walk import LAND, OBSTACLE, STEEP, WATER, load_walk

CITY = 101000
# Two 嘻哈蝠 and an elite 笑面蝠, the only camp of that one
BATS = (696.9, 7.9)


class TestPlace:
    def test_who_attacks(self):
        # The elite of the bat camp from 10 m, and it walks 6 m about; the two others never. A camp of 小芽狐
        assert outside_metres(6418) == 16. and outside_metres(4001) == 0. and outside_metres(-1) == 0.
        assert attackers_near(CITY, BATS)[0].outside == 16.
        assert sum(map(len, attackers().values())) > 50

    @pytest.mark.parametrize('camp, height', [
        (BATS, None),
        # 烈猛鲨 in the lake, seen from the shore
        ((254.3, 1474.8), 241.1),
    ])
    def test_outside_dry_and_in_sight(self, camp, height):
        walk = load_walk(CITY)
        for start in (None, (camp[0] + 60, camp[1]), (camp[0] - 60, camp[1])):
            stand = camp_stand(walk, CITY, camp, height=height, start=start)
            assert stand.camp == camp and stand.metres >= 16.
            for other in attackers_near(CITY, camp, metres=60.):
                assert math.dist(stand.position, other[:2]) >= other.outside - 0.2
            assert is_dry(walk, stand.position) and not walk.line(stand.position, camp).is_blocked
            assert abs(stand.height - (height or ground_heights(walk, camp)[0])) <= STAND_HEIGHT

    def test_on_her_side(self):
        walk = load_walk(CITY)
        stands = [camp_stand(walk, CITY, BATS, start=(BATS[0] + 60 * math.sin(a), BATS[1] + 60 * math.cos(a)))
                  for a in (0., math.pi / 2, math.pi, 3 * math.pi / 2)]
        assert len({stand.position for stand in stands}) > 1

    def test_none(self):
        walk = load_walk(CITY)
        # Water all around, a camp where nobody attacks, a plane without a grid
        assert camp_stand(walk, CITY, (353.8, 1329.3)) is None
        assert camp_stand(walk, CITY, (0., 0.)) is None
        assert camp_stand(None, CITY, BATS) is None

    @pytest.mark.parametrize('ground, free', [
        (lambda x: [0.], True),
        # A hill between them, a camp on a slope up, and a roof over the way
        (lambda x: [3. if 6 < x < 10 else 0.], False),
        (lambda x: [x / 4], True),
        (lambda x: [0., 8.], True),
    ])
    def test_sight(self, monkeypatch, ground, free):
        walk = SimpleNamespace(line=lambda a, b: SimpleNamespace(is_blocked=False))
        monkeypatch.setattr(stand_module, 'ground_heights', lambda walk, point: ground(point[0]))
        assert is_sight_free(walk, (0., 0.), (16., 0.), ground(0)[0], ground(16)[0]) == free

    @pytest.mark.parametrize('ground, free', [(LAND, True), (WATER, False), (STEEP, False), (OBSTACLE, False)])
    def test_a_step(self, ground, free):
        # One cell a metre, land but for the row 3 m north of her
        classes = np.full((21, 21), LAND)
        classes[13] = ground
        walk = SimpleNamespace(classes=classes, cost=np.where(classes == OBSTACLE, np.inf, 1.),
                               contains=lambda i, j: True, cell_of=lambda x, z: (round(x) + 10, round(z) + 10))
        assert is_step_free(walk, (0., 0.), 0.) == free and is_step_free(walk, (0., 0.), 180.) and STEP_METRES < 7

    def test_a_rock_between(self):
        walk = SimpleNamespace(line=lambda a, b: SimpleNamespace(is_blocked=True))
        assert not is_sight_free(walk, (0., 0.), (16., 0.), None, None)


STAND = Stand((0., -16.), (0., 0.), 16., 5.)


class There(KiboCatch):
    """At STAND. `views`: what each look has, 'kibo', 'bar' or ''"""

    def __init__(self, views=(), at=(0., -16.)):
        # The real one: a stand-in had a `camera` it does not have, and the first plate on the way ended the task
        self.minimap = MinimapTracker()
        self.minimap.plane, self.minimap.position = CITY, at
        self.minimap.result = MinimapResult(camera=0.)
        self.minimap.update = lambda image: MinimapResult(camera=0.)
        self.device = SimpleNamespace(image=np.zeros((720, 1280, 3), np.uint8), screenshot=self.shot)
        self.joystick = SimpleNamespace(camera_rest=lambda: None, camera_turn=lambda turn: self.log.append('turn'))
        self.views, self.view = list(views), ''
        self.kibo_stand = STAND
        self.log = []
        self.hit = False
        # Places on the way into the camp
        self.way = []

    def shot(self):
        self.view = self.views.pop(0) if self.views else ''
        return self.device.image

    def kibo_lock_off(self):
        pass

    def camera_set(self, target, threshold=15, trials=5):
        self.log.append(f'to {target:.0f}')
        return True

    def _kibo_spot_bars(self):
        return [SimpleNamespace(x=620, w=40)] if self.view == 'bar' else []

    def is_special_here(self, census=True):
        return False

    def goto(self, *waypoints):
        self.log.append(waypoints[0].position)
        if self.hit:
            # As a walk does: is what hits her left to the catch?
            self.log.append('fight' if self.handle_walk_combat() else 'left')
            return ['combat']
        while self.way and self._kibo_into is not None:
            # One step and one frame at a time
            self.minimap.position = self.way.pop(0)
            self.shot()
            self._kibo_into[1].limit = 0
            if self.nav_interrupted():
                return ['is_kibo_ahead']
        self.minimap.position = waypoints[0].position
        return ['arrive']


@pytest.fixture(autouse=True)
def plates(monkeypatch):
    now = []

    def catch_plates(image, **kwargs):
        return [KiboPlate(icon=(CROSSHAIR[0], 200), similarity=.9)] if now[0].view == 'kibo' else []
    monkeypatch.setattr(kibo_module, 'catch_plates', catch_plates)
    monkeypatch.setattr(kibo_module, 'plate_scale', lambda image, plate: .98)
    monkeypatch.setattr(KiboCatch, 'kibo_plates_new', lambda self, plates: plates)
    monkeypatch.setattr(kibo_module, 'plate_name', lambda image, plate: '')
    monkeypatch.setattr(kibo_module, 'plate_word', lambda image, plate: '')
    return now


class TestLook:
    def look(self, plates, views, **kwargs):
        main = There(views)
        plates[:] = [main]
        return main, main.kibo_look(**kwargs)

    def test_one_view(self, plates):
        main, bearing = self.look(plates, ['', 'kibo'])
        # Missed on the first frame, no look round
        assert bearing is not None and main.log == ['to 0'] and main.kibo_stand is STAND
        assert main.kibo_sighted['metres'] is None

    def test_beside_the_camp(self, plates, monkeypatch):
        # 5 m to the right of the middle of the camp, as the camera 5 m behind her has it: not the 13 degrees of the
        # picture, for her it is 17
        x = 640 + 623.5 * 5 / (16 + 5)
        monkeypatch.setattr(kibo_module, 'catch_plates', lambda image, **kwargs: [
            KiboPlate(icon=(x - KiboPlate((0, 0), 1.).body[0], 200), similarity=.9)])
        main, bearing = self.look(plates, ['kibo'])
        assert bearing == pytest.approx(math.degrees(math.atan2(5, 16)), abs=1.)
        assert main.kibo_sighted['screen'] == round(math.degrees(math.atan2(5, 21)))

    def test_a_fight_that_has_begun(self, plates):
        main, bearing = self.look(plates, ['bar', 'bar', 'bar'])
        assert bearing is None and main.kibo_bar_bearing == 0. and main.log == ['to 0']

    def test_nobody_in_sight(self, plates):
        # Into the camp, and only a look round from there tells that it is empty
        main, bearing = self.look(plates, [])
        assert bearing is None and main.log[:2] == ['to 0', (0., 0.)] and 'turn' in main.log
        assert main.kibo_stand is None
        main, bearing = self.look(plates, ['', '', '', 'kibo'])
        assert bearing is not None

    def test_after_a_catch(self, plates):
        main, bearing = self.look(plates, [], pack=True)
        assert bearing is None and main.log == ['to 0'] and main.kibo_stand is STAND

    def test_short_of_the_stand(self, plates):
        # A blocked walk, or steps back from a fight: a look round there, then into the camp all the same
        main = There(at=(0., -26.))
        plates[:] = [main]
        assert main.kibo_look() is None and main.log.count((0., 0.)) == 1 and main.kibo_stand is None
        assert main.log[0] == 'turn' and main.log[-1] == 'turn'
        # Somewhere else by now
        main = There(at=(0., -60.))
        plates[:] = [main]
        assert main.kibo_look() is None and (0., 0.) not in main.log

    def test_only_the_way_back_ends_at_the_first_thing(self):
        # Short of the camp no plate shows: ended there, the camp would count as empty
        walks = []
        main = SimpleNamespace(goto=walks.append, minimap=SimpleNamespace(position=(0., -8.)), kibo_stand=None,
                               kibo_stand_next=None, is_special_here=lambda census=True: False, STOP_THRESHOLD=5.)
        main._kibo_stand_goto = partial(KiboFarmMixin._kibo_stand_goto, main)
        stand = Stand((0., -16.), (0., 0.), 16.)
        KiboFarmMixin.kibo_stand_at(main, stand)
        assert KiboFarmMixin.kibo_stand_into(main)
        back, into = walks
        assert back.position == stand.position and back.blocked_threshold == STAND_BLOCKED
        assert into.position == stand.camp and into.blocked_threshold < STAND_BLOCKED

    def test_a_special_kibo_near(self, plates):
        main = There()
        plates[:] = [main]
        main.is_special_here = lambda census=True: True
        # A look round for it, and not a step nearer
        assert main.kibo_look() is None and main.log[0] == 'to 0' and set(main.log[1:]) == {'turn'}

    def test_the_wanted_one_first(self, plates):
        main = There(['kibo'])
        plates[:] = [main]
        main.view = 'kibo'
        assert main._kibo_plates_wanted(lambda plate: 0) == []
        assert len(main._kibo_plates_wanted(lambda plate: 1)) == len(main._kibo_plates_wanted()) == 1

    def test_of_several_plates(self, monkeypatch):
        main = There()
        monkeypatch.setattr(kibo_module, 'catch_plates', lambda image, **kwargs: ['?', '嘻哈蝠', '笑面蝠'])
        monkeypatch.setattr(main, 'kibo_is_special', lambda plate: False)
        ranks = {'?': 1, '嘻哈蝠': 0, '笑面蝠': 2}
        assert main._kibo_plates_wanted(ranks.get) == ['笑面蝠']
        ranks['笑面蝠'] = 0
        assert main._kibo_plates_wanted(ranks.get) == ['?']


class TestInto:
    """From the planned place, where no plate can show"""

    def look(self, plates, views, **kwargs):
        main = There(views)
        plates[:] = [main]
        main.kibo_stand_next = STAND
        main.way = [(0., -13.), (0., -10.), (0., -7.)]
        return main, main.kibo_look(**kwargs)

    def test_a_plate_on_the_way(self, plates):
        # The second step has it: no look before, no step further, no look again, and the throw comes from there. Live
        # 12-28 the next look had nobody, and she walked on into the pack
        main, bearing = self.look(plates, ['', 'kibo'])
        assert bearing is not None and main.log == [(0., 0.)]
        assert main.minimap.position == (0., -10.) and main.kibo_stand_here().metres == 10. and main._kibo_into is None
        # The next try there begins with a look, and then she does go all the way
        main.views, main.log = ['kibo'], []
        assert main.kibo_look() is not None and main.log == ['to 0']
        main.log = []
        assert main.kibo_look() is None and main.log[:2] == ['to 0', (0., 0.)] and 'turn' in main.log
        assert main.minimap.position == (0., 0.) and main.kibo_stand is None and main.log.count((0., 0.)) == 1

    def test_a_special_kibo_on_the_way(self, plates):
        # With one beside it the sight is not used: a look, and the way to the camp ends
        main = There(['', 'kibo'])
        plates[:] = [main]
        main.kibo_stand_next, main.way = STAND, [(0., -13.), (0., -10.), (0., -7.)]
        main.is_special_here = lambda census=True: main.view == 'kibo'
        assert main.kibo_look() is None and main.log[:2] == [(0., 0.), 'to 0']

    def test_no_view_cone_on_the_way(self, plates):
        main = There(['', 'kibo', 'kibo'])
        plates[:] = [main]
        main.kibo_stand_next, main.way = STAND, [(0., -13.), (0., -10.), (0., -7.)]
        main.minimap.result = MinimapResult(camera=None)
        assert main.kibo_look() is not None and main.log == [(0., 0.), 'to 0']

    def test_nobody_on_the_way(self, plates):
        main, bearing = self.look(plates, [])
        assert bearing is None and main.log[0] == (0., 0.) and set(main.log[1:]) == {'turn'}
        assert main.minimap.position == (0., 0.) and main.kibo_stand is None

    def test_one_that_is_not_wanted(self, plates):
        main, bearing = self.look(plates, ['kibo'] * 3, wanted=lambda plate: 0)
        assert bearing is None and main.minimap.position == (0., 0.)

    def test_a_special_kibo_near(self, plates):
        main = There()
        plates[:] = [main]
        main.kibo_stand_next = STAND
        main.is_special_here = lambda census=True: True
        assert main.kibo_look() is None and (0., 0.) not in main.log

    def test_after_a_catch(self, plates):
        main, bearing = self.look(plates, [], pack=True)
        assert bearing is None and main.log == ['to 0'] and main.kibo_stand is STAND


class TestWay:
    @pytest.fixture
    def main(self, monkeypatch):
        main = There(at=(0., -100.))
        main.reached = {STAND.position: True, STAND.camp: True}
        main.walk_given_up = ''

        def kibo_stand_plan(plane, position, target=None):
            main.kibo_stand_next = STAND
            return STAND
        monkeypatch.setattr(main, 'kibo_stand_plan', kibo_stand_plan)

        def kibo_goto(plane, position, **kwargs):
            main.log.append(('goto', position, kwargs['height']))
            if main.reached[position]:
                main.minimap.position = position
            return main.reached[position]
        main.kibo_goto = kibo_goto
        return main

    @pytest.fixture
    def spot(self):
        return FarmSpot(key='fight', kind='fight', species=KiboSpecies.find('笑面蝠'), plane=CITY, position=(0., 0.),
                        target=RouteTarget(position=(0., 0.), kind='fight', object_id=0, spawner=0, plane=CITY,
                                           height=7.))

    def test_to_the_stand(self, main, spot):
        assert main.farm_goto_spot(spot) and main.log == [('goto', STAND.position, 5.)]
        assert main.kibo_stand_here() is STAND and main.farm_is_at_spot(spot)
        # The next try there needs no way, and gone from there it is no stand any more
        assert main.farm_goto_spot(spot) and len(main.log) == 1
        main.minimap.position = (30., 0.)
        assert main.kibo_stand_here() is None and not main.farm_is_at_spot(spot)
        # At another camp near by without a walk
        assert main.farm_goto_spot(replace(spot, key='other', position=(28., 0.))) and len(main.log) == 1
        assert main.kibo_stand is None

    def test_not_reached(self, main, spot):
        main.reached[STAND.position] = False
        assert main.farm_goto_spot(spot) and [row[1] for row in main.log] == [STAND.position, STAND.camp]
        assert main.kibo_stand is None or main.kibo_stand_here() is None

    def test_a_way_given_up(self, main, spot):
        main.reached[STAND.position], main.walk_given_up = False, 'no nearer'
        assert not main.farm_goto_spot(spot) and len(main.log) == 1

    def test_flown_too_far(self, main):
        main.minimap.position = (0., -8.)
        main.kibo_stand_at(STAND)
        assert main.log == [STAND.position]
        main.minimap.position, main.log = (0., -14.), []
        main.kibo_stand_at(STAND)
        assert main.log == []

    def test_no_runs_from_there(self, main, monkeypatch):
        monkeypatch.setattr(kibo_module, 'guard_plates', lambda image, **kwargs: [])
        main.minimap.position, main.kibo_stand = STAND.position, STAND
        main.kibo_sighted = {'metres': None}
        caps = []
        main._kibo_approach_cap = lambda y: caps.append(y) or 0
        main.minimap.update = lambda image: SimpleNamespace(camera=10.)

        class Stick:
            camera = 0.

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def camera_rest(self):
                pass

            def hold(self, bearing, seconds, run=False):
                main.log.append(('run' if run else 'face', bearing))
        main.joystick = Stick()
        assert main.kibo_approach(10., far=True, plate_y=120) == 0 and not caps
        assert ('face', 10.) in main.log
        main.kibo_stand = None
        main.kibo_approach(10., far=True, plate_y=120)
        assert caps == [120]

    def test_what_a_try_from_there_came_to(self, main, monkeypatch):
        lines = []
        monkeypatch.setattr('tasks.kibo.farm.logger', SimpleNamespace(info=lines.append))
        main.kibo_stand, main.minimap.position = STAND, (0., -14.)
        main.throws_log, main.kibo_seen = [{'rate': 39.7, 'result': 'hit_failed'}], True
        main.kibo_held('missed')
        assert lines == ["[KiboStand] 14 m from the camp (0.0, 0.0): missed, locked, throws [(39.7, 'hit_failed')]"]
        main.throws_log, main.kibo_seen = [], False
        main.kibo_held('none')
        assert lines[-1].endswith('none, no lock, throws []')
        # In the middle of a camp as before
        main.kibo_stand = None
        main.kibo_held('none')
        assert len(lines) == 2

    @pytest.mark.parametrize('walk', ['into', 'back'])
    def test_hit_on_a_short_walk(self, plates, main, monkeypatch, walk):
        # In the hunt nobody else says that these are to be caught: _farm_target_spot is None at a stop
        monkeypatch.setattr(FieldCombat, 'handle_walk_combat', lambda self: True)
        plates[:] = [main]
        main.hit, main._farm_target_spot = True, None
        if walk == 'into':
            main.minimap.position, main.kibo_stand = STAND.position, STAND
            main.kibo_look()
            assert main.log[1:3] == [STAND.camp, 'left']
        else:
            main.minimap.position = (0., -6.)
            main.kibo_stand_at(STAND)
            assert main.log == [STAND.position, 'left']
        # Anywhere else she hits back
        assert main.handle_walk_combat()

    @pytest.mark.parametrize('here, left', [
        # 16 m to the stand and 6 more, on the side away from the camp's spot 10 m off; a road beyond that
        ((0., -21.), True), ((0., -23.), False)])
    def test_hit_on_the_way_there(self, main, here, left):
        main._farm_target_spot = RouteTarget(position=(0., 10.), kind='kibo', object_id=0, spawner=0, plane=CITY)
        main.minimap.position, main.kibo_stand_next = here, STAND
        assert main._farm_engaged_target_boss() == left
        main.kibo_stand_next = None
        assert not main._farm_engaged_target_boss()

    def test_they_came_at_her_on_the_way(self, main, spot):
        # To the catch from there, not on into the camp
        def attacked(plane, position, **kwargs):
            main.log.append(position)
            main._farm_boss_engaged = True
            return False
        main.kibo_goto = attacked
        assert main.farm_goto_spot(spot) and main.log == [STAND.position]

    @pytest.mark.parametrize('turn', [180, 135, 270, None])
    def test_the_step_goes_to_free_ground(self, main, monkeypatch, turn):
        free = SHUT_STEP_TURNS[SHUT_STEP_TURNS.index(turn):] if turn is not None else ()
        monkeypatch.setattr('tasks.kibo.stand.is_step_free', lambda walk, here, bearing: round(bearing) % 360 in free)
        holds = []
        main.nav_walk = lambda: 'walk'
        main.joystick = SimpleNamespace(camera=0.)
        main.joystick_hold = lambda dx, dy, duration: holds.append(round(math.degrees(math.atan2(dx, -dy))) % 360)
        assert main.starlink_shut_step() == (turn is not None) and holds == ([turn] if turn is not None else [])
        # No walk grid, no choice
        main.nav_walk = lambda: None
        holds.clear()
        assert main.starlink_shut_step() and holds == [180]

    def test_a_stop_of_the_hunt(self, main, monkeypatch):
        target = RouteTarget(position=(0., 0.), kind='kibo', object_id=0, spawner=0, plane=CITY)
        stop = RouteStop(position=target.position, kind='kibo', target=target)
        main.on_route_stop_begin(stop, plane=CITY)
        assert stop.position == STAND.position and stop.target.position == (0., 0.)
        tried = []
        main.kibo_try_here = lambda spot: tried.append((spot, main.kibo_stand)) or 1
        main.minimap.position = STAND.position
        main.kibo_stop(stop)
        assert tried == [(target, STAND)]
        # A nest beside the camp is walked to as before
        egg = RouteStop(position=(0., 0.), kind='egg', target=RouteTarget(
            position=(0., 0.), kind='egg', object_id=0, spawner=0, plane=CITY))
        main.on_route_stop_begin(egg, plane=CITY)
        assert egg.position == (0., 0.)
