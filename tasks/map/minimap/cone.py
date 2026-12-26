"""
The view cone of the minimap: where the camera looks.

The game lays the same cone over the map everywhere: white, 98 degrees wide with sharp edges, its tip where the player
is, most of the white by the tip and nearly nothing at the rim. So the cone is looked for as this very shape and as
white, not as whatever is brighter than its surroundings: a golden field or a blue boss area lights up hardly at all in
luma, and an icon, a path or the shore of a lake may be brighter than the cone but has another shape. On 1500 clear
cones it is within 1 degree of what the two edges say; of 3337 frames between two that agree none was misread, 3 gave no
answer.
"""
from functools import lru_cache

import cv2
import numpy as np

from tasks.map.minimap.utils import glyph_mask, polar_grid
from tasks.map.resource.const import CONE_WIDTH, MINIMAP_CENTER_OFFSET

# Bins of the bearing, degrees, and rings of the distance to the arrow, pixels
STEP = 4
RING = 6
BINS = 360 // STEP
# How much white the cone lays over the map in the rings from RADIUS_FROM on, the same on every ground (578 frames)
RADIUS_FROM = 14
SHARE = np.array([.218, .178, .139, .099, .065, .036, .021], np.float32)
RINGS = len(SHARE)
# An icon has a colour of its own: the channels disagree with the map by this much more in one than in another. Left
# out together with the glow round it
ICON_SPREAD = 35.
ICON_GROW = 13
# Nothing the map does is as white or as dark as this, what is left of an icon counts no more
SHARE_RANGE = (-.12, .35)
# The cone has to explain this much more of what is not the map than no cone, and than a cone elsewhere: 5 of 5,435
# frames had two places as good, with an icon on the arrow
GAIN_MIN = .05
GAIN_LEAD = .1


@lru_cache(maxsize=4)
def _grid(radius):
    """
    Returns:
        tuple: Distance to the arrow, bearing, cell and share of white in the cone for each pixel of the minimap
    """
    # From where the player is: read from the middle of the pixel there, a view to the side is 2 degrees off
    rr, theta = polar_grid(radius, MINIMAP_CENTER_OFFSET)
    ring = np.clip((rr - RADIUS_FROM) // RING, 0, RINGS - 1).astype(np.int32)
    cell = (theta // STEP).astype(np.int32) * RINGS + ring
    share = np.interp(rr, RADIUS_FROM + RING * (np.arange(RINGS) + .5), SHARE).astype(np.float32)
    return rr, theta, cell, share


@lru_cache(maxsize=1)
def _windows():
    """
    Returns:
        np.ndarray: [centre, bin], how much of the bin the cone looking at the centre covers
    """
    off = (np.arange(BINS)[None, :] - np.arange(BINS)[:, None] + BINS // 2) % BINS - BINS // 2
    return np.clip(CONE_WIDTH / STEP / 2 - np.abs(off) + .5, 0, 1).astype(np.float32)


def _ground(patch, crop):
    """
    The map as the minimap draws it: its own brightness and contrast for each channel

    Args:
        patch (np.ndarray): [channel, pixel] of the map
        crop (np.ndarray): [channel, pixel] of the minimap

    Returns:
        tuple[np.ndarray, np.ndarray]: Gain and offset of each channel
    """
    mean, level = patch.mean(axis=1, keepdims=True), crop.mean(axis=1, keepdims=True)
    patch = patch - mean
    spread = (patch * patch).mean(axis=1, keepdims=True)
    gain = np.where(spread > 1e-6, (patch * (crop - level)).mean(axis=1, keepdims=True) / np.maximum(spread, 1e-6), 0.)
    return gain, level - gain * mean


def _off_icons(off, ring):
    """
    Args:
        off (np.ndarray): [channel, pixel], how far the pixels of the ring are off the map
        ring (np.ndarray): Mask of the ring

    Returns:
        np.ndarray: For each pixel of the ring, True if no coloured icon is on it. All of them if icons cover most
    """
    icons = np.zeros(ring.shape, np.uint8)
    icons[ring] = off.max(axis=0) - off.min(axis=0) > ICON_SPREAD
    grow = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ICON_GROW, ICON_GROW))
    free = cv2.dilate(icons, grow)[ring] == 0
    return free if free.sum() * 2 >= len(free) else np.ones(len(free), bool)


def _match(crop, ground, cell):
    """
    Args:
        crop (np.ndarray): [channel, pixel] of the minimap
        ground (np.ndarray): [channel, pixel], the same without a cone
        cell (np.ndarray): Cell of each pixel

    Returns:
        np.ndarray: For each bin, the share of the differences that a cone looking there explains. 1 is all of it,
            below 0 it fits worse than no cone
    """
    # Share of white over the ground, dark channels tell more than the ones that are nearly white anyway
    room = np.clip(255. - ground, 30., 255.)
    white = np.clip(((crop - ground) * room).sum(axis=0) / (room * room).sum(axis=0), *SHARE_RANGE)
    # Median of each cell
    order = np.lexsort((white, cell))
    count = np.bincount(cell, minlength=BINS * RINGS)
    middle = np.cumsum(count) - count + count // 2
    known = count >= 3
    level = np.zeros(BINS * RINGS, np.float32)
    level[known] = white[order[middle[known]]]
    level = level.reshape(BINS, RINGS)
    weight = np.sqrt(np.where(known, count, 0)).reshape(BINS, RINGS)
    # Least squares of the cone as it is drawn on top of an unknown level, for each direction at once
    total, mean = weight.sum(), (weight * level).sum()
    inside = _windows()
    share = inside @ (weight * SHARE).sum(axis=1)
    fit = inside @ (weight * SHARE * level).sum(axis=1) - share * mean / total
    size = inside ** 2 @ (weight * SHARE ** 2).sum(axis=1) - share ** 2 / total
    return (2 * fit - size) / max((weight * level ** 2).sum() - mean ** 2 / total, 1e-6)


def cone_gain(crop, patch, radius):
    """
    Args:
        crop (np.ndarray): The minimap, RGB
        patch (np.ndarray): The map at the same place
        radius (tuple[int, int]): Read the cone in this ring round the arrow

    Returns:
        np.ndarray: See _match(), None if nothing of the ring is free
    """
    rr, theta, cell, share = _grid(crop.shape[0] // 2)
    ring = (rr >= radius[0]) & (rr <= radius[1]) & (glyph_mask(crop) == 0)
    if ring.sum() < BINS:
        return None
    c, p = (np.array(image[ring].T, np.float32, order='C') for image in (crop, patch))
    gain, offset = _ground(p, c)
    free = _off_icons(c - (p * gain + offset), ring)
    c, p, cell, theta, share = c[:, free], p[:, free], cell[ring][free], theta[ring][free], share[ring][free]
    gain, offset = _ground(p, c)
    found = _match(c, p * gain + offset, cell)
    # The cone itself is in the brightness taken for the map: once more with the one just found taken off
    off = np.abs((theta - peak_angle(found) + 180) % 360 - 180)
    if (off > CONE_WIDTH / 2 + 5).mean() < .15:
        return found
    white = np.where(off < CONE_WIDTH / 2, share, 0.)
    gain, offset = _ground(p, (c - 255. * white) / (1. - white))
    return _match(c, p * gain + offset, cell)


def peak_angle(profile):
    """
    Args:
        profile (np.ndarray): One value for each bin, bin b covers [b * STEP, (b + 1) * STEP) degrees

    Returns:
        float: Bearing of its highest place, a parabola through the bin and its neighbours
    """
    b = int(np.argmax(profile))
    left, centre, right = profile[b - 1], profile[b], profile[(b + 1) % BINS]
    bend = left - 2 * centre + right
    shift = float(np.clip(.5 * (left - right) / bend, -.5, .5)) if bend < 0 else 0.
    return float(((b + shift + .5) * STEP) % 360)


def cone_angle(gain):
    """
    Args:
        gain (np.ndarray): Of cone_gain()

    Returns:
        float: Where the cone looks on the screen, degrees, None if there is none or two places are as good
    """
    if gain is None:
        return None
    b = int(np.argmax(gain))
    apart = np.abs((np.arange(BINS) - b + BINS // 2) % BINS - BINS // 2) * STEP
    if gain[b] < GAIN_MIN or gain[b] - gain[apart > CONE_WIDTH / 2 - STEP].max() < GAIN_LEAD:
        return None
    return peak_angle(gain)
