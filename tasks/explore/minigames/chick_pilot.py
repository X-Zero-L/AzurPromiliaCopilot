"""
T05 变身菜鸡: flies the way chick_plan finds.

She never waits for the seed counter: it is read while she goes on, and what did not count stays in the plan. The plan
is made again from where she stands when a seed was missed, something is in the way, or she is not on the floor she
should be on.
"""
import math
import time

import numpy as np
from alasio.logger import logger

from assets.base.popup.asset import POPUP_CONFIRM
from assets.explore.chick.asset import CHICK_FLIGHT
from tasks.explore.minigames.chick_feet import Feet
from tasks.explore.minigames.chick_field import STEP
from tasks.explore.minigames.chick_plan import DROP, FLIGHT, GLIDE, LAND, LIFT, LIFT_TIME, MIDDLE, REACH, RUN
from tasks.map.control.waypoint import GotoController
from tasks.map.resource.resource import angle_diff, bearing

# Seconds from an input until it shows in the picture, until her own way tells it better, and what that may be: another
# emulator, or a phone over the network
DELAY = .3
DELAYS = tuple(n / 100 for n in range(10, 65, 5))
# How much a reading of the place that is far off can count against a delay, metres, from which on no delay explains it,
# and what is kept of the older ones
OFF, HOLDS, OLD = .8, .5, .97
# Metres to a corner of the way at which she turns, on the ground and in the air, and to the end of it at which she is
# there
CORNER, TURN, THERE = .5, .25, .45
# Metres to a take-off at which a picture shows her there, when a lift beside it went wrong
AT = .7
# Metres a second between hers in the air and on the ground
FLYING = 4.
# Seconds the pushes are kept: longer than a picture and the delay
KEPT = 4.
# Ways that are kept at each step of the search when the best two do not lead to all seeds
WIDE = 10
# Looks until a view is taken that no two readings agree on
PATIENT = 8
# Seconds without a metre before something is in the way
HELD = 1.
# Corners back at which she may be when something holds her
AROUND = 4
# Seconds aside and forward again where something is in the way: around most things without a new plan
ASIDE, AGAIN = .25, .3
# Metres she got at most from where something held her first, when it held her to the sides too: free she goes 1.4 m
SHUT = .6
# Metres around such a place that no way leads to any more
AROUND_HER = 1.5
# Seconds the counter may be late, and metres to a seed that will count
LATE, NEAR = 1.2, .9
# Times she was at a seed that did not count until another one may have been crossed out for it, metres beside her way
# at which she may have taken it then, and what one more try of a seed is worth against a metre
TRIES, ASTRAY, AGAINST = 2, 2.5, 1.
# Seconds of a round, and seeds counted at once that are believed without a second reading
ROUND, ONCE = 150., 3
# Metres her feet may be over or under the way, how likely they have to be there, and for how many seconds, until she is
# taken to be on another floor
BESIDE, SURE, STAYS = .9, .8, .7


class Motion:
    """Her place from the last picture and the pushes on their way."""

    def __init__(self):
        self.place = self.time = None
        self.delay = DELAY
        self.errors = {late: 4. * (late - DELAY) ** 2 for late in DELAYS}
        self.pushes = [(-math.inf, 0., 0.)]
        self.track = []

    def push(self, now, angle=None, speed=0.):
        """A push towards a bearing as sent, None for the stick let go"""
        turn = math.radians(angle or 0.)
        x, z = (0., 0.) if angle is None else (speed * math.sin(turn), speed * math.cos(turn))
        # What shows by now at the latest, and all after it. One look sends several
        old = [p for p in self.pushes if p[0] < now - KEPT]
        self.pushes = [*old[-1:], *(p for p in self.pushes if p[0] >= now - KEPT), (now, x, z)]

    def legs(self, delay=None):
        """What the pictures show of the pushes: (begin, end, x, z), metres a second"""
        late = self.delay if delay is None else delay
        ends = [p[0] + late for p in self.pushes[1:]] + [math.inf]
        return [(begun + late, end, x, z) for (begun, x, z), end in zip(self.pushes, ends)]

    def fix(self, place, taken):
        if self.time is not None and taken <= self.time:
            return
        if self.time is not None:
            self._learn(place, taken)
        self.place, self.time = place, taken
        self.track = [*self.track[-12:], (taken, *place)]

    def _learn(self, place, taken):
        """
        The delay by which the pushes tell best how far she went between two pictures. Where none changed all do, and
        none does where something holds her
        """
        gone = place[0] - self.place[0], place[1] - self.place[1]
        off = {late: min(math.dist(gone, self.way(self.time, taken, late)), OFF) ** 2 for late in DELAYS}
        if max(off.values()) - min(off.values()) < .02 or min(off.values()) > HOLDS ** 2:
            return
        self.errors = {late: OLD * error + off[late] for late, error in self.errors.items()}
        best = min(DELAYS, key=lambda late: (self.errors[late], abs(late - DELAY)))
        if best != self.delay:
            logger.info(f'T05: a push shows after {best:.2f}s')
            self.delay = best

    def at(self, when):
        """Where she is at a time, if nothing is in her way."""
        x, z = self.place
        for begun, end, vx, vz in self.legs():
            seconds = min(end, when) - max(begun, self.time)
            if seconds > 0:
                x, z = x + vx * seconds, z + vz * seconds
        return x, z

    def way(self, begin, end, delay=None):
        """Metres the stick pushed her between two times of pictures, (x, z)"""
        x = z = 0.
        for begun, until, vx, vz in self.legs(delay):
            seconds = max(0., min(end, until) - max(begun, begin))
            x, z = x + vx * seconds, z + vz * seconds
        return x, z

    def path(self, place, begin):
        """
        Her way from a place at a time to where she is now: round the corners she was sent round in between, for on the
        straight line she misses the seed that stands at one.
        """
        end, here = self.time, self.place
        if end - begin < .01:
            return [place, here]
        x, z = self.way(begin, end)
        off = here[0] - place[0] - x, here[1] - place[1] - z
        out = [place]
        for turn in sorted(t for t, *_ in self.legs() if begin < t < end):
            x, z = self.way(begin, turn)
            part = (turn - begin) / (end - begin)
            out.append((place[0] + x + part * off[0], place[1] + z + part * off[1]))
        return [*out, here]

    def pushed(self, since):
        """If the stick was held without a break in the time of the pictures since then."""
        return not any(vx == vz == 0. and end > since and begun < self.time for begun, end, vx, vz in self.legs())

    def speed(self, seconds=.7):
        """Metres a second over the last pictures she was pushed in, None if they are too few."""
        track = [t for t in self.track if t[0] >= self.time - seconds - .3]
        if len(track) < 3 or self.time - track[0][0] < seconds - .2 or not self.pushed(track[0][0]):
            return None
        return sum(math.dist(a[1:], b[1:]) for a, b in zip(track, track[1:])) / (self.time - track[0][0])


class Compass:
    """
    Which way the view looks. Nothing turns it on most courses, but the cone of the minimap is read wrong beside other
    icons, for up to 24 s (10104, 10101). So a reading that jumps away does not count, and where she really went is
    the judge: her bearing less the angle of the stick is the view.
    """
    STEADY = 4
    # Degrees two readings differ, and she goes another way than she was sent
    SAME, WRONG = 20., 35.
    # Along a wall she goes another way too, but only as fast as the push goes along it. This much faster is no wall
    WALL = .12

    def __init__(self):
        self.view = self.last = None
        self.reads = []
        self.walked = []

    def read(self, cone):
        if cone is None:
            return
        view = (cone + GotoController.CONE_OFFSET) % 360.
        if self.view is None:
            self.reads = [*self.reads[1 - self.STEADY:], view]
            near = [v for v in self.reads if abs(angle_diff(v, view)) < self.SAME / 2]
            if len(near) == self.STEADY:
                self.view = view
            self.last = view
        elif abs(angle_diff(view, self.view)) <= self.SAME:
            self.view, self.last = (self.view + .3 * angle_diff(view, self.view)) % 360., view
        elif abs(angle_diff(view, self.last)) <= self.SAME:
            # It swings (20011: 56, 46, 32, 22)
            self.view = self.last = view

    @property
    def best(self):
        """The view, or what most readings say until it is sure. None as long as no two of them agree"""
        if self.view is not None:
            return self.view
        near = [sum(abs(angle_diff(v, w)) < self.SAME for w in self.reads) for v in self.reads]
        return self.reads[near.index(max(near))] if max(near, default=0) > 1 else None

    def went(self, view, speed=1.):
        """The view by her way since the last picture, `speed` is what she did of her full speed"""
        off = 0. if self.view is None else abs(angle_diff(view, self.view))
        if off < self.WRONG or speed < math.cos(math.radians(off)) + self.WALL:
            self.walked = []
            return
        self.walked = [*self.walked[-1:], view]
        if len(self.walked) == 2 and abs(angle_diff(*self.walked)) < self.SAME:
            logger.info(f'T05: she goes as if the view was {view:.0f}, not {self.view:.0f}')
            self.view = self.last = view
            self.walked = []


class Over(Exception):
    """The round is over, or something stands on the screen"""


class Pilot:
    """
    Args:
        planner (Planner): Of this course
        score: () -> int | None, the seeds counted on screen
        steady: (fix) -> bool, if a place read from the minimap counts
    """

    def __init__(self, ui, spec, planner, score, steady, clock=time.time):
        self.ui, self.spec, self.planner = ui, spec, planner
        self.read_score, self.steady, self.clock = score, steady, clock
        self.motion = Motion()
        self.compass = Compass()
        # When the stick was turned, and its angle
        self.sent = []
        self.left = (1 << len(planner.seeds)) - 1
        self.count = 0
        self.flying = False
        # When she took off
        self.up = 0.
        # Of her feet over the challenge, and how likely it is
        self.height, self.sure = 0., 1.
        self.feet = Feet(planner.ways, LIFT)
        # When her leaves are seen spread or folded: (time, spread)
        self.leaves = []
        # Since when she is over or under the way
        self.beside = None
        # How near she was to each seed, and when
        self.near = {}
        # Since when she is so near to a seed that it should count
        self.inside = {}
        # What was crossed out: [seed, metres she was from it, her way before the counter showed it]
        self.booked = []
        # How often she was at a seed that did not count
        self.tries = [0] * len(planner.seeds)
        # Plans without a way to anything while a seed was left
        self.blocked = [0] * len(planner.seeds)
        # Where and when her feet were not at the height of the way
        self.odd = []
        # Where she took off and came up against something
        self.bumped = []
        # Where and when something was in her way
        self.held = []
        # Of the speed she should have on the ground, look by look where she goes the way she was sent
        self.speeds = []
        # The counter as read last
        self.read = None
        self.begun = 0.
        self.looks = 0
        self.gone = 0
        self.frames = None
        self.took = .3

    @property
    def total(self):
        return len(self.planner.seeds)

    def look(self):
        """The next picture: her place, the counter where it can change."""
        ui, before = self.ui, self.clock()
        if next(self.frames, self) is self:
            raise Over('no time left')
        self.looks += 1
        ui.device.stuck_record_clear()
        image = ui.device.image
        now = self.clock()
        self.took += .3 * (min(now - before, 1.) - self.took)
        if self.looks % 6 == 0 or self.gone:
            if ui.appear(POPUP_CONFIRM):
                raise Over('a question on the screen')
            self.gone = 0 if ui.appear(CHICK_FLIGHT) else self.gone + 1
            if self.gone >= 3:
                if self._had_all(now):
                    self.left, self.count = 0, self.total
                raise Over('the round is over')
        fix = ui.minimap.update(image, rotation=False)
        if fix.position is not None and fix.local and fix.plane == self.spec.plane and self.steady(fix):
            taken = getattr(ui.device, 'frame_time', None)
            old, before = self.motion.place, self.motion.time
            self.motion.fix(fix.position, taken if isinstance(taken, float) else now - .1)
            self.compass.read(fix.camera)
            self._went(old, before)
            self._climbed(before)
            view = self.compass.best
            if view is None and self.looks >= PATIENT:
                view = self.compass.last
            if view is not None:
                ui.joystick.camera = view
            way = [fix.position] * 2 if old is None else self.motion.path(old, before)
            for a, b in zip(way, way[1:]):
                self._pass(a, b)
        fresh = [q for q, (gap, when) in self.near.items() if gap < 1.8 and now - when < 2.]
        if fresh or self.looks % 5 == 0:
            self._counted(self.read_score())

    def _had_all(self, now):
        """If the round ended with the last seed: it does before the counter shows it. Not by its clock"""
        # The button was missed on three looks
        late = LATE + self.motion.delay + 4 * self.took
        return now - self.begun < ROUND - 5 and all(
            q in self.near and self.near[q][0] < REACH + .3 and now - self.near[q][1] < late
            for q in range(self.total) if self.left >> q & 1)

    def _climbed(self, before):
        """How high she is now, by the way since the picture before."""
        now, place = self.motion.time, self.motion.place
        if before is None:
            self.feet.begin(place, STEP)
        elif now > before:
            while self.leaves and self.leaves[0][0] <= now:
                self.feet.tap(self.leaves.pop(0)[1])
            self.feet.fix(place, self.motion.way(before, now), now - before)
        self.height, self.sure = self.feet.height()

    def _went(self, old, before):
        """Checks the view by the way since the picture before."""
        now, here = self.motion.time, self.motion.place
        late = self.motion.delay
        held = [a for begun, a in self.sent if begun + late <= now]
        since = [a for begun, a in self.sent if before is not None and before < begun + late <= now]
        if old is None or not held or None in (held[-1 - len(since)] if len(held) > len(since) else None, *since):
            return
        angles = held[-1 - len(since):]
        far = (GLIDE if self.flying else RUN) * (now - before)
        gone = math.dist(old, here)
        if any(abs(angle_diff(a, angles[-1])) > 15 for a in angles) or not far or gone < .3:
            return
        view, speed = (bearing(old, here) - angles[-1]) % 360., gone / far
        if (not self.flying and far > 1.5 and self.compass.view is not None
                and abs(angle_diff(view, self.compass.view)) < Compass.WRONG):
            self.speeds.append(speed)
        if gone > 1. and speed > .7:
            self.compass.went(view, speed)

    def _pass(self, a, b):
        """How near the way since the last picture came to the seeds."""
        now = self.clock()
        for q, (x, z, y) in enumerate(self.planner.seeds):
            if not self.left >> q & 1:
                continue
            dx, dz = b[0] - a[0], b[1] - a[1]
            span = dx * dx + dz * dz
            t = 0. if span < 1e-6 else min(1., max(0., ((x - a[0]) * dx + (z - a[1]) * dz) / span))
            gap = math.dist((a[0] + t * dx, a[1] + t * dz, self.height + MIDDLE), (x, z, y))
            if gap < self.near.get(q, (99., 0.))[0] or gap < REACH:
                self.near[q] = min(gap, self.near.get(q, (99., 0.))[0]), now
            if gap < REACH:
                self.inside.setdefault(q, now)

    def _counted(self, count):
        last, self.read = self.read, count
        if count is None or not self.count < count <= self.total or count > self.count + ONCE and count != last:
            return
        now = self.clock()
        for _ in range(count - self.count):
            gap, q = self._which(now)
            self.booked.append([q, gap, [t[1:] for t in self.motion.track
                                         if t[0] > self.motion.time - LATE - self.motion.delay] or [self.motion.place]])
            self._took(q)
        self.count = count
        logger.info(f'T05 pl={self.spec.id}: {count}/{self.total} at {self.motion.place}, feet {self.height:.1f}')

    def _which(self, now):
        """
        The seed that counts now, and metres to it: the first of those she surely took lately, for the counter is late
        and shows them in turn. Else the nearest she passed, else the nearest to her now
        """
        left = [q for q in range(self.total) if self.left >> q & 1]
        late = LATE + self.motion.delay
        near = [(self.near[q][0], q) for q in left if q in self.near and now - self.near[q][1] < late]
        sure = [(self.inside[q], gap, q) for gap, q in near if gap < NEAR and q in self.inside]
        if sure:
            return min(sure)[1:]
        here = (*self.motion.place, self.height + MIDDLE)
        return min(near) if near else min((math.dist(here, self.planner.seeds[q]), q) for q in left)

    def _took(self, q):
        self.left &= ~(1 << q)
        self.near.pop(q, None)
        self.inside.pop(q, None)

    def _mixed_up(self):
        """
        She was at every seed that is left, or finds no way there, and none counts: one of them she took before, and
        another one was crossed out for it. 10104 12-25: she took one on the way down through a roof, one on the roof
        was crossed out, and she stood 68 s where nothing was any more. The most likely of them is there again.
        """
        left = [q for q in range(self.total) if self.left & ~self.planner.never & 1 << q]
        if min((self.tries[q] + self.blocked[q] for q in left), default=0) < TRIES:
            return
        swaps = []
        for q in left:
            if self.tries[q] < TRIES:
                continue
            for n, (other, gap, way) in enumerate(self.booked):
                beside = min(math.dist(p, self.planner.seeds[q][:2]) for p in way)
                if beside < ASTRAY:
                    swaps.append((beside - gap + AGAINST * (self.tries[other] - self.tries[q]), beside, q, n))
        if not swaps:
            return
        _, beside, q, n = min(swaps)
        other, self.booked[n][:2] = self.booked[n][0], (q, beside)
        logger.info(f'T05 pl={self.spec.id}: seed {q} is not here any more, seed {other} may still be there')
        self._took(q)
        self.left |= 1 << other
        # It is flown to once before the next swap
        self.tries[other] = min(self.tries[other], TRIES - 1)

    def wait(self, seconds):
        until = self.clock() + seconds
        while self.clock() < until:
            self.look()

    def stop(self, after=0.):
        # Who sends a touch waits as long as it takes
        then = self.clock() + max(after, 0.)
        self.ui.joystick.release(after=after)
        self.motion.push(then)
        self._note(then, None)

    def _note(self, when, angle):
        old = [s for s in self.sent if s[0] < when - KEPT]
        self.sent = [*old[-1:], *(s for s in self.sent if s[0] >= when - KEPT), (when, angle)]

    def go(self, angle, after=0.):
        """
        Args:
            angle: Bearing
            after: Seconds she goes on before as she does now, finer than a picture
        """
        joystick, then = self.ui.joystick, self.clock() + max(after, 0.)
        joystick.steer(angle, radius=40, after=after)
        self._note(then, (angle - joystick.camera) % 360.)
        self.motion.push(then, angle, GLIDE if self.flying else RUN)

    def tap(self):
        # In the world an attack lies where this button is: never without it
        while self.ui.appear(POPUP_CONFIRM) or not self.ui.appear(CHICK_FLIGHT):
            self.gone = max(self.gone, 1)
            self.look()
        logger.info(f'T05 pl={self.spec.id}: flight button at {self.motion.place}, feet {self.height:.1f}')
        self.ui.device.click(CHICK_FLIGHT)
        self.ui.device.click_record_remove(CHICK_FLIGHT)
        self.flying = not self.flying
        self.leaves.append((self.clock() + self.motion.delay, self.flying))
        if self.flying:
            self.up = self.clock()

    def follow(self, points):
        """
        Along a way without a stop between.

        Args:
            points: Of the step, see there

        Returns:
            bool: False if something is in the way or she is not in the air, or on the ground, as she should be
        """
        speed, corner = (GLIDE, TURN) if self.flying else (RUN, CORNER)
        since, furthest, best = self.clock(), 0, math.inf
        n = m = tried = 0
        stood, roamed = None, 0.
        self.beside = None
        while True:
            now = self.clock()
            if stood:
                roamed = max(roamed, math.dist(stood, self.motion.place))
            here = self.motion.at(now + self.motion.delay)
            if m > n:
                # The corners she was sent round already
                n = min(range(n, m + 1), key=lambda k: (round(self._beside(here, points, k), 1), -k))
            while n < len(points) - 1 and (math.dist(here, points[n][:2]) < corner or self._behind(here, points, n)):
                n += 1
            gap = math.dist(here, points[n][:2])
            last = n == len(points) - 1
            if last and (gap < THERE or self._behind(here, points, n)):
                self.stop()
                return True
            self.go(bearing(here, points[n][:2]))
            # Before the next picture she may be round some corners or at the end
            m, there, picture = n, now + gap / speed, now + 1.3 * self.took
            while m < len(points) - 1 and there < picture:
                a, b = points[m][:2], points[m + 1][:2]
                self.go(bearing(a, b), after=there - self.clock())
                m, there = m + 1, there + math.dist(a, b) / speed
            if m == len(points) - 1 and there < picture:
                self.stop(after=there - self.clock())
                self.look()
                return True
            self.look()
            if n > furthest or gap < best - .5:
                since, furthest, best = self.clock(), n, gap
            elif self.clock() - since > HELD + self.motion.delay:
                tried += 1
                stood = stood or self.motion.place
                # Not the corner she would be at by now, but the one ahead of where she is
                n = m = self._ahead(self.motion.place, points, max(n - AROUND, 0), n)
                logger.info(f'T05 pl={self.spec.id}: held at {self.motion.place} on the way to {points[n]}, {tried}')
                ahead = bearing(self.motion.place, points[n][:2])
                sides = [a for a in ((ahead + 80) % 360, (ahead - 80) % 360) if self._safe(a)]
                if sides and tried <= 2:
                    self.go(sides[(tried - 1) % len(sides)])
                    self.wait(ASIDE * tried)
                    since, best = self.clock() + AGAIN, math.inf
                    continue
                self.stop()
                self._block(points[n])
                shut = tried > 2 and roamed < SHUT and not self.flying
                if shut:
                    # Else she comes down again right there: the shortest way from the air
                    self.planner.ways.block(self.motion.place, self.height, radius=AROUND_HER)
                    self.planner.missed(self.motion.place, radius=AROUND_HER)
                self._loose(ahead, shut=shut)
                return False
            real = self.motion.speed()
            if real is not None and (real > FLYING + .4 and self.flying):
                self.stop()
                logger.info(f'T05 pl={self.spec.id}: {real:.1f} m/s, she is not in the air')
                self._landed()
                return False
            near = points[max(n - 1, 0):n + 2]
            if self._elsewhere(min(p[3] for p in near), max(p[4] for p in near)):
                self.stop()
                self._doubt(bearing(self.motion.place, points[n][:2]))
                return False

    def _elsewhere(self, low, high):
        """If her feet are over or under these heights for a while."""
        if self.sure < SURE or low - BESIDE < self.height < high + BESIDE:
            self.beside = None
            return False
        self.beside = self.beside or self.clock()
        if self.clock() - self.beside < STAYS:
            return False
        logger.info(f'T05 pl={self.spec.id}: feet {self.height:.1f} at {self.motion.place}, not {low:.1f}..{high:.1f}')
        return True

    def _doubt(self, angle):
        """
        Her feet are not at the height of the way. Where that comes back at one place the height is wrong, not the way:
        something held her against a step, and as long as she does not move no picture tells her floor (10101 in the
        simulator, 1.8 m taken to be 6.2: the same way 58 times). All floors count again, and she goes elsewhere.
        """
        now, place = self.clock(), self.motion.place
        self.odd = [*(o for o in self.odd if now - o[1] < 60 and math.dist(o[0], place) < 1.5), (place, now)]
        if len(self.odd) > 2:
            self.feet.search(place)
            self._loose(angle)

    def _ahead(self, here, points, n, m):
        """The next corner from where she stands, of some"""
        k = min(range(n, m + 1), key=lambda k: (round(self._beside(here, points, k), 1), k))
        return k + 1 if k < m and math.dist(here, points[k][:2]) < CORNER else k

    @staticmethod
    def _beside(here, points, n):
        """Metres to the way between a corner and the one before it."""
        (x, z), b = points[max(n - 1, 0)][:2], points[n][:2]
        dx, dz = b[0] - x, b[1] - z
        t = ((here[0] - x) * dx + (here[1] - z) * dz) / max(dx * dx + dz * dz, 1e-6)
        t = min(1., max(0., t))
        return math.dist(here, (x + t * dx, z + t * dz))

    @staticmethod
    def _behind(here, points, n):
        """If she is past a corner of the way."""
        if not n:
            return False
        a, b = points[n - 1][:2], points[n][:2]
        dx, dz = b[0] - a[0], b[1] - a[1]
        return (here[0] - b[0]) * dx + (here[1] - b[1]) * dz > 0 and math.dist(here, b) < 1.5

    def _safe(self, angle, metres=1.5):
        """If she does not fall when she goes some way to a side. In the air she never does"""
        if self.flying:
            return True
        turn, field = math.radians(angle), self.planner.field
        for far in (metres / 2, metres):
            x, z = self.motion.place[0] + far * math.sin(turn), self.motion.place[1] + far * math.cos(turn)
            floor = field.floor((x, z), self.height)
            if floor is None or floor < self.height - 1.:
                return False
        return True

    def _loose(self, angle, up=False, shut=False):
        """
        Held again at the same place: away from there, another side each time, and up in between.

        Args:
            angle: Where she was pushed
            up: If no way leads out on foot: up at once
            shut: If she went to no side at all: up before the next try on foot. 20010 12-26: for a minute she was held
                in every direction right where the round began
        """
        now, place = self.clock(), self.motion.place
        self.held = [*(h for h in self.held if now - h[1] < 60 and math.dist(h[0], place) < 1.5), (place, now)]
        again = len(self.held) - 1
        if not again and not shut:
            return
        if up or shut or again % 2 == 0:
            self.tap()
            self.wait(LIFT_TIME)
            return
        sides = [(angle + turn) % 360 for turn in (130, -130, 180)]
        sides = [a for a in sides if self._safe(a)] or sides
        self.go(sides[again // 2 % len(sides)])
        self.wait(.7)
        self.stop()
        self.wait(self.motion.delay)

    def _landed(self):
        """Her leaves are folded without a tap."""
        self.flying = False
        self.leaves = []
        self.feet.tap(False)

    def _block(self, towards):
        """Something stands there that is not in the data."""
        x, z = self.motion.place
        gap = max(math.dist((x, z), towards[:2]), .1)
        ahead = x + (towards[0] - x) * .7 / gap, z + (towards[1] - z) * .7 / gap
        self.planner.ways.block(ahead, self.height, radius=.6)

    def _arrive(self, spot):
        """
        A lift near there ended under a roof. The last metre to a take-off is timed by the clock: where something held
        her she took off beside it, under the same roof again and again (20011 12-26, for the rest of the round).

        Args:
            spot: Of the take-off, as a corner of a way

        Returns:
            bool: If the pictures show her there. Else the straight way is taken to be blocked
        """
        for _ in range(3):
            self.wait(self.motion.delay)
            if math.dist(self.motion.place, spot[:2]) < AT:
                return True
            if not self.follow((spot,)):
                return False
        logger.info(f'T05 pl={self.spec.id}: does not get from {self.motion.place} to the take-off at {spot[:2]}')
        self._block(spot)
        self._loose(bearing(self.motion.place, spot[:2]))
        return False

    def do(self, step):
        """
        Returns:
            bool: If it went as planned
        """
        if step.how in ('run', 'glide'):
            return self.follow(step.points)
        if step.how == 'lift':
            if any(math.dist(self.motion.place, p) < AROUND_HER for p in self.bumped) \
                    and not self._arrive(step.points[0]):
                return False
            self.wait(.15)
            seconds = LIFT_TIME
        else:
            seconds = max(0., self.height - step.height) / DROP + LAND
        self.tap()
        begun = self.clock()
        while self.clock() - begun < seconds:
            self.look()
            self._pass(self.motion.place, self.motion.place)
        if self.sure > SURE and abs(self.height - step.height) > BESIDE:
            # The picture may be late
            self.wait(self.motion.delay)
        if self.sure > SURE and abs(self.height - step.height) > BESIDE:
            logger.info(f'T05 pl={self.spec.id}: feet {self.height:.1f} after the {step.how}, not {step.height:.1f}')
            if step.how == 'fold':
                self.planner.missed(self.motion.place, step.points[0][:2])
            else:
                self.bumped.append(self.motion.place)
            return False
        return True

    def _near_all(self, seeds):
        """If she was near enough to all of these seeds that did not count yet."""
        return all(self.near.get(q, (99., 0.))[0] < NEAR for q in range(self.total) if self.left & seeds & 1 << q)

    def missed(self, expected):
        """The seeds that did not count, once the counter had its time."""
        begun = self.clock()
        while self.left & expected and self.clock() - begun < LATE:
            self.look()
        return self.left & expected

    def fly(self, frames):
        """
        Args:
            frames: The pictures, until the round is over

        Returns:
            int: Seeds counted
        """
        self.frames, way = iter(frames), None
        self.begun = self.clock()
        try:
            # Sent the wrong way in the first second she ran into the rocks (10106)
            while self.motion.place is None or self.compass.best is None and self.looks < PATIENT:
                self.look()
            while self.left:
                if way is None:
                    way = self.plan()
                    if way is None:
                        self.wait(.3)
                        continue
                self.look()
                steps, way = self.planner.steps(way), None
                passed = []
                for step, seeds in steps:
                    if not self.do(step):
                        break
                    passed.append((self.clock(), seeds))
                    # What she was not near to, and what she should have by now: later it is a long way back
                    if self.left & seeds and (step.how in ('lift', 'fold') or not self._near_all(seeds)):
                        if self.missed(seeds):
                            break
                    elif any(self.left & s and self.clock() - when > LATE for when, s in passed):
                        break
            self.wait(1.)
        except Over as e:
            logger.info(f'T05 pl={self.spec.id}: {e}, {self.count}/{self.total}')
        finally:
            self.ui.joystick.release()
        if self.speeds:
            tenth, half, most = np.percentile(self.speeds, (10, 50, 90))
            logger.info(f'T05 pl={self.spec.id}: {tenth:.2f} {half:.2f} {most:.2f} of the speed expected in '
                        f'{len(self.speeds)} looks, a push shows after {self.motion.delay:.2f}s')
        return self.count

    def plan(self):
        begun = self.clock()
        if self.flying and begun - self.up > FLIGHT + 6:
            self._landed()
        node = self.planner.start(self.motion.place, self.height, self.flying)
        for q, (_, when) in list(self.near.items()):
            # As long as she stands at a seed the last time is now
            if begun - self.inside.get(q, when) > LATE:
                if q in self.inside:
                    self.tries[q] += 1
                    self.planner.closer(q)
                self.near.pop(q)
                self.inside.pop(q, None)
        self._mixed_up()
        left = [q for q in range(self.total) if self.left >> q & 1]
        # What does not count again and again comes last. She never gets to one without a way from the start
        few = min((self.tries[q] for q in left if not self.planner.never >> q & 1), default=0) + 2
        left = sum(1 << q for q in left if self.tries[q] <= few)
        way = None if node is None else self.planner.search(node, left, beam=2, aloft=begun - self.up)
        if way is not None and way.left & ~self.planner.never:
            # The two best of each step end where she does not come out any more (20010, the last but one)
            way = min(way, self.planner.search(node, left, beam=WIDE, aloft=begun - self.up),
                      key=lambda w: (w.left.bit_count(), w.time))
        if node is not None and (way is None or not way.steps):
            way = self.planner.beyond(node, left)
        if way is None or not way.steps:
            logger.warning(f'T05 pl={self.spec.id}: no way from {self.motion.place}, feet {self.height:.1f}')
            if not self.left & ~self.planner.never:
                # None from the start either (20010: one of 26). The round ends by its clock
                self.stop()
                self.wait(1.)
                return None
            # Else one she cannot get to keeps the others from being swapped
            for q in range(self.total):
                self.blocked[q] += self.left >> q & 1
            # What was blocked may have been a mistake, and so may the floor she is thought to be on
            self.planner.reopen()
            self.feet.search(self.motion.place)
            self._loose(0., up=True)
            return None
        logger.info(f'T05 pl={self.spec.id}: a new way from {self.motion.place}, feet {self.height:.1f}: '
                    f'{way.time:.0f}s for {(left & ~way.left).bit_count()} seeds, '
                    f'found in {self.clock() - begun:.1f}s')
        return way
