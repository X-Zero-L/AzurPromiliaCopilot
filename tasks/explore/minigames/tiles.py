"""One-stroke tiles. A single cell is only about 1.5 m, less than one jump."""
import math
from dataclasses import replace

from alasio.base.timer import Timer
from alasio.logger import logger

from assets.explore.asset import MG_SUBMAP_CHALLENGE_CHECK, MG_SUBMAP_RESTART
from module.ocr.ocr import DigitCounter
from tasks.map.control.joystick import walk_pulse
from tasks.map.control.waypoint import GotoController, MotionModel
from tasks.map.resource.resource import bearing

OCR_TILE_COUNT = DigitCounter((187, 249, 266, 274), name='OCR_TILE_COUNT')


def entry_approach(path):
    """Prefer a straight approach opposite the first move. Some starts are surrounded on all sides."""
    if len(path) < 2:
        return None
    x, z, y = path[0]
    dx, dz = x - path[1][0], z - path[1][1]
    for ax, az in ((dx, dz), (dz, -dx), (-dz, dx)):
        if all(math.hypot(x + ax - a, z + az - b) >= 1.15 for a, b, _ in path[1:]):
            return x + ax * 1.5, z + az * 1.5, y
    return None


def tile_route_target(target):
    """Route to the outside edge, before approaching the raised starter on foot."""
    from tasks.explore.minigames.data import minigame_spec, solve_t08_tile_walk

    spec = minigame_spec(target.ref)
    if spec is None or spec.type != 8:
        return target
    stage = entry_approach(solve_t08_tile_walk(spec) or [])
    if stage is None:
        return target
    # Leave room for the route's stopping radius. Crossing the entry to get to the
    # staging point can already light two tiles on the route in (PL10172, 22:47:56).
    entry = spec.object_world_pos(spec.objects_by_tag('entry')[0])
    outside = tuple(round(a + 1.65 * (b - a), 3) for a, b in zip(entry[:2], stage[:2]))
    return replace(target, position=outside, height=stage[2])


def tile_portals(spec):
    """The solver emits the entrance, then the neighbour of the exit. Never walk across the gap."""
    pairs = {}
    for tile in spec.objects:
        if tile.tag.startswith('transmit'):
            pairs.setdefault(tile.tag, []).append(spec.object_world_pos(tile))
    return {start: end for pair in pairs.values() if len(pair) == 2 for start, end in (pair, pair[::-1])}


class TileWalk:
    def __init__(self, ui, spec):
        self.ui = ui
        self.spec = spec
        self.portals = tile_portals(spec)
        self.speed = MotionModel.WALK_SPEED

    def _pulse(self, heading, seconds, *, hop=False):
        walk_pulse(self.ui.device, heading, round(seconds * 1000), hop=hop)

    def _step(self, target, previous):
        ui = self.ui
        portal = self.portals.get(target)
        last = None
        origin = None
        seconds = 0.
        pulses = 0
        settling = None
        for _ in ui.loop(skip_first=False, timeout=14.0 if previous is None else 10.0):
            if not ui.is_in_main():
                return False
            if settling is not None and not settling.reached():
                continue
            fix = ui.minimap.update(ui.device.image, rotation=False)
            here = fix.position
            if here is None or fix.similarity < 0.68 or fix.inlier < 0.42:
                last = None
                continue
            # Do not steer off a single frame of coasting, a frozen global fix or an occluded minimap.
            prior, last = last, here
            if prior is None or math.dist(prior, here) > 0.45:
                continue
            if portal and math.dist(here, portal[:2]) <= 0.70:
                return True
            dist = math.dist(here, target[:2])
            if dist <= 0.58:
                if portal:
                    continue
                return True
            if previous is not None and (dist > 2.4 or math.dist(here, previous[:2]) > 2.25):
                logger.warning(f'T08 pl={self.spec.id}: off path at {here}, expected {target[:2]}')
                return False
            if fix.camera is None:
                continue
            if pulses >= 3:
                return False
            hop = False
            if origin is not None:
                moved = math.dist(here, origin)
                # The raised starter of PL10172 stopped two approaches 1.2 m away. A hop
                # is allowed only at its blocked edge. The first tile can light on the way
                # to the approach point, leaving 1/14 even while standing below the rim.
                if previous is None and pulses == 2 and moved < 0.25 and 0.8 <= dist <= 1.6:
                    count = self._count()
                    if (count and count[0] != 1) or ui.is_mounted() or ui.is_flying():
                        return False
                    hop = True
                if moved > 0.45:
                    observed = max(0.9, min(moved / seconds, 2.0))
                    self.speed = (self.speed + observed) / 2
            heading = bearing(here, target) - (fix.camera + GotoController.CONE_OFFSET)
            seconds = min(max((dist - 0.12) / self.speed, 0.2), 1.3)
            logger.info(f'T08 pl={self.spec.id}: {here} -> {target[:2]}, walk {seconds:.2f}s')
            if hop:
                logger.info(f'T08 pl={self.spec.id}: stepping up onto the raised starter')
                self._pulse(heading, min(dist / MotionModel.RUN_SPEED, 0.32), hop=True)
            else:
                self._pulse(heading, seconds)
            settling = Timer(0.55).start()
            origin, last = here, None
            pulses += 1
        return False

    def _count(self):
        ui = self.ui
        if not (ui.appear(MG_SUBMAP_CHALLENGE_CHECK, similarity=0.78)
                or ui.appear(MG_SUBMAP_RESTART, similarity=0.78)):
            return None
        count, _, total = OCR_TILE_COUNT.ocr_single_line(ui.device.image)
        return (count, total) if 0 < count <= total else None

    def _progress(self, visited, path, final):
        """Positions alone can look perfect after an early reset. Check the actual number lit."""
        visits = len(path) + len(self.portals) // 2
        cells = len(set(path)) + len(self.portals) // 2
        previous = None
        for _ in self.ui.loop(timeout=3.0):
            count = self._count()
            if count and count == previous:
                # Double tiles may count visits or completed cells, depending on the objective.
                if count[1] == visits:
                    return count[0] == len(visited)
                if count[1] == cells:
                    completed = sum(visited.count(p) >= path.count(p) for p in set(visited))
                    return count[0] == completed
            previous = count
        # Completion can dismiss the goal before the last read. A chest at its own position
        # must still be opened before the challenge can be credited.
        return final and previous is None

    def walk(self, path):
        ui = self.ui
        ui._mg_dismount()
        ui.joystick.release()
        here = ui.minimap.position
        entry = path[0]
        approach = entry_approach(path)
        on_start = here is not None and math.dist(here, entry[:2]) <= 0.6
        if approach and not (on_start and (self._count() or (0,))[0] == 1):
            # PL10172: entering from a neighbouring cell lit 2/14 on the first step, then
            # cancelled the run as soon as the path came back across that neighbour.
            if not ui._mg_move_to(self.spec.plane, approach, threshold=0.75, allow_fly=False, speed='walk', timeout=12):
                return False
        elif here is None or math.dist(here, entry[:2]) > 2.4:
            if not ui._mg_move_to(self.spec.plane, entry, threshold=1.5, allow_fly=False, speed='walk', timeout=12):
                return False
        visited = []
        previous = None
        for index, tile in enumerate(path, 1):
            if not self._step(tile, previous):
                logger.warning(f'T08 pl={self.spec.id}: stopped at step {index}/{len(path)}')
                return False
            previous = self.portals.get(tile, tile)
            visited.append(tile)
            if previous != tile:
                visited.append(previous)
            if not self._progress(visited, path, index == len(path)):
                logger.warning(f'T08 pl={self.spec.id}: unconfirmed tile {index}/{len(path)}')
                return False
            logger.info(f'T08 pl={self.spec.id}: reached tile {index}/{len(path)}')
        return True
