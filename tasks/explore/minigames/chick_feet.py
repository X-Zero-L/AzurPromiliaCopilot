"""
T05 变身菜鸡: how high her feet are. No picture tells it, but the way she went does: she cannot have run through a wall,
and past an edge she fell. So many chicks are kept, each with a place and a height that the last pictures allow, and
each moves over the floors of the course as she is pushed.
"""
import numpy as np

from tasks.explore.minigames.chick_field import BODY, CELL, STEP

MANY = 200
# Metres a second she falls and rises
FALL, RISE = 8., 3.5
# Metres she may be beside the place read on the minimap, and beside where the pushes bring her
READ, PUSHED = .3, .25
# How likely she is somewhere else than every kept chick
STRANGE = .02
# How likely something that is not in the data holds her, and that it still does at the next picture
HOLDS, STILL = .06, .8
# Pictures in a row that fit no kept chick until some are looked for on all floors, and how likely those are at first
LOST = 3
FOUND = .05
# So much higher or lower is another floor
FLOOR = .6


class Feet:
    """
    Heights are metres over the challenge.

    Args:
        ways (Ways): Of the course
        lift (float): Metres the flight button lifts her
    """

    def __init__(self, ways, lift):
        self.field, self.room, self.lift = ways.field, ways.fits, lift
        self.random = np.random.default_rng(5)
        self.place = None
        self.wrong = 0
        self.flying = False

    def begin(self, place, height):
        """She stands at a place, at a height that is known"""
        self.place = np.tile(np.asarray(place, float), (MANY, 1)) + self.random.normal(0., .1, (MANY, 2))
        self.high = np.full(MANY, float(height))
        self.top = self.high.copy()
        self.weight = np.full(MANY, 1. / MANY)
        self.held = np.zeros(MANY, bool)
        self._stand()

    def tap(self, flying):
        """Her leaves are spread or folded"""
        if flying and not self.flying:
            self.top = self.high + self.lift
        self.flying = flying

    def _look(self, place, high):
        """
        Returns:
            tuple[np.ndarray, np.ndarray, np.ndarray]: The floor under each place, the roof over it, and if all of her
                has room there on her feet
        """
        f = self.field
        j = np.clip(((f.origin[1] - place[:, 1]) / CELL).astype(int), 0, f.rows - 1)
        i = np.clip(((place[:, 0] - f.origin[0]) / CELL).astype(int), 0, f.columns - 1)
        floors = f.floors[j, i]
        can = ~f.none[j, i] & (floors <= high[:, None] + STEP)
        layer = np.where(can.any(1), f.layers - 1 - can[:, ::-1].argmax(1), 0)
        rows = np.arange(len(place))
        there = can[rows, layer]
        return (np.where(there, floors[rows, layer], -99.), np.where(there, f.ceilings[j, i, layer], -99.),
                self.room[j, i, layer] & there)

    def _stand(self):
        floor, _, _ = self._look(self.place, self.high)
        self.high = np.where(floor > -90, floor, self.high)

    def _move(self, way, seconds):
        """Moves each chick, along the walls where it meets one"""
        steps = max(1, int(np.ceil(np.abs(way).max() / CELL * 1.2)))
        for _ in range(steps):
            free = np.zeros(len(self.place), bool)
            to, floors = self.place.copy(), np.full(len(self.place), -99.)
            for part in ((1., 1.), (1., 0.), (0., 1.)):
                new = self.place + way * part / steps
                floor, roof, wide = self._look(new, self.high)
                falls = self.flying | (floor < self.high - .3)
                ok = (floor > -90) & (roof >= self.high + BODY - .2) & (falls | wide) & ~free
                to[ok], floors[ok] = new[ok], floor[ok]
                free |= ok
            self.place = to
            here, roof, _ = self._look(self.place, self.high)
            here = np.where(free, floors, here)
            if self.flying:
                # Where the data has no floor it knows no roof either (20010 12-26: beside a wall at the start)
                up = np.minimum(np.minimum(self.high + RISE * seconds / steps, self.top),
                                np.where(here > -90, roof - BODY, np.inf))
                self.high = np.where(here > -90, np.maximum(up, np.minimum(here, self.high)), up)
            else:
                down = np.maximum(here, self.high - FALL * seconds / steps)
                self.high = np.where(here > -90, np.where(here < self.high - .3, down, here), self.high)

    def fix(self, place, push, seconds):
        """
        Args:
            place: Read on the minimap
            push: Metres the stick pushed her since the last one, (x, z)
            seconds: Since the last one
        """
        place, push = np.asarray(place, float), np.asarray(push, float)
        far = float(np.hypot(*push))
        self.held = self.random.random(MANY) < np.where(self.held, STILL, HOLDS)
        way = push * self.random.normal(1., .15, (MANY, 1)) + self.random.normal(0., .05 + .1 * far, (MANY, 2))
        self._move(np.where(self.held[:, None], 0., way), seconds)
        gap = np.hypot(*(self.place - place).T)
        fits = np.exp(-gap ** 2 / (2 * (READ ** 2 + PUSHED ** 2)))
        self.wrong = self.wrong + 1 if (fits * self.weight).sum() < STRANGE else 0
        self.weight = self.weight * (fits + STRANGE)
        self.weight /= self.weight.sum()
        if 1. / (self.weight ** 2).sum() < MANY / 3:
            # As many of each as it is likely
            marks = (self.random.random() + np.arange(MANY)) / MANY
            self._keep(np.minimum(np.searchsorted(np.cumsum(self.weight), marks), MANY - 1))
        # Most of the way to the place that was read, where nothing is between
        self._move((place - self.place) * .6, 0.)
        if self.wrong >= LOST:
            self.search(place)

    def _keep(self, chosen):
        self.place, self.high, self.top, self.held = (v[chosen] for v in (self.place, self.high, self.top, self.held))
        self.weight = np.full(MANY, 1. / MANY)

    def search(self, place):
        """Looks for her on all floors near a place too"""
        f = self.field
        n = MANY // 3
        near = np.asarray(place, float) + self.random.normal(0., READ, (n, 2))
        j = np.clip(((f.origin[1] - near[:, 1]) / CELL).astype(int), 0, f.rows - 1)
        i = np.clip(((near[:, 0] - f.origin[0]) / CELL).astype(int), 0, f.columns - 1)
        order = np.argmax(self.room[j, i] * self.random.uniform(.5, 1., (n, f.layers)), axis=1)
        ok = self.room[j, i, order]
        which = np.argsort(self.weight, kind='stable')[:n][ok]
        self.place[which] = near[ok]
        self.high[which] = f.floors[j, i, order][ok] + (self.lift if self.flying else 0.)
        self.top[which], self.held[which] = self.high[which], False
        self.weight[which] = FOUND / n
        self.weight /= self.weight.sum()
        self.wrong = 0

    def height(self):
        """
        Returns:
            tuple[float, float]: The height she most likely is at, and how likely
        """
        order = np.argsort(self.high)
        high, weight = self.high[order], np.concatenate([[0.], np.cumsum(self.weight[order])])
        ends = np.searchsorted(high, high + FLOOR, side='right')
        share = weight[ends] - weight[:-1]
        n = int(share.argmax())
        return float(np.average(high[n:ends[n]], weights=self.weight[order][n:ends[n]] + 1e-12)), float(share[n])
