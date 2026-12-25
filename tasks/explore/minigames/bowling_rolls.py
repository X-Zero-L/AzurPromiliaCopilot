"""
T19 滚地飞犰: which way to roll, from the places of the barrels and fences in the game data.

The armadillo rolls the way it looks, not the way the camera looks. It keeps the direction the character had when
奇波变身 was tapped until the movement stick turns it. Up to 12-25 only the camera was turned: all 20 rounds of
12-15..12-25 in which every roll missed go through no barrel by the direction walked before the tap, and the one that
hit, 8 of 10 on 20202 at 288° with the camera at 339°, goes through 7 to 9. 12036 on 12-25 left the area at 82° from the
launch, the character had looked to 81°, the camera to 68.5°.

A push of the stick turns her, and she walks 1 to 2 m with it. 12036 on 12-25 11:05: three pushes before the roll had
moved her 4.2 m, along the lane planned from the launch she went past every barrel and left the area. So a roll is
planned from the place where she stands, and the line on the ground tells the way it goes.

There is a wall around the launch, and she goes 3 m with every push. 12036 on 12-25 14:50: three pushes along 59, 52
and 46° slid her 4.3 m to the right along the wall, away from where each lane was planned, and at last the roll went
from the corner (it left the area). So a push is chosen by the place it ends at.

A roll comes off the fences like a ball, up to six times inside a pen, and goes on for 50 m and more. The barrels do not
turn it. One that gets out of the challenge area loses the round with all that is down.
"""
import math
from functools import lru_cache

import numpy as np

# A barrel falls when the armadillo passes within this distance of its centre (body + barrel radius), metres
HIT_RADIUS = .9
# The armadillo touches a fence when its centre comes within this distance of the fence line: the rolling body
# (barrel radius 0.49 in world_item 602164, about the same) plus the half width of the fence box
BODY_RADIUS = .5
# Bearings looked at, degrees
STEP = 1.
# How far a roll goes, metres, released at .58 of the gauge. Seen: under 50 on 12035 (it came back over the launch and
# lay inside), over 51 on 12036 (14:51, off two fences and out), about 60 down the slope of 20202
TRAVELS = 37., 45., 52., 60., 70.
BOUNCES = 10
# Degrees the rolls of a round may go beside the line read on the ground, all by the same, at most, and each by itself
# (middle error). And off a fence beside the angle of a ball (middle error)
ALL_OFF = 5.
AIM_ERROR = 1.5
BOUNCE_ERROR = 5.
# How far beside the place read from the barrels she stands, metres (middle error east and north). At the end of a fence
# this decides where a roll goes
PLACE_ERROR = .3
# Sets of such rebounds and places, and rounds played for a decision
VARIANTS = 6
ROUNDS = 600
# How far she can go from the middle of the launch, to the sides and ahead or back, metres, and how far she goes with
# one push. 12036 on 12-25: 1.05 to 1.3 m ahead after six pushes, 4.3 and 4.45 m to the side after two, and 3.2 m a
# push where only the wall ahead held her
SIDE, AHEAD = 4.3, 1.1
PUSH_GOES = 3.2
# A push may end this much beside its place, and what one more push has to be worth
SPREAD = .4
ANOTHER = .06
# The part of the simulated rounds in which a roll has to stay in the area, and what a round that is lost by it takes
# away beside what is down: what the later rolls bring
STAYS = .94
LOST = 1.5
# How much a place without a barrel looks like one: the middle of 66 places beside the barrels of 12036
NO_BARREL = .2
# The same barrel looks the same within this much from view to view
SAME_LOOK = .06


def _rail_ends(rail):
    """A rail is ((x, z) centre, fence bearing, half length, half width)."""
    (cx, cz), direction, half, _ = rail
    ux, uz = math.sin(math.radians(direction)), math.cos(math.radians(direction))
    return (cx - ux * half, cz - uz * half), (cx + ux * half, cz + uz * half)


def spec_rails(spec):
    """Rebound0 fences of a board from the client playable asset (bowling_rails.RAILS)."""
    from tasks.explore.minigames.bowling_rails import FENCE_HALF_LENGTH, FENCE_HALF_WIDTH, RAILS

    return [((spec.pos[0] + dx, spec.pos[1] + dz), (yaw + 90.) % 360., FENCE_HALF_LENGTH * scale,
             FENCE_HALF_WIDTH * scale) for _, dx, dz, yaw, scale in RAILS.get(spec.id, ())]


def _contact(p, u, rails):
    """
    First contact of circles moving from p along the units u with the rails.

    Args:
        p, u: Arrays (rolls, 2)
        rails: Arrays of the ends a and b (rails, 2) and the distance r between the lines at a contact (rails)

    Returns:
        tuple[np.ndarray, np.ndarray]: Metres to it (inf: none) and the unit normal there
    """
    a, b, r = rails
    if not len(a):
        return np.full(len(p), np.inf), np.zeros_like(p)
    length = np.linalg.norm(b - a, axis=1)
    e = (b - a) / length[:, None]
    n = np.stack([-e[:, 1], e[:, 0]], axis=1)
    times, normals = [], []
    with np.errstate(divide='ignore', invalid='ignore'):
        # The two sides
        rel = a[None] - p[:, None]
        across, dn = (rel * n).sum(2), u @ n.T
        for side in (1., -1.):
            t = (across + side * r) / dn
            along = ((t[..., None] * u[:, None] - rel) * e).sum(2)
            times.append(np.where((t > 1e-6) & (along >= 0) & (along <= length), t, np.inf))
            normals.append(np.broadcast_to(n, (len(p), *n.shape)))
        # The two ends
        for c in (a, b):
            f = p[:, None] - c[None]
            k = (f * u[:, None]).sum(2)
            t = -k - np.sqrt(k * k - ((f * f).sum(2) - r * r))
            t = np.where(t > 1e-6, t, np.inf)
            times.append(t)
            normals.append((f + np.where(np.isfinite(t), t, 0.)[..., None] * u[:, None]) / r[None, :, None])
    times, normals = np.concatenate(times, 1), np.concatenate(normals, 1)
    first = times.argmin(1)
    rows = np.arange(len(p))
    return times[rows, first], normals[rows, first]


def roll(origin, bearings, barrels, rails, *, area=None, travel=TRAVELS[-1], bounces=BOUNCES, turned=None):
    """
    Rolls along some bearings, all at once.

    Args:
        origin: Where they start, (x, z) or (rolls, 2)
        bearings: Degrees
        barrels: [(x, z)]
        rails: See spec_rails
        area: ((x, z), radius) of the challenge
        turned (np.ndarray): Degrees each roll comes off its fences beside the angle of a ball, (rolls, bounces)

    Returns:
        tuple[np.ndarray, np.ndarray]: Metres rolled when each barrel falls (rolls, barrels), and when the roll gets out
            of the area (rolls), inf where it does not
    """
    angle = np.radians(np.asarray(bearings, float))
    p = np.broadcast_to(np.asarray(origin, float), (len(angle), 2))
    u = np.stack([np.sin(angle), np.cos(angle)], 1)
    ends = [_rail_ends(rail) for rail in rails]
    walls = (np.array([e[0] for e in ends]).reshape(-1, 2), np.array([e[1] for e in ends]).reshape(-1, 2),
             np.array([BODY_RADIUS + rail[3] for rail in rails]))
    barrels = np.asarray(barrels, float).reshape(-1, 2)
    down, out = np.full((len(p), len(barrels)), np.inf), np.full(len(p), np.inf)
    gone = np.zeros(len(p))
    for bounce in range(bounces + 1):
        contact, normal = _contact(p, u, walls)
        leg = np.minimum(contact, travel - gone)
        rel = barrels[None] - p[:, None]
        ahead = (rel * u[:, None]).sum(2)
        beside = np.abs(rel[..., 0] * u[:, None, 1] - rel[..., 1] * u[:, None, 0])
        hit = (ahead > 0) & (ahead < leg[:, None]) & (beside < HIT_RADIUS)
        down = np.where(hit, np.minimum(down, gone[:, None] + ahead), down)
        if area is not None:
            f = p - np.asarray(area[0], float)
            k = (f * u).sum(1)
            edge = -k + np.sqrt(np.maximum(0., k * k - ((f * f).sum(1) - area[1] ** 2)))
            out = np.where(edge <= leg, np.minimum(out, gone + edge), out)
        gone = gone + leg
        if (gone >= travel - 1e-6).all():
            break
        p = p + u * leg[:, None]
        straight = u - 2 * (u * normal).sum(1)[:, None] * normal
        u = straight
        if turned is not None and bounce < turned.shape[1]:
            t = np.radians(turned[:, bounce])
            u = np.stack([straight[:, 0] * np.cos(t) + straight[:, 1] * np.sin(t),
                          straight[:, 1] * np.cos(t) - straight[:, 0] * np.sin(t)], 1)
            # Not into the fence again
            into = (u * normal).sum(1) * (straight * normal).sum(1) <= 0
            u = np.where(into[:, None], straight, u)
    return down, out


class Rolls:
    """
    The three rolls of a round, each chosen from the place where she stands: the bearing with the most stars over ROUNDS
    simulated rounds, that have as many barrels down as the screen shows.
    """

    def __init__(self, launch, barrels, rails, area, scores, seed=1, front=None):
        """
        Args:
            front (float): Bearing the wall around the launch looks to, None: to the barrels
        """
        self.launch, self.barrels, self.rails, self.area = launch, barrels, rails, area
        to = np.mean(barrels, 0) - np.asarray(launch, float)
        turn = math.atan2(*to) if front is None else math.radians(front)
        # Unit east and north, to the barrels
        ahead = np.array([math.sin(turn), math.cos(turn)])
        self.ahead = ahead if ahead @ to >= 0 else -ahead
        self.best = None
        self.bearings = np.arange(0., 360., STEP)
        self.random = np.random.default_rng(seed)
        self.turned = np.repeat(self.random.normal(0., BOUNCE_ERROR, (VARIANTS, BOUNCES)), len(self.bearings), 0)
        self.stands = np.repeat(self.random.normal(0., PLACE_ERROR, (VARIANTS, 2)), len(self.bearings), 0)
        self.bits = 1 << np.arange(len(barrels))
        self.counts = np.array([bin(i).count('1') for i in range(1 << len(barrels))])
        stars = sum((self.counts >= score).astype(float) for score in scores)
        # A round played to its end counts for the region, every star has its chest, and more barrels help the next roll
        self.worth = 1. + stars + .5 * np.minimum(self.counts, scores[-1]) / scores[-1]
        # The simulated rounds: how far their rolls go beside the line, and which barrels are down
        self.off = self.random.uniform(-ALL_OFF, ALL_OFF, ROUNDS)
        self.down = np.zeros(ROUNDS, int)
        self.gone = None
        self.looks = None
        self._draw()

    def _draw(self):
        """What the next roll does by chance, the same for all bearings"""
        self.beside = np.rint((self.off + self.random.normal(0., AIM_ERROR, ROUNDS)) / STEP).astype(int)
        self.variant = self.random.integers(VARIANTS, size=ROUNDS)
        self.travel = self.random.integers(len(TRAVELS), size=ROUNDS)
        self.places = {}

    def _from(self, place):
        """
        Args:
            place: Metres east and north of the launch

        Returns:
            tuple: For each bearing which barrels are down after it and if it stays in the area (bearings, ROUNDS),
                and what it is worth (bearings)
        """
        place = round(place[0], 1), round(place[1], 1)
        if place not in self.places:
            origin = np.asarray(self.launch, float) + place + self.stands
            down, out = roll(origin, np.tile(self.bearings, VARIANTS), self.barrels, self.rails, area=self.area,
                             turned=self.turned)
            shape = VARIANTS, len(self.bearings), len(TRAVELS)
            falls = np.stack([(down <= t) @ self.bits for t in TRAVELS], 1).reshape(shape)
            stays = np.stack([out > t for t in TRAVELS], 1).reshape(shape)
            index = (np.arange(len(self.bearings))[:, None] + self.beside) % len(self.bearings)
            after = falls[self.variant, index, self.travel] | self.down
            stays = stays[self.variant, index, self.travel]
            self.places[place] = after, stays, np.where(stays, self.worth[after], -LOST).mean(1)
        return self.places[place]

    def start(self, knocked, looks=None, went=True):
        """
        Before each roll.

        Args:
            knocked (int): Barrels down
            looks: How much each barrel looks like one from the launch (bowling_view.barrel_place), None: not known
            went (bool): If the game took the last roll
        """
        down, off = self.down, self.off
        if self.gone is not None and went:
            after, stays = self.gone
            if stays.any():
                down, off = after[stays], off[stays]
        self.gone = None
        if not (self.counts[down] == knocked).any():
            # None of the simulated rounds went like this: whatever a roll along any way can have left
            after, stays, _ = self._from((0., 0.))
            row, one = np.nonzero(stays)
            down, off = np.concatenate([down, after[row, one]]), np.concatenate([off, self.off[one]])
        far = np.abs(self.counts[down] - knocked)
        down, off = down[far == far.min()], off[far == far.min()]
        chance = np.ones(len(down))
        if looks is not None and not knocked:
            self.looks = looks
        elif looks is not None and self.looks is not None:
            # It looks as it did, or like a place without one
            middle = (self.looks + NO_BARREL) / 2
            less = np.nan_to_num(np.clip((middle - looks) * (self.looks - NO_BARREL) / SAME_LOOK ** 2 / 4, -1.5, 1.5))
            is_down = (down[:, None] & self.bits) > 0
            evidence = np.where(is_down, less, -less).sum(1)
            chance = np.exp(evidence - evidence.max())
        chosen = self.random.choice(len(down), ROUNDS, p=chance / chance.sum())
        self.down, self.off = down[chosen], off[chosen]
        self._draw()

    def _end(self, side, ahead, bearings, goes=PUSH_GOES):
        """Metres to the side and ahead after a push: along the wall where it goes into it"""
        turn = np.radians(bearings) - math.atan2(*self.ahead)
        return (np.clip(side + goes * np.sin(turn), -SIDE, SIDE), np.clip(ahead + goes * np.cos(turn), -AHEAD, AHEAD))

    def pushed(self, place, bearing, goes=PUSH_GOES):
        """
        Returns:
            tuple[float, float]: Metres east and north of the launch, where a push brings her
        """
        x, z = self.ahead
        side, ahead = self._end(place[0] * z - place[1] * x, place[0] * x + place[1] * z, bearing, goes)
        return float(side * z + ahead * x), float(ahead * z - side * x)

    def _worth(self, place):
        """What a roll is worth for each bearing, nothing where it may leave the area"""
        _, stays, value = self._from(place)
        return np.where(stays.mean(1) >= STAYS, value, 0.)

    def _spots(self):
        """What a roll is worth from each metre along the wall ahead, (spots, bearings)"""
        x, z = self.ahead
        spots = np.arange(-math.floor(SIDE), math.floor(SIDE) + 1.)
        return spots, np.stack([self._worth((s * z + AHEAD * x, AHEAD * z - s * x)) for s in spots])

    def push(self, place, look=False):
        """
        The next push of the stick.

        Args:
            place: Metres east and north of the launch where she stands
            look (bool): Along a lane anyway

        Returns:
            tuple[float, bool]: Bearing, and if she looks along a lane after it. Else it only brings her to a place
                from where the lane is better
        """
        x, z = self.ahead
        side, ahead = place[0] * z - place[1] * x, place[0] * x + place[1] * z
        spots, worth = self._spots()
        lanes = np.arange(len(self.bearings))

        def ends_in(side, ahead):
            """What the lane of each push is worth from where it ends, (pushes from places, bearings)"""
            side, ahead = self._end(np.asarray(side)[..., None], np.asarray(ahead)[..., None], self.bearings)
            value = 0.
            for beside in (-SPREAD, SPREAD):
                at = np.clip(side + beside, spots[0], spots[-1]) - spots[0]
                low = np.minimum(at.astype(int), len(spots) - 2)
                value = value + (worth[low, lanes] * (1 - at + low) + worth[low + 1, lanes] * (at - low)) / 2
            # Known along the wall ahead only
            return np.where(ahead >= AHEAD - .3, value, 0.)

        once = ends_in(side, ahead)
        lane = int(once.argmax())
        first = np.arange(0, 360, 15)
        twice = ends_in(*self._end(side, ahead, first.astype(float))).max(1)
        self.best = float(max(once[lane], twice.max()))
        if look or once[lane] >= twice.max() - ANOTHER * self.best:
            return float(self.bearings[lane]), True
        return float(first[twice.argmax()]), False

    def lane(self, place):
        """
        Returns:
            tuple[float, float, float]: The best bearing from a place, barrels down after it, and how likely the roll
                stays in the area
        """
        after, stays, value = self._from(place)
        worth = self._worth(place) if (stays.mean(1) >= STAYS).any() else value
        # The middle of bearings that are as good
        around = np.stack([np.roll(worth, k) for k in range(-2, 3)]).mean(0)
        best = int((worth + .1 * around).argmax())
        return float(self.bearings[best]), float(self.counts[after[best]].mean()), float(stays[best].mean())

    def share(self, place, bearing):
        """
        Returns:
            tuple[float, float]: What a roll along a bearing is worth, as part of the best one she can get to, and how
                likely it stays in the area
        """
        _, stays, value = self._from(place)
        n = round(bearing / STEP) % len(value)
        best = self.best or value.max()
        return float(value[n] / max(best, 1e-6)), float(stays[n].mean())

    def rolled(self, place, bearing=None):
        """A roll was let go, None: nobody knows which way"""
        after, stays, _ = self._from(place)
        one = np.arange(ROUNDS)
        row = self.random.integers(len(after), size=ROUNDS) if bearing is None else round(bearing / STEP) % len(after)
        self.gone = after[row, one], stays[row, one]


@lru_cache(maxsize=8)
def _board(spec):
    from tasks.explore.minigames.bowling import _barrels

    starts = spec.objects_by_tag('start')
    barrels = _barrels(spec)
    if len(starts) != 1 or not barrels or not spec.target_3star_score:
        return None
    return spec.object_world_pos(starts[0])[:2], [spec.object_world_pos(o)[:2] for o in barrels]


def spec_rolls(spec):
    """
    Returns:
        Rolls | None: None without a launch or barrels
    """
    board = _board(spec)
    if board is None:
        return None
    from tasks.explore.minigames.bowling_rails import AIRWALL

    front = AIRWALL[spec.id][2] if spec.id in AIRWALL else None
    return Rolls(*board, spec_rails(spec), (spec.pos[:2], spec.range), spec.scores, seed=spec.id, front=front)


def view_bearing(spec):
    """Bearing from the launch to the middle of the barrels: there most of them are on screen, and tell the view"""
    board = _board(spec)
    if board is None:
        return None
    (x0, z0), barrels = board
    x, z = np.mean(barrels, 0)
    return math.degrees(math.atan2(x - x0, z - z0)) % 360.
