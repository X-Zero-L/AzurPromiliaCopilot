"""Execute a T13 遗碑方阵 plan against the live, below-minimap challenge HUD."""

from __future__ import annotations

import math

import cv2
from alasio.logger import logger

from assets.explore.asset import MG_SUBMAP_CHALLENGE_CHECK, MG_SUBMAP_RESTART
from module.ocr.ocr import Ocr
from tasks.chest.chest import CHEST_INTERACTIONS
from tasks.map.control.joystick import walk_pulse
from tasks.map.control.waypoint import GotoController
from tasks.map.resource.resource import angle_diff, bearing
from tasks.map.world.world import DONE, FAILED

# The counter in the world HUD of pl=10182 is at y=260, well below the timed-game HUD.
OCR_MONUMENT_PROGRESS = Ocr((18, 248, 260, 276), name='OCR_MONUMENT_PROGRESS')
START = ('开启玩法',)
PUSH = ('推动',)
PRESS = ('按压',)


def pillar_up(image):
    """The same 按压 row is present in both states. Check the lit surface by the player's feet."""
    hsv = cv2.cvtColor(image[385:650, 280:1000], cv2.COLOR_RGB2HSV)
    orange = cv2.inRange(hsv, (3, 86, 150), (32, 255, 255))
    blue = cv2.inRange(hsv, (94, 68, 170), (132, 255, 255))
    # Approaching from the side can put the pillar to either side of the character.
    # Do not let a blue skill effect on the opposite side cancel an orange pillar.
    for mask, other, state in ((orange, blue, True), (blue, orange, False)):
        for start in (0, 180, 360):
            area = slice(start, start + 360)
            pixels = cv2.countNonZero(mask[:, area])
            if pixels >= 3500 and pixels > 2 * cv2.countNonZero(other[:, area]):
                return state
    return None


def push_aligned(here, step):
    """The actual player-to-tablet vector must agree with the intended axis on the 3 m grid."""
    if here is None:
        return False
    box = step['box_pos'][:2]
    direction = bearing(box, step['to_pos'])
    return (0.85 <= math.dist(here, box) <= 2.45
            and abs(angle_diff(bearing(here, box), direction)) <= 32)


def approach_flank(here, step):
    """Approaching from the far side would walk straight into the tablet. Pass beside it first."""
    if here is None or push_aligned(here, step):
        return None
    x, z, y = step['box_pos']
    sx, sz, _ = step['stand_pos']
    dx, dz = x - sx, z - sz
    if (here[0] - x) * dx + (here[1] - z) * dz <= 0.8 * math.hypot(dx, dz):
        return None
    side = 1 if (here[0] - x) * dz - (here[1] - z) * dx >= 0 else -1
    return (x + side * dz * 1.45, z - side * dx * 1.45, y)


class MonumentSquare:
    def __init__(self, ui, spec):
        self.ui = ui
        self.spec = spec
        self.goals = {spec.object_world_pos(o)[:2] for o in spec.objects_by_tag('des')}
        self.raised = {spec.object_world_pos(o) for o in spec.objects_by_spawner(6021500)}
        self.solved = 0

    def _active(self):
        # The white heading loses contrast on a pale sky. The cyan restart link stays readable.
        return (self.ui.appear(MG_SUBMAP_RESTART, similarity=0.78)
                or self.ui.appear(MG_SUBMAP_CHALLENGE_CHECK, similarity=0.70))

    def _row(self, actions, *, click=False, push=None):
        """Require two readings of the exact dynamic interact row, on the correct HUD."""
        from tasks.explore.minigames.runner import find_safe_interact_row

        previous = None
        last_camera = None
        corrections = 0
        before_turn = last_drag = None
        misses = 0
        needs_active = actions != START
        for _ in self.ui.loop(skip_first=False, timeout=12.0 if push else 4.0):
            if not self.ui.is_in_main() or self._active() != needs_active:
                previous = None
                continue
            if push:
                # On pl=10166 camera_set returned at 24°, then the pan coasted to 78°
                # and the second push went along the perpendicular axis. Re-read the
                # cone on both prompt frames, including the actual click frame.
                fix = self.ui.minimap.update(self.ui.device.image, rotation=False)
                if not push_aligned(fix.position, push) or fix.camera is None:
                    previous = last_camera = None
                    continue
                direction = bearing(push['box_pos'], push['to_pos'])
                # Four orthogonal push directions have boundaries at 45 degrees. Keep half
                # that margin: on PL10166 a steady 48° for the 31° push otherwise oscillates
                # between 48° and 10° with even the shortest camera correction.
                if abs(angle_diff(fix.camera, direction)) > 22:
                    # The next frame after a drag often predates that input. Two consecutive
                    # 17 degree drags on PL10166 swept the camera from 55 to 5 past a 31 degree
                    # target. Let the view settle and send just one correction per observation.
                    previous = None
                    if last_camera is None or abs(angle_diff(last_camera, fix.camera)) > 7:
                        last_camera = fix.camera
                        continue
                    logger.info(f'T13: correcting camera {fix.camera:.0f} -> {direction:.0f}')
                    if corrections >= 2:
                        return False
                    # Near a wall a -22 degree drag moved 65 -> 350, then +27 moved
                    # 350 -> 76. Use the measured change per drag for the second correction.
                    error = angle_diff(direction, fix.camera)
                    if before_turn is not None and last_drag:
                        gain = abs(angle_diff(fix.camera, before_turn) / last_drag)
                        damping = 0.8 / max(1.3, min(gain, 3.5))
                    else:
                        damping = 0.45
                    last_drag = error * damping
                    before_turn = fix.camera
                    self.ui.joystick.camera_turn(last_drag)
                    self.ui._mg_settle(0.8)
                    corrections += 1
                    previous = last_camera = None
                    continue
                if last_camera is not None and abs(angle_diff(last_camera, fix.camera)) > 7:
                    previous = None
                last_camera = fix.camera
            row = find_safe_interact_row(self.ui.device.image, keywords=actions)
            if push:
                # The low pillar offers 按压 from farther away than the tablet offers 推动.
                # After several stable misses, use the next closer stance instead of waiting.
                misses = 0 if row and row[0] in actions else misses + 1
                if misses >= 4:
                    return False
            if row and row[0] in actions and row[0] == previous:
                if click:
                    logger.info(f'T13 pl={self.spec.id}: {row[0]} camera={last_camera}')
                    self.ui.device.click(row[1])
                return True
            previous = row[0] if row else None
        return False

    def _walk(self, point, threshold=0.65):
        # A long walk at ~1 m/s used to time out crossing pl=10182's 17 m diagonal.
        here = self.ui.minimap.position
        dist = math.dist(here, point[:2]) if here is not None else 20.0
        if dist > 8:
            self.ui._mg_move_to(self.spec.plane, point, threshold=2.4, speed='run', allow_fly=False, timeout=12)
        return self.ui._mg_move_to(self.spec.plane, point, threshold=threshold, speed='walk',
                                   allow_fly=False, timeout=10)

    def _step_closer(self, step):
        """Close the last ~0.35 m without waiting for a slow video frame to release the stick."""
        fix = self.ui.minimap.update(self.ui.device.image, rotation=False)
        if fix.camera is None or not push_aligned(fix.position, step):
            return False
        gap = math.dist(fix.position, step['box_pos'][:2]) - 1.25
        if gap < 0.20:
            return False
        heading = bearing(fix.position, step['box_pos']) - (fix.camera + GotoController.CONE_OFFSET)
        walk_pulse(self.ui.device, heading, min(round(gap * 650), 320))
        self.ui._mg_settle(0.45)
        return True

    def _pose(self, step, actions):
        ui = self.ui
        flank = approach_flank(ui.minimap.position, step)
        if flank:
            self._walk(flank, threshold=0.9)
        box = step['box_pos']
        facing = bearing(box, step['to_pos'])
        # If outside interaction range, close the gap along the same axis. Never walk onto the
        # centre of the tablet: that can put the player on the wrong side of it.
        for scale in (1.0, 0.8, 0.7):
            point = tuple(a + (b - a) * scale for a, b in zip(box, step['stand_pos']))
            if scale == 1.0:
                self._walk(point, threshold=0.6)
            elif not ui.is_in_main():
                return False
            elif scale == 0.7 or not self._step_closer(step):
                self._walk(point, threshold=0.25)
            if not ui.is_in_main():
                return False
            # Use a coarse initial turn only. Final alignment is measured in _row, where
            # we can wait for a pan to settle instead of stacking new drags on stale frames.
            if not ui.camera_set(facing, threshold=35 if actions == PUSH else 12):
                continue
            # A timeout 1 m off the waypoint may still have the correct angle and prompt.
            # Conversely, a reported arrival after coasting may now face the wrong side.
            here = ui.minimap.result.position
            if push_aligned(here, step) and self._row(actions, click=True, push=step if actions == PUSH else None):
                return True
            logger.info(f'T13 pl={self.spec.id}: no aligned {actions} at {here}, expected {point[:2]}')
        return False

    def _toggle(self, point):
        if not self._walk(point, threshold=1.5):
            return False
        before = point in self.raised
        if not self._row(PRESS) or pillar_up(self.ui.device.image) is not before:
            return False
        if not self._row(PRESS, click=True):
            return False
        self.ui._mg_settle(1.0)
        stable = 0
        for _ in self.ui.loop(skip_first=False, timeout=4.0):
            if not self.ui.is_in_main() or not self._active():
                return False
            if pillar_up(self.ui.device.image) is (not before):
                stable += 1
                if stable == 2:
                    self.raised.symmetric_difference_update({point})
                    return True
            else:
                stable = 0
        return False

    def _check_slide(self, step):
        """Check release at the origin and count each newly occupied destination twice."""
        from tasks.explore.minigames.runner import find_safe_interact_row, parse_progress_pair

        target = step['to_pos'][:2]
        speed = float(self.spec.parsed_params().get('BoxMoveSpeed', 5))
        self.ui._mg_settle(math.dist(step['box_pos'][:2], target) / max(speed, 1) + 0.5)
        on_goal = target in self.goals
        if on_goal:
            self.solved += 1
        verified = 0
        for _ in self.ui.loop(skip_first=False, timeout=3.5):
            if not self.ui.is_in_main():
                verified = 0
                continue
            if not self._active():
                # On the last push the counter may disappear before the reader sees N/N.
                # This only permits looking for the board's own reward at its exact position.
                ok = self.solved == len(self.goals)
            elif on_goal:
                count = parse_progress_pair(OCR_MONUMENT_PROGRESS.ocr_single_line(self.ui.device.image))
                ok = count == (self.solved, len(self.goals))
            else:
                ok = find_safe_interact_row(self.ui.device.image, keywords=PUSH) is None
            verified = verified + 1 if ok else 0
            if verified >= 2:
                return True
        return False

    def _reward(self):
        for chest in self.spec.objects_by_spawner(50030):
            pos = self.spec.object_world_pos(chest)
            if not self._walk(pos, threshold=1.3):
                continue
            if self.ui.interact_until_gone(CHEST_INTERACTIONS, wait=self.ui.CHEST_ROW_WAIT,
                                           taps=self.ui.CHEST_TAPS, retap=self.ui.CHEST_RETAP):
                self.ui.chest_count += 1
                return DONE
        return FAILED

    def run(self, plan):
        self.ui._mg_dismount()
        # The 'root' marker is often just a floor tile. The game offers 开启玩法 at the
        # tablets themselves. Activate before approaching any of the pillar controls.
        first = next(step for step in plan if step['action'] == 'push')
        if not self._pose(first, START):
            logger.warning(f'T13 pl={self.spec.id}: no start prompt on the initial tablet')
            return FAILED
        self.ui._mg_settle(0.8)
        if not self.ui.is_in_main():
            self.ui._mg_dismiss_intro(start_drawer=False)
        for _ in self.ui.loop(skip_first=False, timeout=3.0):
            if self.ui.is_in_main() and self._active():
                break
        else:
            logger.warning(f'T13 pl={self.spec.id}: start was not acknowledged')
            return FAILED
        for i, step in enumerate(plan):
            logger.info(f'T13 pl={self.spec.id} step {i + 1}/{len(plan)}: {step}')
            if step['action'] == 'toggle_za':
                if not self._toggle(step['pos']):
                    logger.warning('T13: pillar did not switch state')
                    return FAILED
                continue
            if not self._pose(step, PUSH) or not self._check_slide(step):
                logger.warning('T13: unconfirmed push, abandoning plan')
                return FAILED
            # The next push will independently reacquire the moved tablet at its expected
            # location. If changing tablets or operating a pillar, verify this landing now.
            target = step['to_pos']
            if target[:2] not in self.goals and (i + 1 == len(plan) or plan[i + 1].get('box_pos') != target):
                if not self._walk(target, threshold=1.8):
                    logger.warning(f'T13: no tablet at predicted stop {target}')
                    return FAILED
                if not self._row(PUSH):
                    # PL20386: no action row 1.6 m from the second stop. Reacquire from the
                    # side needed for the next push of this tablet without moving it yet.
                    later = next((s for s in plan[i + 1:] if s.get('box_pos') == target), None)
                    if not later or not self._walk(later['stand_pos'], threshold=0.5) or not self._row(PUSH):
                        logger.warning(f'T13: no push prompt at predicted stop {target}')
                        return FAILED
        return self._reward() if self.solved == len(self.goals) else FAILED
