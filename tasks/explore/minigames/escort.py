"""On-foot exploration challenges with separate start, objective and reward locations."""
from __future__ import annotations

import math
from contextlib import contextmanager
from typing import TYPE_CHECKING

from alasio.base.timer import Timer
from alasio.logger import logger

from assets.base.popup.asset import POPUP_CONFIRM
from assets.explore.asset import MG_SUBMAP_CHALLENGE_CHECK
from assets.story.asset import STORY_AUTO, STORY_HIDE, STORY_SKIP
from module.ocr.ocr import DigitCounter, Ocr
from tasks.chest.chest import CHEST_INTERACTIONS
from tasks.explore.minigames.data import MinigameSpec
from tasks.explore.minigames.dulu import drive_dulu
from tasks.map.control.waypoint import GotoController
from tasks.map.keywords import WorldInteraction_120
from tasks.map.resource.resource import angle_diff, bearing
from tasks.map.world.world import DONE, FAILED, SKIP

if TYPE_CHECKING:
    from tasks.explore.minigames.runner import WorldMinigames


# Both goals are under the minimap on the normal world HUD. Only read their counters.
OCR_RESCUED = DigitCounter((111, 252, 149, 274), name='OCR_T28_RESCUED')
OCR_ESCORTED = DigitCounter((151, 282, 190, 303), name='OCR_T28_ESCORTED')
OCR_HERD = DigitCounter((96, 250, 142, 272), name='OCR_T26_HERD')
OCR_REPLIES = Ocr((490, 180, 1250, 558), name='OCR_T26_REPLIES')


@contextmanager
def on_foot(ui: WorldMinigames):
    # NAV_FLY=False alone still allows automatic ground mounting on longer escort legs.
    mount = ui.map_mount
    try:
        ui.map_mount = False
        ui._mg_dismount()
        yield
    finally:
        ui.map_mount = mount


def _open_reward(ui: WorldMinigames, spec: MinigameSpec, tag: str) -> bool:
    """Only credit the row at this reward slot. A nearby field chest cannot complete the challenge."""
    pos = spec.object_world_pos(spec.objects_by_tag(tag)[0])
    dest = pos
    if tag == 'chest_2':
        # All three rows say 宝箱. They can be as close as 1.76 m, and gold can be in the
        # middle. Stand on the side furthest from both lower tiers and verify separation.
        others = [spec.object_world_pos(obj)[:2] for obj in spec.objects_by_tag('chest_1', 'chest_0')]
        ring = [(pos[0] + math.cos(i * math.pi / 12), pos[1] + math.sin(i * math.pi / 12), pos[2])
                for i in range(24)]
        dest = max(ring, key=lambda p: min(math.dist(p[:2], other) for other in others))
    # PL11006 grants the chest at 1.5 m. Its solid centre stops the player before 0.8 m.
    # T26 keeps tighter separation from adjacent lower-tier chests.
    radius = 1.6 if spec.type == 28 else 0.8
    arrived = ui._mg_move_to(spec.plane, dest, threshold=radius, allow_fly=False, speed='walk', timeout=12.0)
    if not arrived and spec.type != 28:
        return False
    here = ui.minimap.position
    if not arrived:
        for _ in ui.loop(skip_first=False, timeout=3.0):
            if not ui.is_in_main() or ui.is_field_combat():
                return False
            fix = ui.minimap.update(ui.device.image, rotation=False)
            if fix.position is not None and fix.similarity >= 0.68 and fix.inlier >= 0.42:
                here = fix.position
                break
        else:
            return False
    if here is None or math.dist(here, pos[:2]) > 1.8:
        return False
    if tag == 'chest_2' and any(math.dist(here, other) <= 2.0 for other in others):
        return False
    if not ui.interact_until_gone(CHEST_INTERACTIONS, wait=4.0, settle=0.6):
        if spec.type != 28 or not ui.is_in_main() or ui.is_field_combat():
            return False
        # A route can arrive on the lid with the character facing away (0 m indicator,
        # no row). Approach from the safe zone, where the chest spawned during delivery.
        end = spec.object_world_pos(spec.objects_by_tag('trigger03')[0])
        distance = math.dist(pos[:2], end[:2])
        if distance < 1:
            return False
        side = tuple(a + (b - a) * 2.4 / distance for a, b in zip(pos, end))
        if not ui._mg_move_to(spec.plane, side, threshold=0.65, speed='walk', allow_fly=False, timeout=7.):
            return False
        ui._mg_move_to(spec.plane, pos, threshold=1.35, speed='walk', allow_fly=False, timeout=6.)
        if not ui.is_in_main():
            return False
        fix = ui.minimap.update(ui.device.image, rotation=False)
        if (fix.position is None or fix.similarity < 0.68 or fix.inlier < 0.42
                or math.dist(fix.position, pos[:2]) > 1.8):
            return False
        if not ui.interact_until_gone(CHEST_INTERACTIONS, wait=3.0, settle=0.6):
            return False
    ui.chest_count += 1
    return True


def _escort_progress(ui: WorldMinigames, wait_s=3.0, wait_rescue=False) -> tuple[int, int] | None:
    """Require two matching frames. Unknown, awaiting rescue, following and delivered are distinct."""
    previous = None
    for _ in ui.loop(skip_first=False, timeout=Timer(wait_s)):
        if not ui.is_in_main() or not ui.appear(MG_SUBMAP_CHALLENGE_CHECK):
            previous = None
            continue
        rescued, _, total = OCR_RESCUED.ocr_single_line(ui.device.image)
        escorted, _, needed = OCR_ESCORTED.ocr_single_line(ui.device.image)
        if total != 1 or needed != 1 or not 0 <= escorted <= rescued <= 1:
            previous = None
            continue
        if previous == (rescued, escorted) and (rescued or not wait_rescue):
            return previous
        previous = rescued, escorted
    return None


def _escort_ambush(spec: MinigameSpec):
    # trigger02 is the cage encounter. trigger01 is the ambush, even on routes that turn back.
    # PL 11005 puts trigger01 405 m away, outside its 100 m range. Use its actual group02 instead.
    trigger = spec.objects_by_tag('trigger01')[0]
    group = spec.objects_by_tag('group02')
    if math.hypot(trigger.dx, trigger.dz) > spec.range:
        trigger = group[0]
    return spec.object_world_pos(trigger)


def _escort_fight(ui: WorldMinigames) -> str | None:
    if ui.field_special_kibo() is not None:
        return SKIP
    fight = ui.field_fight(provoke=True, timeout=80, shiny_action='abort')
    if fight in ('shiny', 'shiny_starlink', 'avoid'):
        return SKIP
    if fight not in ('win', 'none'):
        return FAILED
    return None


def _cage_position(ui: WorldMinigames):
    """A first in-range screenshot can be mid-stride. Wait for the minimap to stop drifting."""
    previous = None
    last_camera = None
    for _ in ui.loop(skip_first=False, timeout=Timer(5.0)):
        if not ui.is_in_main() or not ui.appear(MG_SUBMAP_CHALLENGE_CHECK):
            return None
        fix = ui.minimap.update(ui.device.image, rotation=False)
        if fix.position is None or fix.similarity < 0.68 or fix.inlier < 0.42:
            previous = last_camera = None
            continue
        camera = getattr(fix, 'camera', None)
        if previous is not None and math.dist(previous, fix.position) <= 0.35:
            # Lock-on can rotate the camera during the fight. PL11006 ended at 179 degrees
            # with a 21 degree pre-fight heading, so the first walk ran away from the cage.
            if camera is not None and last_camera is not None and abs(angle_diff(camera, last_camera)) < 8:
                ui.map_camera = camera + GotoController.CONE_OFFSET
            return fix.position
        previous = fix.position
        last_camera = camera
    return None


def _approach_cage(ui: WorldMinigames, spec: MinigameSpec, points) -> bool:
    """Reacquire after combat, walk the last metres and face the cage, including after a run overshoot."""
    out, cage = points['outCagePoint'], points['cage']
    arrived = True
    for attempt in range(4):
        here = _cage_position(ui)
        if here is None:
            return False
        distance = math.dist(here, out[:2])
        if distance <= 1.25 and math.dist(here, cage[:2]) <= 3.5:
            return ui.camera_set(bearing(here, cage), threshold=12)
        if attempt == 3:
            break
        if distance > 8 or (not arrived and distance > 4):
            arrived = ui._mg_move_to(spec.plane, out, threshold=3.0, allow_fly=False, timeout=15.0)
        else:
            arrived = ui._mg_move_to(spec.plane, out, threshold=0.8, allow_fly=False, speed='walk', timeout=9.0)
        if not arrived and (attempt or not ui.is_in_main() or ui.is_field_combat()):
            return False
    return False


def _open_cage(ui: WorldMinigames, points) -> bool:
    """The T28 cage offers exactly 打开 after the guards fall. Never match a prefix or a nearby row."""
    here = ui.minimap.position
    if here is None:
        return False
    gap = math.dist(here, points['cage'][:2])
    if gap > 3.5 or math.dist(here, points['outCagePoint'][:2]) > (1.5 if gap <= 2.0 else 1.25):
        return False
    previous = None
    for _ in ui.loop(skip_first=False, timeout=Timer(5.0)):
        if not ui.is_in_main() or not ui.appear(MG_SUBMAP_CHALLENGE_CHECK) or ui.is_auto_fighting():
            return False
        rows = [r for r in ui.interact_rows(WorldInteraction_120)
                if r.ocr_text.strip() in (WorldInteraction_120.cn, WorldInteraction_120.jp)]
        if len(rows) != 1:
            previous = None
            continue
        row = rows[0]
        if previous is not None and math.dist(previous, row.center) < 8:
            logger.info('T28: opening the rescue cage')
            ui.device.click(row.button)
            return True
        previous = row.center
    return False


def _close_cage_gap(ui: WorldMinigames, spec: MinigameSpec, points) -> bool:
    """outCagePoint is the chick's exit. On five maps it sits outside interaction 120's 2 m range."""
    out, cage = points['outCagePoint'], points['cage']
    here = _cage_position(ui)
    if here is None or math.dist(here, out[:2]) > 1.25 or math.dist(here, cage[:2]) <= 2.0:
        return False
    ratio = 1.65 / max(1.65, math.dist(out[:2], cage[:2]))
    point = tuple(a + (b - a) * ratio for a, b in zip(cage, out))
    ui._mg_move_to(spec.plane, point, threshold=0.35, speed='walk', allow_fly=False, timeout=6.)
    here = _cage_position(ui)
    if here is None or math.dist(here, cage[:2]) > 2.0 or math.dist(here, out[:2]) > 1.5:
        return False
    return ui.camera_set(bearing(here, cage), threshold=15) and _escort_progress(ui) == (0, 0)


def chick_escort(ui: WorldMinigames, spec: MinigameSpec) -> str:
    """T28. Defeat the guards, return to release the chick, then escort it to the adult."""
    points = {o.tag: spec.object_world_pos(o) for o in spec.objects if o.tag}
    if not {'trigger02', 'cage', 'outCagePoint', 'trigger01', 'group02', 'trigger03', 'chest'} <= points.keys():
        return SKIP
    if ui.field_special_kibo() is not None:
        return SKIP
    if not ui._mg_move_to(spec.plane, points['trigger02'], threshold=3.6, allow_fly=False, timeout=15.0):
        return FAILED
    progress = _escort_progress(ui, wait_s=6.0)
    if progress is None and ui.minimap.position and math.dist(ui.minimap.position, points['trigger02'][:2]) > 2.0:
        if ui._mg_move_to(spec.plane, points['trigger02'], threshold=2.0, speed='walk', allow_fly=False, timeout=7.0):
            progress = _escort_progress(ui)
    if progress is None:
        logger.info(f'T28 pl={spec.id}: rescue objectives not visible at the cage')
        return FAILED
    if progress == (0, 0):
        result = _escort_fight(ui)
        if result:
            return result
        if not _approach_cage(ui, spec, points):
            return FAILED
        progress = _escort_progress(ui)
        if progress == (0, 0):
            if not _open_cage(ui, points) and not (_close_cage_gap(ui, spec, points) and _open_cage(ui, points)):
                return FAILED
            progress = _escort_progress(ui, wait_s=8.0, wait_rescue=True)
        if not progress or not progress[0]:
            logger.warning(f'T28 pl={spec.id}: rescue unconfirmed after the cage encounter')
            return FAILED

    if progress == (1, 0):
        logger.info(f'T28 pl={spec.id}: chick rescued, escorting on foot')
        if not ui._mg_move_to(spec.plane, _escort_ambush(spec), threshold=2.3, allow_fly=False, timeout=36.0):
            return FAILED
        if _escort_progress(ui) != (1, 0):
            return FAILED
        result = _escort_fight(ui)
        if result:
            return result
        if not ui._mg_move_to(spec.plane, points['trigger03'], threshold=1.8, allow_fly=False, timeout=40.0):
            return FAILED
        for _ in ui.loop(timeout=Timer(10.0)):
            progress = _escort_progress(ui, wait_s=2.0)
            if progress != (1, 0):
                break
        # The panel may disappear on completion. A still-open objective blocks credit, and
        # disappearance alone cannot earn credit without the specific golden chest.
        if progress not in (None, (1, 1)) or (progress is None and ui.appear(MG_SUBMAP_CHALLENGE_CHECK)):
            return FAILED
    return DONE if _open_reward(ui, spec, 'chest') else FAILED


def _herd_count(ui: WorldMinigames, total: int) -> int | None:
    if not ui.is_in_main() or not ui.appear(MG_SUBMAP_CHALLENGE_CHECK):
        return None
    found, _, expected = OCR_HERD.ocr_single_line(ui.device.image)
    if expected == total and 0 <= found <= total:
        return found
    return None


def _start_herd(ui: WorldMinigames, spec: MinigameSpec, total: int) -> bool:
    """Wait for the actual goals, including Guagua's delayed dialogue (story 805703)."""
    from tasks.story.story import STORY_SCENE_LINE

    response_seen = False
    previous = None
    for _ in ui.loop(skip_first=False, timeout=Timer(30.0)):
        count = _herd_count(ui, total)
        if count is not None and count == previous:
            return count == 0
        previous = count
        if count is not None or ui.is_in_main() or ui.appear(POPUP_CONFIRM):
            response_seen = False
            continue
        if ui.appear(STORY_HIDE) or ui.appear(STORY_AUTO):
            # Skipping the conversation bypasses the offer to help. Read the dynamic reply list
            # and only accept story_text 80570302 Option0, never the default or the other branch.
            rows = OCR_REPLIES.detect_and_ocr(ui.device.image)
            reply = next((r for r in rows if r.ocr_text.replace(' ', '').rstrip('。.') == '帮助呱呱'), None)
            if reply:
                if response_seen:
                    ui.click_interval(reply.button, interval=2.0)
                response_seen = True
            else:
                response_seen = False
                if ui.appear(STORY_SKIP):
                    ui.click_interval(STORY_SCENE_LINE, interval=1.8)
            continue
        response_seen = False
        if ui.handle_guide_card(interval=1.0):
            continue
        if ui._mg_try_start_intro_drawer():
            ui._mg_settle(2.0)
    logger.warning(f'T26 pl={spec.id}: no confirmed 0/{total} herd objective after dialogue')
    return False


def herd_approach(here, animal, pen, obstacles):
    """Choose a flank that keeps the player away from the animal until directly behind it."""
    x, z, y = animal
    dx, dz = x - pen[0], z - pen[1]
    length = math.hypot(dx, dz)
    if length < 1:
        return ()
    ux, uz = dx / length, dz / length
    behind = (x + 6 * ux, z + 6 * uz, y)
    sides = [(x - sign * 7 * uz, z + sign * 7 * ux, y) for sign in (-1, 1)]

    def cost(side):
        # Prefer the short, clear approach. Avoid cutting through other starting animals or barrels.
        penalty = 0.0
        for start, end in ((here, side), (side, behind)):
            vx, vz = end[0] - start[0], end[1] - start[1]
            for ox, oz in obstacles:
                rx, rz = ox - start[0], oz - start[1]
                along = (rx * vx + rz * vz) / max(vx * vx + vz * vz, 0.01)
                t = max(0.0, min(1.0, along))
                penalty += max(0.0, 3.5 - math.hypot(rx - t * vx, rz - t * vz))
        return math.dist(here[:2], side[:2]) + 4 * penalty

    return min(sides, key=cost), behind, pen


def dulu_herding(ui: WorldMinigames, spec: MinigameSpec) -> str:
    """T26. The 1/2/3 scores are time tiers. All qibo must reach the trigger for each tier."""
    animals = [spec.object_world_pos(o) for o in spec.objects_by_tag('qibo') if o.spawner == 112]
    points = {o.tag: spec.object_world_pos(o) for o in spec.objects if o.tag}
    params = spec.parsed_params()
    if not all(params.get(k, '').isdigit() for k in ('gameDuration', 'tier3')):
        return SKIP
    if not animals or not {'npc', 'trigger', 'chest_2', 'chest_1', 'chest_0'} <= points.keys():
        return SKIP
    if not ui._mg_move_to(spec.plane, points['npc'], threshold=2.6, allow_fly=False, timeout=15.0):
        return FAILED
    trigger = ui._mg_trigger_prompt(spec, keywords=('嘟噜回巢', '挑战开始', '对话'), wait_s=3.5)
    if not trigger or trigger == 'overlay':
        return FAILED
    total = len(animals)
    if not _start_herd(ui, spec, total):
        return FAILED
    pen = points['trigger']
    obstacles = [spec.object_world_pos(o)[:2] for o in spec.objects_by_spawner(6040750, 6021850, 112)]
    budget = Timer(float(params['gameDuration'])).start()
    for i, animal in enumerate(sorted(animals, key=lambda a: math.dist(a[:2], pen[:2]))):
        route = herd_approach(ui.minimap.position or pen, animal, pen, obstacles)
        if not route:
            return FAILED
        for pos in route[:-1]:
            if budget.reached() or not ui.is_in_main() or not ui.appear(MG_SUBMAP_CHALLENGE_CHECK):
                return FAILED
            if not ui._mg_move_to(spec.plane, pos, threshold=1.3, allow_fly=False, timeout=14.0):
                return FAILED
        if budget.reached() or not drive_dulu(ui, animal, pen):
            return FAILED
        # Never continue a stale plan when the last animal did not make it into the pen.
        progress = None
        for _ in ui.loop(skip_first=False, timeout=Timer(4.0)):
            count = _herd_count(ui, total)
            if count == i + 1 and count == progress:
                break
            progress = count
        else:
            if i + 1 < total or ui.appear(MG_SUBMAP_CHALLENGE_CHECK):
                logger.warning(f'T26 pl={spec.id}: missing progress after animal {i + 1}/{total}')
                return FAILED
    within_tier = budget.current_time() <= float(params['tier3'])
    if not ui.is_in_main() and not ui._mg_safe_exit():
        return FAILED
    # Lower-tier rewards never stand in for the gold chest.
    gold = _open_reward(ui, spec, 'chest_2')
    for tag in ('chest_1', 'chest_0'):
        _open_reward(ui, spec, tag)
    return DONE if gold and within_tier else FAILED
