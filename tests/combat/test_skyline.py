"""
Her place from where the sky shows (tasks/combat/skyline.py), with pictures drawn from the table of scene 620
"""
import math

import cv2
import numpy as np
import pytest

from tasks.combat.marker_walk import ROUTE_UNSURE
from tasks.combat.skyline import BACK, CELL, EYE, FOCAL, LOW, sky_view
from tasks.combat.stage_route import SKY_EVERY, SKY_MOVED, SKY_TURNED, SPOTS, StagePosition, StageRoute

BLUE, GREEN = (170, 215, 250), (70, 120, 60)
# 12-24: where she was at three moments of the way to the third place of 10402, worked out from the marker and the tree
WAY = (276.4, 92.8), (279.1, 89.9), (281.4, 84.7)
# Where she thought she was then
THOUGHT = 293., 97.


@pytest.fixture(scope='module')
def route():
    return StageRoute.of(3003)


def filled(route, x, z, height, camera, pitch, across, rows):
    """
    Args:
        x, z, height (float): Where she stands
        camera, pitch (float): Degrees the camera looks to and down
        across, rows (np.ndarray): Pixels of a grid

    Returns:
        np.ndarray: (rows, across) if the scene stands there
    """
    line, way, down = route.skyline, math.radians(camera), math.radians(pitch)
    i, j, known = line._square(np.array([x - math.sin(way) * BACK * math.cos(down)]),
                               np.array([z - math.cos(way) * BACK * math.cos(down)]))
    assert known.all()
    eye = height + EYE + BACK * math.sin(down) - line.ground[i[0], j[0]]
    scene = line.scene[i[0], j[0], int(eye > (line.low + line.high) / 2)]
    across, up = np.meshgrid((across - 640) / FOCAL, (360 - rows) / FOCAL)
    ahead = math.cos(down) + up * math.sin(down)
    over = np.degrees(np.arctan2(up * math.cos(down) - math.sin(down), np.hypot(ahead, across)))
    cell = np.floor((over - LOW) / CELL).astype(int).clip(0, 31).astype(np.uint32)
    direction = np.floor((camera + np.degrees(np.arctan2(across, ahead))) % 360 / 2).astype(int) % 180
    return (scene[direction] >> cell) & 1 == 1


class Drawn:
    """What the camera shows of the scene, with her at a place and the marker in the view"""

    def __init__(self, route, x, z, camera=117., pitch=4.):
        height = route.height[2][int((z - route.origin[2]) / route.cell), int((x - route.origin[0]) / route.cell)]
        scene = filled(route, x, z, height, camera, pitch, np.arange(1280), np.arange(720))
        self.image = np.where(scene[..., None], GREEN, BLUE).astype(np.uint8)
        # The marker is as high over the ground as the eye
        goal, way, down = route.places[2], math.radians(camera), math.radians(pitch)
        beside, before = goal[0] - x, goal[2] - z
        far = beside * math.sin(way) + before * math.cos(way) + BACK * math.cos(down)
        right = beside * math.cos(way) - before * math.sin(way)
        above = goal[1] - height - BACK * math.sin(down)
        depth = far * math.cos(down) - above * math.sin(down)
        self.marker = (640 + FOCAL * right / depth,
                       360 - FOCAL * (far * math.sin(down) + above * math.cos(down)) / depth)
        self.metres = round(math.dist((x, height, z), goal))
        self.view = sky_view(self.image, self.marker)


def spots(route, x, z, camera, spread=4., at=100.):
    position = StagePosition(route, 2)
    position.x = x + position.random.normal(0, spread, SPOTS)
    position.z = z + position.random.normal(0, spread, SPOTS)
    position.camera, position.speed, position.before = np.full(SPOTS, camera), np.ones(SPOTS), np.zeros(SPOTS)
    position.aimed, position.at = True, at
    return position


def off(position, place):
    return math.dist((np.median(position.x), np.median(position.z)), place)


class TestSkyView:
    def test_sky(self):
        image = np.full((720, 1280, 3), GREEN, np.uint8)
        image[:300, 700:] = BLUE
        sky, seen = sky_view(image)
        # Column 0 is 44 degrees to the left, 22 the middle. The first rows are part of the view, she is not
        assert sky[2:36, 30].all() and not sky[2:36, 15].any() and not sky[40:, 30].any()
        assert seen[2, 30] and not seen[45, 22]
        # In the evening it is darker
        assert (sky_view(cv2.convertScaleAbs(image, alpha=0.75))[0] == sky).all()

    def test_marker_is_not_the_scene(self):
        image = np.full((720, 1280, 3), GREEN, np.uint8)
        image[:300, 700:] = BLUE
        _, seen = sky_view(image, (900, 200))
        assert not seen[25, 34] and seen[5, 34]

    def test_no_sky(self):
        # In a wood, and before a grey wall that is a little brighter
        image = np.full((720, 1280, 3), GREEN, np.uint8)
        assert sky_view(image) is None
        image[:300] = (70, 80, 85)
        assert sky_view(image) is None


class TestSkyline:
    def test_place_it_was_drawn_at(self, route):
        for x, z in WAY:
            drawn = Drawn(route, x, z)
            places = np.array([(x, z), THOUGHT])
            height = np.array([316., 316.])
            camera = np.degrees(np.arctan2(343.3 - places[:, 0], 37.4 - places[:, 1]))
            camera += 117 - camera[0]
            here, there = route.skyline.misfit(drawn.view, *places.T, height, camera, np.full(2, 4.))
            assert here < 0.02 and there > 0.04

    def test_not_known(self, route):
        drawn = Drawn(route, *WAY[0])
        far = route.skyline.misfit(drawn.view, *np.array([[0.], [0.], [316.], [117.], [4.]]))
        assert np.isnan(far).all() and not route.skyline.known(np.zeros(1), np.zeros(1)).any()


class TestLookUp:
    def test_finds_her(self, route):
        """12-24: 16 m off beside the root, and sure of it. No picture alone moves her, but the second one does"""
        position = spots(route, *THOUGHT, 117.)
        for k, (x, z) in enumerate(WAY):
            drawn = Drawn(route, x, z)
            position.at = 100. + k
            if k:
                # The step from the last place, as move() does it
                position.x, position.z = position.x + x - WAY[k - 1][0], position.z + z - WAY[k - 1][1]
            assert position.look(drawn.metres, math.degrees(math.atan((drawn.marker[0] - 640) / FOCAL)))
            assert position.looks_up()
            assert position.look_up(drawn.view, drawn.metres, drawn.marker) < 0.03
        assert off(position, WAY[-1]) < 3

    def test_stays_where_she_is(self, route):
        position = spots(route, *WAY[2], 117., spread=2.)
        drawn = Drawn(route, *WAY[2])
        assert position.look_up(drawn.view, drawn.metres, drawn.marker) < 0.03
        assert off(position, WAY[2]) < 2.5

    @pytest.mark.parametrize('seed', range(3))
    def test_does_not_know(self, route, seed):
        """Sky where there is none at any place of that distance: a cloud of light, a page over the view"""
        position = spots(route, *WAY[1], 117.)
        drawn = Drawn(route, *WAY[1])
        blots = np.random.default_rng(seed).random((6, 11)) < 0.5
        image = np.where(np.kron(blots, np.ones((120, 117), bool))[:720, :1280, None], BLUE, GREEN).astype(np.uint8)
        before = position.x.copy(), position.z.copy()
        assert position.look_up(sky_view(image, drawn.marker), drawn.metres, drawn.marker) is None
        assert position.look_up(None, drawn.metres, drawn.marker) is None
        assert (position.x == before[0]).all() and (position.z == before[1]).all()

    @pytest.mark.parametrize('there, here, told', [(0.044, 0.12, True), (0.044, 0.07, False), (0.07, 0.2, False)])
    def test_not_where_the_spots_are(self, route, monkeypatch, there, here, told):
        """12-25 10:18:51, 10402: no place fits the sky well, but one 20 m away much better, she fell a moment later"""
        monkeypatch.setattr(type(route.skyline), 'misfit', lambda self, view, x, z, *_: np.where(
            np.hypot(x - WAY[1][0], z - WAY[1][1]) < 3, there, here))
        drawn = Drawn(route, *WAY[1])
        position = spots(route, *THOUGHT, 117., spread=1.)
        before = position.x.copy()
        found = position.look_up(drawn.view, drawn.metres, drawn.marker)
        if not told:
            assert found is None and (position.x == before).all()
            return
        # One picture makes her unsure, the next ones move her
        assert found == there and position.spread() > ROUTE_UNSURE
        for _ in range(2):
            position.look_up(drawn.view, drawn.metres, drawn.marker)
        assert off(position, WAY[1]) < 4 and position.spread() < ROUTE_UNSURE

    def test_marker_out_of_view(self, route):
        """The spots know where the camera looks to: they are weighed, none is put anywhere"""
        position = spots(route, *WAY[2], 117., spread=3.)
        drawn = Drawn(route, *WAY[2])
        assert position.look_up(drawn.view, drawn.metres) < 0.03
        assert off(position, WAY[2]) < 3
        # Nothing fits: no change
        position = spots(route, *THOUGHT, 117., spread=1.)
        before = position.x.copy()
        assert position.look_up(drawn.view, drawn.metres) is None and (position.x == before).all()

    def test_when(self, route):
        position = spots(route, *WAY[0], 117.)
        assert position.looks_up()
        position.look_up(None, 90)
        position.at += SKY_EVERY / 2
        assert not position.looks_up()
        position.at += SKY_EVERY
        assert position.looks_up()
        # The same picture again tells nothing new, from another place or to another side it does
        drawn = Drawn(route, *WAY[0])
        position = spots(route, *WAY[0], 117.)
        position.look_up(drawn.view, drawn.metres, drawn.marker)
        position.at += 5
        assert not position.looks_up()
        position.x = position.x + SKY_MOVED
        assert position.looks_up()
        position.x = position.x - SKY_MOVED
        position.camera = position.camera + SKY_TURNED + 5
        assert position.looks_up()
        # Nobody knows where the camera looks to
        position.camera = np.linspace(0, 360, SPOTS)
        assert position.looks_up()
        # Not far from any drop, and not in a scene without a table
        position.x = position.x + 60
        assert not position.looks_up()
        other = StagePosition(StageRoute.of(3034), 1)
        assert other.start(60) and other.route.skyline is None and not other.looks_up()

    def test_way_she_came_goes_with_her(self, route):
        position = spots(route, *THOUGHT, 117.)
        position.track = [(290., 110.), THOUGHT]
        drawn = Drawn(route, *WAY[2])
        for _ in range(3):
            position.look_up(drawn.view, drawn.metres, drawn.marker)
        (x, z), here = position.track
        assert here == pytest.approx((position.x.mean(), position.z.mean()))
        assert (x - here[0], z - here[1]) == pytest.approx((290 - THOUGHT[0], 110 - THOUGHT[1]))
