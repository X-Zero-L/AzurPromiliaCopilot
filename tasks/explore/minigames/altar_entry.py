"""Use the side of the main pillar where the activation prompt was visible."""
import math
import time
from dataclasses import replace

from alasio.base.timer import Timer
from alasio.logger import logger

from assets.base.popup.asset import GET_REWARD, POPUP_CONFIRM
from module.base.lang import game_lang
from tasks.explore.minigames.cage_route import _clear_pad, _floor, _samples
from tasks.explore.minigames.camp_chest import _saddle_colour
from tasks.explore.minigames.cones import UNREAD, cones
from tasks.explore.minigames.data import minigame_spec
from tasks.explore.minigames.photo_arrow import _arrow
from tasks.map.control.joystick import walk_pulse
from tasks.map.control.waypoint import GotoController, MotionModel
from tasks.map.resource.resource import angle_diff, bearing
from tasks.map.route.navmesh import WATER_TAG

_STAIRS = (-461.71, 411.484)
_ENTRIES = {
    12062: ((-465.56, 414.179, 120.043), (-464.39, 413.36)),
    10200: ((-532.06, -28.14, 161.496), (-531.05, -26.74)),
}


def _lane(ui, plane, walk, start, end, pillar):
    line = walk.line(start, end)
    if (line.water or line.steep or line.is_blocked or not ui.nav_flight_clear_of_gates(plane, start, end)
            or ui.nav_gate_at(plane, start) or ui.nav_gate_at(plane, end)):
        return None
    for point in (start, *_samples(start, end, .2)):
        y = _floor(walk.mesh, point)
        if y is None or not abs(y - pillar[2]) <= .55 or math.dist(point, pillar[:2]) < 1.3:
            return None
    route = walk.mesh.route(start, end, heights=(_floor(walk.mesh, start), y), radius=.15)
    return y if route.status == 'mesh' and route.points == [end] else None


def stair_target(ui, target):
    """PL12062: the flight from the northwest landed on the pillar itself. Stop on the southeast lawn."""
    if (target.ref != 12062 or target.plane != 100000 or game_lang() != 'cn'
            or ui.nav_fly_has_stamina is not False or not ui.collectible_flight_enabled(target.plane)):
        return target
    spec = minigame_spec(12062)
    pillar, end = _ENTRIES[12062]
    objects = spec.objects_by_tag('main')
    if (spec.forbid_fly or spec.forbid_mount or target != spec.to_route_target()
            or len(objects) != 1 or spec.object_world_pos(objects[0]) != pillar):
        return target
    walk = ui.nav_walk(target.plane)
    mesh = getattr(walk, 'mesh', None)
    if mesh is None or mesh.tags is None or mesh.vertex_y is None:
        return target
    y = _floor(mesh, _STAIRS)
    if (y is None or not _clear_pad(walk, _STAIRS, y) or ui._nav_target_has_roof(target.plane, _STAIRS, height=y)
            or ui.nav_gate_at(target.plane, target.position)
            or _lane(ui, target.plane, walk, _STAIRS, end, pillar) is None):
        return target
    return replace(target, position=_STAIRS, height=y)


def _east_floor(ui, walk, start, end, pillar):
    """Keep the short turn on the 161 m bank, above water and below the 293 m shelf."""
    segment = walk.line(start, end)
    if (segment.water or segment.steep or segment.is_blocked
            or not ui.nav_flight_clear_of_gates(100000, start, end)):
        return False
    mesh = walk.mesh
    for p in (start, *_samples(start, end, .08)):
        layers = [t for t in mesh.candidates(p) if mesh.contains(t, p)]
        lower = [t for t in layers if abs(mesh.height(t, p) - pillar[2]) <= .35]
        if (not lower or any(mesh.tags[t] == WATER_TAG for t in lower)
                or any(t not in lower and mesh.height(t, p) < 290. for t in layers)
                or ui.nav_gate_at(100000, p) or math.dist(p, pillar[:2]) < 1.25):
            return False
    route = mesh.route(start, end, heights=(pillar[2], pillar[2]), radius=.1)
    return route.status == 'mesh' and route.points == [end] and not hasattr(route.points[0], 'kind')


def face_east_side(ui, spec, pillar, here):
    """PL10200 at 17:37. The fresh cone read 208°, but the next walk used 63° and left interaction range."""
    from tasks.explore.minigames.altar import _active, _quiet_entrance
    from tasks.explore.minigames.runner import OCR_MG_INTERACT

    if math.dist(here, (-530.49, -27.41)) > .28:
        return None
    if (spec != minigame_spec(10200) or game_lang() != 'cn' or pillar != _ENTRIES[10200][0]
            or not ui._has_nav_context() or ui.nav_gate_at(100000, pillar[:2])):
        return False
    walk = ui.nav_walk(100000)
    mesh = getattr(walk, 'mesh', None)
    if mesh is None or mesh.tags is None or mesh.vertex_y is None:
        return False
    origin = previous = None
    unread = 0
    for _ in ui.loop(skip_first=False, timeout=Timer(9., count=4)):
        stamp = time.monotonic()
        image = ui.device.image
        if (getattr(image, 'shape', None) != (720, 1280, 3) or _active(ui) or not _quiet_entrance(ui)
                or ui.is_world_dead() or ui.appear(GET_REWARD) or ui.is_field_locked_on() or ui.joystick.is_down
                or not ui.is_hp_bar() or ui.hp_ratio() != 1. or _saddle_colour(image) != 'white'):
            return False
        fix = ui.minimap.update(image, rotation=True)
        p = fix.position
        if (not fix.local or fix.plane != 100000 or p is None or fix.camera is None
                or not (fix.similarity >= .9 and fix.inlier >= .6 and math.dist(p, here) <= .34)
                or not 1.32 <= math.dist(p, pillar[:2]) <= 2. or ui.nav_gate_at(100000, p)):
            return False
        tracked = ui.nav_height_here(p)
        if tracked is None or not abs(tracked - pillar[2]) <= .4:
            return False
        inner, _ = cones(ui.minimap, image, fix)
        rotation = _arrow(ui.minimap, image)
        unread = unread + 1 if inner is None else 0
        if 0 < unread <= UNREAD:
            previous = None
            continue
        if (inner is None or not abs(angle_diff(inner, fix.camera)) <= 6. or rotation is None
                or (fix.rotation is not None and not abs(angle_diff(rotation, fix.rotation)) <= 6.)):
            return False
        rows = OCR_MG_INTERACT.detect_and_ocr(image)
        if rows and (len(rows) != 1 or rows[0].ocr_text.strip() != '开启' or not rows[0].score >= .94
                     or math.dist(rows[0].center, (808, 364)) > 8.):
            return False
        if rows:
            # 20:57:46-47 (mg-altar7): 开启 stood in its slot on two reads, but the stance checks below
            # (a static view is not "settled") refused it. The prompt is the game's word that the pillar is in
            # reach: hand it to the activation routine, which reads it twice before the tap.
            return True
        aim = bearing(p, pillar)
        error = abs(angle_diff(aim, rotation))
        if origin is not None:
            if math.dist(origin, p) > .32 or not _east_floor(ui, walk, origin, p, pillar):
                return False
            # After the turn only the prompt (returned above) ends the wait.
            previous = None
            continue
        if not error >= 45.:
            return False
        # 23:28:52 (mg-altar7): the following pet wags in mid-view; a still hero and camera are the settled stance.
        if (previous and .1 <= stamp-previous[0] <= 2.5 and math.dist(previous[1], p) <= .16
                and abs(angle_diff(previous[2], inner)) <= 5. and abs(angle_diff(previous[3], rotation)) <= 6.):
            for delta in (-10., 0., 10.):
                yaw = math.radians(aim + delta)
                end = p[0] + .36 * math.sin(yaw), p[1] + .36 * math.cos(yaw)
                if not _east_floor(ui, walk, p, end, pillar):
                    return False
            if image is not ui.device.image or time.monotonic() - stamp > 1.5:
                return False
            walk_pulse(ui.device, angle_diff(aim, inner + GotoController.CONE_OFFSET), 85)
            origin, previous = p, None
            continue
        if image is not ui.device.image or time.monotonic() - stamp > 1.5:
            return False
        previous = stamp, p, inner, rotation
    return False


def _start_row(image):
    from tasks.explore.minigames.runner import OCR_MG_INTERACT

    rows = [r for r in OCR_MG_INTERACT.detect_and_ocr(image) if (r.ocr_text or '').strip() == '开启']
    return rows[0] if len(rows) == 1 and math.dist(rows[0].center, (808, 364)) <= 12. else None


def _walk_stairs(ui, spec, walk, initial):
    """Wait for a stable view of the actual terrace, then stop short of the pillar."""
    from tasks.explore.minigames.altar import _active, _quiet_entrance

    pillar, end = _ENTRIES[12062]
    deadline = time.monotonic() + 30.
    peak = 0.
    origin = initial
    limit = 1.1
    seen = None
    for step in range(9):
        previous = None
        stable = 0
        for _ in ui.loop(skip_first=False, timeout=Timer(7., count=4)):
            image = ui.device.image
            # 08:18:27 (wave cl): one measured step from 3.56 m and 开启 stood in its slot, but the walking
            # camera kept the view unsettled and the stairs walk gave up 2 s later. The prompt is the goal:
            # stop here and let the entrance read it twice.
            row = (_start_row(image) if step and getattr(image, 'shape', ()) == (720, 1280, 3)
                   and ui.is_in_main() and not ui.appear(POPUP_CONFIRM) and not _active(ui) else None)
            if row is not None:
                if seen is not None and math.dist(seen, row.center) <= 8.:
                    logger.info('T14 pl=12062: 开启 in reach on the stairs, opening there')
                    ui.device.click(row.button)
                    # 10:50 (wave 7b): the challenge header came ~2 s after the tap; read at .85 s the altar
                    # still looked unopened and pressed again into an active challenge. Wait for it.
                    for _ in ui.loop(skip_first=True, timeout=Timer(5., count=3)):
                        if _active(ui):
                            break
                    return True
                seen = row.center
                continue
            seen = None
            if (time.monotonic() >= deadline or getattr(image, 'shape', ()) != (720, 1280, 3)
                    or _active(ui) or not _quiet_entrance(ui) or ui.is_field_locked_on() or ui.is_world_dead()
                    or ui.is_fly_up_visible() or ui.joystick.is_down or _saddle_colour(image) != 'white'
                    or not ui.is_hp_bar()):
                return False
            hp = ui.hp_ratio()
            if not .45 < hp <= 1. or hp < peak:
                return False
            peak = hp
            fix = ui.minimap.update(image, rotation=False)
            p = fix.position
            if (p is None or not fix.local or fix.plane != spec.plane or not all(map(math.isfinite, p))
                    or not (fix.similarity >= .8 and fix.inlier >= .5) or fix.camera is None
                    or not math.isfinite(fix.camera) or math.dist(p, origin) > limit
                    or ui.nav_gate_at(spec.plane, p)):
                return False
            y = _floor(walk.mesh, p)
            tracked = ui.nav_height_here(p)
            if (y is None or not abs(y - pillar[2]) <= .55 or tracked is None or not abs(tracked - y) <= .55
                    or math.dist(p, pillar[:2]) < 1.3):
                return False
            gap = math.dist(p, end)
            if step:
                dx, dz = end[0] - origin[0], end[1] - origin[1]
                lateral = abs(dx * (p[1] - origin[1]) - dz * (p[0] - origin[0])) / math.hypot(dx, dz)
                if lateral > .42 or gap > math.dist(origin, end) + .12:
                    return False
                if gap > math.dist(origin, end) - .08:
                    previous = None
                    stable = 0
                    continue
            # 23:28:52 (mg-altar7): the pet wagging beside the hero changed 440-2400 view cells between still
            # frames and the stance never settled; a still hero and camera are enough.
            if previous and math.dist(previous[0], p) <= .2 and abs(angle_diff(previous[1], fix.camera)) <= 7.:
                stable += 1
                if stable >= 2:
                    break
            else:
                stable = 0
            previous = p, fix.camera
        else:
            return False
        if step and _lane(ui, spec.plane, walk, origin, p, pillar) is None:
            return False
        if gap <= .45 and math.dist(p, pillar[:2]) <= 2.2:
            logger.info(f'T14 pl=12062: confirmed activation side at {p}')
            return True
        if (step == 8 or gap > 5.5 or _lane(ui, spec.plane, walk, p, end, pillar) is None
                or time.monotonic() >= deadline):
            return False
        # A long walk started during descent remained 1.93 m short even
        # though 开启 briefly appeared. Only an observed step permits another.
        travel = min(.72, gap - .25)
        limit = min(gap + .08, travel * 1.4 + .20)
        heading = angle_diff(bearing(p, end), fix.camera + GotoController.CONE_OFFSET)
        logger.info(f'T14 pl=12062: measured step from {p} towards {end}, gap={gap:.2f}m')
        walk_pulse(ui.device, heading, round(1000 * travel / MotionModel.WALK_SPEED))
        origin = p
    return False


def approach_main(ui, spec, pillar):
    """Walk only from a confirmed dry approach. The caller must still check the activation row."""
    from tasks.explore.minigames.altar import _active, _quiet_entrance

    if (game_lang() != 'cn' or spec.id not in _ENTRIES or spec != minigame_spec(spec.id)
            or _ENTRIES[spec.id][0] != pillar or not ui._has_nav_context()):
        return None
    end = _ENTRIES[spec.id][1]
    walk = ui.nav_walk(spec.plane)
    mesh = getattr(walk, 'mesh', None)
    if mesh is None or mesh.tags is None or mesh.vertex_y is None:
        return None
    initial = ui.minimap.position
    # Keep other approaches and a live, partially solved round unchanged.
    if initial is None or math.dist(initial, end) > 5.5 or _active(ui):
        return None
    if spec.id == 10200 and (initial[0] < -531.75 or initial[1] < -27.1):
        return None
    ui._mg_dismount()
    if (spec.id == 12062 and math.dist(initial, _STAIRS) <= 2.25
            and getattr(ui.device.image, 'shape', ()) == (720, 1280, 3)):
        return _walk_stairs(ui, spec, walk, initial)
    previous = None
    for _ in ui.loop(skip_first=False, timeout=4.):
        if _active(ui) or not _quiet_entrance(ui):
            return False
        fix = ui.minimap.update(ui.device.image, rotation=False)
        p = fix.position
        if (p is None or not fix.local or fix.plane != spec.plane or not (fix.similarity >= .8 and fix.inlier >= .5)
                or math.dist(p, initial) > 1.1 or math.dist(p, end) > 6.):
            return False
        if previous is None or math.dist(p, previous) > .25:
            previous = p
            continue
        if math.dist(p, end) <= .35:
            return None
        y = _lane(ui, spec.plane, walk, p, end, pillar)
        if y is None:
            return False
        logger.info(f'T14 pl={spec.id}: approach the activation side from {p} to {end}')
        if not ui._mg_move_to(spec.plane, (*end, y), threshold=.38, allow_fly=False, speed='walk', timeout=9.):
            return False
        if _active(ui) or not _quiet_entrance(ui):
            return False
        fix = ui.minimap.update(ui.device.image, rotation=False)
        p = fix.position
        if (p is None or not fix.local or fix.plane != spec.plane or not (fix.similarity >= .8 and fix.inlier >= .5)
                or math.dist(p, end) > .65 or not 1.1 <= math.dist(p, pillar[:2]) <= 2.2):
            return False
        height = _floor(mesh, p)
        return height is not None and abs(height - y) <= .5 and not ui.nav_gate_at(spec.plane, p)
    return False
