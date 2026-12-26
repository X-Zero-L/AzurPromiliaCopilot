"""
BossDaily: standalone daily sweep of open-world bosses (`kind == 'boss'`, up to 5 clears per boss a day, resetting at
04:00 UTC+8 / 05:00 JST).

Reuses existing open-world boss navigation & catching (`tasks/kibo/farm.py`, `tasks/combat/boss_catch.py`),
shared daily clear tracking (`BossDailyRecord`, `config/<name>.boss_daily.json`), shared respawn & absent backoff
(`FarmState`, `config/<name>.kibo_farm.json`), per-species catch counts (`KiboCatchRecord`), and HP bar verification
(`field_boss_result`).

Scheduling:
- Ordered ahead of `WorldFight` so daily/weekly boss quests are satisfied along the way.
- Round 1 runs as an ordinary task (higher 04:00 special-kibo odds); from round 2 onward (when `ClearsPerBoss > 1`),
  shares turns with open-ended tasks via `module/turns.py`.
"""
from datetime import date, datetime, timedelta
import math
import time

from alasio.base.scheduler.task_entry import alasio_task
from alasio.base.timer import Timer
from alasio.logger import logger

from module.base.server_day import server_day
from module.config.config_file import ConfigFile
from module.turns import TurnLimit, time_up, turn_delay, turn_stopped
from tasks.combat.boss_catch import (
    BossCatchMixin,
    BossCatchOutcome,
    boss_bar,
    boss_name_fits,
    boss_name_is_special,
    boss_name_is_unclear,
    boss_name_ocr,
    is_boss_catchable,
    mask_and_save_boss_screenshot,
)
from tasks.combat.boss_count import BossCountMixin, BossUsedUp
from tasks.combat.field import FIELD_RETREAT_HP, FIELD_SWITCH_HP, FIGHT_LOCKON, FieldCombat, FieldWorldGuard
from tasks.daily.calls import quests_call
from tasks.kibo.box_full import kibo_box_is_full, kibo_room_kept
from tasks.kibo.catch import KiboCatchUI
from tasks.kibo.farm import (
    BOSS_DAILY_LIMIT,
    BOSS_WAIT_PREFER_SECONDS,
    LEFT_SECONDS,
    WALK_RETRY,
    WALK_TRIES,
    BossDailyRecord,
    FarmSpot,
    KiboFarmMixin,
    _nearest_landing,
    _region_id,
    parse_reborn_seconds,
    species_family,
)
from tasks.kibo.hunt import HUNT_PLANES, fogged_regions, route_metres, usable_landings
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.lost_cards import is_catch_over
from tasks.kibo.progress import LIMIT as CATCH_EXP_LIMIT
from tasks.map.keywords import Teleport
from tasks.map.control.waypoint import Waypoint
from tasks.map.route.target import RouteTarget, select_targets
from tasks.map.world.world import World
from tasks.world.keywords import WorldBoss

# Retry pause when card reading fails or boss cards run out
CARD_RETRY_MINUTES = 60
# Next try after a run that went to no boss at all, though not all are done: due at once it would do the same all day
IDLE_RETRY_MINUTES = 30
# Fight timeout per boss encounter (seconds)
BOSS_FIGHT_TIMEOUT = 300
# Team HP restored at a star node up to this ratio (max wait seconds)
HEAL_HP_TARGET = 0.85
HEAL_WAIT_SECONDS = 8.0
# The name over its bar is looked for this long in `look_only`, two looks have to read it as the plain boss (seconds)
LOOK_NAME_SECONDS = 3.
# Days a boss is paused after hitting MaxLosses on two consecutive server days
WEEK_PAUSE_DAYS = 7


def world_boss_options():
    """
    Returns:
        list[WorldBoss]: Open-world bosses (`kind == 'boss'`), ordered by plane and id
    """
    return sorted((b for b in WorldBoss.all() if b.kind == 'boss'), key=lambda b: (b.plane_id, b.id))


def _parse_day(text):
    try:
        return date.fromisoformat(str(text))
    except (TypeError, ValueError):
        return None


class BossDailyState:
    """
    Persistent per-config state for `BossDaily` (`config/<name>.boss_daily_state.json`):
    - Daily losses per boss (`losses`, and `beaten` of them by the boss, resets at 04:00 UTC+8 / 05:00 JST)
    - Daily skips per boss (`skipped`: `'shiny'`, `'unreachable'`, `'looked'`, resets at 04:00)
    - Multi-day failure tracking (`last_max_loss_day`, `paused_until`): `max_losses` lost fights on two consecutive
      server days pauses that boss for 7 days; any win clears the streak.
    """

    def __init__(self, file, readonly=False, now=None):
        self.file = file
        self.readonly = readonly
        data = file.load() if (not readonly and file.exists()) else {}
        if not isinstance(data, dict):
            data = {}
        self.date = str(data.get('date') or '')
        self.losses, self.beaten = {}, {}
        for name, counts in (('losses', self.losses), ('beaten', self.beaten)):
            for k, v in (data.get(name) or {}).items():
                try:
                    counts[int(k)] = max(int(v), 0)
                except (TypeError, ValueError):
                    continue
        self.skipped = {}
        for k, v in (data.get('skipped') or {}).items():
            try:
                self.skipped[int(k)] = str(v)
            except (TypeError, ValueError):
                continue
        self.unreachable = {}
        for k, v in (data.get('unreachable') or {}).items():
            try:
                self.unreachable[int(k)] = max(int(v), 0)
            except (TypeError, ValueError):
                continue
        self.last_max_loss_day = {}
        for k, v in (data.get('last_max_loss_day') or {}).items():
            try:
                if _parse_day(v) is not None:
                    self.last_max_loss_day[int(k)] = str(v)
            except (TypeError, ValueError):
                continue
        self.paused_until = {}
        for k, v in (data.get('paused_until') or {}).items():
            try:
                if _parse_day(v) is not None:
                    self.paused_until[int(k)] = str(v)
            except (TypeError, ValueError):
                continue
        self._sync_day(now=now)

    @classmethod
    def for_config(cls, config, folder=None, now=None):
        readonly = folder is None and bool(getattr(config, 'is_template_config', False))
        return cls(ConfigFile(config, 'boss_daily_state', folder=folder), readonly=readonly, now=now)

    def _sync_day(self, now=None):
        today = server_day(now)
        if self.date != today:
            self.date = today
            self.losses, self.beaten = {}, {}
            self.skipped = {}
            self.unreachable = {}
        today_d = _parse_day(today)
        if today_d is not None:
            for bid in list(self.paused_until):
                until_d = _parse_day(self.paused_until[bid])
                if until_d is None or today_d >= until_d:
                    self.paused_until.pop(bid, None)

    def skip_reason(self, boss_id, max_losses=2, action='kill', now=None):
        """
        Returns:
            str: Non-empty reason if `boss_id` should be skipped right now, '' otherwise
        """
        self._sync_day(now=now)
        bid = int(boss_id)
        until = self.paused_until.get(bid)
        if until:
            return f'paused until {until} (lost 2 days in a row)'
        reason = self.skipped.get(bid, '')
        if reason and (reason != 'looked' or action == 'look_only'):
            return reason
        losses = self.losses.get(bid, 0)
        if losses >= max(int(max_losses), 1):
            return f'losses {losses}/{max_losses} today'
        return ''

    def record_unreachable(self, boss_id, now=None):
        self._sync_day(now=now)
        bid = int(boss_id)
        self.unreachable[bid] = self.unreachable.get(bid, 0) + 1
        return self.unreachable[bid]

    def clear_unreachable(self, boss_id, now=None):
        self._sync_day(now=now)
        self.unreachable.pop(int(boss_id), None)

    def mark_skip(self, boss_id, reason, now=None):
        self._sync_day(now=now)
        self.skipped[int(boss_id)] = str(reason)

    def record_win(self, boss_id, now=None):
        self._sync_day(now=now)
        bid = int(boss_id)
        self.last_max_loss_day.pop(bid, None)
        self.paused_until.pop(bid, None)

    def record_loss(self, boss_id, max_losses=2, now=None, beaten=True):
        """
        Record one loss for `boss_id`.

        Args:
            beaten (bool): The boss was too strong (`retreat` / `timeout`). A star-link that came to nothing is one of
                the tries of the day too, but only `max_losses` fights lost to it on two days pause it for a week

        Returns:
            tuple[int, bool, str]: `(losses_today, skipped_today, paused_until_str)`
        """
        self._sync_day(now=now)
        bid = int(boss_id)
        cap = max(int(max_losses), 1)
        count = self.losses.get(bid, 0) + 1
        self.losses[bid] = count
        self.beaten[bid] = self.beaten.get(bid, 0) + bool(beaten)
        if count < cap:
            return count, False, ''
        if self.beaten[bid] < cap:
            return count, True, ''

        today = self.date
        today_d = _parse_day(today)
        prev_d = _parse_day(self.last_max_loss_day.get(bid))
        paused_str = ''
        if today_d is not None and prev_d is not None and (today_d - prev_d).days == 1:
            paused_str = (today_d + timedelta(days=WEEK_PAUSE_DAYS)).isoformat()
            self.paused_until[bid] = paused_str
            self.last_max_loss_day.pop(bid, None)
        else:
            self.last_max_loss_day[bid] = today
        return count, True, paused_str

    def save(self):
        if self.readonly:
            return
        self.file.save({
            'version': 1,
            'date': self.date,
            'losses': {str(k): v for k, v in sorted(self.losses.items())},
            'beaten': {str(k): v for k, v in sorted(self.beaten.items())},
            'skipped': {str(k): v for k, v in sorted(self.skipped.items())},
            'unreachable': {str(k): v for k, v in sorted(self.unreachable.items())},
            'last_max_loss_day': {str(k): v for k, v in sorted(self.last_max_loss_day.items())},
            'paused_until': {str(k): v for k, v in sorted(self.paused_until.items())},
        })


def resolve_world_boss_spots(
    boss_names,
    teleports=None,
    locked=(),
    planes=HUNT_PLANES,
    walker=None,
):
    """
    Resolve reachable `FarmSpot`s for the selected open-world bosses (including uncatchable `巨刺凶鸟`),
    preserving user-selected order.

    Returns:
        list[FarmSpot]:
    """
    by_name = {b.name: b for b in WorldBoss.all()}
    by_id = {b.id: b for b in WorldBoss.all()}
    selected = []
    seen = set()
    for item in boss_names:
        if isinstance(item, WorldBoss):
            boss = item
        elif isinstance(item, int):
            boss = by_id.get(item)
        else:
            boss = by_name.get(str(item)) or WorldBoss.find_or_none(str(item))
        if boss is None or boss.kind != 'boss' or boss.id in seen:
            continue
        seen.add(boss.id)
        selected.append(boss)
    if not selected:
        return []

    all_teleports = list(Teleport.instances.values()) if teleports is None else list(teleports)
    landings = usable_landings(all_teleports, locked, planes)
    fog = fogged_regions(all_teleports, locked)
    walker = walker or route_metres

    found = []
    for boss in selected:
        if boss.plane_id not in landings:
            continue
        if _region_id(boss.plane_id, *boss.position[:2]) in fog:
            continue
        targets = select_targets(boss.plane_id, bosses=[boss.name])
        target = targets[0] if targets else RouteTarget(
            position=tuple(boss.position[:2]),
            kind='boss',
            object_id=0,
            spawner=0,
            plane=boss.plane_id,
            region=boss.region_id,
            ref=boss.enemy_group,
            reborn=boss.reborn,
            appear=boss.appear,
        )
        tp, metres = _nearest_landing(boss.plane_id, target.position, landings, walker)
        if tp is None or not math.isfinite(metres):
            continue
        sp_kw = KiboSpecies.instances.get(boss.pet) if boss.pet else None
        reborn_s = parse_reborn_seconds(boss.reborn) or 60
        found.append(FarmSpot(
            key=f'boss:{boss.id}',
            kind='boss',
            species=sp_kw,
            plane=boss.plane_id,
            position=tuple(target.position[:2]),
            reborn_seconds=reborn_s,
            boss=boss,
            target=target,
            teleport=tp,
            metres=round(metres, 1),
            detail=f'WorldBoss {boss.cn} ({boss.id})',
        ))
    return found


class BossDaily(BossCatchMixin, KiboFarmMixin, BossCountMixin, FieldWorldGuard, FieldCombat, World, KiboCatchUI):
    STOP_THRESHOLD = 5.
    boss_daily_next = None
    boss_daily_no_cards = False
    boss_daily_card_unreadable = False
    boss_daily_box_full = False
    boss_daily_all_done = False
    boss_daily_team_low = False
    # If the last sweep went to no boss at all
    boss_daily_idle = False
    kibo_follower_was_out = None

    def kibo_follower_away(self):
        """
        Put the follower kibo away before boss star-link so it neither blocks aim nor finishes off a weakened boss.
        """
        if hasattr(self.device, 'screenshot'):
            self.device.screenshot()
        state = self.follower_state()
        if self.kibo_follower_was_out is None and state:
            self.kibo_follower_was_out = self.follower_due_take() or state == 'out'
        if state == 'out':
            self.follower_set(False)

    def boss_daily_kibo_farm_species(self):
        """
        Returns:
            set[int]: Species IDs actively farmed by `KiboCatch` in `farm` mode (left to `KiboCatch`)
        """
        if not self.config.cross_get('KiboCatch', 'Scheduler', 'Enable', default=False):
            return set()
        if self.config.cross_get('KiboCatch', 'KiboCatch', 'Mode', default='codex') != 'farm':
            return set()
        spec = self.config.cross_get('KiboCatch', 'KiboCatch', 'FarmSpecies', default=0)
        family = self.config.cross_get('KiboCatch', 'KiboCatch', 'FarmFamily', default=True)
        return {s.id for s in species_family(spec, include_family=family)}

    def boss_daily_locked_teleports(self):
        locked = set(getattr(self, 'teleport_locked', ()))
        if not getattr(self.config, 'is_template_config', False):
            from tasks.map.world.teleports import TeleportRecord
            locked |= {t.id for t in TeleportRecord.for_config(self.config.config_name).teleports()}
        return locked

    def boss_daily_team_ok(self, plane=0):
        """
        Check team HP before a boss fight (same logic as `WorldFight.world_fight_team_ok`).
        If the active member is low, switch to the healthiest teammate; if the whole team is low, teleport to the
        nearest activated star node to heal without spending revive items.

        Returns:
            bool: True if the team is healthy enough to fight
        """
        self.device.screenshot()
        active = self.hp_ratio() if self.is_hp_bar() else None
        sides = self.team_side_slots()
        side_hp = self.team_side_hp()
        logger.attr('TeamHP', f'field={active} sides={list(zip(sides, side_hp))}')
        known = [hp for hp in [active] + side_hp if hp is not None]
        if known and max(known) < FIELD_RETREAT_HP + 0.1:
            logger.warning('BossDaily: team HP low, healing at nearest star node')
            return self.boss_daily_heal_at_star_node(plane)
        if active is not None and active < FIELD_SWITCH_HP:
            best = max(((hp, slot) for slot, hp in zip(sides, side_hp) if slot is not None and hp is not None),
                       default=None)
            if best is not None and best[0] > active:
                logger.info(f'BossDaily: active member low, switching to slot {best[1]}')
                self.team_active_set(best[1])
        return True

    def boss_daily_heal_at_star_node(self, plane=0):
        """
        Teleport to the nearest activated star node on `plane` (fallback: current minimap plane or 100000),
        walk up to the node, and wait briefly for team HP to recover.

        Returns:
            bool: True if healed enough to keep fighting
        """
        target_plane = plane or getattr(getattr(self, 'minimap', None), 'plane', 0) or HUNT_PLANES[0]
        nodes = [
            node for node in self.world_teleports(target_plane)
            if node.kind == 'star_node' and node.position and node.landing
        ]
        if not nodes and target_plane != HUNT_PLANES[0]:
            nodes = [
                node for node in self.world_teleports(HUNT_PLANES[0])
                if node.kind == 'star_node' and node.position and node.landing
            ]
        if not nodes:
            logger.warning('BossDaily: no star node available to heal team')
            return False
        here = getattr(getattr(self, 'minimap', None), 'position', None)
        node = min(nodes, key=lambda n: math.dist(n.landing, here)) if here is not None else nodes[0]
        logger.info(f'BossDaily: healing team at {node.cn}')
        if not self.teleport(node):
            self.ui_goto_main()
            return False
        self.map_init(node.arrival_plane, node.landing)
        self.goto(Waypoint(tuple(node.position), threshold=3.2, timeout=15))
        self.ensure_on_foot()
        active = None
        for _ in self.loop(timeout=HEAL_WAIT_SECONDS):
            # The bar comes back a moment after the walk, without it nothing is known
            if self.is_hp_bar():
                active = self.hp_ratio()
                if active >= HEAL_HP_TARGET:
                    return True
        return active is not None and active >= FIELD_RETREAT_HP + 0.1

    @staticmethod
    def boss_daily_should_catch(boss, action, catch_goal, catch_record):
        """
        Whether a normal encounter with `boss` should weaken-and-catch instead of killing outright.
        Uncatchable bosses (`巨刺凶鸟`) always return False.
        """
        if action != 'catch_then_kill' or not is_boss_catchable(boss):
            return False
        goal = max(1, min(int(catch_goal), CATCH_EXP_LIMIT))
        caught = catch_record.count(boss.pet) if (catch_record is not None and boss.pet) else None
        return caught is None or caught < goal

    def boss_daily_look_spot(self, spot):
        """
        Inspect a boss spot without attacking (`Action == 'look_only'`).
        Special/shiny spawns are recorded, notified with a masked screenshot, and left untouched.

        Returns:
            BossCatchOutcome: `'shiny'`, `'looked'` (plain boss seen), or `'none'` (absent)
        """
        boss = spot.boss
        self.device.screenshot()
        bar = boss_bar(self.device.image)
        if bar is None:
            # Lock camera toward the boss without attacking so its top bar / name becomes visible
            self.device.click(FIGHT_LOCKON)
            wait = Timer(2.5, count=4).start()
            while not wait.reached():
                self.device.screenshot()
                bar = boss_bar(self.device.image)
                if bar is not None:
                    break
        if bar is None:
            return BossCatchOutcome(status='none')
        plain = 0
        wait = Timer(LOOK_NAME_SECONDS, count=4).start()
        while 1:
            name = boss_name_ocr(self.device.image)
            if boss_name_is_special(name, boss=boss):
                self.control_release()
                shot = mask_and_save_boss_screenshot(self.device.image)
                self.farm_shiny_found('left', name, screenshot=shot)
                self.field_retreat()
                return BossCatchOutcome(status='shiny', shiny_name=name, screenshot=shot)
            plain += bool(boss_name_fits(name, boss)) and not boss_name_is_unclear(name, boss=boss)
            if plain >= 2 or wait.reached():
                break
            self.device.screenshot()
        self.field_retreat()
        if plain < 2:
            # A special one may stand there: looked at again later, not done for the day
            logger.warning(f'BossDaily look-only: name of {boss.cn} not read ({name!r}), looked at again later')
            return BossCatchOutcome(status='none')
        logger.info(f'BossDaily look-only: plain {boss.cn}, leaving untouched')
        return BossCatchOutcome(status='looked')

    def boss_daily_fight_spot(self, spot, action, catch_goal, catch_record, card, reserve, max_throws):
        """
        Resolve one visit to a WorldBoss spot:
        - `look_only`: inspect without attacking.
        - `catch_then_kill` (while catches < `catch_goal` and boss is catchable): weaken & catch via `farm_boss_spot`.
        - `kill` (or catch goal already met / uncatchable `巨刺凶鸟`): defeat via `field_fight` and verify the boss's
          own HP bar via `field_boss_result`.
        Special/shiny bosses are NEVER attacked (`shiny_action='abort'`): immediate retreat + masked screenshot notify.

        Returns:
            BossCatchOutcome:
        """
        boss = spot.boss
        # It fights on its own: against a special boss she only looks at or leaves as well
        self.kibo_follower_away()
        if action == 'look_only':
            return self.boss_daily_look_spot(spot)

        if kibo_room_kept(self.config):
            catch_goal = 1
        if self.boss_daily_should_catch(boss, action, catch_goal, catch_record) \
                and not kibo_box_is_full(self.config, ordinary=True) and not is_catch_over(self.config):
            # catch() writes the catch into the record itself
            outcome = self.farm_boss_spot(spot, card, reserve, max_throws, 'abort')
            if outcome.status != 'box_full' or outcome.shiny_name:
                return outcome
            logger.info(f'BossDaily: no room for {boss.cn}, beaten for its drops')

        shiny_info = {'name': '', 'screenshot': ''}

        def on_shiny(name, screenshot=''):
            shiny_info['name'] = name
            shiny_info['screenshot'] = screenshot
            self.farm_shiny_found('left', name, screenshot=screenshot)

        self.combat_enemies = getattr(boss, 'element', ()) or ()
        self._field_fight_boss = boss
        self._field_fight_shiny_action = 'abort'
        try:
            res = self.field_fight(
                timeout=BOSS_FIGHT_TIMEOUT,
                provoke=True,
                boss=boss,
                shiny_action='abort',
                on_shiny=on_shiny,
            )
        finally:
            self.combat_enemies = ()
            self._field_fight_boss = None
            self._field_fight_shiny_action = 'abort'

        res = self.field_boss_result(res, boss)
        if res == 'win':
            return BossCatchOutcome(status='died')
        if res == 'shiny':
            return BossCatchOutcome(
                status='shiny',
                shiny_name=shiny_info['name'],
                screenshot=shiny_info['screenshot'],
            )
        return BossCatchOutcome(status=res)

    def boss_daily_sweep(
        self,
        boss_names,
        clears_per_boss=1,
        action='kill',
        catch_goal=CATCH_EXP_LIMIT,
        card='boss',
        reserve=5,
        max_throws=5,
        max_losses=2,
        time_limit=30,
        round_one_only=False,
        max_wait=BOSS_WAIT_PREFER_SECONDS,
        now_fn=time.time,
        sleep_fn=None,
    ):
        """
        Sweep selected open-world bosses up to `clears_per_boss` clears each (shared with `BossDailyRecord`).
        When `round_one_only=True`, stops after every eligible boss has at least 1 clear today so round 2+ can
        share turns with open-ended tasks.

        Returns:
            int: Bosses cleared (killed or caught) in this run
        """
        limit = min(max(int(clears_per_boss), 1), BOSS_DAILY_LIMIT)
        slice_cap = 1 if round_one_only else limit
        self.boss_daily_next = None
        self.boss_daily_no_cards = False
        self.boss_daily_card_unreadable = False
        self.boss_daily_box_full = False
        self.boss_daily_all_done = False
        self.boss_daily_team_low = False
        self.boss_daily_idle = True

        locked = self.boss_daily_locked_teleports()
        spots_list = resolve_world_boss_spots(boss_names, locked=locked)
        if not spots_list:
            logger.info('BossDaily: no reachable selected world bosses')
            self.boss_daily_all_done = True
            return 0

        state = self.kibo_farm_state()
        init_ts = now_fn()
        boss_daily = BossDailyRecord.for_config(self.config, now=init_ts)
        boss_state = BossDailyState.for_config(self.config, now=init_ts)
        catch_record = self.kibo_catch_record() if action == 'catch_then_kill' else None
        farmed_by_kibo = self.boss_daily_kibo_farm_species()

        if sleep_fn is None:
            def _wait_screenshots(seconds: float):
                wait_timer = Timer(max(float(seconds), 0.0)).start()
                while not wait_timer.reached():
                    self.device.screenshot()

            sleep_fn = _wait_screenshots

        # Track bosses done for the whole day (`done_day`) vs done for this slice (`blocked`)
        done_day = set()
        blocked = set()
        for spot in spots_list:
            boss = spot.boss
            bid = boss.id
            if boss.pet and boss.pet in farmed_by_kibo:
                logger.info(f'BossDaily: leaving {spot.detail} to KiboCatch farm mode')
                done_day.add(spot.key)
                blocked.add(spot.key)
            elif action == 'look_only' and not is_boss_catchable(boss):
                logger.info(f'BossDaily: skipping {spot.detail} in look-only mode (no special spawn)')
                done_day.add(spot.key)
                blocked.add(spot.key)
            elif action != 'look_only' and self.field_must_leave(boss=boss):
                self.field_unproven_log(f'每日首领 {boss.cn}', f'Daily boss {boss.cn}')
                done_day.add(spot.key)
                blocked.add(spot.key)
            elif boss_daily.count(bid, now=init_ts) >= limit:
                done_day.add(spot.key)
                blocked.add(spot.key)
            elif reason := boss_state.skip_reason(bid, max_losses=max_losses, action=action, now=init_ts):
                logger.info(f'BossDaily: skipping {spot.detail} ({reason})')
                done_day.add(spot.key)
                blocked.add(spot.key)
            elif boss_daily.count(bid, now=init_ts) >= slice_cap:
                blocked.add(spot.key)

        if len(done_day) >= len(spots_list):
            logger.info(f'BossDaily: all {len(spots_list)} selected boss(es) finished or skipped today')
            self.boss_daily_all_done = True
            return 0

        sweep_day = server_day(init_ts)
        order_rank = {spot.key: idx for idx, spot in enumerate(spots_list)}
        deadline = TurnLimit(self.config, time_limit * 60).start() if time_limit else None
        cleared_this_run = 0
        rolled_over = False
        last_plane, last_pos = 0, None

        def spot_value(spot, travel):
            # Travel seconds dominate (keeps same-plane sweeps together); mild tie-break by user filter order
            return 1.0 / (max(travel, 1.0) * (1.0 + 0.02 * order_rank.get(spot.key, 0)))

        while True:
            if len(blocked) >= len(spots_list):
                if round_one_only and cleared_this_run == 0 and len(done_day) < len(spots_list):
                    # Nothing to do in round 1: its candidates were all skipped (e.g. story gate), or the first clear
                    # that is missing is one of a boss without a way (region or teleport not open), which run() counts
                    # and spots_list does not have. Proceed directly into round 2+
                    round_one_only = False
                    slice_cap = limit
                    blocked = set(done_day)
                    continue
                break
            if deadline is not None and time_up(deadline):
                logger.info(f'BossDaily time limit ({time_limit} min) reached after {cleared_this_run} clear(s)')
                break
            if turn_stopped(self.config):
                break

            now_ts = now_fn()
            if server_day(now_ts) != sweep_day:
                logger.info('BossDaily: server day rolled over during sweep, ending slice for fresh day')
                rolled_over = True
                self.boss_daily_idle = False
                break
            spot, wait = self._farm_select(state, spots_list, now_ts, blocked, last_plane, last_pos, spot_value)
            if spot is None:
                break
            if wait > max_wait and round_one_only and len(blocked) > len(done_day):
                # The rest of round 1 is not there now: it waits alone, the others go on with their next rounds
                logger.info(f'BossDaily: round 1 ends without {spot.detail}, ready in {wait:.0f}s')
                blocked = {s.key for s in spots_list}
                continue
            if wait > max_wait:
                self.boss_daily_next = now_ts + wait
                logger.info(f'BossDaily: next boss {spot.detail} ready in {wait:.0f}s, ending slice')
                break
            if wait > 0:
                logger.info(f'BossDaily: waiting {wait:.0f}s for {spot.detail}')
                target_ts = now_ts + wait
                while True:
                    rem = target_ts - now_fn()
                    if rem <= 0 or turn_stopped(self.config):
                        break
                    if deadline is not None and time_up(deadline):
                        break
                    self.device.stuck_record_clear()
                    sleep_fn(min(rem, 10.0))
                if turn_stopped(self.config) or (deadline is not None and time_up(deadline)):
                    break

            if action != 'look_only' and not self.boss_daily_team_ok(spot.plane):
                logger.warning('BossDaily: team HP remains low after healing attempt, pausing run')
                self.boss_daily_team_low = True
                break

            if self.special_elite_at(spot.plane, spot.position):
                # No way leads there. Its fights of today are not lost, the special one may be caught in between
                state.ready[spot.key] = now_fn() + LEFT_SECONDS
                state.save()
                continue

            self.boss_daily_idle = False
            try:
                # The clears of today by the game, those by hand among them, in the map opening of the teleport
                with self.boss_count_on_way([spot.boss], lambda: boss_daily, now_fn=now_fn, enough=slice_cap):
                    if state.needs_reload(spot):
                        if self.farm_reload_spot(spot):
                            state.synced = max(now_fn(), self._farm_synced_at)
                    arrived = self.farm_goto_spot(spot)
            except BossUsedUp:
                blocked.add(spot.key)
                if boss_daily.count(spot.boss.id, now=now_fn()) >= limit:
                    done_day.add(spot.key)
                continue
            if not arrived and self.special_elite_at(spot.plane, spot.position):
                # Seen on this way
                state.ready[spot.key] = now_fn() + LEFT_SECONDS
                state.save()
                continue
            if not arrived:
                fail_ts = now_fn()
                gate = self.nav_gate_at(spot.plane, spot.position) if hasattr(self, 'nav_gate_at') else None
                if gate is not None:
                    logger.warning(f'BossDaily: {spot.detail} behind unresolved world gate {gate.id}, '
                                   f'skipping for today')
                    done_day.add(spot.key)
                    blocked.add(spot.key)
                    boss_state.mark_skip(spot.boss.id, f'world_gate:{gate.id}', now=fail_ts)
                    boss_state.save()
                    continue
                fails = boss_state.record_unreachable(spot.boss.id, now=fail_ts)
                state.ready[spot.key] = fail_ts + WALK_RETRY
                state.save()
                if fails >= WALK_TRIES:
                    logger.warning(f'BossDaily: {spot.detail} unreachable {fails} times (story gate or blocked), '
                                   f'skipping for today')
                    done_day.add(spot.key)
                    blocked.add(spot.key)
                    boss_state.mark_skip(spot.boss.id, 'unreachable', now=fail_ts)
                boss_state.save()
                continue
            last_plane, last_pos = spot.plane, spot.position

            if not self.farm_marker(self.special_look_now()):
                state.ready[spot.key] = now_fn() + LEFT_SECONDS
                state.save()
                continue

            outcome = self.boss_daily_fight_spot(spot, action, catch_goal, catch_record, card, reserve, max_throws)
            now_ts = now_fn()
            self.farm_marker(self.special_after_fight())
            status = outcome.status
            logger.info(f'[BossDaily] {spot.detail}: {status}')

            if status in ('caught', 'died'):
                cleared_this_run += 1
                # Persist shared daily count before respawn cooldown so a mid-save stop never under-counts clears
                total = boss_daily.add(spot.boss.id, now=now_ts)
                boss_daily.save()
                state.boss_cleared(spot, now_ts)
                state.save()
                boss_state.clear_unreachable(spot.boss.id, now=now_ts)
                boss_state.record_win(spot.boss.id, now=now_ts)
                boss_state.save()
                if not getattr(self.config, 'is_template_config', False):
                    self.config.BossDailyToday.add()
                    if status == 'caught':
                        self.config.KiboCaughtToday.add()
                        self.config.KiboCaughtWeek.add()
                if server_day(now_ts) != sweep_day:
                    logger.info('BossDaily: server day rolled over after clear, ending slice for fresh day')
                    rolled_over = True
                    break
                if total >= limit:
                    done_day.add(spot.key)
                    blocked.add(spot.key)
                    logger.info(f'BossDaily: {spot.detail} reached {total}/{limit} today')
                elif total >= slice_cap:
                    blocked.add(spot.key)
            elif status in ('unproven', 'avoid'):
                logger.warning(f'BossDaily: {spot.detail} left alone ({status}), skipping for today')
                done_day.add(spot.key)
                blocked.add(spot.key)
                boss_state.mark_skip(spot.boss.id, status, now=now_ts)
                boss_state.save()
            elif status == 'shiny':
                logger.warning(f'BossDaily: special boss {spot.detail} left untouched until 04:00')
                done_day.add(spot.key)
                blocked.add(spot.key)
                boss_state.mark_skip(spot.boss.id, 'shiny', now=now_ts)
                boss_state.save()
            elif status == 'looked':
                done_day.add(spot.key)
                blocked.add(spot.key)
                boss_state.mark_skip(spot.boss.id, 'looked', now=now_ts)
                boss_state.save()
            elif status == 'none':
                # The game is asked again on the way of the next visit
                self.boss_count_forget(spot.boss)
                retry = state.boss_absent(spot, now_ts)
                state.save()
                cleared = boss_daily.count(spot.boss.id, now=now_ts)
                logger.info(f'BossDaily: {spot.detail} not seen ({cleared}/{limit} clears today), '
                            f'next look in {retry // 60} min')
            elif status == 'no_boss_cards':
                self.boss_daily_no_cards = True
                if self.config.cross_get('HomeProduce', 'HomeProduce', 'CraftCards', default=True):
                    self.config.task_call('HomeProduce', force_call=False)
                break
            elif status == 'card_unreadable':
                self.boss_daily_card_unreadable = True
                break
            elif status == 'box_full':
                self.boss_daily_box_full = True
                logger.warning('奇波小屋没有空位可用，停止星结（不会自动放生）')
                break
            else:
                # Beaten back, out of time, or a star-link that came to nothing (missed, refused, escaped): each one
                # counts, MaxLosses ends them for today
                beaten = status in ('retreat', 'timeout')
                if not beaten:
                    self.field_retreat()
                losses, skipped_today, paused_until = boss_state.record_loss(
                    spot.boss.id, max_losses=max_losses, now=now_ts, beaten=beaten)
                boss_state.save()
                if paused_until:
                    logger.warning(f'BossDaily: {spot.detail} lost {losses}/{max_losses} on two consecutive days, '
                                   f'pausing until {paused_until}')
                    done_day.add(spot.key)
                    blocked.add(spot.key)
                elif skipped_today:
                    logger.warning(f'BossDaily: {spot.detail} lost {losses}/{max_losses} today ({status}), '
                                   f'skipping for today')
                    done_day.add(spot.key)
                    blocked.add(spot.key)
                else:
                    logger.warning(f'BossDaily: {spot.detail} ended with {status} ({losses}/{max_losses} today)')
                    state.ready[spot.key] = now_ts + WALK_RETRY
                    state.resync[spot.key] = True
                    state.save()
                if status == 'retreat':
                    self.boss_daily_team_ok(spot.plane)

        state.save()
        boss_daily.save()
        boss_state.save()
        if not rolled_over and len(done_day) >= len(spots_list):
            self.boss_daily_all_done = True
        return cleared_this_run

    @alasio_task('BossDaily')
    def run(self):
        if not getattr(self.config, 'is_template_config', False):
            self.config.BossDailyToday.update()
        cfg = self.config.BossDaily
        boss_names = tuple(cfg.Bosses) if cfg.Bosses else ()
        if not boss_names:
            logger.info('BossDaily: no bosses selected')
            turn_delay(self.config, more=False)
            return

        limit = min(max(int(cfg.ClearsPerBoss), 1), BOSS_DAILY_LIMIT)
        if cfg.Action == 'look_only':
            # Nothing is beaten: one that somebody else beat today is looked at as well, while it still comes back
            limit = BOSS_DAILY_LIMIT
        boss_daily = BossDailyRecord.for_config(self.config)
        boss_state = BossDailyState.for_config(self.config)
        farmed_by_kibo = self.boss_daily_kibo_farm_species()
        by_name = {b.name: b for b in WorldBoss.all()}
        remaining = [
            b for name in boss_names
            if (b := by_name.get(name)) is not None
            and b.kind == 'boss'
            and not (b.pet and b.pet in farmed_by_kibo)
            and not (cfg.Action == 'look_only' and not is_boss_catchable(b))
            and not (cfg.Action != 'look_only' and self.field_must_leave(boss=b))
            and boss_daily.count(b.id) < limit
            and not boss_state.skip_reason(b.id, max_losses=cfg.MaxLosses, action=cfg.Action)
        ]
        if not remaining:
            logger.info('BossDaily: all selected bosses already finished or skipped today')
            turn_delay(self.config, more=False)
            return

        # Round 1 runs until every eligible selected boss has its first clear; then round 2+ shares turns
        round_one_only = limit > 1 and any(boss_daily.count(b.id) == 0 for b in remaining)

        self.kibo_follower_was_out = None
        cleared = 0
        try:
            self.ui_goto_main()
            cleared = self.boss_daily_sweep(
                boss_names=boss_names,
                clears_per_boss=limit,
                action=cfg.Action,
                catch_goal=cfg.CatchGoal,
                card=cfg.CatchCard,
                reserve=cfg.CardReserve,
                max_throws=cfg.MaxThrows,
                max_losses=cfg.MaxLosses,
                time_limit=cfg.TimeLimit,
                round_one_only=round_one_only,
            )
        finally:
            if self.kibo_follower_was_out:
                try:
                    self.ui_goto_main()
                    self.follower_set(True)
                except Exception as e:
                    logger.warning(f'BossDaily: failed to restore follower kibo: {e}')
        self.ui_goto_main()
        if cleared and not getattr(self.config, 'is_template_config', False):
            quests_call(self.config)

        if self.boss_daily_box_full or self.boss_daily_all_done:
            turn_delay(self.config, more=False)
        elif self.boss_daily_no_cards or self.boss_daily_card_unreadable or self.boss_daily_team_low:
            self.config.task_delay(minute=CARD_RETRY_MINUTES, server_update=True)
        elif self.boss_daily_next is not None:
            target = datetime.fromtimestamp(max(self.boss_daily_next, time.time() + 30))
            self.config.task_delay(target=target, server_update=True)
        elif self.boss_daily_idle:
            logger.warning(f'BossDaily: went to no boss in this run, again in {IDLE_RETRY_MINUTES} min')
            self.config.task_delay(minute=IDLE_RETRY_MINUTES, server_update=True)
        else:
            turn_delay(self.config, more=True)
