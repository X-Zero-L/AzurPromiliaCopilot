"""
The way to a special kibo by its marker, in a small world: the marker as the game draws it, on an ellipse for a kibo out
of the picture, with the distance through the air. Live 12-23: one 32 m off was left, the view cone had been read the
wrong way round.
"""
import math
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from module.config.config import Config
from tasks.kibo import special_catch
from tasks.kibo.marker import MINIMAP_RIM, ORBIT, MinimapSpecial, SpecialMarker, marker_side
from tasks.kibo.special import SpecialSight
from tasks.kibo.special_catch import (
    CATCH_METRES, LIFT_DEGREES, LOST_LOOKS, VIEW_FOCAL, VIEW_PITCH, SpecialKiboCatch, kibo_layer, place_by_distances,
    way_left)
from tasks.map.control.control import MapControl
from tasks.map.control.joystick import Turned
from tasks.map.resource.resource import angle_diff, bearing, distance


class Place(SpecialKiboCatch):
    """
    Args:
        kibo (tuple): x, z, metres above the ground
        camera (float): Where she looks at the start
        flipped (range): Readings of the view cone that are the wrong way round
        icon (str): 'always', 'riding' or '' for its figure on the minimap
        way_up (bool): If there is a way to the level it is on
        low (int): Degrees the view is too low by, after an aim
        hidden (int): Looks at the minimap until her place is found again
        heading (float): Where she faces, the mount turns the view back there
    """

    def __init__(self, kibo, camera=321., flipped=(), icon='', way_up=True, there=True, low=0, hidden=0,
                 heading=None):
        super().__init__(Config('template'), device=SimpleNamespace(
            image=np.zeros((720, 1280, 3), np.uint8), screenshot=lambda: None))
        self.kibo, self.view, self.flipped, self.icon, self.way_up = kibo, camera, flipped, icon, way_up
        self.there, self.pitch, self.hidden = there, VIEW_PITCH - low, hidden
        self.at, self.up, self.riding, self.cones = (100., 100.), 0., False, 0
        self.map_camera = camera
        self.__dict__['minimap'] = SimpleNamespace(plane=101000, position=self.at, update=self.cone,
                                                   update_rotation=lambda image: self.heading)
        if hidden:
            self.minimap.position = None
        self.__dict__['joystick'] = SimpleNamespace(camera_turn_rest=lambda d: self.turn(d) or Turned(d, True))
        self.walks, self.reports, self.turns, self.sunk, self.lifts = [], [], [], [], []
        self.heading, self.rides = camera if heading is None else heading, 0
        # Metres the marker shows on foot and on the mount, and if she is in the air
        self.reach, self.reach_ride, self.flying = 35, 100, False

    def cone(self, image, **kwargs):
        self.cones += 1
        self.minimap.position = self.at if self.cones > self.hidden else None
        return SimpleNamespace(position=self.minimap.position,
                               camera=(self.view + 180 * (self.cones in self.flipped)) % 360)

    def turn(self, degree):
        self.turns.append(degree)
        self.view = (self.view + degree) % 360

    def metres(self):
        return math.hypot(distance(self.at, self.kibo[:2]), self.kibo[2] - self.up)

    def special_marker(self, seconds=1.2):
        if not self.there or self.metres() > (max(self.reach, self.reach_ride) if self.riding else self.reach):
            return None
        off = math.radians(angle_diff(bearing(self.at, self.kibo[:2]), self.view))
        flat, high = max(distance(self.at, self.kibo[:2]), .1), self.kibo[2] - self.up
        # In the axes of the camera, which looks up by the pitch
        pitch = math.radians(self.pitch)
        right, ahead = flat * math.sin(off), flat * math.cos(off)
        up, depth = high * math.cos(pitch) - ahead * math.sin(pitch), ahead * math.cos(pitch) + high * math.sin(pitch)
        metres = max(round(self.metres()), 1)
        if depth > .1:
            point = 640 + VIEW_FOCAL * right / depth, 360 - VIEW_FOCAL * up / depth
            if not marker_side(point) and point[1] < 590:
                return SpecialMarker(point, metres)
        # On the ellipse, on the line from the middle to where it is
        size = max(math.hypot(right / ORBIT[0], up / ORBIT[1]), 1e-6)
        point = 640 + right / size, 360 - up / size
        return SpecialMarker(point, metres, marker_side(point))

    special_sign = special_marker

    def signs(self):
        marker = self.special_marker()
        return [marker] if marker else []

    def loop(self, **kwargs):
        return range(1)

    def is_in_main(self):
        return True

    def is_special_hidden(self):
        return False

    def is_field_combat(self):
        return False

    def ensure_on_foot(self):
        if self.riding:
            self.mount_set(False)

    def is_mounted(self):
        return self.riding

    def mounted(self, ride):
        # As on 12-25: the view goes back behind her, and she slides on
        if ride and not self.riding:
            self.rides += 1
            angle = math.radians(self.heading)
            self.at = self.at[0] + 4 * math.sin(angle), self.at[1] + 4 * math.cos(angle)
            self.minimap.position = self.at
        self.riding = self.nav_riding = ride
        self.view, self.pitch = self.heading, VIEW_PITCH
        return True

    def is_flying(self):
        return self.flying

    def landed(self, dismount=False, quick=False, drop_height=None):
        self.sunk.append(round(drop_height))
        self.up, self.flying = max(self.up - drop_height - 10, 0), False
        self.view, self.pitch = self.heading, VIEW_PITCH

    def camera_set(self, target, threshold=15, trials=5):
        self.view = self.map_camera = target

    def goto(self, *waypoints):
        target, stop = waypoints[-1].position, waypoints[-1].threshold * .8
        way = distance(self.at, target)
        part = max(way - stop, 0) / way if way else 0.
        self.walk((self.at[0] + (target[0] - self.at[0]) * part, self.at[1] + (target[1] - self.at[1]) * part), self.up)
        return ['arrive']

    def world_goto(self, plane, position, threshold=None, height=None, allow_teleport=True):
        # Its level is only reached by one who asks for it there, a layer of the ground is everywhere
        near = height is not None and abs(height - self.kibo[2]) <= 8 and (
            self.ground is not None or distance(position, self.kibo[:2]) <= 8)
        self.walk(position, height=self.kibo[2] if near and self.way_up else self.up)
        return near

    def nav_height_here(self, position):
        return self.up

    def nav_walk(self, plane=None):
        return self.ground

    # Layers of the ground, see Ground
    ground = None

    def walk(self, position, height):
        self.walks.append(position)
        if distance(self.at, position) > 1:
            self.heading = bearing(self.at, position)
        self.at, self.up = tuple(position), height
        self.minimap.position = self.at
        # A walk reads the view cone on its way
        self.map_camera = self.view

    def special_frame(self, what):
        return ''

    def special_report(self, status, kind, action, plane=None, end=False):
        self.reports.append((status, action[0]))

    def special_lift_view(self, lifts=1.):
        self.lifts.append(lifts)
        self.pitch += LIFT_DEGREES * lifts
        if self._special_pitch is not None:
            self._special_pitch += LIFT_DEGREES * lifts

    def special_around(self):
        return None

    def special_end(self):
        pass

    def kibo_follower_away(self):
        pass

    def follower_state(self):
        return 'away'


class Ground:
    """A walk grid whose mesh has these heights everywhere"""
    vertex_y = ()

    def __init__(self, *heights):
        self.mesh, self.heights = self, heights

    def candidates(self, point, radius=0.):
        return range(len(self.heights))

    def contains(self, triangle, point):
        return True

    def height(self, triangle, point):
        return self.heights[triangle]


class Island(Ground):
    """The last of these heights is that of a round island only"""
    def __init__(self, middle, radius, *heights):
        super().__init__(*heights)
        self.middle, self.radius = middle, radius

    def contains(self, triangle, point):
        return triangle < len(self.heights) - 1 or distance(point, self.middle) <= self.radius


@pytest.fixture(autouse=True)
def on_the_minimap(monkeypatch):
    """Its figure on the minimap, 1.2 px a metre and not farther out than the rim"""
    main = SimpleNamespace(place=None)

    def icon(image, near=False):
        self = main.place
        if self is None or not self.there or self.icon != 'always' and not (self.icon and self.riding):
            return None
        angle = math.radians(bearing(self.at, self.kibo[:2]))
        away = min(distance(self.at, self.kibo[:2]) * 1.2, 59)
        centre = MinimapSpecial((0, 0), 1.).offset
        return MinimapSpecial((away * math.sin(angle) - centre[0], -away * math.cos(angle) - centre[1]), .9)

    # The game's part of a ride, SpecialKiboCatch has its own to do
    monkeypatch.setattr(MapControl, 'mount_set', lambda self, ride: self.mounted(ride))
    monkeypatch.setattr(MapControl, 'fly_land', lambda self, **kwargs: self.landed(**kwargs))
    monkeypatch.setattr(special_catch, 'is_riding', lambda image: main.place is not None and main.place.riding)
    monkeypatch.setattr(special_catch, 'minimap_special', icon)
    monkeypatch.setattr(special_catch, 'star_world', lambda tracker, star: (
        tracker.position[0] + star.offset[0] / 1.2, tracker.position[1] - star.offset[1] / 1.2))
    return main


def around(degrees, metres, height=0.):
    angle = math.radians(degrees)
    return 100 + metres * math.sin(angle), 100 + metres * math.cos(angle), height


def test_view_cone_the_wrong_way_round():
    """As on 12-23: 32 m off behind her, the cone wrong from the reading after the turns on"""
    main = Place(around(132, 32), flipped=range(1, 3))
    assert main.special_approach() is not None
    assert main.metres() <= CATCH_METRES + 1
    # Never away from it
    assert distance(main.walks[0], main.kibo[:2]) < 15


def test_view_cone_the_wrong_way_round_all_the_time():
    """More readings tell nothing (12-23: 1 and 2 for two seconds), the turns on foot do"""
    main = Place(around(132, 32), flipped=range(1, 200))
    assert main.special_approach() is not None
    assert distance(main.walks[0], main.kibo[:2]) < 15


def test_turns_on_foot_judge_the_cone():
    """Live 12-23 17:09, from the log: half a turn off, after nine turns on foot"""
    main = Place(around(174, 32), camera=322.)
    for turn in (31, 70, 70, 30, -65, 70, -70, 70):
        main.special_look_aside(turn)
    assert main.special_camera(1.) == pytest.approx(168) and main.special_camera(174.) == 174.


def test_a_ride_ends_the_turns():
    """
    Live 12-25 11:50: about 75 m off to the right, the marker shows on the mount only. The view was back at 206 after
    each of eight rides, by the turns it was at 9 then: believed against 208 on the cone, and she flew the other way
    """
    main = Place(around(278, 75), camera=219., heading=208.)
    for _ in range(3):
        main.special_look_aside(90)
    # Her arrow on the minimap tells the view then
    assert main.map_camera == 129. and main.special_ride_ready() and main.map_camera == 208.
    main.special_look_aside(70)
    assert main.special_camera(278.) == 278. and main.special_camera(98.) == 278.
    main.ensure_on_foot()
    assert main.special_camera(28.4) == 208. and main.special_camera(208.4) == 208.4
    # Not readable
    main.special_ride_ready()
    main.minimap.update_rotation = lambda image: None
    main.ensure_on_foot()
    assert main.special_camera(28.4) == 28.4

    main = Place(around(278, 75), camera=219., heading=208.)
    main.special_approach()
    assert distance(main.walks[0], main.kibo[:2]) < 45


def test_turned_to_on_the_mount():
    """Live 12-25 12:08: 325 by the turns, 108 on the cone. She flew north-west, it stood to the east-south-east"""
    main = Place((-169., 648., 0.), camera=242., heading=253.)
    assert main.special_ride_ready()
    main.at = main.minimap.position = (-202.5, 664.2)
    for turn in (-39, -49, -44):
        main.special_look_aside(turn)
    main.ensure_on_foot()
    for turn in (-32, -46, -67):
        main.special_look_aside(turn)
    assert main.special_camera(107.9) == 107.9
    main.special_locate(SpecialMarker((746, 354), 37))
    assert distance(main._special_at, main.kibo[:2]) < 5


def test_a_refused_mount_turns_nothing(monkeypatch):
    main = Place(around(90, 30), camera=10.)
    monkeypatch.setattr(MapControl, 'mount_set', lambda self, ride: False)
    main.special_look_aside(90)
    assert not main.special_ride_ready() and main.map_camera == 100.
    assert main.special_camera(280.) == 100.


# Her place, the view cone, the marker, its metres and the lifts of the view before, live 12-25 11:54 to 12:19. The kibo
# stood on the deck of a bridge at about (-181.5, 652), the ground beside it is 13 to 28 m lower
@pytest.mark.parametrize('here, camera, point, metres, lifts, height', [
    ((-180.9, 640.6), 354., (656, 442), 18, 2, 12), ((-202.5, 664.2), 107.9, (746, 354), 37, 2, 28),
    ((-187.9, 657.4), 159., (583, 169), 27, 2, 25), ((-179.4, 659.4), 200., (721, 303), 10, 0, 0),
    # From the air
    ((-181.9, 706.7), 167., (779, 179), 54, 0, 10), ((-181.9, 706.7), 168., (769, 459), 56, 0, -14),
    ((-180.8, 697.6), 165., (796, 297), 45, 0, 0), ((-102.7, 634.3), 309., (392, 188), 78, 0, 12)])
def test_one_look_tells_the_place(here, camera, point, metres, lifts, height):
    main = Place((*here, 0.), camera=camera)
    main.ensure_on_foot()
    main.at = main.minimap.position = here
    main._special_pitch = VIEW_PITCH + LIFT_DEGREES * lifts
    main._special_read = here, metres, 1
    main._special_lifted = lifts > 0
    main.special_locate(SpecialMarker(point, metres))
    assert distance(main._special_at, (-181.5, 652.)) < 8
    assert main._special_height == pytest.approx(height if abs(height) > 6 else 0, abs=1)


def test_up_on_the_bridge(on_the_minimap):
    """
    Live 12-25 12:16: 13 m below its deck she lifted the view twice, saw the marker and took it for one on her level:
    100 s on the ground below it
    """
    main = on_the_minimap.place = Place((-181.5, 652., 13.), camera=185., heading=164., icon='riding')
    main.at = main.minimap.position = (-180.9, 640.6)
    main.riding = main.nav_riding = True
    assert main.special_approach() is not None
    assert main.up == 13 and len(main.walks) == 1 and main.metres() < 6


@pytest.mark.parametrize('before, read, told', [
    # Live 12-25 12:10 to 12:11, from one place, on every look of a round
    (78, [81, 850, 850, 850, 850, 9, 9, 9, 9, 88], [81, 81, 81, 88]),
    # On one look only: the next one tells
    (81, [9, 82, 8, 83], [82, 83]), (10, [801, 801, 11], [11]),
    # The first of all counts from the second look on
    (None, [9, 82, 82], [82]), (None, [801, 10, 10], [10]),
    # The marker not seen or not read confirms nothing, and no marker tells that much
    (None, [9, None, 0, None, 85, 85], [9, 85]), (81, [9, None, None, None, 82, 82], [81, 82]), (None, [850] * 4, [0])])
def test_a_misread_distance(before, read, told):
    main = Place(around(0, 80))
    rest = iter(read)

    def marker(seconds=1.2):
        metres = next(rest)
        return SpecialMarker((640, 300), metres) if metres is not None else None
    main.special_marker = marker
    main._special_read = (main.at, before, 1) if before else None
    for metres in told:
        assert main.special_distance(main.special_marker(), main.at).distance == metres
    assert next(rest, None) is None


def test_a_distance_after_a_walk():
    main = Place(around(0, 80))
    main._special_read = main.at, 80, 1
    main.special_marker = lambda seconds=1.2: None
    assert main.special_distance(SpecialMarker((640, 300), 30), (100., 145.)).distance == 30


def test_an_old_place_is_no_fix():
    """Its marker stays at the edge, without its figure: she does not go to where it was thought to be before"""
    main = Place(around(100, 60), camera=10.)
    main.mount_set(True)
    main._special_at = 50., 50.
    marker = main.special_marker()
    assert marker.side == 'right' and main.special_ride_fix(marker) is None and main._special_at == (50., 50.)


def test_a_direction_without_a_place(on_the_minimap):
    """In the picture, its distance not read: on in its direction, the place known before is kept and not gone to"""
    main = on_the_minimap.place = Place(around(10, 60), camera=10.)
    main.mount_set(True)
    main._special_at, main._special_guess = (50., 50.), True
    fix = main.special_ride_fix(SpecialMarker((640, 300), 0))
    assert not fix.told and (main._special_at, main._special_guess) == ((50., 50.), True)
    assert main.special_ride_from_here(fix)[0] == pytest.approx(10, abs=1)

    def search(ride=False):
        main.ensure_on_foot()
        main._special_at, main._special_ridden = (50., 50.), fix
        return SpecialMarker((640, 300), 0)
    main.special_marker = main.special_sign = lambda seconds=1.2: None
    main.special_search, main._special_at = search, None
    main.special_approach()
    assert angle_diff(bearing((100., 100.), main.walks[0]), 10) == pytest.approx(0, abs=6)


def test_a_guess_stays_a_guess(monkeypatch):
    """A look that told no place says nothing about the one before"""
    main = Place(around(100, 60), camera=10.)
    main.mount_set(True)
    main._special_at, main._special_guess = (50., 50.), True

    def nothing(sign, steep=''):
        main._special_guess = False
        return 100., 60, 10.
    main.special_locate = nothing
    assert main.special_ride_fix(main.special_marker()) is None
    assert main.special_found() is None and main._special_at == (50., 50.)


def test_over_her_only_the_minimap_shows_it(on_the_minimap):
    """Live 12-25 13:34: 8 m from it and 22 m below, no marker for nine seconds on the mount, on foot 24 m"""
    main = on_the_minimap.place = Place(around(300, 8, 22), camera=60., icon='riding')
    marker = main.special_marker
    main.special_marker = main.special_sign = lambda seconds=1.2: None if main.riding else marker()
    main.ground = Ground(0., 22.)
    main.special_sight_of = lambda marker, on_minimap=False: SpecialSight(
        marker=None, plane=101000, here=main.at, camera=None, on_minimap=special_catch.star_world(main.minimap, marker))
    sight = main.special_check(SpecialSight(marker=None, plane=101000, here=main.at, camera=None,
                                            on_minimap=main.kibo[:2]))
    assert sight is not None and not main._special_not_there and distance(sight.position, main.kibo[:2]) < 1
    main.nav_has_roof_above = lambda plane, position, height: True
    ways = []
    main.special_layer_start = lambda *args, **kwargs: ways.append('from above') or (2.5, False)
    assert main.special_approach(sight.position) is not None
    assert ways == ['from above'] and main.up == 22


def test_straight_above_her(on_the_minimap):
    """Its marker stays above the lifted picture: the place from the minimap of the mount, the height from the metres"""
    main = on_the_minimap.place = Place(around(300, 2, 22), camera=60., icon='riding')
    marker = main.special_marker
    main.special_marker = main.special_sign = lambda seconds=1.2: None if main.riding else marker()
    main.nav_has_roof_above = lambda plane, position, height: False
    main.ground = Ground(0., 22.)
    assert main.special_approach() is not None and main.up == 22


@pytest.mark.parametrize('metres, read', [(0, None), (850, None), (0, ((100., 160.), 71, 2))])
def test_its_metres_are_not_read(on_the_minimap, metres, read):
    """Above the picture and no distance, or one that is none: that is no height"""
    main = on_the_minimap.place = Place(around(300, 2, 22), camera=60., icon='riding')
    main.special_marker = main.special_sign = lambda seconds=1.2: None if main.riding else SpecialMarker(
        (640, 128), metres, 'up')
    heights, main._special_read = [], read
    main.special_up = lambda *args: heights.append(args)
    main.special_approach()
    assert main.rides and not heights


@pytest.mark.parametrize('up, ways', [(22, 2), (7, 0)])
def test_ways_from_above(on_the_minimap, up, ways):
    """Not without end where none leads to it, and not for the height a misread distance makes on level ground"""
    main = on_the_minimap.place = Place(around(300, 18, up), camera=300., way_up=False)
    main.ground, starts = Ground(0., 22.) if up == 22 else Ground(0.), []
    main.nav_has_roof_above = lambda plane, position, height: True
    main.special_layer_start = lambda *args, **kwargs: starts.append(args) or (2.5, False)
    for _ in range(4):
        main.at = main.minimap.position = 100., 100.
        main.special_approach()
    assert len(starts) == ways


def test_ways_that_led_to_it_do_not_count(on_the_minimap):
    """A rest at a node each time, and up to it again"""
    main = on_the_minimap.place = Place(around(300, 18, 22), camera=300.)
    main.ground, starts = Ground(0., 22.), []
    main.nav_has_roof_above = lambda plane, position, height: height < 22
    main.special_layer_start = lambda *args, **kwargs: starts.append(args) or (2.5, False)
    for _ in range(4):
        main.at, main.up = (100., 100.), 0.
        main.minimap.position, main.nav_height_here = main.at, lambda position: main.up
        assert main.special_approach() is not None and main.up == 22
    assert len(starts) == 4


@pytest.mark.parametrize('looks, found', [
    ([(12, .7), (12, .7)], True), ([(12, .7), None, (13, .66)], True), ([(12, .85)], True),
    # One look, or two things
    ([(12, .7), None, None], False), ([(12, .7), (-9, .7), None], False)])
def test_on_her_arrow_two_looks_count(monkeypatch, looks, found):
    main, rest = Place(around(0, 8)), iter(looks)
    main.riding, main.loop = True, lambda **kwargs: range(len(looks))
    monkeypatch.setattr(special_catch, 'is_riding', lambda image: True)

    def icon(image, near=False):
        look = next(rest)
        return look and MinimapSpecial((100 + look[0], 100), look[1])
    monkeypatch.setattr(special_catch, 'minimap_special', icon)
    assert (main.special_figure() is not None) == found
    assert main._special_on_arrow == (found and looks[0][1] < .8)


@pytest.mark.parametrize('here, below', [((100., 95.), True), ((100., 60.), False)])
@pytest.mark.parametrize('known', [None, 0., 22.])
def test_from_a_landing_if_she_is_below_it(here, below, known):
    """Live 12-25 13:34: from under the bridge to a ledge 12 m below its deck"""
    main = Place(around(0, 0, 22.))
    main.ground, starts = Island((100., 100.), 9., 0., 22.), []
    main.world_position = lambda toward: (SimpleNamespace(id=101000), here)
    main.nav_height_here = lambda position: known
    main.world_start = lambda *args, landing, **kwargs: starts.append(landing) or SimpleNamespace(kind='teleport')
    assert main.special_layer_start(101000, (100., 100.), 22., 50.)[1] is False
    assert starts == [below and known != 22.]


def test_the_view_after_a_teleport(monkeypatch):
    main = Place(around(0, 30))
    monkeypatch.setattr(MapControl, 'map_init', lambda self, plane, position=None: None)
    main._special_pitch, main._special_read = VIEW_PITCH + LIFT_DEGREES, (main.at, 30, 2)
    main.map_init(101000, main.at)
    assert main._special_pitch is None and main._special_read is None


def test_a_walk_after_the_ride_tells_the_view():
    main = Place(around(90, 30), camera=10.)
    main.special_ride_ready()
    main.special_look_aside(90)
    main.ensure_on_foot()
    # As the walk leaves it, off the view cone
    main.map_camera = 50.
    main.special_look_aside(100)
    assert main.special_camera(330.) == 150.
    main.fly_land(drop_height=0)
    assert main.special_camera(330.) == 330.


@pytest.mark.parametrize('position', [None, (100., 160.)])
def test_the_place_is_lost_on_the_way(on_the_minimap, position):
    """Live 12-25 12:12: a figure on the rim took the place away, the walk back to it ended the task with an error"""
    main = on_the_minimap.place = Place(around(0, 70), camera=0., icon='always')
    main._special_at = (100., 160.)
    looks, lost = [], []

    def sign(seconds=1.2):
        looks.append(1)
        return Place.special_marker(main) if len(looks) == 1 else None

    main.reach, main.special_sign, main.special_marker = 100, sign, lambda seconds=1.2: None
    goto = main.goto

    def lose(*waypoints):
        lost.append(goto(*waypoints))
        if len(lost) == 1:
            main._special_at = None

    main.goto = lose
    main.special_approach(position)
    assert len(lost) > 1 and len(looks) > 1


def test_no_way_off_a_lost_place():
    main = Place(around(0, 20))
    main._special_at = None
    main.special_walk_off(10)
    assert not main.walks and main.special_gone_from_off() is None


@pytest.mark.parametrize('metres, turn, walk', [
    (17, 0, 5.), (3, 0, 19.), (30, 0, special_catch.GONE_STEP), (10, 90, 19.6), (17, 90, 14.), (17, -90, 14.)])
def test_as_far_off_as_the_look_needs(monkeypatch, metres, turn, walk):
    """From 17 m off it, 22 m more were beyond the 35 m the marker shows on foot: gone, while it stood there"""
    main = Place(around(0, metres))
    main._special_at, walks = main.kibo[:2], []
    monkeypatch.setattr(special_catch, 'WITHDRAW_TURNS', (turn,))
    walk_off = main.special_walk_off
    main.special_walk_off = lambda length, side=0: (walks.append(length), walk_off(length, side))
    main.special_ride_ready, main.special_quiet = lambda: False, lambda seconds: True
    assert main.special_gone_from_off()
    assert walks == [pytest.approx(walk, abs=.1)]
    assert special_catch.CLOSE_METRES <= main.special_metres() <= max(metres + special_catch.GONE_STEP, 23)


@pytest.mark.parametrize('metres', [21, 24, 33])
def test_after_it_as_far_off_as_before(on_the_minimap, metres):
    """It walked on while she stood off: after it, but not to arm's length again"""
    main = on_the_minimap.place = Place(around(0, metres), camera=0.)
    main._special_off = True
    assert main.special_approach() is not None
    assert special_catch.CATCH_METRES < main.metres() <= special_catch.STAND_REACH


class Elite(Place):
    """
    One at the place of an elite, 蓝羽西格尼 of 12-26

    Args:
        start (tuple): Degrees and metres of her from there
        aside (tuple): Degrees and metres of the kibo from there
    """
    AT = (19.61, 308.78)

    def __init__(self, start, aside=(0, 0), camera=0., **kwargs):
        super().__init__((*self.off(*aside), 0.), camera=camera, **kwargs)
        self.at = self.minimap.position = self.off(*start)
        self.nearest = math.inf

    def off(self, degrees, metres):
        angle = math.radians(degrees)
        return self.AT[0] + metres * math.sin(angle), self.AT[1] + metres * math.cos(angle)

    def goto(self, *waypoints):
        # To the metre: the way of MapControl keeps the distance of Waypoint.keep_off
        self.stops = waypoints[-1].threshold
        return super().goto(replace(waypoints[-1], threshold=waypoints[-1].threshold / .8))

    def walk(self, position, height):
        start = self.at
        super().walk(position, height)
        self.nearest = min([self.nearest, *(distance(self.AT, (
            start[0] + (position[0] - start[0]) * k / 50, start[1] + (position[1] - start[1]) * k / 50))
            for k in range(51))])


@pytest.mark.parametrize('camera', [0., 130.])
@pytest.mark.parametrize('aside', [(0, 0), (40, 5), (220, 5)])
@pytest.mark.parametrize('metres', [22, 34, 80])
def test_an_elite_from_outside(on_the_minimap, metres, aside, camera):
    """12-26 07:10: 10 m is what a special kibo is walked up to, and an elite notices her there"""
    main = on_the_minimap.place = Elite((40, metres), aside, camera=camera)
    main._special_far_off = metres > 35
    assert main.special_approach() is not None
    assert main._special_elite.cn == '蓝羽西格尼' and main._special_off is True and main._special_at == main.AT
    assert main.nearest >= special_catch.STAND_METRES - .1 and main.metres() <= special_catch.CATCH_REACH


def test_an_elite_met_close_by(on_the_minimap):
    """Known by its marker for the first time when she stands inside its alarm: off first"""
    main = on_the_minimap.place = Elite((40, 9))
    assert main.special_approach() is not None
    assert special_catch.STAND_METRES - 1 <= main.metres() <= special_catch.STAND_REACH
    # Not nearer than at the start on any way
    assert main.nearest >= 8.9


def test_an_elite_from_no_side(on_the_minimap):
    """No lock from any of the sides: she does not go close as to another one"""
    main = Elite((40, 18))
    main.there, main._special_side = False, len(special_catch.AROUND_TURNS)
    main._special_at = main.AT
    main.special_elite_told()
    assert SpecialKiboCatch.special_around(main) is None and main._special_off is True


@pytest.mark.parametrize('rare', [False, True])
def test_beside_no_elite(rare):
    main = Elite((40, 18))
    main._rare, main._special_at = rare, main.AT if rare else main.off(90, 12)
    main.special_elite_told()
    assert main._special_elite is None and main._special_off is False


@pytest.mark.parametrize('species, itself', [(0, True), (500187, True), (500024, False)])
def test_the_elite_itself(species, itself):
    main = Elite((40, 18))
    assert not main.is_special_elite()
    main._special_at, main._special_who = main.AT, (species, '')
    main.special_elite_told()
    assert main.is_special_elite() is itself


@pytest.mark.parametrize('flipped', [(), range(1, 200)])
def test_far_off_at_the_edge(on_the_minimap, flipped):
    """
    Live 12-25 11:50: 76 m off to the right, seen from the mount only. She got off, turned, saw nothing on foot, looked
    around, got on the mount with the view back behind her, eight times in 135 s, and flew off to the other side: 9 by
    the turns, 208 on the view cone
    """
    main = on_the_minimap.place = Place(around(275, 74), camera=208., icon='riding', flipped=flipped)
    sight = SpecialSight(marker=SpecialMarker((1020, 460), 78, 'right'), plane=101000, here=main.at, camera=208.)
    main.special_catch = lambda marker, kind: 'caught'
    main.special_name_here = lambda sign=None: '星彩松野鹿'
    assert main.special_run(sight) == 'caught' and main.metres() <= CATCH_METRES + 1
    assert main.rides == 1 and len(main.turns) <= 4
    # Straight to it, down where the marker shows on foot
    assert 12 < distance(main.walks[0], main.kibo[:2]) < 35 and len(main.walks) <= 3
    assert main.special_stands()[0] == (100., 100.)


@pytest.mark.parametrize('degrees', range(0, 360, 30))
@pytest.mark.parametrize('icon', ['', 'riding'])
@pytest.mark.parametrize('height', [0, 25, -20])
def test_far_off(on_the_minimap, degrees, icon, height):
    main = on_the_minimap.place = Place(around(degrees, 74, height), camera=208., icon=icon)
    main._special_far_off = True
    assert main.special_approach() is not None and main.metres() <= CATCH_METRES + 1
    assert main.rides <= 2 and distance(main.walks[0], main.kibo[:2]) < 45


@pytest.mark.parametrize('icon', ['', 'riding'])
def test_the_view_does_not_turn(on_the_minimap, icon):
    """No round ends where it began: its figure on the minimap tells the way, without it she does not go anywhere"""
    main = on_the_minimap.place = Place(around(275, 74), camera=208., icon=icon)
    main.joystick.camera_turn_rest = lambda d: main.turns.append(d) or Turned(d, True)
    main.camera_set = lambda *args, **kwargs: False
    main.special_approach()
    if icon:
        assert distance(main.walks[0], main.kibo[:2]) < 35
    else:
        assert not main.walks and main.rides <= special_catch.SAME_LOOKS


def test_her_place_is_not_known_and_the_view_does_not_turn(on_the_minimap):
    main = on_the_minimap.place = Place(around(275, 74), camera=208., hidden=1000)
    main.joystick.camera_turn_rest = lambda d: main.turns.append(d) or Turned(d, True)
    main.special_approach()
    assert not main.walks and main.rides <= special_catch.SAME_LOOKS


def test_high_above_one_ride_tells_all(on_the_minimap):
    """No figure on the minimap: a second ride from there tells no more"""
    main = on_the_minimap.place = Place(around(208, 10, 60), camera=208.)
    main._special_far_off, main.goto = True, lambda *args: main.walks.append(main.rides)
    main.special_approach()
    assert main.walks[0] == 1


@pytest.mark.parametrize('degrees', range(0, 360, 30))
@pytest.mark.parametrize('icon', ['', 'always'])
def test_on_level_ground(on_the_minimap, degrees, icon):
    main = on_the_minimap.place = Place(around(degrees, 30), icon=icon)
    assert main.special_approach() is not None
    assert main.metres() <= CATCH_METRES + 1 and len(main.walks) <= 2


def test_the_view_is_low(on_the_minimap):
    """Live JP 12-23: after a throw the marker was above the picture, 14 m off on level ground"""
    main = on_the_minimap.place = Place(around(30, 14), camera=30., low=30)
    assert main.special_approach() is not None
    assert main.pitch > VIEW_PITCH - 30 and main.metres() <= CATCH_METRES + 1 and len(main.walks) == 1


def test_the_view_is_still_lifted(on_the_minimap):
    """From the look at one above her, now it is on her level, ahead of her: she turned round for it"""
    main = on_the_minimap.place = Place(around(30, 25), camera=30.)
    main.pitch = main._special_pitch = VIEW_PITCH + LIFT_DEGREES * 2
    assert main.special_approach() is not None and main.metres() <= CATCH_METRES + 1
    assert main.lifts == [-2.] and not main.turns and main._special_pitch == pytest.approx(VIEW_PITCH)


def test_no_height_by_a_lifted_view(on_the_minimap):
    """Above her, but below the crosshair once the view is lifted"""
    main = on_the_minimap.place = Place(around(30, 14, 10), camera=30., icon='always')
    main._special_at = main.kibo[:2]
    main.special_on_minimap()
    marker = SpecialMarker((640, 460), 17)
    main._special_read = main.at, 17, 1
    main.special_locate(marker)
    assert main._special_height < 0
    main._special_lifted = True
    main.special_locate(marker)
    assert main._special_height == 0
    # Still above the crosshair: above her
    main.special_locate(SpecialMarker((640, 200), 17))
    assert main._special_height > 0


@pytest.mark.parametrize('icon, metres', [('', 14), ('riding', 80)])
def test_her_place_is_not_known_yet(on_the_minimap, icon, metres):
    """Live JP 12-23: "no way closer" at 14 m after star-link mode, and left with its figure on the minimap"""
    main = on_the_minimap.place = Place(around(30, metres), camera=30., icon=icon, hidden=1)
    assert main.special_approach() is not None
    assert main.metres() <= CATCH_METRES + 1


@pytest.mark.parametrize('height', [14, 22, -18])
@pytest.mark.parametrize('degrees', [20, 132, 250])
@pytest.mark.parametrize('icon', ['', 'always'])
def test_on_another_level(on_the_minimap, degrees, height, icon):
    main = on_the_minimap.place = Place(around(degrees, 24, height), icon=icon)
    assert main.special_approach() is not None
    assert main.metres() <= CATCH_METRES + 1


@pytest.mark.parametrize('metres, side, icon, riding, below', [
    (142, 'down', 15, True, 141), (142, 'down', None, True, 101), (142, 'down', None, False, 138),
    # Behind her, on about her level
    (30, 'down', 30, False, 0), (30, 'down', None, False, 0), (81, 'down', None, True, 0), (40, 'down', 30, False, 26),
    (142, 'right', 15, True, 0), (142, 'up', 15, True, 0), (0, 'down', 15, True, 0)])
def test_below_or_behind(on_the_minimap, monkeypatch, metres, side, icon, riding, below):
    """Live 12-24: 142 m at the lower edge, straight below her, and she turned round"""
    main = on_the_minimap.place = Place(around(0, icon or 0), icon='always' if icon is not None else '')
    monkeypatch.setattr(special_catch, 'is_riding', lambda image: riding)
    assert main.special_below(SpecialMarker((640, 592), metres, side)) == pytest.approx(below, abs=1)


@pytest.mark.parametrize('icon', ['always', ''])
def test_from_the_air_down_to_it(on_the_minimap, icon):
    main = on_the_minimap.place = Place(around(20, 10), camera=30., icon=icon)
    main.reach, main.flying, main.up = 200, True, 120.
    assert main.special_approach() is not None
    assert main.metres() <= CATCH_METRES + 1
    # Down first, and never turned round for it
    assert main.sunk and not any(abs(turn) > 90 for turn in main.turns)


def test_a_page_over_the_world_is_left(on_the_minimap):
    main = on_the_minimap.place = Place(around(30, 14), camera=30.)
    pages = [False] * 3
    left = []
    main.is_in_main = lambda: not pages
    main.loop = lambda **kwargs: range(5)
    main.nav_uncover = lambda: left.append(pages.pop()) or not pages
    assert main.special_approach() is not None and len(left) == 3


def test_no_way_up_is_told(on_the_minimap, clock):
    main = on_the_minimap.place = Place(around(45, 20, 30), icon='always', way_up=False)
    looks = []

    def gone():
        clock.tick(200)
        looks.append(1)
        return False

    main.special_gone = gone
    main.config.SpecialKibo.CatchMinutes = 7
    assert main.special_run() == 'left'
    # Tried again until the time was over
    assert len(looks) == 3
    status, text = main.reports[-1]
    assert status == 'left' and text.startswith('它还在') and '高 ' in text and '走不过去' in text


def test_unsure_does_not_take_the_whole_time():
    main = Place(around(45, 20), there=False)
    looks = []
    main.special_gone = lambda: looks.append(1)
    assert main.special_run() == 'left' and len(looks) == LOST_LOOKS
    # Not told that it is still there, and its place is kept
    assert main.reports == [('left', '看到过它，走过去没有找到')] and main._special_again


def test_gone_is_told():
    main = Place(around(45, 20), there=False)
    main.special_gone = lambda: True
    assert main.special_run() == 'left'
    assert main.reports == [('left', '看到过它，走过去没有找到')]


def test_only_on_the_minimap_while_riding(on_the_minimap):
    """Too far for the marker: 80 m, its figure stands on the rim"""
    main = on_the_minimap.place = Place(around(131, 80), icon='riding')
    assert main.special_approach() is not None
    assert main.metres() <= CATCH_METRES + 1


def test_not_gone_with_its_figure_on_the_minimap(on_the_minimap):
    main = on_the_minimap.place = Place(around(10, 60), icon='always')
    assert not main.special_gone()


def test_not_gone_while_its_plate_is_behind_her():
    # Live 12-23 17:34: no marker so close, its plate behind her. It was reported gone and followed her
    main = Place(around(180, 4), camera=0.)
    main.special_quiet = lambda seconds: abs(angle_diff(bearing(main.at, main.kibo[:2]), main.view)) > 50
    assert not main.special_gone()
    main.there, main.special_quiet = False, lambda seconds: True
    assert main.special_gone()


@pytest.mark.parametrize('missed', [(0, 1, 2), (1,)])
def test_not_told_gone_after_turns_that_were_not_taken(missed):
    # Nothing shows on what she sees, and a side is left that she did not see
    main = Place(around(180, 4), camera=0.)
    main.special_quiet = lambda seconds: True

    def turn(degree):
        seen = len(main.turns) not in missed
        main.turns.append(degree)
        return Turned(degree if seen else 0., seen)
    main.joystick.camera_turn_rest = turn
    assert main.special_gone() is None and len(main.turns) == 3


def test_withdraw_until_calm():
    main = Place(around(90, 4))
    main._special_at = main.kibo[:2]
    main.special_calm = lambda limit: main.metres() > 30
    main.special_tired = lambda: False
    assert main.special_withdraw() and len(main.walks) == 1
    # It follows in every direction
    main.special_calm = lambda limit: False
    assert not main.special_withdraw() and len(main.walks) == 4


@pytest.mark.parametrize('sides, slot, healed', [([.4, .9], 3, False), ([.4, None], None, True)])
def test_rest(sides, slot, healed):
    main = Place(around(90, 40))
    log = []
    main._special_at = main.kibo[:2]
    main.special_tired = lambda: True
    main.team_side_hp, main.team_side_slots = lambda: sides, lambda: [1, 3]
    main.team_active_set = lambda chosen: log.append(chosen) or True
    node = SimpleNamespace(kind='star_node', cn='', position=(0., 0.), landing=(5., 5.), arrival_plane=101000)
    main.world_teleports = lambda plane: [node]
    main.teleport = lambda chosen: log.append('teleport') or True
    main.map_init = lambda plane, position: None
    main.is_hp_bar = lambda: False
    main.special_rest()
    assert log == (['teleport'] if healed else [slot])


@pytest.mark.parametrize('hp', [.45, .35, .1])
def test_withdraw_at_any_hp(hp):
    # NavState ends a walk below 40 % in a fight, live 12-23 17:35:27 beside the kibo
    main = Place(around(90, 4))
    main.hp_ratio = lambda: hp
    main._special_at = main.kibo[:2]
    walk = main.walk
    main.walk = lambda position, height: walk(position, height) if main.handle_walk_combat() else None
    main.special_calm = lambda limit: main.metres() > 30
    main.special_tired = lambda: False
    assert main.special_withdraw()
    assert not main._special_flees and main.handle_walk_combat() is (hp >= main.FLEE_HP)


def test_a_fight_before_it_is_seen():
    # It hides the marker: out of it instead of standing in it until the time is over
    main = Place(around(90, 4))
    fight = [True]
    main.is_special_hidden = lambda: fight[0]
    main.special_sign = lambda seconds=1.2: None if fight[0] else main.special_marker()
    main.special_tired = lambda: False
    main.special_withdraw = lambda: fight.__setitem__(0, False)
    main.special_read_name = lambda marker: '星彩松野鹿'
    main.special_catch = lambda marker, kind: 'caught'
    assert main.special_run() == 'caught' and fight == [False]


def test_tired_and_not_there(clock):
    # Nothing heals the team: that it is gone is still found out, and told
    main = Place(around(90, 4), there=False)
    main.special_tired = lambda: True
    main._special_height = 0.
    withdraws = []
    main.special_withdraw = lambda: withdraws.append(clock.tick(25)) or True
    main.special_quiet = lambda seconds: True
    assert main.special_run() == 'left' and len(withdraws) == 1
    assert '没有找到' in main.reports[-1][1]


def test_a_fight_that_never_ends(clock):
    main = Place(around(90, 4), there=False)
    main.is_special_hidden = lambda: True
    main.special_tired = lambda: False
    withdraws = []
    main.special_withdraw = lambda: withdraws.append(clock.tick(60))
    assert main.special_run() == 'left' and len(withdraws) < LOST_LOOKS
    assert '还在' in main.reports[-1][1]


def test_the_own_kibo_is_put_away_on_the_way_back():
    # A team wipe or a teleport on the way brought it out
    main = Place(around(90, 300))
    main._special_at = main.kibo[:2]
    out, where = [True], []

    def away():
        out[0] = False
        where.append(main.metres())

    def travel(plane, position, threshold=None, height=None, allow_teleport=True):
        assert threshold >= 25 and not out[0]
        out[0] = True
        main.at = around(90, 300 - threshold)[:2]
        main.minimap.position = main.at
        return True

    main.kibo_follower_away, main.world_goto = away, travel
    walk = main.walk
    main.walk = lambda *args, **kwargs: (out[0] and pytest.fail('it is out')) or walk(*args, **kwargs)
    assert main.special_approach() is not None and main.metres() <= CATCH_METRES + 1
    assert len(where) == 2 and min(where) >= 25


@pytest.mark.parametrize('mount', [True, False])
def test_back_after_a_withdraw(mount):
    # 40 m off no marker shows, and the mount may be refused: that is not gone
    main = Place(around(90, 40))
    main.mount_set = lambda ride: mount
    main._special_at = main.kibo[:2]
    main.special_quiet = lambda seconds: main.special_marker() is None
    assert not main.special_gone()
    assert main.special_approach() is not None and main.metres() <= CATCH_METRES + 1
    # There it can be told
    main.there = False
    assert main.special_gone()


@pytest.mark.parametrize('mount', [True, False])
@pytest.mark.parametrize('there', [True, False])
def test_gone_is_told_from_off_its_place(there, mount):
    """
    Live 12-25: a floor off, close by the marker is out and the plate behind something, all four looks around told
    nothing. "Gone", and the marker 18 s later on the way to the next camp
    """
    main = Place(around(90, 8, 7), there=there)
    main.mount_set = lambda ride: mount
    main._special_at = main.kibo[:2]
    marker = main.special_marker
    main.special_marker = lambda seconds=1.2: marker() if main.metres() > 12 else None
    main.special_quiet = lambda seconds: main.special_marker() is None
    assert main.special_gone() is not there
    assert distance(main.at, main.kibo[:2]) >= special_catch.CLOSE_METRES


@pytest.mark.parametrize('here, there, up, known, layer', [
    # 12-24 20:44: on the valley floor, the kibo on the floating island above it
    ([101.4, 304.6], [101.5, 304.9], 205, None, (304.9, 101.4, False)),
    ([101.4, 304.6], [101.5, 304.9], -203, None, (101.5, 304.6, False)),
    # On her own layer, whichever that is
    ([101.4, 304.6], [101.5, 304.9], 0, None, (None, None, False)),
    ([101.4, 304.6], [101.5, 304.9], 0, 303., (304.9, 304.6, False)),
    # After a fall the height the walk knows is an old one
    ([101.4, 304.6], [101.5, 304.9], 205, 304.6, (304.9, 101.4, False)),
    # In the air: from no ground a card reaches it
    ([199.1], [198.9, 200.2], 44, None, (None, None, True)), ([199.1], [198.9, 200.2], 19, None, (None, None, False)),
    # Hers may be either
    ([0., 12.], [12.], 6, None, (12., None, False)), ([0., 12.], [12.], 6, 0., (12., 0., False)),
    # Its place is off the mesh, or hers
    ([199.1], [], 44, None, (None, None, False)), ([], [198.9], 44, None, (None, None, False))])
def test_the_ground_it_stands_on(here, there, up, known, layer):
    assert kibo_layer(here, there, there, up, known=known) == layer


@pytest.mark.parametrize('icon', ['', 'always'])
def test_on_a_floating_island(on_the_minimap, icon):
    """Live 12-24: five minutes on the valley floor below it"""
    main = on_the_minimap.place = Place(around(45, 20, 204), icon=icon)
    main.reach, main.ground, main.nav_height_set = 250, Ground(0., 204.), lambda height, position: None
    ways, goto = [], main.world_goto
    main.world_goto = lambda *args, **kwargs: ways.append((kwargs['height'], kwargs['allow_teleport'])) or goto(
        *args, **kwargs)
    away = []
    main.kibo_follower_away = lambda: away.append(main.up)
    assert main.special_approach() is not None and main.metres() <= CATCH_METRES + 1
    # A teleport brings the own kibo out
    assert ways[0] == (204., True) and away[-1] == 204


@pytest.mark.parametrize('teleport', [True, False])
def test_a_way_onto_a_small_island_ends_on_it(on_the_minimap, teleport):
    """As far off as usual it gets off over the edge. A teleport brings the own kibo out: away before she is close"""
    main = on_the_minimap.place = Place(around(45, 20, 204))
    main.reach, main.nav_height_set = 250, lambda height, position: None
    main.ground = Island(main.kibo[:2], 11., 0., 204.)
    done, goto = [], main.world_goto
    main.kibo_follower_away = lambda: done.append('away')
    main.world_position = lambda toward: (SimpleNamespace(id=main.minimap.plane), main.at)
    main.world_start = lambda *args, height, radius, landing: done.append((height, radius)) or SimpleNamespace(
        kind='teleport' if teleport else 'walk')
    main.world_goto = lambda *args, **kwargs: done.append((kwargs['threshold'], kwargs['allow_teleport'])) or goto(
        *args, **kwargs)
    assert main.special_approach() is not None
    way = next(k for k, entry in enumerate(done) if entry[0] == 204.)
    near = done[way][1]
    assert near < 11. and done[way + 1:way + 2 + teleport] == ['away'] * teleport + [(near, False)]


@pytest.mark.parametrize('ground, metres, room', [
    (Ground(0.), 30., 30.), (Ground(0., 204.), 30., 30.), (Island((0., 0.), 60., 0., 204.), 50., 50.),
    (Island((0., 0.), 11., 0., 204.), 30., 10.5), (Island((0., 0.), 3., 0., 204.), 30., 2.5),
    # A step she jumps down
    (Island((0., 0.), 11., 190., 204.), 30., 30.)])
def test_how_far_from_it_a_flight_may_end(ground, metres, room):
    assert special_catch.layer_room(ground, (0., 0.), ground.heights[-1], metres) == room


def test_out_of_reach_is_left_after_one_look(on_the_minimap):
    main = on_the_minimap.place = Place(around(45, 10, 44), icon='always', way_up=False)
    main.reach, main.ground = 100, Ground(0.)
    looks = []
    main.special_gone = lambda: looks.append(1) or False
    assert main.special_run() == 'left' and main._special_floats and len(looks) == 1
    assert '走不过去' in main.reports[-1][1]


def test_out_of_reach_is_told_from_two_places():
    main = Place(around(0, 0))
    told = []
    for x, floats in ((0, True), (3, True), (6, True), (7, True), (8, False), (20, True)):
        main.special_out_of_reach((x, 0.), floats)
        told.append(main._special_floats)
    assert told == [False, False, True, True, False, False]


def test_not_told_gone_without_a_position():
    main = Place(around(90, 8), there=False)
    main._special_at = main.kibo[:2]
    main.special_quiet = lambda seconds: True

    def lost(*waypoints):
        main.minimap.position = None

    main.goto = lost
    assert main.special_gone() is None


def test_not_told_gone_without_a_way_off_or_in_a_fight():
    main = Place(around(90, 8), there=False)
    main._special_at = main.kibo[:2]
    main.special_quiet = lambda seconds: True
    goto, tried = main.goto, []
    main.goto = lambda *waypoints: tried.append(1)
    assert main.special_gone() is None and len(tried) == 3
    # The fight begins on the way off
    main.goto = goto
    main.is_special_hidden = lambda: distance(main.at, main.kibo[:2]) > 10
    assert not main.special_gone()


def test_one_limit_for_all(on_the_minimap, clock):
    # A blocked way to a figure on the rim
    main = on_the_minimap.place = Place(around(90, 80), icon='riding')
    walks = []
    main.goto = lambda *waypoints: walks.append(1) or clock.tick(40)
    assert main.special_approach() is None and len(walks) == 2
    main._special_limit = special_catch.Timer(60).start()
    clock.tick(70)
    assert main.special_approach() is None and len(walks) == 2


def test_minimap_figure():
    # Live 12-23 17:11, from about (656, 1105)
    icon = MinimapSpecial((178.5, 151.0), .91)
    assert icon.bearing == pytest.approx(130, abs=1) and icon.on_rim
    assert math.hypot(*icon.offset) > MINIMAP_RIM


@pytest.mark.parametrize('away, on_rim', [(38.2, False), (54.9, True), (59.3, True)])
def test_minimap_rim(away, on_rim):
    """The farthest figure on the way, and the nearest and farthest one on the rim, 12-22 to 12-25. 54.9 px to the west
    was no rim on 12-25, and a direction was taken for a place"""
    centre = MinimapSpecial((0, 0), 1.).offset
    assert MinimapSpecial((-away - centre[0], -centre[1]), .9).on_rim is on_rim


def test_way_left():
    # 24 m on the map, 14 m up: 20 m walked towards it
    assert way_left((0, 0), 27.8, (0, 20), 14.6, 0.) == pytest.approx(4, abs=.2)
    # Level ground, whole metres
    assert way_left((0, 0), 32, (0, 22), 10, 0.) == pytest.approx(10, abs=.5)
    # Too short a way, across it, or a distance that does not fit
    assert way_left((0, 0), 20, (0, 3), 17, 0.) is None
    assert way_left((0, 0), 20, (20, 0), 28, 0.) is None
    assert way_left((0, 0), 20, (0, 15), 30, 0.) is None


def test_place_by_distances():
    # 10 m east and 8 m north of the first place, 15 m up, whole metres
    kibo, places = (10., 8.), [(0., 0.), (0., 9.), (9., 9.)]
    looks = [(p, round(math.hypot(distance(p, kibo), 15))) for p in places]
    assert distance(place_by_distances(looks), kibo) < 2.5
    # Two places, or three in one line
    assert place_by_distances(looks[:2]) is None
    assert place_by_distances([((0., 0.), 20), ((0., 9.), 15), ((0.5, 18.), 14)]) is None
    # It walked away between them
    assert place_by_distances([looks[0], looks[1], (places[2], 60)]) is None


@pytest.mark.parametrize('hidden, limit', [(False, True), (True, False)])
def test_what_is_written_before_a_throw(monkeypatch, hidden, limit):
    main = Place(around(90, 8))
    main._special_at = main.kibo[:2]
    main.is_special_hidden = lambda: hidden
    main.is_hp_bar, main.hp_ratio, main.follower_state = lambda: True, lambda: .64, lambda: ''
    main._special_limit = special_catch.Timer(900).start() if limit else None
    lines, frames = [], []
    monkeypatch.setattr(special_catch.logger, 'attr', lambda name, text: lines.append((name, text)))
    main.special_frame = frames.append
    main.special_hands_on = lambda: None
    main.catch = lambda **kwargs: 'none'
    assert main.special_throw(throws=1) == 'none' and frames == ['star']
    name, text = lines[0]
    assert name == 'SpecialThrow' and text.startswith('fight' if hidden else 'calm')
    assert 'HP 64%, own kibo unread, 8 m' in text and ('of 900' in text) == limit


@pytest.mark.parametrize('states, put_away_at', [(['away'], 1), (['', '', 'out'], 3), ([''] * 9, 9)])
def test_the_button_of_the_own_kibo_is_read_for_a_while(states, put_away_at):
    main = Place(around(90, 8))
    left, looks = list(states), []
    main.loop = lambda **kwargs: range(9)
    main.follower_state = lambda: looks.append(1) or (left.pop(0) if left else '')
    main.kibo_follower_away = lambda: looks.append('away')
    assert not main.special_follower_away()
    # And looked at once more: nobody took it away here
    assert looks == [1] * put_away_at + ['away', 1]


def test_not_where_it_was_thought_to_be(on_the_minimap):
    """
    Live 12-24: on the rim of the minimap, so walked to 40 m in its direction. Nothing there, and from the sides of
    that place its marker showed 34 m off: star-link was tried from there, at the kibo that stood nearest
    """
    main = on_the_minimap.place = Place(around(0, 62))
    blind = [None] * 3
    main.special_sign = lambda seconds=1.2: blind.pop() if blind else main.special_marker()
    main.special_around = main.special_marker
    main._special_at = main._special_icon = None
    sign = main.special_approach(around(0, 40)[:2])
    assert sign is not None and sign.distance <= CATCH_METRES
    assert main.metres() <= CATCH_METRES


@pytest.mark.parametrize('markers, plates, rare, far', [
    ([34], False, False, True), ([25], False, False, False), ([], False, False, False),
    # The distance was not read
    ([0], False, False, False),
    # One close by among them, or its marker is out and its plate shows
    ([34, 20], False, False, False), ([34], True, False, False),
    ([34], False, True, False),
])
def test_too_far_for_a_card(monkeypatch, markers, plates, rare, far):
    main = Place(around(0, 20))
    main._rare = rare
    main.sign_markers = lambda: [SpecialMarker((640, 200), metres) for metres in markers]
    monkeypatch.setattr(special_catch, 'special_plates', lambda image: ['SPECIAL'] * plates)
    assert main.special_too_far() == far


def test_no_name_from_a_plate_beside_a_marker_out_of_the_picture():
    """12-24: an ordinary 冰灵偶 in the picture, the marker of the 异色兔耳鳐 below it for 「behind her」"""
    main = Place(around(0, 20))
    main.loop = lambda **kwargs: pytest.fail('a plate is read')
    assert main.special_read_name(SpecialMarker((620, 595), 34, 'down')) == ''


def test_only_the_direction_was_known(on_the_minimap):
    """The same place walked to: it is searched from there, the sides of an empty place are not gone through"""
    main = on_the_minimap.place = Place(around(0, 74), icon='riding')
    main.special_around = lambda: pytest.fail('around an empty place')
    main._special_at = main._special_icon = None
    main._special_guess = True
    sign = main.special_approach(around(0, 40)[:2])
    assert sign is not None and main.metres() <= CATCH_METRES and not main._special_guess


def test_a_place_that_was_seen_is_gone_around(on_the_minimap):
    main = on_the_minimap.place = Place(around(0, 40), there=False)
    tried = []
    main.special_around = lambda: tried.append(main.at)
    main._special_at = main._special_icon = None
    assert main.special_approach(around(0, 40)[:2]) is None and tried


@pytest.mark.parametrize('off, seen, turns', [
    (0, True, 0), (60, True, 1), (-140, True, 2),
    # Close by the marker is out, its plate only shows in the picture
    (60, False, 1), (-60, False, 2), (180, False, 3),
])
def test_in_front_before_star_link(on_the_minimap, off, seen, turns):
    main = on_the_minimap.place = Place(around(0, 10), camera=-off % 360)
    turned = []

    def aside(turn):
        turned.append(turn)
        main.turn(turn)

    def sign(seconds=1.2):
        marker = main.special_marker()
        return marker if seen or not marker.side else None

    main.special_look_aside, main.special_sign = aside, sign
    found = main.special_front()
    if turns == 3:
        assert found is None and main.view == -off % 360
    else:
        assert found is not None and not found.side
    assert len(turned) <= turns


def test_no_aim_at_a_marker_out_of_reach(monkeypatch):
    main = Place(around(0, 34))
    ended = []
    main.aim_hold = lambda: SimpleNamespace(
        offset=(0, 0), point=(1057, 527), move=lambda *args, **kwargs: pytest.fail('looked around'))
    main.aim_check = lambda: None
    main.aim_cancel = ended.append
    main.special_target = lambda near=None: None
    main.is_target_locked = lambda: False
    main.sign_markers = lambda: [SpecialMarker((1056, 388), 34, 'right')]
    assert not main.special_aim() and len(ended) == 1


@pytest.mark.parametrize('signs, read', [
    ([], False), ([SpecialMarker((640, 200), 34)], False), ([SpecialMarker((1056, 388), 12, 'right')], False),
    ([SpecialMarker((640, 200), 12)], True), ([SpecialMarker((300, 200), 34), SpecialMarker((640, 200), 12)], True),
])
@pytest.mark.parametrize('name, told', [('冰灵偶', ''), ('小黑小白', ''), ('星彩冰灵偶', '星彩冰灵偶'), ('', '')])
def test_a_name_only_beside_a_sign_seen_now(signs, read, name, told):
    """
    An ordinary plate is in the picture each time. A plain name beside the marker is that of a neighbour (live 12-25,
    17 m off it), a 闪光 one has the word above its plain name
    """
    main = Place(around(0, 10))
    main.signs = lambda: signs
    asked = []
    main.special_read_name = lambda marker=None: asked.append(marker) or name
    assert main.special_name_here() == (told if read else '')
    assert asked == ([signs[-1]] if read else [])


def test_front_does_not_swing():
    # At the edge a marker tells the side only: 70 to the right, then less back
    main = Place(around(0, 10))
    turned = []
    seen = iter([SpecialMarker((1056, 388), 12, 'right'), SpecialMarker((224, 388), 12, 'left'),
                 SpecialMarker((224, 388), 12, 'left')])
    main.special_look_aside = turned.append
    main.special_sign = lambda seconds=1.2: next(seen, SpecialMarker((640, 200), 12))
    assert not main.special_front().side
    assert turned[0] > 0 and 0 > turned[1] >= -turned[0] / 2 and turned[2] < 0


@pytest.mark.parametrize('metres, looks', [((34, 12), True), ((34, 0), True), ((34, 30), False)])
def test_the_nearest_marker_at_the_edge_counts(metres, looks):
    main = Place(around(0, 12))
    moved = []
    hold = SimpleNamespace(offset=(0, 0), point=(1057, 527), move=lambda *args, **kwargs: moved.append(args))
    main.aim_hold, main.aim_check, main.aim_cancel = lambda: hold, lambda: None, lambda hold: None
    main.special_target, main.is_target_locked = lambda near=None: None, lambda: False
    main.sign_markers = lambda: [SpecialMarker((1056, 388), m, 'right') for m in metres]
    assert not main.special_aim() and bool(moved) == looks


def test_on_the_mount_first_where_only_its_direction_is_known(on_the_minimap):
    """12-24: 16 s of waiting and turning around at 34 m, the marker showed 3 s after the ride began"""
    main = on_the_minimap.place = Place(around(0, 74), icon='riding')
    main._special_at = main._special_icon = None
    main._special_guess = True
    log = []
    mount, aside = main.mount_set, main.special_look_aside
    main.mount_set = lambda ride: log.append('ride') or mount(ride)
    main.special_look_aside = lambda turn: log.append('turn') or aside(turn)
    assert main.special_approach(around(0, 40)[:2]) is not None and log[0] == 'ride'


def test_special_approach_does_not_call_world_goto_when_special_at_cleared():
    """Live 12-25 10:25: steep 'up' locate cleared _special_at while gone_to stayed False, crashing world_goto(None)."""
    main = Place(around(0, 41, 30), there=True)
    main._special_at = (120., 120.)
    signs = iter([
        SpecialMarker((714, 130), 41, 'up'),
        SpecialMarker((714, 130), 41, 'up'),
        SpecialMarker((714, 130), 41, 'up'),
        None,
    ])
    main.special_sign = lambda seconds=1.2: next(signs, None)
    main.special_lift_view = lambda: None

    def clear_locate(marker, steep=''):
        main._special_at = None
        return 0., 41., 0.

    main.special_locate = clear_locate
    main.special_there = lambda *args, **kwargs: None
    main.special_search = lambda ride=False: None
    goto_positions = []
    orig_world_goto = main.world_goto

    def checked_world_goto(plane, position, *args, **kwargs):
        goto_positions.append(position)
        assert position is not None
        return orig_world_goto(plane, position, *args, **kwargs)

    main.world_goto = checked_world_goto
    assert main.special_approach() is None
    assert goto_positions == []


class Fled(Place):
    """A 珍迹 kibo that is not where it was, its plate shows on 15 m"""
    special_around = SpecialKiboCatch.special_around

    def __init__(self, kibo):
        super().__init__(kibo, camera=0.)
        self._rare, self.reach = True, 15

    def special_sign(self, seconds=1.2):
        # PLATE_AREA is so wide
        off = angle_diff(bearing(self.at, self.kibo[:2]), self.view)
        return SpecialMarker((640, 250), 10) if abs(off) <= 40 and self.there and self.metres() <= self.reach else None


@pytest.mark.parametrize('degrees', range(45, 316, 15))
def test_a_rare_one_is_looked_for_all_round_first(degrees):
    """12-27: a card reached it, it stood behind her, and five sides of its old place were walked to"""
    main = Fled(around(degrees, 7))
    main._special_at = 100., 106.
    assert main.special_around() is not None
    assert not main.walks and main._special_side == 0 and len(main.turns) <= special_catch.ROUND_LOOKS - 1


def test_a_rare_one_out_of_sight_is_looked_for_from_the_sides():
    main = Fled(around(90, 18))
    main._special_at = 100., 106.
    assert main.special_around() is not None and 1 <= len(main.walks) < len(special_catch.AROUND_TURNS)


def test_a_rare_one_that_is_nowhere():
    main = Fled(around(180, 22))
    main.there, main._special_at = False, (100., 106.)
    assert main.special_around() is None and len(main.walks) == len(special_catch.AROUND_TURNS)


def test_a_rare_one_behind_something():
    """Its marker shows and nothing is locked: to the next side each time, not back to the same place after a turn"""
    main = Fled(around(0, 14))
    main.reach, main.special_sign = 35, main.special_marker
    main._special_at = main.kibo[:2]
    for side in (1, 2):
        assert main.special_approach(around=True) is not None
        assert main._special_side == side == len(main.walks)
    assert distance(*main.walks) > special_catch.AROUND_METRES


def test_a_rare_one_is_gone_on_to_by_its_marker():
    """12-28: the marker of the look round was 25 m off, and the aim began there"""
    main = Fled(around(120, 25))
    main.reach, main.special_sign = 35, main.special_marker
    main._special_at = 100., 106.
    sign = main.special_approach(around=True)
    assert sign is not None and main.metres() <= special_catch.CATCH_METRES + 2
