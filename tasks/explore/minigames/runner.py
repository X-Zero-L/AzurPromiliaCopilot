"""
Modular open-world Exploration Challenge (`探索挑战`) & 3-star Minigame solver engine.

Built cleanly on top of `WorldCollectibles` (3D aerial routing, `FieldCombat` with 40 m shiny
zero-attack guard, `ChestOpen`, and screenshot-driven state machines with zero `time.sleep`).
"""
import math
import re
import time
from types import SimpleNamespace
from typing import Callable, Iterable, Optional

from alasio.base.exception import GameStuckError, GameTooManyClickError
from alasio.base.timer import Timer
from alasio.logger import logger

from assets.base.page.asset import MENU_BACK, MENU_CLOSE
from assets.base.popup.asset import POPUP_CONFIRM
from assets.explore.asset import (
    MG_CHALLENGE_CHECK,
    MG_EXIT,
    MG_PHOTO_FOUND,
    MG_RESTART,
    MG_SUBMAP_CHALLENGE_CHECK,
    MG_SUBMAP_RESTART,
)
from module.base.button import ClickButton
from module.ocr.ocr import Ocr
from tasks.base.popup import (
    MINIGAME_START_BUTTON,
    OCR_MINIGAME_REWARD,
    OCR_MINIGAME_START,
    is_minigame_reward_header,
    is_minigame_start_label,
)
from tasks.chest.chest import CHEST_INTERACTIONS
from tasks.explore.collectibles import (
    OCR_SCENIC_VIEW,
    SCENIC_INTERACTIONS,
    SCENIC_SHUTTER,
    WorldCollectibles,
    is_scenic_camera_shutter,
)
from tasks.explore.minigames.data import (
    MinigameSpec,
    best_bowling_angles,
    minigame_spec,
    minigame_targets,
    solve_t08_tile_walk,
    solve_t09_pillar_toggles,
    solve_t13_monument_square,
)
from tasks.explore.minigames.solvers_extra import ExtraMinigameSolversMixin
from tasks.explore.minigames.stats import MinigameStats
from tasks.map.control.waypoint import Waypoint
from tasks.map.keywords import MapPlane
from tasks.map.route.planner import RoutePlan, plan_route
from tasks.map.route.record import RouteRecord
from tasks.map.world.world import DONE, FAILED, SKIP

# Live-calibrated 1280x720 right-side world interact row (excludes right-edge Lv badges & skill cluster at x>=1000)
OCR_MG_INTERACT = Ocr((730, 190, 995, 545), name='OCR_MG_INTERACT')
OCR_MG_TOP_LEFT_GOAL = Ocr((18, 116, 280, 182), name='OCR_MG_TOP_LEFT_GOAL')
OCR_MG_SCORE = Ocr((1140, 82, 1265, 136), name='OCR_MG_SCORE')
# Compact confirm/join dialog window (replaces abused full-screen OCR_MG_FULL)
OCR_MG_DIALOG = Ocr((290, 220, 990, 520), name='OCR_MG_DIALOG')

# Live-calibrated common minigame HUD buttons (verified on 1280x720 T19)
MG_EXIT_BUTTON = ClickButton((20, 22, 64, 66), name='MG_EXIT_BUTTON')
MG_RESTART_BUTTON = ClickButton((20, 186, 126, 218), name='MG_RESTART_BUTTON')
MG_LAUNCH_BUTTON = ClickButton((1128, 582, 1184, 638), name='MG_LAUNCH_BUTTON')
MG_CONFIRM_BLANK = ClickButton((580, 610, 700, 660), name='MG_CONFIRM_BLANK')
SCENIC_VIEW_NEXT = ClickButton((734, 620, 774, 656), name='SCENIC_VIEW_NEXT')
_PROGRESS_PAIR_RE = re.compile(r'(\d+)\s*[/／]\s*(\d+)')
_VIEW_IDX_RE = re.compile(r'视角0?([1-9])')


def t21_valid_camera_indices(spec: MinigameSpec) -> list[int]:
    """
    Return 1-based `playableObjectIndex` camera slots (`tag == '1'`) for Type 21 (`pagePhotographPlayable`),
    prioritizing valid `18064` virtual cameras sorted by 3D distance to the hidden `tag == '2'` target.
    """
    cams = [o for o in spec.objects if o.tag == '1' or o.spawner in (18060, 18064)]
    if not cams:
        return [1]
    targets = [o for o in spec.objects if o.tag == '2']
    t_obj = targets[0] if targets else None
    valid_pairs: list[tuple[float, int]] = []
    for idx1, cam in enumerate(cams, start=1):
        if cam.spawner == 18064:
            dist = (
                math.sqrt((cam.dx - t_obj.dx) ** 2 + (cam.dz - t_obj.dz) ** 2 + (cam.dy - t_obj.dy) ** 2)
                if t_obj is not None
                else float(idx1)
            )
            valid_pairs.append((dist, idx1))
    if valid_pairs:
        valid_pairs.sort(key=lambda item: (item[0], item[1]))
        return [idx1 for _d, idx1 in valid_pairs]
    return list(range(1, len(cams) + 1))


def parse_progress_pair(text: str) -> Optional[tuple[int, int]]:
    """Extract `(current, total)` from top-left minigame HUD text such as `'击倒木桶 6/10'`."""
    m = _PROGRESS_PAIR_RE.search(str(text or ''))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))

FORBIDDEN_DIALOG_WORDS = (
    '秘虹晶', '购买', '抽取', '放生', '解散', '删除', '移出编队', '星结卡', '体力',
    # A stuck overlay-close retry must never confirm its way into logging the account out: these dialogs
    # reuse the same generic '确认'/'退出' button text as a harmless "exit this challenge" prompt, so they
    # can only be told apart by their title/body (2026-12-10: a stuck T11 cleanup confirmed exactly this
    # dialog and the game logged out to the login screen).
    '退出游戏', '退出登录', '返回登录', '登录界面', '退出账号', '切换账号', '注销',
)
SAFE_TRIGGER_WORDS = (
    '奇波变身', '触摸花瓣', '触摸', '演奏', '歌唱', '挑战', '指路草', '风铃草',
    '神圣宝箱', '寻觅潜影', '景观点', '拍照点', '拍摄', '点燃', '熄灭', '火坛', '点火', '点亮',
    '神秘的蛋', '神秘', '牢笼', '机关', '解救', '打破',
    '阅读', '调查', '查看', '互动', '开启', '打开', '对话', '触碰', '开始', '游玩',
)
EXIT_CONFIRM_WORDS = ('退出', '放弃', '确认', '确定')
_CHALLENGE_EXIT_RE = re.compile(r'(?:放弃|退出|结束)(?:本次|当前|此次)?(?:挑战|小游戏|玩法)')


def _mg_arrived(result) -> bool:
    """goto returns the completed legs followed by the reason it stopped, including on failure."""
    return result is True or (isinstance(result, list) and result[-1:] == ['arrive'])


def has_out_of_range_interact_row(image) -> bool:
    """True when `OCR_MG_INTERACT` shows an out-of-range `'???'` prompt row."""
    if image is None or not isinstance(getattr(image, 'ndim', None), int):
        return False
    for res in OCR_MG_INTERACT.detect_and_ocr(image):
        txt = str(res.ocr_text or '').replace(' ', '').strip()
        if '??' in txt or '？？' in txt:
            return True
    return False


def find_safe_interact_row(image, keywords: Iterable[str] = SAFE_TRIGGER_WORDS) -> Optional[tuple[str, ClickButton]]:
    """
    OCR the right-side world interact prompt column `(730, 210, 995, 510)` and return
    `(text, ClickButton)` for the first safe row matching `keywords`.
    """
    kws = tuple(keywords)
    for res in OCR_MG_INTERACT.detect_and_ocr(image):
        txt = str(res.ocr_text or '').replace(' ', '').strip()
        if not txt or len(txt) > 16:
            continue
        if any(bad in txt for bad in FORBIDDEN_DIALOG_WORDS):
            continue
        if any(kw in txt for kw in kws):
            return txt, res.button
    return None


# Ordered easy-to-hard tiers across all 27 open-world Exploration Challenge (`探索挑战`) types (330 total)
MINIGAME_EASY_TO_HARD_TIERS: tuple[tuple[int, ...], ...] = (
    # Tier 1: Data-guided 1-shot challenges (wind chest, wind chime, pointing grass, sacred chest, photo, bird)
    (1, 6, 11, 17, 21, 31, 38),
    # Tier 2: Deterministic geometry puzzles & guarded camps/cages
    (3, 4, 8, 9, 12, 13, 23, 29),
    # Tier 3: 3D courses, Kibo transformations & world action challenges
    (2, 5, 19, 24, 26, 28),
    # Tier 4: Multi-organ altars & dedicated UI 3-star minigames
    (7, 14, 16, 18, 35, 41),
)


class WorldMinigames(ExtraMinigameSolversMixin, WorldCollectibles):
    """
    Type-dispatched solver for open-world Exploration Challenges (`探索挑战`).

    Every handler returns `DONE` (verified clear / 3-star achieved), `SKIP` (intentionally skipped,
    e.g. shiny kibo nearby or unsupported type), or `FAILED` (retried later).
    """

    chest_count = 0

    def route_threshold(self, stop):
        target = getattr(stop, 'target', None)
        if getattr(target, 'kind', '') == 'minigame':
            # The NPC and the cage are solid. Approach the interaction area first, then
            # require the actual dialogue or rescue objective before doing anything there.
            if target.spawner == 26:
                return 2.6
            if target.spawner == 28:
                return 3.6
        return super().route_threshold(stop)

    def _mg_dismount(self) -> None:
        if hasattr(self, 'ensure_on_foot'):
            self.ensure_on_foot()
        elif hasattr(self, 'mount_set') and getattr(self, 'nav_riding', False):
            self.mount_set(False)

    def _mg_settle(self, seconds: float = 1.2) -> None:
        wait = Timer(seconds, count=3).start()
        for _ in self.loop(timeout=max(seconds + 3.0, 5.0)):
            if wait.reached():
                break

    def _mg_diag(self, spec: MinigameSpec, tag: str) -> None:
        """Keep the current frame of a failed challenge under the private captures (never committed)."""
        img = getattr(getattr(self, 'device', None), 'image', None)
        if img is None or not isinstance(getattr(img, 'ndim', None), int):
            return
        try:
            from datetime import datetime
            from pathlib import Path

            from alasio.base.image.imfile import image_save

            folder = Path('/root/apc-captures/mg_fail') / datetime.now().strftime('%Y%m%d')
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f'T{spec.type:02d}_pl{spec.id}_{tag}_{datetime.now():%H%M%S}.png'
            image_save(str(path), img)
        except Exception as e:
            logger.warning(f'WorldMinigames: diag capture failed: {e}')

    def _mg_is_challenge_hud(self) -> bool:
        """True when top-left active challenge HUD (`MG_EXIT` / `MG_CHALLENGE_CHECK`) replaces `MAIN_GOTO_MENU`."""
        img = getattr(getattr(self, 'device', None), 'image', None)
        if img is None or not isinstance(getattr(img, 'ndim', None), int):
            return False
        return bool(
            hasattr(self, 'appear')
            and (
                self.appear(MG_EXIT)
                or self.appear(MG_CHALLENGE_CHECK)
                or self.appear(MG_SUBMAP_CHALLENGE_CHECK)
            )
        )

    def _mg_try_start_intro_drawer(self) -> bool:
        """
        Detect the right-side translucent challenge preview drawer (`奖励条件` / `奖动条30s内收` + bottom-right `开始`)
        opened by clicking `坐骑挑战` / `奇波变身` / etc. and click `MINIGAME_START_BUTTON` to start the challenge.
        """
        img = getattr(getattr(self, 'device', None), 'image', None)
        if img is None or not isinstance(getattr(img, 'ndim', None), int) or self.is_in_main():
            return False
        reward_hdr = OCR_MINIGAME_REWARD.ocr_single_line(img).replace(' ', '')
        start_lbl = OCR_MINIGAME_START.ocr_single_line(img).replace(' ', '')
        joined = f'{reward_hdr} {start_lbl}'
        if any(bad in joined for bad in FORBIDDEN_DIALOG_WORDS):
            return False
        if is_minigame_reward_header(reward_hdr) or is_minigame_start_label(start_lbl):
            if is_minigame_start_label(start_lbl) or is_minigame_reward_header(reward_hdr):
                logger.info(
                    f'Minigame challenge drawer open (header={reward_hdr!r}, start={start_lbl!r}), '
                    f'clicking MINIGAME_START_BUTTON'
                )
                self.device.click(MINIGAME_START_BUTTON)
                return True
        return False

    def _mg_dismiss_intro(self, start_drawer: bool = True) -> None:
        """
        Dismiss any first-time NPC `SKIP` dialogue or multi-page minigame tutorial guide card,
        and click `开始` (`MINIGAME_START_BUTTON`) if the right-side challenge preview drawer opened.
        """
        prev_flag = getattr(self, '_mg_entering_challenge', False)
        self._mg_entering_challenge = True
        started_drawer = False
        try:
            for _ in range(7):
                if hasattr(self, 'handle_story_skip') and self.handle_story_skip(interval=1.0):
                    self._mg_settle(1.0)
                    continue
                if hasattr(self, 'handle_guide_card') and self.handle_guide_card(interval=0.8):
                    self._mg_settle(0.7)
                    continue
                if start_drawer and self._mg_try_start_intro_drawer():
                    started_drawer = True
                    self._mg_settle(2.4)
                    continue
                break
            if started_drawer and not self.is_in_main() and not self._mg_is_challenge_hud():
                # Settle past the 3-2-1 challenge start banner if HUD icons are fading back in
                cd_wait = Timer(2.2, count=3).start()
                for _ in self.loop(timeout=3.5):
                    if self.is_in_main() or self._mg_is_challenge_hud() or cd_wait.reached():
                        break
        finally:
            self._mg_entering_challenge = prev_flag

    def _mg_safe_exit(self) -> bool:
        """Exit an active minigame or challenge modal cleanly back to `page_main` (zero sleep, zero full-screen OCR)."""
        if self.is_in_main():
            return True
        if self.close_overlay_to_main(timeout=6.0, settle=0.6):
            return True
        for attempt in range(3):
            if hasattr(self, 'appear') and self.appear(MG_CHALLENGE_CHECK) and self.appear_then_click(MG_EXIT):
                self._mg_settle(1.2)
            elif hasattr(self.device, 'key_back'):
                self.device.key_back()
                self._mg_settle(1.2)
            elif hasattr(self.device, 'adb_shell'):
                self.device.adb_shell(['input', 'keyevent', '4'])
                self._mg_settle(1.2)
            if self.is_in_main():
                return True
            # Only inspect compact dialog text when a confirmation dialog is actually present
            has_confirm = hasattr(self, 'appear') and self.appear(POPUP_CONFIRM)
            rows = OCR_MG_DIALOG.detect_and_ocr(self.device.image) if (has_confirm or attempt > 0) else []
            joined = ''.join(''.join(str(r.ocr_text or '').split()) for r in rows)
            if (has_confirm or rows) and (
                any(bad in joined for bad in FORBIDDEN_DIALOG_WORDS) or not _CHALLENGE_EXIT_RE.search(joined)
            ):
                logger.warning('Minigame exit: unrecognised or protected dialog, refusing to confirm')
                # Dismiss it with 取消/Cancel if there is one, never with 确认/退出: leaving it open just
                # cascades into more stuck overlay-close attempts, but confirming it can log the account out.
                for r in rows:
                    if str(r.ocr_text or '').replace(' ', '') in ('取消', 'Cancel'):
                        self.device.click(r.button)
                        self._mg_settle(1.0)
                        break
                break
            clicked = False
            if has_confirm and hasattr(self, 'appear_then_click') and self.appear_then_click(POPUP_CONFIRM):
                clicked = True
            else:
                for r in rows:
                    txt = str(r.ocr_text or '').replace(' ', '')
                    if txt in EXIT_CONFIRM_WORDS:
                        self.device.click(r.button)
                        clicked = True
                        break
            if not clicked and attempt == 1:
                self.device.click(MG_EXIT_BUTTON)
            self._mg_settle(1.2)
            if self.is_in_main():
                return True
        self.ui_goto_main()
        return self.is_in_main()

    def _mg_dead_reckon_to(
        self,
        pos_3d: tuple[float, float, float],
        speed: str = 'run',
        speed_mps: float = 8.2,
    ) -> bool:
        """
        Move between 3D sub-objects when an active transformation/challenge HUD (`MG_EXIT` / `MG_CHALLENGE_CHECK`)
        temporarily replaces `MAIN_GOTO_MENU` and hides the top-left minimap (so `goto()` cannot read minimap).
        """
        cur = getattr(self, '_mg_dr_pos', None)
        if cur is None or not hasattr(self, 'joystick'):
            return False
        tx, tz, _ty = pos_3d
        dist = math.hypot(tx - cur[0], tz - cur[1])
        if dist <= 0.8:
            self._mg_dr_pos = (tx, tz)
            return True
        target_deg = math.degrees(math.atan2(tx - cur[0], tz - cur[1])) % 360.0
        cur_cam = getattr(self, '_mg_dr_cam', None)
        if cur_cam is not None and hasattr(self.joystick, 'camera_turn'):
            delta = ((target_deg - cur_cam + 180.0) % 360.0) - 180.0
            if abs(delta) >= 4.0:
                self.joystick.camera_turn(delta)
                self._mg_settle(0.25)
            self._mg_dr_cam = target_deg
            joy_deg = 0.0
        else:
            joy_deg = target_deg
        eff_mps = speed_mps if speed != 'walk' else 3.6
        hold_s = min(max(dist / max(eff_mps, 1.5), 0.25), 7.5)
        if hasattr(self.device, 'stuck_record_clear'):
            self.device.stuck_record_clear()
        with self.joystick:
            self.joystick.hold(joy_deg, hold_s, run=(speed != 'walk'))
        self.device.screenshot()
        self._mg_dr_pos = (tx, tz)
        return True

    def _mg_target_above_ground(self, plane: int, tx: float, tz: float, ty: float) -> Optional[float]:
        """
        Return target height above the lowest surrounding walkable floor (`radius=6.0m` with clamped
        triangle vertex heights so 5-6m wide stone pillars like `T17 PL=62061` detect the `145.0m`
        ground floor surrounding their base).
        """
        if not ty or not hasattr(self, 'nav_walk'):
            return None
        has_ctx = getattr(self, '_has_nav_context', None)
        if callable(has_ctx) and not has_ctx():
            return None
        try:
            walk = self.nav_walk(plane)
            mesh = getattr(walk, 'mesh', None) if walk is not None else None
            if mesh is None:
                return None
            has_vy = getattr(mesh, 'vertex_y', None) is not None and hasattr(mesh, 'triangles')
            ys = []
            for tr in mesh.candidates((tx, tz), radius=6.0):
                hy = float(mesh.height(tr, (tx, tz)))
                if has_vy:
                    vy = mesh.vertex_y[mesh.triangles[tr]]
                    hy = min(max(hy, float(vy.min())), float(vy.max()))
                ys.append(hy)
            if not ys:
                return None
            lower = [y for y in ys if y < float(ty) - 2.5]
            if lower:
                return float(ty) - min(lower)
            below = [y for y in ys if y <= float(ty) + 2.5]
            gy = max(below) if below else min(ys)
            return float(ty) - gy
        except Exception:
            return None

    def _mg_target_above_surface(self, plane: int, tx: float, tz: float, ty: float) -> Optional[float]:
        """
        Return height of `(tx, tz, ty)` above the nearest walkable surface directly underneath it (`radius=2.5m`).
        Ground-level trail flowers (`T06 PL=10112`) on a mountain road above a deep cave return `~0.0m` so
        they sprint continuously on foot instead of taking off and dismounting on every flower.
        """
        if not ty or not hasattr(self, 'nav_walk'):
            return None
        has_ctx = getattr(self, '_has_nav_context', None)
        if callable(has_ctx) and not has_ctx():
            return None
        try:
            walk = self.nav_walk(plane)
            mesh = getattr(walk, 'mesh', None) if walk is not None else None
            if mesh is None:
                return None
            ys = [float(mesh.height(tr, (tx, tz))) for tr in mesh.candidates((tx, tz), radius=2.5)]
            if not ys:
                return None
            below = [y for y in ys if y <= float(ty) + 2.5]
            gy = max(below) if below else min(ys)
            return float(ty) - gy
        except Exception:
            return None

    def _mg_climb_upper_platform_if_needed(
        self,
        spec: MinigameSpec,
        pos_3d: tuple[float, float, float],
        threshold: float = 1.25,
    ) -> bool:
        """
        When no world interact row appears on an open-air elevated platform/ledge (`above > 2.2m`, e.g.
        `T17 PL=62061` at `y=161.5m` over `145.0m` ground after a drop-land near the rim falsely set
        `nav_height = 161.5`), reset `nav_height` to the lower ground layer and fly cleanly onto `pos_3d`.
        Never flies onto under-roof cliff alcoves (`nav_has_roof_above == True`, e.g. `T21 PL=10149`).
        """
        if spec.forbid_fly or not self.collectible_flight_enabled(spec.plane) or not hasattr(self, '_goto_fly'):
            return False
        tx, tz, ty = pos_3d
        if hasattr(self, 'nav_has_roof_above') and self.nav_has_roof_above(spec.plane, (tx, tz), ty):
            return False
        above = self._mg_target_above_ground(spec.plane, tx, tz, ty)
        if above is None or above <= 2.2:
            return False
        here = getattr(getattr(self, 'minimap', None), 'position', None)
        lower_y = float(ty) - float(above)
        if hasattr(self, 'nav_height_set') and here is not None:
            self.nav_height_set(lower_y, here)
        else:
            self.nav_height = lower_y
        logger.info(
            f'Minigame T{spec.type:02d} pl={spec.id}: no row on lower layer, flying +{above:.1f}m onto upper platform'
        )
        fly_res = self._goto_fly(Waypoint((tx, tz), threshold=max(threshold, 1.25), height=ty), end=True)
        self._mg_dismount()
        return bool(fly_res == ['arrive'] or fly_res is True)

    def _mg_move_to(
        self,
        plane: int,
        pos_3d: tuple[float, float, float],
        threshold: float = 1.8,
        allow_fly: bool = True,
        speed: str = 'run',
        timeout: float = 25.0,
        end_fly: bool = True,
    ) -> bool:
        """Navigate to a sub-object `(x, z, y)` inside the active challenge area."""
        has_live_device = isinstance(getattr(getattr(getattr(self, 'device', None), 'image', None), 'ndim', None), int)
        if has_live_device and not self.is_in_main():
            self._mg_dismiss_intro(start_drawer=True)
            if not self.is_in_main():
                if self._mg_is_challenge_hud():
                    mps = float(getattr(self, '_mg_dr_speed_mps', 8.5) or 8.5)
                    return self._mg_dead_reckon_to(pos_3d, speed=speed, speed_mps=mps)
                logger.warning(
                    f'WorldMinigames: refusing goto({pos_3d[:2]}) while non-main overlay is open; aborting move'
                )
                return False
        tx, tz, ty = pos_3d
        here = getattr(getattr(self, 'minimap', None), 'position', None)
        dist = math.dist(here, (tx, tz)) if here is not None else 999.0
        if has_live_device and dist <= threshold and hasattr(self.minimap, 'update'):
            # A dismount or a delayed release can move several metres after the route's last
            # 'arrive'. Never skip an approach solely on the tracker's cached coordinates.
            self.device.screenshot()
            if not self.is_in_main():
                return False
            fix = self.minimap.update(self.device.image, rotation=False)
            if fix.position is None or fix.similarity < 0.68 or fix.inlier < 0.42:
                return False
            dist = math.dist(fix.position, (tx, tz))
        above_ground = self._mg_target_above_ground(plane, tx, tz, ty)
        here_y = getattr(self, 'nav_height', None)
        if here_y is not None and ty:
            need_climb = float(ty) > float(here_y) + 3.0
        else:
            need_climb = bool(dist > threshold and above_ground is not None and above_ground > 3.0)
        if dist <= threshold and not need_climb:
            return True
        if allow_fly and (dist > 22.0 or need_climb) and self.collectible_flight_enabled(plane) and hasattr(
            self, '_goto_fly'
        ):
            fly_res = self._goto_fly(
                Waypoint((tx, tz), threshold=threshold, height=ty, precise=True), end=end_fly
            )
            if _mg_arrived(fly_res):
                return True
            if fly_res == ['unreachable']:
                return False
        if not allow_fly and getattr(self, 'nav_flying', False):
            self._mg_dismount()
        wp = Waypoint((tx, tz), threshold=threshold, height=ty or None, speed=speed, timeout=timeout, precise=True)
        use_nudge = hasattr(self, '_nudge_goto') and speed == 'walk' and dist <= 8.0
        prev_nav_fly = getattr(self, 'NAV_FLY', True)
        if not allow_fly:
            self.NAV_FLY = False
        try:
            if use_nudge:
                return _mg_arrived(self._nudge_goto(wp))
            return _mg_arrived(self.goto_no_chest_detour(wp))
        finally:
            if not allow_fly:
                self.NAV_FLY = prev_nav_fly

    def _mg_open_chest_at(self, spec: MinigameSpec, chest_pos: tuple[float, float, float]) -> str:
        """Move directly to a challenge's reward chest `(x, z, y)` and open it cleanly."""
        from tasks.chest.indicator import chest_indicators
        from tasks.map.route.planner import RouteStop
        from tasks.map.route.target import RouteTarget

        here = getattr(getattr(self, 'minimap', None), 'position', None)
        here_y = getattr(self, 'nav_height', None)
        same_layer_close = bool(
            here is not None
            and math.dist(here, chest_pos[:2]) <= 6.0
            and (here_y is None or not chest_pos[2] or abs(float(chest_pos[2]) - float(here_y)) <= 3.0)
        )
        self._mg_move_to(
            spec.plane,
            chest_pos,
            threshold=1.0 if same_layer_close else 1.2,
            allow_fly=False if same_layer_close else (not spec.forbid_fly),
            speed='walk' if same_layer_close else 'run',
            timeout=30.0,
        )
        self._mg_dismount()
        opened = self.interact_until_gone(
            CHEST_INTERACTIONS,
            wait=self.CHEST_ROW_WAIT,
            taps=self.CHEST_TAPS,
            retap=self.CHEST_RETAP,
        )
        if opened:
            self.chest_count += 1
            if not self.is_in_main():
                self.close_overlay_to_main(timeout=10.0, settle=0.8)
            return DONE
        scan_r = 2.6 if spec.type == 17 else 18.0
        near_ch = self.harvest_nearby_chests(anchor_pos=chest_pos[:2], max_chests=2, radius=scan_r, look_around=True)
        if near_ch > 0:
            # harvest_nearby_chests increments chest_count for each interaction itself.
            return DONE
        has_live_img = isinstance(getattr(getattr(getattr(self, 'device', None), 'image', None), 'ndim', None), int)
        max_ind_d = 3 if spec.type == 17 else 15
        near_inds = (
            [i for i in chest_indicators(self) if not i.distance or i.distance <= max_ind_d or i.side == 'up']
            if has_live_img else []
        )
        if near_inds and hasattr(self, 'chest_open'):
            c_tgt = RouteTarget(
                (chest_pos[0], chest_pos[1]),
                'chest',
                0,
                50030,
                spec.plane,
                height=chest_pos[2],
                region=spec.region,
            )
            before_cnt = self.chest_count
            if self.chest_open(RouteStop(position=(chest_pos[0], chest_pos[1]), kind='chest', target=c_tgt)) == DONE:
                if self.chest_count > before_cnt:
                    return DONE
                logger.warning(
                    f'Minigame T{spec.type:02d} pl={spec.id}: chest_open returned DONE with 0 chests opened, FAILED'
                )
            return FAILED
        return FAILED

    def _mg_claim_all_rewards(self, spec: MinigameSpec, require_chest: bool = False) -> str:
        """
        Claim ALL static and dynamically spawned reward chests (1★/2★/3★ finish-line chests and
        completion-spawned golden/sacred chests) for `spec` with `chest_detour=True` so zero
        minigame rewards are ever left unopened.
        """
        if not self.is_in_main():
            self._mg_safe_exit()
        self._mg_settle(1.0)

        chest_objs = list(spec.objects_by_spawner(50040, 50030, 50033, 50020, 50010, 50000))
        here = getattr(getattr(self, 'minimap', None), 'position', None)
        if here is not None and len(chest_objs) > 1:
            chest_objs.sort(key=lambda o: math.dist(here, spec.object_world_pos(o)[:2]))

        opened_any = False
        for obj in chest_objs:
            cpos = spec.object_world_pos(obj)
            res = self._mg_open_chest_at(spec, cpos)
            if res == DONE:
                opened_any = True

        extra_r = 2.6 if spec.type == 17 else 25.0
        extra = self.harvest_nearby_chests(
            anchor_pos=spec.pos[:2] if spec.type == 17 else None,
            max_chests=1 if spec.type == 17 else 3,
            radius=extra_r,
            look_around=not opened_any,
        )
        if extra > 0:
            opened_any = True
            logger.info(f'Minigame T{spec.type:02d} pl={spec.id}: claimed {extra} HUD reward chest(s)')

        if require_chest or chest_objs:
            if opened_any:
                return DONE
            if not chest_objs:
                return self._mg_open_chest_at(spec, spec.pos)
            return FAILED
        return DONE

    def _mg_trigger_prompt(
        self,
        spec: MinigameSpec,
        keywords: Iterable[str] = SAFE_TRIGGER_WORDS,
        wait_s: float = 2.5,
    ) -> Optional[str]:
        """Wait for a safe interact row at the minigame anchor and click it once."""
        wait = Timer(wait_s, count=4).start()
        for _ in self.loop(timeout=wait_s + 4.0):
            if not self.is_in_main():
                return 'overlay'
            hit = find_safe_interact_row(self.device.image, keywords=keywords)
            if hit is not None:
                txt, btn = hit
                logger.info(f'Minigame T{spec.type:02d} pl={spec.id}: clicking trigger {txt!r}')
                self.device.click(btn)
                return txt
            if wait.reached():
                break
        return None

    # ------------------------------------------------------------------
    # Tier 0: High-volume data-guided exploration challenges (130+ total)
    # ------------------------------------------------------------------

    def solve_t12_guarded_chest(self, spec: MinigameSpec) -> str:
        """
        Type 12 (`守卫金质宝箱`, 58 instances):
        Clear guarding enemy camp (strictly respecting the 40 m shiny zero-attack guard),
        then open the exact `50030 金质宝箱` coordinate.
        """
        self._mg_dismount()
        if hasattr(self, 'field_special_kibo') and self.field_special_kibo() is not None:
            logger.warning(f'T12 pl={spec.id}: special/shiny kibo near camp, zero-attack SKIP')
            return SKIP
        fight_res = self.field_fight(provoke=True, timeout=90, shiny_action='abort')
        if fight_res in ('shiny', 'avoid'):
            logger.warning(f'T12 pl={spec.id}: fight ended with {fight_res!r}, safe SKIP')
            return SKIP
        if fight_res in ('retreat', 'timeout'):
            logger.warning(f'T12 pl={spec.id}: fight ended with {fight_res!r}, FAILED')
            return FAILED
        return self._mg_claim_all_rewards(spec, require_chest=True)

    def _mg_sprint_batch(
        self,
        plane: int,
        batch: list[tuple[tuple[float, float, float], float]],
        timeout: float = 25.0,
    ) -> bool:
        """
        Sprint through consecutive ground checkpoints as a single multi-waypoint `goto_no_chest_detour`
        pass (`end=False` on intermediate nodes inside `goto()`) so timed flower/grass trails never waste
        2-3s braking to a stop at every intermediate node. Falls back to `_mg_move_to` on minimal stubs.
        """
        if not batch:
            return True
        can_multi = 'goto_no_chest_detour' in self.__dict__ or (
            '_mg_move_to' not in self.__dict__
            and hasattr(self, 'goto_no_chest_detour')
            and hasattr(getattr(self, 'device', None), 'screenshot_interval_set')
        )
        if len(batch) >= 2 and can_multi:
            wps = [
                Waypoint((p[0], p[1]), threshold=th, height=p[2] or None, speed='run', timeout=timeout, precise=True)
                for p, th in batch
            ]
            prev_nav_fly = getattr(self, 'NAV_FLY', True)
            self.NAV_FLY = False
            try:
                return _mg_arrived(self.goto_no_chest_detour(wps))
            finally:
                self.NAV_FLY = prev_nav_fly
        for pos, th in batch:
            if not self._mg_move_to(plane, pos, threshold=th, allow_fly=False, speed='run', timeout=timeout):
                return False
        return True

    def solve_t11_pointing_grass(self, spec: MinigameSpec) -> str:
        """
        Type 11 (`指路草引路`, 32 instances):
        Touch `6021150` (`world_interaction:1004` 7.5m proximity trigger), follow intermediate `30060` ->
        `6040730` trail checkpoints in `obj.idx` order so curved paths never bypass intermediate triggers,
        and open the spawned `50030 金质宝箱`.
        """
        from tasks.combat.field import FIGHT_KIBO

        self._mg_dismount()
        grass = spec.objects_by_spawner(6021150)
        if grass:
            g_pos = spec.object_world_pos(grass[0])
            self._mg_move_to(spec.plane, g_pos, threshold=1.05, allow_fly=False, speed='walk', timeout=10.0)
        else:
            g_pos = spec.pos
        t11_kws = ('指路草', '调查', '触碰', '互动', '查看')
        trig = self._mg_trigger_prompt(spec, keywords=t11_kws, wait_s=2.0)
        if trig is None and grass and not self._mg_is_challenge_hud():
            # The prompt needs the 7.5 m trigger ring and a facing: close in and look at the grass again.
            self._mg_move_to(spec.plane, g_pos, threshold=0.5, allow_fly=False, speed='walk', timeout=6.0)
            self._t21_face_beam(spec, g_pos)
            trig = self._mg_trigger_prompt(spec, keywords=t11_kws, wait_s=3.0)
        if trig is None and grass and grass[0].tag == 'qikbo':
            if hasattr(self, 'follower_set') and (
                hasattr(self.device, 'screenshot') or 'follower_set' in self.__dict__
            ):
                self.follower_set(True)
            if hasattr(self, '_aim_at_puzzle_target'):
                self._aim_at_puzzle_target(SimpleNamespace(position=(g_pos[0], g_pos[1])))
            if hasattr(self.device, 'click'):
                self.device.click(FIGHT_KIBO)
        self._mg_settle(0.5)
        if not self.is_in_main():
            self.close_overlay_to_main(timeout=8.0, settle=0.6)
        if trig is None and not self._mg_is_challenge_hud():
            logger.warning(f'T11 pl={spec.id}: the grass never answered, not following a trail that does not exist')
            self._mg_diag(spec, 'no_trigger')
            return FAILED

        waypoints = sorted(spec.objects_by_spawner(30060, 6040730), key=lambda o: o.idx)
        batch: list[tuple[tuple[float, float, float], float]] = []
        prev_pt = g_pos
        for idx_w, node in enumerate(waypoints):
            npos = spec.object_world_pos(node)
            step_dist = math.hypot(npos[0] - prev_pt[0], npos[1] - prev_pt[1])
            dy = npos[2] - prev_pt[2]
            above = self._mg_target_above_ground(spec.plane, npos[0], npos[1], npos[2])
            need_air = bool(
                not spec.forbid_fly
                and ((above is not None and above > 3.5) or dy > 4.0 or step_dist > 55.0)
            )
            is_last = idx_w == len(waypoints) - 1
            th = 1.4 if is_last else 2.2
            if need_air:
                if batch:
                    if not self._mg_sprint_batch(spec.plane, batch, timeout=18.0):
                        return FAILED
                    batch.clear()
                if not self._mg_move_to(
                    spec.plane, npos, threshold=th, allow_fly=True, speed='run', timeout=22.0, end_fly=is_last
                ):
                    return FAILED
            else:
                batch.append((npos, th))
            prev_pt = npos
        if batch and not self._mg_sprint_batch(spec.plane, batch, timeout=20.0):
            return FAILED

        if not spec.objects_by_spawner(50030, 50040, 50010):
            return FAILED
        return self._mg_claim_all_rewards(spec, require_chest=True)

    def solve_t06_wind_chime(self, spec: MinigameSpec) -> str:
        """
        Type 6 (`风铃草`, 18 instances):
        Activate the starter (`6021220`, `world_interaction:1004` 7.5m proximity or `tag='qikbo'` Kibo throw),
        then sprint continuously through every `6021140` (`tag='flc'`) flower and `6021400` (`tag='des'`)
        destination node in exact `obj.idx` order and open the spawned `50030 金质宝箱`.
        """
        from tasks.combat.field import FIGHT_KIBO

        self._mg_dismount()
        if hasattr(self, 'follower_set') and (hasattr(self.device, 'screenshot') or 'follower_set' in self.__dict__):
            self.follower_set(True)
        starters = spec.objects_by_spawner(6021220)
        if starters:
            s_pos = spec.object_world_pos(starters[0])
            self._mg_move_to(spec.plane, s_pos, threshold=1.15, allow_fly=False, speed='walk', timeout=10.0)
        else:
            s_pos = spec.pos
        self._t21_face_beam(spec, s_pos)
        t06_kws = ('风铃草', '息灵', '调查', '触碰', '互动')
        trig = self._mg_trigger_prompt(spec, keywords=t06_kws, wait_s=4.5)
        if trig is None and starters:
            self._mg_move_to(spec.plane, s_pos, threshold=0.85, allow_fly=False, speed='walk', timeout=6.0)
            self._t21_face_beam(spec, s_pos)
            trig = self._mg_trigger_prompt(spec, keywords=t06_kws, wait_s=3.2)
        if trig is None and starters and starters[0].tag == 'qikbo':
            # Every T06 instance starts this way: throwing the follower Kibo at the sprite makes it answer,
            # which only then raises its own '调查' prompt (the proximity/camera prompt above never fires).
            if hasattr(self, '_aim_at_puzzle_target'):
                self._aim_at_puzzle_target(SimpleNamespace(position=(s_pos[0], s_pos[1])))
            if hasattr(self.device, 'click'):
                self.device.click(FIGHT_KIBO)
            self._mg_settle(1.2)
            trig = self._mg_trigger_prompt(spec, keywords=t06_kws, wait_s=3.5)

        self._mg_settle(0.4)
        if not self.is_in_main():
            self._mg_dismiss_intro(start_drawer=True)
        if trig is None and not self._mg_is_challenge_hud():
            logger.warning(f'T06 pl={spec.id}: the wind chime never answered, not sprinting a trail that never started')
            self._mg_diag(spec, 'no_trigger')
            return FAILED

        # Only `6021140` (`tag='flc'`) are `FlowerTriggerMelody` trail flowers; `6021400` (`tag='des'`) is an
        # off-trail blueprint controller node outside `objectAoiRanges` (often 40-72m away from the finish chest).
        trail = sorted(spec.objects_by_spawner(6021140), key=lambda o: o.idx)
        if not trail:
            trail = sorted(spec.objects_by_spawner(6021400), key=lambda o: o.idx)
        if not trail:
            return FAILED
        batch: list[tuple[tuple[float, float, float], float]] = []
        for idx_i, node in enumerate(trail):
            pos = spec.object_world_pos(node)
            above = self._mg_target_above_surface(spec.plane, pos[0], pos[1], pos[2])
            need_air = bool(not spec.forbid_fly and above is not None and above > 3.0)
            is_last = idx_i == len(trail) - 1
            th = 1.2 if is_last else 1.8
            if need_air:
                if batch:
                    if not self._mg_sprint_batch(spec.plane, batch, timeout=16.0):
                        return FAILED
                    batch.clear()
                if not self._mg_move_to(
                    spec.plane,
                    pos,
                    threshold=th,
                    allow_fly=True,
                    speed='run',
                    timeout=14.0,
                    end_fly=is_last,
                ):
                    return FAILED
            else:
                batch.append((pos, th))
        if batch and not self._mg_sprint_batch(spec.plane, batch, timeout=22.0):
            return FAILED
        if not self.is_in_main():
            self.close_overlay_to_main(timeout=8.0, settle=0.6)
        return self._mg_claim_all_rewards(spec, require_chest=True)

    def solve_t08_one_stroke_tiles(self, spec: MinigameSpec) -> str:
        """
        Type 8 (`巡灵踏板` / `播种`, 7 instances):
        Compute an exact path via `solve_t08_tile_walk` (respecting `entry` start tile, `double` 2-pass
        tiles `8001520`, and `transmit_*` warp pairs), walk every step without repeating single-pass tiles,
        and claim the `50030 金质宝箱`.
        """
        path_wps = solve_t08_tile_walk(spec)
        if not path_wps:
            logger.warning(f'T08 pl={spec.id}: no valid tile path found')
            return FAILED
        from tasks.explore.minigames.tiles import TileWalk

        if not TileWalk(self, spec).walk(path_wps):
            return FAILED
        self._mg_settle(1.5)
        chests = spec.objects_by_spawner(50030)
        if not chests or not self.is_in_main():
            return FAILED
        pos = spec.object_world_pos(chests[0])
        if not self._mg_move_to(spec.plane, pos, threshold=1.3, allow_fly=False, speed='walk', timeout=15):
            return FAILED
        if not self.interact_until_gone(CHEST_INTERACTIONS, wait=4.0, settle=0.6):
            return FAILED
        self.chest_count += 1
        return DONE

    def solve_t29_guarded_cage(self, spec: MinigameSpec) -> str:
        """
        Type 29 (`守卫牢笼/机关/神秘的蛋`, 17 instances):
        Clear guarding enemy waves (shiny-safe), then approach `6040908` / `6040909` closely (`<=1.1m`
        so `'???'` resolves into `'神秘的蛋'` / `'打开'`) and activate it.
        """
        self._mg_dismount()
        if hasattr(self, 'field_special_kibo') and self.field_special_kibo() is not None:
            return SKIP
        fight_res = self.field_fight(provoke=True, timeout=110, shiny_action='abort')
        if fight_res in ('shiny', 'avoid'):
            return SKIP
        if fight_res in ('retreat', 'timeout'):
            return FAILED
        cages = spec.objects_by_spawner(6040908, 6040909)
        target_pos = spec.object_world_pos(cages[0]) if cages else spec.pos
        t29_keywords = (
            '神秘的蛋', '神秘', '奇波蛋', '蛋', '牢笼', '机关',
            '打开', '开启', '解救', '打破', '触碰', '调查', '查看', '互动',
        )
        self._mg_move_to(spec.plane, target_pos, threshold=1.1, allow_fly=not spec.forbid_fly, timeout=25.0)
        self._mg_dismount()
        trig = self._mg_trigger_prompt(spec, keywords=t29_keywords, wait_s=3.0)
        if trig is None and has_out_of_range_interact_row(getattr(self.device, 'image', None)):
            logger.info(f'T29 pl={spec.id}: interact row shows out-of-range "???", nudging closer to {target_pos[:2]}')
            self._mg_move_to(spec.plane, target_pos, threshold=0.75, allow_fly=False, speed='walk', timeout=8.0)
            if trig is None and hasattr(self, 'joystick') and (
                hasattr(self.device, 'touch_send') or hasattr(self.device, 'maatouch_send')
            ):
                cam = getattr(getattr(getattr(self, 'minimap', None), 'result', None), 'camera', None)
                here = getattr(getattr(self, 'minimap', None), 'position', None)
                step_deg = (
                    math.degrees(math.atan2(target_pos[0] - here[0], target_pos[1] - here[1])) % 360.0
                    if here is not None
                    else (float(cam) if cam is not None else 0.0)
                )
                with self.joystick:
                    self.joystick.hold(step_deg, 0.45, run=False)
                self.device.screenshot()
            trig = self._mg_trigger_prompt(spec, keywords=t29_keywords, wait_s=2.5)
        if trig is None and has_out_of_range_interact_row(getattr(self.device, 'image', None)):
            logger.warning(f'T29 pl={spec.id}: target prompt stayed "???" without interaction, returning FAILED')
            return FAILED
        self._mg_settle(1.5)
        if not self.is_in_main():
            self.close_overlay_to_main(timeout=10.0, settle=0.6)
        return self._mg_claim_all_rewards(spec, require_chest=False)

    def _t17_wait_for_spawned_guardians(self, wait_s: float = 2.8) -> bool:
        """
        Poll up to `wait_s` after triggering a `6021400` seal to check whether hostile guardians
        actually spawned before invoking `field_fight`, preventing blind `WALK_SPIRAL` sprints off
        elevated pillars (`PL=62061`) or out of unlocked chambers (`PL=62056`) when no enemies exist.
        """
        if 'field_fight' in self.__dict__:
            return True
        img = getattr(getattr(self, 'device', None), 'image', None)
        if img is None or not isinstance(getattr(img, 'ndim', None), int):
            return False
        from tasks.combat.boss_catch import boss_active_layer_ratio, boss_hp_ratio
        from tasks.combat.enemy import enemy_bars
        from tasks.combat.field import FIGHT_LOCKON

        wait = Timer(wait_s, count=3).start()
        lock_tapped = False
        for _ in self.loop(timeout=wait_s + 3.0):
            if hasattr(self, 'field_special_kibo') and self.field_special_kibo() is not None:
                return True
            if not self.is_in_main():
                if wait.reached():
                    break
                continue
            cur = self.device.image
            if (
                enemy_bars(cur)
                or (hasattr(self, 'is_auto_fighting') and self.is_auto_fighting())
                or (hasattr(self, 'is_combo') and self.is_combo())
                or boss_hp_ratio(cur) is not None
                or boss_active_layer_ratio(cur) is not None
            ):
                return True
            if (
                not lock_tapped
                and hasattr(self, 'field_tap')
                and not (hasattr(self, 'field_kibo_plates') and self.field_kibo_plates())
            ):
                lock_tapped = True
                self.field_tap(FIGHT_LOCKON)
            if wait.reached():
                break
        return False

    def solve_t17_sacred_chest(self, spec: MinigameSpec) -> str:
        """
        Type 17 (`神圣宝箱`, 12 instances):
        Every `T17` pairs `50040 神圣宝箱` (`btnName='神圣宝箱'`) with `6021400` (`tag='lock'`, `'调查'`).
        If the chest is already unsealed (`神圣宝箱` / `开启宝箱`), open it directly; otherwise trigger the
        `6021400` seal (`'调查'`), fight only if guardians actually spawn (never blind `provoke=True` sprints
        off elevated pillars or out of unlocked chambers), and open `50040 神圣宝箱`.
        """
        self._mg_dismount()
        locks = spec.objects_by_spawner(6021400)
        chests = spec.objects_by_spawner(50040)
        anchor = spec.object_world_pos(locks[0]) if locks else (
            spec.object_world_pos(chests[0]) if chests else spec.pos
        )
        # `6021400` (`world_interaction:1004`, `'调查'`) requires `<= 1.15m` range and facing into `0#225`:
        # approach to `threshold=1.05` and align facing onto `anchor` so `'调查'` surfaces reliably.
        self._mg_move_to(spec.plane, anchor, threshold=1.05, allow_fly=not spec.forbid_fly, timeout=25.0)
        self._mg_dismount()
        self._t21_face_beam(spec, anchor)
        if (
            hasattr(self, 'interact_row')
            and hasattr(self.device, 'stuck_record_add')
            and self.interact_row(CHEST_INTERACTIONS) is not None
        ):
            return self._mg_claim_all_rewards(spec, require_chest=True)
        t17_kws = (
            '神圣宝箱', '开启宝箱', '宝箱', '调查', '解除', '解锁',
            '开启挑战', '挑战', '触碰', '互动', '查看',
        )
        lock_trig = self._mg_trigger_prompt(spec, keywords=t17_kws, wait_s=5.0)
        if lock_trig is None:
            self._mg_move_to(spec.plane, anchor, threshold=0.85, allow_fly=False, speed='walk', timeout=6.0)
            self._t21_face_beam(spec, anchor)
            lock_trig = self._mg_trigger_prompt(spec, keywords=t17_kws, wait_s=3.5)
        if lock_trig is None and self._mg_climb_upper_platform_if_needed(spec, anchor, threshold=1.15):
            self._t21_face_beam(spec, anchor)
            if (
                hasattr(self, 'interact_row')
                and hasattr(self.device, 'stuck_record_add')
                and self.interact_row(CHEST_INTERACTIONS) is not None
            ):
                return self._mg_claim_all_rewards(spec, require_chest=True)
            lock_trig = self._mg_trigger_prompt(spec, keywords=t17_kws, wait_s=5.0)
        if lock_trig is not None and '宝箱' in lock_trig:
            self._mg_settle(1.0)
            if not self.is_in_main():
                self.close_overlay_to_main(timeout=8.0, settle=0.6)
            return self._mg_claim_all_rewards(spec, require_chest=True)
        if lock_trig is not None:
            self._mg_settle(1.5)
            if not self.is_in_main():
                self._mg_dismiss_intro(start_drawer=True)
            if not self.is_in_main():
                self.close_overlay_to_main(timeout=6.0, settle=0.5)
        else:
            res = self._mg_claim_all_rewards(spec, require_chest=True)
            if res == DONE:
                return DONE
        if hasattr(self, 'field_special_kibo') and self.field_special_kibo() is not None:
            return SKIP
        if self._t17_wait_for_spawned_guardians(wait_s=2.8):
            fight_res = self.field_fight(provoke=False, timeout=100, shiny_action='abort')
            if fight_res in ('shiny', 'avoid'):
                return SKIP
            if fight_res in ('retreat', 'timeout'):
                return FAILED
            self._mg_settle(1.2)
            if not self.is_in_main():
                self.close_overlay_to_main(timeout=8.0, settle=0.6)
        return self._mg_claim_all_rewards(spec, require_chest=True)

    def solve_t03_enemy_camp(self, spec: MinigameSpec) -> str:
        """
        Type 3 (`苏亚净化` / `奇波群落`, 14 instances):
        Clear `99010`/`99016` hostile camp (shiny-safe), then purify core or open reward chest.
        """
        self._mg_dismount()
        if hasattr(self, 'field_special_kibo') and self.field_special_kibo() is not None:
            return SKIP
        fight_res = self.field_fight(provoke=True, timeout=100, shiny_action='abort')
        if fight_res in ('shiny', 'avoid'):
            return SKIP
        if fight_res in ('retreat', 'timeout'):
            return FAILED
        self._mg_trigger_prompt(spec, keywords=('净化', '调查', '开启', '打开', '互动'), wait_s=2.5)
        self._mg_settle(1.2)
        if not self.is_in_main():
            self.close_overlay_to_main(timeout=8.0, settle=0.6)
        return self._mg_claim_all_rewards(spec, require_chest=False)

    def solve_t04_thunder_gate(self, spec: MinigameSpec) -> str:
        """The two 6021130 gates are the endpoints. 6021131 is an interaction helper, not the exit."""
        gates = spec.objects_by_tag('GATE0', 'GATE1')
        if len(gates) != 2:
            return FAILED
        here = self.minimap.position or spec.pos[:2]
        entry, exit_pos = sorted((spec.object_world_pos(o) for o in gates), key=lambda p: math.dist(here, p[:2]))
        if not self._mg_move_to(spec.plane, entry, threshold=2.2, allow_fly=True, timeout=22.0):
            return FAILED
        self._mg_dismount()
        if spec.objects_by_spawner(99010, 99016):
            if self.field_special_kibo() is not None:
                return SKIP
            self.field_fight(provoke=True, timeout=80, shiny_action='abort')
            if not self._mg_move_to(spec.plane, entry, threshold=2.2, allow_fly=False, timeout=15.0):
                return FAILED
        self._aim_at_puzzle_target(SimpleNamespace(position=entry[:2]))
        self._try_puzzle_grid_slots(f'T04 pl={spec.id}', element='雷', single_shot=True)
        self._mg_settle(1.2)
        # playable_type[4].isShowOnMap is false. A clean minimap at the anchor proves nothing.
        # Only accept a fresh fix at the opposite gate without navigating there ourselves.
        entered = False
        hits = 0
        for _ in self.loop(skip_first=False, timeout=15.0):
            if not self.is_in_main():
                hits = 0
                continue
            fix = self.minimap.update(self.device.image, rotation=False)
            if fix.position is None:
                hits = 0
                continue
            if math.dist(fix.position, exit_pos[:2]) <= 10.0:
                hits += 1
                if hits >= 2:
                    logger.info(f'T04 pl={spec.id}: confirmed transfer to the opposite gate')
                    return self._mg_claim_all_rewards(spec, require_chest=False)
                continue
            hits = 0
            if not entered and math.dist(fix.position, entry[:2]) <= 4.0:
                entered = True
                if not self._mg_trigger_prompt(spec, keywords=('传送', '进入石门'), wait_s=1.5):
                    self._mg_move_to(spec.plane, entry, threshold=0.65, speed='walk', allow_fly=False, timeout=5.0)
        return FAILED

    def _t21_read_view_index(self) -> Optional[int]:
        img = getattr(getattr(self, 'device', None), 'image', None)
        if img is None or not isinstance(getattr(img, 'ndim', None), int):
            return None
        txt = OCR_SCENIC_VIEW.ocr_single_line(img).replace(' ', '')
        m = _VIEW_IDX_RE.fullmatch(txt)
        return int(m.group(1)) if m else None

    def _t21_select_view(self, wanted: int, total: int) -> bool:
        """Check the actual view before and after each arrow tap. A swallowed tap advances nothing."""
        for attempt in range(total + 1):
            current = None
            for _ in self.loop(timeout=Timer(2.5)):
                if self.is_in_main():
                    return False
                if not is_scenic_camera_shutter(self.device.image):
                    continue
                observed = self._t21_read_view_index()
                if observed and 1 <= observed <= total:
                    current = observed
                    break
            if current is None:
                logger.warning('T21: camera number or shutter unavailable')
                return False
            if current == wanted:
                self._mg_settle(0.35)
                return (
                    not self.is_in_main()
                    and is_scenic_camera_shutter(self.device.image)
                    and self._t21_read_view_index() == wanted
                )
            if attempt == total:
                break
            logger.info(f'T21: view {current}/{total}, need {wanted}')
            self.device.click(SCENIC_VIEW_NEXT)
            self._mg_settle(0.8)
        logger.warning(f'T21: did not reach view {wanted}')
        return False

    def _t21_is_viewfinder_open(self) -> bool:
        img = getattr(getattr(self, 'device', None), 'image', None)
        if is_scenic_camera_shutter(img):
            return True
        return self._t21_read_view_index() is not None

    def _t21_target_framed(self) -> bool:
        """Require the game's own 发现乌咪了！ banner and shutter on two frames."""
        if not is_scenic_camera_shutter(self.device.image) or not self.appear(MG_PHOTO_FOUND):
            return False
        self._mg_settle(0.35)
        return is_scenic_camera_shutter(self.device.image) and self.appear(MG_PHOTO_FOUND)

    def _t21_close_photo_preview(self) -> None:
        """Close `pagePhotoPreview` once so `pagePhotographPlayable` can fire `ProtoPlayableEnd` if `isInTarget`."""
        if self.is_in_main() or self._t21_is_viewfinder_open():
            return
        if hasattr(self.device, 'stuck_record_add'):
            if self.appear(POPUP_CONFIRM):
                return
            if hasattr(self, 'appear_then_click') and self.appear_then_click(MENU_CLOSE):
                self._mg_settle(1.0)
                if hasattr(self.device, 'click_record_remove'):
                    self.device.click_record_remove(MENU_CLOSE)
                return
            if hasattr(self, 'handle_ui_back') and self.handle_ui_back():
                self._mg_settle(1.0)
                # These preview-close taps are deliberate recovery, not a stuck loop: don't let them
                # pile up toward GameTooManyClickError (2026-12-11: a stuck preview spammed MENU_BACK).
                if hasattr(self.device, 'click_record_remove'):
                    self.device.click_record_remove(MENU_BACK)
            return
        if hasattr(self.device, 'key_back'):
            self.device.key_back()
            self._mg_settle(1.0)
        elif hasattr(self.device, 'adb_shell'):
            self.device.adb_shell(['input', 'keyevent', '4'])
            self._mg_settle(1.0)

    def _t21_face_beam(self, spec: MinigameSpec, pos: tuple[float, float, float]) -> None:
        """
        Decelerate and turn hero forward into `world_interact:72/6/36`'s `interactHeroAngle='0#225'`
        (`±112.5°`) cone so overshooting `30127` by 0.4m never leaves the beam behind the character's back.
        """
        if not (hasattr(self.device, 'stuck_record_add') and hasattr(self, 'joystick')):
            return
        self._mg_settle(0.35)
        if (
            hasattr(self, 'minimap')
            and hasattr(self.minimap, 'update')
            and getattr(self.device, 'image', None) is not None
        ):
            self.minimap.update(self.device.image)
        here = getattr(getattr(self, 'minimap', None), 'position', None)
        if here is None:
            return
        dist = math.dist(here, pos[:2])
        if dist > 0.22:
            tx, tz = pos[0], pos[1]
            hold_s = min(max(dist * 0.32, 0.15), 0.28)
        else:
            targets = [o for o in spec.objects if o.tag == '2']
            if not targets:
                return
            t_pos = spec.object_world_pos(targets[0])
            tx, tz = t_pos[0], t_pos[1]
            hold_s = 0.14
        if math.hypot(tx - here[0], tz - here[1]) < 1e-3:
            return
        deg = math.degrees(math.atan2(tx - here[0], tz - here[1])) % 360.0
        self.device.stuck_record_clear()
        with self.joystick:
            self.joystick.hold(deg, hold_s, run=False)
        self._mg_settle(0.35)

    def _mg_face_nearby(self, pos: tuple[float, float, float]) -> None:
        """Face a nearby interactable without holding the stick through a slow cloud screenshot."""
        from tasks.map.control.joystick import walk_pulse
        from tasks.map.control.waypoint import GotoController
        from tasks.map.resource.resource import angle_diff, bearing

        if not hasattr(self.device, 'stuck_record_add') or not self.is_in_main():
            return
        self._mg_settle(0.35)
        if not self.is_in_main():
            return
        fix = self.minimap.update(self.device.image)
        if fix.position is None or fix.camera is None or fix.similarity < 0.68 or fix.inlier < 0.42:
            return
        distance = math.dist(fix.position, pos[:2])
        target = bearing(fix.position, pos)
        if distance < 0.2 or distance > 1.6:
            return
        if distance < 0.9 and fix.rotation is not None and abs(angle_diff(target, fix.rotation)) < 100:
            return
        # 10147: a 150 ms joystick.hold moved 1.13 m across the beam before the next screenshot,
        # leaving the character facing 225° while the beam was at 47°. Queue the release atomically.
        heading = target - (fix.camera + GotoController.CONE_OFFSET)
        walk_pulse(self.device, heading, min(280, max(65, round((distance - 0.6) * 650))))
        self._mg_settle(0.5)
        if self.is_in_main():
            self.minimap.update(self.device.image)

    def _t21_wait_and_trigger(
        self,
        spec: MinigameSpec,
        keywords: tuple[str, ...],
        wait_s: float = 5.2,
    ) -> Optional[str]:
        """
        Trigger `T21` (`寻觅潜影`) and keep re-tapping every `1.3s` (up to 4 taps) until `page_main` transitions
        into the challenge drawer/viewfinder, preventing single-tap slide-in swallow (`PL=10148`).
        """
        if not (hasattr(self, 'interact_row') and hasattr(self.device, 'stuck_record_add')):
            return self._mg_trigger_prompt(spec, keywords=keywords, wait_s=wait_s)
        wait = Timer(wait_s, count=4).start()
        retap = Timer(1.3)
        post_tap = Timer(2.4, count=3)
        taps = 0
        last_txt: Optional[str] = None
        for _ in self.loop(timeout=wait_s + 7.0):
            if not self.is_in_main() or self._t21_is_viewfinder_open():
                return last_txt or 'overlay'
            hit = find_safe_interact_row(self.device.image, keywords=keywords)
            if hit is not None:
                post_tap.clear()
                if taps and not retap.reached():
                    continue
                if taps >= 4:
                    break
                txt, btn = hit
                taps += 1
                last_txt = txt
                logger.info(f'Minigame T21 pl={spec.id}: clicking trigger {txt!r} (tap {taps}/4)')
                self.device.click(btn)
                if hasattr(self.device, 'click_record_remove'):
                    self.device.click_record_remove(btn)
                retap.reset()
                continue
            row = self.interact_row(SCENIC_INTERACTIONS)
            if row is not None:
                post_tap.clear()
                if taps and not retap.reached():
                    continue
                if taps >= 4:
                    break
                taps += 1
                last_txt = 'scenic_row'
                logger.info(f'Minigame T21 pl={spec.id}: clicking SCENIC_INTERACTIONS row {row} (tap {taps}/4)')
                self.device.click(row)
                if hasattr(self.device, 'click_record_remove'):
                    self.device.click_record_remove(row)
                retap.reset()
                continue
            if taps:
                post_tap.start()
                if post_tap.reached():
                    return last_txt
                continue
            if wait.reached():
                break
        return None

    def solve_t21_scenic_challenge(self, spec: MinigameSpec) -> str:
        """
        Type 21 (`寻影拍照`, 10 instances, `pagePhotographPlayable`):
        Approach `30127` trigger beam (`1.0m` range, `interactHeroAngle='0#225'`), align facing onto the beam,
        wait up to 5.2s for post-landing prompt, cycle `SCENIC_VIEW_NEXT` onto the valid `18064` virtual camera
        (`cameraValid == true`), sweep around `oriForward` until snapping `SCENIC_SHUTTER` + closing
        `pagePhotoPreview` dispatches `ProtoPlayableEnd` and auto-closes `pagePhotographPlayable` to `page_main`.
        """
        beams = spec.objects_by_spawner(30127)
        pos = spec.object_world_pos(beams[0]) if beams else spec.pos
        here0 = getattr(getattr(self, 'minimap', None), 'position', None)
        if here0 is not None and math.dist(here0, pos[:2]) <= 6.0:
            self._mg_dismount()
        self._mg_move_to(spec.plane, pos, threshold=0.60, allow_fly=not spec.forbid_fly, speed='walk', timeout=22.0)
        self._mg_dismount()
        self._mg_face_nearby(pos)
        t21_kws = (
            '开启挑战', '开始挑战', '挑战开始', '景观点', '拍照点',
            '拍照', '拍摄', '寻觅', '潜影', '挑战', '调查', '查看',
        )
        trig = self._t21_wait_and_trigger(spec, keywords=t21_kws, wait_s=5.2)
        if trig is None:
            self._mg_move_to(spec.plane, pos, threshold=0.50, allow_fly=False, speed='walk', timeout=7.0)
            self._mg_face_nearby(pos)
            trig = self._t21_wait_and_trigger(spec, keywords=t21_kws, wait_s=3.8)
        if trig is None and self._mg_climb_upper_platform_if_needed(spec, pos, threshold=1.0):
            self._mg_face_nearby(pos)
            trig = self._t21_wait_and_trigger(spec, keywords=t21_kws, wait_s=5.0)
        if trig is None:
            return FAILED
        self._mg_dismiss_intro(start_drawer=True)
        opened = False
        for _ in self.loop(timeout=9.0):
            if self._t21_is_viewfinder_open():
                opened = True
                break
            self._mg_dismiss_intro(start_drawer=True)
        if not opened:
            self._mg_safe_exit()
            return FAILED

        cams = [o for o in spec.objects if o.tag == '1' or o.spawner in (18060, 18064)]
        total_cams = max(len(cams), 1)
        valid_indices = t21_valid_camera_indices(spec)
        # A horizontal or vertical sweep alone misses subjects below the left/right brackets.
        # On 10147 the first camera switch puts the boat at (473,500). The old -95 and +55
        # axis probes moved it horizontally to x=619 and vertically to y=358 respectively.
        pan_steps = (
            (0, 0), (-100, 55), (100, 0), (100, 0), (0, -55), (-200, 0),
            (0, -55), (100, 0), (100, 0),
        )

        # Hard wall-clock bound: if the composition never locks, bail cleanly instead of spinning the
        # pan/shutter/close cycle until the scheduler kills the task (2026-12-11 T21 click-spam incident).
        t21_budget = Timer(150.0).start()
        for want_idx in valid_indices:
            if t21_budget.reached():
                break
            if not self._t21_select_view(want_idx, total_cams):
                break

            for dx, dy in pan_steps:
                if t21_budget.reached():
                    break
                if dx or dy:
                    if not hasattr(self.device, 'drag'):
                        continue
                    self.device.drag((640, 360), (640 + dx, 360 + dy), name='T21_CAMERA_PAN')
                    if hasattr(self.device, 'click_record_remove'):
                        self.device.click_record_remove('T21_CAMERA_PAN')
                    self._mg_settle(0.5)
                if not self._t21_is_viewfinder_open():
                    return FAILED
                if self._t21_target_framed():
                    self.device.click(SCENIC_SHUTTER)
                    if hasattr(self.device, 'click_record_remove'):
                        self.device.click_record_remove(SCENIC_SHUTTER)
                    self._mg_settle(1.4)
                    if self.is_in_main():
                        return DONE
                    self._t21_close_photo_preview()
                    if self.is_in_main():
                        return DONE
                    if not self._t21_is_viewfinder_open():
                        return FAILED

        self._mg_safe_exit()
        return FAILED

    def solve_t23_defense_wave(self, spec: MinigameSpec) -> str:
        """Type 23 (`坚守之志` / `守护稻草人`, 10 instances): activate `6040891` and clear enemy waves."""
        self._mg_dismount()
        if hasattr(self, 'field_special_kibo') and self.field_special_kibo() is not None:
            return SKIP
        pillars = spec.objects_by_spawner(6040891)
        if pillars:
            self._mg_move_to(spec.plane, spec.object_world_pos(pillars[0]), threshold=2.0, allow_fly=False)
        self._mg_trigger_prompt(spec, keywords=('修复', '挑战', '开启', '开始', '调查', '互动'), wait_s=3.0)
        self._mg_settle(1.0)
        if not self.is_in_main():
            self.close_overlay_to_main(timeout=6.0, settle=0.5)
        fight_res = self.field_fight(provoke=True, timeout=130, shiny_action='abort')
        if fight_res in ('shiny', 'avoid'):
            return SKIP
        if fight_res in ('retreat', 'timeout'):
            return FAILED
        self._mg_settle(1.5)
        if not self.is_in_main():
            self.close_overlay_to_main(timeout=8.0, settle=0.6)
        return self._mg_claim_all_rewards(spec, require_chest=False)

    def _t31_is_active(self) -> bool:
        """The white heading fades over the START banner. The cyan restart link stays visible."""
        return (self.appear(MG_SUBMAP_RESTART, similarity=0.78)
                or self.appear(MG_SUBMAP_CHALLENGE_CHECK, similarity=0.75))

    def _t31_wait_shuffle_end(self, spec: MinigameSpec, shuffle_s: float = 16.8) -> bool:
        """Follow the jumping crate and the moving pairs until the camera returns to the player."""
        from tasks.explore.minigames.wumi_shuffle import WumiShuffle

        tracker = WumiShuffle()
        self._t31_slot = None
        seen_active = False
        last_fix = time.monotonic()
        shuffle = Timer(shuffle_s).start()
        for _ in self.loop(timeout=shuffle_s + 4):
            active = self._t31_is_active()
            if active:
                seen_active = True
                now = time.monotonic()
                image = getattr(getattr(self, 'device', None), 'image', None)
                tracker.observe(image, now)
                # The character stands still during the cutaway. Keep a local fix, otherwise
                # the 16 s gap forces a full-plane search right before the short precision walk.
                if image is not None and now - last_fix >= 3.0:
                    self.minimap.update(image, rotation=False)
                    last_fix = now
            elif seen_active:
                logger.warning(f'T31 pl={spec.id}: lost challenge HUD before shuffle ended')
                return False
            if shuffle.reached():
                self._t31_slot = tracker.slot()
                logger.info(f'T31 pl={spec.id}: zero-based jump={tracker.jump}, '
                            f'swaps={tracker.swaps}, selected={self._t31_slot}')
                return active
        return False

    def _t31_try_crate(self, spec: MinigameSpec, pos: tuple[float, float, float]) -> bool:
        """Select only 藏在这里? at the expected crate. A dialog or lost HUD is inconclusive."""
        from assets.base.popup.asset import GET_REWARD
        from tasks.explore.minigames.wumi_shuffle import OCR_WUMI_COUNT, crate_approach, ordered_crates

        crates = ordered_crates(spec)
        point = crate_approach(spec, crates, crates.index(pos))
        for threshold in (0.65, 0.42):
            if not self._mg_move_to(spec.plane, point, threshold=threshold, allow_fly=False,
                                    speed='walk', timeout=12.0):
                continue
            if not self._t31_is_active() or not self.is_in_main():
                return False
            here = self.minimap.position
            if here is None or min(crates, key=lambda p: math.dist(here, p[:2])) != pos:
                continue
            # PL20242: on the right slot but facing down the row, no prompt at 1.0 m.
            # Turn towards the selected box, then reacquire position before using the prompt.
            self._mg_face_nearby(pos)
            here = self.minimap.position
            if (here is None or math.dist(here, pos[:2]) > 1.25 or not self._t31_is_active()
                    or min(crates, key=lambda p: math.dist(here, p[:2])) != pos):
                continue
            row = self._mg_trigger_prompt(spec, keywords=('藏在这里',), wait_s=2.8)
            if row and row != 'overlay':
                break
        else:
            return False

        for _ in self.loop(skip_first=False, timeout=7):
            if self.appear(GET_REWARD):
                return True
            if self._t31_is_active():
                count = parse_progress_pair(OCR_WUMI_COUNT.ocr_single_line(self.device.image))
                if count == (1, 1):
                    return True
        return False

    def solve_t31_hidden_wumi_photo(self, spec: MinigameSpec) -> str:
        """Track the Wumi through a single shuffle. The restart link opens a quit confirmation."""
        from tasks.explore.minigames.wumi_shuffle import ordered_crates

        self._mg_dismount()
        crates = ordered_crates(spec)
        if not crates:
            return FAILED
        # The floating 乌咪 name can precede the actual row in OCR (pl=20243).
        trig = self._mg_trigger_prompt(spec, keywords=('深藏器中',), wait_s=3.0)
        if not trig or trig == 'overlay':
            return FAILED
        if not self.is_in_main() and not self._t31_is_active():
            self._mg_dismiss_intro(start_drawer=True)
        self.device.screenshot_interval_set(0.1)
        try:
            if not self._t31_wait_shuffle_end(spec) or self._t31_slot is None:
                logger.warning(f'T31 pl={spec.id}: missing or incomplete shuffle')
                return FAILED
        finally:
            self.device.screenshot_interval_set()
        if not self._t31_try_crate(spec, crates[self._t31_slot]):
            return FAILED
        self._mg_settle(1.0)
        if not self.is_in_main():
            self.close_overlay_to_main(timeout=6.0, settle=0.5)
        return DONE

    def solve_t09_spirit_steps(self, spec: MinigameSpec) -> str:
        """祭火之坛. Each 调查 toggles several fires, so a missed or repeated tap invalidates the plan."""
        toggles = solve_t09_pillar_toggles(spec)
        chests = spec.objects_by_spawner(50030)
        fires = [spec.object_world_pos(o) for o in spec.objects_by_spawner(6021521, 6021522)]
        if not toggles or len(chests) != 1 or len(fires) < 2:
            return SKIP
        chest = spec.object_world_pos(chests[0])

        def active():
            return (self.appear(MG_SUBMAP_CHALLENGE_CHECK, similarity=0.78)
                    or self.appear(MG_SUBMAP_RESTART, similarity=0.78))

        def location():
            fix = self.minimap.update(self.device.image, rotation=False)
            return fix.position if fix.similarity >= 0.68 and fix.inlier >= 0.42 else None

        def investigate(pos, started):
            # PL20236 and PL20379 opened at 2.1 / 1.6 m despite a timeout at the solid centre.
            # PL20237 stopped at an intervening fire: the same 调查 row would toggle the wrong one.
            previous = None
            for _ in self.loop(skip_first=False, timeout=4.2):
                if not self.is_in_main():
                    return False
                if started and not active():
                    previous = None
                    continue
                here = location()
                dist = math.dist(here, pos[:2]) if here is not None else math.inf
                if dist > 2.2 or any(math.dist(here, p[:2]) < dist + 0.25 for p in fires if p != pos):
                    previous = None
                    continue
                rows = [r for r in OCR_MG_INTERACT.detect_and_ocr(self.device.image)
                        if (r.ocr_text or '').replace(' ', '') in ('调查', '調べる')]
                if len(rows) == 1 and previous is not None and math.dist(previous, here) <= 0.45:
                    logger.info(f'T09 pl={spec.id}: investigating {pos[:2]} from {here}')
                    self.device.click(rows[0].button)
                    return True
                previous = here if len(rows) == 1 else None
            return False

        self._mg_dismount()
        for i, node in enumerate(toggles):
            pos = spec.object_world_pos(node)
            self._mg_move_to(spec.plane, pos, threshold=1.3, allow_fly=False, speed='walk', timeout=24.)
            if not investigate(pos, i > 0):
                # Landing on the first bowl can leave the character facing away. Approach from a
                # different side, also walking around any intervening bowl in a row of fires.
                here = location() if self.is_in_main() else None
                if here is None or math.dist(here, pos[:2]) > 7.5:
                    return FAILED
                angle = math.atan2(pos[1] - here[1], pos[0] - here[0])
                sides = [((here[0] + pos[0]) / 2 - d * math.sin(angle),
                          (here[1] + pos[1]) / 2 + d * math.cos(angle), pos[2]) for d in (-2.2, 2.2)]
                flank = max(sides, key=lambda p: min(math.dist(p[:2], f[:2]) for f in fires if f != pos))
                self._mg_move_to(spec.plane, flank, threshold=0.7, allow_fly=False, speed='walk', timeout=7.)
                self._mg_move_to(spec.plane, pos, threshold=1.1, allow_fly=False, speed='walk', timeout=8.)
                if not investigate(pos, i > 0):
                    logger.warning(f'T09 pl={spec.id}: no confirmed 调查 at fire {node.idx}')
                    return FAILED
            self._mg_settle(0.9)
            if not self.is_in_main():
                self._mg_dismiss_intro(start_drawer=False)
            # Expect the objective after starting, then its disappearance after the last toggle.
            expected = i + 1 < len(toggles)
            matches = 0
            for _ in self.loop(skip_first=False, timeout=5.):
                matches = matches + 1 if self.is_in_main() and active() == expected else 0
                if matches >= 2:
                    break
            else:
                logger.warning(f'T09 pl={spec.id}: unexpected challenge HUD after fire {node.idx}')
                return FAILED

        # A nearby field chest may already have a row before the final fire (PL20379). Only
        # collect at the reward coordinates, with no aerial detour or general chest sweep.
        self._mg_move_to(spec.plane, chest, threshold=1.3, allow_fly=False, speed='walk', timeout=24.)
        for _ in self.loop(skip_first=False, timeout=4.):
            if not self.is_in_main() or active():
                return FAILED
            here = location()
            if here is None or math.dist(here, chest[:2]) > 1.7:
                continue
            if self.interact_until_gone(CHEST_INTERACTIONS, wait=4., settle=0.6):
                self.chest_count += 1
                return DONE
            break
        return FAILED

    def solve_t01_wind_chest(self, spec: MinigameSpec) -> str:
        """
        Type 1 (`顺序星石神圣宝箱` / `风元素机关宝箱`, 1 instance `pl=62099`):
        Activate `btn_tar` (`40010`) and touch each investigation stone in `str_stone_sequence`
        (`stone1 -> stone2 -> stone3 -> stone4`, `40101`), or cast Anemo (`风`) on `6021050` if present,
        then claim the `50040 神圣宝箱`.
        """
        self._mg_dismount()
        seq_tags = [t.strip() for t in spec.parsed_params().get('str_stone_sequence', '').split(',') if t.strip()]
        if seq_tags:
            starters = spec.objects_by_tag('btn_tar') or spec.objects_by_spawner(40010)
            if starters:
                s_pos = spec.object_world_pos(starters[0])
                self._mg_move_to(spec.plane, s_pos, threshold=1.0, allow_fly=not spec.forbid_fly, timeout=20.0)
                self._mg_dismount()
                self._mg_trigger_prompt(
                    spec,
                    keywords=('开启', '启动', '挑战', '调查', '触碰', '激活', '互动', '开始'),
                    wait_s=4.2,
                )
                self._mg_settle(1.0)
                if not self.is_in_main():
                    self._mg_dismiss_intro(start_drawer=True)
            for tag in seq_tags:
                nodes = spec.objects_by_tag(tag)
                if not nodes:
                    continue
                npos = spec.object_world_pos(nodes[0])
                self._mg_move_to(spec.plane, npos, threshold=1.0, allow_fly=not spec.forbid_fly, timeout=28.0)
                self._mg_dismount()
                self._mg_trigger_prompt(
                    spec,
                    keywords=('调查', '触碰', '点亮', '激活', '开启', '启动', '互动', '查看'),
                    wait_s=4.0,
                )
                self._mg_settle(0.8)
            self._mg_settle(1.2)
            return self._mg_claim_all_rewards(spec, require_chest=True)

        altars = spec.objects_by_spawner(6021050)
        if altars:
            self._mg_move_to(spec.plane, spec.object_world_pos(altars[0]), threshold=2.0, allow_fly=False, timeout=12.0)
        self._try_puzzle_grid_slots(f'T01 pl={spec.id}', element='风', single_shot=False)
        self._mg_settle(1.5)
        return self._mg_claim_all_rewards(spec, require_chest=True)

    def solve_t13_monument_square(self, spec: MinigameSpec) -> str:
        """
        Type 13 (`遗碑方阵`, 9 instances, `guide_pic 7301/7302`):
        Reconstruct the exact 3D chessboard, compute the shortest BFS sequence of `za` pillar toggles
        and directional floating-tablet pushes, execute every step on foot, and open the `50030 金质宝箱`.
        """
        plan = solve_t13_monument_square(spec)
        if not plan:
            logger.info(f'T13 pl={spec.id}: empty or unsupported chessboard, SKIP')
            return SKIP
        from tasks.explore.minigames.monument import MonumentSquare

        return MonumentSquare(self, spec).run(plan)

    def solve_t38_guiding_bird(self, spec: MinigameSpec) -> str:
        """
        Type 38 (`洄洇鸟`, 9 instances, `guide_pic 16501/16502`):
        Approach `navigator` (`800022`), then physically walk right through the center of `target`
        (`800021` `元素漩涡`, collected on body contact per `guide_pic 16502: 触碰元素漩涡`).
        """
        navs = spec.objects_by_tag('navigator') or spec.objects_by_spawner(800022)
        targs = spec.objects_by_tag('target') or spec.objects_by_spawner(800021)
        dest = spec.object_world_pos(targs[0]) if targs else spec.pos
        if navs:
            n_pos = spec.object_world_pos(navs[0])
            self._mg_move_to(
                spec.plane, n_pos, threshold=1.0, allow_fly=not spec.forbid_fly, timeout=18.0
            )
            self._mg_dismount()
            self._mg_trigger_prompt(spec, keywords=('触碰', '跟随', '洄洇鸟', '调查', '互动'), wait_s=1.0)
            self._mg_settle(0.8)
        else:
            self._mg_dismount()
        here = getattr(getattr(self, 'minimap', None), 'position', None)
        self._mg_move_to(spec.plane, dest, threshold=0.55, allow_fly=False, speed='walk', timeout=16.0)
        # Walk 1.1m past the vortex center along our approach line so body collision always registers.
        if here is not None:
            dx = float(dest[0]) - float(here[0])
            dz = float(dest[1]) - float(here[1])
            norm = math.hypot(dx, dz)
            ux, uz = (dx / norm, dz / norm) if norm > 0.2 else (1.0, 0.0)
        else:
            ux, uz = (1.0, 0.0)
        through_pos = (float(dest[0]) + 1.1 * ux, float(dest[1]) + 1.1 * uz, float(dest[2]))
        self._mg_move_to(spec.plane, through_pos, threshold=0.65, allow_fly=False, speed='walk', timeout=8.0)
        self._mg_trigger_prompt(spec, keywords=('触碰', '元素漩涡', '漩涡', '调查', '开启', '互动'), wait_s=1.0)
        self._mg_settle(1.6)
        return self._mg_claim_all_rewards(spec, require_chest=False)

    def solve_t28_chick_escort(self, spec: MinigameSpec) -> str:
        """T28 苗鸡护送. Rescue at the cage before walking to the ambush and safe zone."""
        from tasks.explore.minigames.escort import chick_escort, on_foot

        with on_foot(self):
            return chick_escort(self, spec)

    # ------------------------------------------------------------------
    # Tier 1: Deterministic 3-Star Minigame Solvers (auto-retry until 3★)
    # ------------------------------------------------------------------

    def solve_t19_armadillo_bowling(self, spec: MinigameSpec) -> str:
        """
        Type 19 (`滚地飞犰`击倒木桶, 6 instances, 3★ target = `spec.target_3star_score` = 4..6):
        Computes exact top-3 angular barrel lanes from launch anchor `spec.pos` -> `6040750` barrels,
        transforms via `'奇波变身'`, aims camera along each lane bearing, holds `MG_LAUNCH_BUTTON`
        (`(1156, 610)`) proportional to lane range, and auto-retries via `MG_RESTART_BUTTON`
        until `knocked >= target_3star_score`!
        """
        barrels = spec.objects_by_spawner(6040750)
        if not barrels:
            return SKIP
        barrel_xz = [(spec.pos[0] + b.dx, spec.pos[1] + b.dz) for b in barrels]
        shots = best_bowling_angles((spec.pos[0], spec.pos[1]), barrel_xz, cone_deg=11.5, shots=3)
        if not shots:
            return SKIP
        goal_3star = spec.target_3star_score or 6

        self._mg_move_to(spec.plane, spec.pos, threshold=1.8, allow_fly=not spec.forbid_fly, timeout=20.0)
        self._mg_dismount()
        # Pre-align world camera to first shot bearing before entering transform HUD
        if hasattr(self, 'camera_set'):
            self.camera_set(shots[0][0], threshold=6)
        trig = self._mg_trigger_prompt(spec, keywords=('奇波变身', '挑战', '开始', '互动', '调查'), wait_s=3.5)
        if trig is None:
            return FAILED
        self._mg_settle(1.8)
        self._mg_dismiss_intro()

        for retry_idx in range(3):
            jitter = (0.0, -4.0, 4.0)[retry_idx]
            cur_angle = shots[0][0]
            best_knocked = 0
            for shot_i, (target_deg, mean_dist, _cnt) in enumerate(shots):
                desired = (target_deg + jitter) % 360.0
                delta_deg = ((desired - cur_angle + 180.0) % 360.0) - 180.0
                if abs(delta_deg) >= 2.0 and hasattr(self, 'joystick'):
                    self.joystick.camera_turn(delta_deg)
                    self._mg_settle(0.5)
                cur_angle = desired

                hold_ms = int(max(650, min(1650, round(mean_dist * 95.0))))
                cx, cy = 1156, 610
                logger.info(
                    f'T19 pl={spec.id} retry={retry_idx + 1} shot={shot_i + 1}: '
                    f'bearing={desired:.1f}° dist={mean_dist:.1f}m hold={hold_ms}ms'
                )
                tb = self.device.touch
                tb.down(cx, cy).commit().wait(hold_ms).up().commit()
                tb.send()
                self._mg_settle(3.8)

                goal_txt = ' '.join(r.ocr_text for r in OCR_MG_TOP_LEFT_GOAL.detect_and_ocr(self.device.image))
                prog = parse_progress_pair(goal_txt)
                if prog is not None:
                    best_knocked = max(best_knocked, prog[0])
                    logger.info(f'T19 pl={spec.id}: progress {prog[0]}/{prog[1]} (3★ need {goal_3star})')
                    if best_knocked >= goal_3star:
                        self._mg_settle(2.0)
                        self._mg_safe_exit()
                        return self._mg_claim_all_rewards(spec, require_chest=False)
                if self.is_in_main():
                    if best_knocked >= goal_3star:
                        return self._mg_claim_all_rewards(spec, require_chest=False)
                    return FAILED

            if best_knocked >= goal_3star:
                self._mg_safe_exit()
                return self._mg_claim_all_rewards(spec, require_chest=False)
            if retry_idx < 2:
                logger.info(f'T19 pl={spec.id}: got {best_knocked}/{goal_3star}, clicking 重新挑战 for 3★ retry')
                if not (hasattr(self, 'appear_then_click') and self.appear_then_click(MG_RESTART)):
                    self.device.click(MG_RESTART_BUTTON)
                self._mg_settle(1.8)
        self._mg_dismiss_intro()

        self._mg_safe_exit()
        return FAILED

    def solve_t26_dulu_herding(self, spec: MinigameSpec) -> str:
        """T26 嘟噜回巢. Start the timed challenge and drive the actual qibo into the pen."""
        from tasks.explore.minigames.escort import dulu_herding, on_foot

        with on_foot(self):
            return dulu_herding(self, spec)

    def solve_t02_mount_race(self, spec: MinigameSpec) -> str:
        """
        Type 2 (`坐骑挑战`, 19 instances, 3★ time challenge, spawns 3 physical chests `50000+50010+50030`):
        Trigger `entrance` (`6040100`), confirm the right-side challenge start drawer (`开始`), mount up,
        sprint/fly through every ordered `tag='point'` (`6040700`) speed seed decoded from
        `playable_<id>.asset`, and claim all 3 finish-line chests!
        """
        points = spec.objects_by_tag('point') or spec.objects_by_spawner(6040700)
        if not points:
            return SKIP
        entrances = spec.objects_by_tag('entrance', 'start') or spec.objects_by_spawner(6040100)
        start_pos = spec.object_world_pos(entrances[0]) if entrances else spec.pos
        self._mg_move_to(spec.plane, start_pos, threshold=1.8, allow_fly=not spec.forbid_fly, timeout=20.0)
        self._mg_dismount()
        first_pt = spec.object_world_pos(points[0])
        first_deg = math.degrees(math.atan2(first_pt[0] - start_pos[0], first_pt[1] - start_pos[1])) % 360.0
        if hasattr(self, 'camera_set'):
            self.camera_set(first_deg, threshold=8)
        here_pre = getattr(getattr(self, 'minimap', None), 'position', None) or (start_pos[0], start_pos[1])
        self._mg_dr_pos = (float(here_pre[0]), float(here_pre[1]))
        self._mg_dr_cam = first_deg
        self._mg_dr_speed_mps = 10.5
        trig = self._mg_trigger_prompt(spec, keywords=('坐骑挑战', '挑战', '开启', '开始', '互动', '调查'), wait_s=3.5)
        if trig is None:
            # Already cleared earlier -> still sweep finish-line chests so zero chests are missed!
            return self._mg_claim_all_rewards(spec, require_chest=True)
        self._mg_settle(1.4)
        self._mg_dismiss_intro(start_drawer=True)
        has_live_device = isinstance(getattr(getattr(getattr(self, 'device', None), 'image', None), 'ndim', None), int)
        if has_live_device and not self.is_in_main() and not self._mg_is_challenge_hud():
            logger.warning(f'T02 pl={spec.id}: challenge drawer did not transition to active HUD, exiting safely')
            self._mg_safe_exit()
            return FAILED
        if not spec.forbid_mount and hasattr(self, 'mount_set') and self.is_in_main():
            self.mount_set(True)

        logger.info(f'T02 pl={spec.id}: racing through {len(points)} speed-seed checkpoints for 3★')
        for pt in points:
            p_world = spec.object_world_pos(pt)
            use_fly = not spec.forbid_fly and abs(pt.dy) > 3.5 and self.is_in_main()
            if not self._mg_move_to(spec.plane, p_world, threshold=2.4, allow_fly=use_fly, speed='run', timeout=14.0):
                if has_live_device and not self.is_in_main() and not self._mg_is_challenge_hud():
                    self._mg_safe_exit()
                    return FAILED
        self._mg_settle(2.0)
        self._mg_safe_exit()
        return self._mg_claim_all_rewards(spec, require_chest=True)

    def solve_t05_chick_seeds(self, spec: MinigameSpec) -> str:
        """
        Type 5 (`变身菜鸡`, 7 instances, 3★ collect all `tag='zz'` seeds, spawns 3 chests):
        Transform via `'奇波变身'` at `npc` (`6041161`), sweep every `tag='zz'` (`6021410`) seed in
        nearest-neighbor order (including elevated seeds via jump/glide), exit cleanly, and claim all 3 chests!
        """
        seeds = list(spec.objects_by_tag('zz') or spec.objects_by_spawner(6021410))
        if not seeds:
            return SKIP
        starts = spec.objects_by_tag('npc') or spec.objects_by_spawner(6041161)
        start_pos = spec.object_world_pos(starts[0]) if starts else spec.pos
        self._mg_move_to(spec.plane, start_pos, threshold=1.8, allow_fly=not spec.forbid_fly, timeout=20.0)
        self._mg_dismount()
        first_seed = min(
            seeds,
            key=lambda o: math.hypot((spec.pos[0] + o.dx) - start_pos[0], (spec.pos[1] + o.dz) - start_pos[1]),
        )
        first_wp = spec.object_world_pos(first_seed)
        first_deg = math.degrees(math.atan2(first_wp[0] - start_pos[0], first_wp[1] - start_pos[1])) % 360.0
        if hasattr(self, 'camera_set'):
            self.camera_set(first_deg, threshold=8)
        here_pre = getattr(getattr(self, 'minimap', None), 'position', None) or (start_pos[0], start_pos[1])
        self._mg_dr_pos = (float(here_pre[0]), float(here_pre[1]))
        self._mg_dr_cam = first_deg
        self._mg_dr_speed_mps = 6.2
        trig = self._mg_trigger_prompt(spec, keywords=('奇波变身', '变身', '挑战', '对话', '开始', '互动'), wait_s=3.5)
        if trig is None:
            return self._mg_claim_all_rewards(spec, require_chest=True)
        self._mg_settle(2.2)
        self._mg_dismiss_intro(start_drawer=True)
        has_live_device = isinstance(getattr(getattr(getattr(self, 'device', None), 'image', None), 'ndim', None), int)
        if has_live_device and not self.is_in_main() and not self._mg_is_challenge_hud():
            logger.warning(f'T05 pl={spec.id}: challenge drawer did not transition to active HUD, exiting safely')
            self._mg_safe_exit()
            return FAILED

        cur_xz = (start_pos[0], start_pos[1])
        remaining = list(seeds)
        while remaining:
            nxt = min(
                remaining,
                key=lambda o: math.hypot((spec.pos[0] + o.dx) - cur_xz[0], (spec.pos[1] + o.dz) - cur_xz[1]),
            )
            remaining.remove(nxt)
            wp = spec.object_world_pos(nxt)
            if not self._mg_move_to(spec.plane, wp, threshold=1.6, allow_fly=False, speed='run', timeout=12.0):
                if has_live_device and not self.is_in_main() and not self._mg_is_challenge_hud():
                    self._mg_safe_exit()
                    return FAILED
            if nxt.dy > 1.6 and hasattr(self, 'joystick'):
                self.joystick.jump()
                self._mg_settle(0.6)
                if nxt.dy > 3.5:
                    self.joystick.jump()
                    self._mg_settle(0.6)
            cur_xz = (wp[0], wp[1])

        self._mg_settle(2.0)
        self._mg_safe_exit()
        return self._mg_claim_all_rewards(spec, require_chest=True)

    def mg_stats(self) -> MinigameStats:
        stats = getattr(self, '_mg_stats', None)
        if stats is None:
            name = getattr(getattr(self, 'config', None), 'config_name', None)
            stats = self._mg_stats = MinigameStats.for_config(name) if name else MinigameStats()
        return stats

    def _mg_stats_record(self, spec: MinigameSpec, res: str) -> None:
        if res not in (DONE, FAILED) or not hasattr(getattr(self, 'config', None), 'config_name'):
            return
        try:
            stats = self.mg_stats()
            stats.record(spec.type, res == DONE, time.time())
            stats.save()
        except Exception as e:
            logger.warning(f'Minigame stats not kept: {e}')

    def solver_for_type(self, ptype: int) -> Optional[Callable[[MinigameSpec], str]]:
        return {
            1: self.solve_t01_wind_chest,
            2: self.solve_t02_mount_race,
            3: self.solve_t03_enemy_camp,
            4: self.solve_t04_thunder_gate,
            5: self.solve_t05_chick_seeds,
            6: self.solve_t06_wind_chime,
            7: self.solve_t16_zuzanka_stack,
            8: self.solve_t08_one_stroke_tiles,
            9: self.solve_t09_spirit_steps,
            11: self.solve_t11_pointing_grass,
            12: self.solve_t12_guarded_chest,
            13: self.solve_t13_monument_square,
            14: self.solve_t14_altar,
            16: self.solve_t16_zuzanka_stack,
            17: self.solve_t17_sacred_chest,
            18: self.solve_t18_flower_music,
            19: self.solve_t19_armadillo_bowling,
            21: self.solve_t21_scenic_challenge,
            23: self.solve_t23_defense_wave,
            24: self.solve_t24_pot_whack_wumi,
            26: self.solve_t26_dulu_herding,
            28: self.solve_t28_chick_escort,
            29: self.solve_t29_guarded_cage,
            31: self.solve_t31_hidden_wumi_photo,
            35: self.solve_t35_kibo_link,
            38: self.solve_t38_guiding_bird,
            41: self.solve_t41_count_cloud,
        }.get(int(ptype))

    def collect_minigame(self, stop) -> str:
        """Dispatch a `RouteStop(kind='minigame')` to its type-specific solver."""
        if hasattr(self, 'is_stop_blocked_by_energy_door') and self.is_stop_blocked_by_energy_door(stop):
            logger.warning(f'WorldMinigames: {stop} is inside a still-locked energy door, returning FAILED')
            return FAILED
        tgt = getattr(stop, 'target', None)
        if tgt is not None and getattr(tgt, 'plane', 0):
            sig = (int(tgt.plane), int(getattr(tgt, 'region', 0) or 0))
            if getattr(self, '_last_mg_scan_sig', None) != sig:
                self._last_mg_scan_sig = sig
                try:
                    from tasks.explore.region_plan import update_live_scanning_region

                    update_live_scanning_region(
                        getattr(self, 'config', None),
                        getattr(self, '_active_route_record', None),
                        plane=sig[0],
                        region_id=sig[1],
                        category='minigame',
                    )
                except Exception:
                    pass
        pid = stop.target.ref if stop.target is not None else 0
        spec = minigame_spec(pid)
        if spec is None:
            logger.warning(f'WorldMinigames: unknown playable_id={pid} at {stop}')
            return SKIP
        if getattr(self, 'mg_rest_enabled', True) and self.mg_stats().resting(spec.type, time.time()):
            logger.info(f'WorldMinigames: type T{spec.type:02d} rests until the next server day, SKIP')
            return SKIP
        solver = self.solver_for_type(spec.type)
        if solver is None:
            logger.info(f'WorldMinigames: type T{spec.type:02d} (pl={spec.id}) solver not yet registered, SKIP')
            return SKIP
        logger.hr(f'Minigame T{spec.type:02d} pl={spec.id} (3★={spec.target_3star_score})', level=2)
        before_chests = self.chest_count
        res = FAILED
        try:
            res = solver(spec)
            # T04 checks transfer to the opposite gate. T21 checks the found banner twice,
            # then a shutter press and automatic return to the world (direct reward).
            if res == DONE and self.chest_count == before_chests and spec.type not in (4, 21):
                here = getattr(getattr(self, 'minimap', None), 'position', None)
                if here is not None and math.dist(here, stop.position) > 25.0:
                    self._mg_move_to(spec.plane, spec.pos, threshold=11.5, allow_fly=not spec.forbid_fly, timeout=18.0)
                    self._mg_dismount()
                cleared = self._verify_minimap_icon_cleared(stop)
                if cleared is not True:
                    logger.warning(f'Minigame T{spec.type:02d} pl={spec.id}: no chest, icon cleared={cleared}')
                    res = FAILED
        except (GameTooManyClickError, GameStuckError) as e:
            # A single stuck/click-spammed challenge must never kill the whole WorldExplore task
            # (2026-12-11: T21 hammered MENU_BACK, tripped GameTooManyClickError 3x and halted all
            # exploration until human takeover). Clear the click record, recover, and fail just this stop.
            logger.warning(f'Minigame T{spec.type:02d} pl={spec.id}: {type(e).__name__}, failing this stop only')
            res = FAILED
            if hasattr(self.device, 'click_record_clear'):
                self.device.click_record_clear()
            self._mg_diag(spec, 'stuck')
        finally:
            if res == FAILED:
                self._mg_diag(spec, 'failed')
            if not self.is_in_main():
                try:
                    self._mg_safe_exit()
                except (GameTooManyClickError, GameStuckError):
                    if hasattr(self.device, 'click_record_clear'):
                        self.device.click_record_clear()
                    if hasattr(self, 'ui_goto_main'):
                        self.ui_goto_main()
        self._mg_stats_record(spec, res)
        return res

    def sweep_minigame_types(
        self,
        types: Iterable[int],
        planes: Iterable[int] = (100000, 101000),
        record: Optional[RouteRecord] = None,
        limit: Optional[Timer] = None,
        scored_only: bool = False,
        region_mode: Optional[str] = None,
        regions: Optional[Iterable] = None,
    ):
        """
        Run a smart sub-region-ordered 3D aerial route sweeping uncompleted challenges of `types`
        across `planes`, updating the Overview Dashboard (`ExploreChallenge` & `ExploreOverall`) live.
        """
        from tasks.explore.region_plan import (
            ExplorePanelStore,
            active_focus_text,
            build_region_plan,
            filter_targets_by_regions,
            group_targets_by_decisions,
            log_region_plan,
            sync_explore_dashboard,
        )

        rec = record if record is not None else RouteRecord.for_config(self.config.config_name)
        cfg_mode, cfg_regions, _ = self._region_options()
        eff_mode = region_mode if region_mode is not None else cfg_mode
        eff_regions = regions if regions is not None else cfg_regions
        panel_store = ExplorePanelStore.for_config(getattr(self, 'config', None))
        t_list = [int(t) for t in types]

        def all_resting():
            return (getattr(self, 'mg_rest_enabled', True)
                    and all(self.mg_stats().resting(t, time.time()) for t in t_list))

        for plane in planes:
            pid = MapPlane.find(plane).id
            if pid not in (100000, 101000):
                continue
            if (limit is not None and limit.reached()) or all_resting():
                break
            raw = minigame_targets(pid, types=t_list, scored_only=scored_only)
            if eff_regions is not None or eff_mode is not None:
                raw = filter_targets_by_regions(pid, raw, region_mode=eff_mode, configured_regions=eff_regions)
            targets = rec.filter(raw)
            if 8 in t_list:
                from tasks.explore.minigames.tiles import tile_route_target

                targets = [tile_route_target(t) if t.spawner == 8 else t for t in targets]
            gates = self.nav_gates_closed(pid)
            targets = [t for t in targets if not any(g.covers(*t.position) for g in gates)]
            if not targets:
                logger.info(f'WorldMinigames: 0 remaining targets on {MapPlane.find(pid).cn} for types={t_list}')
                continue
            if not self.bigmap_plane_set(pid):
                continue
            decisions = build_region_plan(
                pid,
                targets,
                panel_store=panel_store,
                region_mode=eff_mode,
                configured_regions=eff_regions,
            )
            log_region_plan('Challenge', pid, decisions, region_mode=eff_mode)
            if hasattr(self, 'config'):
                sync_explore_dashboard(
                    self.config,
                    rec,
                    panel_store=panel_store,
                    focus_text=active_focus_text(pid, decisions),
                )
            tps = self.world_teleports(pid)
            use_fly = self.nav_fly_plane_allowed(plane=pid) and self.nav_fly_has_stamina is not True
            buckets = group_targets_by_decisions(pid, targets, decisions)
            ordered_legs = []
            unreachable = []
            if use_fly:
                aerial_tps = self.world_open_sky_teleports(pid, tps)
                for _dec, reg_targets in buckets:
                    p_reg = plan_route(reg_targets, aerial_tps, plane=pid, walk=False, roads=False)
                    ordered_legs.extend(p_reg.legs)
                    unreachable.extend(p_reg.unreachable)
            else:
                walk_mesh = self.nav_walk(pid)
                for _dec, reg_targets in buckets:
                    p_reg = plan_route(reg_targets, tps, walk=walk_mesh, plane=pid)
                    ordered_legs.extend(p_reg.legs)
                    unreachable.extend(p_reg.unreachable)
            plan = RoutePlan(plane=pid, legs=ordered_legs, unreachable=unreachable)
            prev = self._collect_aerial_pass
            prev_detour = self.chest_detour
            self._collect_aerial_pass = use_fly
            # A distant HUD chest may be the challenge reward itself. Following its bearing
            # instead of the known coordinates interrupted a 37 m approach for 255 s at PL11006.
            self.chest_detour = True
            try:
                # The sixth failure may be in the middle of a leg. Stop before the next flight,
                # rather than walking to every remaining point only to skip it on arrival.
                self.route_run(plan, self.collect_minigame, record=rec, deadline=limit, enough=all_resting)
            finally:
                self._collect_aerial_pass = prev
                self.chest_detour = prev_detour
            rec.save()
            if hasattr(self, 'config'):
                sync_explore_dashboard(self.config, rec, panel_store=panel_store)
        return rec

    def sweep_easy_to_hard(
        self,
        planes: Iterable[int] = (100000, 101000),
        record: Optional[RouteRecord] = None,
        limit: Optional[Timer] = None,
        region_mode: Optional[str] = None,
        regions: Optional[Iterable] = None,
    ) -> RouteRecord:
        """
        Sweep all 27 open-world Exploration Challenge (`探索挑战`) types in progressive easy-to-hard
        tier order (`MINIGAME_EASY_TO_HARD_TIERS`) across `planes`.
        """
        rec = record if record is not None else RouteRecord.for_config(self.config.config_name)
        # The kinds that clear first, one kind after the other; a kind that failed over and over today rests
        order = self.mg_stats().order(MINIGAME_EASY_TO_HARD_TIERS, time.time())
        logger.info(f'Explore Challenges order: {order}')
        for ptype in order:
            if limit is not None and limit.reached():
                break
            logger.hr(f'Explore Challenges T{ptype:02d} (score {self.mg_stats().score(ptype):.2f})', level=1)
            self.sweep_minigame_types(
                [ptype],
                planes=planes,
                record=rec,
                limit=limit,
                region_mode=region_mode,
                regions=regions,
            )
            if self.mg_stats().resting(ptype, time.time()):
                logger.warning(f'Explore Challenges T{ptype:02d} failed {self.mg_stats().types[ptype]["failed_today"]} '
                               f'times today without a clear, it rests until the next server day')
        return rec
