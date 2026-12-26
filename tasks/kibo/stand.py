"""
Where to stand for a star-link at a camp with kibo that attack by themselves: outside their alarm, with free sight.

A kibo of this sort grows alert within `alert` metres of it on every side (weakAlertAngle 360, so from behind is no
better) and attacks after 7 s there, within half of it after 2 s; it walks about its place meanwhile. From both together
on nothing notices her. Live 12-25: she landed 0.7 to 7.4 m from seven such camps, and star-link mode stayed shut.
"""
import math
from functools import cache
from typing import NamedTuple

from tasks.kibo.keywords import KiboSource
from tasks.kibo.keywords.pack import PACKS
from tasks.kibo.target import camp_fights
from tasks.map.resource.const import CAMERA_BACK
from tasks.map.route.walk import STEEP, WATER

# Star-link locks and hits from this far as well as from close by (logs of December: 11 of 15 tries at 12 to 16 m had a
# lock, 15 hits and 4 misses), and further out it is known to reach 25 m
STAND_MORE = (0., 2., 4.)
STAND_TURN = 15
# Camps this close to a spot are the ones it is for
SAME_CAMP = 10.
# The attackers of other camps count within this distance
OTHER_CAMPS = 40.
# Metres of height between her and the camp at most: she aims about level, and the plate has to be on the screen
STAND_HEIGHT = 5.
# Height of her eyes and of what she looks at over the ground, metres, and the steps in which the ground between is read
EYES = 1.5
KIBO_BODY = 1.
SIGHT_STEP = 2.
# Metres of a step back from a fight, 0.8 s at a run
STEP_METRES = 5.
# Metres from her back to the camera
CAMERA_BOOM = CAMERA_BACK
# Degrees up to a plate the level view still shows well: its picture ends at 17
LEVEL_UP = 10.


class Attackers(NamedTuple):
    x: float
    z: float
    # Metres from the middle of the camp from which on none of them notices her
    outside: float


class Stand(NamedTuple):
    position: tuple
    # The middle of the camp she looks at, and metres to it
    camp: tuple
    metres: float
    # Of the ground here, None if not known
    height: float = None
    # Of a camp high above the ground (high.py): metres it is above the ground here, None for every other camp
    rise: float = None
    # And if nothing solid is known to stand between
    free: bool = True

    @property
    def bearing(self):
        """
        Returns:
            float: World bearing of the camp from here
        """
        return math.degrees(math.atan2(self.camp[0] - self.position[0], self.camp[1] - self.position[1])) % 360

    @property
    def up(self):
        """
        Returns:
            float: Degrees from the camera up to the plate of a kibo of the camp
        """
        return math.degrees(math.atan2(self.rise or 0., self.metres + CAMERA_BOOM))

    @property
    def is_over(self):
        """
        Returns:
            bool: If the camp is above the picture of the level view
        """
        return self.up > LEVEL_UP


def outside_metres(group):
    """
    Args:
        group (int): world_enemy_group of a camp

    Returns:
        float: Metres from its middle from which on none of its kibo notices her, 0 if none attacks by itself
    """
    return max((alert + patrol for _, _, _, alert, patrol in PACKS.get(group, ()) if alert), default=0.)


@cache
def attackers():
    """
    Returns:
        dict[int, list[Attackers]]: Plane -> the camps with kibo that attack by themselves, at some hour or until or
            after 群星的试炼·一 is enough
    """
    out = {}
    for source in KiboSource.instances.values():
        for fight in camp_fights(source):
            if metres := outside_metres(fight.group):
                rows = out.setdefault(fight.plane, {})
                place = fight.x, fight.z
                rows[place] = max(metres, rows.get(place, 0.))
    return {plane: sorted(Attackers(*place, metres) for place, metres in rows.items()) for plane, rows in out.items()}


def attackers_near(plane, position, metres=SAME_CAMP):
    """
    Returns:
        list[Attackers]: Within `metres` of a position, the nearest first
    """
    rows = [(math.dist(row[:2], position), row) for row in attackers().get(plane, ())]
    return [row for far, row in sorted(rows) if far <= metres]


def is_dry(walk, point):
    """
    Returns:
        bool: If she can stand there: ground, no water and no obstacle
    """
    i, j = walk.cell_of(*point)
    return walk.contains(i, j) and walk.classes[j, i] != WATER and not math.isinf(walk.cost[j, i])


def is_step_free(walk, here, bearing):
    """
    Returns:
        bool: If the STEP_METRES from `here` towards a world bearing are ground to stand on, without a cliff
    """
    for metres in (STEP_METRES / 3, STEP_METRES * 2 / 3, STEP_METRES):
        point = (here[0] + metres * math.sin(math.radians(bearing)), here[1] + metres * math.cos(math.radians(bearing)))
        i, j = walk.cell_of(*point)
        if not is_dry(walk, point) or walk.classes[j, i] == STEEP:
            return False
    return True


def ground_heights(walk, point):
    """
    Returns:
        list[float]: Of the walk mesh there, one of each layer, empty where it is not known
    """
    mesh = walk.mesh
    if mesh is None:
        return []
    heights = (mesh.height(triangle, point) for triangle in mesh.candidates(point))
    return [height for height in heights if height is not None]


def is_sight_free(walk, a, b, height_a, height_b):
    """
    Args:
        walk (WalkGrid):
        a, b (tuple[float, float]): Where she stands, and the camp
        height_a, height_b (float | None): Of the ground there

    Returns:
        bool: If nothing solid is known to stand between: no blocked cell, and the ground does not rise into the view
    """
    if walk.line(a, b).is_blocked:
        return False
    if height_a is None or height_b is None:
        return True
    steps = max(int(math.dist(a, b) / SIGHT_STEP), 1)
    for k in range(1, steps):
        share = k / steps
        point = (a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share)
        view = height_a + EYES + (height_b + KIBO_BODY - height_a - EYES) * share
        # Of several layers the one she looks along, a roof over it or a cave below it is not in the way
        ground = min(ground_heights(walk, point), key=lambda h: abs(h - view + EYES), default=None)
        if ground is not None and ground > view:
            return False
    return True


def camp_stand(walk, plane, position, height=None, start=None):
    """
    Args:
        walk (WalkGrid | None): Of the plane
        plane (int):
        position (tuple[float, float]): A camp
        height (float | None): Of its ground
        start (tuple[float, float] | None): Where she comes from, the nearest side is taken

    Returns:
        Stand | None: None if nobody attacks by itself there, or if there is no such place
    """
    near = attackers_near(plane, position)
    if not near or walk is None:
        return None
    camp = near[0]
    others = attackers_near(plane, position, metres=OTHER_CAMPS)
    if height is None:
        height = next(iter(ground_heights(walk, camp[:2])), None)
    best = None
    for more in STAND_MORE:
        for turn in range(0, 360, STAND_TURN):
            far = camp.outside + more
            point = (camp.x + far * math.sin(math.radians(turn)), camp.z + far * math.cos(math.radians(turn)))
            if any(math.dist(point, row[:2]) < row.outside - 0.1 for row in others):
                continue
            here = min(ground_heights(walk, point), key=lambda h: abs(h - height), default=None) \
                if height is not None else None
            if height is not None and (here is None or abs(here - height) > STAND_HEIGHT):
                continue
            # Over water she sees well, but she does not stand in it: some camps are in a lake
            if not is_dry(walk, point) or not is_sight_free(walk, point, camp[:2], here, height):
                continue
            # Of two on the same way the nearer one to the camp
            worth = (math.dist(point, start) if start is not None else 0.) + 2 * more
            if best is None or worth < best[0]:
                best = worth, Stand((round(point[0], 1), round(point[1], 1)), tuple(camp[:2]), far, here)
    return best[1] if best is not None else None
