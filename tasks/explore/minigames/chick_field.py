"""The floors round a T05 course as a grid, roofs and walls included (dev_tools/chick_extract.py)."""
import math
import os
from functools import lru_cache
from pathlib import Path

import numpy as np

FOLDER = Path(__file__).resolve().parents[3] / 'assets' / 'explore' / 'chick'
# What Planner.hops keeps with the floors
HOPS = 'groups', 'takeoffs', 'moves', 'lands', 'seconds'
# Metres of a cell, no floor
CELL = .25
NONE = -32768
# What rises more than this from a cell to the next is a wall, and the room the chick needs over her feet
STEP = .36
BODY = 1.2
# Half her width, and what she keeps from walls and edges where there is room
WIDE = .35
CLEAR = .4


class Field:
    """
    Heights are metres over the challenge, places world (x, z).
    """

    def __init__(self, floors, ceilings, origin, base, hops=None):
        self.none = floors == NONE
        self.floors = np.where(self.none, -99., floors / 100.)
        self.ceilings = np.where(self.none, -99., ceilings / 100.)
        self.origin, self.base = (float(origin[0]), float(origin[1])), base
        self.rows, self.columns, self.layers = floors.shape
        # Of Planner.hops
        self.hops = hops
        self.body, self.clear = self._disc(WIDE), self._disc(WIDE + CLEAR)

    @staticmethod
    def _disc(radius):
        reach = math.ceil(radius / CELL)
        return [(j, i) for j in range(-reach, reach + 1) for i in range(-reach, reach + 1)
                if math.hypot(j, i) * CELL <= radius + 1e-6]

    def cell(self, point):
        return (min(max(int((self.origin[1] - point[1]) / CELL), 0), self.rows - 1),
                min(max(int((point[0] - self.origin[0]) / CELL), 0), self.columns - 1))

    def place(self, cell):
        return self.origin[0] + (cell[1] + .5) * CELL, self.origin[1] - (cell[0] + .5) * CELL

    def under(self, heights):
        """
        Args:
            heights: One height for all cells or (rows, columns)

        Returns:
            np.ndarray: (rows, columns) the layer of the highest floor she comes down to from there, -1 for none
        """
        fits = ~self.none & (self.floors <= np.asarray(heights)[..., None] + STEP)
        return np.where(fits.any(2), self.layers - 1 - fits[:, :, ::-1].argmax(2), -1)

    def _take(self, values, layer):
        return np.take_along_axis(values, np.maximum(layer, 0)[..., None], 2)[..., 0]

    def floor(self, point, height):
        """The floor under a place, None without one."""
        j, i = self.cell(point)
        fits = self.floors[j, i][~self.none[j, i] & (self.floors[j, i] <= height + STEP)]
        return float(fits[-1]) if len(fits) else None

    def ceiling(self, point, height):
        """The first thing over a place above the floor under it."""
        j, i = self.cell(point)
        fits = np.flatnonzero(~self.none[j, i] & (self.floors[j, i] <= height + STEP))
        return float(self.ceilings[j, i, fits[-1]]) if len(fits) else None

    def room(self, height):
        """
        Returns:
            np.ndarray: bool (rows, columns), where she can be with her feet at a height, her width not yet counted
        """
        layer = self.under(height)
        return (layer >= 0) & (self._take(self.ceilings, layer) >= np.asarray(height) + BODY)

    def wide(self, free, body=None):
        """The cells with room for all of her."""
        out = free.copy()
        for dj, di in body or self.body:
            out &= np.roll(free, (dj, di), (0, 1))
        return out

    def air(self, height):
        """bool (rows, columns): where she can fly with her feet at a height"""
        # She is never exactly at a height
        return self.wide(self.room(height - .3) & self.room(height + .3))


@lru_cache(maxsize=2)
def field(spec):
    """
    Returns:
        Field | None: None for a course without data
    """
    path = os.path.join(FOLDER, f'{spec.id}.npz')
    if not os.path.exists(path):
        return None
    with np.load(path) as data:
        hops = {k: data[k] for k in HOPS} if set(HOPS) <= set(data.files) else None
        return Field(data['floors'], data['ceilings'], data['origin'], spec.pos[2], hops)
