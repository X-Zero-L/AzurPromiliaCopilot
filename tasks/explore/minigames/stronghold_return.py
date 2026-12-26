"""Cross the mapped PL11020 gap from the post-fight ledge. Never interact here."""
import math
import time
from copy import copy

import cv2
import numpy as np
from alasio.logger import logger

from assets.base.popup.asset import POPUP_CONFIRM
from module.base.lang import game_lang
from tasks.combat.boss_catch import boss_active_layer_ratio, boss_hp_ratio
from tasks.explore.minigames import stronghold
from tasks.explore.minigames.cage_route import _samples
from tasks.explore.minigames.camp_boundary import PursuitStopped
from tasks.explore.minigames.camps import _close_plate, _protected
from tasks.explore.minigames.cones import Blinks, cones
from tasks.explore.minigames.data import minigame_spec
from tasks.explore.minigames.stronghold_ledge import _linked_walk
from tasks.map.control.joystick import walk_pulse
from tasks.map.control.waypoint import GotoController, MotionModel
from tasks.map.resource.resource import angle_diff, bearing
from tasks.map.route.navmesh import WATER_TAG
from tasks.map.world.world import FAILED, SKIP

START = (122.85, -363.66)
SHOULDER = (120.95, -365.98)
REJOIN = (122.25, -364.94)
_NEST = (119.863, -358.194, 173.832)
_EGG = (118.8, -357.6)


def _surface(mesh, p, bank):
    if bank:
        y = stronghold._dry_height(mesh, p)
        return y if y is not None and 174.1 <= y <= 174.7 else None
    # The upper walk starts on one dry layer. At the lip there is also
    # a floor 20 m below it. Never follow that lower layer into the gap.
    upper = [(y, mesh.tags[t]) for t in mesh.candidates(p)
             if mesh.contains(t, p) and (y := mesh.height(t, p)) > 154.]
    if not upper or any(tag == WATER_TAG or not 173. <= y <= 173.6 for y, tag in upper):
        return None
    return upper[0][0]


def _clear(ui, p, egg=1.3):
    return (all(map(math.isfinite, p)) and math.dist(p, _EGG) > egg
            and math.dist(p, (124.8, -362.)) >= 2.4 and math.dist(p, (127.1, -363.7)) >= 4.
            and not ui.nav_gate_at(100000, p))


def _leg(ui, walk, start, end, bank):
    line = walk.line(start, end)
    if line.water or line.steep or line.is_blocked or not ui.nav_flight_clear_of_gates(100000, start, end):
        return False
    previous = None
    for p in (start, *_samples(start, end, .15)):
        y = _surface(walk.mesh, p, bank)
        if not _clear(ui, p) or y is None or (previous is not None and abs(y - previous) > .3):
            return False
        previous = y
    return True


def _stop(ui, deadline):
    image = ui.device.image
    if (time.monotonic() >= deadline or getattr(image, 'shape', None) != (720, 1280, 3)
            or not ui.is_in_main() or ui.appear(POPUP_CONFIRM) or ui.is_mounted() or ui.is_flying()
            or ui.nav_flying or ui.nav_riding or ui.is_auto_fighting() or stronghold._combat(ui)
            or ui.is_field_locked_on() or not ui.is_hp_bar() or ui.hp_ratio() != 1.
            or boss_hp_ratio(image) is not None or boss_active_layer_ratio(image) is not None):
        return FAILED
    if _protected(ui) or _close_plate(image):
        return SKIP
    return None


def _local(ui, fix, egg=1.3):
    return (fix.plane == 100000 and fix.local and fix.position is not None and fix.camera is not None
            and math.isfinite(fix.camera) and fix.similarity >= .68 and fix.inlier >= .42
            and _clear(ui, fix.position, egg))


def _height_source(ui, mesh, p, y):
    """Only accept the known upper walk, or its just-reached airborne guard pin."""
    tracked = ui.nav_height_here(p)
    if tracked is None:
        return False
    if abs(y - tracked) <= .6:
        return True
    # MapControl records the object's height on arrival at a flying guard.
    # Check its actual dry landing, not an arbitrary point with that height.
    if tracked != 175.83 or ui.nav_height != tracked or ui.nav_height_at is None:
        return False
    at = ui.nav_height_at
    actual = stronghold._dry_height(mesh, at)
    return (math.dist(at, (126.29, -361.64)) <= 3. and actual is not None
            and abs(actual - y) <= .6 and not ui.nav_gate_at(100000, at))


def _shoulder_path(ui, walk, start, end):
    """No step along the north edge. Bound the exit from the short mesh cutout to the east."""
    if (math.dist(start, SHOULDER) > .12 or math.dist(end, REJOIN) > .55
            or not ui.nav_flight_clear_of_gates(100000, start, end)):
        return False
    mesh = walk.mesh
    h = stronghold._dry_height(mesh, end)
    line = walk.line(start, end)
    if h is None or not 173. <= h <= 173.6 or line.water or line.steep or line.is_blocked:
        return False
    path = mesh.route(start, end, heights=(h, h), radius=.96)
    if path.status != 'mesh' or path.points != [end] or hasattr(path.points[0], 'kind'):
        return False
    # The observed stance is .81m outside the upper mesh. Only approach a
    # single dry edge monotonically. Direct north intersects 153m ground.
    distance = .96
    for p in (start, *_samples(start, end, .08)):
        if not _clear(ui, p):
            return False
        layers = [t for t in mesh.candidates(p) if mesh.contains(t, p)]
        if any(mesh.tags[t] == WATER_TAG or not abs(mesh.height(t, p) - h) <= .35 for t in layers):
            return False
        if layers:
            distance = 0.
            continue
        if distance == 0.:
            return False
        nearby = [d for d, t in mesh._bucket_candidates(p, distance) if mesh.tags[t] != WATER_TAG
                  and abs(mesh.height(t, p) - h) <= .35]
        if not nearby:
            return False
        distance = min(nearby)
    return distance == 0.


def _pair(ui, spec, mesh, anchor, radius, bank, deadline, *, rejoining=False, egg=1.3):
    previous = None
    blinks = Blinks(spec.id)
    for _ in ui.loop(skip_first=False, timeout=5.):
        image = ui.device.image
        if getattr(image, 'shape', None) != (720, 1280, 3):
            return FAILED
        fix = ui.minimap.update(image, rotation=anchor == SHOULDER)
        stop = _stop(ui, deadline)
        if stop:
            return stop
        p = fix.position
        if not _local(ui, fix, egg) or math.dist(anchor, p) > radius:
            return FAILED
        if anchor == SHOULDER:
            if (not (fix.similarity >= .90 and fix.inlier >= .6 and 225. <= fix.camera <= 250.)
                    or fix.rotation is None or not 195. <= fix.rotation <= 225.):
                return FAILED
            inner, _ = cones(ui.minimap, image, fix)
            if blinks.passes(inner):
                previous = None
                continue
            if inner is None or not abs(angle_diff(inner, fix.camera)) <= 6.:
                return FAILED
            fix = copy(fix)
            fix.camera = inner
            y = stronghold._dry_height(mesh, REJOIN)
        else:
            y = _surface(mesh, p, bank)
        if y is None:
            return FAILED
        if rejoining or anchor == START:
            if not _height_source(ui, mesh, p, y):
                return FAILED
        elif (tracked := ui.nav_height_here(p)) is None or not abs(y - tracked) <= .6:
            return FAILED
        # 12-16 13:58:12: standing on START with 1/1 shown, the counter read None on that screenshot and the jump was
        # not taken. Only an objective read as something else stops; an unread one does not
        if (not math.isfinite(y)
                or stronghold._objectives(ui, spec, 1) not in ((1, 0), None) or ui.device.image is not image):
            return FAILED
        view = image[120:540:8, 240:1060:8]
        if (previous and math.dist(p, previous[0]) <= .25 and abs(angle_diff(fix.camera, previous[1])) < 8.
                and np.count_nonzero(cv2.absdiff(view, previous[2]).max(axis=2) > 20) >= 8):
            return fix if time.monotonic() < deadline else FAILED
        previous = p, fix.camera, view.copy()
    return FAILED


def _rejoin(ui, spec, walk, point, obstacles, deadline):
    # 03:01:04: the cleared group left the player at the tree on
    # the west edge. A northward nudge arrived against the rock at
    # (120.82,-358.28), with no action row on sixteen fresh screens.
    origin = _pair(ui, spec, walk.mesh, SHOULDER, .12, False, deadline, rejoining=True)
    if isinstance(origin, str):
        return origin
    p = origin.position
    yaw = bearing(p, REJOIN)
    duration = 1320
    distance = duration * MotionModel.WALK_SPEED / 1000.
    for delta in (-10., 0., 10.):
        angle = math.radians(yaw + delta)
        end = p[0] + distance * math.sin(angle), p[1] + distance * math.cos(angle)
        if not _shoulder_path(ui, walk, p, end):
            return FAILED
    y = stronghold._dry_height(walk.mesh, REJOIN)
    if y is None or not _linked_walk(ui, spec, walk, y, point, obstacles, start=REJOIN):
        return FAILED
    stopped = _stop(ui, deadline)
    if stopped:
        return stopped
    logger.info(f'T29 pl=11020: rejoin the eastern ledge from {p} before the jump')
    walk_pulse(ui.device, yaw - origin.camera - GotoController.CONE_OFFSET, duration)
    ui._mg_settle(.5)
    fix = _pair(ui, spec, walk.mesh, REJOIN, .55, False, deadline, rejoining=True)
    if isinstance(fix, str):
        return fix
    if not _shoulder_path(ui, walk, p, fix.position):
        return FAILED
    return fix


def _steps(ui, spec, walk, fix, dest, bank, deadline):
    # Queue each release before the next screenshot. An ordinary nudge
    # across this short gap stalled at (121.56, -360.50), over no floor.
    long_leg = not bank and math.dist(fix.position, REJOIN) <= .55
    limit = 6 if long_leg else 4
    for step in range(limit + 1):
        p = fix.position
        gap = math.dist(p, dest)
        if not _leg(ui, walk, p, dest, bank) or time.monotonic() >= deadline:
            return FAILED
        if gap <= (.48 if bank else .8):
            return fix
        if step >= limit or gap > (2.1 if bank else 4.5 if long_leg else 3.):
            return FAILED
        duration = min(680, round((gap - (.22 if bank else .5)) * 1000 / MotionModel.WALK_SPEED))
        walk_pulse(ui.device, bearing(p, dest) - fix.camera - GotoController.CONE_OFFSET, duration)
        ui._mg_settle(.45)
        fix = _pair(ui, spec, walk.mesh, p, 1.45, bank, deadline)
        if isinstance(fix, str):
            return fix
        if math.dist(fix.position, dest) >= gap - .08 or not _leg(ui, walk, p, fix.position, bank):
            return FAILED


def _cross(ui, lip, bank, deadline):
    observer = ui.minimap.observer

    def observe(image, fix):
        if observer is not None:
            observer(image, fix)
        # 12-15 21:53:19 (and 11:53:41 at (118.69, -358.23)): the jump lands on the nest beside the egg. Standing
        # next to it ends nothing; only the claim keeps its distance from the egg's own row
        if (image is not ui.device.image or not _local(ui, fix, egg=0.)
                or math.dist(fix.position, lip) + math.dist(fix.position, bank) > math.dist(lip, bank) + 2.2):
            raise PursuitStopped('outside jump')
        stopped = _stop(ui, deadline)
        if stopped:
            raise PursuitStopped('interrupted jump', stopped)

    ui.minimap.observer = observe
    try:
        return ui.nav_link('jump', lip, bank)
    except PursuitStopped as exc:
        return exc.result
    finally:
        ui.minimap.observer = observer
        ui.joystick.release()


def check_landing(ui):
    """
    Keep the original claim clear of the egg and any new encounters. 12-19 08:22:17: on the nest 0.9 m from the
    treasure the navmesh had no floor at (119.37, -358.94) and the claim was left: the claim's own reach check
    stands for the floor.
    """
    # 12-19 09:44:08: on the nest (119.43, -358.85) after the fight, _stop's full-HP and no-lock rules (for the jump
    # itself) refused the claim. Only real stops here
    image = ui.device.image
    if (getattr(image, 'shape', None) != (720, 1280, 3) or not ui.is_in_main() or ui.appear(POPUP_CONFIRM)
            or ui.is_mounted() or ui.is_flying() or stronghold._combat(ui)):
        return FAILED
    if _protected(ui) or _close_plate(image):
        return SKIP
    if not _local(ui, ui.minimap.update(image, rotation=False)):
        return FAILED
    return None


# Metres from the bank a verified landing on the nest may be: the jump carries on up to 2.2 m (12-15 11:53:41)
LANDING_M = 2.6
# nest_jump_return(): the steps to the lip failed before the jump, nothing else was refused
NO_JUMP = 'no_jump'
# A fight can end anywhere on the lower shelf: from this far the jump's start is walked to first. 12-16 07:19:33 the
# provoked bout ended at (139.6, -361.7), 16.8 m off, and the run to the nest found no way to its layer
START_FROM = 25.


def _settled_fix(ui, frames=3):
    """
    The fix of a standing character over a few screenshots, the median position. 12-16 11:11:32 the walk arrived at
    (122.81, -363.86) and the next single fix read (122.72, -364.52), 0.87 m off, so the jump was not taken.
    """
    fixes = []
    for _ in range(frames):
        fix = ui.minimap.update(ui.device.screenshot() if fixes else ui.device.image, rotation=False)
        if fix.position is not None:
            fixes.append(fix)
    if not fixes:
        return fix
    xs = sorted(f.position[0] for f in fixes)
    zs = sorted(f.position[1] for f in fixes)
    best = copy(fixes[-1])
    best.position = (xs[len(xs) // 2], zs[len(zs) // 2])
    return best


def _to_start(ui, spec, fix):
    """
    PL11020 12-15 10:24: the group cleared (1/1) with the fight ending at (125.6, -359.01), 4.8 m from START; the
    plain walk to the nest then stuck 1.8 m short under the branch, the nest is only reached by the jump. Walk to
    START on the lower shelf first, then the verified jump takes over.
    """
    if math.dist(fix.position, START) <= .45 or math.dist(fix.position, SHOULDER) <= .25:
        return fix
    if math.dist(fix.position, START) > START_FROM or not ui._has_nav_context():
        return fix
    walk = ui.nav_walk(spec.plane)
    mesh = getattr(walk, 'mesh', None)
    y = stronghold._dry_height(mesh, START) if mesh is not None and mesh.vertex_y is not None else None
    if y is None:
        return fix
    logger.info(f'T29 pl=11020: walk to the jump start {START} from {fix.position}')
    for threshold in (.4, .4, .3):
        ui._mg_move_to(spec.plane, (*START, y), threshold=threshold, speed='walk', allow_fly=False, timeout=20.)
        ui._mg_settle(.6)
        fix = _settled_fix(ui)
        # 11:53:48: the walk ended at (122.87, -363.9) but the settled fix was not within .45 m, and the plain walk
        # under the branch followed. 12-16 16:34:27 the walk stuck after 2 s and the fix was 1.8 m off: walk again
        # from wherever it stopped, the plain walk under the branch never reaches the nest
        if fix.position is None or math.dist(fix.position, START) <= .45 or math.dist(fix.position, START) > START_FROM:
            break
    logger.info(f'T29 pl=11020: at {fix.position} after the walk to the jump start')
    return fix


def nest_jump_return(ui, spec, fix, target, point, obstacles, groups):
    """Use one verified link, then hand the original nest back to the normal two-read claim."""
    if spec.id == 11020 and game_lang() == 'cn' and fix.position is not None:
        fix = _to_start(ui, spec, fix)
        if fix.position is None:
            return FAILED
    shoulder = math.dist(fix.position, SHOULDER) <= .25
    if spec.id != 11020 or game_lang() != 'cn' or (not shoulder and math.dist(fix.position, START) > .45):
        return None
    if (spec.plane != 100000 or spec != minigame_spec(11020) or groups != 1 or target != _NEST
            or obstacles != [(_EGG, 1.3)] or point != stronghold.approach_point(target, obstacles)
            or not ui._has_nav_context() or not _local(ui, fix)):
        return FAILED
    walk = ui.nav_walk(spec.plane)
    mesh = getattr(walk, 'mesh', None)
    if mesh is None or mesh.tags is None or mesh.vertex_y is None:
        return FAILED
    deadline = time.monotonic() + 38.
    if shoulder:
        start = _rejoin(ui, spec, walk, point, obstacles, deadline)
    else:
        start = _pair(ui, spec, mesh, START, .45, False, deadline)
    if isinstance(start, str):
        return start
    y = stronghold._dry_height(mesh, start.position)
    if y is None or (not shoulder and math.dist(start.position, fix.position) > .3):
        return FAILED
    link = _linked_walk(ui, spec, walk, y, point, obstacles, start=start.position)
    if not link:
        return FAILED
    lip, bank = link
    if (not _leg(ui, walk, bank, point[:2], True)
            or not all(_clear(ui, p) for p in _samples(lip, bank, .15))):
        return FAILED
    ui.nav_height_set(y, start.position)
    logger.info(f'T29 pl=11020: approach nest via the jump from {lip} to {bank}')
    takeoff = _steps(ui, spec, walk, start, lip, False, deadline)
    if isinstance(takeoff, str):
        # 12-15 19:04: the steps to the lip ended 1.6 m short ('gap'), before any jump: the claim takes the route's
        # own link instead (stronghold._claim)
        if takeoff == FAILED:
            return NO_JUMP
        return takeoff
    if not ui.nav_flight_clear_of_gates(spec.plane, takeoff.position, bank):
        return FAILED
    crossing = _cross(ui, lip, bank, deadline)
    if crossing != 'over':
        return SKIP if crossing == SKIP else FAILED
    # 12-15 11:53:41 and 21:53:19: the jump carries on onto the nest, up to (118.69, -358.23) beside the egg, 2.2 m
    # past the bank. Any verified stand on the nest's surface is a landing; the claim then keeps clear of the egg
    landed = _pair(ui, spec, mesh, bank, LANDING_M, True, deadline, egg=0.)
    if isinstance(landed, str):
        return landed
    # A little overshoot can already put us within the safe action
    # radius. Never issue another movement in that case.
    if stronghold._position(ui, spec, target, obstacles) is not None:
        return 'arrive'
    if _clear(ui, landed.position):
        end = _steps(ui, spec, walk, landed, point[:2], True, deadline)
        if isinstance(end, str):
            return end
    else:
        # Beside the egg: one short walk on the nest to the standing point
        logger.info(f'T29 pl=11020: landed beside the egg at {landed.position}, stepping to {point[:2]}')
        ui._mg_move_to(spec.plane, point, threshold=.5, speed='walk', allow_fly=False, timeout=6.)
    return 'arrive' if stronghold._position(ui, spec, target, obstacles) is not None else FAILED
