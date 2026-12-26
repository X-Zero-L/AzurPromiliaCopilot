"""Confirm isolated tablet approaches on the two close-set Fris boards."""
import math
import re
import time
from copy import copy
from dataclasses import replace

import cv2
import numpy as np
from alasio.base.timer import Timer
from alasio.logger import logger

from assets.base.popup.asset import GET_REWARD, POPUP_CONFIRM
from assets.kibo.plate.asset import KIBO_PLATE_ICON
from module.base.button import get_button
from module.base.lang import game_lang
from tasks.combat.enemy import enemy_bars
from tasks.explore.minigames.cage_route import _clear_pad, _floor, _level_passage_pad, _samples
from tasks.explore.minigames.camps import _close_plate, _protected
from tasks.explore.minigames.cones import UNREAD
from tasks.explore.minigames.data import minigame_spec
from tasks.explore.minigames.monument import OCR_MONUMENT_PROGRESS, push_aligned
from tasks.map.control.joystick import walk_pulse
from tasks.map.control.waypoint import GotoController
from tasks.map.keywords import Teleport
from tasks.map.minimap.minimap import MinimapTracker
from tasks.map.resource.resource import angle_diff, bearing
from tasks.map.route.navmesh import WATER_TAG
from tasks.map.route.target import select_targets

_NORTH = ((997., 1373.6), (993.7, 1372.4), (991.7, 1370.6))
_NORTHEAST_STOP = (1001.82, 1374.43)
_NORTHEAST = ((999.7, 1374.8), _NORTH[0], (993.7, 1373.), (991.56, 1371.1))
_RIM_STOP = (1001.01, 1375.16)
_RIM_ROUTE = ((1000.76, 1373.91), *_NORTHEAST[1:])
NORTH_PAD = (987.5, 1378.)
# 23:47:45–50: a Lv.62 alert appeared over the broken wall when we
# reached (988.70,1376.60). Stay west until past that stretch.
_PAD_ROUTE = ((986.6, 1374.6), (988., 1373.), (990.95, 1373.45), _NORTHEAST[-1])
_WEST_ROW = (988.58, 1372.53)
_NORTH_ROW = (989.33, 1373.31)
_PAD_BEND = (987.76, 1373.38)
_WEST_TURN = (986.13, 1374.72)
_WEST_STEP = (989.48, 1372.14)
_SOUTH = (988.9, 1364.)
_ALTAR = (676.564, 1096.729)


def _pad_lane(ui, walk, end):
    line = walk.line(NORTH_PAD, end)
    if line.water or line.steep or line.is_blocked or not ui.nav_flight_clear_of_gates(101000, NORTH_PAD, end):
        return False
    for point in (NORTH_PAD, *_samples(NORTH_PAD, end, .4)):
        y = _floor(walk.mesh, point)
        if y is None or not abs(y-171.88) <= .45 or ui.nav_gate_at(101000, point):
            return False
    return True


def monument_target(ui, target):
    """Keep PL20389's identity while landing on the dry northern side of the three tablets."""
    if (target.ref != 20389 or target.plane != 101000 or target.spawner != 13 or game_lang() != 'cn'
            or ui.nav_fly_has_stamina is not False or not ui.collectible_flight_enabled(101000)):
        return target
    spec = minigame_spec(20389)
    if (not spec or spec.forbid_fly or spec.forbid_mount or target != spec.to_route_target()
            or spec.pos != (1000.22, 1374.296, 171.88) or ui.nav_gate_at(101000, target.position)
            or len(spec.objects_by_spawner(6021480)) != 3):
        return target
    walk = ui.nav_walk(101000)
    mesh = getattr(walk, 'mesh', None)
    if mesh is None or mesh.tags is None or mesh.vertex_y is None:
        return target
    y = _floor(mesh, NORTH_PAD)
    if (y is None or not abs(y-171.805) <= .1 or ui._nav_target_has_roof(101000, NORTH_PAD, height=y)
            or not _clear_pad(walk, NORTH_PAD, y) or not _level_passage_pad(mesh, NORTH_PAD, y)):
        return target
    hazards = select_targets(101000, categories=['enemy_fixed', 'enemy_random', 'boss', 'kibo'])
    if any(math.dist(obj.position, NORTH_PAD) < 12. for obj in hazards):
        return target
    for i in range(24):
        angle = math.tau*i/24
        edge = NORTH_PAD[0] + 2.6*math.sin(angle), NORTH_PAD[1] + 2.6*math.cos(angle)
        if not _pad_lane(ui, walk, edge):
            return target
    return replace(target, position=NORTH_PAD, height=y)


def monument_flight(ui, stop, via):
    """Recheck the actual departure. The old flight passed 42cm from group 6202 before landing."""
    from tasks.explore.minigames.dulu import _flank_clearance
    from tasks.explore.minigames.purification_entry import _quiet

    spec = minigame_spec(20389)
    if (not spec or via or stop.position != NORTH_PAD or stop.kind != 'minigame'
            or not stop.target or stop.target.position != NORTH_PAD or ui.minimap.plane != 101000
            or getattr(ui, '_last_fly_lip_target', None) or not ui._has_nav_context()
            or not ui.nav_fly_allowed(101000) or monument_target(ui, spec.to_route_target()) != stop.target):
        return False
    prior = None
    start = ui.minimap.position
    if start is None or not all(map(math.isfinite, start)):
        return False
    # 21:56:11–20: route planning outlasted the landing prior. The
    # tracker needed an unknown and a global fix before it went local.
    # Only wait beside this confirmed node. Neither view counts as
    # either of the two stable observations required for departure.
    node = Teleport.instances.get(1010010)
    altar = (node and node.arrival_plane_id == 101000 and node.landing == _ALTAR
             and math.dist(start, _ALTAR) <= .45)
    skipped = []
    for _ in ui.loop(skip_first=False, timeout=5.):
        if not _quiet(ui) or ui.is_mounted() or ui.is_field_locked_on():
            return False
        image = ui.device.image
        fix = ui.minimap.update(image, rotation=False)
        p = fix.position
        if (fix.plane != 101000 or image is not ui.device.image
                or (p is not None and (not all(map(math.isfinite, p)) or math.dist(start, p) > 2.))):
            return False
        sample = image[120:540:8, 240:1060:8].tobytes()
        if p is None or not fix.local or not (fix.similarity >= .8 and fix.inlier >= .5):
            if (not altar or prior or len(skipped) >= 3
                    or not isinstance(ui.teleports_activated, (set, frozenset)) or node not in ui.teleports_activated
                    or (p is not None and math.dist(p, _ALTAR) > .6)):
                return False
            skipped.append(sample)
            continue
        if skipped:
            floor = _floor(ui.nav_walk(101000).mesh, p)
            tracked = ui.nav_height_here(p)
            if (math.dist(p, _ALTAR) > .6 or floor is None or not abs(floor-node.landing_height) <= .55
                    or (tracked is not None and not abs(floor-tracked) <= 1.25)
                    or not ui.is_hp_bar() or not ui.FLEE_HP < ui.hp_ratio() <= 1.
                    or ui.nav_gate_at(101000, p) or _protected(ui) or _close_plate(image)):
                return False
        if image is not ui.device.image:
            return False
        if sample in skipped:
            continue
        if prior and sample != prior[1] and math.dist(prior[0], p) <= .3:
            break
        prior = p, sample
    else:
        return False
    if skipped:
        logger.info(f'T13 pl=20389: two local fixes after the altar search at {p}')
    walk = ui.nav_walk(101000)
    yaw = bearing(p, NORTH_PAD)
    if (not 41. <= yaw <= 53. or math.dist(p, NORTH_PAD) < 55. or ui.nav_gate_at(101000, p)
            or _flank_clearance(p, NORTH_PAD, [_SOUTH]) < 11.
            or not ui.nav_flight_clear_of_gates(101000, p, NORTH_PAD)
            or ui._nav_target_has_roof(101000, NORTH_PAD, height=stop.target.height, start=p)
            or not ui._should_fly_shortcut(p, NORTH_PAD, [NORTH_PAD], walk=walk, height=stop.target.height)):
        return False
    # 19:31:24: drift of 4.7m after the last boost. Check a longer
    # landing strip even when boosts on the final approach are disabled.
    for error in (-7., 0., 7.):
        angle = math.radians(yaw + error)
        end = NORTH_PAD[0] + 5.25*math.sin(angle), NORTH_PAD[1] + 5.25*math.cos(angle)
        if not _pad_lane(ui, walk, end):
            return False
    logger.info(f'T13 pl=20389: clear northern landing from {p}, heading={yaw:.1f}°')
    return True


def _northern_leg(board, here, end, height):
    from tasks.explore.minigames.monument import _switch_leg

    ui, spec = board.ui, board.spec
    mesh = ui.nav_walk(spec.plane).mesh
    if not _switch_leg(ui, spec, here, end, height, board.tablets):
        return False
    for pos in (here, *_samples(here, end, .25)):
        y = _floor(mesh, pos)
        if (y is None or abs(y - height) > .45 or ui.nav_gate_at(spec.plane, pos)
                or math.dist(pos, _SOUTH) < 7.):
            return False
    return True


def _bend_yaw(tracker, image, fix):
    """Recheck the eastbound turn without updating the position or the shared camera."""
    if (not isinstance(tracker, MinimapTracker) or tracker.result is not fix
            or tracker.map is None or tracker.plane != 101000 or not fix.local
            or not (fix.similarity >= .87 and fix.inlier >= .8)):
        return None
    screen = tracker.update_rotation(image)
    if screen is None or not 137. <= tracker.map.screen_to_bearing(screen) <= 146.:
        return None
    crop = np.ascontiguousarray(tracker.get_minimap(image))
    match = tracker._locate(crop, tracker.get_mask(crop), fix.position, 0.)
    if (not match or match.border or not (match.similarity >= .87 and match.inlier >= .8)
            or not math.dist(fix.position, match.position) <= .12):
        return None
    # 02:57:00: the full cone fell from 55° to 20° at the bend.
    # Disjoint rings still gave 53° and 56°. The resulting southward
    # deviation ended in a battle before the start row could be used.
    local = copy(tracker)
    readings = []
    for band in ((14, 24), (25, 33)):
        local.CONE_RADIUS = band
        screen = local.update_camera(match)
        if screen is None:
            return None
        yaw = local.map.screen_to_bearing(screen)
        if not 51. <= yaw <= 58.:
            return None
        readings.append(yaw)
    if abs(angle_diff(*readings)) <= 3.5:
        return sum(readings)/2.
    return None


def _alert_plate(image):
    """The enlarged card under the moving gold question precedes the elite bar."""
    if getattr(image, 'shape', None) != (720, 1280, 3):
        return False
    r, g, b = cv2.split(image[80:300, 315:1156])
    gold = ((r > 170) & (g > 120) & (cv2.subtract(r, g) > 15)
            & (cv2.subtract(g, b) > 32) & (cv2.subtract(r, b) > 63)).astype(np.uint8)
    closed = cv2.morphologyEx(gold, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    for x, y, w, h, area in cv2.connectedComponentsWithStats(closed)[2][1:].tolist():
        if not (8 <= w <= 19 and 17 <= h <= 34 and 80 <= area <= 310 and .35 <= w/h <= .8):
            continue
        x, y = 315+x+w//2, 80+y+h//2
        # A question alone may be scenery. Look for an enlarged cyan card
        # to its lower right and separate bright level and name lines.
        patch = cv2.cvtColor(image[y+8:y+56, x-3:x+40], cv2.COLOR_RGB2GRAY)
        for template in get_button(KIBO_PLATE_ICON).templates:
            for scale in (1.1, 1.2, 1.3):
                icon = cv2.resize(template.image_luma, None, fx=scale, fy=scale)
                _, score, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(patch, icon, cv2.TM_CCOEFF_NORMED))
                dx, dy = u + icon.shape[1]//2 - 3, v + icon.shape[0]//2 + 8
                if score < .55 or not (11 <= dx <= 24 and 22 <= dy <= 34):
                    continue
                cx, cy = x+dx, y+dy
                tag = image[cy-6:cy+19, cx-40:cx-7].min(axis=2)
                if (16 <= (tag[:12] > 175).sum() <= 84 and (tag[:12] < 135).mean() > .65
                        and 22 <= (tag[12:] > 175).sum() <= 105):
                    return True
    return False


def _west_row(board, fix, image, stamp):
    """Observe the sole prompt on the northwest side. This never authorizes a push."""
    from tasks.explore.minigames.runner import OCR_MG_INTERACT

    ui = board.ui
    if (ui.appear(GET_REWARD) or ui.is_world_dead() or ui.is_fly_up_visible() or ui.joystick.is_down
            or not (fix.similarity >= .85 and fix.inlier >= .75)
            or not .98 <= ui.hp_ratio() <= 1. or not abs(angle_diff(fix.camera, 54.)) <= 6.):
        return None
    tracked = ui.nav_height_here(fix.position)
    if tracked is None or not abs(tracked - 171.88) <= .45:
        return None
    # 02:35:16, 03:44:43 and 10:09:15: the distance label of the tracked objective (406-408m) sits below the
    # start prompt, at a place that moves with the skill buttons of the character on the field
    # ((974, 496), (958, 511), (928, 527)). A bare distance is never an interaction.
    rows = [r for r in OCR_MG_INTERACT.detect_and_ocr(image) if not re.fullmatch(r'[0-9]+m', r.ocr_text.strip())]
    if (len(rows) != 1 or rows[0].ocr_text.strip() != '开启玩法'
            or not getattr(rows[0], 'score', 0.) >= .96
            or not math.dist(rows[0].center, (824, 364)) <= 7.
            or image is not ui.device.image or time.monotonic() - stamp > 1.25):
        return None
    return rows[0]


def _west_arrived(board, origin, here, box):
    """The short step must close the original gap on dry ground, clear of the other tablets."""
    distance = math.dist(origin, here)
    if (not .3 <= distance <= 1.2 or math.dist(here, _WEST_STEP) > .62
            or not 1.4 <= math.dist(here, box[:2]) <= 2.35
            or math.dist(origin, box[:2]) - math.dist(here, box[:2]) < .16
            or abs(angle_diff(bearing(origin, here), bearing(origin, _WEST_STEP))) > 13.):
        return False
    ui, spec = board.ui, board.spec
    walk = ui.nav_walk(spec.plane)
    line = walk.line(origin, here)
    if line.water or line.steep or line.is_blocked or not ui.nav_flight_clear_of_gates(spec.plane, origin, here):
        return False
    for p in (origin, *_samples(origin, here, .12)):
        y = _floor(walk.mesh, p)
        if (y is None or abs(y - box[2]) > .45 or math.dist(p, _SOUTH) < 7.
                or ui.nav_gate_at(spec.plane, p)
                or any(math.dist(p, t[:2]) < (1.4 if t[:2] == box[:2] else 3.) for t in board.tablets)):
            return False
    route = walk.mesh.route(origin, here, heights=(_floor(walk.mesh, origin), y), radius=.15)
    return route.status == 'mesh' and route.points == [here] and not hasattr(route.points[0], 'kind')


def start_from_east(board, step):
    """PL20389: approach the exposed first tablet before entering the gap between three stones."""
    from tasks.explore.minigames.monument import _switch_leg
    from tasks.explore.minigames.runner import OCR_MG_INTERACT

    ui, spec = board.ui, board.spec
    box = step['box_pos']
    origin = ui.minimap.position
    if (spec.id != 20389 or spec.plane != 101000 or spec.type != 13 or box != (990.123, 1370.417, 171.88)
            or origin is None):
        return None
    # 06:18:59 the ordinary two-stage walk passed the safe eastern
    # stance and reached the elite group at the south edge of the board.
    # 10:41:26: a second landing left the player 1.62 m from the
    # original northern stop. The fallback dash ended at (991.98,
    # 1368.73), with two tablets in reach and a nearby hostile bar.
    # 16:25:12: one metre northwest of the other landing the mesh
    # turned at (1000.92,1374.80) on both straight approaches.
    pad = game_lang() == 'cn' and math.dist(origin, NORTH_PAD) <= 2.6
    rim = math.dist(origin, _RIM_STOP) <= .22
    anchor = origin if pad else _RIM_STOP if rim else _NORTHEAST_STOP
    northeast = pad or rim or math.dist(origin, _NORTHEAST_STOP) <= .45
    north = northeast or math.dist(origin, (1000.3, 1375.)) <= 1.
    if not north and math.dist(origin, (992.67, 1369.27)) > 1.:
        # 19:31:29–35: (1001.92,1375.19) is off the mesh on the
        # broken wall. The fallback dash headed south, hit the steps
        # and lost health before recrossing the water to the north.
        if (game_lang() == 'cn' and spec == minigame_spec(20389)
                and 1001.7 <= origin[0] <= 1003.9 and 1375. <= origin[1] <= 1377.8):
            logger.info(f'T13 pl=20389: stop on the eastern wall at {origin}')
            return False
        return None
    route = _RIM_ROUTE if rim else _NORTHEAST if northeast else _NORTH if north else ()
    if pad:
        # The western landing already lies on the new approach. Do not
        # walk back towards the wall before checking the first segment.
        direct = math.dist(origin, NORTH_PAD) <= .8 or math.dist(origin, (986.87, 1376.79)) <= .45
        route = _PAD_ROUTE if direct else (NORTH_PAD, *_PAD_ROUTE)
    # 03:09:20: at (991.04,1368.50) two tablets were within
    # 2.3 m. The character took damage beside the southern encounter.
    # Move north of that stance. Never use a start prompt to push.
    east = _NORTHEAST[-1] if northeast else _NORTH[-1]
    if not ui._has_nav_context() or len(board.tablets) != 3:
        return False
    walk = ui.nav_walk(spec.plane)
    mesh = getattr(walk, 'mesh', None)
    if mesh is None or mesh.tags is None or mesh.vertex_y is None:
        return False
    if northeast and (spec != minigame_spec(20389) or board.solved or board.raised
                      or board.tablets != [spec.object_world_pos(o) for o in spec.objects_by_spawner(6021480)]
                      or not _northern_leg(board, origin, route[0], box[2])):
        return False
    previous = health = None
    if northeast:
        # Record the landing health before waiting out the last
        # movement frame. Never start the walk after a hit.
        if (getattr(ui.device.image, 'shape', None) != (720, 1280, 3) or not ui.is_in_main()
                or board._active() or ui.appear(POPUP_CONFIRM) or ui.is_mounted() or ui.is_flying()
                or not ui.is_hp_bar() or ui.is_field_combat() or ui.is_auto_fighting() or ui.is_combo()
                or ui.is_field_locked_on() or _protected(ui) or _close_plate(ui.device.image)):
            return False
        health = ui.hp_ratio()
        if not ui.FLEE_HP < health <= 1.:
            return False
    moved = False
    last = pending = None
    settling = None
    west = seen = approach = None
    steps = unread = 0
    quiet_deadline = time.monotonic() + 4.
    for _ in ui.loop(skip_first=False, timeout=54. if north else 12.):
        stamp = time.monotonic() if pad and steps else None
        image = ui.device.image
        if (getattr(image, 'shape', None) != (720, 1280, 3) or not ui.is_in_main() or board._active()
                or ui.appear(POPUP_CONFIRM) or ui.is_flying() or ui.is_mounted() or ui.is_field_combat()
                or ui.is_auto_fighting() or ui.is_combo() or not ui.is_hp_bar()):
            return False
        hp = ui.hp_ratio()
        if hp <= ui.FLEE_HP or (health is not None and hp < health - .01):
            return False
        health = max(health or 0., hp)
        fix = ui.minimap.update(image, rotation=False)
        here = fix.position
        if (not fix.local or fix.plane != spec.plane or here is None or not all(map(math.isfinite, here))
                or fix.similarity < .68
                or fix.inlier < .42 or _protected(ui) or _close_plate(image)
                or ui.nav_gate_at(spec.plane, here) or math.dist(here, _SOUTH) < 5.65):
            return False
        floor = _floor(mesh, here)
        if floor is None or abs(floor - box[2]) > .45:
            return False
        if northeast and (ui.is_field_locked_on() or not ui.FLEE_HP < hp <= 1. or hp < health
                          or not steps and time.monotonic() >= quiet_deadline
                          or any(math.dist(here, p[:2]) < 1.4 for p in board.tablets)):
            return False
        if pad and _alert_plate(image):
            logger.info(f'T13 pl=20389: alert kibo plate on northern approach at {here}')
            return False
        if enemy_bars(image):
            # Only wait stationary at the new landing. A bar on the
            # walk, or any of the other safety signals, always aborts.
            if not northeast or steps or math.dist(here, anchor) > .85:
                logger.info(f'T13 pl=20389: enemy bar on approach at {here}, steps={steps}')
                return False
            previous = None
            continue
        if settling is not None:
            # Keep all field checks active during the coast. None of
            # these frames can confirm the next step or a start prompt.
            if settling.reached():
                settling = None
            continue
        # 00:38:51–54: the row was visible on the near side of the
        # pavement. A 900 ms east step lost the prompt before the next
        # turn, then stalled. The starting gap of 2.6 m is too far to
        # click. Use the row only to choose a shorter approach.
        if (approach is None and pad and route == _PAD_ROUTE[-2:] and steps and fix.camera is not None
                and fix.similarity >= .85 and fix.inlier >= .75 and hp >= .98):
            distance = math.dist(here, box[:2])
            if math.dist(here, _WEST_ROW) <= .15 and 2.4 < distance <= 2.8:
                approach = _WEST_ROW
            # At 02:35:16 the next eastbound pulse lost the row. The
            # north side can reach the same dry stance in one short step.
            elif math.dist(here, _NORTH_ROW) <= .15 and 2.85 <= distance <= 3.15:
                approach = _NORTH_ROW
        if approach is not None:
            from tasks.explore.minigames.monument_corner import _steady
            from tasks.map.control.waypoint import MotionModel

            if (fix.camera is None or not math.isfinite(fix.camera) or math.dist(here, _SOUTH) < 7.
                    or math.dist(here, last) > 2. or not _northern_leg(board, approach, _WEST_STEP, box[2])
                    or (west is None and math.dist(here, approach) > .15)):
                return False
            if west is not None and not _west_arrived(board, west, here, box):
                return False
            row = _west_row(board, fix, image, stamp)
            if row is None:
                return False
            current = here, fix.camera, image[120:540:8, 240:1060:8].copy()
            if (seen is None or not 0. < stamp - seen[0] <= 2. or not _steady(seen[1], current)
                    or math.dist(row.center, seen[2]) > 5.):
                seen = stamp, current, row.center
                previous = None
                continue
            if west is not None:
                if image is not ui.device.image or time.monotonic() - stamp > 1.25:
                    return False
                logger.info(f'T13 pl=20389: verified isolated northwest start at {here}')
                ui.device.click(row.button)
                return True
            if (steps >= 14 or pending is None or math.dist(here, route[0]) > pending - .12
                    or not _northern_leg(board, here, _WEST_STEP, box[2])):
                return False
            distance = math.dist(here, _WEST_STEP)
            cap = 620 if approach == _NORTH_ROW else 520
            ms = min(cap, round((distance - .36) * 1000 / MotionModel.WALK_SPEED))
            if not 300 <= ms <= cap or image is not ui.device.image or time.monotonic() - stamp > 1.25:
                return False
            logger.info(f'T13 pl=20389: short approach from the northwest at {here}, {ms}ms')
            walk_pulse(ui.device, bearing(here, _WEST_STEP) - fix.camera - GotoController.CONE_OFFSET, ms)
            ui._mg_settle(.45)
            west = last = here
            steps += 1
            seen = previous = None
            continue
        seen = None
        if route:
            from tasks.explore.minigames.monument_corner import _steady
            from tasks.map.control.waypoint import MotionModel

            drift = 2. if steps else (.85 if northeast else .45)
            if (fix.camera is None or not math.isfinite(fix.camera) or math.dist(here, _SOUTH) < 7.
                    or math.dist(here, last or origin) > drift):
                return False
            corrected = None
            if (pad and steps and route == _PAD_ROUTE[-3:] and math.dist(here, _PAD_BEND) <= .18
                    and 16. <= fix.camera <= 29.):
                corrected = _bend_yaw(ui.minimap, image, fix)
                if (hp < .98 or ui.joystick.is_down or ui.appear(GET_REWARD)
                        or ui.is_world_dead() or ui.is_fly_up_visible() or image is not ui.device.image):
                    return False
                unread = unread + 1 if corrected is None else 0
                if unread > UNREAD:
                    return False
                if unread:
                    previous = None
                    continue
            current = here, fix.camera, image[120:540:8, 240:1060:8].copy(), corrected, stamp
            if not _steady(previous, current):
                previous = current
                continue
            if corrected is not None and (previous[3] is None or not 0. < stamp-previous[4] <= 2.
                                          or abs(angle_diff(corrected, previous[3])) > 2.):
                previous = current
                continue
            previous = None
            gap = math.dist(here, route[0])
            if pending is not None and gap > pending - .12:
                return False
            ui.nav_height_track(here)
            if gap <= .8:
                route = route[1:]
                if not route:
                    moved = True
                    continue
                gap = math.dist(here, route[0])
            if steps >= 14 or not _northern_leg(board, here, route[0], box[2]):
                return False
            camera = fix.camera
            if corrected is not None:
                if (route[0] != _PAD_ROUTE[-2] or image is not ui.device.image
                        or time.monotonic() - stamp > 1.25):
                    return False
                camera = corrected
                logger.info(f'T13 pl=20389: verified turn at {here}, cone={camera:.1f}° instead of {fix.camera:.1f}°')
            steps += 1
            last, pending = here, gap
            duration = min(900, max(180, round(1000 * (gap - .28) / MotionModel.WALK_SPEED)))
            logger.info(f'T13 pl=20389: approach from the north via {route[0]} at {here}')
            walk_pulse(ui.device, bearing(here, route[0]) - camera - GotoController.CONE_OFFSET, duration)
            if pad and route[0] == _PAD_ROUTE[1] and math.dist(here, _WEST_TURN) <= .3:
                # 05:10:56.162: the first bar appeared during the wait
                # after turning southeast and was gone on the next frame.
                settling = Timer(.45, count=3).start()
            else:
                ui._mg_settle(.45)
            continue
        if north and (math.dist(here, east) > .8 or math.dist(here, _SOUTH) < 7.):
            return False
        rows = [r for r in OCR_MG_INTERACT.detect_and_ocr(image) if 300 <= r.center[1] <= 427]
        if rows and (len(rows) != 1 or rows[0].ocr_text.strip() != '开启玩法'
                     or math.dist(rows[0].center, (823, 364)) > 20.):
            return False
        sample = image[120:540:8, 240:1060:8].tobytes()
        row = rows[0] if rows else None
        if (previous is not None and previous[2] != sample and math.dist(previous[0], here) <= .25
                and bool(previous[1]) == bool(row)):
            if row:
                if (math.dist(row.center, previous[1].center) > 6.
                        or not 1. <= math.dist(here, box[:2]) <= 2.35
                        or any(math.dist(here, t[:2]) < 3. for t in board.tablets if t[:2] != box[:2])):
                    return False
                logger.info(f'T13 pl=20389: start from the isolated east side at {here}')
                ui.device.click(row.button)
                return True
            if not moved:
                if (math.dist(here, (992.67, 1369.27)) > 1.
                        or not _switch_leg(ui, spec, here, east, box[2], board.tablets)):
                    return False
                logger.info(f'T13 pl=20389: approaching the first tablet from {here} via {east}')
                board._walk((*east, box[2]), threshold=.45)
                moved, previous = True, None
                continue
        previous = here, row, sample
    return False


def separate_final_pair(board, step, other):
    """Only reposition. The caller still requires the original full push checks."""
    from tasks.explore.minigames.runner import OCR_MG_INTERACT, parse_progress_pair

    ui, spec = board.ui, board.spec
    box = step['box_pos']
    if step['to_pos'][:2] not in board.goals or other not in board.goals or spec.plane != 101000:
        return False
    mesh = getattr(ui.nav_walk(spec.plane), 'mesh', None)
    if mesh is None or mesh.tags is None or mesh.vertex_y is None:
        return False
    previous = None
    for _ in ui.loop(skip_first=False, timeout=4.5):
        image = ui.device.image
        if (getattr(image, 'shape', None) != (720, 1280, 3) or not ui.is_in_main() or not board._active()
                or ui.is_field_combat() or ui.appear(POPUP_CONFIRM) or ui.is_flying() or ui.is_mounted()):
            return False
        fix = ui.minimap.update(image, rotation=False)
        here = fix.position
        if (not fix.local or fix.plane != spec.plane or here is None or fix.camera is None
                or fix.similarity < .68 or fix.inlier < .42 or math.dist(here, (905.45, -13.82)) > .25
                or abs(angle_diff(fix.camera, bearing(box, step['to_pos']))) > 18.
                or not push_aligned(here, step)):
            return False
        gap = math.dist(here, box[:2])
        # 20:43:05: the walk into the gap stopped at (905.67, -13.92), 1.75 m from the box but 1.48 m from the
        # other tablet, with no row at all. Step towards the box whenever the other tablet is as near or nearer.
        if not 1.4 <= gap <= 1.95 or math.dist(here, other) - gap >= .12:
            return False
        # A lower level at 234.8m overlaps the board. Verify the 245.22m
        # layer, one occupied goal and one exact row before a short step.
        height = ui.nav_height_here(here)
        if (height is None or abs(height - box[2]) > .8 or ui.nav_gate_at(spec.plane, here)
                or parse_progress_pair(OCR_MONUMENT_PROGRESS.ocr_single_line(image)) != (1, 2)):
            return False
        rows = [r for r in OCR_MG_INTERACT.detect_and_ocr(image) if 300 <= r.center[1] <= 427]
        if len(rows) > 1 or (rows and (rows[0].ocr_text.strip() != '推动'
                                       or math.dist(rows[0].center, (809, 364)) > 12)):
            return False
        centre = rows[0].center if rows else None
        sample = image[120:540:8, 240:1060:8].tobytes()
        if previous is not None:
            if (math.dist(previous[0], here) > .14 or abs(angle_diff(previous[1], fix.camera)) > 6.
                    or (previous[2] is None) != (centre is None)
                    or (centre is not None and math.dist(previous[2], centre) > 5.)):
                return False
            if sample == previous[3]:
                continue
            end = tuple(x + .45 * (b - x) / gap for x, b in zip(here, box))
            if not ui.nav_flight_clear_of_gates(spec.plane, here, end):
                return False
            for p in (here, *_samples(here, end, .08)):
                if ((p is not here and math.dist(p, other) < 1.3)
                        or any(math.dist(p, q[:2]) < 1.4 for q in board.raised)
                        or not any(mesh.contains(t, p) and mesh.tags[t] != WATER_TAG
                                   and abs(mesh.height(t, p) - box[2]) <= .5 for t in mesh.candidates(p))):
                    return False
            logger.info(f'T13 pl=20388: separating the last two push distances from {here}')
            walk_pulse(ui.device, bearing(here, box) - fix.camera - GotoController.CONE_OFFSET, 135)
            ui._mg_settle(.55)
            return True
        previous = here, fix.camera, centre, sample
    return False
