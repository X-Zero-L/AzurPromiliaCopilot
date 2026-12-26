"""How far the floor goes from where she stands, for a short run that no route planned."""
import math

from tasks.map.route.navmesh import WATER_TAG

# Metres between two samples, and how much higher or lower the floor may be at the next one
STEP = .5
RISE = .5
# Metres without floor a run may cross: the mesh has such holes under a chest, a rock or a bush. The floor behind one
# may differ by SLOPE metres a metre more
GAP = 2.5
SLOPE = .35
# Metres the first floor may be from the height she is known at, that was taken up to 3.5 m from here
START = 1.5
# Metres to both sides of the run that need the floor as well: a place on the map is a metre off, a view some degrees
SIDE = .8


def _dry(mesh, point):
    return [float(mesh.height(t, point)) for t in mesh.candidates(point)
            if mesh.contains(t, point) and mesh.tags[t] != WATER_TAG]


def floor_ahead(mesh, start, heading, metres, height=None):
    """
    Args:
        mesh (NavMesh): With heights and tags
        start (tuple[float, float]): (x, z) where she stands
        heading (float): World bearing of the run, degrees
        metres (float): Of the run
        height (float | None): Hers, None if not known: then the floor has to be the only one there

    Returns:
        float: Metres to the last place on the same dry floor, no edge, water or wall before it
    """
    turn = math.radians(heading)
    ahead, side = (math.sin(turn), math.cos(turn)), (math.cos(turn), -math.sin(turn))
    steps = max(1, math.ceil(metres / STEP))
    free = metres
    for beside in (0., -SIDE, SIDE):
        last, reached, most = height, 0., START
        for n in range(steps + 1):
            gone = min(n * STEP, metres)
            if gone - reached > GAP + STEP:
                break
            floors = _dry(mesh, tuple(start[k] + ahead[k] * gone + side[k] * beside for k in (0, 1)))
            if not floors:
                continue
            if last is None:
                if max(floors) - min(floors) > RISE:
                    return 0.
                last = floors[0]
            near = min(floors, key=lambda y: abs(y - last))
            # A layer far above or below is not hers, she is over a hole then
            if abs(near - last) <= most + SLOPE * (gone - reached):
                last, reached, most = near, gone, RISE
        free = min(free, reached)
        if not free:
            break
    return free
