"""PL20385: recheck the west turn after the first tablet has moved, without touching the switch."""
import math
import time
from copy import copy
from types import SimpleNamespace

from alasio.base.timer import Timer
from alasio.logger import logger

from module.base.lang import game_lang
from tasks.explore.minigames import monument, monument_corner
from tasks.explore.minigames.cones import Blinks
from tasks.explore.minigames.data import minigame_spec
from tasks.map.control.joystick import walk_pulse
from tasks.map.control.waypoint import GotoController
from tasks.map.minimap.minimap import MinimapTracker
from tasks.map.resource.const import MINIMAP_CENTER_OFFSET
from tasks.map.resource.resource import angle_diff, bearing

CORNER_STOP = (121.24, 1225.04)
MOVED = (118.886, 1223.098, 250.53)
SWITCH = (121.812, 1222.436, 250.53)


def _layout(board, point):
    return (board.spec.id == 20385 and game_lang() == 'cn' and board.spec == minigame_spec(20385)
            and board.solved == 0 and point == SWITCH
            and len(board.tablets) == 2 and set(board.tablets) == {MOVED, (120.871, 1231.876, 251.09)}
            and set(board.raised) == {SWITCH, (104.255, 1226.407, 250.53)})


def _camera(tracker, image, here):
    """The outer 46–56 px band read 74–80° at this bend, the two inner rings both read 31–33°."""
    if (not isinstance(tracker, MinimapTracker) or tracker.map is None or tracker.plane != 101000
            or tracker.result.position != here or not tracker.result.local):
        return None
    reader = copy(tracker)
    u, v = reader.map.world_to_image(*here)
    dx, dy = MINIMAP_CENTER_OFFSET
    x, y = round(u - dx - .5), round(v - dy - .5)
    r = reader.RADIUS
    chart = reader.map.image
    if not (r <= x < chart.shape[1] - r and r <= y < chart.shape[0] - r):
        return None
    match = SimpleNamespace(crop=reader.get_minimap(image), patch=chart[y-r:y+r+1, x-r:x+r+1])
    cones = []
    for band in ((14, 25), (26, 36)):
        reader.CONE_RADIUS = band
        screen = reader.update_camera(match)
        if screen is None or not math.isfinite(screen):
            return None
        cones.append(reader.map.screen_to_bearing(screen))
    if abs(angle_diff(*cones)) > 4. or not all(26. <= a <= 38. for a in cones):
        return None
    return sum(cones) / 2.


def _path(board, start):
    """Apply the original board, gate, obstacle and tablet checks to both sides and the coast."""
    ui = board.ui
    end = monument._PRESS_STANCE
    angle = math.radians(bearing(start, end))
    dx, dz = math.sin(angle), math.cos(angle)
    blockers = [*board.tablets, *board.raised]
    for side in (-.2, 0., .2):
        a = start[0] + side * dz, start[1] - side * dx
        b = end[0] + side * dz, end[1] - side * dx
        for dest in (b, (b[0] + .3 * dx, b[1] + .3 * dz)):
            if (ui.nav_gate_at(101000, dest)
                    or not monument._switch_leg(ui, board.spec, a, dest, SWITCH[2], blockers)):
                return False
    return True


def _view(board):
    from tasks.explore.minigames.runner import OCR_MG_INTERACT, parse_progress_pair

    ui = board.ui
    result = monument_corner._observation(board, MOVED)
    if not result or ui.is_field_locked_on() or not ui.is_hp_bar() or not .98 <= ui.hp_ratio() <= 1.:
        return None
    here, _, sample = result
    image = ui.device.image
    if parse_progress_pair(monument.OCR_MONUMENT_PROGRESS.ocr_single_line(image)) != (0, 2):
        return None
    rows = [r for r in OCR_MG_INTERACT.detect_and_ocr(image) if 300 <= r.center[1] <= 427]
    if (len(rows) != 1 or (rows[0].ocr_text or '').strip() not in monument.PRESS
            or rows[0].score < .90 or math.dist(rows[0].center, (808, 364)) > 8.):
        return None
    return here, _camera(ui.minimap, image, here), sample


def finish_west_turn(board, point):
    """One bounded horizontal step. The caller must independently verify the pillar and its colour."""
    ui = board.ui
    if (not _layout(board, point) or not ui._has_nav_context() or ui.minimap.position is None
            or math.dist(ui.minimap.position, CORNER_STOP) > .35):
        return False
    previous = origin = None
    end = monument._PRESS_STANCE
    deadline = time.monotonic() + 12.
    blinks = Blinks(board.spec.id)
    for _ in ui.loop(skip_first=False, timeout=Timer(12., count=3)):
        observed = _view(board)
        if observed is None or not _layout(board, point) or time.monotonic() >= deadline:
            return False
        here, camera, _ = observed
        if blinks.passes(camera):
            previous = None
            continue
        if camera is None:
            return False
        gap = math.dist(here, end)
        if origin is None:
            if (math.dist(here, CORNER_STOP) > .25 or not .95 < math.dist(here, monument._WEST_CORNERS[2]) <= 1.4
                    or not 1.08 <= gap <= 1.36 or not 2.45 < math.dist(here, point[:2]) <= 3.):
                return False
        else:
            advance = math.dist(origin, end) - gap
            if (math.dist(here, origin) > 1.6 or advance < -.12
                    or abs(angle_diff(bearing(origin, here), bearing(origin, end))) > 16. and advance > .15):
                return False
            if gap > .65 or not 1.4 <= math.dist(here, point[:2]) <= 2.4:
                previous = None
                continue
        if not monument_corner._steady(previous, observed):
            previous = observed
            continue
        if origin is not None:
            return all(math.dist(here, p[:2]) > 2.8 for p in board.tablets)
        if not _path(board, here) or time.monotonic() >= deadline:
            return False
        heading = angle_diff(bearing(here, end), camera + GotoController.CONE_OFFSET)
        duration = min(540, round((gap - .15) * 1000 / 2.))
        logger.info(f'T13 pl=20385: finish west turn from {here}, camera {camera:.1f}, {duration}ms')
        walk_pulse(ui.device, heading, duration)
        origin, previous = here, None
    return False
