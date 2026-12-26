"""T05 变身菜鸡: the way through the seeds and the round flown after it."""
import math
from types import SimpleNamespace

import numpy as np
import pytest

from tests.explore.chick_sim import Screen, play, shut_in
from tasks.explore.minigames import chick, chick_field
from tasks.explore.minigames.chick_feet import Feet
from tasks.explore.minigames.chick_field import CELL, NONE, Field
from tasks.explore.minigames.chick_pilot import AT, LATE, ROUND, Compass, Motion, Pilot
from tasks.explore.minigames.chick_plan import EDGE, RUN, Planner, Step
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


def test_the_longer_way_is_known_to_the_rest_of_a_group():
    # Down in a pit: a flight from there takes the lower seed, which is counted already, and is too low for the other
    field = course()
    x, z = field.place(np.indices((field.rows, field.columns)))
    field.floors[(abs(x + 10) < 4) & (abs(z) < 4), 0] = -6.
    plan = Planner(field, [(2., 0., 1.6), (4., 0., 4.9)])
    assert plan.groups == [0b11]
    start = plan.start((-10., 0.), -6.)
    assert {move.seeds for move in plan._known_direct(start[1])} == {0b01}
    way = plan.search(start, 0b10)
    assert not way.left and sum(s.how == 'lift' for s, _ in plan.steps(way)) == 2


def test_out_of_a_deep_yard_it_takes_two_floors_more():
    # From -12 one flight ends on the floor at -6, one from there on the ground, and the seed takes a third
    field = course()
    x, z = field.place(np.indices((field.rows, field.columns)))
    field.floors[(abs(x + 8) < 7) & (abs(z) < 3), 0] = -6.
    field.floors[(abs(x + 12) < 3) & (abs(z) < 3), 0] = -12.
    plan = Planner(field, [(4., 0., 7.6), (-5., 0., 1.6)])
    start = plan.start((-13., 0.), -12.)
    assert not plan.search(start, 0b01, beam=60).steps
    way = plan.beyond(start, 0b01)
    assert not way.left and sum(s.how == 'lift' for s, _ in plan.steps(way)) == 3
    assert plan.beyond(start, 0) is None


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


def test_she_flies_off_where_the_round_begins_in_a_corner_she_can_not_leave_on_foot():
    # 20010 12-26 09:58: beside a wall, where the data has no floor. A minute on foot, then 28 times the flight button
    # with "no way", for her feet were taken to be 99 m under the ground from the first one on: 0 of 26
    plan = Planner(course(wall=lambda x, z: (x < -.1) & (x > -1.) & (abs(z) < 3)), SEEDS)
    plan.first((0., 0.))
    start = -.2, 0.
    assert plan.ways.node(start, .5) is None
    for seed in range(3):
        got, seconds, chick = play(plan, SPEC, seed=seed, start=start, things=shut_in(*start))
        assert got == len(SEEDS), (seed, chick.left)
        assert chick.taps[0] < 15 and seconds < 75


@pytest.mark.parametrize('seed', range(4))
def test_she_does_not_come_down_where_she_was_shut_in(plan, seed):
    # The shortest way from the air goes back down right there: 20011 in the simulator, up and down to the end
    start = 0., .5
    got, seconds, chick = play(plan, SPEC, seed=seed, start=start, things=shut_in(*start))
    assert got == len(SEEDS), chick.left
    assert seconds < 60 and all(math.dist(t[1:3], start) > .8 for t in chick.track if t[0] > chick.taps[0] + 8)


@pytest.mark.parametrize('wrong', ((3,), (2, 3)))
def test_a_seed_that_was_crossed_out_for_another(wrong):
    # 10104 12-25: she stood 68 s where the last one had been, until the round ended by its clock
    seeds = [(4., 0., .6), (15., 3., 6.6), (3., -6., .6), (-8., 4., .6)]
    plan = Planner(course(), seeds)
    plan.first((0., 0.))
    for seed in range(3):
        got, seconds, chick = play(plan, SPEC, seed=seed, wrong=wrong)
        assert got == len(seeds), (seed, chick.left)
        assert seconds < 60


def test_a_swap_is_flown_to_before_the_next_one():
    # Both had their tries: a plan made anew on the way swapped them back, and she turned round
    pilot = _pilot(Planner(course(), [(4., 0., .6), (7., 2., .6)]), [5.])
    pilot.motion.place, pilot.motion.time = (6., 1.), 5.
    pilot.booked, pilot.left = [[0, .5, [(5.5, 1.)]]], 1 << 1
    pilot.tries = [2, 2]
    pilot._mixed_up()
    assert pilot.left == 1 << 0
    pilot._mixed_up()
    assert pilot.left == 1 << 0
    pilot.tries[0] += 1
    pilot._mixed_up()
    assert pilot.left == 1 << 1


def _without_ways(seeds, never=0):
    """A pilot at the start of the course, and what was searched for. No way is found until ways[0] is True"""
    pilot = _pilot(Planner(course(), seeds), [5.])
    pilot.motion.place, pilot.motion.time = (0., 0.), 5.
    pilot.planner.never = never
    ways, asked, search = [False], [], pilot.planner.search

    def searched(node, left, **kwargs):
        asked.append(left)
        return search(node, left, **kwargs) if ways[0] else None

    pilot.planner.search = searched
    pilot.planner.beyond = lambda node, left: None
    pilot.wait = lambda seconds: None
    pilot._loose = lambda *args, **kwargs: None
    pilot.feet.search = lambda place: None
    return pilot, ways, asked


def test_plans_without_a_way_give_no_seed_up():
    # The last one is a seed without a way from the start (20010), and plans fail at three places
    seeds = [(3. + n, (-1) ** n * 2., .6) for n in range(5)] + [(3., -6., 30.)]
    pilot, ways, asked = _without_ways(seeds, never=1 << 5)
    for _ in range(4):
        assert pilot.plan() is None
    ways[0] = True
    way = pilot.plan()
    assert asked == [0b111111] * 5
    assert way.left == 1 << 5


def test_a_missed_landing_is_tried_again_when_no_other_leads_on():
    # The only way up the tower is over the roof of the house, and she slipped off it
    field = course()
    x, z = field.place(np.indices((field.rows, field.columns)))
    field.floors[(abs(x - 15) < 2) & (abs(z - 12) < 2), 0] = 12.
    pilot = _pilot(Planner(field, [(15., 12., 12.6)]), [5.])
    pilot.motion.place, pilot.motion.time = (0., 0.), 5.
    pilot.wait = lambda seconds: None
    pilot._loose = lambda *args, **kwargs: None
    pilot.feet.search = lambda place: None
    assert not pilot.plan().left
    pilot.planner.missed((15., 3.), radius=7.)
    assert pilot.plan() is None
    assert not pilot.plan().left


def test_a_seed_she_was_never_at_is_not_swapped_for_a_taken_one():
    seeds = [(4., 0., .6), (6., 1., .6), (7., 2., .6)]
    pilot, _, _ = _without_ways(seeds)
    # The first is taken, the way there led past the others
    pilot.booked, pilot.left = [[0, .5, [(5.5, 1.)]]], 0b110
    for _ in range(4):
        assert pilot.plan() is None
    assert pilot.left == 0b110
    # She was at the second one and it does not count: that one is it, though there is no way to the third
    pilot.tries[1] = 2
    pilot.plan()
    assert pilot.left == 0b101


def test_she_waits_for_the_end_when_no_way_leads_to_the_last_one():
    plan = Planner(course(), [*SEEDS[:2], (3., -6., 30.)])
    assert plan.first((0., 0.)).left == plan.never == 1 << 2
    got, seconds, chick = play(plan, SPEC, seed=1)
    assert got == 2 and chick.now >= 150 and not chick.taps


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


@pytest.mark.parametrize('late', (.15, .3, .5))
def test_the_motion_learns_how_late_a_push_shows(late):
    # Another emulator or a phone: with .15 s too much she turned a metre before every corner
    motion, way = Motion(), [(0., 90.), (1., 0.), (2.1, 90.), (3., None), (3.6, 180.), (4.5, 270.), (5.7, 0.)]
    place, now = (0., 0.), 0.
    motion.fix(place, now)
    while now < 6.5:
        # What she does shows after `late`, and a reading is some centimetres off
        for begun, angle in way:
            if now - .1 < begun <= now + 1e-9:
                motion.push(begun, angle, 5.7)
        now = round(now + .1, 2)
        angle = [None, *(a for begun, a in way if begun + late < now - .01)][-1]
        if angle is not None:
            turn = math.radians(angle)
            place = place[0] + .57 * math.sin(turn), place[1] + .57 * math.cos(turn)
        if round(now * 10) % 3 == 0:
            motion.fix((place[0] + (-.05, .05)[round(now * 10) % 2], place[1]), now)
    assert motion.delay == pytest.approx(late, abs=.051)


def test_a_wall_tells_nothing_about_the_delay():
    motion = Motion()
    motion.push(-1., 90., 5.7)
    motion.fix((0., 0.), 0.)
    for n in range(1, 30):
        motion.push(n * .3 - .1, 90. + n * 20, 5.7)
        motion.fix((0., 0.), n * .3)
    assert motion.delay == .3


def test_the_first_step_waits_for_a_view_two_readings_agree_on():
    # 10106: a cone read wrong at the start sent her into the rocks behind her
    compass = Compass()
    assert compass.best is None
    compass.read(153.)
    assert compass.best is None
    compass.read(33.)
    assert compass.best is None
    compass.read(35.)
    assert compass.best == pytest.approx(30., abs=3.)
    compass.read(210.)
    assert compass.view is None and compass.best == pytest.approx(30., abs=3.)


class Track:
    """The stick and the clock of a pilot that is sent round corners"""

    def __init__(self, took=.3):
        self.now, self.camera, self.log, self.took = 0., 0., [], took

    def steer(self, angle, radius=40, after=0.):
        self.now += max(after, 0.)
        self.log.append((round(self.now, 2), round(angle) % 360))

    def release(self, after=0.):
        self.now += max(after, 0.)
        self.log.append((round(self.now, 2), None))


def test_corners_before_the_next_picture_are_timed_by_the_touch(plan):
    track = Track()
    pilot = Pilot(SimpleNamespace(joystick=track), SPEC, plan, None, None, clock=lambda: track.now)
    pilot.motion.place, pilot.motion.time = (0., 0.), 0.
    pilot.look = lambda: None
    # A metre north, one east, half of one south: .44 s of run, and a look takes .3
    pilot.took = .4
    points = [(x, z, 0., 0., 0.) for x, z in ((0., 1.), (1., 1.), (1., .5))]
    assert pilot.follow(points)
    assert track.log == [(0., 0), (.18, 90), (.35, 180), (.44, None)]
    # What was sent on its way is where she is taken to be, not later by the time the touch took
    assert pilot.motion.at(5.) == pytest.approx((1., .5), abs=.02)


def test_what_holds_her_is_ahead_of_where_she_is(plan):
    # The corner she would be at without it lies metres behind it: blocked there, the next way led into it again
    track = Track(took=.3)
    pilot = Pilot(SimpleNamespace(joystick=track), SPEC, plan, None, None, clock=lambda: track.now)
    points = [(x, z, 0., 0., 0.) for x, z in ((0., 3.), (2., 3.), (2., 5.), (4., 5.))]
    blocked = []

    def look():
        # She stands before the first corner and does not get on
        track.now += .3
        pilot.motion.fix((0., 1.5), track.now - .1)

    pilot.look = look
    pilot._block, pilot._loose = blocked.append, lambda *args, **kwargs: None
    pilot.motion.fix((0., 0.), 0.)
    pilot.took = .3
    assert not pilot.follow(points)
    assert blocked == [points[0]]


def test_pushes_are_kept_for_as_long_as_they_are_needed():
    # Several in one look round corners close together
    motion = Motion()
    motion.push(0., 90., 5.)
    for n in range(40):
        motion.push(1. + n * .05, 90. * (n % 2), 5.)
    motion.place, motion.time = (0., 0.), 1.
    assert motion.way(.3, 1.3)[0] == pytest.approx(5.)
    motion.push(9., 0., 5.)
    # What she did before all of them is known too
    assert len(motion.pushes) == 2 and motion.way(3., 4.) != (0., 0.)


def test_a_seed_at_a_corner_is_passed_between_two_pictures(plan):
    # On the straight line between them she was 1.9 m from it, and the next seed was crossed out for it
    pilot = _pilot(plan, [1.])
    motion = pilot.motion
    motion.push(-1., 180., 6.)
    motion.fix((3., -4.5), 1.)
    motion.push(1. - motion.delay + .25, 0., 6.)
    old, before = motion.place, motion.time
    motion.fix((3.1, -4.5), 1.5)
    way = motion.path(old, before)
    assert way == [(3., -4.5), pytest.approx((3.05, -6.)), (3.1, -4.5)]
    for a, b in zip(way, way[1:]):
        pilot._pass(a, b)
    assert pilot.near[6][0] < .1


def test_two_seeds_before_the_counter_shows_the_first(plan):
    pilot = _pilot(plan, [5.])
    pilot.motion.place = 8., 3.
    pilot.near, pilot.inside = {0: (.7, 4.), 1: (.2, 5.)}, {0: 3.8, 1: 4.9}
    assert pilot._which(5.) == (.7, 0)
    # One she was not that near to may not have counted
    pilot.near[0] = 1.1, 4.
    assert pilot._which(5.) == (.2, 1)


def test_a_corner_she_was_sent_round_is_behind_her(plan):
    points = [(x, z, 0., 0., 0.) for x, z in ((4., 0.), (4., 4.), (0., 4.))]
    assert Pilot._beside((4.1, 2.), points, 1) == pytest.approx(.1)
    assert Pilot._beside((1., 4.3), points, 2) == pytest.approx(.3)
    assert Pilot._beside((4., 6.), points, 1) == pytest.approx(2.)


def test_a_seed_over_no_floor_is_taken_on_the_way_down():
    # 20010: one over the top of a wall that is no floor, too high for the ground and with nothing to stand on
    field = course(wall=lambda x, z: (abs(x + 6) < .3) & (abs(z) < 3))
    columns = field.place(np.indices((field.rows, field.columns)))[0]
    rows = field.place(np.indices((field.rows, field.columns)))[1]
    field.none[(abs(columns + 6) < .3) & (abs(rows) < 3)] = True
    seeds = [(14., 3., 6.6), (-6., 0., 9.5)]
    plan = Planner(field, seeds)
    assert plan.low[1] is None and plan.past[1] is not None
    assert not plan.first((0., 0.)).left
    got, _, chick = play(plan, SPEC, seed=2)
    assert got == 2, chick.left


def test_where_she_missed_a_landing_is_not_tried_twice(plan):
    way = plan.first((0., 0.))
    folds = [s for s, _ in plan.steps(way) if s.how == 'fold']
    at = plan.ways.nodes[plan.field.cell((14., 3.))][0]
    assert plan._fold(plan.cell(at), 13.) is not None
    # Where she came down, and where she was sent
    plan.missed((14., 3.), (16., 3.))
    assert plan._fold(plan.cell(at), 13.) is None and plan._fold(plan.cell(at) + 8, 13.) is None
    assert plan._fold(plan.cell(at) + 4, 13.) is not None
    # In this round only
    again = plan.first((0., 0.))
    assert plan._fold(plan.cell(at), 13.) is not None
    assert [s for s, _ in plan.steps(again) if s.how == 'fold'] == folds


def test_a_landing_beside_an_edge_counts_more(plan):
    middle, edge = (plan.cell(plan.ways.nodes[plan.field.cell(p)][0]) for p in ((15., 3.), (17.9, 3.)))
    assert plan._fold(edge, 13.)[1] - plan._fold(middle, 13.)[1] == pytest.approx(EDGE)


def test_the_way_keeps_off_who_stands_there():
    seeds = [(6., 0., .6)]
    plan = Planner(course(), seeds, things=[(3., 0., 0.)])
    way = plan.first((0., 0.))
    points = [(0., 0.)] + [p[:2] for s, _ in plan.steps(way) for p in s.points]
    near = min(math.dist((a[0] + (b[0] - a[0]) * t / 20, a[1] + (b[1] - a[1]) * t / 20), (3., 0.))
               for a, b in zip(points, points[1:]) for t in range(21))
    assert near > .9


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


@pytest.mark.parametrize('speed, view', ((1., 317.), (.76, 0.)))
def test_a_slide_along_a_wall_does_not_turn_the_view(plan, speed, view):
    # 10106, simulated: sent 43 degrees into a wall she slid along it for two looks, and all later pushes went askew
    pilot = _pilot(plan, [0.])
    pilot.compass.view = pilot.compass.last = 0.
    pilot.sent = [(-1., 0.)]
    way = math.radians(317.)
    for k in range(3):
        now, far = 1. + .5 * k, .5 * k * RUN * speed
        old, before = pilot.motion.place, pilot.motion.time
        pilot.motion.time, pilot.motion.place = now, (far * math.sin(way), far * math.cos(way))
        pilot._went(old if k else None, before)
    assert pilot.compass.view == pytest.approx(view)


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


def test_the_flight_button_lifts_her_where_the_data_has_no_floor():
    plan = Planner(course(wall=lambda x, z: (x < -.1) & (x > -1.) & (abs(z) < 3)), SEEDS)
    feet = Feet(plan.ways, 7.)
    feet.begin((-.5, 0.), .3)
    assert _went(feet, [(-.5, 0.)] * 3)[0] == pytest.approx(.3)
    feet.tap(True)
    assert _went(feet, [(-.5, 0.)] * 9)[0] == pytest.approx(7.3)
    assert plan.start((-.5, 0.), feet.height()[0], flying=True)[0] == 'air'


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
    # She starts on a floor, and there is a way to all seeds in the time of a round
    assert abs(here.floor(spec.pos[:2], .5)) < 1.
    assert not course.first(spec.pos[:2]).left


def test_a_lift_is_given_its_take_off(plan):
    steps = [s for s, _ in plan.steps(plan.first((0., 0.)))]
    run, lift = next((a, b) for a, b in zip(steps, steps[1:]) if b.how == 'lift')
    assert run.how == 'run' and math.dist(run.points[-1][:2], lift.points[0][:2]) < .01
    assert lift.points[0][2] == pytest.approx(run.height)


@pytest.mark.parametrize('metres, taps, blocks', ((1., 2, 0), (.1, 1, 1)))
def test_after_a_lift_under_a_roof_she_goes_to_the_take_off_first(plan, metres, taps, blocks):
    # 20011 12-26, 10106: the last metre is timed by the clock. She took off 1.2 m before the place, came up against the
    # same roof, folded her leaves, and so on for the rest of the round
    clock = [5.]
    pilot = _pilot(plan, clock)
    pilot.motion.place, pilot.motion.time = (0., 0.), 5.
    pilot.height, pilot.sure = 3., 1.
    lift, done = Step('lift', ((1.2, 0., 0., 0., 0.),), 7.), []

    def follow(points):
        x, z = pilot.motion.place
        pilot.motion.place = min(x + metres, points[0][0]), z
        return True

    def look():
        clock[0] += .3

    pilot.follow, pilot.look = follow, look
    pilot.tap = lambda: done.append(('tap', pilot.motion.place))
    pilot._block = lambda towards: done.append(('block', pilot.motion.place))
    pilot._loose = lambda *args, **kwargs: None
    # The first time as ever: beside it nobody knows of the roof
    assert not pilot.do(lift) and done == [('tap', (0., 0.))]
    assert not pilot.do(lift)
    assert [what for what, _ in done].count('tap') == taps and [what for what, _ in done].count('block') == blocks
    assert math.dist(done[-1][1], (1.2, 0.)) < AT or blocks


def test_a_height_that_does_not_fit_again_and_again_is_looked_for_anew(plan):
    clock, done = [5.], []
    pilot = _pilot(plan, clock)
    pilot.feet.search = lambda place: done.append(place)
    pilot._loose = lambda angle, **kwargs: done.append(angle)
    # Three times at one place, and not on the way past it
    for x in (0., 1., 3., .5, 0., .5):
        pilot.motion.place = (x, 0.)
        clock[0] += 2.
        assert not done
        pilot._doubt(90.)
    assert done == [(.5, 0.), 90.]
    # A minute later it is a new matter
    clock[0] += 61.
    pilot._doubt(90.)
    assert len(done) == 2


def test_a_course_without_its_floors_is_not_played(monkeypatch, tmp_path):
    monkeypatch.setattr(chick_field, 'FOLDER', tmp_path)
    chick_field.field.cache_clear()
    chick.planner.cache_clear()
    said = []
    monkeypatch.setattr(chick.logger, 'warning', said.append)
    ui = SimpleNamespace()
    assert chick.chick_seeds(ui, COURSES[10104]) == chick.SKIP
    assert 'not in the data' in said[0]
