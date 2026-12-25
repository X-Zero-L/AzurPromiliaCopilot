"""T19 from the launch to the release: the view, the push of the stick, the charge and the line on the ground."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest
from alasio.base.timer import Timer

from tasks.explore.minigames import bowling, bowling_plan as plan, look_time
from tasks.explore.minigames.data import minigame_spec
from tasks.map.control.waypoint import GotoController
from tasks.map.resource.resource import angle_diff


def _gauge(fill_from=None, shift=0):
    image = np.full((720, 1280, 3), 40, np.uint8)
    for y in range(plan.GAUGE_TOP, plan.GAUGE_BOTTOM + 1):
        # The arc edges between the measured rows
        left = int(np.interp(y, [e[0] for e in plan.GAUGE_EDGES], [e[1] for e in plan.GAUGE_EDGES])) + shift
        right = int(np.interp(y, [e[0] for e in plan.GAUGE_EDGES], [e[2] for e in plan.GAUGE_EDGES])) + shift
        filled = fill_from is not None and y >= fill_from
        image[y, left:right + 1] = (238, 145, 80) if filled else (249, 190, 152)
    return image


def test_gauge_reads_the_filled_part_of_the_arc():
    assert plan.gauge_fill(np.full((720, 1280, 3), 40, np.uint8)) is None
    assert plan.gauge_fill(_gauge()) == 0.
    assert plan.gauge_fill(_gauge(585)) == pytest.approx(
        (plan.GAUGE_BOTTOM - 585) / (plan.GAUGE_BOTTOM - plan.GAUGE_TOP))
    # Orange scenery at another place: wheat and pink flowers read 0.5-1.0 before the edges were required
    assert plan.gauge_fill(_gauge(585, shift=12)) is None


class Screen:
    image = None

    def stuck_record_clear(self):
        pass


class Gauge:
    """The charge gauge as filmed on 20202 (12-24 01:16): seconds since it began to fill -> part filled"""
    TIMES = (0., .35, .91, 1.55, 2.2)
    PARTS = (0., .158, .368, .719, 1.)

    def __init__(self, clock, monkeypatch, look, *, delay=.4, turn=None, dark=0):
        self.clock, self.look, self.delay, self.turn, self.dark = clock, look, delay, turn, dark
        self.down = self.up = self.at = None
        self.looks = 0
        gauge = self

        class Builder:
            def __init__(self, device, contact):
                self.calls = []

            def down(self, *point):
                self.calls.append(('down', 0))
                return self

            def wait(self, ms):
                self.calls.append(('wait', ms))
                return self

            def move(self, *point):
                gauge.at = point
                return self

            def up(self):
                self.calls.append(('up', 0))
                return self

            def commit(self):
                return self

            def send(self):
                for name, ms in self.calls:
                    clock.tick(ms / 1000)
                    if name != 'wait':
                        setattr(gauge, name, clock.now)

        monkeypatch.setattr(plan, 'TouchBuilder', Builder)
        monkeypatch.setattr(plan, 'gauge_fill', lambda image: image)
        self.ui = SimpleNamespace(loop=self.loop, device=Screen())

    def fill(self, now):
        since = now - self.down - self.delay
        if self.turn is not None and since > self.turn:
            since = max(0., 2 * self.turn - since)
        return float(np.interp(since, self.TIMES, self.PARTS))

    def loop(self, skip_first=False, timeout=6.):
        while self.clock.now - self.down < timeout:
            self.looks += 1
            self.ui.device.image = None if self.looks <= self.dark else self.fill(self.clock.now)
            # The picture is as old as the look when it is judged
            self.clock.tick(self.look)
            yield


@pytest.mark.parametrize('look', [.05, .1, .2, .3, .45, .65, .8])
@pytest.mark.parametrize('delay', [.3, .4, .5, .6])
def test_the_roll_is_released_at_the_same_charge_at_every_look_time(clock, monkeypatch, look, delay):
    # A third is enough to get out, from 0.72 on the reading the roll left the challenge
    gauge = Gauge(clock, monkeypatch, look, delay=delay)
    plan.charged_roll(gauge.ui)
    assert .45 <= gauge.fill(gauge.up) - plan.GAUGE_RATE * look <= .68


@pytest.mark.parametrize('look', [.1, .3, .65, .8])
def test_with_the_time_of_the_picture_the_charge_itself_is_the_same(clock, monkeypatch, look):
    gauge = Gauge(clock, monkeypatch, look)
    monkeypatch.setattr(look_time.time, 'time', lambda: clock.now)
    type(gauge.ui.device).frame_time = property(lambda device: clock.now - look)
    try:
        plan.charged_roll(gauge.ui)
    finally:
        del type(gauge.ui.device).frame_time
    # 0.58 on a picture 0.2 s old
    assert gauge.fill(gauge.up) == pytest.approx(.67, abs=.08)


@pytest.mark.parametrize('look', [.2, .3, .65])
def test_a_weak_roll(clock, monkeypatch, look):
    gauge = Gauge(clock, monkeypatch, look)
    assert plan.charged_roll(gauge.ui, charge=plan.SAFE_CHARGE) is True
    assert .05 <= gauge.fill(gauge.up) - plan.GAUGE_RATE * look <= .35


@pytest.mark.parametrize('line, rolled', [(-27., True), (13., False), (None, True), (None, False)])
def test_the_roll_is_cancelled_where_the_line_on_the_ground_is_not_good_enough(clock, monkeypatch, line, rolled):
    gauge = Gauge(clock, monkeypatch, .3)
    looks, asked = [], []
    monkeypatch.setattr('tasks.explore.minigames.bowling_view.aim_line',
                        lambda before, image: looks.append((before, image)) or line)
    assert plan.charged_roll(gauge.ui, fits=lambda line: asked.append(line) or rolled) is rolled
    # Compared with the picture before the button was touched
    assert looks[0][0] is None and looks[0][1] > 0.
    if rolled:
        assert gauge.at is None and .45 <= gauge.fill(gauge.up) - plan.GAUGE_RATE * .3 <= .68
    else:
        # Lifted on the cross, at once, or at the release where no line was seen
        assert gauge.at == plan.CANCEL and gauge.up - gauge.down < (2.5 if line is None else 1.6)
    # Read once is enough, and asked once
    assert (len(looks) == 1 or line is None) and asked == [line]


def test_the_push_points_the_stick_at_the_lane():
    for lane, yaw in ((57.5, 28.), (12.5, 28.3), (270., 336.5), (359., 2.), (205., 28.)):
        ui = MagicMock()
        plan.turn_to(ui, lane, yaw, .4)
        assert ui.joystick.camera == yaw
        (bearing,), options = ui.joystick.steer.call_args
        x, y = plan.angle_to_point(bearing - yaw, options['radius'])
        dx, dy = x - plan.JOYSTICK_CENTER[0], plan.JOYSTICK_CENTER[1] - y
        assert abs(angle_diff(np.degrees(np.arctan2(dx, dy)), lane - yaw)) < .5
        # Never as far as a ride that goes on by itself
        assert 30. < np.hypot(dx, dy) <= plan.RADIUS_WALK + 1
        ui.joystick.release.assert_called_once_with(after=.4)


def test_the_age_of_the_picture_counts_where_it_is_known(clock, monkeypatch):
    monkeypatch.setattr(look_time.time, 'time', lambda: 100.)
    old, new = SimpleNamespace(frame_time=99.4), SimpleNamespace(frame_time=99.9)
    assert plan._release_in(new, .3, .45) - plan._release_in(old, .3, .45) == pytest.approx(.5)
    assert plan._release_in(SimpleNamespace(frame_time=99.8), .3, .45) == pytest.approx(
        plan._release_in(SimpleNamespace(), .3, .45))


def test_a_gauge_that_turns_back_down_is_released_at_once(clock, monkeypatch):
    gauge = Gauge(clock, monkeypatch, .15, turn=1.)
    plan.charged_roll(gauge.ui)
    assert gauge.up - gauge.down < 2.2


def test_without_a_gauge_the_finger_goes_to_the_cross(clock, monkeypatch):
    gauge = Gauge(clock, monkeypatch, .3, dark=99)
    assert plan.charged_roll(gauge.ui, fits=lambda line: True) is False
    assert gauge.at == plan.CANCEL and gauge.up - gauge.down < 2.5


@pytest.mark.parametrize('knocked, gold', [(2, False), (5, False), (6, True)])
def test_a_lower_tier_opens_its_chests_without_claiming_gold(monkeypatch, knocked, gold):
    from tasks.explore.minigames import rewards

    spec = minigame_spec(12036)
    ui = MagicMock()
    ui._mg_is_challenge_hud.return_value = False
    ui.is_in_main.return_value = True
    ui.appear.return_value = False
    ui.loop = lambda **kw: iter([None])
    calls = []
    monkeypatch.setattr(rewards, 'collect_result', lambda ui, spec, gold: calls.append(gold) or 'result')
    ended = SimpleNamespace(reached=lambda: True)
    assert bowling.finish_bowling(ui, spec, 10, knocked, ended) == 'result'
    assert calls == [gold]


@pytest.mark.parametrize('knocked, after, won', [
    # 20202 12-21 21:14: the third roll left the area with 8 of 10 down, the world came 5.7 s after its release
    (8, 5.7, False), (8, 12.3, True),
    # The first or the second roll left it
    (8, None, False),
    # All down ends the round with any roll
    (10, None, True), (10, 5., True),
])
def test_a_roll_out_of_the_area_loses_the_round(clock, monkeypatch, knocked, after, won):
    from tasks.explore.minigames import rewards

    spec = minigame_spec(20202)
    ui = MagicMock()
    ui._mg_stars = None
    ui.appear.return_value = False
    third = None if after is None else Timer(bowling.ROUND_ENDS).start()
    start = clock.now
    ui.is_in_main.side_effect = lambda: clock.now - start >= (after or 0.)
    ui._mg_is_challenge_hud.side_effect = lambda: not ui.is_in_main()
    monkeypatch.setattr(bowling.OCR_BARRELS, 'ocr_single_line', lambda _: (knocked, 10 - knocked, 10))
    monkeypatch.setattr(bowling, '_gold_marker', lambda *args: False)
    monkeypatch.setattr(rewards, 'collect_result', lambda ui, spec, gold: 'result')

    def loop(**kwargs):
        while clock.now - start < 14.:
            clock.tick(.3)
            yield

    ui.loop = loop
    assert bowling.finish_bowling(ui, spec, 10, knocked, third) == ('result' if won else 'failed')
    # The record books what stands here as won (_mg_count_stars)
    assert ui._mg_stars == (3 if won else None)


def test_view_yaw_uses_the_cone_offset_and_rejects_a_weak_fix():
    fix = SimpleNamespace(position=(1., 2.), camera=10., local=True, similarity=.9, inlier=.6)
    assert plan.view_yaw(fix) == pytest.approx((10. + GotoController.CONE_OFFSET) % 360.)
    assert plan.cone_target(plan.view_yaw(fix)) == pytest.approx(10.)
    assert plan.view_yaw(SimpleNamespace(**{**vars(fix), 'similarity': .5})) is None
    assert plan.view_yaw(SimpleNamespace(**{**vars(fix), 'local': False})) is None
    assert plan.view_yaw(SimpleNamespace(**{**vars(fix), 'camera': None})) is None
    assert plan.view_yaw(None) is None


def test_the_view_that_was_asked_for_counts_when_the_minimap_cannot_tell_it():
    ui = SimpleNamespace()
    plan.remember_yaw(ui, None, 57.)
    assert ui._bowling_yaw == 57.
    plan.remember_yaw(ui, SimpleNamespace(camera=30., similarity=.9, inlier=.8, position=(1., 2.), local=True), 57.)
    assert ui._bowling_yaw == pytest.approx(30. + plan.GotoController.CONE_OFFSET)


def _frame(value):
    return np.full((720, 1280, 3), value, np.uint8)


def _rear(monkeypatch, frames, states):
    ui = MagicMock()
    ui.is_in_main.return_value = False
    ui.appear.side_effect = lambda button, **kw: button == plan.MG_BOWLING_ROLL
    ui._mg_is_challenge_hud.return_value = True
    stream = iter(zip(frames, states))

    def loop(**kw):
        for frame, state in stream:
            ui.device.image = frame
            ui.state = state
            yield

    ui.loop = loop
    monkeypatch.setattr(bowling, '_rear_view', lambda image: True)
    monkeypatch.setattr(bowling, 'read_rolls', lambda image, total: ui.state)
    return ui


def _read(monkeypatch, views):
    """The barrels on screen show these directions one after the other, None where they are not clear."""
    views = iter(views)
    monkeypatch.setattr('tasks.explore.minigames.bowling_view.barrel_yaw', lambda image, spec, expected: next(views))


def test_the_view_is_the_kept_one_where_no_board_is_given(monkeypatch):
    ui = _rear(monkeypatch, [_frame(50)] * 2, [(0, 3)] * 2)
    knocked, left, yaw, scene = plan.rear_view(ui, 30., 6, 3, 0)
    assert (knocked, left, yaw) == (0, 3, 30.) and scene is not None
    ui.joystick.camera_turn.assert_not_called()


def test_the_view_comes_from_the_barrels(monkeypatch):
    # 20202 12-24 14:25: the minimap said 339.2°, the view showed 336.6°
    for seen, yaw in ((336.6, 336.6), (None, 339.2)):
        ui = _rear(monkeypatch, [_frame(50)] * 2, [(0, 3)] * 2)
        _read(monkeypatch, [seen])
        assert plan.rear_view(ui, 339.2, 10, 3, 0, spec='board')[:3] == (0, 3, yaw)


def test_later_rolls_wait_for_the_view_of_the_last_roll(monkeypatch):
    # 20095 22:36: still frames of the armadillo stopped on the plaza (28 apart from the roll view) came
    # before the view returned to the yaw of the roll. Only that view counts.
    reference = plan._scene(_frame(80))
    ui = _rear(monkeypatch, [_frame(140)] * 3 + [_frame(84)] * 2 + [_frame(30)] * 2, [(3, 2)] * 7)
    assert plan.rear_view(ui, 30., 6, 2, 3, reference)[:3] == (3, 2, 30.)
    assert ui.device.image[0, 0, 0] == 84


def test_a_moving_view_or_another_turn_is_not_taken(monkeypatch):
    ui = _rear(monkeypatch, [_frame(v) for v in (10, 40, 70, 100, 130)], [(0, 3)] * 5)
    assert plan.rear_view(ui, 10., 6, 3, 0) is None
    # The last roll is still counted
    ui = _rear(monkeypatch, [_frame(50)] * 4, [(0, 3)] * 4)
    assert plan.rear_view(ui, 10., 6, 2, 0) is None
    # Until the game has had the time to take it: then the roll is still there
    ui = _rear(monkeypatch, [_frame(50)] * 4, [(0, 3)] * 4)
    looks = iter((False, False, True, True))
    released = SimpleNamespace(reached=lambda: next(looks))
    assert plan.rear_view(ui, 10., 6, 2, 0, released=released)[:2] == (0, 3)
    # And a roll that went although it was cancelled is not waited for
    ui = _rear(monkeypatch, [_frame(50)] * 4, [(0, 2)] * 4)
    assert plan.rear_view(ui, 10., 6, 3, 0)[:3] == (0, 2, 10.)


def test_another_place_is_never_taken_for_the_view_of_the_last_roll(monkeypatch):
    # The armadillo at rest on the plaza, 28 apart: the kept yaw is not the one of this view
    monkeypatch.setattr(plan, 'BACK_AFTER', 0.)
    reference = plan._scene(_frame(80))
    ui = _rear(monkeypatch, [_frame(108)] * 6, [(3, 2)] * 6)
    _read(monkeypatch, [None] * 6)
    assert plan.rear_view(ui, 336.5, 10, 2, 3, reference, 'board') is None


def test_the_wait_starts_again_when_the_view_moves(monkeypatch):
    clock = [0.]
    monkeypatch.setattr('alasio.base.timer.time.perf_counter', lambda: 100. + clock[0])
    reference = plan._scene(_frame(80))
    # Still for 6 s, a move, still for 6 s: no 8 s of one view
    ui = _rear(monkeypatch, [_frame(v) for v in (100, 100, 100, 60, 100, 100, 100)], [(3, 2)] * 7)
    frames = ui.loop

    def loop(**kw):
        for _ in frames(**kw):
            clock[0] += 3.
            yield _

    ui.loop = loop
    _read(monkeypatch, [None] * 7)
    assert plan.rear_view(ui, 336.5, 10, 2, 3, reference, 'board') is None


def test_a_view_that_came_back_a_little_beside_is_not_waited_for_until_the_end(monkeypatch):
    # 14:25:12: 16.9 from the view of the last roll by _difference, .8° beside it. The barrels tell it at once
    reference = plan._scene(_frame(80))
    ui = _rear(monkeypatch, [_frame(100)] * 2, [(3, 2)] * 2)
    _read(monkeypatch, [335.8])
    assert plan.rear_view(ui, 336.5, 10, 2, 3, reference, 'board')[:3] == (3, 2, 335.8)
    # Without them after a while, from a view that stands still
    monkeypatch.setattr(plan, 'BACK_AFTER', 0.)
    ui = _rear(monkeypatch, [_frame(100)] * 3, [(3, 2)] * 3)
    _read(monkeypatch, [None] * 3)
    assert plan.rear_view(ui, 336.5, 10, 2, 3, reference, 'board')[:3] == (3, 2, 336.5)


class Round:
    """The steps of a round one by one: the view before each roll, and which way the line on the ground goes"""

    def __init__(self, monkeypatch, views, lines, places=(), pushes=(), stays=1.):
        self.calls = []
        views, self.lines, places, pushes = iter(views), iter(lines), iter(places), iter(pushes)
        self.ui = MagicMock()
        self.ui._bowling_yaw = 28.
        self.ui.is_in_main.return_value = False
        self.ui.appear.return_value = True
        self.ui._mg_is_challenge_hud.return_value = True
        self.ui.loop.side_effect = lambda **kw: iter(range(6))
        self.pushed = False

        def rear_view(ui, yaw, total, left, knocked, reference, spec, released):
            assert (released is None) == (left == 3)
            self.calls.append(('view', yaw, left, knocked, reference))
            self.pushed = False
            return next(views)

        def barrel_place(image, spec, yaw, expected, missing=0):
            self.calls.append(('place', yaw, expected, missing))
            place = next(places, None) if self.pushed else (0., 0.)
            return None if place is None else (place, np.full(10, .7))

        def turn_to(ui, lane, yaw, seconds):
            self.pushed = True
            self.calls.append(('turn', lane, yaw, seconds))

        def charged_roll(ui, charge=None, fits=None):
            line = next(self.lines)
            went = fits is None or fits(line)
            self.calls.append(('roll', charge, went))
            return went

        self.rolls = MagicMock()
        self.rolls.push.side_effect = lambda place, look=False: (
            self.calls.append(('lane', place)) or ((57., True) if look else next(pushes, (57., True))))
        # Metres ahead and nothing to the side
        self.rolls.pushed.side_effect = lambda place, way, goes=2.: (place[0] + goes, place[1])
        # What a roll is worth: all along 57, nothing from 10 degrees beside it
        self.rolls.share.side_effect = lambda place, way: (max(0., 1. - abs(way - 57.) / 10.), stays)
        self.rolls.start.side_effect = lambda knocked, looks, went: self.calls.append(('start', knocked, went))
        self.rolls.rolled.side_effect = lambda place, way=None: self.calls.append(('rolled', place, way))
        monkeypatch.setattr(plan, 'rear_view', rear_view)
        monkeypatch.setattr(plan, 'charged_roll', charged_roll)
        monkeypatch.setattr(plan, 'turn_to', turn_to)
        monkeypatch.setattr('tasks.explore.minigames.bowling_view.barrel_place', barrel_place)
        monkeypatch.setattr(bowling, 'finish_bowling',
                            lambda ui, spec, total, knocked, third=None: (
                                'finish', knocked, None if third is None else third.started()))

    def play(self):
        return bowling._planned_turns(self.ui, minigame_spec(12036), 10, self.rolls)

    def of(self, name):
        return [c[1:] for c in self.calls if c[0] == name]


def test_every_roll_starts_where_the_push_brought_her(monkeypatch):
    game = Round(monkeypatch, [(0, 3, 27., 'a'), (5, 2, 27.5, 'b'), (8, 1, 27.2, 'c')], [30., 29.5, None],
                 [(1.6, 1.2), None])
    # A weak roll cannot leave the area: the end of the round has no time to keep
    assert game.play() == ('finish', 8, False)
    assert game.of('view') == [(28., 3, 0, None), (27., 2, 0, 'a'), (27.5, 1, 5, 'b')]
    assert game.of('start') == [(0, True), (5, True), (8, True)]
    assert game.of('turn') == [(57., 27., plan.PUSH), (57., 27.5, plan.PUSH)]
    # Not seen by the barrels: where a push ends. The line tells the way of the roll
    assert game.of('rolled') == [((1.6, 1.2), 57.), ((2., 0.), 57.)]
    # With the 6 of three stars down the last one is weak
    assert game.of('roll') == [(None, True), (None, True), (plan.SAFE_CHARGE, True)]


def test_she_is_pushed_again_and_planned_from_the_new_place(monkeypatch):
    places = [(1., 1.), (2., 2.), (3., 3.), (.5, .5), (.6, .6)]
    game = Round(monkeypatch, [(0, 3, 27., 'a'), (3, 2, 27., 'b'), (4, 1, 27., 'c')],
                 [36., 33., 30.6, 30., 30.], places)
    assert game.play() == ('finish', 4, True)
    # 6 and 3 degrees beside it are not enough, .6 are
    assert [went for _, went in game.of('roll')] == [False, False, True, True, True]
    assert game.of('lane')[:4] == [((0., 0.),), ((1., 1.),), ((2., 2.),), ((0., 0.),)]
    assert game.of('rolled')[0] == ((3., 3.), pytest.approx(57.6))


def test_the_last_push_rolls_whatever_it_is_worth(monkeypatch):
    game = Round(monkeypatch, [(0, 3, 27., 'a'), (0, 2, 27., 'b'), None], [40.] * 7 + [30.] * 2)
    game.play()
    assert [went for _, went in game.of('roll')][:8] == [False] * 6 + [True, True]


def test_no_roll_out_of_the_area(monkeypatch):
    # It would lose the round with all that is down. A weak one keeps it, and the next one starts from the launch
    views = [(3, 3, 27., 'a'), (3, 2, 27., 'b'), (3, 1, 27., 'c')]
    game = Round(monkeypatch, views, [30.] * 30, stays=.6)
    # It cannot leave the area, so the end of the round has no time to keep: what is down counts
    assert game.play() == ('finish', 3, False)
    assert game.of('roll') == ([(None, False)] * 7 + [(plan.SAFE_CHARGE, True)]) * 3
    # At the last push a little risk is taken
    game = Round(monkeypatch, [(3, 3, 27., 'a'), None, None], [30.] * 20, stays=.85)
    game.play()
    assert [went for _, went in game.of('roll')][:7] == [False] * 6 + [True]


def test_a_game_that_takes_no_weak_roll_gets_the_best_one(monkeypatch):
    # Else the same weak roll comes again until the tries are used up, and the round never ends
    views = [(3, 3, 27., 'a'), (3, 3, 27., 'a'), (4, 2, 27., 'b'), (4, 1, 27., 'c')]
    game = Round(monkeypatch, views, [30.] * 40, stays=.6)
    assert game.play() == ('finish', 4, True)
    assert [charge for charge, went in game.of('roll') if went] == [plan.SAFE_CHARGE, None, None, None]
    assert len(game.of('rolled')) == 3


@pytest.mark.parametrize('line', (None, -93.))
def test_without_a_line_of_hers_the_second_push_the_same_way_is_right(monkeypatch, line):
    # 12036 14:50:52: 294° read for 52°, that was the way back from the fence
    game = Round(monkeypatch, [(0, 3, 27., 'a'), None, None], [line] * 4)
    game.play()
    assert [went for _, went in game.of('roll')][:2] == [False, True]
    assert game.of('rolled')[0] == ((4., 0.), 57.)


def test_later_rolls_show_no_line(monkeypatch):
    # 20202 12-24: at the second roll there was none
    game = Round(monkeypatch, [(0, 3, 27., 'a'), (2, 2, 27., 'b'), (3, 1, 27., 'c')], [30., None, None])
    game.play()
    assert [went for _, went in game.of('roll')] == [True, True, True]


def test_a_push_to_a_better_place_is_no_roll(monkeypatch):
    game = Round(monkeypatch, [(0, 3, 27., 'a'), None, None], [30.] * 3, [(-3., 1.), (-2., 1.1)],
                 pushes=[(285., False), (57., True)])
    game.play()
    assert game.of('lane')[:2] == [((0., 0.),), ((-3., 1.),)]
    assert [lane for lane, _, _ in game.of('turn')] == [285., 57.]
    assert game.of('rolled')[0] == ((-2., 1.1), 57.)
    names = [c[0] for c in game.calls]
    assert names[:names.index('roll')].count('turn') == 2


def test_the_ways_to_a_better_place_take_no_try_away_and_end(monkeypatch):
    # Six lines that are not worth it, each after a push to another place, and the seventh roll goes
    walks = [(285., False), (57., True)] * 7
    game = Round(monkeypatch, [(0, 3, 27., 'a'), None, None], [40.] * 7 + [30.] * 2, pushes=walks)
    game.play()
    assert [went for _, went in game.of('roll')][:7] == [False] * 6 + [True]
    # Not for ever: then along the best lane from where she is
    game = Round(monkeypatch, [(0, 3, 27., 'a'), None, None], [30.] * 3, pushes=[(285., False)] * 50)
    game.play()
    assert [lane for lane, _, _ in game.of('turn')][:plan.WALKS + 1] == [285.] * plan.WALKS + [57.]


def test_she_is_looked_for_on_the_way_when_she_did_not_get_to_the_end(monkeypatch):
    game = Round(monkeypatch, [(0, 3, 27., 'a'), None, None], [30.] * 3, [None, (.7, .2)])
    game.play()
    looked = [expected for _, expected, _ in game.of('place')]
    assert looked[1] == (2., 0.) and 1. < looked[2][0] < 2.
    assert game.of('rolled')[0] == ((.7, .2), 57.)


def test_she_stays_where_she_was_when_the_game_did_not_take_the_roll(monkeypatch):
    game = Round(monkeypatch, [(0, 3, 27., 'a'), (0, 3, 27., 'b'), (2, 2, 27., 'c'), None], [30.] * 4, [(3., 1.)] * 4)
    game.play()
    # Looked for there, and planned from there; on the launch again after a roll
    looked = [expected for _, expected, missing in game.of('place')]
    assert looked[0] == (0., 0.) and looked[2] == (3., 1.) and looked[4] == (0., 0.)
    # Nobody saw which way the last one went
    assert game.of('rolled')[-1][1] is None


def test_no_charge_when_the_push_ended_the_round(monkeypatch):
    game = Round(monkeypatch, [(0, 3, 27., 'a')], [30.])
    game.ui._mg_is_challenge_hud.return_value = False
    game.ui.is_in_main.side_effect = [True, True]
    assert game.play() == ('finish', 0, None)
    assert not game.of('roll')


def test_one_look_without_the_button_ends_nothing(monkeypatch):
    game = Round(monkeypatch, [(0, 3, 27., 'a'), (2, 2, 27., 'b'), (3, 1, 27., 'c')], [30.] * 3)
    shown = iter([False, False, True] + [True] * 9)
    game.ui._mg_is_challenge_hud.side_effect = lambda: next(shown)
    assert game.play() == ('finish', 3, True)
    assert len(game.of('roll')) == 3


def test_a_charge_without_a_gauge_is_no_roll(monkeypatch):
    game = Round(monkeypatch, [(0, 3, 27., 'a'), (0, 3, 27., None), (2, 2, 27., 'b'), (3, 1, 27., 'c')], [30.] * 12,
                 [(1., 1.)] * 12)
    # Nothing is seen of the gauge
    charged, first = plan.charged_roll, iter([False] * 8)
    monkeypatch.setattr(plan, 'charged_roll', lambda ui, **kw: charged(ui, **kw) and next(first, True))
    assert game.play() == ('finish', 3, True)
    # The next view is one of the same roll, from where she stands
    assert [left for _, left, _, _ in game.of('view')] == [3, 3, 2, 1]
    assert game.of('view')[1][3] is None and game.of('place')[8][1] == (1., 1.)


def test_all_down_ends_the_round(monkeypatch):
    game = Round(monkeypatch, [(0, 3, 27., 'a'), (10, 2, 27., None)], [30.])
    assert game.play() == ('finish', 10, None)


def test_a_roll_that_went_by_itself_is_not_taken_again(monkeypatch):
    game = Round(monkeypatch, [(0, 3, 27., 'a'), (0, 1, 27., 'b')], [30.] * 2)
    assert game.play() == ('finish', 0, True)
    assert len(game.of('roll')) == 2


def test_a_roll_the_game_did_not_take_is_taken_again(monkeypatch):
    # The counter still has it after a while. A weak one is not tried a second time
    game = Round(monkeypatch, [(0, 3, 27., 'a'), (7, 2, 27., 'b'), (7, 2, 27., 'c'), (8, 1, 27., 'd')], [30.] * 4)
    assert game.play() == ('finish', 8, True)
    assert game.of('start') == [(0, True), (7, True), (7, False), (8, True)]
    assert [charge for charge, _ in game.of('roll')] == [None, plan.SAFE_CHARGE, None, None]
    # But not for ever
    game = Round(monkeypatch, [(0, 3, 27., 'a')] * 9, [30.] * 9)
    assert game.play() == ('finish', 0, None)
    assert len(game.of('roll')) == 5


def test_without_a_view_three_stars_are_kept_by_a_weak_roll(monkeypatch):
    game = Round(monkeypatch, [(0, 3, 27., 'a'), (7, 2, 27., 'b'), None], [30.] * 3)
    assert game.play() == ('finish', 7, False)
    assert [charge for charge, _ in game.of('roll')] == [None, plan.SAFE_CHARGE, plan.SAFE_CHARGE]


def test_no_push_and_no_charge_once_the_launch_is_gone(monkeypatch):
    # The cross did not cancel the roll: no launch on any look after it
    game = Round(monkeypatch, [(0, 3, 27., 'a'), (4, 2, 27., 'b'), (5, 1, 27., 'c')], [50., 30., 30.])
    shown = iter([True] + [False] * 6 + [True] * 5)
    game.ui._mg_is_challenge_hud.side_effect = lambda: next(shown)
    assert game.play() == ('finish', 5, True)
    assert len(game.of('roll')) == 3 and game.of('rolled')[0][1] == 77.


def test_the_round_is_finished_when_a_view_never_settles(monkeypatch):
    # 12036 10:28: the only round that played all three rolls moved the panel 62 -> 63/67 at 0/10
    game = Round(monkeypatch, [(0, 3, 27., 'a'), None, (0, 1, 27., 'c')], [30.] * 3)
    assert game.play() == ('finish', 0, True)
    assert len(game.of('roll')) == 3 and len(game.of('turn')) == 2
    # But not where the round is gone
    game = Round(monkeypatch, [(0, 3, 27., 'a'), None], [30.])
    game.ui.is_in_main.return_value = True
    assert game.play() == ('finish', 0, None)
    game = Round(monkeypatch, [None], [])
    game.ui.appear.return_value = False
    assert game.play() == bowling.FAILED
