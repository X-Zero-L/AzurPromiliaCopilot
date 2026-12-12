"""Locate a moving Dulu from its world marker and line up a straight drive towards the pen."""
import math

import cv2
import numpy as np
from alasio.base.timer import Timer
from alasio.logger import logger

from assets.explore.asset import MG_SUBMAP_CHALLENGE_CHECK
from module.ocr.ocr import Digit
from tasks.chest.indicator import ChestIndicator, arrow_side, indicator_position
from tasks.map.control.waypoint import GotoController, Waypoint
from tasks.map.resource.resource import bearing


_y, _x = np.ogrid[-12:13, -12:13]
_radius = np.hypot(_x, _y)
_RING = (_radius > 8.5) & (_radius < 11.5)
_FILL = (_radius > 3) & (_radius < 8)


def marker_centres(image):
    """The white four-point star in a blue disc with a bright 10 px ring (PL 12039)."""
    region = image[120:570, 180:1100]
    bright = cv2.inRange(region, (145, 202, 223), (255, 255, 255))
    blue = cv2.inRange(cv2.cvtColor(region, cv2.COLOR_RGB2HSV), (94, 127, 141), (115, 255, 255))
    _, _, stats, centres = cv2.connectedComponentsWithStats(bright)
    for (_, _, w, h, area), (cx, cy) in zip(stats[1:], centres[1:]):
        if not (12 <= area <= 60 and 3 <= w <= 9 and 6 <= h <= 14):
            continue
        x, y = round(cx), round(cy)
        if not (12 <= x < bright.shape[1] - 12 and 12 <= y < bright.shape[0] - 12):
            continue
        patch = np.s_[y - 12:y + 13, x - 12:x + 13]
        if np.mean(blue[patch][_FILL]) > 160 and np.mean(bright[patch][_RING]) > 95:
            yield x + 180, y + 120


def locate_dulu(image, position, camera, expected):
    """Project a nearby on-screen marker, rejecting edge arrows and ambiguous targets."""
    animals = []
    for x, y in marker_centres(image):
        # The HUD clamps off-screen tags to an ellipse. The small green direction arrow can
        # disappear against foliage, so also reject the edge geometrically.
        if math.hypot((x - 640) / 420, (y - 360) / 205) >= .9 or arrow_side(image, (x, y)):
            continue
        distance = Digit((x - 18, y + 16, x + 18, y + 36), name='OCR_T26_RANGE').ocr_single_line(image)
        if not 2 <= distance <= 15:
            continue
        point = indicator_position(ChestIndicator((x, y), distance), position, camera + GotoController.CONE_OFFSET)
        if math.dist(point, expected[:2]) <= 9:
            animals.append(point)
    return animals[0] if len(animals) == 1 else None


def _observe(ui, expected):
    last = None
    for _ in ui.loop(skip_first=False, timeout=Timer(3.2)):
        if not ui.is_in_main() or not ui.appear(MG_SUBMAP_CHALLENGE_CHECK):
            return None
        fix = ui.minimap.update(ui.device.image, rotation=False)
        if fix.position is None or fix.camera is None or fix.similarity < .68 or fix.inlier < .42:
            last = None
            continue
        observed = locate_dulu(ui.device.image, fix.position, fix.camera, expected)
        if observed and last and math.dist(observed, last) <= 1.6:
            return observed
        last = observed
    return None


def _lineup(here, animal, pen):
    """A player already behind the moving animal needs no further sidestep."""
    dx, dz = animal[0] - pen[0], animal[1] - pen[1]
    length = max(math.hypot(dx, dz), .01)
    ux, uz = dx / length, dz / length
    rx, rz = here[0] - animal[0], here[1] - animal[1]
    if rx * ux + rz * uz > 1 and abs(rx * uz - rz * ux) <= 1.7:
        return None
    return animal[0] + ux * 5.5, animal[1] + uz * 5.5


def drive_dulu(ui, spawn, pen):
    """Drive through the observed position. Route planning around a via point misses the animal."""
    here = ui.minimap.position
    if not here:
        return False
    animal = _observe(ui, spawn)
    if animal is None and ui.camera_set(bearing(here, spawn), threshold=12):
        animal = _observe(ui, spawn)
    if animal is None:
        logger.info('T26: no stable Dulu marker from the rear approach')
        return False

    detour = ui.chest_detour
    ui.chest_detour = True
    ui.device.screenshot_interval_set(ui.GOTO_SCREENSHOT_INTERVAL)
    try:
        with ui.joystick:
            rear = _lineup(ui.minimap.position, animal, pen)
            if rear is not None:
                if ui._goto(Waypoint(rear, threshold=1.2, timeout=7.0), end=True) != ['arrive']:
                    return False
                if not ui.camera_set(bearing(ui.minimap.position, animal), threshold=12):
                    return False
                animal = _observe(ui, animal)
                if not animal or _lineup(ui.minimap.position, animal, pen) is not None:
                    logger.info('T26: Dulu moved out of the drive line')
                    return False
            logger.info(f'T26: driving through ({animal[0]:.1f}, {animal[1]:.1f}) to {pen[:2]}')
            if ui._goto(Waypoint(animal, threshold=1.6, timeout=7.0), end=False) != ['arrive']:
                return False
            return ui._goto(Waypoint(pen[:2], threshold=3.0, timeout=14.0), end=True) == ['arrive']
    finally:
        ui.chest_detour = detour
        ui.device.screenshot_interval_set()
