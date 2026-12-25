"""T19 滚地飞犰: the way in, the three rolls and the end of a round. Where a roll goes is in bowling_rolls."""
from __future__ import annotations

import math
import re

import cv2
from alasio.base.timer import Timer
from alasio.logger import logger

from assets.base.popup.asset import POPUP_CANCEL, POPUP_CONFIRM
from assets.explore.asset import MG_BOWLING_LEAVE, MG_BOWLING_LEAVE_CHECK, MG_BOWLING_ROLL, MG_CHALLENGE_CHECK, MG_EXIT
from module.base.lang import game_lang
from module.base.words import variants
from module.ocr.ocr import DigitCounter, Ocr
from tasks.explore.minigames.look_time import EXIT_AGAIN, SinceTouch
from tasks.map.resource.resource import angle_diff, bearing
from tasks.map.world.world import DONE, FAILED, SKIP


class BarrelCounter(DigitCounter):
    def format_result(self, result):
        # PL20203 rendered a 0/6 as 016 on all 28 observed frames. Only
        # recover a separator in a complete counter with a known denominator.
        text = ''.join(result.split()).replace('O', '0')
        match = re.fullmatch(r'([0-9]|10)[/／1](6|10)', text)
        if match:
            knocked, total = map(int, match.groups())
            if knocked <= total:
                return knocked, total - knocked, total
        return 0, 0, 0


OCR_BARRELS = BarrelCounter((125, 121, 185, 146), name='OCR_BARRELS')
OCR_ROLLS = Ocr((125, 148, 185, 174), name='OCR_ROLLS')


def _barrels(spec):
    """Keep the live denominator separate from medal thresholds and the turn list."""
    # PL20202 declares blq:blq0:blq1 and waveCount=3. Only blq has
    # placements, ten in all. Neither the empty tags nor the rebounds
    # create extra barrels, extra rolls or points towards the gold six.
    params = spec.parsed_params()
    tags = params.get('waveTagList', 'blq').split(':')
    if 'waveTagList' in params and (not tags or tags[0] != 'blq'
                                   or params.get('waveCount') != str(len(tags))):
        return []
    barrels = [o for o in spec.objects_by_tag('blq') if o.spawner == 6021640]
    if not spec.target_3star_score or not 0 < spec.target_3star_score <= len(barrels):
        return []
    return barrels


def read_rolls(image, total):
    knocked, _, maximum = OCR_BARRELS.ocr_single_line(image)
    if maximum != total or not 0 <= knocked <= total:
        return None
    # The slash of 3/3 reads as 1 (12036) or, before wheat, as 7 (20009): no count of rolls has either digit there
    text = ''.join(OCR_ROLLS.ocr_single_line(image).split())
    # PL20009 at the tree: 3l3. PL20203 over grass: 3i3. Only
    # accept these exact forms of a full opening turn counter.
    if game_lang() == 'cn' and text in ('3l3', '3i3'):
        text = '3/3'
    match = re.fullmatch(r'([0-3])[/／17]3', text)
    if match is None:
        return None
    return knocked, int(match[1])


def wait_for_roll(ui, total, remaining, floor=0):
    previous = None
    # A seconds-only Alasio timeout waits for 2 frames per second as well.
    # PL20203 needed 29 s for 28 frames. Bound waits on a slow cloud stream.
    for _ in ui.loop(skip_first=False, timeout=(14., 2)):
        if ui.appear(POPUP_CONFIRM):
            return None
        if not ui.appear(MG_BOWLING_ROLL) or not ui._mg_is_challenge_hud():
            previous = None
            continue
        result = read_rolls(ui.device.image, total)
        if result is not None and result[0] >= floor and result[1] == remaining and result == previous:
            return result
        previous = result
    return None


def _rear_view(image):
    # In the overhead replay both the HUD and roll button can be visible. The
    # controllable rear view has the armadillo's orange back below the lane.
    if getattr(image, 'shape', ()) != (720, 1280, 3):
        return False
    hud = cv2.cvtColor(image[596:682, 490:790], cv2.COLOR_RGB2HSV)
    warm = cv2.inRange(hud, (0, 60, 155), (23, 255, 255))
    # PL12036 02:35:25: MISS extended 17 px into this strip (610 px total).
    # The orange markings in the rear view form a taller connected region.
    _, _, stats, _ = cv2.connectedComponentsWithStats(warm)
    return any(h >= 20 and area >= 250 for _, _, _, h, area in stats[1:].tolist())


def _gold_marker(ui, spec):
    """Only on a fresh local fix, project an unambiguous in-view marker onto the gold slot."""
    from tasks.chest.indicator import chest_indicators, indicator_position

    gold = spec.objects_by_tag('chest_2')
    if len(gold) != 1 or gold[0].spawner != 50030:
        return False
    fix = ui.minimap.update(ui.device.image, rotation=False)
    if (fix.position is None or fix.camera is None or fix.similarity < 0.68 or fix.inlier < 0.42
            or not fix.local):
        return False
    pos = spec.object_world_pos(gold[0])[:2]
    others = [spec.object_world_pos(o)[:2] for o in spec.objects_by_tag('chest_0', 'chest_1')]
    for indicator in chest_indicators(ui):
        if indicator.side:
            continue
        target = indicator_position(indicator, fix.position, fix.camera)
        if target and math.dist(target, pos) <= 0.85 and all(math.dist(target, p) > 1.4 for p in others):
            return True
    return False


def _leave_dialog(image):
    """Confirm only the exact, known T19 abandon prompt, including its body."""
    from tasks.explore.minigames.runner import FORBIDDEN_DIALOG_WORDS, OCR_MG_DIALOG

    texts = [''.join(str(r.ocr_text or '').split()) for r in OCR_MG_DIALOG.detect_and_ocr(image)]
    if any(word in ''.join(texts) for word in FORBIDDEN_DIALOG_WORDS):
        return False
    expected = {'重新挑战', '是否重新开始当前挑战', '取消', '放弃挑战'}
    return set(texts) - {'X', 'x', '×'} == expected


def _launch_controls(ui):
    """The launch with its buttons, not the replay from above. A tree shades the upper left at 20009."""
    if not ui.appear(MG_BOWLING_ROLL) or not _rear_view(ui.device.image):
        return False
    if ui.appear(MG_EXIT) and ui._mg_is_challenge_hud():
        return True
    # 20009 07:28:18: the exit .83 and the heading .81 in luma, the white icon alone .986
    return (ui.match_white(MG_EXIT, threshold=215, similarity=.97)
            and ui.appear(MG_CHALLENGE_CHECK, similarity=.80))


def _leave_bowling(ui):
    """Open T19's exit once and wait for the world. BACK cancels the abandonment dialog."""
    opened = confirmed = False
    again = SinceTouch(ui.device, EXIT_AGAIN)
    seen = 0
    for _ in ui.loop(skip_first=False, timeout=(12., 2)):
        if ui.is_in_main():
            return True
        if ui.appear(POPUP_CONFIRM):
            return False
        if confirmed:
            if again.reached() and ui.appear(MG_BOWLING_LEAVE_CHECK) and _leave_dialog(ui.device.image):
                ui.device.click(MG_BOWLING_LEAVE)
                again.reset()
            continue
        if not opened:
            # A stale prompt, a replay without controls or another challenge
            # cannot establish that this is a live bowling session.
            if not _launch_controls(ui):
                return False
            seen += 1
            if seen >= 2:
                ui.device.click(MG_EXIT)
                seen = 0
                opened = True
                again.reset()
            continue
        if not (ui.appear(MG_BOWLING_LEAVE_CHECK) and ui.appear(MG_BOWLING_LEAVE) and ui.appear(POPUP_CANCEL)):
            seen = 0
            if again.reached() and _launch_controls(ui):
                ui.device.click(MG_EXIT)
                again.reset()
            continue
        seen += 1
        if seen >= 2:
            if not _leave_dialog(ui.device.image):
                logger.warning('T19: unexpected exit dialog, leaving it untouched')
                return False
            ui.device.click(MG_BOWLING_LEAVE)
            confirmed = True
            again.reset()
    return False


# Seconds from the third release to the world. A round played to its end comes back after 12.3 to 12.8 (20009, 20203,
# 12035 on 12-24), one whose roll left the challenge area after 3.5 to 5.7 (4 rounds), and that one is lost whatever
# was down before (20202 12-21 21:14: 8/10, no stars, no chest)
ROUND_ENDS = 9.


def finish_bowling(ui, spec, total, knocked, third=None):
    """
    A low score, an unknown score or the return to the world alone cannot award gold.

    Args:
        third (Timer): ROUND_ENDS, started when the third roll was released. None when it was not: the round only ends
            before it with all barrels down
    """
    previous = None
    markers = 0
    back = False
    misses = Timer(2., count=2)
    for _ in ui.loop(skip_first=False, timeout=(14., 2)):
        if ui.appear(POPUP_CONFIRM):
            return FAILED
        if ui._mg_is_challenge_hud():
            count, _, maximum = OCR_BARRELS.ocr_single_line(ui.device.image)
            if maximum == total and knocked <= count <= total and previous == count:
                knocked = count
            previous = count if maximum == total else None
            markers = 0
            continue
        previous = None
        if not ui.is_in_main():
            markers = 0
            continue
        if not back:
            back = True
            if 0 < knocked < total and (third is None or not third.reached()):
                logger.info(f'T19 pl={spec.id}: the roll left the challenge area, the round is lost with '
                            f'{knocked}/{total} down')
                knocked = 0
        if knocked >= spec.scores[0]:
            from tasks.explore.minigames.rewards import collect_result

            ui._mg_stars = sum(knocked >= score for score in spec.scores)
            # A lower tier opens its own chests and counts them across visits, never gold
            return collect_result(ui, spec, gold=knocked >= spec.target_3star_score)
        if knocked < spec.scores[0] and not markers:
            logger.info(f'T19 pl={spec.id}: round finished at {knocked}/{total}, below the first chest')
        markers = markers + 1 if _gold_marker(ui, spec) else 0
        if markers >= 2:
            return ui._mg_claim_all_rewards(spec, require_chest=True)
        if not markers:
            if misses.start().reached():
                return FAILED
    return FAILED


def _launch_side(spec, entrance):
    """Approach the sign from inside the launch area, clear of the untransformed armadillo."""
    starts = spec.objects_by_tag('start')
    if len(starts) != 1:
        return None
    start = spec.object_world_pos(starts[0])
    distance = math.dist(start[:2], entrance[:2])
    if distance < 1. or abs(start[2] - entrance[2]) > 1.5:
        return None
    pose = tuple(a + (b - a) * .85 / distance for a, b in zip(entrance, start))
    if any(math.dist(pose[:2], spec.object_world_pos(o)[:2]) < 1. for o in spec.objects_by_tag('qb')):
        return None
    return pose


def _around_sign(spec, entrance, fix):
    """PL20009 stopped 0.7 m behind the solid sign. Walk around its free side."""
    start = _launch_side(spec, entrance)
    if start is None:
        return ()
    dx, dz = ((a - b) / .85 for a, b in zip(start[:2], entrance[:2]))
    x, z, y = entrance
    here = fix.position
    if math.dist(here, (x, z)) > 1.4 or (here[0] - x) * dx + (here[1] - z) * dz > -.25:
        return ()
    animals = [spec.object_world_pos(o)[:2] for o in spec.objects_by_tag('qb')]
    for side in (-1.35, 1.35):
        via = tuple((x + dx * t - dz * side, z + dz * t + dx * side, y) for t in (-.70, .90))
        if all(math.dist(p[:2], animal) >= 1.2 for p in via for animal in animals):
            return via
    return ()


def _pasture_entry(ui, spec, entrance, target=None):
    """Approach PL20203 from the open west side and read the row before touching the camera."""
    from tasks.explore.minigames.bowling_plan import remember_yaw
    from tasks.combat.enemy import enemy_bars
    from tasks.explore.minigames.bowling_brake import brake_point
    from tasks.explore.minigames.cage_route import _floor, _samples, _stable_position
    from tasks.explore.minigames.camps import _close_plate, _protected
    from tasks.explore.minigames.runner import OCR_MG_INTERACT

    signs = spec.objects_by_tag('npc')
    animals = spec.objects_by_tag('qb')
    if (spec.type != 19 or spec.plane != 101000 or len(signs) != 1 or signs[0].spawner != 6040898
            or entrance != spec.object_world_pos(signs[0]) or len(animals) != 1 or not ui._has_nav_context()):
        return False
    animal = spec.object_world_pos(animals[0])
    walk = ui.nav_walk(spec.plane)
    mesh = getattr(walk, 'mesh', None)
    if mesh is None or mesh.tags is None or mesh.vertex_y is None:
        return False
    # 18:26:48 and 17:30:10: a stable transform row at x=393.23–393.27.
    # At (394.07, 289.72) six camera turns saw the back of the sign.
    stand = (393.23, 290.48)
    here = _stable_position(ui, spec.plane)
    if here is None or ui.is_mounted() or ui._mg_is_challenge_hud():
        return False
    if math.dist(here, stand) > .85:
        if math.dist(here, spec.pos[:2]) > 3.6:
            return False
        for goal, radius in (((394.1, 293.8), .85), (stand, .4)):
            if ui.nav_gate_at(spec.plane, here) or not ui.nav_flight_clear_of_gates(spec.plane, here, goal):
                return False
            line = walk.line(here, goal)
            if line.is_blocked or line.water or line.steep:
                return False
            for point in (here, *_samples(here, goal, .3)):
                y = _floor(mesh, point)
                if (y is None or abs(y - entrance[2]) > .6 or math.dist(point, entrance[:2]) < .65
                        or math.dist(point, animal[:2]) < 1.2):
                    return False
            requested = brake_point(ui, spec, walk, here, goal)
            if requested is None:
                return False
            logger.info(f'T19 pl={spec.id}: approach the launch side from {here} towards {requested}')
            # A walk timeout was followed by the exact row on W. Verify
            # the actual stop rather than authorizing a tap from the walk.
            ui._mg_move_to(spec.plane, (*requested, entrance[2]), threshold=radius, speed='walk',
                           allow_fly=False, timeout=14.)
            here = _stable_position(ui, spec.plane)
            # Always check the original western interaction radius, even
            # when the movement command ended earlier on the same line.
            if (here is None or ui.is_mounted() or ui._mg_is_challenge_hud()
                    or math.dist(here, goal) > radius + .45):
                return False

    def rows_here():
        return [r for r in OCR_MG_INTERACT.detect_and_ocr(ui.device.image)
                if 775 <= r.center[0] <= 915 and 300 <= r.center[1] <= 428] or None

    rows = rows_here() if target is not None else None
    if rows and _turn_keeping_prompt(ui, target, rows_here, rows) is None:
        return False
    previous = None
    for _ in ui.loop(skip_first=False, timeout=(5., 3)):
        if (not ui.is_in_main() or ui.appear(POPUP_CONFIRM) or ui._mg_is_challenge_hud()
                or ui.is_field_combat() or ui.is_auto_fighting() or ui.is_combo() or ui.is_flying() or ui.is_mounted()
                or enemy_bars(ui.device.image) or _protected(ui) or _close_plate(ui.device.image)):
            return False
        fix = ui.minimap.update(ui.device.image, rotation=False)
        if (not fix.local or fix.plane != spec.plane or fix.position is None or fix.similarity < .68
                or fix.inlier < .42 or math.dist(fix.position, stand) > .85 or fix.position[0] >= entrance[0]
                or math.dist(fix.position, animal[:2]) < 1.2 or ui.nav_gate_at(spec.plane, fix.position)):
            return False
        y = _floor(mesh, fix.position)
        if y is None or abs(y - entrance[2]) > .6:
            return False
        rows = [r for r in OCR_MG_INTERACT.detect_and_ocr(ui.device.image)
                if 775 <= r.center[0] <= 915 and 300 <= r.center[1] <= 428]
        if not rows:
            previous = None
            continue
        if (len(rows) != 1 or rows[0].ocr_text.replace(' ', '') not in ('奇波变身', '滚地飞犰')
                or math.dist(rows[0].center, (825, 364)) > 12):
            return False
        row = rows[0]
        if (previous and math.dist(previous[0], fix.position) <= .25 and previous[1] == row.ocr_text
                and math.dist(previous[2], row.center) <= 6.):
            remember_yaw(ui, fix)
            logger.info(f'T19 pl={spec.id}: verified transform on the west side at {fix.position}')
            ui.device.click(row.button)
            return True
        previous = fix.position, row.ocr_text, row.center
    return False


def _turn_keeping_prompt(ui, target, prompt, row):
    """
    Turn the view onto the first lane before the tap, the rear view keeps it. PL12036: rotating the camera
    concealed an already active transformation row, so turn back when the row is gone.

    Returns:
        The prompt row after the turn, None if it is gone even after turning back
    """
    if target is None:
        return row
    fix = ui.minimap.update(ui.device.image, rotation=False)
    if not isinstance(fix.camera, (int, float)) or abs(angle_diff(target, fix.camera)) <= 2.5:
        return row
    before = fix.camera
    ui.camera_set(target, threshold=2.5, trials=6)
    row = prompt()
    if row is None:
        logger.info(f'T19: the transformation row is gone at the lane view, turning back to {before:.0f}°')
        ui.camera_set(before, threshold=5)
        row = prompt()
    return row


def _transform_before_turn(ui, spec, entrance, target=None):
    """PL12036: rotating the camera concealed an already active transformation row."""
    from tasks.explore.minigames.bowling_plan import remember_yaw
    from tasks.explore.minigames.runner import OCR_MG_INTERACT

    if game_lang() != 'cn' or getattr(ui.device.image, 'shape', None) != (720, 1280, 3):
        return None
    here = ui.minimap.position
    if here is None or math.dist(here, entrance[:2]) > 2.5:
        # PL20095: the row was already readable while still walking in,
        # more than 3m from the sign. Continue the ordinary approach.
        return None

    def prompt():
        rows = [r for r in OCR_MG_INTERACT.detect_and_ocr(ui.device.image)
                if 775 <= r.center[0] <= 915 and 352 <= r.center[1] <= 376]
        if len(rows) == 1 and rows[0].ocr_text.replace(' ', '') in ('奇波变身', '滚地飞犰'):
            return rows[0]
        return None

    first = prompt()
    if first is None:
        return None
    first = _turn_keeping_prompt(ui, target, prompt, first)
    if first is None:
        return None
    for _ in ui.loop(skip_first=False, timeout=(2.5, 2)):
        if not ui.is_in_main() or ui.is_field_combat() or ui.appear(POPUP_CONFIRM):
            return False
        fix = ui.minimap.update(ui.device.image, rotation=False)
        if (fix.position is None or not fix.local or fix.plane != spec.plane or fix.similarity < .68
                or fix.inlier < .42 or math.dist(fix.position, entrance[:2]) > 2.5):
            return False
        second = prompt()
        if second is None or first.ocr_text != second.ocr_text or math.dist(first.center, second.center) > 8:
            return False
        logger.info(f'T19 pl={spec.id}: confirmed transformation before turning the camera')
        remember_yaw(ui, fix)
        ui.device.click(second.button)
        return True
    return False


def _enter(ui, spec, entrance, heading, target=None):
    """
    Args:
        heading (float): World bearing of the view onto the barrels
        target (float): Minimap cone reading of that view
    """
    from tasks.explore.minigames.bowling_plan import remember_yaw

    if spec.id == 20203 and game_lang() == 'cn':
        return _pasture_entry(ui, spec, entrance, target)
    # PL20009: 1.0 m behind the sign gave no prompt. PL12036 showed the
    # transformation on the launch side at 0.43 and 0.71 m, not behind it at 0.84 m.
    for goal, radius in ((entrance, .62), (_launch_side(spec, entrance), .40)):
        if goal is None or not ui.is_in_main() or ui.is_field_combat() or ui.appear(POPUP_CONFIRM):
            return False
        ready = _transform_before_turn(ui, spec, entrance, target)
        if ready is not None:
            return ready
        arrived = ui._mg_move_to(spec.plane, goal, threshold=radius, speed='walk', allow_fly=False, timeout=12.)
        if not ui.is_in_main() or ui.is_field_combat() or ui.appear(POPUP_CONFIRM):
            return False
        detour = ()
        if not arrived:
            fix = ui.minimap.update(ui.device.image, rotation=False)
            if (fix.position is None or not fix.local or fix.similarity < .68 or fix.inlier < .42
                    or math.dist(fix.position, entrance[:2]) > 2.5):
                continue
            if goal == entrance:
                detour = _around_sign(spec, entrance, fix)
        ready = _transform_before_turn(ui, spec, entrance, target)
        if ready is not None:
            return ready
        if goal != entrance:
            ui._mg_face_nearby(entrance)
        # The rear view keeps the yaw remembered below; the planned rolls turn from it. 20202 (12-15 17:54): turning
        # to the lane before any row was seen hid the sign at 1.6 m and the entry failed twice; the old heading turn
        # had found the row on 12-14 07:31.
        ui.camera_set(heading, threshold=8)
        if not ui.is_in_main() or ui.is_field_combat() or ui.appear(POPUP_CONFIRM):
            return False
        fix = ui.minimap.update(ui.device.image, rotation=False)
        remember_yaw(ui, fix, heading)
        triggers = ('奇波变身', '滚地飞犰')
        trigger = ui._mg_trigger_prompt(spec, keywords=triggers, wait_s=3.)
        if trigger is None and target is not None and fix.position is not None:
            # PL12036: a view away from the sign can hide the row. Face the sign, the rear view turns later.
            from tasks.explore.minigames.bowling_plan import cone_target

            logger.info(f'T19 pl={spec.id}: no transformation row at the lane view, facing the sign')
            sign = bearing(fix.position, entrance)
            ui.camera_set(cone_target(sign), threshold=8)
            remember_yaw(ui, ui.minimap.update(ui.device.image, rotation=False), sign)
            trigger = ui._mg_trigger_prompt(spec, keywords=triggers, wait_s=3.)
        if trigger is not None:
            return any(trigger in variants(word) for word in triggers)
        for pos in detour:
            if not ui.is_in_main() or ui.is_field_combat() or ui.appear(POPUP_CONFIRM):
                return False
            # 20009 07:23: the detour stopped 0.85 m short and ended the challenge. Try the launch side next.
            if not ui._mg_move_to(spec.plane, pos, threshold=.45, speed='walk', allow_fly=False, timeout=6.):
                break
    return False


def _real_minimap(ui):
    from tasks.map.minimap.minimap import MinimapTracker

    return isinstance(getattr(ui, 'minimap', None), MinimapTracker)


def play_bowling(ui, spec):
    from tasks.explore.minigames.bowling_plan import cone_target
    from tasks.explore.minigames.bowling_rolls import spec_rolls, view_bearing

    ui._bowling_yaw = None
    rolls = spec_rolls(spec)
    entrances = spec.objects_by_tag('npc')
    if rolls is None or len(entrances) != 1:
        return SKIP
    entrance = spec.object_world_pos(entrances[0])
    ui._mg_dismount()
    # Diagnostic: 雾叶密林 counted only one of 12035 / 12036 after full rounds of both; the tent tick tells which
    ticked = spec.id in (12035, 12036) and _real_minimap(ui)
    if ticked:
        from tasks.explore.minigames.marker import log_marker_tick

        log_marker_tick(ui, spec, 'before', back=True)
    entered, result = False, FAILED
    try:
        middle = view_bearing(spec)
        entered = _enter(ui, spec, entrance, middle, cone_target(middle))
        if not entered:
            return FAILED
        ui._mg_settle(1.5)
        ui._mg_dismiss_intro()
        result = _play_turns(ui, spec, rolls)
        if result == FAILED and not ui.is_in_main():
            _leave_bowling(ui)
        if ticked and ui.is_in_main():
            log_marker_tick(ui, spec, 'after')
        return result
    finally:
        if entered and result != DONE and not ui.is_in_main():
            # A blank tap and BACK, the way out of other challenges, close the page that ends this one (20009)
            ui._mg_exit_unresolved = True
            logger.warning(f'T19 pl={spec.id}: the round could not be left, no further challenge now')


def _aimed_roll(ui, spec, rolls, yaw, knocked, weak, place=(0., 0.), later=False, taken=True):
    """
    Turn her onto the best lane from where she stands and roll. The push for the turn moves her, so the place is read
    from the barrels after it, and the line on the ground tells if the roll from there is a good one.

    Args:
        yaw (float): Bearing of the view
        weak (bool): Roll no further than a few metres
        place: Metres east and north of the launch where she stands
        later (bool): Not the first roll. No line on the ground was seen at these
        taken (bool): If the game takes weak rolls, as far as is known

    Returns:
        tuple[bool, tuple[float, float], bool]: If there was a roll, where she stands, and if it was a weak one
    """
    from tasks.explore.minigames.bowling_plan import (ENOUGH, NEAR_LANE, PUSH, SAFE_CHARGE, SAME_LANE, STAYS_LAST,
                                                      WALKS, charged_roll, turn_to)
    from tasks.explore.minigames.bowling_rolls import PUSH_GOES, STAYS
    from tasks.explore.minigames.bowling_view import barrel_place

    if weak:
        return charged_roll(ui, charge=SAFE_CHARGE), place, True
    lane = way = None
    tries, walks = list(ENOUGH), WALKS
    while tries:
        before = lane
        lane, looks = rolls.push(place, look=not walks)
        logger.info(f'T19 pl={spec.id}: from {place[0]:+.1f}, {place[1]:+.1f} m a push along {lane:.0f}°'
                    f'{"" if looks else " to a better place"}, view {yaw:.1f}°')
        turn_to(ui, lane, yaw, PUSH)
        ui._mg_settle(.5)
        if not _launch_there(ui):
            logger.warning(f'T19 pl={spec.id}: the launch is gone, no roll')
            return False, place, False
        # Something she stands at may have held her before the wall
        ends = rolls.pushed(place, lane), rolls.pushed(place, lane, PUSH_GOES / 2)
        seen = (barrel_place(ui.device.image, spec, yaw, ends[0], knocked)
                or barrel_place(ui.device.image, spec, yaw, ends[1], knocked))
        place = ends[0] if seen is None else seen[0]
        if not looks:
            walks -= 1
            continue
        enough = tries.pop(0)
        way = lane

        def fits(line, place=place, enough=enough, before=before, lane=lane):
            nonlocal way
            seen = line is not None and abs(angle_diff(yaw + line, lane)) < NEAR_LANE
            # Else it may be the way back from a fence, that the line shows too. Then she looks where she was pushed to:
            # at the first roll, where a line is there, she is pushed that way twice
            way = (yaw + line) % 360. if seen else lane
            sure = seen or later or not enough or before is not None and abs(angle_diff(before, lane)) < SAME_LANE
            share, stays = rolls.share(place, way)
            logger.info(f'T19 pl={spec.id}: {"the line on the ground" if seen else f"no line that fits ({line}), it"} '
                        f'goes along {way:.0f}°, {share:.0%} of the best roll, {stays:.0%} inside')
            return sure and share >= enough and stays >= (STAYS if enough else STAYS_LAST)

        # Work it out before the charge
        rolls.share(place, lane)
        went = charged_roll(ui, fits=fits)
        if went:
            break
        ui._mg_settle(.5)
        if not _launch_there(ui):
            logger.warning(f'T19 pl={spec.id}: the cancelled roll went')
            went = True
            break
    else:
        # No way was good enough: a weak one keeps what is down, and the next one starts from the launch
        logger.warning(f'T19 pl={spec.id}: no good way for this roll, {"a weak one" if taken else "it goes anyway"}')
        if taken:
            return charged_roll(ui, charge=SAFE_CHARGE), place, True
        went = charged_roll(ui)
    if went:
        rolls.rolled(place, way)
    return went, place, False


def _planned_turns(ui, spec, total, rolls):
    """
    Three rolls along the lanes of bowling_rolls. All three are always taken: the challenge only ends after the last
    one, and only a round played to its end counts for the region.
    """
    from tasks.explore.minigames.bowling_plan import NOT_TAKEN, SAFE_CHARGE, charged_roll, rear_view
    from tasks.explore.minigames.bowling_rolls import view_bearing
    from tasks.explore.minigames.bowling_view import barrel_place

    # Without a clear minimap at the tap: the view was turned to the barrels before it
    yaw = view_bearing(spec) if ui._bowling_yaw is None else ui._bowling_yaw
    reference = released = None
    place = 0., 0.
    knocked, left = 0, 3
    # With three stars down a roll can only lose them: a weak one, unless the game turns out not to take such rolls
    weak, taken, went = False, True, True
    # Rolls the game does not take come again, but not for ever
    for _ in range(5):
        # Without a roll she stands where the pushes brought her: neither the barrels as seen from the launch nor the
        # last view tell anything
        view = rear_view(ui, yaw, total, left, knocked, *((reference, spec) if went else (None, None)), released)
        if view is None:
            logger.warning(f'T19 pl={spec.id}: no settled rear view for roll {4 - left}')
            if ui.is_in_main():
                break
            if not _launch_shown(ui):
                return FAILED
            weak = taken and knocked >= spec.target_3star_score
            logger.info(f'T19 pl={spec.id}: roll {4 - left} from the current view to finish the round')
            place = 0., 0.
            went = charged_roll(ui, charge=SAFE_CHARGE if weak else None)
            if went and not weak:
                rolls.rolled(place)
            reference = None
        else:
            ours = left
            knocked, left, yaw, reference = view
            if knocked == total:
                return finish_bowling(ui, spec, total, knocked)
            if left > ours:
                logger.warning(f'T19 pl={spec.id}: the game did not take the last roll{", a weak one" if weak else ""}')
                taken = taken and not weak
            weak = taken and knocked >= spec.target_3star_score
            # After a roll she is back on the launch
            place = place if left > ours or not went else (0., 0.)
            seen = barrel_place(ui.device.image, spec, yaw, place, knocked)
            place, looks = (place, None) if seen is None else seen
            rolls.start(knocked, looks, went=left <= ours)
            logger.info(f'T19 pl={spec.id}: {knocked}/{total}, roll {4 - left}{", a weak one" if weak else ""}')
            went, place, weak = _aimed_roll(ui, spec, rolls, yaw, knocked, weak, place, later=left < 3, taken=taken)
        if not went:
            # The counter and the world tell the next view if the round goes on
            ui._mg_settle(1.)
            if ui.is_in_main():
                break
            continue
        released = Timer(NOT_TAKEN).start()
        left -= 1
        if not left:
            break
        ui._mg_settle(3.)
    # A weak roll does not leave the area, whenever the world is back
    ends = Timer(ROUND_ENDS)
    if not weak:
        ends = ends.start() if not left else None
    return finish_bowling(ui, spec, total, knocked, ends)


def _launch_shown(ui):
    return ui.appear(MG_BOWLING_ROLL) and ui._mg_is_challenge_hud()


def _launch_there(ui):
    """The launch with its button, looked for over 2 s. Nobody has seen the button right behind a push yet."""
    for _ in ui.loop(skip_first=False, timeout=(2., 3)):
        if _launch_shown(ui):
            return True
        if ui.is_in_main():
            return False
    return False


def _play_turns(ui, spec, rolls):
    total = len(_barrels(spec))
    if wait_for_roll(ui, total, 3) != (0, 3):
        return FAILED
    ui.device.stuck_record_clear()
    # Both counters and the launch control are visible during the opening countdown.
    ui._mg_settle(3.2)
    return _planned_turns(ui, spec, total, rolls)
