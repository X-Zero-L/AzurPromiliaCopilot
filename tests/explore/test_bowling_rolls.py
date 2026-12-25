"""T19: where a roll goes. It follows the way the armadillo looks, off the fences and in or out of the area."""
import math
import random
from dataclasses import replace
from unittest.mock import MagicMock

import numpy as np
import pytest

from tasks.explore.minigames import bowling, bowling_rolls as rolls
from tasks.explore.minigames.bowling_rails import AIRWALL
from tasks.explore.minigames.data import minigame_spec

BOARDS = 12035, 12036, 20009, 20095, 20202, 20203


def _board(pid):
    spec = minigame_spec(pid)
    origin = spec.object_world_pos(spec.objects_by_tag('start')[0])[:2]
    return spec, origin, [spec.object_world_pos(o)[:2] for o in bowling._barrels(spec)]


def _roll(pid, bearings, travel=60.):
    """Barrels down and metres to the edge of the area for each bearing"""
    spec, origin, barrels = _board(pid)
    down, out = rolls.roll(origin, bearings, barrels, rolls.spec_rails(spec), area=(spec.pos[:2], spec.range),
                           travel=travel)
    return np.isfinite(down).sum(1), out


def _hits(barrels, rails, bearing=0., **kwargs):
    down, _ = rolls.roll((0., 0.), [bearing], barrels, rails, travel=24., **kwargs)
    return np.flatnonzero(np.isfinite(down[0])).tolist()


def test_a_rail_across_the_lane_bounces_the_roll_back():
    barrels = [(0., 10.), (0., 12.)]
    assert _hits(barrels, []) == [0, 1]
    # A fence across the lane at 11 m: the first barrel falls, the roll comes back
    assert _hits(barrels, [((0., 11.), 90., 2., .15)]) == [0]
    assert _hits(barrels, [((0., 8.), 90., 2., .15)]) == []
    # A fence along the lane beside it does not stop it
    assert _hits(barrels, [((1.3, 8.), 0., 2., .15)]) == [0, 1]


def test_a_rail_at_45_degrees_banks_the_roll_sideways():
    # Rolling north into a fence running north-east turns the roll east: (3, 4.3) is reached, (0, 8) is not
    assert _hits([(3., 4.3), (0., 8.)], [((0., 5.), 45., 2., .15)]) == [0]


def test_the_area_ends_the_roll_where_it_is_left():
    _, out = rolls.roll((0., 0.), [0., 90.], [], [((0., 11.), 90., 2., .15)], area=((3., 0.), 20.), travel=60.)
    # North to the fence and back over the launch, east straight on
    assert out == pytest.approx([2 * 10.35 + math.sqrt(400 - 9), 23.], abs=.01)
    _, out = rolls.roll((0., 0.), [0., 90.], [], [], area=((3., 0.), 20.), travel=15.)
    assert np.isinf(out).all()


def test_rails_come_from_the_playable_asset():
    # Fence 21 of 20095 at yaw 38.68 runs at 128.68°, 8.3 m out across the axis: the front rail the wave cl
    # rolls ran into (measured on the replay as 126.5° at 9.1 m before the asset was decoded)
    spec = minigame_spec(20095)
    rails = rolls.spec_rails(spec)
    assert len(rails) == len(spec.objects_by_tag('Rebound0')) == 11
    front = [r for r in rails if abs(r[0][0] - (spec.pos[0] - 3.915)) < .01][0]
    assert front[1] == pytest.approx(128.68) and front[2] == 2. and front[3] == .15
    assert rolls.spec_rails(replace(spec, id=1)) == []


# Every lost round of 12-15 to 12-25 with the direction walked before 奇波变身 in the log: none hit a barrel, whatever
# lane the camera was turned to
@pytest.mark.parametrize('pid,walked', (
    (12035, 131), (12035, 132), (12036, 309), (12036, 358), (12036, 81), (20009, 67), (20009, 255), (20095, 208),
    (20095, 213), (20202, 303), (20202, 305), (20203, 181)))
def test_the_lost_rounds_missed_because_she_looked_another_way(pid, walked):
    hits, _ = _roll(pid, [walked - 1., walked, walked + 1.])
    assert hits.tolist() == [0, 0, 0]


def test_12036_leaves_the_area_where_it_did():
    # 12-25 05:49: the camera at 68.5° by the barrels, the character at 81°, found 33 m out at 82°, no fence on the way
    _, out = _roll(12036, [81.])
    assert out[0] == pytest.approx(32., abs=1.5)


def test_20202_comes_back_over_the_launch():
    # 12-24 14:24 and 01:15, walked at 304° and 298°: found at 35 and 37 m from the middle, behind the launch
    spec, origin, _ = _board(20202)
    for walked, seen in ((305., (63.1, 503.7)), (303., (30.1, 477.3))):
        _, out = _roll(20202, [walked], travel=70.)
        assert 50. < out[0] < 65.
        assert math.dist(seen, origin) > 45.


def test_the_only_hits_of_all_rounds_are_there_too():
    # 20202 12-21 21:13: 8 of 10 with the first roll, walked at 286 to 290°, the camera at 339.5°
    hits, out = _roll(20202, [286., 287., 288., 289., 290.])
    assert hits.max() >= 8 and hits.min() >= 6 and np.isinf(out).all()


def _path(origin, bearing, ends, travel, rng, scatter):
    """One roll as a list of corners, with the reflections of another program than bowling_rolls"""
    p, a = origin, math.radians(bearing)
    points = [p]
    while travel > 1e-6 and len(points) < 14:
        step = .05
        u = math.sin(a), math.cos(a)
        moved = 0.
        wall = None
        while moved < travel:
            q = p[0] + u[0] * step, p[1] + u[1] * step
            for (x1, z1), (x2, z2), r in ends:
                ex, ez = x2 - x1, z2 - z1
                t = max(0., min(1., ((q[0] - x1) * ex + (q[1] - z1) * ez) / (ex * ex + ez * ez)))
                n = q[0] - x1 - t * ex, q[1] - z1 - t * ez
                d = math.hypot(*n)
                if d < r and n[0] * u[0] + n[1] * u[1] < 0:
                    wall = n[0] / d, n[1] / d
                    break
            if wall:
                break
            p, moved = q, moved + step
        points.append(p)
        travel -= moved
        if wall is None:
            break
        dot = u[0] * wall[0] + u[1] * wall[1]
        v = u[0] - 2 * dot * wall[0], u[1] - 2 * dot * wall[1]
        a = math.atan2(*v) + math.radians(rng.gauss(0., scatter))
        travel *= .93
    return points


class Meadow:
    """A round as the game plays it: pushes that move her, a line on the ground, and rolls a little beside it"""

    def __init__(self, monkeypatch, pid, seed, *, off=5., blind=.1):
        self.spec, self.origin, self.barrels = _board(pid)
        self.rng = random.Random(seed)
        self.ends = [(*rolls._rail_ends(rail), rolls.BODY_RADIUS + rail[3]) for rail in rolls.spec_rails(self.spec)]
        self.off, self.blind = self.rng.uniform(-off, off), blind
        self.yaw = rolls.view_bearing(self.spec)
        # She looks as she walked to the sign
        self.place, self.faces = (0., 0.), self.rng.uniform(0., 360.)
        turn = math.radians(AIRWALL[pid][2])
        self.ahead = math.sin(turn), math.cos(turn)
        self.down, self.left, self.lost, self.log = set(), 3, False, []
        # Barrels behind a fence look less like one
        self.looks = [self.rng.uniform(.35, .9) for _ in self.barrels]
        self.ui = MagicMock()
        self.ui._bowling_yaw = self.yaw
        self.ui.is_in_main.return_value = False
        self.ui.appear.return_value = True
        self.ui._mg_is_challenge_hud.return_value = True
        self.ui.loop.side_effect = lambda **kw: iter(range(3))
        for name in ('rear_view', 'turn_to', 'charged_roll'):
            monkeypatch.setattr(f'tasks.explore.minigames.bowling_plan.{name}', getattr(self, name))
        monkeypatch.setattr('tasks.explore.minigames.bowling_view.barrel_place', self.barrel_place)
        monkeypatch.setattr(bowling, 'finish_bowling', lambda *args: None)

    def play(self):
        """Stars, or -1 for a round lost by a roll out of the area"""
        bowling._planned_turns(self.ui, self.spec, len(self.barrels), rolls.spec_rolls(self.spec))
        return -1 if self.lost else sum(len(self.down) >= score for score in self.spec.scores)

    def rear_view(self, *args):
        self.place = 0., 0.
        return None if self.lost else (len(self.down), self.left, self.yaw + self.rng.gauss(0., .7), 'scene')

    def turn_to(self, ui, lane, yaw, seconds):
        turn = (lane - self.faces + 180.) % 360. - 180.
        # After .6 s she looks nearly there
        goes = self.rng.uniform(2.6, 3.4) - abs(turn) / 360.
        self.faces = lane - turn * self.rng.uniform(0., .08) + self.rng.gauss(0., 2.)
        angle = math.radians(self.faces - turn * .15)
        east, north = self.place[0] + goes * math.sin(angle), self.place[1] + goes * math.cos(angle)
        # The wall around the launch: 12036 12-25 14:50, three pushes along 59, 52 and 46° took her 1.9, 1.7 and .7 m
        # to the right along it, and she was 1.1, 1.2 and 1.05 m ahead of the launch after each
        x, z = self.ahead
        side, ahead = east * z - north * x, east * x + north * z
        side, ahead = max(-4.3, min(4.3, side)), max(-1.15, min(1.15, ahead))
        self.place = side * z + ahead * x, ahead * z - side * x

    def barrel_place(self, image, spec, yaw, expected, missing=0):
        far = math.dist(expected, self.place) > 2.4 or len(self.barrels) - missing < 4
        if far or self.rng.random() < self.blind:
            return None
        looks = [(self.rng.gauss(.2, .12) if i in self.down else look) + self.rng.gauss(0., .03)
                 for i, look in enumerate(self.looks)]
        return tuple(v + self.rng.gauss(0., .15) for v in self.place), np.array(looks)

    def charged_roll(self, ui, charge=None, fits=None):
        # Not seen at the second roll of 20202 on 12-24, now and then at the first one too. Or something else is taken
        # for it (294° for 52° at 14:50:52)
        line = None if self.left < 3 or self.rng.random() < .05 else self.faces - self.yaw + self.rng.gauss(0., 1.5)
        if line is not None and self.rng.random() < .1:
            line = self.rng.uniform(-120., 120.)
        if fits is not None and not fits(line):
            return False
        self.left -= 1
        start = self.origin[0] + self.place[0], self.origin[1] + self.place[1]
        travel = 4. if charge else self.rng.uniform(34., 72.)
        points = _path(start, self.faces + self.off + self.rng.gauss(0., 1.), self.ends, travel, self.rng, 6.)
        for a, b in zip(points, points[1:]):
            length = max(math.dist(a, b), 1e-6)
            for i, (x, z) in enumerate(self.barrels):
                t = max(0., min(1., ((x - a[0]) * (b[0] - a[0]) + (z - a[1]) * (b[1] - a[1])) / length ** 2))
                if math.dist((x, z), (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))) < rolls.HIT_RADIUS:
                    self.down.add(i)
            self.lost = self.lost or math.dist(b, self.spec.pos[:2]) > self.spec.range
        self.log.append((tuple(round(v, 1) for v in self.place), round(self.faces) % 360, len(self.down)))
        return True


@pytest.mark.parametrize('pid', BOARDS)
def test_every_board_is_won(monkeypatch, pid):
    # 120 rounds each on 12-25: three stars in 96, 93, 68 and 89 % on 12035, 12036, 20009 and 20095, lost by a roll out
    # of the area in 0, 1, 8 and 3 %. Planned without the wall around the launch: 78, 82, 65 and 79 %, lost in 14 %
    stars = [Meadow(monkeypatch, pid, 100 * pid + n).play() for n in range(5)]
    assert sum(s == 3 for s in stars) >= 3 and sum(s < 0 for s in stars) <= 1, stars


def test_from_where_she_stood_at_1106_the_lane_of_the_launch_hits_nothing():
    # 12036 12-25 11:06: planned along 57.5° from the launch, let go 4.2 m east of it along 60.6°
    chooser = rolls.spec_rolls(minigame_spec(12036))
    chooser.start(0)
    assert chooser.lane((0., 0.))[1] > 4.
    after, stays, _ = chooser._from((4.2, -.6))
    assert not after[61].any() and stays[61].mean() < .1
    chooser.push((4.2, -.6))
    assert chooser.share((4.2, -.6), 60.6)[0] < .3
    # There is a good one from there, too
    assert chooser.lane((4.2, -.6))[1] > 4.


def _wall(pid):
    spec = minigame_spec(pid)
    chooser = rolls.spec_rolls(spec)
    chooser.start(0)
    return chooser


def test_the_wall_slides_her_along_the_launch():
    # 12036 12-25 14:50, east and north of the launch by the barrels: seen at (2.2, .3), (3.8, -.2), (4.4, -.6) after
    # pushes along 59, 52 and 46°. The first two are known from there on
    chooser = _wall(12036)
    assert math.dist(chooser.pushed((2.2, .3), 52.), (3.8, -.2)) < .7
    assert math.dist(chooser.pushed((3.8, -.2), 46.), (4.4, -.6)) < .7
    # However often she is pushed, she stays in the zone
    place = 0., 0.
    for _ in range(6):
        place = chooser.pushed(place, 52.)
    assert math.hypot(*place) < math.hypot(rolls.SIDE, rolls.AHEAD) + .01


@pytest.mark.parametrize('pid', BOARDS)
def test_a_push_is_chosen_by_where_it_ends(pid):
    chooser = _wall(pid)
    for place in ((0., 0.), (4.4, -.6), (-2., 1.)):
        for _ in range(4):
            bearing, looks = chooser.push(place)
            if looks:
                break
            place = chooser.pushed(place, bearing)
        assert looks
        ends = chooser.pushed(place, bearing)
        share, stays = chooser.share(ends, bearing)
        assert share > .6 and stays >= rolls.STAYS - .05, (pid, place, bearing, share, stays)


def test_the_barrels_that_are_gone_count_not_only_how_many():
    chooser = rolls.spec_rolls(minigame_spec(12036))
    all_there = np.full(10, .7)
    chooser.start(0, all_there)
    chooser.rolled((0., 0.), chooser.lane((0., 0.))[0])
    after, stays = chooser.gone
    masks, often = np.unique(after[stays], return_counts=True)
    mask = int(masks[often.argmax()])
    down = np.array([bool(mask >> i & 1) for i in range(10)])
    chooser.start(int(down.sum()), np.where(down, .2, all_there))
    assert (chooser.down == mask).mean() > .9


def test_a_count_no_simulated_round_has_gets_barrels_that_fit():
    chooser = rolls.spec_rolls(minigame_spec(12036))
    # The first roll was not seen: nobody thinks that none is down
    chooser.start(5)
    assert (chooser.counts[chooser.down] == 5).all() and len(np.unique(chooser.down)) > 5
    chooser.rolled((0., 0.))
    chooser.start(7)
    assert (chooser.counts[chooser.down] == 7).all()


def test_with_three_stars_down_the_roll_stays_inside():
    for pid in BOARDS:
        chooser = rolls.spec_rolls(minigame_spec(pid))
        chooser.rolled((0., 0.), chooser.lane((0., 0.))[0])
        chooser.start(minigame_spec(pid).target_3star_score)
        assert chooser.lane((0., 0.))[2] >= .9


def test_a_board_without_barrels_has_no_rolls():
    spec = minigame_spec(20203)
    empty = replace(spec, objects=tuple(o for o in spec.objects if o.tag != 'blq'))
    assert rolls.spec_rolls(empty) is None and rolls.view_bearing(empty) is None
