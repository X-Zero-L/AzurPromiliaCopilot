"""T05 变身菜鸡. Only advance through the seed course on observed collection progress."""
import math
import re

from alasio.base.exception import GameStuckError, GameTooManyClickError
from alasio.base.timer import Timer
from alasio.logger import logger

from assets.base.popup.asset import POPUP_CONFIRM
from assets.explore.asset import MG_CHALLENGE_CHECK, MG_EXIT, MG_SUBMAP_CHALLENGE_CHECK, MG_SUBMAP_RESTART
from assets.explore.chick.asset import CHICK_FLIGHT, CHICK_SEED_LABEL
from assets.story.asset import STORY_AUTO, STORY_HIDE, STORY_SKIP
from module.base.lang import game_lang
from module.base.words import is_row
from module.ocr.ocr import DigitCounter, Ocr
from tasks.explore.minigames.chick_plan import planner
from tasks.explore.minigames.data import MinigameSpec
from tasks.map.control.joystick import walk_pulse
from tasks.map.control.waypoint import GotoController
from tasks.map.keywords import WorldInteraction_4101, WorldInteraction_4104
from tasks.map.resource.resource import angle_diff, bearing
from tasks.map.world.world import DONE, FAILED, SKIP

OCR_REPLIES = Ocr((790, 255, 1250, 492), name='OCR_T05_REPLIES')
ACCEPT_REPLY = '我就不能辜负菜鸡的期待了'
DECLINE_REPLY = '抱歉,我还有点事'
OCR_SEEDS = DigitCounter((22, 120, 236, 148), name='OCR_T05_SEEDS')
OCR_WORLD_SEEDS = Ocr((112, 247, 181, 274), name='OCR_T05_WORLD_SEEDS')
OCR_SEED_SCORE = Ocr((1178, 81, 1255, 127), name='OCR_T05_SCORE')
OCR_SEED_GOAL = Ocr((838, 91, 868, 117), name='OCR_T05_GOAL')
OCR_CHICK_TIME = Ocr((559, 35, 656, 73), name='OCR_T05_TIME')


def _seed_label(ui):
    if ui.appear(CHICK_SEED_LABEL):
        return True
    # PL11027: the title was over a tree, at .75 for the entire
    # opening. This alternate read is scoped to the current transformation.
    return (getattr(ui, '_mg_chick_course', None) == 11027 and game_lang() == 'cn'
            and ui.appear(CHICK_FLIGHT) and ui.appear(MG_SUBMAP_CHALLENGE_CHECK)
            and ui.match_white(CHICK_SEED_LABEL, threshold=190, similarity=.85))


def _active(ui):
    # Live 13:16:47-13:17:12 20011: grass and sky behind the 挑战目标 heading kept it at .80 and
    # the restart row at .75 for 25 s while label and flight matched; the start gave up with the
    # course running. Read the heading's white text like the herd HUD does.
    if not ui.appear(CHICK_FLIGHT):
        return False
    restart, check = ui.appear(MG_SUBMAP_RESTART), ui.appear(MG_SUBMAP_CHALLENGE_CHECK)
    if _seed_label(ui):
        return restart or check or ui.match_white(MG_SUBMAP_CHALLENGE_CHECK, similarity=.83, threshold=215)
    # Live 12-19 15:18:19-34 20011: a pale rock behind 种子收集数 failed the label (and its white text) for 15 s
    # while the flight button, the heading and the restart row matched; the course never got another stride.
    # 16:32:19-34: a white wall behind the label and a pale trunk behind 重新挑战: then the seed counter itself,
    # the value _score reads anyway. The flight button only exists in the transformation.
    # Live 12-25 14:45:27-14:46:24 10104: grass behind all three, label .73, heading .84, restart row .72, while the
    # flight button stood at .96 and the counter read 0/19. So the heading is not asked for either.
    return restart or re.fullmatch(r'\d{1,2}[/／17]\d{2}1?',
                                   OCR_WORLD_SEEDS.ocr_single_line(ui.device.image).replace(' ', '')) is not None


def _parse_seeds(text, total):
    # PL10101 0/18 reads as 0118 or 0718 on the moving background.
    # Only repair the slash immediately before the exact goal from this course.
    # 10104 14:45:27 on: a grass blade behind the goal, 0/19 reads as 0/191 on two of three looks.
    match = re.fullmatch(rf'(0|[1-9]\d?)[/／17]{total}1?', text.replace(' ', ''))
    if match and int(match[1]) <= total:
        return int(match[1])
    return None


def _score(ui, total):
    if _active(ui):
        image = ui.device.image
        text = OCR_WORLD_SEEDS.ocr_single_line(image)
        count = _parse_seeds(text, total)
        if count is not None or re.fullmatch(r'\d{1,2}[/／17]\d{1,2}', text.replace(' ', '')):
            return count
        # PL10101 08:37: the upper right reads 00 then 01. The gold
        # threshold on the same bar must agree with this seed course.
        score = OCR_SEED_SCORE.ocr_single_line(image).strip()
        if (re.fullmatch(r'[0-9]{2}', score) and int(score) <= total
                and OCR_SEED_GOAL.ocr_single_line(image).strip() == str(total)):
            return int(score)
        return None
    elif ui.appear(MG_EXIT) and ui.appear(MG_CHALLENGE_CHECK):
        counter = OCR_SEEDS
    else:
        return None
    count, _, expected = counter.ocr_single_line(ui.device.image)
    return count if expected == total and 0 <= count <= total else None


def _tap_transform(ui, spec):
    previous = None
    for _ in ui.loop(skip_first=False, timeout=Timer(2.6)):
        if not ui.is_in_main() or ui.is_field_combat() or ui.appear(POPUP_CONFIRM):
            return False
        rows = ui.interact_rows([WorldInteraction_4101, WorldInteraction_4104])
        if len(rows) != 1:
            previous = None
            continue
        row = rows[0]
        if previous is not None and math.dist(previous, row.center) < 8:
            logger.info(f'T05 pl={spec.id}: starting 奇波变身')
            ui.device.click(row.button)
            return True
        previous = row.center
    return False


def _entry_pose(npc, chick):
    """Stand on Guagua's side of the pair, facing both within the interaction cone."""
    dx, dz = npc[0] - chick[0], npc[1] - chick[1]
    distance = math.hypot(dx, dz)
    if not .5 < distance < WorldInteraction_4101.range:
        return None
    ux, uz = dx / distance, dz / distance
    # 10101: the observed working pose was 0.67 m beyond Guagua, 2.43 m from the chick.
    # The opposite pose left the chick behind the player and gave no row for seven frames.
    offset = min(.8, WorldInteraction_4101.range - distance - .25)
    if offset < .45:
        return None
    outside = (npc[0] + offset * ux, npc[1] + offset * uz, npc[2])
    face = (npc[0] - .25 * ux, npc[1] - .25 * uz, npc[2])
    return outside, face


def _recover_transform(ui, spec, npc, chick):
    """PL10101: a late stride can leave the chick outside the three-metre interaction range."""
    from tasks.combat.enemy import enemy_bars
    from tasks.explore.minigames.cage_route import _floor, _samples
    from tasks.explore.minigames.camps import _close_plate, _protected
    from tasks.explore.minigames.runner import OCR_MG_INTERACT
    from tasks.map.control.waypoint import MotionModel

    if (game_lang() != 'cn' or spec.id != 10101 or spec.type != 5 or spec.plane != 100000
            or npc != spec.pos or chick.spawner != 281 or not ui._has_nav_context()):
        return False
    bird = spec.object_world_pos(chick)
    # 00:07: at (-362.73,-350.66) the player faced 77°, with the chick at
    # 217° and 3.34 m away. At the point below the prompt was visible in
    # repeated frames of the 17:46 run, with both characters in reach.
    stand = (-363.32, -351.20)
    if (math.dist(stand, npc[:2]) > .85 or math.dist(stand, bird[:2]) > 2.7
            or getattr(ui.device.image, 'shape', ()) != (720, 1280, 3)):
        return False
    walk = ui.nav_walk(spec.plane)
    mesh = getattr(walk, 'mesh', None)
    if mesh is None or mesh.tags is None or mesh.vertex_y is None:
        return False
    previous = last_view = None
    stepped = False
    for _ in ui.loop(skip_first=False, timeout=Timer(7., count=5)):
        image = ui.device.image
        if (not ui.is_in_main() or ui.appear(POPUP_CONFIRM) or ui._mg_is_challenge_hud()
                or ui.is_mounted() or ui.is_flying() or ui.is_field_combat() or ui.is_auto_fighting()
                or ui.is_combo() or enemy_bars(image)):
            return False
        fix = ui.minimap.update(image, rotation=True)
        here = fix.position
        if (not fix.local or fix.plane != spec.plane or here is None or fix.camera is None
                or fix.similarity < .68 or fix.inlier < .42 or _protected(ui) or _close_plate(image)
                or ui.nav_gate_at(spec.plane, here)):
            return False
        floor = _floor(mesh, here)
        height = ui.nav_height_here(here)
        if (floor is None or abs(floor - npc[2]) > .6
                or (height is not None and abs(height - floor) > 1.)):
            return False
        view = image[120:540:8, 240:1060:8].tobytes()
        if view == last_view:
            continue
        last_view = view
        stable = (previous and math.dist(previous[0].position, here) <= .2
                  and abs(angle_diff(previous[0].camera, fix.camera)) < 8.)
        gap = math.dist(here, stand)
        if not stepped:
            if (not .55 <= gap <= 1. or math.dist(here, (-362.73, -350.66)) > .3
                    or not WorldInteraction_4101.range < math.dist(here, bird[:2]) <= 3.6
                    or fix.rotation is None or abs(angle_diff(bearing(here, bird), fix.rotation)) < 120.
                    or OCR_MG_INTERACT.detect_and_ocr(image)):
                return False
            if not stable or abs(angle_diff(previous[0].rotation, fix.rotation)) > 10.:
                previous = fix, None
                continue
            line = walk.line(here, stand)
            if (line.is_blocked or line.water or line.steep or ui.nav_gate_at(spec.plane, stand)
                    or not ui.nav_flight_clear_of_gates(spec.plane, here, stand)):
                return False
            for point in _samples(here, stand, .1):
                y = _floor(mesh, point)
                if y is None or abs(y - floor) > .2:
                    return False
            logger.info(f'T05 pl=10101: step back towards Guagua from {here}')
            heading = bearing(here, stand) - fix.camera - GotoController.CONE_OFFSET
            walk_pulse(ui.device, heading, min(420, round(1000 * (gap - .15) / MotionModel.WALK_SPEED)))
            stepped = True
            previous = None
            continue
        # The 22:23 approach coasted a further 0.79 m along the pair.
        # Its sole transform row was below a separate map label at y=226.
        if gap > .85 or math.dist(here, npc[:2]) > 1.05 or math.dist(here, bird[:2]) > 2.8:
            previous = None
            continue
        rows = [r for r in OCR_MG_INTERACT.detect_and_ocr(image) if 300 <= r.center[1] <= 428]
        if not rows:
            previous = None
            continue
        if (len(rows) != 1 or rows[0].ocr_text.strip() != WorldInteraction_4101.cn
                or math.dist(rows[0].center, (824, 364)) > 10):
            return False
        if stable and math.dist(previous[1], rows[0].center) < 8:
            logger.info('T05 pl=10101: verified 奇波变身 after returning to Guagua')
            ui.device.click(rows[0].button)
            return True
        previous = fix, rows[0].center
    return False


def _engage(ui, spec, npc):
    ui._mg_dismount()
    here = ui.minimap.position
    if here is not None and math.dist(here, npc[:2]) <= 4:
        height = ui.nav_height_here(here)
        if height is not None and abs(height - npc[2]) > 3:
            logger.info(f'T05 pl={spec.id}: wrong height for the transformation row')
            return False
    if not ui._mg_move_to(spec.plane, npc, threshold=2.3, allow_fly=False, timeout=10):
        return False
    if _tap_transform(ui, spec):
        return True

    chicks = spec.objects_by_tag('qb')
    if len(chicks) != 1 or not ui.is_in_main() or ui.is_field_combat() or ui.appear(POPUP_CONFIRM):
        return False
    if hasattr(ui.device, 'stuck_record_add'):
        from tasks.explore.minigames.chick_entry import face_chick

        # The arrival can leave the chick in reach but behind the camera or
        # the player. Turn to it in place before the longer walk around Guagua.
        if face_chick(ui, spec, chicks[0]):
            return True
        if not ui.is_in_main() or ui.is_field_combat() or ui.appear(POPUP_CONFIRM):
            return False
    pose = _entry_pose(npc, spec.object_world_pos(chicks[0]))
    fix = ui.minimap.update(ui.device.image, rotation=False)
    if (pose is None or fix.position is None or fix.similarity < .68 or fix.inlier < .42
            or math.dist(fix.position, npc[:2]) > 3.0):
        return False
    height = ui.nav_height_here(fix.position)
    if height is not None and abs(height - npc[2]) > 3:
        return False
    outside, face = pose
    logger.info(f'T05 pl={spec.id}: no transformation row, approaching Guagua from {outside[:2]}')
    if math.dist(fix.position, outside[:2]) > .45:
        ui._mg_move_to(spec.plane, outside, threshold=.45, speed='walk', allow_fly=False, timeout=4.5)
    if not ui.is_in_main() or ui.is_field_combat():
        return False
    ui._mg_face_nearby(face)
    return _tap_transform(ui, spec) or _recover_transform(ui, spec, npc, chicks[0])


def _reply_icon(row):
    """The speech bubble beside the decline choice sometimes reads as 电."""
    if row.ocr_text.strip() != '电':
        return False
    x1, y1, x2, y2 = row.box
    return 837 <= x1 < x2 <= 866 and 395 <= y1 < y2 <= 423


def _start(ui, total):
    from tasks.story.story import STORY_SCENE_LINE

    started = False
    previous = None
    reply_seen = said = False
    timeout = Timer(45.0)
    accepted = False
    for _ in ui.loop(skip_first=False, timeout=timeout):
        if ui.appear(POPUP_CONFIRM):
            return False
        if started or _active(ui):
            score = _score(ui, total)
            if score == previous == 0:
                return True
            previous = score
            if _active(ui):
                continue
        else:
            previous = None
        if ui.is_in_main() or ui.handle_guide_card(interval=1):
            reply_seen = False
            continue
        if ui.appear(STORY_SKIP) and (ui.appear(STORY_AUTO) or ui.appear(STORY_HIDE)):
            # 10101 goes directly from Guagua's dialogue into the transformation.
            # Advance the dialogue line only, never click SKIP or an unrecognised reply.
            rows = OCR_REPLIES.detect_and_ocr(ui.device.image)
            if game_lang() == 'cn' and len(rows) == 3:
                # PL10105, 12-26 11027 and 20010: only discard a tiny icon on the same baseline
                # as the known second choice. An unknown third row blocks input.
                if (any(_reply_icon(row) for row in rows) and any(
                        is_row(r.ocr_text.replace(' ', '').replace('，', ',').rstrip('。.…'), DECLINE_REPLY)
                        and abs(r.center[1] - 410) <= 6 and r.box[0] >= 875 for r in rows)):
                    rows = [r for r in rows if not _reply_icon(r)]
            choices = {r.ocr_text.replace(' ', '').replace('，', ',').rstrip('。.…'): r for r in rows}
            # story_convenient 90001504. The first reply leads to 90001505. A JP reply wraps to two lines, so
            # the rows are told by their first characters, not counted
            accept = next((r for text, r in choices.items() if is_row(text, ACCEPT_REPLY)), None)
            decline = any(is_row(text, DECLINE_REPLY) for text in choices)
            if accept and decline and (len(rows) == 2 or game_lang() == 'jp'):
                if reply_seen and not accepted and ui.click_interval(accept.button, interval=2):
                    accepted = True
                    # The animation on PL10105 lasted another 17s. Let
                    # the transformation complete before exit handling.
                    timeout.reset()
                reply_seen = True
            else:
                reply_seen = False
                if accept and decline and not said:
                    # Where the third one stands tells what it is
                    said = True
                    found = [(r.ocr_text, tuple(map(int, r.box))) for r in rows]
                    logger.info(f'T05: not only the two answers: {found}')
                if not rows:
                    ui.click_interval(STORY_SCENE_LINE, interval=1.8)
            continue
        reply_seen = False
        if not started and ui._mg_try_start_intro_drawer():
            started = True
    return False


def chick_seeds(ui, spec: MinigameSpec):
    params = spec.parsed_params()
    seeds = [spec.object_world_pos(o) for o in spec.objects_by_tag('zz') if o.spawner == 6021410]
    npc = spec.objects_by_tag('npc')
    if (len(npc) != 1 or not seeds or len(set(seeds)) != len(seeds) or not params.get('tier3', '').isdigit()
            or params.get('maxGoals') != str(len(seeds)) or int(params['tier3']) != len(seeds)):
        return SKIP
    course = planner(spec)
    if course is None:
        logger.warning(f'T05 pl={spec.id}: the floors of this course are not in the data')
        return SKIP
    # Takes a while, so before the clock runs. What it finds on the way makes the next plans quick
    course.first(spec.pos[:2])
    _marker_tick(ui, spec, 'before')
    if not _engage(ui, spec, spec.object_world_pos(npc[0])):
        return FAILED
    ui._mg_chick_course = spec.id
    ui._mg_chick_best = 0
    talked = getattr(ui.minimap, 'position', None)
    try:
        started = _start(ui, len(seeds))
        if started and talked is not None and getattr(ui.minimap, 'plane', None) == spec.plane:
            # Live 00:31:39 20011: the ~30 s transformation dialogue outlasted the minimap's
            # local search, the whole-plane search found nothing and the course ran out
            # with no position. The chick appears where the player talked.
            ui.minimap.reckon(talked, 6.)
        if not started:
            logger.warning(f'T05 pl={spec.id}: missing transformation or confirmed seed counter 0/{len(seeds)}')
            result = FAILED
        else:
            # PL10106 09:24 and PL11027 10:07: six dialogue taps were still in the
            # click record, so the sixth flight raised GameTooManyClickError mid-course.
            _forget_clicks(ui, 'STORY_SCENE_LINE')
            # A round was measured with a look every .3 s, its camera lock counts looks
            ui.device.screenshot_interval_set(.3)
            try:
                result = _collect(ui, spec, seeds)
            except (GameTooManyClickError, GameStuckError):
                # The click guard stopped the action. Never tap flight
                # again or hand a transformed HUD to generic BACK.
                logger.warning(f'T05 pl={spec.id}: controls interrupted, waiting for the end of the transformation')
                result = FAILED
            finally:
                ui.device.screenshot_interval_set()
        if result == FAILED and _course_running(ui):
            ui._mg_exit_unresolved = True
            if _wait_for_end(ui):
                ui._mg_exit_unresolved = False
        best = _best(ui)
        if result == FAILED and best >= _tier(spec, 'tier1') and _course_over(ui):
            # Live 08:45:34-38 20011: the counter read 20/25 (2★) as the clock hit 00:00, but the
            # last pickup was not the target seed, so the solver failed and left the earned
            # chest. Whatever the course gave counts: claim it.
            # The seed list shrinks with every pickup (run12 logged 16/9): log the tiers instead.
            tiers = '/'.join(str(_tier(spec, t)) for t in ('tier1', 'tier2', 'tier3'))
            logger.info(f'T05 pl={spec.id}: the course ended at {best} seeds (tiers {tiers}), claiming the earned tier')
            result = _claim_course_tier(ui, spec, best)
        _marker_tick(ui, spec, 'after')
        return result
    finally:
        ui._mg_chick_course = None


def _marker_tick(ui, spec, when):
    # Coordinator 12-15 20:0x: the panel cannot tell which challenge counted; the tent tick can
    if _real_minimap(ui):
        from tasks.explore.minigames.marker import log_marker_tick

        log_marker_tick(ui, spec, when, back=when == 'before')


def _real_minimap(ui):
    from tasks.map.minimap.minimap import MinimapTracker

    return isinstance(getattr(ui, 'minimap', None), MinimapTracker)


def _best(ui):
    best = getattr(ui, '_mg_chick_best', 0)
    return best if isinstance(best, int) else 0


def _tier(spec, name):
    value = spec.parsed_params().get(name, '')
    return int(value) if value.isdigit() else 10 ** 6


def _course_over(ui):
    """Two plain world frames with no challenge HUD and no transformed controls."""
    over = Timer(1., count=1)
    for _ in ui.loop(skip_first=False, timeout=Timer(3., count=4)):
        if ui.is_in_main() and not ui._mg_is_challenge_hud() and not ui.appear(CHICK_FLIGHT) and not _seed_label(ui):
            if over.start().reached():
                return True
        else:
            over.clear()
    return False


def _course_running(ui):
    """A seed sprite can cover the label for seconds (PL20010 12:47). Any transformed control keeps us waiting."""
    for _ in ui.loop(skip_first=True, timeout=Timer(2.5, count=4)):
        if ui.appear(POPUP_CONFIRM):
            return False
        if _seed_label(ui) or ui.appear(CHICK_FLIGHT):
            return True
    return False


def _forget_clicks(ui, name):
    if hasattr(ui.device, 'click_record_remove'):
        ui.device.click_record_remove(name)


def _wait_for_end(ui):
    # On a transformed character, BACK can open the account's exit-to-login dialog.
    # Let the game clock expire. Reset the no-progress timer only on a real decrement.
    previous = None
    sample = Timer(3.)
    clear = Timer(1., count=1)
    alive = Timer(20.).start()
    for _ in ui.loop(skip_first=False, timeout=165.):
        # Live 10:51:13 20011: with the clock label unreadable no decrement cleared the stuck
        # record and GameStuckError restarted the game mid-round. Standing still is the plan.
        if alive.reached():
            alive.reset()
            ui.device.stuck_record_clear()
        if ui.appear(POPUP_CONFIRM):
            return False
        # A seed flew across the text on PL20010. In recovery only,
        # the remaining flight control and bright heading allow reading
        # the real countdown, never a movement or another takeoff.
        covered = (getattr(ui, '_mg_chick_course', None) == 20010 and game_lang() == 'cn'
                   and ui.appear(CHICK_FLIGHT)
                   and ui.match_white(MG_SUBMAP_CHALLENGE_CHECK, threshold=215, similarity=.93))
        if not _seed_label(ui) and not covered:
            if not ui.appear(CHICK_FLIGHT) and ui.is_in_main() and not ui._mg_is_challenge_hud():
                if clear.start().reached():
                    # Back in the world before the clock ran out she had left the course
                    ui._mg_proven = previous is not None and previous <= 10
                    return True
            else:
                clear.clear()
            continue
        clear.clear()
        if not sample.reached():
            continue
        sample.reset()
        text = OCR_CHICK_TIME.ocr_single_line(ui.device.image).replace(' ', '')
        match = re.fullmatch(r'0?([0-2])[:：]([0-5]\d)', text)
        if match:
            seconds = int(match[1]) * 60 + int(match[2])
            if previous is not None and seconds < previous:
                ui.device.stuck_record_clear()
            previous = seconds
    return False


def _claim_course_tier(ui, spec, best):
    """
    The course ended at `best` seeds: claim the tier it earned.

    A course played to its end counts on the panel at any tier. 12-19 20011 claimed 2★ (22/25, two chests) and was
    recorded skipped, so nothing told the three star pass to come back. 1-2★: DONE with the stars, the route record
    keeps them (below_three_stars). 3★: DONE only with the gold chest verified, else claimed again on the next visit.
    """
    from tasks.explore.minigames.rewards import collect_result

    stars = sum(best >= _tier(spec, t) for t in ('tier1', 'tier2', 'tier3'))
    result = collect_result(ui, spec, gold=stars == 3)
    if 1 <= stars < 3 and result != DONE:
        logger.info(f'T05 pl={spec.id}: course played to its end at {best} seeds ({stars}★), done for now')
        result = DONE
    if result == DONE:
        ui._mg_stars = stars
    return result


def _steady(fix):
    """A fix good enough to steer by.

    Live 22:02:20-44 20011: hovering over the wall at (98.9, 700.9) the minimap matched at .95-.96
    with inliers .418-.473 for 24 s. Two consecutive fixes over .42 were rare, the chick never got
    another stride and the course ended at 16/25. A near-perfect match carries a slightly lower
    inlier share.
    """
    return fix.similarity >= .68 and (fix.inlier >= .42 or (fix.similarity >= .9 and fix.inlier >= .38))


def _collect(ui, spec, seeds):
    from tasks.explore.minigames.chick_pilot import Pilot

    total = len(seeds)
    pilot = Pilot(ui, spec, planner(spec), lambda: _score(ui, total), _steady)
    # The clock of a round shows 2:30
    ui._mg_chick_best = best = pilot.fly(ui.loop(skip_first=False, timeout=Timer(155)))
    if pilot.left:
        return FAILED
    ui._mg_proven = best >= total
    returned = Timer(1., count=1)
    for _ in ui.loop(skip_first=False, timeout=Timer(8)):
        if ui.is_in_main() and not ui._mg_is_challenge_hud():
            if returned.start().reached():
                from tasks.explore.minigames.rewards import collect_result

                return collect_result(ui, spec, gold=True)
        else:
            returned.clear()
    return FAILED
