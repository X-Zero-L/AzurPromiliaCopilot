"""T05 变身菜鸡: the way through the seeds and the round flown after it."""
import math
from types import SimpleNamespace

import numpy as np
import pytest

from tests.explore.chick_sim import Screen, play
from tasks.explore.minigames import chick, chick_field
from tasks.explore.minigames.chick_feet import Feet
from tasks.explore.minigames.chick_field import CELL, NONE, Field
from tasks.explore.minigames.chick_pilot import LATE, ROUND, Compass, Motion, Pilot
from tasks.explore.minigames.chick_plan import Planner
from tasks.explore.minigames.data import minigame_specs

SPEC = SimpleNamespace(id=1, plane=100000, pos=(0., 0., 50.))
# On the ground, three above each other beside the house, on its roof (6 m)
SEEDS = [(4., 0., .6), (8., 3., .6), (8., 3., 3.8), (8., 3., 7.2), (14., 3., 6.6), (16., 5., 6.6), (3., -6., .6)]


def course(roof=600, wall=None):
    """40 m square, a house of 6 m x 8 m with a flat roof at x 12..18, z -1..7"""
    n = int(40 / CELL)
    floors, ceilings = np.full((n, n, 2), NONE, np.int16), np.full((n, n, 2), 9000, np.int16)
    floors[2:-2, 2:-2, 0] = 0
    rows, columns = np.indices((n, n))
    x, z = -20 + (columns + .5) * CELL, 20 - (rows + .5) * CELL
    house = (abs(x - 15) < 3) & (abs(z - 3) < 4)
    floors[house] = (roof, NONE)
    if wall is not None:
        floors[wall(x, z)] = (900, NONE)
    return Field(floors, ceilings, (-20., 20.), 50.)


@pytest.fixture(scope='module')
def plan():
    return Planner(course(), SEEDS)


def test_it_finds_a_way_to_all_of_them(plan):
    way = plan.first((0., 0.))
    assert not way.left
    steps = plan.steps(way)
    assert {s.how for s, _ in steps} >= {'run', 'lift', 'glide'}
    took = 0
    for _, seeds in steps:
        assert not took & seeds
        took |= seeds
    assert took == (1 << len(SEEDS)) - 1
    # One take-off is enough for the stack and the roof
    assert sum(s.how == 'lift' for s, _ in steps) == 1


def test_the_way_keeps_off_the_walls():
    field = course(wall=lambda x, z: (abs(x - 2) < .3) & (abs(z) < 5))
    plan = Planner(field, SEEDS[:1])
    way = plan.first((0., 0.))
    points = [(0., 0.)] + [p[:2] for s, _ in plan.steps(way) for p in s.points]
    assert max(abs(z) for _, z in points) > 5
    free = plan.ways._fits(field.floors[:, :, 0])
    for a, b in zip(points, points[1:]):
        for n in range(21):
            spot = a[0] + (b[0] - a[0]) * n / 20, a[1] + (b[1] - a[1]) * n / 20
            assert free[field.cell(spot)]


def test_what_is_too_high_for_one_flight_takes_two():
    # On the roof of a tower beside the house: 13 m, one flight reaches 7
    field = course()
    n = field.rows
    rows, columns = np.indices((n, n))
    x, z = field.place((rows, columns))
    field.floors[(abs(x - 15) < 2) & (abs(z - 12) < 2), 0] = 12.
    plan = Planner(field, [(2., 0., .6), (15., 12., 12.6)])
    way = plan.first((0., 0.))
    assert not way.left
    assert [s.how for s, _ in plan.steps(way)].count('lift') == 2


def test_the_way_keeps_off_a_hole_she_does_not_come_out_of_on_foot():
    field = course()
    rows, columns = np.indices((field.rows, field.columns))
    x, z = field.place((rows, columns))
    field.floors[(abs(x - 4) < 1) & (z > .2) & (z < 4), 0] = -3.
    plan = Planner(field, [(8., 0., .6)])
    points = [p for s, _ in plan.steps(plan.first((0., 0.))) for p in s.points]
    assert min(z for x, z, *_ in points if 2 < x < 6) < -.4
    # Out of it she flies
    way = plan.search(plan.start((4., 2.), -3.))
    assert not way.left and [s.how for s, _ in plan.steps(way)].count('lift') == 1


def test_no_take_off_under_a_roof():
    field = course()
    field.ceilings[:, :, 0] = 5.
    assert not Planner(field, SEEDS).rises


@pytest.mark.parametrize('look', (.2, .35, .5))
def test_a_round(plan, look):
    for seed in range(3):
        got, seconds, chick = play(plan, SPEC, look=look, seed=seed)
        assert got == len(SEEDS), (seed, chick.left)
        assert seconds < 40


def test_things_in_the_way_that_are_not_in_the_data(plan):
    for seed in range(3):
        got, _, chick = play(plan, SPEC, seed=seed, things=[(2., 0., .6), (6., 1.5, .5)])
        assert got == len(SEEDS), (seed, chick.left)


@pytest.mark.parametrize('world', ({'run': 5., 'glide': 2.}, {'glide': 3.2}, {'lift': 6.4}, {'reach': .9},
                                   {'late': .45}))
def test_a_game_a_little_other_than_measured(plan, world):
    got, _, chick = play(plan, SPEC, seed=1, **world)
    assert got == len(SEEDS), chick.left


@pytest.mark.parametrize('popup', (False, True))
def test_no_tap_without_the_flight_button(plan, popup):
    # In the world an attack lies where the button is. The round may end anywhere: on the way, while a seed that does
    # not count is waited for, before a lift
    for tenths in range(15, 200, 13):
        taps = []

        class Ending(Screen):
            def appear(self, button, **kwargs):
                over = self.chick.now > tenths / 10
                if button.name == 'POPUP_CONFIRM':
                    return over and popup
                return popup or not over

            def score(self):
                # Nothing counts after the second seed
                return min(super().score(), 2)

            def click(self, button):
                taps.append(self.chick.now)
                super().click(button)

        play(plan, SPEC, screen=Ending)
        assert not taps or max(taps) <= tenths / 10


def _pilot(plan, clock):
    return Pilot(SimpleNamespace(), SPEC, plan, None, None, clock=lambda: clock[0])


def test_a_round_that_ends_by_its_clock_is_not_all_seeds(plan):
    clock = [100.]
    pilot = _pilot(plan, clock)
    pilot.begun, pilot.left = 40., 1 << 3
    assert not pilot._had_all(100.)
    # Passed a moment ago, the counter had no time to show it
    pilot.near[3] = .8, 99.
    assert pilot._had_all(100.)
    assert not pilot._had_all(100. + 2 * LATE + 1.5)
    pilot.near[3] = 1.7, 99.
    assert not pilot._had_all(100.)
    pilot.near[3], pilot.begun = (.8, 99.), 101. - ROUND
    assert not pilot._had_all(100.)


def test_a_counter_that_jumps_is_read_twice(plan):
    pilot = _pilot(plan, [5.])
    pilot.motion.place = 0., 0.
    pilot._counted(1)
    assert pilot.count == 1
    pilot._counted(7)
    pilot._counted(2)
    assert pilot.count == 2 and pilot.left.bit_count() == len(SEEDS) - 2
    pilot._counted(7)
    pilot._counted(7)
    assert pilot.count == 7 and not pilot.left


def test_a_seed_that_did_not_count_is_passed_nearer_in_this_round_only():
    plan = Planner(course(), SEEDS)
    plan.first((0., 0.))
    before = list(plan.reach)
    plan.closer(4)
    assert plan.reach[4] < before[4]
    assert not plan.search(plan.start((0., 0.), 0.)).left
    plan.first((0., 0.))
    assert plan.reach == before


def test_ways_that_lead_elsewhere_stay_known_when_something_blocks_one():
    plan = Planner(course(), SEEDS)
    way = plan.first((0., 0.))
    ways, start = plan.ways, plan.start((0., 0.), 0.)[1]
    assert ways._grounds and ways._skies
    kept = set(ways._grounds), set(ways._skies)
    x, z = plan.steps(way)[0][0].points[0][:2]
    # What the steps needed more
    more = set(ways._skies)
    # In the corner behind everything
    ways.block((-17., -17.), 0.)
    assert start not in ways._grounds and set(ways._skies) == more
    ways.block((x / 2, z / 2), 0., radius=1.)
    new = plan.search(('ground', start), beam=10)
    fresh = Planner(course(), SEEDS)
    fresh.ways.block((-17., -17.), 0.)
    fresh.ways.block((x / 2, z / 2), 0., radius=1.)
    assert new.time == pytest.approx(fresh.search(('ground', start), beam=10).time)
    points = [(0., 0.)] + [p[:2] for s, _ in plan.steps(new)[:1] for p in s.points]
    assert all(math.dist((x / 2, z / 2), [u + (v - u) * n / 20 for u, v in zip(a, b)]) > .9
               for a, b in zip(points, points[1:]) for n in range(21))
    ways.unblock()
    assert (set(ways._grounds), set(ways._skies)) == kept
    assert plan.search(('ground', start), beam=10).time == pytest.approx(way.time)


def test_hops_are_the_same_when_they_were_kept():
    field = course()
    seeds = [(2., 0., .6), (15., 12., 12.6)]
    rows, columns = np.indices((field.rows, field.columns))
    x, z = field.place((rows, columns))
    field.floors[(abs(x - 15) < 2) & (abs(z - 12) < 2), 0] = 12.
    one = Planner(field, seeds)
    field.hops = one.hops()
    two = Planner(field, seeds)
    assert len(two.far) == len(two.groups)
    for a, b in zip(one.far.values(), two.far.values()):
        assert np.allclose(a[0], b[0], atol=.006) and np.array_equal(a[1][np.isfinite(a[0])], b[1][np.isfinite(a[0])])
    assert not two.first((0., 0.)).left
    # Of another course, or made before a constant was changed
    field.hops['moves'] = field.hops['moves'] * 1.1
    assert not Planner(field, seeds).far


def test_the_motion_counts_a_push_from_when_it_shows():
    motion = Motion()
    motion.fix((0., 0.), 10.)
    motion.push(10., 90., 5.)
    assert motion.at(10.3) == pytest.approx((0., 0.))
    assert motion.at(11.3) == pytest.approx((5., 0.))
    motion.push(10.5)
    assert motion.at(12.) == pytest.approx((2.5, 0.))


def test_the_cone_is_not_believed_when_it_jumps():
    compass = Compass()
    for _ in range(4):
        compass.read(33.)
    assert compass.view == pytest.approx(30.)
    for _ in range(9):
        compass.read(100.)
    assert compass.view == pytest.approx(30.)
    for cone in (45, 60, 75, 90):
        compass.read(cone)
    assert compass.view == pytest.approx(87.)


def test_where_she_goes_is_the_judge():
    compass = Compass()
    for _ in range(4):
        compass.read(200.)
    compass.went(20.)
    assert compass.view == pytest.approx(197.)
    compass.went(25.)
    assert compass.view == pytest.approx(25.)
    assert math.isclose(compass.last, 25.)


def _went(feet, places, seconds=.3, pushes=None):
    for a, b, push in zip(places, places[1:], pushes or [None] * len(places)):
        feet.fix(b, (b[0] - a[0], b[1] - a[1]) if push is None else push, seconds)
    return feet.height()


def _way(a, b, metres=1.7):
    n = math.ceil(math.dist(a, b) / metres)
    return [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]


def test_past_the_edge_of_the_roof_she_is_on_the_ground(plan):
    feet = Feet(plan.ways, 7.)
    feet.begin((15., 3.), 6.)
    assert feet.height()[0] == pytest.approx(6.)
    high, sure = _went(feet, _way((15., 3.), (17., 3.)))
    assert high == pytest.approx(6.) and sure > .9
    high, sure = _went(feet, _way((17., 3.), (24., 3.)))
    assert high == pytest.approx(0., abs=.1) and sure > .9


def test_a_wall_nobody_can_go_through_tells_the_floor(plan):
    # Thought to be on the ground beside the house, and she walks over its roof
    feet = Feet(plan.ways, 7.)
    feet.begin((11., 3.), 0.)
    high, sure = _went(feet, [(11., 3.), *_way((12.5, 3.), (17., 3.))] + _way((17., 3.), (13., 1.)))
    assert high == pytest.approx(6.) and sure > .8


def test_something_unknown_that_holds_her_is_no_other_floor(plan):
    feet = Feet(plan.ways, 7.)
    feet.begin((0., 0.), 0.)
    high, sure = _went(feet, [(0., 0.)] * 8, pushes=[(1.7, 0.)] * 8)
    assert high == pytest.approx(0.) and sure > .8


def test_the_flight_button_lifts_her_and_a_roof_stops_her():
    field = course()
    plan = Planner(field, SEEDS)
    feet = Feet(plan.ways, 7.)
    feet.begin((0., 0.), 0.)
    feet.tap(True)
    assert _went(feet, [(0., 0.)] * 9)[0] == pytest.approx(7.)
    # Over the house she drops onto its roof
    _went(feet, _way((0., 0.), (15., 3.), .75))
    feet.tap(False)
    assert _went(feet, [(15., 3.)] * 6)[0] == pytest.approx(6.)
    field.ceilings[:, :, 0] = 5.
    feet = Feet(Planner(field, SEEDS).ways, 7.)
    feet.begin((0., 0.), 0.)
    feet.tap(True)
    assert _went(feet, [(0., 0.)] * 9)[0] == pytest.approx(3.8)


COURSES = {s.id: s for s in minigame_specs(types=[5]) if len(s.objects_by_tag('zz')) > 1}


@pytest.mark.parametrize('pl', sorted(COURSES))
def test_the_floors_of_every_course(pl):
    path = chick_field.FOLDER / f'{pl}.npz'
    with np.load(path, allow_pickle=False) as data:
        assert sorted(data.files) == sorted(('ceilings', 'floors', 'origin', *chick_field.HOPS))
        assert all(data[k].dtype.kind in 'iuf' for k in data.files)
        floors, ceilings, origin = data['floors'], data['ceilings'], data['origin']
    assert floors.dtype == ceilings.dtype == np.int16 and floors.shape == ceilings.shape
    assert origin.dtype == np.float64 and origin.shape == (2,)
    spec = COURSES[pl]
    here = chick_field.field(spec)
    # Made with the constants of today: else each round begins with a long wait
    course = chick.planner(spec)
    assert len(course.far) == len(here.hops['groups'])
    # She starts on a floor, and there is a way to all seeds in the time of a round. One of 20010 is out of reach so far
    assert abs(here.floor(spec.pos[:2], .5)) < 1.
    assert course.first(spec.pos[:2]).left == {20010: 1 << 24}.get(pl, 0)


def test_a_course_without_its_floors_is_not_played(monkeypatch, tmp_path):
    monkeypatch.setattr(chick_field, 'FOLDER', tmp_path)
    chick_field.field.cache_clear()
    chick.planner.cache_clear()
    said = []
    monkeypatch.setattr(chick.logger, 'warning', said.append)
    ui = SimpleNamespace()
    assert chick.chick_seeds(ui, COURSES[10104]) == chick.SKIP
    assert 'not in the data' in said[0]
