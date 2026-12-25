"""
The floors round the T05 courses (变身菜鸡), roofs and walls included: assets/explore/chick/<challenge>.npz.

The navigation mesh knows the ground only, and half of the seeds lie on roofs or are flown at. From the collision
meshes of the scene (AzurPromiliaData, colliders.json) and the mesh, on a grid of CELL metres:

    floors   int16 (rows, columns, layers), centimetres over the challenge: where one can stand, from below
    ceilings int16 the same: the next surface above that floor
    origin   world x of the first column, world z of the first row (rows go to the south)

and what takes the planner longest, see Planner.hops: when its constants change, the files are to be made again.

    python -m dev_tools.chick_extract --data ../AzurPromiliaData/apc [challenge ...]
"""
import argparse
import os

import numpy as np

import module  # noqa: F401
from dev_tools.colliders import Colliders
from dev_tools.keyword_extract import Data
from dev_tools.route_extract import nav_raster
from tasks.explore.minigames.chick_field import CELL, FOLDER, NONE, STEP, Field
from tasks.explore.minigames.chick_plan import Planner, course_planner
from tasks.explore.minigames.data import minigame_specs
from tasks.map.keywords import MapPlane

# Metres round the seeds, and how far below and above the challenge it matters
MARGIN = 10.
BELOW, ABOVE = 20., 26.
# Surfaces less than this apart are one floor, the highest of them
SAME = .45
# Floors of a cell looked at, only those she can come to are kept
LAYERS = 12
# Two samples a cell and way: a thin wall between two samples is not seen
FINE = 2


def floors(top, bottom, surfaces, width, height, base):
    """
    Args:
        top, bottom: Heights of the navigation mesh, nan without ground
        surfaces: (pixel, height, faces up, collider) of the colliders, FINE samples a cell

    Returns:
        np.ndarray, np.ndarray: The floors and their ceilings, int16 (rows, columns, LAYERS)
    """
    pixel, y, up, owner = surfaces
    fine = width * FINE
    ground = np.concatenate([top.ravel(), bottom.ravel()])
    at = np.tile(np.arange(top.size), 2)
    keep = ~np.isnan(ground)
    pixel = np.concatenate([pixel, at[keep]])
    y = np.concatenate([y, ground[keep]]) - base
    up = np.concatenate([up, np.ones(int(keep.sum()), bool)])
    owner = np.concatenate([owner, np.full(int(keep.sum()), -1)])
    keep = (y > -BELOW) & (y < ABOVE)
    pixel, y, up, owner = pixel[keep], y[keep], up[keep], owner[keep]
    cell = pixel // fine // FINE * width + pixel % fine // FINE
    order = np.lexsort((y, cell))
    cell, y, up, owner, pixel = cell[order], y[order], up[order], owner[order], pixel[order]
    starts = np.searchsorted(cell, np.arange(width * height + 1))
    out = np.full((height * width, LAYERS), NONE, np.int16)
    over = np.full((height * width, LAYERS), NONE, np.int16)
    for c in np.flatnonzero(np.diff(starts)):
        part = slice(starts[c], starts[c + 1])
        ys, ups, solids = y[part], up[part], list(zip(owner[part].tolist(), pixel[part].tolist()))
        found = []
        for k in np.flatnonzero(ups):
            if k + 1 < len(ys) and (ups[k + 1:] & (ys[k + 1:] <= ys[k] + SAME)).any():
                continue
            if _inside(ys, ups, solids, ys[k] + SAME):
                continue
            above = ys[ys > ys[k] + SAME]
            found.append((ys[k], above.min() if len(above) else 2 * ABOVE))
        # A floor without room to stand is no floor
        found = [f for f in found if f[1] - f[0] > .6][:LAYERS]
        for n, (a, b) in enumerate(found):
            out[c, n], over[c, n] = round(a * 100), round(b * 100)
    return out.reshape(height, width, LAYERS), over.reshape(height, width, LAYERS)


def closed(low, high):
    """
    Gaps between two meshes that are too narrow for her get a floor: a cell or two wide, she is .7 m.

    Args:
        low, high: The floors and their ceilings, see `floors`

    Returns:
        np.ndarray, np.ndarray: The same with a floor more in such cells
    """
    rows, columns, layers = low.shape
    step, deep = round(STEP * 100), 60
    around = [(j, i) for j in range(-2, 3) for i in range(-2, 3)]
    wide = np.pad(low, ((2, 2), (2, 2), (0, 0)), constant_values=NONE).astype(np.int32)

    def under(j, i, height):
        found = wide[j + 2, i + 2]
        return np.where((found != NONE) & (found <= height[:, None] + step), found, NONE).max(1)

    fill = np.full(rows * columns, NONE, np.int32)
    own = np.full(rows * columns, NONE, np.int32)
    for dj, di in [a for a in around if a != (0, 0) and max(map(abs, a)) == 1]:
        beside = wide[2 + dj:2 + dj + rows, 2 + di:2 + di + columns]
        for k in range(layers):
            j, i = np.nonzero(beside[:, :, k] != NONE)
            height = beside[j, i, k]
            here = under(j, i, height)
            # A wall has no floor at all there
            hole = (here < height - deep) & (here != NONE)
            j, i, height, here = j[hole], i[hole], height[hole], here[hole]
            if not len(j):
                continue
            near = {a: under(j + a[0], i + a[1], height) for a in around}
            # Wherever she stands over it, some of her is on a floor: the lowest of those
            closing = np.min([np.max([near[p + a, q + b] for a in (-1, 0, 1) for b in (-1, 0, 1)], 0)
                              for p in (-1, 0, 1) for q in (-1, 0, 1)], 0)
            better = closing > np.maximum(here + deep, fill[j * columns + i])
            at = j[better] * columns + i[better]
            fill[at], own[at] = closing[better], here[better]
    at = np.flatnonzero(fill != NONE)
    low, high = (np.concatenate([v, np.full((rows, columns, 1), NONE, v.dtype)], 2).reshape(-1, layers + 1)
                 for v in (low, high))
    mine = low[at] == own[at][:, None]
    # The room over the floor below goes on over the new one, and that is its roof. A wall over it leaves none
    roof = np.where(mine, high[at], NONE).max(1)
    room = roof > fill[at] + deep
    at, roof, mine = at[room], roof[room], mine[room]
    high[at] = np.where(mine, fill[at][:, None], high[at])
    low[at, layers], high[at, layers] = fill[at], roof
    order = np.argsort(np.where(low == NONE, 32767, low), 1, kind='stable')
    return tuple(np.take_along_axis(v, order, 1).reshape(rows, columns, layers + 1) for v in (low, high))


def _inside(ys, ups, solids, y):
    """If a height is inside of a closed collider: its next surface faces up, its last one down"""
    over, under = {}, {}
    for h, u, solid in zip(ys, ups, solids):
        if h > y:
            over.setdefault(solid, u)
        else:
            under[solid] = u
    return any(u and not under.get(solid, True) for solid, u in over.items())


def extract(spec, data, meshes, colliders):
    points = [spec.object_world_pos(o)[:2] for o in spec.objects_by_tag('zz')] + [spec.pos[:2]]
    x0, z0 = np.min(points, 0) - MARGIN
    x1, z1 = np.max(points, 0) + MARGIN
    width, height = int((x1 - x0) / CELL), int((z1 - z0) / CELL)
    origin, res, size = (x0, z1), CELL / FINE, (height * FINE, width * FINE)
    _, _, top, bottom = nav_raster(meshes, origin, size[1], size[0], res)
    parts = []
    for (j0, i0, _, w), pixel, y, up, owner in colliders.tiles(origin, res, np.ones(size, bool)):
        parts.append(((j0 + pixel // w) * size[1] + i0 + pixel % w, y, up, owner))
    surfaces = [np.concatenate([p[k] for p in parts]) for k in range(4)]
    a, b = floors(top, bottom, surfaces, width, height, spec.pos[2])
    # Twice: where two gaps meet, the first pass leaves single cells
    out = prune(*closed(*closed(a, b)), np.float64(origin), spec)
    course = Field(out['floors'], out['ceilings'], out['origin'], spec.pos[2])
    return {**out, **course_planner(spec, course).hops()}


def prune(low, high, origin, spec):
    """Only the floors she can come to from the start, walking, falling and flying."""
    field = Field(low, high, origin, spec.pos[2])
    seeds = [(x, z, y - spec.pos[2]) for x, z, y in map(spec.object_world_pos, spec.objects_by_tag('zz'))]
    seen = low != NONE
    seen[seen] = Planner(field, seeds, home=spec.pos[:2]).reached(spec.pos[:2])
    low, high = np.where(seen, low, NONE), np.where(seen, high, NONE)
    # What is left of a cell moves down
    order = np.argsort(low == NONE, 2, kind='stable')[:, :, :int(seen.sum(2).max())]
    return {'floors': np.take_along_axis(low, order, 2), 'ceilings': np.take_along_axis(high, order, 2),
            'origin': origin}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', required=True)
    parser.add_argument('challenges', nargs='*', type=int)
    args = parser.parse_args()
    data = Data(args.data)
    records = {r['scene']: r for r in data.load('nav_meshes') if r['status'] == 'exported'}
    loaded = {}
    for spec in minigame_specs(types=[5]):
        if args.challenges and spec.id not in args.challenges:
            continue
        scene = MapPlane.find(spec.plane).scene
        if scene not in loaded:
            loaded[scene] = np.load(os.path.join(data.folder, records[scene]['file'])), Colliders.load(data, scene)
        path = os.path.join(FOLDER, f'{spec.id}.npz')
        np.savez_compressed(path, **extract(spec, data, *loaded[scene]))
        print(spec.id, os.path.getsize(path) // 1024, 'KB')


if __name__ == '__main__':
    main()
