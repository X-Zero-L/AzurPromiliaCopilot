"""
Plays the T05 courses without the game: the pilot of tasks/explore/minigames/chick_pilot.py against a chick on the
same floors, with late pictures, a minimap that is a little off and things in the way the data does not know.

    python -m tests.explore.chick_sim 10104 --look .3 --rounds 10
"""
import argparse
import logging
import math
import random
import time
from types import SimpleNamespace

from tasks.explore.minigames.chick_field import BODY, STEP
from tasks.explore.minigames.chick_pilot import Pilot
from tasks.explore.minigames.chick_plan import MOVES, planner
from tasks.explore.minigames.data import minigame_spec
from tasks.map.control.waypoint import GotoController

TICK = .02


class Chick:
    """
    The round itself. Heights are metres over the challenge.

    Args:
        things: (x, z, radius[, height of its foot]) of what stands there and is not in the data, 2.5 m high
    """

    def __init__(self, planner, start, look=.3, late=.3, noise=.12, seconds=150., things=(), seed=0,
                 run=5.7, glide=2.5, lift=7., reach=1.2):
        self.planner, self.ways, self.field = planner, planner.ways, planner.field
        self.tables = [t.copy() for t in self.ways.next]
        self.air = {}
        self.random = random.Random(seed)
        self.look, self.late, self.noise, self.seconds, self.things = look, late, noise, seconds, things
        self.run, self.glide, self.lift, self.reach = run, glide, lift, reach
        self.now = 0.
        self.x, self.z = start
        self.node = self.ways.node(start, .5)
        self.y = self.ways.height(self.node)
        self.level, self.up = None, 0.
        self.stick = self.wish = (0., 0.)
        self.inputs = []
        self.left = set(range(len(planner.seeds)))
        self.taken = []
        self.track = []
        self.pictures = []

    def send(self, what, *values, after=0.):
        self.inputs.append((self.now + after + self.late, what, values))

    def step(self):
        self.now += TICK
        for one in [i for i in self.inputs if i[0] <= self.now]:
            self.inputs.remove(one)
            if one[1] == 'stick':
                self.stick = one[2]
            elif self.level is None:
                self.level, self.up = self.y + self.lift, self.now
            else:
                self.level = None
        if self.level is not None and self.now - self.up > 36.:
            self.level = None
        speed = self.run if self.level is None else self.glide
        dx, dz = (v * speed * TICK for v in self.stick)
        if dx or dz:
            for a, b in ((dx, dz), (dx, 0.), (0., dz)):
                if (a or b) and self.move(self.x + a, self.z + b):
                    break
        if self.level is not None:
            roof = self.field.ceiling((self.x, self.z), self.y)
            self.y = max(self.y, min(self.level, self.y + 3.5 * TICK, math.inf if roof is None else roof - BODY))
        else:
            floor = self.field.floor((self.x, self.z), self.y)
            if floor is not None:
                self.y = max(floor, self.y - 8. * TICK) if floor < self.y else floor
                self.node = self.ways.node((self.x, self.z), self.y)
        for q in list(self.left):
            x, z, y = self.planner.seeds[q]
            if math.dist((x, z, y), (self.x, self.z, self.y + .6)) < self.reach:
                self.left.discard(q)
                self.taken.append((self.now, q))

    def move(self, x, z):
        for thing in self.things:
            gap = math.dist((x, z), thing[:2])
            # Where she came down on it she gets off
            if (gap < thing[2] and gap < math.dist((self.x, self.z), thing[:2])
                    and (len(thing) < 4 or -1. < self.y - thing[3] < 2.5)):
                return False
        old, new = self.field.cell((self.x, self.z)), self.field.cell((x, z))
        if old != new:
            if self.level is not None:
                key = round(self.y * 4)
                if key not in self.air:
                    self.air[key] = self.field.air(self.y)
                if not self.air[key][new] and self.air[key][old]:
                    return False
            else:
                floor, roof = self.field.floor((x, z), self.y), self.field.ceiling((x, z), self.y)
                if floor is None or roof < self.y + BODY - .2:
                    return False
                if floor > self.y - STEP and self.y - self.ways.height(self.node) < .5:
                    way = MOVES.index((new[0] - old[0], new[1] - old[1]))
                    if self.tables[way][self.node] < 0:
                        return False
        self.x, self.z = x, z
        return True


class Screen:
    """What the pilot has of the game: pictures, the minimap, the stick and the button"""

    def __init__(self, chick, view=30.):
        self.chick, self.view = chick, view
        self.device = self.minimap = self.joystick = self
        self.image = None
        self.camera = 0.
        self.seen = [(0., chick.x, chick.z, 0)]
        self.frame_time = 0.

    def frames(self):
        chick = self.chick
        while chick.now < chick.seconds and chick.left:
            until = chick.now + chick.look * chick.random.uniform(.8, 1.3)
            while chick.now < until:
                chick.step()
                self.seen.append((chick.now, chick.x, chick.z, len(chick.taken)))
            chick.track.append((round(chick.now, 2), chick.x, chick.z, chick.y))
            self.frame_time = chick.now - .1
            self.shown = self.at(self.frame_time)
            yield self.image

    def at(self, when):
        return self.seen[max(0, len(self.seen) - 1 - round((self.chick.now - when) / TICK))]

    def score(self):
        return self.at(self.frame_time - .3)[3]

    def update(self, image, rotation=True):
        r, n = self.chick.random, self.chick.noise
        _, x, z, _ = self.shown
        # The cone reads 3 degrees off the view, and now and then something beside it is read for it
        cone = r.uniform(0, 360) if r.random() < .03 else self.view - GotoController.CONE_OFFSET + r.gauss(0, 2)
        return SimpleNamespace(position=(x + r.gauss(0, n), z + r.gauss(0, n)), local=True, plane=self.plane,
                               camera=cone % 360.)

    def steer(self, angle, radius=40):
        off = math.radians(angle - self.camera + self.view + self.chick.random.gauss(0, 2))
        self.chick.send('stick', math.sin(off), math.cos(off))

    def release(self, after=0.):
        self.chick.send('stick', 0., 0., after=after)

    def click(self, button):
        self.chick.send('tap')

    def click_record_remove(self, button):
        pass

    def stuck_record_clear(self):
        pass

    def appear(self, button, **kwargs):
        return button.name == 'CHICK_FLIGHT'


def play(plan, spec, plan_time=0., screen=Screen, **kwargs):
    """
    Returns:
        tuple[int, float, Chick]: Seeds, seconds, the round
    """
    chick = Chick(plan, spec.pos[:2], **kwargs)
    ui = screen(chick)
    ui.plane = spec.plane

    def clock():
        return chick.now

    pilot = Pilot(ui, spec, plan, ui.score, lambda fix: True, clock)
    first = pilot.plan

    def timed():
        # The search takes its time in the game too
        begun = time.perf_counter()
        out = first()
        until = chick.now + (time.perf_counter() - begun) * plan_time
        while chick.now < until:
            chick.step()
            ui.seen.append((chick.now, chick.x, chick.z, len(chick.taken)))
        return out

    pilot.plan = timed
    pilot.fly(ui.frames())
    plan.ways.unblock()
    return len(chick.taken), chick.taken[-1][0] if chick.taken else 0., chick


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ids', type=int, nargs='+')
    parser.add_argument('--rounds', type=int, default=5)
    parser.add_argument('--look', type=float, default=.3)
    parser.add_argument('--things', type=int, default=0, help='things on the way the data does not know')
    parser.add_argument('--slow', type=float, default=1., help='seconds a search takes for each it takes here')
    parser.add_argument('--log', action='store_true')
    for name, value in (('late', .3), ('noise', .12), ('run', 5.7), ('glide', 2.5), ('lift', 7.), ('reach', 1.2)):
        parser.add_argument('--' + name, type=float, default=value)
    args = parser.parse_args()
    if not args.log:
        logging.disable(logging.CRITICAL)
    for pl in args.ids:
        spec = minigame_spec(pl)
        plan = planner(spec)
        begun = time.perf_counter()
        way = plan.first(spec.pos[:2])
        total = len(plan.seeds)
        took = time.perf_counter() - begun
        print(f'{pl}: planned {total - way.left.bit_count()}/{total} in {way.time:.1f}s, found in {took:.1f}s')
        spots = [p for step, _ in plan.steps(way) if step.how == 'run' for p in step.points[:-1]]
        for n in range(args.rounds):
            picked = random.Random(n).sample(spots, min(args.things, len(spots)))
            things = [(x, z, .5, y) for x, z, y, *_ in picked if math.dist((x, z), spec.pos[:2]) > 2]
            world = {k: getattr(args, k) for k in ('look', 'late', 'noise', 'run', 'glide', 'lift', 'reach')}
            got, seconds, chick = play(plan, spec, plan_time=args.slow, things=things, seed=n, **world)
            print(f'{pl} round {n}: {got}/{total} at {seconds:.1f}s, left {sorted(chick.left)}', flush=True)


if __name__ == '__main__':
    main()
