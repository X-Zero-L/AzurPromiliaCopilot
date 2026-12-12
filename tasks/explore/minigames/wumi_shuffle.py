"""Follow the five crates of 深藏器中·乌咪 through the forced camera sequence."""

from __future__ import annotations

import math

import cv2
import numpy as np

from module.ocr.ocr import Ocr

OCR_WUMI_COUNT = Ocr((18, 248, 230, 276), name='OCR_WUMI_COUNT')


def ordered_crates(spec):
    """The data lists slots 4, 5, 3, 2, 1. The Wumi starts left of the line on all five maps."""
    crates = [spec.object_world_pos(o) for o in spec.objects_by_spawner(30050)]
    start = spec.objects_by_spawner(60)
    if len(crates) != 5 or not start:
        return []
    origin = spec.object_world_pos(start[0])
    return sorted(crates, key=lambda p: math.dist(origin[:2], p[:2]))


def crate_approach(spec, crates, index):
    """Stand on the player's side, directly in front of this crate, 1.3 m from either neighbour."""
    x, z, y = crates[index]
    dx = crates[-1][0] - crates[0][0]
    dz = crates[-1][1] - crates[0][1]
    normal = 0.75 / math.hypot(dx, dz)
    if (spec.pos[0] - x) * dz - (spec.pos[1] - z) * dx < 0:
        normal = -normal
    return (x + dz * normal, z - dx * normal, y)


def _patches(image):
    # The scene is fixed during the shuffle. Crop each front face from this round's image.
    # The rightmost crate is mostly covered by the skill controls, so use its shadow edge.
    for x in (287, 462, 647, 824):
        yield image[459:553, x - 42:x + 36].copy()
    yield image[454:543, 932:971].copy()


def _similarity(old, current):
    # Bright yellow dust passes over the other boxes as a pair swaps. Compare only the
    # remaining structure so a stationary box behind the dust is still recognised.
    red, _, blue = cv2.split(current)
    mask = ((red < 140) & (red.astype(np.int16) - blue < 12)).astype(np.uint8)
    if mask.mean() < 0.15:
        return 0.0
    score = cv2.matchTemplate(current, old, cv2.TM_CCOEFF_NORMED, mask=mask)[0, 0]
    return float(score) if np.isfinite(score) else 0.0


def _entry_stars(image, index):
    """The occupied crate lands with two large gold stars, before the smaller shuffle dust."""
    x = (287, 462, 647, 824, 1004)[index]
    red, green, blue = cv2.split(image[400:570, x - 116:x + 116])
    mask = ((red > 222) & (green > 176) & (blue < 190) & (red.astype(np.int16) - blue > 45))
    _, _, stats, centres = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    stars = [c for c, (_, _, w, h, area) in zip(centres[1:], stats[1:])
             if 21 <= w <= 48 and 21 <= h <= 48 and 180 <= area <= 820]
    return len(stars) == 2 and math.dist(*stars) > 40 and abs((stars[0][0] + stars[1][0]) / 2 - 116) < 40


class WumiShuffle:
    """One crate jumps as the Wumi dives in, then two slots at a time exchange occupants."""

    def __init__(self):
        self.started = None
        self.reference = None
        self.jump = None
        self.jump_frames = 0
        self.swaps = []
        self._last_pair = None
        self.settled = False

    def observe(self, image, now):
        if image is None or image.shape[:2] != (720, 1280):
            return
        if self.started is None:
            self.started = now
        elapsed = now - self.started
        if elapsed < 2.5:
            return
        if self.reference is None:
            # Time from the first challenge frame, independent of start-tap latency.
            # The pan ends by ~2 s, and the first jump can already begin at 3.8 s.
            if elapsed <= 3.75:
                self.reference = list(_patches(image))
            return
        scores = [_similarity(old, cur) for old, cur in zip(self.reference, _patches(image))]
        moved = tuple(i for i, score in enumerate(scores) if score < 0.62)
        if self.jump_frames == 1 and not moved and _entry_stars(image, self.jump):
            # At 1-2 fps the jump may span just one captured frame (pl=20242).
            self.jump_frames += 1
        if len(moved) == 1 and self.jump_frames >= 2:
            # A skill icon can cover the edge of a moving crate. Use the runner-up only
            # when its match is also weak and clearly separated from the other three.
            a, b, c, *_ = sorted(scores)
            if a < 0.55 and b < 0.73 and c - b > 0.13:
                moved = tuple(i for i, score in enumerate(scores) if score <= b)
        self.update(moved)

    def update(self, moved):
        if len(moved) == 1 and self.jump_frames < 2:
            if self.jump != moved[0]:
                self.jump, self.jump_frames = moved[0], 0
            self.jump_frames += 1
        elif len(moved) == 2 and self.jump_frames >= 2:
            if moved != self._last_pair:
                self.swaps.append(moved)
                self._last_pair = moved
            self.settled = False
        elif not moved:
            self._last_pair = None
            self.settled = True

    def slot(self):
        if not self.settled or not self.swaps:
            return None
        slot = self.jump
        for left, right in self.swaps:
            if slot in (left, right):
                slot = right if slot == left else left
        return slot
