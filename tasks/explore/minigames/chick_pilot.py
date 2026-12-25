"""
T05 变身菜鸡: flies the way chick_plan finds.

She never waits for the seed counter: it is read while she goes on, and what did not count stays in the plan. The plan
is made again from where she stands when a seed was missed, something is in the way, or she is not on the floor she
should be on.
"""
import math
import time

from alasio.logger import logger

from assets.base.popup.asset import POPUP_CONFIRM
from assets.explore.chick.asset import CHICK_FLIGHT
from tasks.explore.minigames.chick_feet import Feet
from tasks.explore.minigames.chick_field import STEP
from tasks.explore.minigames.chick_plan import DROP, FLIGHT, GLIDE, LAND, LIFT, LIFT_TIME, MIDDLE, REACH, RUN
from tasks.map.control.waypoint import GotoController
from tasks.map.resource.resource import angle_diff, bearing

# Seconds from an input until it shows in the picture
DELAY = .3
# Metres to a corner of the way at which she turns, on the ground and in the air, and to the end of it at which she is
# there
CORNER, TURN, THERE = .5, .25, .45
# Metres a second between hers in the air and on the ground
FLYING = 4.
# Seconds without a metre before something is in the way
HELD = 1.
# Seconds aside and forward again where something is in the way: around most things without a new plan
ASIDE, AGAIN = .25, .3
# Seconds the counter may be late, and metres to a seed that will count
LATE, NEAR = 1.2, .9
# Seconds of a round, and seeds counted at once that are believed without a second reading
ROUND, ONCE = 150., 3
# Metres her feet may be over or under the way, how likely they have to be there, and for how many seconds, until she is
# taken to be on another floor
BESIDE, SURE, STAYS = .9, .8, .7


class Motion:
    """Her place from the last picture and the pushes on their way."""

    def __init__(self):
        self.place = self.time = None
        self.pushes = [(-math.inf, 0., 0.)]
        self.track = []

    def push(self, now, angle=None, speed=0.):
        """A push towards a bearing as sent, None for the stick let go"""
        turn = math.radians(angle or 0.)
        x, z = (0., 0.) if angle is None else (speed * math.sin(turn), speed * math.cos(turn))
        self.pushes = [*self.pushes[-12:], (now + DELAY, x, z)]

    def fix(self, place, taken):
        if self.time is not None and taken <= self.time:
            return
        self.place, self.time = place, taken
        self.track = [*self.track[-12:], (taken, *place)]

    def at(self, when):
        """Where she is at a time, if nothing is in her way."""
        x, z = self.place
        for (begun, vx, vz), end in zip(self.pushes, [p[0] for p in self.pushes[1:]] + [math.inf]):
            seconds = min(end, when) - max(begun, self.time)
            if seconds > 0:
                x, z = x + vx * seconds, z + vz * seconds
        return x, z

    def way(self, begin, end):
        """Metres the stick pushed her between two times of pictures, (x, z)"""
        x = z = 0.
        for (begun, vx, vz), until in zip(self.pushes, [p[0] for p in self.pushes[1:]] + [math.inf]):
            seconds = max(0., min(end, until) - max(begun, begin))
            x, z = x + vx * seconds, z + vz * seconds
        return x, z

    def pushed(self, since):
        """If the stick was held without a break in the time of the pictures since then."""
        return not any(vx == vz == 0. and end > since and begun < self.time for (begun, vx, vz), end in
                       zip(self.pushes, [p[0] for p in self.pushes[1:]] + [math.inf]))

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

    def went(self, view):
        """The view by her way since the last picture"""
        if self.view is None or abs(angle_diff(view, self.view)) < self.WRONG:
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
        # The angles of the stick as they show in the pictures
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
        # How often she was at a seed that did not count
        self.tries = [0] * len(planner.seeds)
        # Where and when something was in her way
        self.held = []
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
            view = self.compass.view if self.compass.view is not None else self.compass.last
            if view is not None:
                ui.joystick.camera = view
            self._pass(old or fix.position, fix.position)
        fresh = [q for q, (gap, when) in self.near.items() if gap < 1.8 and now - when < 2.]
        if fresh or self.looks % 5 == 0:
            self._counted(self.read_score())

    def _had_all(self, now):
        """If the round ended with the last seed: it does before the counter shows it. Not by its clock"""
        # The button was missed on three looks
        late = LATE + DELAY + 4 * self.took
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
        held = [a for begun, a in self.sent if begun <= now]
        since = [a for begun, a in self.sent if before is not None and before < begun <= now]
        if old is None or not held or None in (held[-1 - len(since)] if len(held) > len(since) else None, *since):
            return
        angles = held[-1 - len(since):]
        far = (GLIDE if self.flying else RUN) * (now - before)
        if any(abs(angle_diff(a, angles[-1])) > 15 for a in angles) or not .7 * far < math.dist(old, here) > 1.:
            return
        self.compass.went((bearing(old, here) - angles[-1]) % 360.)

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

    def _counted(self, count):
        last, self.read = self.read, count
        if count is None or not self.count < count <= self.total or count > self.count + ONCE and count != last:
            return
        now = self.clock()
        for _ in range(count - self.count):
            # The nearest she passed lately, else the nearest to her now
            left = [q for q in range(self.total) if self.left >> q & 1]
            near = [(self.near[q][0], q) for q in left if q in self.near and now - self.near[q][1] < LATE + DELAY]
            here = (*self.motion.place, self.height + MIDDLE)
            self._took(min(near)[1] if near else min(left, key=lambda q: math.dist(here, self.planner.seeds[q])))
        self.count = count
        logger.info(f'T05 pl={self.spec.id}: {count}/{self.total} at {self.motion.place}, feet {self.height:.1f}')

    def _took(self, q):
        self.left &= ~(1 << q)
        self.near.pop(q, None)

    def wait(self, seconds):
        until = self.clock() + seconds
        while self.clock() < until:
            self.look()

    def stop(self, after=0.):
        self.ui.joystick.release(after=after)
        self.motion.push(self.clock() + after)
        self.sent = [*self.sent[-20:], (self.clock() + after + DELAY, None)]

    def go(self, angle):
        joystick = self.ui.joystick
        joystick.steer(angle, radius=40)
        self.sent = [*self.sent[-20:], (self.clock() + DELAY, (angle - joystick.camera) % 360.)]
        self.motion.push(self.clock(), angle, GLIDE if self.flying else RUN)

    def tap(self):
        # In the world an attack lies where this button is: never without it
        while self.ui.appear(POPUP_CONFIRM) or not self.ui.appear(CHICK_FLIGHT):
            self.gone = max(self.gone, 1)
            self.look()
        logger.info(f'T05 pl={self.spec.id}: flight button at {self.motion.place}, feet {self.height:.1f}')
        self.ui.device.click(CHICK_FLIGHT)
        self.ui.device.click_record_remove(CHICK_FLIGHT)
        self.flying = not self.flying
        self.leaves.append((self.clock() + DELAY, self.flying))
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
        n = tried = 0
        self.beside = None
        while True:
            now = self.clock()
            here = self.motion.at(now + DELAY)
            while n < len(points) - 1 and (math.dist(here, points[n][:2]) < corner or self._behind(here, points, n)):
                n += 1
            gap = math.dist(here, points[n][:2])
            last = n == len(points) - 1
            if last and (gap < THERE or self._behind(here, points, n)):
                self.stop()
                return True
            self.go(bearing(here, points[n][:2]))
            if last and gap / speed < 1.3 * self.took:
                self.stop(after=gap / speed)
                self.look()
                return True
            self.look()
            if n > furthest or gap < best - .5:
                since, furthest, best = self.clock(), n, gap
            elif self.clock() - since > HELD + DELAY:
                tried += 1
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
                self._loose(ahead)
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

    def _loose(self, angle, up=False):
        """
        Held again at the same place: away from there, another side each time, and up in between.

        Args:
            angle: Where she was pushed
            up: If no way leads out on foot: up at once
        """
        now, place = self.clock(), self.motion.place
        self.held = [*(h for h in self.held if now - h[1] < 60 and math.dist(h[0], place) < 1.5), (place, now)]
        again = len(self.held) - 1
        if not again:
            return
        if up or again % 2 == 0:
            self.tap()
            self.wait(LIFT_TIME)
            return
        sides = [(angle + turn) % 360 for turn in (130, -130, 180)]
        sides = [a for a in sides if self._safe(a)] or sides
        self.go(sides[again // 2 % len(sides)])
        self.wait(.7)
        self.stop()
        self.wait(DELAY)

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

    def do(self, step):
        """
        Returns:
            bool: If it went as planned
        """
        if step.how in ('run', 'glide'):
            return self.follow(step.points)
        if step.how == 'lift':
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
            self.wait(DELAY)
        if self.sure > SURE and abs(self.height - step.height) > BESIDE:
            logger.info(f'T05 pl={self.spec.id}: feet {self.height:.1f} after the {step.how}, not {step.height:.1f}')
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
            while self.motion.place is None:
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
        return self.count

    def plan(self):
        begun = self.clock()
        if self.flying and begun - self.up > FLIGHT + 6:
            self._landed()
        node = self.planner.start(self.motion.place, self.height, self.flying)
        for q, (gap, when) in list(self.near.items()):
            if begun - when > LATE:
                if gap < REACH:
                    self.tries[q] += 1
                    self.planner.closer(q)
                del self.near[q]
        left = [q for q in range(self.total) if self.left >> q & 1]
        # What does not count again and again comes last
        few = min(self.tries[q] for q in left) + 2
        left = sum(1 << q for q in left if self.tries[q] <= few)
        way = None if node is None else self.planner.search(node, left, beam=2, aloft=begun - self.up)
        if way is None or not way.steps:
            logger.warning(f'T05 pl={self.spec.id}: no way from {self.motion.place}, feet {self.height:.1f}')
            # What was blocked may have been a mistake, and so may the floor she is thought to be on
            if self.planner.ways.changed:
                self.planner.ways.unblock()
            self.feet.search(self.motion.place)
            self._loose(0., up=True)
            return None
        logger.info(f'T05 pl={self.spec.id}: a new way from {self.motion.place}, feet {self.height:.1f}: '
                    f'{way.time:.0f}s for {(left & ~way.left).bit_count()} seeds, '
                    f'found in {self.clock() - begun:.1f}s')
        return way
