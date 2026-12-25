"""
T19 滚地飞犰: from the launch to the release of a roll. Which way it goes is in bowling_rolls.

Before each roll the barrels on screen tell the way the camera looks (bowling_view), a short push of the movement stick
turns the armadillo to the lane, and the blue line on the ground shows during the charge which way it will go. The
camera stays where the barrels are.

- The rear view keeps the camera yaw the character had when 奇波变身 was tapped (20203 12-13 21:53: the same skyline
  before and after the tap), so the yaw is known from the minimap cone at the tap. It comes back to it after a roll.
- The tutorial says the release power follows the charge (长按进行蓄力，松开蓄力，就可以对应的力度开始翻滚).
"""
import math

import numpy as np
from alasio.base.timer import Timer
from alasio.logger import logger

from assets.base.popup.asset import POPUP_CONFIRM
from assets.explore.asset import MG_BOWLING_ROLL
from module.device.control import TouchBuilder
from tasks.explore.minigames.look_time import older_by
from tasks.map.control.joystick import CONTACT_ACTION, JOYSTICK_CENTER, RADIUS_WALK, angle_to_point
from tasks.map.control.waypoint import GotoController
from tasks.map.resource.resource import angle_diff

# Seconds the stick is pushed to turn the armadillo. 12036 12-25 11:05: she looked 5° beside the way asked after .6 s,
# 29° after .3 s
PUSH = .6
# A roll goes when its line on the ground is worth this part of the best one she can get to, and stays in the area, else
# it is cancelled and she is pushed again. The last one goes if it stays in the area
ENOUGH = .9, .9, .9, .85, .8, .7, 0.
# Pushes before a roll that only bring her to a better place
WALKS = 8
STAYS_LAST = .8
# Degrees between two pushes that go the same way
SAME_LANE = 20.
# Degrees from the way of the push to a line on the ground that can be hers. 12036 12-25 14:50:52: 294° for 52°, that
# was the way back from a fence
NEAR_LANE = 40.
# The charge gauge: an arc right of the roll button, filled from the bottom (blue under 115) over a pale track
# (blue about 150). Rows of the arc and its left edge on 720p.
GAUGE_TOP, GAUGE_BOTTOM = 405, 690
# (row, left edge, right edge) of the arc, measured on the 20095 and 12036 holds (the same on both)
GAUGE_EDGES = (
    (405, 1002, 1054), (425, 1010, 1059), (445, 1017, 1063), (465, 1022, 1066), (485, 1026, 1067),
    (505, 1028, 1066), (525, 1028, 1064), (545, 1027, 1061), (565, 1025, 1056), (585, 1021, 1050),
    (605, 1016, 1042), (625, 1008, 1032), (645, 999, 1020), (665, 989, 1006), (685, 976, 989),
)
# Release the charge at this part of the gauge: it was released at .58 then in all rounds of 12-21..12-25, enough for
# 40 to 60 m
CHARGE = .45
ROLL_BUTTON = (1156, 610)
# With three stars down a roll can only lose them: this much is no more than a few metres
SAFE_CHARGE = .1
# Seconds the button is held at most without a gauge: then it is not the launch that is on the screen
NO_GAUGE = 1.5
# The cross over the button while it is held: lifted there, the roll does not start
CANCEL = (1152, 412)


def view_yaw(fix):
    """The view direction from a minimap fix, None if the fix cannot tell it."""
    numbers = [getattr(fix, name, None) for name in ('camera', 'similarity', 'inlier')]
    if (getattr(fix, 'position', None) is None or not getattr(fix, 'local', False)
            or not all(isinstance(n, (int, float)) and math.isfinite(n) for n in numbers)
            or fix.similarity < .68 or fix.inlier < .42):
        return None
    return (fix.camera + GotoController.CONE_OFFSET) % 360.


def remember_yaw(ui, fix, asked=None):
    """
    Call on the fix taken right before tapping 奇波变身.

    Args:
        asked (float): Bearing the view was turned to, it counts when the minimap cannot tell the view
    """
    yaw = view_yaw(fix)
    yaw = asked if yaw is None else yaw
    ui._bowling_yaw = yaw
    if yaw is not None:
        logger.info(f'T19: rear view yaw at the transformation {yaw:.1f}°')


def cone_target(lane):
    """The minimap cone reading that puts the view on a lane bearing."""
    return (lane - GotoController.CONE_OFFSET) % 360.


def gauge_fill(image):
    """
    Part of the charge gauge filled, None when the gauge is not shown.
    The 20095 and 12036 holds (1.1-1.6 s) were caught at 0.26-0.48. The arc is fixed UI: every sampled row must
    match its edges, wheat and pink flowers at the same place gave 0.5-1.0 without them.
    """
    if getattr(image, 'shape', None) != (720, 1280, 3):
        return None
    top = None
    for y, left, right in GAUGE_EDGES:
        row = image[y, left - 6:right + 7].astype(int)
        r, b = row[:, 0], row[:, 2]
        orange = (r > 200) & (r - b > 60)
        xs = np.flatnonzero(orange)
        if not len(xs) or abs(xs[0] - 6 - 0) > 3:
            return None
        gaps = np.flatnonzero(np.diff(xs) > 2)
        end = xs[gaps[0]] if len(gaps) else xs[-1]
        if abs(end - 6 - (right - left)) > 3:
            return None
        inner = row[8:right - left + 5]
        blue = inner[:, 2].mean()
        if 135 <= blue <= 170 and 175 <= inner[:, 1].mean() <= 205:
            continue
        if blue < 115 and inner[:, 0].mean() > 220:
            if top is None:
                top = y
            continue
        return None
    if top is None:
        return 0.
    return (GAUGE_BOTTOM - top) / (GAUGE_BOTTOM - GAUGE_TOP)


# How the gauge fills near the release, parts per second: 0.37 -> 0.72 in 0.65 s and 0.16 -> 0.37 in 0.56 s
# (20202 12-24 01:16), 0.44 -> 0.58 between two looks of 0.3 s on 12-21
GAUGE_RATE = .47
# The reading at the release of the rounds played to their end, above the charge asked: CHARGE .45 was released at 0.58
# (all ten rolls of 12-21), the first look at or over it
OVER_CHARGE = .13


def _release_in(device, fill, charge):
    """
    Returns:
        float: Seconds from now until the gauge is where the release belongs, below 0 when it is past it
    """
    return (charge + OVER_CHARGE - fill) / GAUGE_RATE + older_by(device)


def _cancel(device):
    """The finger goes from the roll button to the cross and is lifted there"""
    builder = TouchBuilder(device, contact=CONTACT_ACTION)
    for part in (.4, .8, 1.):
        builder.move(*(round(a + (b - a) * part) for a, b in zip(ROLL_BUTTON, CANCEL))).commit().wait(30)
    builder.wait(80).up().commit()
    builder.send()


def charged_roll(ui, timeout=6., charge=None, fits=None):
    """
    Hold the roll button until the gauge is where the charge belongs, or turns back down, then release.

    The release is timed from the last look before it. 20202 12-24 01:16: with a look every 0.65 s the gauge read 0.37,
    then 0.72.

    Args:
        fits (Callable[[float | None], bool]): Asked once with the degrees from the view to the line on the ground, None
            if it was not seen until the release. The roll is cancelled if it says no. None: it goes whatever shows

    Returns:
        bool: If it was released, False if it was cancelled
    """
    from tasks.explore.minigames.bowling_view import aim_line

    before = ui.device.image
    builder = TouchBuilder(ui.device, contact=CONTACT_ACTION)
    builder.down(*ROLL_BUTTON).commit()
    builder.send()
    target = CHARGE if charge is None else charge
    peak = 0.
    without = 0
    fill = None
    wait = 0.
    clock = Timer(timeout).start()
    last = None
    look = 0.
    cancelled = False
    try:
        for _ in ui.loop(skip_first=False, timeout=timeout):
            now = clock.current_time()
            look = 0. if last is None else now - last
            last = now
            fill = gauge_fill(ui.device.image)
            if fill is None:
                without += 1
                if not peak and now > NO_GAUGE and without > 2:
                    logger.warning('T19: no gauge while the button is held')
                    cancelled = True
                    break
                continue
            if peak >= target - .1 and fill < peak - .1:
                break
            peak = max(peak, fill)
            if not fill:
                continue
            if fits is not None:
                line = aim_line(before, ui.device.image)
                if line is not None:
                    cancelled = not fits(line)
                    fits = None
                    if cancelled:
                        break
            left = _release_in(ui.device, fill, target)
            # The next look would come too late, a little slower than the last one counts too
            if left <= 1.3 * look:
                cancelled = fits is not None and not fits(None)
                wait = max(0., left)
                break
    finally:
        if cancelled:
            _cancel(ui.device)
        else:
            builder = TouchBuilder(ui.device, contact=CONTACT_ACTION)
            if wait:
                builder.wait(int(wait * 1000))
            builder.up().commit()
            builder.send()
        ui.device.stuck_record_clear()
    if cancelled:
        logger.info('T19: the roll is cancelled')
        return False
    logger.info(f'T19: released the roll {wait:.2f}s after gauge {fill if fill is None else round(fill, 2)}, '
                f'peak {peak:.2f}, a look every {look:.2f}s')
    return True


def turn_to(ui, lane, yaw, seconds=PUSH):
    """
    Turn the armadillo onto a lane with a short push of the stick. She goes a little way with it, and the camera with
    her, that keeps its direction.

    Args:
        lane (float): Bearing
        yaw (float): Bearing the camera looks at
    """
    def error(radius):
        x, y = angle_to_point(lane - yaw, radius)
        return abs(angle_diff(math.degrees(math.atan2(x - JOYSTICK_CENTER[0], JOYSTICK_CENTER[1] - y)), lane - yaw))

    ui.joystick.camera = yaw
    # Whole px: of the wide pushes the one that is nearest to the angle
    ui.joystick.steer(lane, radius=min(range(RADIUS_WALK, RADIUS_WALK - 8, -1), key=error))
    ui.joystick.release(after=seconds)


def _scene(image):
    return image[150:400:6, 200:1080:6].astype(int)


def _difference(a, b):
    return float(abs(a - b).mean())


# Mean difference of two still rear views at the same yaw and place. 20095 22:36: the view that came back after
# the roll was 7.5-8.4 from the view the roll left from, the armadillo stopped on the plaza 28, and the same
# place 3.4° earlier 19.9.
SAME_VIEW = 12.
# Mean difference of consecutive frames of a still view (1.6-4.4 on 20095), the follow camera moves 8-33
STILL_VIEW = 6.
# Seconds one still view has to stay without a clear reading of the barrels until it counts as the one of the previous
# roll. 20202 12-24 14:25:12: the view that came back was .8° beside it, 16.9 by _difference, and was waited for to
# the end
BACK_AFTER = 8.
# Mean difference up to which that is possible: 19.9 at 3.4° beside it, 28 from the plaza where the armadillo lay
OTHER_VIEW = 24.
# Seconds after a release until the game is believed that it did not take the roll: the counter still has it
NOT_TAKEN = 10.


def rear_view(ui, yaw, total, remaining, floor, reference=None, spec=None, released=None):
    """
    Wait for the view from the launch and read which way it looks.

    Args:
        yaw (float): Bearing the view is expected to have
        remaining (int): Rolls left at most
        reference: Scene of the view the previous roll left from: the view must come back to it first
        spec: The board, None to go by the yaw alone
        released (Timer): NOT_TAKEN, started at the last release. One roll more than `remaining` counts after it

    Returns:
        tuple[int, int, float, object] | None: (knocked, rolls left, the yaw, its scene), None without that view
    """
    from tasks.explore.minigames.bowling import _rear_view, read_rolls
    from tasks.explore.minigames.bowling_view import barrel_yaw

    unread = Timer(BACK_AFTER)
    previous = None
    for _ in ui.loop(skip_first=False, timeout=(25., 2)):
        if ui.appear(POPUP_CONFIRM) or ui.is_in_main():
            return None
        image = ui.device.image
        if not ui.appear(MG_BOWLING_ROLL) or not ui._mg_is_challenge_hud() or not _rear_view(image):
            previous = None
            continue
        state = read_rolls(image, total)
        most = remaining + bool(released is not None and released.reached())
        if state is None or not 0 < state[1] <= most or state[0] < floor:
            previous = None
            continue
        if state[0] == total:
            return total, state[1], yaw, None
        scene = _scene(image)
        # The follow camera of the last roll also shows the armadillo's back
        still = previous is not None and previous[0] == state and _difference(scene, previous[1]) < STILL_VIEW
        previous = state, scene
        if not still:
            unread.clear()
            continue
        # A clear reading needs no look at the old scene: the barrels are only at these places seen from the launch
        seen = None if spec is None else barrel_yaw(image, spec, yaw)
        if seen is None and reference is not None and _difference(scene, reference) >= SAME_VIEW:
            if spec is None or _difference(scene, reference) >= OTHER_VIEW:
                continue
            if not unread.started():
                unread.start()
            if not unread.reached():
                continue
            logger.info(f'T19: no clear barrels for {BACK_AFTER:.0f}s, the view counts as the one of the last roll')
        return *state, yaw if seen is None else seen, scene
    logger.warning('T19: the view from the launch did not come back')
    return None
