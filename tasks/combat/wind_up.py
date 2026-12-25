"""
The wind-up of an enemy's attack: two thin circles round it shrink onto it in ~0.4 s, then a cross flashes over it, a
thin upright and a thin level line through the whole view, and it strikes ~0.3 s later. Red is an attack to dodge
(完美闪避), gold one to parry (精准防御). Seen in 入门训练, 日渡尘影, 危机讨伐 and at bosses and wild kibo of the field.

Read by its shape, not by the amount of its colour: a thin line stands out from both of its sides. The glow inside a
cross, orange fur, fire and pale gold on light grass do not. The check by colour before it knew the orange ring of one
lesson: in the films of 日渡尘影 (12-18) it took fur and fire for 48 wind-ups and saw none of the two real ones.

Gold is for the lessons so far: the golden ring of 星结合击 round the kibo's button and big yellow words (Good!) fit as
well (7 looks in 2,085 of 日渡尘影), leave them out before a fight parries by it.
"""
import functools
from typing import NamedTuple

import cv2
import numpy as np

# The view without the clock, the edges and the row of kibo energy
WIND_UP_AREA = (150, 100, 1000, 620)
# A line stands out from what is this far beside it by so much
LINE_SIDE = 9
LINE_CONTRAST = 25
# Pixels of the colour of a wind-up / of thin lines in it below which there is none, most looks end here
COLOUR_PIXELS = 300
LINE_PIXELS = 250
# Length of both lines of a cross (189 to 780 px; fire, health bars and skills up to 129)
CROSS_LINE = 170
# Share of a circle's directions that have a line, less the share just inside and outside of it (rings of 88 to 268 px
# 0.43 to 0.91; fur, fire and skills up to 0.37, a boss's 闹脾气 0.39)
RING_SHARE = 0.42
# Radii looked for, in steps of 8 px, and the size the search is done at (rows, columns of the view / 8, and a circle)
RING_RADII = (11, 12, 13, 14, 15, 16, 18, 20, 22, 24, 27, 30, 33, 36, 39)
RING_SEARCH = (108, 150)
# Up to this radius it is time to dodge, a larger one shrinks to it at about this speed (296 to 104 px in 0.24 s)
RING_SMALL = 176
RING_SPEED = 800
_ANGLES = np.linspace(0, 2 * np.pi, 90, endpoint=False)


class WindUp(NamedTuple):
    """
    stage: 'cross' (the attack comes in ~0.3 s), 'ring' (its ring is small, the cross ~0.2 s away), 'far' (a large
        ring), '' for none
    radius: Of the ring in pixels, 0 without one
    """
    stage: str = ''
    radius: int = 0

    @property
    def lead_ms(self):
        """
        Returns:
            int: Milliseconds until the ring is small, 0 for now
        """
        return max(0, round((self.radius - RING_SMALL) / RING_SPEED * 1000)) if self.stage == 'far' else 0


def _thin(value):
    """
    Returns:
        tuple[np.ndarray, np.ndarray]: Masks of what is brighter than both of its sides: left and right (upright
            lines), above and below (level ones)
    """
    side = LINE_SIDE
    around = cv2.blur(value, (5, 5))
    upright, level = np.zeros_like(value), np.zeros_like(value)
    upright[:, side:-side] = cv2.subtract(
        value[:, side:-side], cv2.max(around[:, :-2 * side], around[:, 2 * side:]))
    level[side:-side] = cv2.subtract(value[side:-side], cv2.max(around[:-2 * side], around[2 * side:]))
    return cv2.inRange(upright, LINE_CONTRAST + 1, 255), cv2.inRange(level, LINE_CONTRAST + 1, 255)


def wind_up_lines(image, color):
    """
    Returns:
        tuple[np.ndarray, np.ndarray] | None: Masks of the upright and the level thin lines in the colour of a wind-up
    """
    x1, y1, x2, y2 = WIND_UP_AREA
    r, g, b = cv2.split(image[y1:y2, x1:x2])
    if color == 'gold':
        # Its line is nearly white in the yellow glow of the cross, the blue tells them apart
        value = cv2.addWeighted(g, 0.5, b, 0.5, 0)
        mask = cv2.bitwise_and(cv2.inRange(r, 200, 255), cv2.inRange(g, 160, 255))
        mask = cv2.bitwise_and(mask, cv2.inRange(cv2.subtract(r, b), 10, 255))
    else:
        value = cv2.subtract(r, g)
        mask = cv2.bitwise_and(cv2.inRange(r, 190, 255), cv2.inRange(value, 70, 255))
    if cv2.countNonZero(mask) < COLOUR_PIXELS:
        return None
    upright, level = _thin(value)
    return cv2.bitwise_and(upright, mask), cv2.bitwise_and(level, mask)


@functools.lru_cache(None)
def _ring_spectrum(radius):
    """
    Returns:
        np.ndarray: Spectrum of a circle of that radius, its parts add up to 1
    """
    size = 2 * radius + 3
    y, x = np.mgrid[:size, :size] - (radius + 1)
    circle = np.zeros(RING_SEARCH, np.float32)
    circle[:size, :size] = np.abs(np.hypot(x, y) - radius) <= 0.75
    circle = np.roll(circle, (-(radius + 1), -(radius + 1)), (0, 1))
    return cv2.dft(circle / (2 * np.pi * radius))


def _ring_share(lines, x, y, radius):
    """
    Args:
        lines (np.ndarray): Mask of the thin lines / 4
        x (np.ndarray): Centres
        y (np.ndarray):
        radius (int):

    Returns:
        np.ndarray: Share of the directions from each centre that have a line at that radius
    """
    height, width = lines.shape
    column = np.rint(x[..., None] + radius * np.cos(_ANGLES)).astype(int)
    row = np.rint(y[..., None] + radius * np.sin(_ANGLES)).astype(int)
    inside = (column >= 0) & (row >= 0) & (column < width) & (row < height)
    hit = np.zeros(column.shape, bool)
    hit[inside] = lines[row[inside], column[inside]] > 0
    return hit.mean(-1)


def wind_up_ring(lines):
    """
    Args:
        lines (np.ndarray): Mask of the thin lines

    Returns:
        tuple[float, int]: How much of a circle there is, see RING_SHARE, and its radius in pixels
    """
    height, width = (size // 8 * 8 for size in lines.shape)
    fine = lines[:height, :width].reshape(height // 4, 4, width // 4, 4).max((1, 3))
    coarse = fine.reshape(height // 8, 2, width // 8, 2).max((1, 3)) > 0
    search = np.zeros(RING_SEARCH, np.float32)
    search[:height // 8, :width // 8] = coarse
    spectrum = cv2.dft(search)
    found = []
    for radius in RING_RADII:
        votes = cv2.idft(cv2.mulSpectrums(spectrum, _ring_spectrum(radius), 0), flags=cv2.DFT_SCALE)
        _, most, _, (x, y) = cv2.minMaxLoc(votes[:height // 8, :width // 8])
        found.append((most, radius * 2, x * 2, y * 2))
    best = (0., 0)
    move = np.arange(-2, 3)
    for _, about, x, y in sorted(found, reverse=True)[:3]:
        ys, xs = np.meshgrid(y + move, x + move)
        shares = [(share.max(), radius, share.argmax()) for radius in range(about - 3, about + 4)
                  for share in [_ring_share(fine, xs, ys, radius)]]
        share, radius, at = max(shares)
        x, y = xs.flat[at:at + 1], ys.flat[at:at + 1]
        beside = np.mean([_ring_share(fine, x, y, radius + by)[0] for by in (-9, -6, 6, 9)])
        best = max(best, (float(share - beside), radius * 4))
    return best


def wind_up(image, color='red'):
    """
    ~14 ms of one core for a look with much red in it, 2 to 5 ms for others

    Args:
        image (np.ndarray): Screenshot, RGB
        color (str): 'red' for an attack to dodge, 'gold' for one to parry

    Returns:
        WindUp:
    """
    lines = wind_up_lines(image, color)
    if lines is None:
        return WindUp()
    upright, level = lines
    lengths = [cv2.reduce(mask, axis, cv2.REDUCE_SUM, dtype=cv2.CV_32S).max() // 255
               for axis, mask in enumerate((upright, level))]
    if min(lengths) >= CROSS_LINE:
        return WindUp('cross')
    both = cv2.bitwise_or(upright, level)
    if cv2.countNonZero(both) < LINE_PIXELS:
        return WindUp()
    share, radius = wind_up_ring(both)
    if share < RING_SHARE:
        return WindUp()
    return WindUp('ring' if radius <= RING_SMALL else 'far', radius)
