"""
Targeted continuous species farm ("杀蝶 / 刷因子") & KiboPlanner catch queue runner.

Supports:
- Resolving a target species by name / ID / keyword and expanding its evolution family (`petGroup`)
  when `FarmFamily=True` (e.g., `森彩灵蝶 500185` -> `小浮蝶 500043 -> 浮蝶 500044 -> 幻蝶 500045 -> 森彩灵蝶 500185`).
- Unifying WorldBoss spawns (`reborn='6|60'`, e.g. `1001004 森彩灵蝶`) and the camps of `target.camp_fights`
  (`reborn='6|600'`) into `FarmSpot`s ordered by shortest travel/respawn wait.
- Continuous single-boss or multi-spot farm loop with respawn cooldown tracking, `CardStockRecord` updates,
  automatic `HomeProduce` trigger when cards dip below reserve, and strict shiny/special boss abort guard.
"""
from dataclasses import dataclass, replace
import math
import time

from alasio.base.timer import Timer
from alasio.logger import logger
from module.base.frames import save_frame
from module.base.lang import game_lang
from module.base.server_day import server_day
from module.config.config_file import ConfigFile
from module.turns import time_up, turn_stopped
from tasks.base.account import first_trial_load

from tasks.combat.boss_catch import boss_card_choice, is_boss_catchable
from tasks.combat.boss_count import BOSS_DAILY_LIMIT, BOSS_LOOK_SECONDS, BossUsedUp
from tasks.kibo.box_full import kibo_room_kept, kibo_room_special
from tasks.kibo.camp_story import CampStory
from tasks.kibo.catch import KIBO_OVER, KNOCK_OUTS, one_more
from tasks.kibo.catch_record import first_catches
from tasks.kibo.high import forget_high, high_camp_at, high_stand
from tasks.kibo.hunt import HUNT_PLANES, fogged_regions, route_metres, spots, usable_landings
from tasks.kibo.keywords import KiboSource, KiboSpecies
from tasks.kibo.keywords.pack import PACKS
from tasks.kibo.mimic import MIMIC_OVER, mimic_stand, mimic_sweep, mimics_at, past_camp
from tasks.kibo.plate_view import (
    OPEN_X, PLATE_SHOWN, is_plate_covered, is_plate_kept_up, plate_after, plate_size_after, plate_turn)
from tasks.kibo.shiny import WORD_SECONDS
from tasks.kibo.shut import RIDING, UNSEEN
from tasks.kibo.special import LEFT_METRES, LEFT_SECONDS, SCAN_CLIENTS, is_special_left
from tasks.kibo.special_plate import SpecialPlate
from tasks.kibo.stand import SAME_CAMP, attackers_near, camp_stand, is_dry
from tasks.kibo.target import (
    FIGHT_REBORN_SECONDS, HIGH_LOOK, LOOK, PLATELESS_SPECIES, REBORN_DAILY, REBORN_DAY, SPOT_LINK, camp_fights,
    camp_reborn, figure_species, near_camps, near_world_boss, only_found, species_around)
from tasks.kibo.walk_limit import DETOUR, ON_FOOT, TELEPORT_SECONDS, WalkLimitMixin
from tasks.map.control.waypoint import Waypoint
from tasks.map.keywords import MapPlane, MapRegion, Teleport
from tasks.map.route.record import next_daily_reset
from tasks.map.route.target import RouteTarget, select_targets
from tasks.world.keywords import WorldBoss

# Families farmed on one route (FarmRotation): the 雾叶密林 butterflies (森彩灵蝶) and the bat cave next to them
# (怯影之翼), the community's 蝴蝶蝙蝠 route; any member of a family brings in the others
FARM_ROTATION = ((500185, 500360),)


def family_ids(species):
    """
    Returns:
        tuple[int, ...]: KiboSpecies ids of an evolution family (`pet_group`), the species alone if it has none
    """
    group = KiboSpecies.instances[species].pet_group if species in KiboSpecies.instances else 0
    if not group:
        return (species,)
    return tuple(s.id for s in KiboSpecies.instances.values() if s.pet_group == group)


def farm_rotation(spec):
    """
    Returns:
        list: `spec` and the families farmed with it
    """
    sp = resolve_species(spec)
    if sp is None:
        return [spec]
    family = set(family_ids(sp.id))
    out = [spec]
    for route in FARM_ROTATION:
        if any(set(family_ids(r)) & family for r in route):
            out += [r for r in route if not set(family_ids(r)) & family]
    return out

# Maximum seconds to wait in-place for a boss respawn before ending the session
MAX_RESPAWN_WAIT = 120.0
# Distance within which we are already standing at a boss spot (skip teleport/long walk)
AT_SPOT_METRES = 18.0
# Tighter arrival tolerance for camps so nearby spots (9-15m) are still walked to
AT_WILD_SPOT_METRES = 6.0
# A camp with kibo that attack by themselves (stand.py): from this far she comes to it by a teleport, a landing this
# many metres inside of the place is corrected on foot, for so many seconds at most
STAND_FROM_HERE = 150.
STAND_SLACK = 3.
STAND_BACK_SECONDS = 8
# And the first thing in the way ends it. The ways around it and a flight over it took 40 s for 6 m, twice what the look
# there takes (live 12-27). Not on the way into a camp: short of it no plate shows, and it would count as empty
STAND_BLOCKED = 25.
STAND_INTO_SECONDS = 10
# Between two looks for a plate on the way in. She runs 5 m a second, and the plates show from PLATE_SHOWN on
STAND_AHEAD_SECONDS = .3
# Metres further out than the stand from which she still goes into the camp: a walk that ends short of it, STOP_BLOCKED,
# or steps back from a fight. Farther off she looks for something else
STAND_GONE = 12.
# Metres she goes towards one of the pack of a wanted kibo if its plate does not tell how far it is. The last
# PACK_SHORT are left, the look round is from beside it
PACK_METRES = 9.
PACK_SHORT = 2.
# Glyphs of a name on a plate at least, for one of them to be misread, see farm_name_read()
NAME_LEAST = 3
# Pictures kept of the camps whose kibo disguise themselves, log/hidden_camp
HIDDEN_FRAMES_KEEP = 60
# And of the hours star-link caught one of them at
HIDDEN_LOCKS_KEEP = 20
# Metres further out than the stand in which those that come at her are the ones of the camp
STAND_ENGAGED = 6.
# A boss with clears left that is not seen: seconds until the next look, longer from look to look. The look may have
# missed it (live 12-21: nobody at 07:55, there at 08:00), the player may have beaten it, or the story is not there yet.
# One or two looks that missed it do not end the run of a farm for this boss alone (kibo.py FARM_MAX_WAIT)
BOSS_ABSENT_RETRY = (60, 120, 600, 1800, 5400, 14400)
# Results of a boss visit that say it stands there
BOSS_SEEN = ('caught', 'died', 'escaped', 'missed', 'refused', 'shiny', 'box_full', 'card_unreadable')
# Chance of a kibo at a spot on its first visit after the 04:00 refresh (everything is up then, the odds of a special
# one are 5x: petDailyRefreshProb), and at a boss with clears left
FIRST_SWEEP_CHANCE = {'fight': 0.9}
BOSS_CHANCE = 0.9
# A boss catch counts as this many camp catches in the order of the spots: the final form of the family, a few clears
# a day only, each one lost if its respawn is not taken
BOSS_WORTH = 6.
# Seconds of a visit after the arrival: a look round and a catch at a camp, a fight and a catch at a boss, and of a
# teleport out and back
VISIT_SECONDS = {'boss': 120., 'fight': 25.}
RELOAD_SECONDS = 40.
# Spots of the plan in the log
PLAN_LINES = 5
# A walk given up this close to a camp ends there: a plate shows from farther, the look round costs less than the way
NEAR_METRES = 20.
# Metres from the place of a boss that count as arrived. Blocked further off she goes round or over what is in the way:
# 12-28 01:48, 炎晶甲, blocked 11.2 m off counted as arrived, and the boss as not there
BOSS_METRES = 10.
# Walks given up to a spot until it is left out for the day, and seconds until the second one: in the same run, after
# a few other spots
WALK_TRIES = 2
WALK_RETRY = 300
# The same for a boss, there are few and each is worth more: again after 5, 20 and 80 minutes
BOSS_WAYS = 4
BOSS_WAY_LONGER = 4
# Seconds a respawned spot may wait for others coming due, so that one teleport shows them all
RELOAD_PATIENCE = 90
# Shiny hunt: seconds of basic attacks at a plain kibo before it is left to star-link, and between two attacks
KILL_SECONDS = 15
KILL_ATTACK_INTERVAL = 0.35
# In the bout a kibo has a bar without a name instead of its plate. It is the one that was read if that came where a
# plate went, and as long as it stands within so many px of the last look and was away for so many seconds at most. Not
# measured yet, the log tells both
KILL_BAR_PX = 160
KILL_BAR_SECONDS = 1.5
# A plate behind a button that the view was turned to is found again within so many px of where the turn puts it: in the
# middle 25 recorded turns were off by 48 px in y alone
UNCOVER_PX = 100
# Seconds before the next run when a run found its spots empty in a row
FARM_EMPTY_PAUSE = 1200
# A kibo that got away from the throws at a spot: the spot again after this many seconds
MISSED_RETRY_SECONDS = 45
# Prefer waiting out a short boss respawn (<= 65 s) rather than thrashing away to camps mid-boss-cap
BOSS_WAIT_PREFER_SECONDS = 65.0
# Merge co-located `fight` camps across evolution stages within this radius (m) into one stop
FIGHT_MERGE_METRES = 12.0
# behaviorType == 2: they hover, a plate high on the screen is a kibo above the character, not a far one (live 12-20:
# butterflies 3-5 m up at the camp centre read as far, the approach ran past them and lost them)
FLYING_SPECIES = PLATELESS_SPECIES | frozenset({500043, 500044, 500045})
# Card a flying kibo gets when the card setting is 'cheapest': it is not stepped up on a low rate (the lock would be
# lost), so it starts with one that catches
FLYING_CARD = 'blue'
# The collection: throws on top of the five while the rate is good, see catch(throws_more=). A stronger blue card at
# Lv.63 starts at 34 % and rises 1.14 times with each that breaks free: 78 % caught with three hits, 95 % with five,
# 2.5 cards for a catch either way, and 12 s for a throw against minutes for the next stop
COLLECT_THROWS_MORE = 3


class BossDailyRecord:
    """
    Persistent per-config daily WorldBoss clear/catch counter (`config/<name>.boss_daily.json`),
    keyed by CN server date resetting at 04:00 UTC+8 (`BOSS_DAILY_LIMIT`).
    """

    def __init__(self, file, readonly=False, now=None):
        self.file = file
        self.readonly = readonly
        data = file.load() if (not readonly and file.exists()) else {}
        self.date = str(data.get('date') or '')
        self.counts = {}
        for k, v in (data.get('counts') or {}).items():
            try:
                # Up to 0.4.20 the limit was 6
                self.counts[int(k)] = min(max(int(v), 0), BOSS_DAILY_LIMIT)
            except (TypeError, ValueError):
                continue
        self._sync_day(now=now)

    @classmethod
    def for_config(cls, config, folder=None, now=None):
        readonly = folder is None and bool(getattr(config, 'is_template_config', False))
        return cls(ConfigFile(config, 'boss_daily', folder=folder), readonly=readonly, now=now)

    def _sync_day(self, now=None):
        today = server_day(now)
        if self.date != today:
            self.date = today
            self.counts = {}

    def count(self, boss_id, now=None):
        self._sync_day(now=now)
        return self.counts.get(int(boss_id), 0)

    def remaining(self, boss_id, limit=BOSS_DAILY_LIMIT, now=None):
        return max(0, int(limit) - self.count(boss_id, now=now))

    def is_exhausted(self, boss_id, limit=BOSS_DAILY_LIMIT, now=None):
        return self.count(boss_id, now=now) >= int(limit)

    def add(self, boss_id, delta=1, now=None):
        self._sync_day(now=now)
        bid = int(boss_id)
        self.counts[bid] = self.counts.get(bid, 0) + max(int(delta), 0)
        return self.counts[bid]

    def set_left(self, boss_id, left, now=None):
        """
        The number of the game: `left` of BOSS_DAILY_LIMIT fights are left today
        """
        self._sync_day(now=now)
        self.counts[int(boss_id)] = max(BOSS_DAILY_LIMIT - int(left), 0)

    def save(self):
        if self.readonly:
            return
        self.file.save({
            'date': self.date,
            'counts': {str(k): v for k, v in sorted(self.counts.items())},
        })


def parse_reborn_seconds(reborn):
    """
    Parse `spawnerReborn` rule (e.g. `'6|60'` -> 60, `'1|600'` -> 600). Returns 0 if daily/none.
    """
    parts = [p for p in str(reborn or '').split('|') if p]
    if len(parts) >= 2 and parts[0] in ('1', '6') and parts[1].isdigit():
        return int(parts[1])
    return 0


def resolve_species(spec):
    """
    Resolve a `KiboSpecies` from an instance, integer id, `'KiboSpecies_500185'`, or CN/EN/JP name.
    Returns None if empty or unrecognized.
    """
    if isinstance(spec, KiboSpecies):
        return spec
    if spec is None:
        return None
    text = str(spec).strip()
    if not text or text.lower() in ('none', '_none', 'any'):
        return None
    if text.isdigit():
        found = KiboSpecies.instances.get(int(text))
        if found is not None:
            return found
    found = KiboSpecies.find_or_none(text)
    if found is not None:
        return found
    # Also try WorldBoss name -> pet species (e.g. '幻域兽·柯瑞夏' -> 500537)
    boss = WorldBoss.find_or_none(text)
    if boss is not None and boss.pet:
        return KiboSpecies.instances.get(boss.pet)
    return None


def farm_species_options():
    """
    Catchable Kibo species with at least one camp (`camp_fights`) or a catchable `WorldBoss`, and those that were an
    option before (`figure_species`).

    Returns:
        list[KiboSpecies]: Catchable WorldBoss species first, then by rarity desc, evolution family, id
    """
    boss_pets = {boss.pet for boss in WorldBoss.all() if is_boss_catchable(boss) and boss.pet}
    ids = set()
    for src in KiboSource.instances.values():
        sp = KiboSpecies.instances.get(src.id)
        if not (sp and sp.catchable and sp.cn):
            continue
        has_catchable_boss = any(
            bid in WorldBoss.instances and is_boss_catchable(WorldBoss.instances[bid])
            for bid in src.bosses
        )
        if sp.id in figure_species() or camp_fights(src) or has_catchable_boss:
            ids.add(sp.id)
    for sid in boss_pets:
        sp = KiboSpecies.instances.get(sid)
        if sp and sp.catchable and sp.cn:
            ids.add(sp.id)
    return sorted(
        (KiboSpecies.instances[sid] for sid in ids),
        key=lambda s: (0 if s.id in boss_pets else 1, -s.rarity, s.pet_group or 9999, s.id),
    )


def is_farmable(spec, include_family=True):
    """
    Returns:
        bool: If a species, or one of its evolution family, has a camp or a catchable world boss
    """
    family = species_family(spec, include_family=include_family)
    pets = {boss.pet for boss in WorldBoss.all() if is_boss_catchable(boss)}
    return any(sp.id in pets or camp_fights(KiboSource.instances.get(sp.id)) for sp in family)


def farm_nowhere(spec, include_family=True):
    """
    Args:
        spec: What farm_rotation() gives, or one species

    Returns:
        bool: If there is no place at all to farm any of them; the log says why, and where they come from
    """
    specs = [kibo for kibo in map(resolve_species, spec if isinstance(spec, (list, tuple)) else [spec]) if kibo]
    if not specs or any(is_farmable(kibo, include_family=include_family) for kibo in specs):
        return False
    from tasks.kibo_planner.catalog import origin_log
    logger.warning('No camp and no boss in the open world: the ones that stand there belong to quests or live in a '
                   'town and cannot be caught. Please choose another 刷种目标奇波')
    for kibo in specs:
        logger.warning(origin_log(kibo))
    return True


def species_family(spec, include_family=True):
    """
    Resolve catchable `KiboSpecies` for `spec`, expanding its full `petGroup` evolution family
    when `include_family=True`.

    Args:
        spec: KiboSpecies, int id, keyword name, or CN/EN/JP name
        include_family (bool): True to resolve the whole evolution line (`petGroup`)

    Returns:
        tuple[KiboSpecies, ...]:
    """
    sp = resolve_species(spec)
    if sp is None:
        return ()
    if not include_family:
        return (sp,) if sp.catchable else ()
    group = family_ids(sp.id)
    out = []
    for sid in group:
        member = KiboSpecies.instances.get(sid)
        if member is not None and member.catchable:
            out.append(member)
    return tuple(out)


@dataclass
class FarmSpot:
    """One catchable spawn spot for targeted species farming."""
    key: str
    kind: str  # 'boss' | 'fight'
    species: KiboSpecies
    plane: int
    position: tuple
    reborn_seconds: int = 0
    boss: WorldBoss = None
    target: RouteTarget = None
    teleport: Teleport = None
    metres: float = 0.
    detail: str = ''

    def back(self, taken):
        """
        Args:
            taken (float): time.time() when it was emptied

        Returns:
            float: time.time() when it is full again
        """
        return next_daily_reset(taken) if self.reborn_seconds >= REBORN_DAY else taken + self.reborn_seconds

    def way(self, plane=0, here=None, pace=ON_FOOT):
        """
        The way to the spot from where the character is, on foot or by a teleport to the landing.

        Args:
            plane (int): Map the character is on
            here (tuple[float, float]): None if not known
            pace (Pace):

        Returns:
            tuple[float, float]: Seconds of the whole way, and of the walk in it
        """
        straight = math.dist(self.teleport.landing[:2], self.position) if self.teleport is not None else None
        walk = pace.seconds(self.metres, straight)
        way = TELEPORT_SECONDS + walk, walk
        if plane == self.plane and here is not None:
            direct = math.dist(here, self.position)
            # No route from the landing: none from here either, but through the air
            metres = direct * DETOUR if math.isfinite(self.metres) else math.inf
            walk = pace.seconds(metres, direct) if direct > AT_WILD_SPOT_METRES else 0.
            way = min(way, (walk, walk))
        return way


def _region_id(plane, x, z):
    region = MapRegion.at(plane, x, z)
    return region.id if region else 0


def _nearest_landing(plane, position, landings, walker):
    candidates = sorted(
        landings.get(plane, ()),
        key=lambda t: math.hypot(t.landing[0] - position[0], t.landing[1] - position[1]),
    )[:2]
    best_tp, best_m = None, math.inf
    for tp in candidates:
        m = walker(plane, tuple(tp.landing[:2]), tuple(position[:2]))
        if m < best_m:
            best_tp, best_m = tp, m
    return best_tp, best_m


def _camp_heights(planes):
    """
    Returns:
        dict: plane -> list of (x, z, height) of its enemy camps (objects.json enemy_fixed)
    """
    from tasks.map.route.objects import load_objects
    out = {}
    for plane in planes:
        try:
            out[plane] = [(r[0], r[1], r[2]) for r in load_objects(plane).rows('enemy_fixed')]
        except Exception as e:
            logger.warning(f'No enemy camps of {plane}: {e}')
            out[plane] = []
    return out


def _camp_height(heights, plane, pos):
    """
    Height of the camp nearest to `pos` within SPOT_LINK metres, 0 if none. The navigator lands at it: without a
    height it settled on the canopy of the giant leaves above the 雾叶密林 camps (live 12-20), out of sight of
    the kibo below.
    """
    best, best_d = 0., SPOT_LINK
    for x, z, y in heights.get(plane, ()):
        d = math.hypot(x - pos[0], z - pos[1])
        if d <= best_d:
            best, best_d = y, d
    return best


def resolve_farm_spots(
    species_spec,
    include_family=True,
    method='auto',
    teleports=None,
    locked=(),
    planes=HUNT_PLANES,
    walker=None,
    boss_id=0,
    trial=None,
):
    """
    Resolve all reachable farm spots for `species_spec`, ordered by shortest travel distance.

    Args:
        species_spec: Target species name, ID, or `KiboSpecies`
        include_family (bool): Expand evolution family (`petGroup`) when True
        method (str): `'auto'` (boss + camps), `'boss_only'`, or `'wild_only'` (camps)
        teleports (iterable[Teleport] | None): Defaults to `Teleport.instances.values()`
        locked (iterable[Teleport | int]): Locked teleports (including fogged star nodes)
        planes (tuple[int, ...]): Open-world planes to farm
        walker (callable | None): `(plane, a, b) -> metres` (defaults to `route_metres`)
        boss_id (int): Optional specific `WorldBoss.id` filter
        trial (bool | None): If 群星的试炼·一 is done, see `camp_fights`

    Returns:
        list[FarmSpot]:
    """
    method = 'auto' if method == 'all' else method
    if method not in ('auto', 'boss_only', 'wild_only'):
        raise ValueError(f'Unknown FarmMethod: {method}')

    specs = species_spec if isinstance(species_spec, (list, tuple)) else [species_spec]
    species_list = tuple(dict.fromkeys(
        sp for spec in specs for sp in species_family(spec, include_family=include_family)))
    if not species_list and not boss_id:
        return []
    species_ids = {sp.id for sp in species_list}

    all_teleports = list(Teleport.instances.values()) if teleports is None else list(teleports)
    landings = usable_landings(all_teleports, locked, planes)
    fog = fogged_regions(all_teleports, locked)
    walker = walker or route_metres

    found = []

    if method in ('auto', 'boss_only'):
        for boss in WorldBoss.all():
            if not is_boss_catchable(boss):
                continue
            if boss_id and boss.id != boss_id:
                continue
            if not boss_id and boss.pet not in species_ids:
                continue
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
            sp_kw = KiboSpecies.instances.get(boss.pet) or species_list[0]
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

    if method in ('auto', 'wild_only'):
        for sp in species_list:
            # Its camps (tasks/kibo/target.py camp_fights), back 10 minutes after the fight
            fights = dict.fromkeys(f[:3] for f in camp_fights(KiboSource.instances.get(sp.id), trial))
            if fights:
                f_by_plane = {}
                heights = _camp_heights(planes)
                for plane, x, z in fights:
                    if plane in landings and _region_id(plane, x, z) not in fog:
                        f_by_plane.setdefault(plane, []).append((x, z))
                for plane, pts in f_by_plane.items():
                    for mid, cnt in spots(pts, link=SPOT_LINK):
                        pos = (round(mid[0], 1), round(mid[1], 1))
                        if near_world_boss(plane, pos):
                            continue
                        tp, metres = _nearest_landing(plane, pos, landings, walker)
                        if tp is None or not math.isfinite(metres):
                            continue
                        back = camp_reborn(plane, pos)
                        target = RouteTarget(
                            position=pos,
                            kind='fight',
                            object_id=0,
                            spawner=0,
                            plane=plane,
                            region=_region_id(plane, *pos),
                            item_id=cnt,
                            ref=sp.id,
                            reborn=f'6|{back}' if back < REBORN_DAY else REBORN_DAILY,
                            height=_camp_height(heights, plane, pos),
                        )
                        found.append(FarmSpot(
                            key=f'fight:{sp.id}:{plane}:{pos[0]:.0f},{pos[1]:.0f}',
                            kind='fight',
                            species=sp,
                            plane=plane,
                            position=pos,
                            reborn_seconds=back,
                            target=target,
                            teleport=tp,
                            metres=round(metres, 1),
                            detail=f'Fight {sp.cn} ({cnt})',
                        ))

    # Merge co-located `fight` spots sharing identical/overlapping camp coords across evolution stages
    # (e.g. mixed camps 5308/5309 spawning 小浮蝶 + 浮蝶 + 幻蝶 at the exact same point) into one stop.
    merged = []
    fight_buckets = []
    for s in found:
        if s.kind != 'fight':
            merged.append(s)
            continue
        matched = None
        for bucket in fight_buckets:
            rep = bucket[0]
            if rep.plane == s.plane and math.hypot(rep.position[0] - s.position[0],
                                                   rep.position[1] - s.position[1]) <= FIGHT_MERGE_METRES:
                matched = bucket
                break
        if matched is None:
            fight_buckets.append([s])
        else:
            matched.append(s)
    for bucket in fight_buckets:
        if len(bucket) == 1:
            merged.append(bucket[0])
            continue
        rep = bucket[0]
        rep.reborn_seconds = min(b.reborn_seconds for b in bucket)
        total_cnt = sum(max(int(getattr(b.target, 'item_id', 1) or 1), 1) for b in bucket)
        names = '/'.join(dict.fromkeys(b.species.cn for b in bucket if b.species is not None))
        rep.target = RouteTarget(
            position=rep.position,
            kind='fight',
            object_id=0,
            spawner=0,
            plane=rep.plane,
            region=rep.target.region if rep.target else 0,
            item_id=total_cnt,
            ref=rep.species.id if rep.species else 0,
            reborn=f'6|{rep.reborn_seconds}' if rep.reborn_seconds < REBORN_DAY else REBORN_DAILY,
            height=rep.target.height if rep.target else 0.,
        )
        rep.detail = f'Fight {names} ({total_cnt})'
        merged.append(rep)

    merged.sort(key=lambda s: (s.kind != 'boss', s.metres, s.key))
    return merged


def select_next_farm_spot(spots_list, cooldowns, now, blocked=(), current_plane=0, current_pos=None, value=None,
                          pace=ON_FOOT):
    """
    Pick the next best `FarmSpot`.

    With `value` (spot, travel seconds -> expected kibo per second of the visit), the ready spots go by it, the
    best first; the order below applies to the rest. A long walk has no rule of its own, it is in the seconds: species
    with far stops only would wait for all the near ones (小夜蝠, 影蝠, 稚牙虎, 羊面悍狼).

    Ordering:
    0. Ready WorldBoss spots (`wait == 0`), preferring `current_plane` and shortest travel.
    1. Unblocked WorldBoss spots respawning soon (`wait <= BOSS_WAIT_PREFER_SECONDS`) so a boss
       with remaining daily quota finishes cleanly without thrashing across maps.
    2. Ready camps (`wait == 0`), preferring `current_plane` and shortest effective
       distance from `current_pos` to sweep nearby spots cleanly without map ping-ponging.
    3. Remaining spots on longer cooldown, ordered by `wait + effective_travel`.

    Returns:
        tuple[FarmSpot | None, float]: `(spot, wait_seconds)`
    """
    active = [s for s in spots_list if s.key not in blocked]
    if not active:
        return None, 0.0

    def eff_distance(spot):
        if current_plane and spot.plane == current_plane and current_pos is not None:
            direct = math.hypot(current_pos[0] - spot.position[0], current_pos[1] - spot.position[1])
            # Direct run vs teleport (~20 s ≈ 120 m at 6 m/s) + walk from landing
            return min(direct, spot.metres + 120.0)
        return spot.metres

    def eff_travel(spot):
        return spot.way(current_plane, current_pos, pace)[0]

    def rank(spot):
        wait = max(0.0, cooldowns.get(spot.key, 0.0) - now)
        if value is not None and wait <= 0:
            return (-1, -value(spot, eff_travel(spot)), spot.key)
        plane_pen = 0 if (not current_plane or spot.plane == current_plane) else 1
        kind_bias = 0 if spot.kind == 'boss' else 1
        dist = eff_distance(spot)
        if spot.kind == 'boss':
            if wait <= 0:
                return (0, plane_pen, dist, spot.key)
            if wait <= BOSS_WAIT_PREFER_SECONDS:
                return (1, wait + eff_travel(spot), plane_pen, dist, spot.key)
        if wait <= 0:
            return (2, plane_pen, kind_bias, dist, spot.key)
        return (3, wait + eff_travel(spot), kind_bias, dist, spot.key)

    best = min(active, key=rank)
    wait = max(0.0, cooldowns.get(best.key, 0.0) - now)
    return best, wait


def log_plan(pick, value, chance, plane=0, here=None, pace=ON_FOOT, unit='finds'):
    """
    The order of the next spots with its numbers, before the first step: a wrong map or a long walk shows here.

    Args:
        pick (callable): (keys left out, plane, position) -> FarmSpot | None, the next one
        value (callable): (spot, travel seconds) -> expected kibo per second
        chance (callable): spot -> chance of a kibo there
        unit (str): What `value` counts
    """
    done = set()
    for k in range(PLAN_LINES):
        spot = pick(done, plane, here)
        if spot is None:
            break
        travel, walk = spot.way(plane, here, pace)
        plane_obj = MapPlane.find(spot.plane)
        logger.info(f'Plan {k + 1}: {plane_obj.cn if plane_obj else spot.plane} {spot.detail} '
                    f'({spot.position[0]:.0f}, {spot.position[1]:.0f}), way {travel:.0f} s with {walk:.0f} s of walk, '
                    f'chance {chance(spot):.0%}, {value(spot, travel) * 60:.2f} {unit} a minute')
        done.add(spot.key)
        plane, here = spot.plane, spot.position


def load_planner_catch_queue(config):
    """
    Load `catch_queue` from `config/<name>.kibo_planner.json` if present and valid.

    Returns:
        list[dict]: Normalized queue entries (`species`, `method`, `count`, `family`, `boss_id`)
    """
    if getattr(config, 'is_template_config', False):
        return []
    name = getattr(config, 'config_name', config)
    file = ConfigFile(name, 'kibo_planner')
    if not file.exists():
        return []
    try:
        data = file.load()
    except Exception as e:
        logger.warning(f'Failed to read kibo_planner state: {e}')
        return []
    raw_queue = data.get('catch_queue') if isinstance(data, dict) else None
    if not isinstance(raw_queue, list):
        return []

    out = []
    for entry in raw_queue:
        if not isinstance(entry, dict):
            continue
        species = entry.get('species') or entry.get('species_id') or entry.get('species_name')
        boss_id = int(entry.get('boss_id') or 0)
        if not boss_id and isinstance(entry.get('routes'), list) and entry['routes']:
            first_route = entry['routes'][0]
            if isinstance(first_route, dict) and first_route.get('kind') == 'boss':
                boss_id = int(first_route.get('boss_id') or 0)
        if (not species and not boss_id) or entry.get('route_source') == 'egg_only':
            continue
        raw_method = str(entry.get('method') or entry.get('route_source') or entry.get('kind') or 'auto')
        if raw_method in ('boss', 'boss_only'):
            method = 'boss_only'
        elif raw_method in ('wild', 'fight', 'wild_only'):
            method = 'wild_only'
        else:
            method = 'auto'
        count = max(1, int(entry.get('count') or entry.get('need') or entry.get('target_count') or 1))
        goal_kind = entry.get('goal_type') or entry.get('kind') or ''
        family = bool(entry.get('family', raw_method != 'boss_only' and goal_kind in ('factor_farm', 'labour_build')))
        out.append({
            'species': species,
            'method': method,
            'count': count,
            'family': family,
            'boss_id': boss_id,
            'goal_id': entry.get('goal_id'),
        })
    return out


def planner_queue_caught(config, goal_id, caught):
    """
    Take what was caught off the `catch_queue`, a second run before the next plan would catch it all again.

    Args:
        config (Config):
        goal_id: Of the entry, None for a queue without ids, which is left as it is
        caught (int):
    """
    if caught <= 0 or goal_id is None or getattr(config, 'is_template_config', False):
        return
    file = ConfigFile(getattr(config, 'config_name', config), 'kibo_planner')
    data = file.load() if file.exists() else {}
    queue = data.get('catch_queue')
    if not isinstance(queue, list):
        return
    for entry in queue:
        if isinstance(entry, dict) and entry.get('goal_id') == goal_id and entry.get('count'):
            entry['count'] = max(int(entry['count']) - caught, 0)
    data['catch_queue'] = [e for e in queue if not isinstance(e, dict) or e.get('count') != 0]
    file.save(data)


@dataclass
class FarmStats:
    """What one farm run did, for the log and the dashboard"""
    start: float
    caught: int = 0
    killed: int = 0
    boss_caught: int = 0
    boss_died: int = 0
    visits: int = 0
    empty: int = 0
    missed: int = 0
    travel_s: float = 0.
    catch_s: float = 0.
    fight_s: float = 0.
    wait_s: float = 0.
    shiny_seen: int = 0
    shiny_caught: int = 0
    # Of the visits, those that did not come near enough to say anything about the spot
    unreached: int = 0
    _logged: int = 0

    def visit(self, spot, result):
        self.visits += 1
        self.unreached += int(result == 'unreachable')
        if result in ('none', 'unreachable'):
            self.empty += 1
        elif result in ('missed', 'escaped', 'died'):
            self.missed += 1
        logger.info(f'[KiboFarmVisit] {spot.detail}: {result}')

    def shiny(self, status, name):
        if status == 'caught':
            self.shiny_caught += 1
        else:
            self.shiny_seen += 1

    def per_hour(self, now):
        hours = max(now - self.start, 1.) / 3600.
        return round(self.caught / hours, 1)

    def log(self, now, final=False):
        if not final and self.visits == self._logged:
            return
        self._logged = self.visits
        minutes = (now - self.start) / 60.
        logger.attr('KiboFarmStats', (
            f'{minutes:.1f} min, {self.visits} visits, caught {self.caught} ({self.per_hour(now)}/h, '
            f'killed {self.killed}, '
            f'boss {self.boss_caught} caught {self.boss_died} died), empty {self.empty}, missed {self.missed}, '
            f'special seen {self.shiny_seen} caught {self.shiny_caught}; seconds travel {self.travel_s:.0f} '
            f'catch {self.catch_s:.0f} boss {self.fight_s:.0f} wait {self.wait_s:.0f}'
        ))

    def dashboard(self, config, now):
        if now - self.start < 300 or self.visits == 0:
            return
        config.KiboFarmRate.set(int(round(self.per_hour(now))))


class FarmState:
    """
    config/<config>.kibo_farm.json: when each farm spot is ready again, kept across runs and restarts.

    A spot cleared by the farm respawns on its clock, but the client shows the respawn only after a teleport made
    after it (live 12-20: four 雾叶密林 camps looked at on foot twice, none with a kibo; after a teleport out and back
    three of them had one; the 森彩灵蝶 boss absent after 60 s in place, there after a teleport). So a spot waiting
    for a respawn is visited only after a teleport later than its clock (`needs_reload`).

    ready: spot key -> time.time() when the spot is worth a visit again
    resync: spot key -> if it waits for a respawn (seen only after a teleport), not for a kibo still there
    cleared: spot key -> when the farm caught a kibo there last (a camp respawns `reborn_seconds` after it is empty)
    absent: boss spot key -> visits in a row that found no boss
    missed: spot key -> visits in a row that caught none of the kibo there (KiboCollect)
    hidden: spot key -> game hours, None if not read, of the visits of today that saw nobody where one may lie in
        disguise (KiboCollect, mimic.py)
    elite_cards: KiboSpecies id -> cards used up today on an elite never caught, see collect_elite_cards()
    uncounted: spot key -> visits of today that ended without a catch and count as none, see collect_uncounted()
    hidden_locks: game hours at which star-link caught one in disguise, kept over the days
    tried: KiboSpecies id -> visits to its camps without a catch of it, kept over the days (KiboCollect)
    given_up: spot key -> walks given up to it today (WalkLimit; to a boss each one that did not reach it), WALK_TRIES
        (BOSS_WAYS) of them and it is left out until 04:00
    caught_today: kibo the farm mode caught today, for FarmCount
    learned: spot key -> [visits, visits that found a kibo], kept over the days, for the order of the spots
    ways: CollectStop.way_key -> metres of the route from its landing, -1 if there is none, for a day: a new version
        may have new walk data
    synced: time.time() of the last teleport in this run (not kept: other tasks move the character in between)
    """

    def __init__(self, file=None, now=None):
        self.file = file
        data = file.load() if (file is not None and file.exists()) else {}
        now = time.time() if now is None else now
        # Clocks older than a day are stale
        self.ready = {k: float(v) for k, v in (data.get('ready') or {}).items() if float(v) > now - 86400}
        self.cleared = {k: float(v) for k, v in (data.get('cleared') or {}).items() if float(v) > now - 86400}
        self.resync = {k: bool(v) for k, v in (data.get('resync') or {}).items()}
        self.absent = {k: int(v) for k, v in (data.get('absent') or {}).items()}
        self.missed = {k: int(v) for k, v in (data.get('missed') or {}).items()}
        self.hidden = {k: list(v) for k, v in (data.get('hidden') or {}).items()}
        self.uncounted = {k: int(v) for k, v in (data.get('uncounted') or {}).items()}
        self.elite_cards = {int(k): int(v) for k, v in (data.get('elite_cards') or {}).items()}
        self.hidden_locks = [float(v) for v in data.get('hidden_locks') or ()]
        self.given_up = {k: int(v) for k, v in (data.get('given_up') or {}).items()}
        self.caught_today = int(data.get('caught_today') or 0)
        self.tried = {int(k): int(v) for k, v in (data.get('tried') or {}).items()}
        # Learned over the days: spot key -> [visits that could find a kibo, visits that found one]
        self.learned = {k: [int(v[0]), int(v[1])] for k, v in (data.get('learned') or {}).items()}
        if data.get('look', 1) != LOOK:
            self.learned = {k: only_found(*v) for k, v in self.learned.items() if v[1]}
        if data.get('high') != HIGH_LOOK:
            forget_high(self.learned, since=data.get('high'))
        self.ways = {k: float(v) for k, v in (data.get('ways') or {}).items()}
        # spot key -> time.time() of the last visit that counted, for the refill of the camps
        self.looked = {k: float(v) for k, v in (data.get('looked') or {}).items() if float(v) > now - 86400}
        self.synced = 0.
        self.date = str(data.get('date') or '')
        if self.date != server_day(now):
            # The 04:00 reset respawns everything
            self.date = server_day(now)
            self.ready, self.cleared, self.resync, self.absent, self.missed = {}, {}, {}, {}, {}
            self.given_up, self.ways, self.hidden, self.uncounted, self.elite_cards = {}, {}, {}, {}, {}
            self.caught_today = 0

    @property
    def unreachable(self):
        """
        Returns:
            set[str]: Keys of the spots left out until 04:00
        """
        return {k for k, n in self.given_up.items() if n >= (BOSS_WAYS if k.startswith('boss:') else WALK_TRIES)}

    def walk_given_up(self, spot, now=None):
        """
        One walk that got nowhere may be a slow host or something in the way, the second one is a bad way.
        """
        now = time.time() if now is None else now
        ways = self.given_up[spot.key] = self.given_up.get(spot.key, 0) + 1
        retry = WALK_RETRY * BOSS_WAY_LONGER ** (ways - 1) if spot.kind == 'boss' else WALK_RETRY
        self.ready[spot.key] = now + retry
        self.resync[spot.key] = False
        logger.info(f'{spot.detail}: walk given up, ' + (
            'left out until 04:00' if spot.key in self.unreachable else f'again in {retry // 60} min'))

    def learn(self, spot, found, refill=0., now=None):
        """
        Args:
            refill (float): A visit within so many seconds of the last one that counted does not count, the camp
                may not be back. The farm goes by the respawn clock of its spots, there each one counts
        """
        now = time.time() if now is None else now
        if now - self.looked.get(spot.key, 0.) < refill:
            return
        self.looked[spot.key] = now
        entry = self.learned.setdefault(spot.key, [0, 0])
        entry[0] += 1
        entry[1] += int(bool(found))

    def chance(self, spot):
        """
        Returns:
            float: The chance of a kibo at a ready spot: high on its first visit after the 04:00 refresh, else its
                share of visits that found one (prior 1 in 3)
        """
        if spot.kind == 'boss':
            return BOSS_CHANCE if not self.absent.get(spot.key) else BOSS_CHANCE / (1 + self.absent[spot.key])
        if spot.key not in self.ready:
            return FIRST_SWEEP_CHANCE.get(spot.kind, 0.5)
        visits, found = self.learned.get(spot.key, (0, 0))
        return (found + 1) / (visits + 3)

    def first_sweep(self, spots_list, blocked=()):
        """
        Returns:
            list[FarmSpot]: Spots not looked at since the 04:00 refresh
        """
        return [s for s in spots_list if s.key not in blocked and s.key not in self.ready]

    def wait_respawn(self, spot, ready):
        self.ready[spot.key] = ready
        self.resync[spot.key] = True

    def wait_kibo(self, spot, ready):
        self.ready[spot.key] = ready
        self.resync[spot.key] = False

    def needs_reload(self, spot):
        """
        Returns:
            bool: If the spot respawned since the last teleport, its kibo show only after another one
        """
        return bool(self.resync.get(spot.key)) and self.ready.get(spot.key, 0.) > self.synced

    def reload_batch(self, spots_list, now, blocked=()):
        """
        Spots worth a teleport now: respawned since the last one, once the first of them has waited RELOAD_PATIENCE
        seconds or no other respawn is due within that time (the next ones join the same teleport).

        Returns:
            list[FarmSpot]: Empty if the teleport can wait
        """
        pending = [s for s in spots_list if s.key not in blocked and self.needs_reload(s)]
        due = [s for s in pending if self.ready.get(s.key, 0.) <= now]
        if not due:
            return []
        oldest = min(self.ready.get(s.key, 0.) for s in due)
        coming = [s for s in pending if now < self.ready.get(s.key, 0.) <= now + RELOAD_PATIENCE]
        if now - oldest >= RELOAD_PATIENCE or not coming:
            return due
        return []

    def boss_cleared(self, spot, now):
        self.wait_respawn(spot, now + (spot.reborn_seconds or 60))
        self.absent.pop(spot.key, None)

    def camp_absent(self, spot, now):
        """
        A camp found empty, and not by us. One that is back only at 04:00 is looked at a second time before that: the
        kibo may have stood behind something.
        """
        ready = spot.back(now)
        if spot.reborn_seconds >= REBORN_DAY:
            self.absent[spot.key] = self.absent.get(spot.key, 0) + 1
            if self.absent[spot.key] < 2:
                ready = min(ready, now + FIGHT_REBORN_SECONDS)
        self.wait_respawn(spot, ready)

    def boss_absent(self, spot, now):
        """
        Returns:
            int: Seconds until the next look, longer from visit to visit in a row that found no boss
        """
        visits = self.absent[spot.key] = self.absent.get(spot.key, 0) + 1
        wait = BOSS_ABSENT_RETRY[min(visits, len(BOSS_ABSENT_RETRY)) - 1]
        self.wait_respawn(spot, now + wait)
        return wait

    def save(self):
        if self.file is None:
            return
        self.file.save({
            'look': LOOK,
            # The visits of camps nobody looked up at are forgotten, see forget_high()
            'high': HIGH_LOOK,
            'date': self.date,
            'ready': {k: round(v, 1) for k, v in self.ready.items()},
            'resync': self.resync,
            'cleared': {k: round(v, 1) for k, v in self.cleared.items()},
            'absent': self.absent,
            'missed': self.missed,
            'hidden': self.hidden,
            'uncounted': self.uncounted,
            'elite_cards': self.elite_cards,
            'hidden_locks': self.hidden_locks[-HIDDEN_LOCKS_KEEP:],
            'given_up': self.given_up,
            'caught_today': self.caught_today,
            'tried': self.tried,
            'learned': self.learned,
            'looked': {k: round(v) for k, v in self.looked.items()},
            'ways': self.ways,
        })


class KiboFarmMixin(WalkLimitMixin):
    """
    Continuous targeted species farming loop mixed into `KiboCatch`.
    """
    BOSS_FAILURES_IN_ROW = 4
    _farm_target_spot = None
    _farm_boss_engaged = False
    # The last walk was given up near its spot: nothing found there says little about the spot. Of a boss: she came no
    # nearer than STOP_BLOCKED
    farm_near_only = False
    # Key of the boss the last way did not reach: AT_SPOT_METRES from it is not at it then, she tries again
    _farm_boss_short = None
    _boss_daily = None
    # {(plane, species id): the slot a catch of it ended with}, 'cheapest' starts there the next time
    _farm_card_min = None
    # TurnLimit, the farm starts no new spot once it is reached, None for no limit
    kibo_farm_deadline = None
    # time.time() when the next spot of the last run is ready, None if the run did not end for a respawn
    kibo_farm_next = None
    # If all camps of the last run wait for the main story
    kibo_farm_closed = False
    # The run in progress, and the special kibo name of the target being caught ('' for a plain one)
    _farm_stats = None
    # KiboSpecies ids whose plate stood over a lock that showed all catches done, passed over for this run
    _farm_full = frozenset()
    # (plate, name) of a special kibo that farm_plates_plain() came across, None if none
    _farm_plate_special = None
    # The one plate that kept farm_plates_plain() from saying plain because a button or the edge of the picture is over
    # it, None if there was none. If the view was turned to one in this visit, and (seconds, if plain) of every turn
    _farm_plate_hidden = None
    _farm_uncovered = False
    _farm_uncovers = ()
    # And those that stood beside such a lock. The own number of both is read from the codex after the run
    _farm_beside = frozenset()
    # Species the collection keeps the last places from, see collect_spared()
    _farm_spared = frozenset()
    # True if the last spot was left without a card because no name was read, see collect_name_needed()
    kibo_spot_unnamed = False
    # If a card flew at one never caught that showed no plate, see farm_hidden()
    kibo_hidden_locked = False
    # If the plate of an elite never caught was read by its name in this visit (KiboCollect)
    kibo_elite_seen = False
    # Keys of the stops where a card was used up without a word what it caught, in this round
    _farm_used = frozenset()
    # KiboSpecies ids of the camps around the stop she is at
    _farm_around = frozenset()
    # time.time() of the last teleport, which makes the client show every respawn around the landing
    _farm_synced_at = 0.
    # The Stand outside of the alarm of the camp she goes to, None for any other camp; and the one of the camp she is
    # at, None again once she went into it
    kibo_stand_next = None
    kibo_stand = None
    # On a short walk between the two
    _kibo_stand_walks = False
    # The camera, the wanted plates and the picture of that sight, see is_kibo_ahead()
    _kibo_ahead_seen = None, (), None
    # On the way into the camp: (the wanted plates as of kibo_look(), Timer of the looks), and if one came in sight
    _kibo_into = None
    _kibo_ahead = False
    # If the camp of the last plan is high above the ground and no place nearby shows it: that is no empty one
    kibo_no_stand = False
    # time.time() of the last look at the big map for special kibo markers (shiny hunt)
    _farm_special_at = 0.
    # The farm mode uses cards only: what is not proven ordinary is never attacked, whatever SpecialKibo.Unproven says.
    # The boss of the route has to be weakened before it can be caught, for it the setting decides
    farm_cards_only = False

    def field_strict(self, boss=None):
        return (self.farm_cards_only and boss is None) or super().field_strict(boss)

    def teleport(self, *args, **kwargs):
        result = super().teleport(*args, **kwargs)
        if result:
            self._farm_synced_at = time.time()
            self.world_held = ''
        return result

    def starlink_shut_signs(self):
        signs = super().starlink_shut_signs()
        # The bars of mobs are in there
        for sign, shown in (('auto battle', self.is_auto_fighting), ('combo', self.is_combo)):
            if shown():
                signs.append(sign)
        return signs

    def starlink_shut_hp(self):
        return self.hp_ratio() if self.is_hp_bar() else None

    def kibo_held(self, result):
        """
        After a try at a kibo: if star-link mode stayed shut, the next way starts at a landing. Not with a special kibo
        near: a teleport leads away from it, the watch of a walk sees it.

        Args:
            result (str): What catch() returned
        """
        self.kibo_stand_log(result)
        self.world_held = ''
        if result != 'refused':
            return
        reason = self.starlink_shut.reason if self.starlink_shut is not None else UNSEEN
        if reason == RIDING:
            self.ensure_on_foot()
        elif not self.is_special_here():
            self.world_held = reason

    def kibo_farm_state(self):
        if getattr(self.config, 'is_template_config', False):
            return FarmState()
        return FarmState(ConfigFile(self.config, 'kibo_farm'))

    def kibo_boss_daily(self, now=None):
        if self._boss_daily is None:
            self._boss_daily = BossDailyRecord.for_config(self.config, now=now)
        return self._boss_daily

    def is_in_fight(self):
        """
        Returns:
            bool: True if open-world combat indicators show the character is actively under attack
        """
        from tasks.combat.boss_catch import boss_bar
        from tasks.combat.enemy import enemy_bars
        if hasattr(self, 'is_auto_fighting') and self.is_auto_fighting():
            return True
        if hasattr(self, 'is_combo') and self.is_combo():
            return True
        img = getattr(getattr(self, 'device', None), 'image', None)
        if img is not None:
            if boss_bar(img) is not None:
                return True
            if enemy_bars(img):
                return True
        return False

    def _farm_target_name(self):
        spot = self._farm_target_spot
        return getattr(spot, 'detail', '') or f'camp {spot.key if spot is not None else ""}'

    def _farm_engaged_target_boss(self):
        if self._kibo_stand_walks:
            return True
        spot = self._farm_target_spot
        if spot is None:
            return False
        here = getattr(self.minimap, 'position', None)
        plane = getattr(self.minimap, 'plane', 0)
        if spot.kind == 'boss':
            from tasks.combat.boss_catch import boss_bar
            if boss_bar(self.device.image) is not None:
                return True
            return plane == spot.plane and here is not None and math.dist(here, spot.position) <= 45.0
        # A camp, of the farm (`fight`) or of the route of KiboCatch (`kibo`): FieldWorldGuard must not kill the kibo
        # that come at her there
        if spot.kind in ('fight', 'kibo') and plane == spot.plane and here is not None:
            if math.dist(here, spot.position) <= 22.0:
                return True
            # To the place outside of their alarm she comes no nearer, and they walk about
            stand = self.kibo_stand_next
            return stand is not None and math.dist(here, stand.camp) <= stand.metres + STAND_ENGAGED
        return False

    def handle_world_combat(self):
        if self._farm_engaged_target_boss():
            logger.info(f'Target {self._farm_target_name()} aggroed during approach, handing off to catch')
            self._farm_boss_engaged = True
            return False
        return super().handle_world_combat()

    def handle_walk_combat(self):
        if self._farm_engaged_target_boss():
            logger.info(f'Target {self._farm_target_name()} aggroed during walk, handing off to catch')
            self._farm_boss_engaged = True
            return False
        return super().handle_walk_combat()

    def farm_is_at_spot(self, spot):
        here = getattr(self.minimap, 'position', None)
        plane = getattr(self.minimap, 'plane', 0)
        if spot.kind != 'boss' and (stand := self.kibo_stand_here()) is not None:
            return plane == spot.plane and math.dist(stand.camp, spot.position) <= SAME_CAMP
        tol = AT_SPOT_METRES if spot.kind == 'boss' else AT_WILD_SPOT_METRES
        return plane == spot.plane and here is not None and math.dist(here, spot.position) <= tol

    def farm_reload_spot(self, spot):
        """
        Teleport away to reload the zone around `spot` (e.g. when a WorldBoss did not respawn while waiting
        in place inside its spawn zone).

        Returns:
            bool: True if a reload teleport succeeded
        """
        if not hasattr(self, 'teleport'):
            return False
        tp = spot.teleport
        if tp is not None and math.hypot(
            tp.landing[0] - spot.position[0], tp.landing[1] - spot.position[1]
        ) <= AT_SPOT_METRES:
            tp = None
        if tp is None and hasattr(self, 'world_teleports'):
            candidates = [
                t for t in self.world_teleports(spot.plane)
                if math.hypot(t.landing[0] - spot.position[0], t.landing[1] - spot.position[1]) > AT_SPOT_METRES
            ]
            if candidates:
                tp = min(
                    candidates,
                    key=lambda t: math.hypot(t.landing[0] - spot.position[0], t.landing[1] - spot.position[1]),
                )
        if tp is None:
            tp = spot.teleport
        if tp is None:
            return False
        logger.info(f'Reloading zone for {spot.detail} via teleport {tp.cn}')
        if not self.teleport(tp):
            return False
        if hasattr(self, 'map_init'):
            self.map_init(tp.arrival_plane, tp.landing)
        return True

    def kibo_stand_plan(self, plane, position, target=None):
        """
        Args:
            plane (int):
            position (tuple[float, float]): A camp
            target (RouteTarget | None): Of it, for the height of its ground

        Returns:
            Stand | None: Where she stands for it, None for a camp where nobody attacks by itself. For one high above
                the ground where it is in the picture, None and `kibo_no_stand` if there is no such place
        """
        self.kibo_stand = self.kibo_stand_next = None
        self.kibo_no_stand = False
        high = high_camp_at(plane, position)
        if high is None and not attackers_near(plane, position):
            return None
        here = self.minimap.position if self.minimap.plane == plane and not self.world_held else None
        if here is None or math.dist(here, position) > STAND_FROM_HERE:
            # She comes by a teleport, from the landing next to it
            near = [t.landing[:2] for t in self.world_teleports(plane)]
            here = min(near, key=lambda landing: math.dist(landing, position), default=here)
        if high is not None:
            return self._kibo_stand_high(plane, *high, here)
        stand = camp_stand(self.nav_walk(plane), plane, position, height=(getattr(target, 'height', None) or None),
                           start=here)
        if stand is None:
            logger.info(f'Kibo that attack by themselves at {position}, and no place outside of their alarm')
        else:
            logger.info(f'Kibo that attack by themselves at {position}: from {stand.position}, '
                        f'{stand.metres:.0f} m off')
        self.kibo_stand_next = stand
        return stand

    def _kibo_stand_high(self, plane, camp, height, start):
        """
        Args:
            plane (int):
            camp (tuple[float, float]): High above the ground
            height (float): Its own
            start (tuple[float, float] | None): Where she comes from

        Returns:
            Stand | None: See kibo_stand_plan()
        """
        stand = high_stand(self.nav_walk(plane), plane, camp, height, start=start,
                           landings=[t.landing[:2] for t in self.world_teleports(plane)])
        if stand is None:
            self.kibo_no_stand = True
            logger.info(f'这里的奇波在高处，周围没有能看到它的落脚点，不算空的 / '
                        f'The kibo at {camp} are up high and no place nearby shows them, that is no empty camp')
        else:
            logger.info(f'Kibo camp {camp} is {stand.rise:.0f} m above {stand.position}, {stand.metres:.0f} m off: '
                        f'looked at from there, {stand.up:.0f} degrees up')
        self.kibo_stand_next = stand
        return stand

    def farm_new_here(self, spot):
        """
        Returns:
            set[int]: KiboSpecies ids never caught that the collection wants at the stop and gives a card now
        """
        wants = set(getattr(spot, 'wants', ())) - self._farm_spared - self._farm_full
        record = self.kibo_catch_record() if wants else None
        return {s for s in wants if not record.count(s)}

    def farm_hidden_here(self, spot):
        """
        Returns:
            frozenset[int]: KiboSpecies ids never caught that may lie at the spot in disguise, see mimic.py. For the
                collection only, a farm goes for kibo it knows the look of
        """
        new = self.farm_new_here(spot)
        return mimics_at(spot.plane, spot.position) & new if new else frozenset()

    def _kibo_stand_hidden(self, spot, stand):
        """
        Args:
            spot (FarmSpot):
            stand (Stand | None): Of kibo_stand_plan(). Beside a camp up high she looks up at it from there; where some
                attack by themselves she stays outside of their alarm, and goes in as ever

        Returns:
            Stand | None: Where she stands for a camp whose kibo disguise themselves
        """
        if stand is not None:
            if stand.rise is not None:
                self.kibo_stand_next = stand = stand._replace(hidden=True)
            return stand
        here = self.minimap.position if self.minimap.plane == spot.plane and not self.world_held else None
        stand = mimic_stand(self.nav_walk(spot.plane), spot.plane, tuple(spot.position),
                            height=(getattr(spot.target, 'height', None) or None), start=here)
        if stand is not None:
            logger.info(f'这里的奇波会伪装 / The kibo at {spot.position} disguise themselves: from {stand.position}, '
                        f'{stand.metres:.0f} m off')
        self.kibo_stand_next = stand
        return stand

    def farm_hidden(self, spot, stand, card, reserve, throws, extra, look):
        """
        No plate at a camp whose kibo disguise themselves. Star-link is aimed at the lump, low over the ground ahead. If
        nothing is selected she walks over the place and past it, which may wake one, and looks round. She strikes none.
        Pictures of before and after are in log/hidden_camp.

        Args:
            spot (FarmSpot):
            stand (Stand): Where she is
            card (str), reserve (int), throws (int), extra (dict): For catch()
            look (dict): For kibo_look()

        Returns:
            tuple[str | None, float | None]: The result of catch() if something was selected, or of a special kibo in
                sight, else None; and the world bearing of a kibo that shows its plate now, else None

        Pages:
            in: page_main, at the stand
            out: page_main
        """
        self.farm_hidden_frame(spot, 'before')
        if special := self.farm_special_ahead():
            return special, None
        if self.is_special_here(census=False):
            # The sweep takes what is under the crosshair. A look all round finds its plate
            self.kibo_stand = None
            return None, self.kibo_look(**look)
        if self.collect_name_needed(spot):
            logger.info('[KiboHidden] nothing names a lump, and one that gets no card now lives here too: no star-link')
        else:
            self.kibo_sighted = {'hidden': True, 'bearing': stand.bearing, 'plate_y': 0}
            if stand.rise is not None:
                self.kibo_sighted['up'] = round(stand.up)
            res = self.farm_plain_catch(card=card, reserve=reserve, throws=throws, sweep=mimic_sweep, still=True,
                                        **extra)
            locked = self.kibo_seen or bool(self.throws_log)
            self.kibo_hidden_locked = any(row['panel'] is None for row in self.throws_log)
            self.kibo_sighted = None
            logger.info(f'[KiboHidden] star-link at the place from {stand.metres:.0f} m: {res}, '
                        f'{"locked" if locked else "no lock"}')
            if res != 'none' or locked:
                return res, None
        if stand.rise is not None or not self._kibo_hidden_past(stand, look):
            return None, None
        bearing = self.kibo_look(**look)
        self.farm_hidden_frame(spot, 'after')
        logger.info(f'[KiboHidden] walked over it and past: {"a plate" if bearing is not None else "no plate"}')
        return None, bearing

    def _kibo_hidden_past(self, stand, look):
        """
        Over the camp and past it, until a wanted plate shows.

        Returns:
            bool: If she went
        """
        self.kibo_stand = None
        if self.minimap.position is None:
            return False
        self._kibo_ahead = False
        self._kibo_into = look.get('wanted'), Timer(STAND_AHEAD_SECONDS).start()
        try:
            plane = self.minimap.plane
            for point in past_camp(self.nav_walk(plane), plane, stand):
                self._kibo_stand_goto(point, threshold=MIMIC_OVER, timeout=STAND_INTO_SECONDS,
                                      blocked_threshold=STAND_BLOCKED)
                if self._kibo_ahead:
                    break
        finally:
            self._kibo_into = None
        return True

    def farm_hidden_frame(self, spot, when):
        if self.device.image is not None:
            save_frame(self.device.image, 'hidden_camp',
                       '_'.join(map(str, (spot.plane, *map(round, spot.position), when))),
                       keep=HIDDEN_FRAMES_KEEP, quick=True)

    def farm_pack_follow(self, spot):
        """
        A look round that passed over one of the pack of a kibo never caught: the pack walked off, and the plates show
        from 10 m on only. Up to that one, for one more look. Live 12-28 two 粒扎德 stood at the edge of the wheat, the
        粒粒大王 of their pack not in sight, and the camp was booked as empty.

        Returns:
            bool: If she went
        """
        here = self.minimap.position
        missing = self.farm_new_here(spot)
        if here is None or not missing or attackers_near(spot.plane, here):
            return False
        mates = {s for camp in near_camps(spot.target, trial=self.kibo_trial) if missing & set(camp.species)
                 for s in camp.species} - missing
        rows = [(metres or PACK_METRES, bearing, kibo) for name, bearing, metres in self.kibo_passed
                if (kibo := KiboSpecies.find_ocr(name or '')) is not None and kibo.id in mates]
        if not rows:
            return False
        metres, bearing, kibo = min(rows, key=lambda row: row[0])
        far = max(metres - PACK_SHORT, 0.)
        point = (here[0] + far * math.sin(math.radians(bearing)), here[1] + far * math.cos(math.radians(bearing)))
        walk = self.nav_walk(spot.plane)
        if far < PACK_SHORT or walk is not None and not is_dry(walk, point):
            return False
        logger.info(f'[KiboPack] {kibo.cn} of its pack at {bearing:.0f}, up to it for one more look')
        self._kibo_stand_goto(point, threshold=PACK_SHORT, timeout=STAND_INTO_SECONDS, blocked_threshold=STAND_BLOCKED)
        return True

    def farm_name_read(self, name):
        """
        Args:
            name (str): As read off a plate

        Returns:
            KiboSpecies | None: Also with one glyph misread, if only one of those around has the others (萨角刺, live
                12-28: the wanted 蓝宝刺 lives beside 蓝角刺)
        """
        kibo = KiboSpecies.find_ocr(name) if name else None
        if kibo is not None or not name:
            return kibo
        near = [k for k in (KiboSpecies.instances[s] for s in self._farm_around) if any(
            len(text) == len(name) >= NAME_LEAST and sum(a != b for a, b in zip(text, name)) == 1
            for text in (k.cn, k.jp) if text)]
        return near[0] if len(near) == 1 else None

    def kibo_unsure(self):
        """
        Returns:
            bool: If nobody in sight tells nothing of the camp she came for: it is high above the ground, and she does
                not stand where it shows, or further away than the plates show, or the view did not turn up
        """
        stand = self.kibo_stand
        if self.kibo_no_stand or self.kibo_view_stuck:
            return True
        if stand is None or stand.rise is None:
            return False
        here = self.kibo_stand_here()
        return here is None or not stand.free or \
            math.hypot(math.dist(self.minimap.position, stand.camp), stand.rise) > PLATE_SHOWN + STAND_SLACK

    def _kibo_stand_goto(self, position, **kwargs):
        """
        A few metres at a camp whose kibo attack by themselves. What comes at her there is to be caught: the walk ends,
        it is not fought.
        """
        self._kibo_stand_walks = True
        try:
            self.goto(Waypoint(position, **kwargs))
        finally:
            self._kibo_stand_walks = False

    def kibo_stand_at(self, stand):
        """
        Arrived. A flight may land some metres past the place: back to it before they grow alert. Not beside a camp high
        above her, there the plates show from nearer as well.
        """
        self.kibo_stand = stand
        here = self.minimap.position
        if here is not None and stand.rise is None and math.dist(here, stand.camp) < stand.metres - STAND_SLACK:
            logger.info(f'{math.dist(here, stand.camp):.0f} m from the camp, back to {stand.position}')
            self._kibo_stand_goto(stand.position, threshold=2., timeout=STAND_BACK_SECONDS,
                                  blocked_threshold=STAND_BLOCKED)

    def nav_interrupts(self):
        checks = super().nav_interrupts()
        return checks if self._kibo_into is None else checks + [self.is_kibo_ahead]

    def is_kibo_ahead(self):
        """
        Returns:
            bool: If a wanted plate shows on the way into the camp
        """
        wanted, timer = self._kibo_into
        if not timer.reached():
            return False
        timer.reset()
        plates = self._kibo_plates_wanted(wanted)
        self._kibo_ahead = bool(plates)
        if plates:
            self._kibo_ahead_seen = self.minimap.result.camera, plates, self.device.image
        return self._kibo_ahead

    def kibo_stand_into(self, wanted=None):
        """
        From the place outside of their alarm into the camp, where she looks round. All 102 of these places are 16 m and
        more off and the plates show from PLATE_SHOWN on, so nothing is looked for there. The way ends as soon as a
        plate shows: that is a new `kibo_stand`, star-link reaches it from there and she has hardly been noticed. From
        that one on she goes all the way.

        Args:
            wanted (callable): See kibo_look()

        Returns:
            bool: If she went
        """
        stand, here = self.kibo_stand, self.minimap.position
        if stand is not None and stand.rise is not None:
            # Below it there is only the ground
            return False
        self.kibo_stand = None
        if stand is None or here is None or math.dist(here, stand.camp) > stand.metres + STAND_GONE \
                or self.is_special_here(census=False):
            return False
        logger.info(f'Into the camp, {math.dist(here, stand.camp):.0f} m')
        self._kibo_ahead = False
        if stand is self.kibo_stand_next:
            self._kibo_into = wanted, Timer(STAND_AHEAD_SECONDS).start()
        try:
            self._kibo_stand_goto(stand.camp, threshold=self.STOP_THRESHOLD, timeout=STAND_INTO_SECONDS)
        finally:
            self._kibo_into = None
        here = self.minimap.position
        if self._kibo_ahead and here is not None:
            metres = math.dist(here, stand.camp)
            logger.info(f'A kibo in sight {metres:.0f} m from the camp, no step nearer')
            self.kibo_stand = stand._replace(position=tuple(here[:2]), metres=metres)
        return True

    def kibo_stand_here(self):
        """
        Returns:
            Stand | None: The one she stands at, None if she is not there
        """
        stand = self.kibo_stand
        here = self.minimap.position if stand is not None else None
        if here is None or math.dist(here, stand.position) > AT_WILD_SPOT_METRES:
            return None
        return stand

    def kibo_stand_log(self, result):
        """
        What a star-link from outside of the alarm came to: 12 to 16 m were known from eight visits only (12-25)

        Args:
            result (str): What catch() returned
        """
        stand = self.kibo_stand_here()
        if stand is None:
            return
        throws = [(throw['rate'], throw['result']) for throw in self.throws_log]
        up = f', {stand.up:.0f} degrees up' if stand.rise is not None else ''
        logger.info(f'[KiboStand] {math.dist(self.minimap.position, stand.camp):.0f} m from the camp {stand.camp}{up}: '
                    f'{result}, {"locked" if self.kibo_seen or throws else "no lock"}, throws {throws}')

    def farm_goto_spot(self, spot):
        """
        Navigate to `spot` unless already standing within arrival tolerance on the same map.

        Returns:
            bool: True if arrived at `spot` (or engaged target boss/camp during approach). False without a step if
                `kibo_no_stand`
        """
        self.farm_near_only = self.kibo_no_stand = False
        if not self.world_held and spot.key != self._farm_boss_short and self.farm_is_at_spot(spot):
            if self.kibo_stand is not None and math.dist(self.kibo_stand.camp, spot.position) > SAME_CAMP:
                # Of the camp before, a look here must not lead into that one
                self.kibo_stand = None
            return True
        stand = self.kibo_stand_plan(spot.plane, spot.position, spot.target) if spot.kind != 'boss' else None
        if self.kibo_no_stand:
            return False
        if self.farm_hidden_here(spot):
            stand = self._kibo_stand_hidden(spot, stand)
        if spot.kind == 'boss' and self.is_in_main():
            # Out on the walk up to it, the own kibo attacks before she has read what stands there
            self.kibo_follower_away()
        threshold = BOSS_METRES if spot.kind == 'boss' else self.STOP_THRESHOLD
        height = (
            (getattr(spot.boss, 'height', None) or None)
            if spot.boss is not None
            else (getattr(spot.target, 'height', None) or None)
        )
        self._farm_target_spot = spot if spot.kind in ('boss', 'fight') else None
        self._farm_boss_engaged = False
        try:
            if stand is not None:
                if self.kibo_goto(spot.plane, stand.position, threshold=threshold, height=stand.height):
                    self.kibo_stand_at(stand)
                    return True
                if self._farm_boss_engaged:
                    # They came at her on the way
                    self.kibo_stand = stand
                    return True
                logger.info('Not at the place to stand')
                if stand.rise is not None:
                    # Under the camp nobody shows
                    return False
            # A way that was given up to the one is no better to the other, 16 m on
            arrived = not (stand is not None and self.walk_given_up) and self.kibo_goto(
                spot.plane, spot.position, threshold=threshold, height=height)
            if not arrived and self.walk_given_up and spot.kind != 'boss' and self.minimap.plane == spot.plane \
                    and self.minimap.position is not None \
                    and math.dist(self.minimap.position, spot.position) <= NEAR_METRES:
                logger.info(f'Near enough to look for {spot.detail}')
                self.farm_near_only = True
                return True
            arrived = arrived or self._farm_boss_engaged
            if spot.kind == 'boss':
                self._farm_boss_short = None if arrived else spot.key
                if not arrived and self.farm_boss_near(spot):
                    self.farm_near_only = arrived = True
            return arrived
        finally:
            self._farm_target_spot = None
            self._farm_boss_engaged = False

    def farm_boss_near(self, spot):
        """
        No way led to the boss, the ways round and over included. It may still come from where she stands: 12-07
        03:41 the lock-on brought 炎晶甲 from 11.2 m.

        Returns:
            bool: If it is worth the look
        """
        here = self.minimap.position
        if spot.kind != 'boss' or self.world_held or self.minimap.plane != spot.plane or here is None:
            return False
        metres = math.dist(here, spot.position)
        if metres > self.STOP_BLOCKED or self.special_elite_at(spot.plane, spot.position):
            return False
        logger.info(f'No way nearer to {spot.detail} than {metres:.1f} m, a look from here')
        return True

    def route_blocked(self, stop, blocked):
        spot = self._farm_target_spot
        if getattr(spot, 'kind', '') == 'boss' and tuple(stop.position) == tuple(spot.position):
            return min(blocked, BOSS_METRES)
        return super().route_blocked(stop, blocked)

    def farm_shiny_found(self, status, name, screenshot='', fighting=False):
        """
        A special kibo met by the farm: recorded (config/<config>.kibo_shiny.json), counted in the run and on the
        dashboard, sent by OnePush when it is set up.

        Args:
            status (str): 'seen' (on its plate or boss bar), 'caught', 'left' (a boss the farm does not attack)
            name (str): Its name as read
            screenshot (str): A UID-masked capture
            fighting (bool): True when it is a boss weakened and caught on purpose (ShinyBossAction 'catch')
        """
        from module.notify import notify_shiny
        from tasks.combat.boss_catch import mask_and_save_boss_screenshot
        from tasks.kibo.shiny import ShinyRecord
        if not screenshot and getattr(self.device, 'image', None) is not None:
            screenshot = mask_and_save_boss_screenshot(self.device.image, prefix=f'shiny_{status}')
        plane = getattr(self.minimap, 'plane', 0) or 0
        position = getattr(self.minimap, 'position', None)
        stats = self._farm_stats
        if stats is not None:
            stats.shiny(status, name)
        record = ShinyRecord.for_config(self.config)
        record.add(status, name, plane=plane, position=position, screenshot=screenshot)
        record.save()
        plane_obj = MapPlane.find(plane) if plane else None
        actions = {
            'seen': ('星结中，只用星结卡收服，绝不攻击', 'catching it with cards, never attacked',
                     'ステラカードで捕獲中です。攻撃は一切しません'),
            'caught': ('已用星结卡收服', 'caught with a star-link card', 'ステラカードで捕獲しました'),
            'left': ('头目需要削血才能收服，已零攻击离开，等你上线处理',
                     'this one can only be caught weakened: left without an attack, it waits for you',
                     'HP を減らさないと捕獲できないため、攻撃せずに離れました。ご自身で対応してください'),
        }
        if fighting:
            actions['seen'] = ('正在打残并用星结卡收服', 'weakening it to catch with star-link cards',
                               'HP を削ってステラカードで捕まえます')
        notify_shiny(
            self.config,
            label=name,
            plane=plane_obj.cn if plane_obj is not None else '',
            position=position,
            action=actions.get(status, status),
            screenshot=screenshot,
        )
        if status == 'caught':
            with self.config.batch_set():
                self.config.KiboShinyCaught.add()
        elif status in ('seen', 'left'):
            self.config.KiboShinySeen.add()

    def farm_wild_spot(self, spot, card='cheapest', reserve=5, max_throws=5, goal=None, pack=False):
        """
        Catch one kibo at a camp. Every kibo here is caught by star-link, nothing is attacked. One whose plate names a
        special kibo gets no card of the farm, see farm_special_spot().

        The kibo is found by its plate (the butterflies of the 雾叶密林 camps carry the plate icon like the walking
        kibo, live 12-20), approached and aimed at under its plate. Without a plate in sight, an aggroed kibo shows
        an HP bar instead: locked on and swept for. Neither: the spot is empty, left at once (a look around takes
        ~8 s, the old blind sweep of an empty camp 40-130 s).

        Args:
            goal (int): Star-link catches wanted of a species: kibo whose plate names one that has them are passed
                over, and no card goes on one whose lock panel shows them. None to catch any
            pack (bool): If one was caught here just now: a short look, see kibo_look(). One that fights her is left,
                star-link mode mostly stays shut for it. The first look of the collection does try it, with star-link
                only: the way here was longer than the 10 s of a button that does nothing

        Returns:
            str: 'caught', 'no_card', 'card_unreadable', 'box_full', 'none', 'missed', 'refused', 'full' (see goal),
                'special' if a special kibo was left here, 'strong' if it is too strong for the team (the collection)

        Pages:
            in: page_main, at the spot
            out: page_main
        """
        from tasks.combat.field import FIGHT_LOCKON
        from tasks.kibo.catch import wild_fly_sweep
        from tasks.kibo.kibo import KIBO_FAR_Y
        from tasks.kibo.plate import guard_plates, has_label, plate_level
        from tasks.kibo.shiny import is_rare_name, is_shiny_name, plate_name
        from tasks.kibo.special_plate import special_fight_plates

        self.kibo_follower_away()
        kind = (spot.plane, spot.species.id if spot.species is not None else 0)
        card_min = (self._farm_card_min or {}).get(kind, 0)
        extra = {}
        if card == 'cheapest' and card_min > 0:
            extra['card_min_index'] = card_min

        throws = max_throws
        throw_card = card
        look = {}
        if goal is not None:
            extra['goal'] = goal
            extra['throws_more'] = COLLECT_THROWS_MORE
            if self._farm_spared:
                extra['spared'] = self._farm_spared
            self._farm_around = species_around(spot.target, trial=self.kibo_trial) | set(getattr(spot, 'members', ()))
            look['wanted'] = lambda p: self.collect_plate_wanted(p, goal)
            if (left := self.collect_elite_left(spot)) is not None:
                extra['used_most'] = left
        if pack:
            look['pack'] = True
        self.kibo_spot_unnamed = self.kibo_spot_sighted = self.kibo_spot_bar = False
        bearing = self.kibo_look(**look)
        tried = None
        if goal is not None and bearing is None and not pack and self.kibo_bar_bearing is None:
            stand = self.kibo_stand_here()
            if stand is not None and stand.hidden:
                if self.kibo_team and not self.kibo_beatable(spot.target):
                    return 'strong'
                if self.kibo_team and card == 'cheapest' and not card_min:
                    extra['level'] = self.kibo_level
                tried, bearing = self.farm_hidden(
                    spot, stand, card, reserve, throws, {**extra, 'others': True}, look)
                extra.pop('level', None)
            elif self.farm_pack_follow(spot):
                bearing = self.kibo_look(**look)
        self.kibo_spot_sighted = bearing is not None
        if tried is not None:
            res = tried
        elif bearing is not None:
            plate = self.kibo_sighted_plate
            name = plate_name(self.device.image, plate) if plate is not None else ''
            if name:
                logger.attr('KiboPlateName', name)
            if word := plate is not None and self.kibo_sighted_word:
                name = 'SPECIAL'
            if word or is_shiny_name(name) or is_rare_name(name):
                return self.farm_special_spot(name, bearing, word=word)
            if goal is not None and self.kibo_team and not self.kibo_beatable(spot.target, plate):
                return 'strong'
            plate_y = self.kibo_sighted['plate_y'] if self.kibo_sighted else 0
            seen = self.farm_name_read(name) if goal is not None else None
            if seen is not None:
                extra['wanted'] = seen
                extra['theirs'] = self.farm_neighbours(spot, seen)
                self.kibo_elite_seen |= seen.id in self.farm_elites(spot) & self.farm_new_here(spot)
            elif goal is not None and self.collect_name_needed(spot):
                logger.info('[KiboCollect] its name was not read, and one that gets no card now lives here too')
                self.kibo_spot_unnamed = True
                return 'none'
            if goal is not None and self.farm_others(spot):
                extra['others'] = True
                extra['elite'] = self.farm_elite_new(spot)
            species = seen or spot.species
            flying = species is not None and species.id in FLYING_SPECIES
            if flying:
                # Standing at the spot already: face it, star-link aims at its plate from here. The card it has is
                # thrown: stepping up to a stronger one lets go of the lock, a hovering kibo is gone by the next aim
                # (live 12-20: 小浮蝶 locked at 29 %, cancelled for a better card, not found again)
                extra['sweep'] = wild_fly_sweep
                extra['step_up'] = False
                if card == 'cheapest':
                    # A white / green card locks a camp butterfly at 29-41 %, two hits of 37 / 41 % broke free (live
                    # 12-20); a blue one at 97-100 %
                    throw_card = FLYING_CARD
            elif card == 'cheapest' and not card_min and plate is not None:
                # With a digit lost on the plate the tables know better, see kibo_beatable()
                extra['level'] = self.kibo_level if goal is not None and self.kibo_team else plate_level(
                    self.device.image, plate)
            far = plate_y < KIBO_FAR_Y and not flying
            steps = self.kibo_approach(bearing, far=far, plate_y=plate_y)
            if self.kibo_sighted is not None:
                self.kibo_sighted['runs'] = steps
            up = (self.kibo_sighted or {}).get('up')
            if flying and up is None and not [
                    p for p in guard_plates(self.device.screenshot()) if has_label(self.device.image, p)]:
                # It flew on while the character turned: once more where it is now
                bearing = self.kibo_look(**look)
                if bearing is None:
                    return 'none'
                self.kibo_approach(bearing, far=False)
            if self._kibo_spot_has_aggro_bar():
                if self.is_special_here():
                    # The sweep takes what is under the crosshair, and a bar has no name. No turn: she faces it, on her
                    # way it may have moved from where the look had it
                    return self.farm_special_spot('SPECIAL', None)
                # It came at the character: its plate gave way to an HP bar
                self.field_tap(FIGHT_LOCKON)
                extra.update(sweep=wild_fly_sweep, use_plates=False)
            res = self.farm_plain_catch(card=throw_card, reserve=reserve, throws=throws, **extra)
            if res == 'no_card' and throw_card != card:
                logger.info(f'No {throw_card} card above the reserve, the {card} one')
                res = self.farm_plain_catch(card=card, reserve=reserve, throws=throws, **extra)
            if res == 'full' and seen is not None:
                # The next look passes it over. Its number was not read as its own, so it is not written down
                self._farm_full |= {seen.id}
            elif self.aim_beside and res != 'caught' and seen is not None:
                self._farm_beside |= {seen.id}
        elif pack and self.kibo_bar_bearing is not None:
            # A bar has no name: a special kibo is up to its own settings
            return self.farm_special_spot('SPECIAL', self.kibo_bar_bearing) if self.is_special_here() else 'none'
        elif (bar := self._kibo_spot_has_aggro_bar() or goal is not None and self.kibo_bar_bearing is not None) or (
                spot.species is not None and spot.species.id in PLATELESS_SPECIES):
            self.kibo_sighted = None
            at = None
            if goal is not None and bar:
                # It attacked before she looked: a camp that is there. Live 12-25 10:44 and 10:54, bats at both of
                # their stops, their bars in the second view, and the camps were booked as empty
                self.kibo_spot_bar = True
                at = self.kibo_bar_bearing
            if at is not None:
                # Turned to before the look for a special one: that shows on the screen it stands on
                self.joystick.camera_rest()
                self.camera_set(at, threshold=10)
                self.device.screenshot()
            if self.is_special_here(census=bar) or bar and special_fight_plates(
                    self.device.image, self._kibo_spot_bars()):
                # What comes at her has no name, and the sweep takes what is under the crosshair
                return self.farm_special_spot('SPECIAL', at)
            if goal is not None and self.kibo_team and not self.kibo_beatable(spot.target):
                return 'strong'
            if goal is not None and self.collect_name_needed(spot):
                logger.info('[KiboCollect] nothing names it, and one that gets no card now lives here too')
                self.kibo_spot_unnamed = True
                return 'none'
            if goal is not None and self.kibo_team and card == 'cheapest' and not card_min:
                # By the tables: 钻山蜥 of level 48 had 0.7 % with a green card on three visits, twice it was gone
                # before the blue one was in hand
                extra['level'] = self.kibo_level
            if goal is not None and self.farm_others(spot):
                extra['others'] = True
                extra['elite'] = self.farm_elite_new(spot)
            if self._kibo_spot_has_aggro_bar():
                self.field_tap(FIGHT_LOCKON)
            res = self.farm_plain_catch(card=card, reserve=reserve, throws=throws, sweep=wild_fly_sweep,
                                        use_plates=False, **extra)
        else:
            return 'none'
        self.kibo_held(res)
        if card == 'cheapest' and self._farm_card_min is not None:
            self._farm_card_min[kind] = max(card_min, self.last_card_min_index)
        if res == 'caught':
            name = getattr(self, 'caught_name', '') or ''
            if is_shiny_name(name) or is_rare_name(name):
                self.farm_shiny_found('caught', name)
        return res

    def farm_others(self, spot):
        """
        Returns:
            bool: If one never caught that gets a card lives at the stop, beside another one that has its catches: a
                lock on that one tells nothing of the first
        """
        return bool(self.farm_new_here(spot)) and any(map(self.kibo_catch_record().count, self._farm_around))

    def farm_elite_new(self, spot):
        """
        Returns:
            bool: If elites live at the stop, all of species never caught that get a card: the bar of an elite is then
                over one of those
        """
        elites = self.farm_elites(spot)
        return bool(elites) and elites <= self.farm_new_here(spot)

    def farm_elites(self, spot):
        """
        Returns:
            set[int]: KiboSpecies ids of the elites that live at the stop
        """
        return {member[0] for species in self._farm_around
                for fight in camp_fights(KiboSource.instances.get(species), trial=self.kibo_trial)
                if fight.plane == spot.plane and math.dist((fight.x, fight.z), spot.position) <= FIGHT_MERGE_METRES
                for member in PACKS.get(fight.group, ()) if member[2]}

    def farm_neighbours(self, spot, species):
        """
        Returns:
            set[int] | None: Star-link catches of all other species around the stop, None if one was never read. With a
                card used up here before that nothing was told of, each may have one more
        """
        record = self.kibo_catch_record()
        # `wants` has lost those that are too strong for the team
        there = species_around(spot.target, trial=self.kibo_trial) | set(getattr(spot, 'members', ()))
        numbers = {record.count(s) for s in there if s != species.id}
        if None in numbers:
            return None
        return one_more(numbers) if getattr(spot, 'key', None) in self._farm_used else numbers

    def kibo_card_slipped(self, species, rate):
        # Its own number is read from its codex page after the run. At 100 % it was caught, nobody goes there before
        if species is not None and rate >= 99:
            self._farm_full |= {species.id}
        elif species is not None:
            self._farm_beside |= {species.id}

    def farm_special_spot(self, name, bearing, word=False):
        """
        A plate at a spot of the farm or the hunt names a special kibo, a 珍迹 one too. What happens is up to the
        SpecialKibo settings of the player, as on every walk: the choice for its kind, the cards, how many and how many
        stay, and an aim that throws at nothing beside it. Up to 0.4.25 the farm threw up to 30 of its own cheapest
        cards, whatever the choice was, and the hunt those of its own up to 0.4.28, both at a 珍迹 one up to 0.4.60.

        Args:
            name (str): As read off the plate
            bearing (float | None): World bearing of the plate, None if it has none in sight
            word (bool): If the word SPECIAL was read, see special_plate_spot()

        Returns:
            str: 'missed' if it is caught or gone, another kibo may stand here; 'special' if it was left

        Pages:
            in: page_main
            out: page_main, on foot
        """
        from tasks.kibo.shiny import is_rare_name, is_shiny_name
        rare = not word and is_rare_name(name) and not is_shiny_name(name)
        if rare and self.is_special_hidden():
            # The only kind that may be weakened: not while a fight hides whether it has the marker of a 星彩 one
            from tasks.combat.field import SpecialNamed
            named = self.field_special_sure(SpecialNamed(name, False, bearing))
            if named is None:
                return 'special'
            name, bearing, word, rare = named.name, named.bearing, named.word, not named.word
        if not rare and is_special_left(self.minimap.plane, self.minimap.position):
            # As special_plate_spot() asks, before it counts as one more seen
            logger.info(f'Special kibo on the plate: {name}, left a while ago')
            return 'special'
        logger.warning(f'Special kibo on the plate: {name}, SpecialKibo decides')
        if self._farm_stats is not None:
            self._farm_stats.shiny('seen', name)
        plane, place = self.minimap.plane, self.minimap.position
        end = self.special_plate_spot(name, bearing, word=word)
        if end == 'gone' and (word or is_shiny_name(name)):
            # No proof without a marker, it may stand behind a rock: its plate starts no other search for a while
            self.special_plate_gone(plane, place)
        return 'special' if end == 'left' else 'missed'

    def farm_special_ahead(self):
        """
        Before a card for an ordinary kibo: a special one that shows here by its marker, its figure on the minimap or
        the word SPECIAL, on two looks as on every walk, is what the visit is about (handle_special_marker()). So is
        one that a walk or a scan saw for one look near here.

        Returns:
            str: '' if none does, else what became of it, as farm_special_spot()

        Pages:
            in: page_main
            out: page_main
        """
        self.device.screenshot()
        # Whenever the last look was
        self._special_time = self._special_plate_time = 0.
        if self.special_look_now() is None and not self.is_special_waiting():
            return ''
        logger.warning('A special kibo is in sight, no card for the ordinary one')
        return self.farm_special_sight()

    def is_special_waiting(self):
        """
        Returns:
            bool: If a look near here saw a special kibo and nobody went to it yet: one that was confirmed, a fight or a
                turn may hide it since, or one seen for one look only
        """
        sight, here = self.special_sight, self.minimap.position
        if sight is not None and not sight.left and sight.plane == self.minimap.plane and (
                None in (sight.here, here) or math.dist(sight.here, here) <= LEFT_METRES):
            return True
        return self.is_special_once()

    def farm_special_sight(self):
        """
        What a look saw is what the visit is about (handle_special_marker()).

        Returns:
            str: 'missed' if it is caught or gone, 'special' if it was left, as farm_special_spot()

        Pages:
            in: page_main
            out: page_main
        """
        self.control_release()
        plane, place = self.minimap.plane, self.minimap.position
        word = self.special_sight is not None and isinstance(self.special_sight.marker, SpecialPlate)
        if word and self.is_special_plate_gone():
            # As special_plate_spot(): it was searched for a while ago. A marker is gone to all the same
            logger.info('The word SPECIAL, searched for here a while ago')
            self.special_sight = None
            return 'special'
        self._special_ended = ''
        over = self.handle_special_marker()
        if over and word and self._special_ended != 'caught':
            self.special_plate_gone(plane, place)
        return 'missed' if over else 'special'

    def farm_plain_catch(self, **kwargs):
        """
        catch() of an ordinary kibo. With a special one in sight, before it or while the cards fly, no more card goes to
        the ordinary one, and the special one is up to its own settings.

        Returns:
            str: As catch(), or 'missed' / 'special' as farm_special_spot()

        Pages:
            in: page_main, at the kibo
            out: page_main
        """
        if special := self.farm_special_ahead():
            # What the last catch() left is not of this kibo
            self.kibo_seen = self.aim_beside = False
            self.throws_log = []
            return special
        self.catch_plain, self.catch_special = True, False
        try:
            result = self.catch(**kwargs)
        finally:
            self.catch_plain = False
        if not self.catch_special:
            return result
        # Its marker leads to it, a word alone does not
        special = self.farm_special_ahead() or self.farm_special_spot('SPECIAL', None, word=True)
        return result if result == 'caught' else special

    def farm_plain_names(self, spot):
        """
        Returns:
            tuple[str, ...]: CN and JP names of the plain kibo a spot of the farm may hold (its evolution family)
        """
        names = []
        for sp in species_family(spot.species, include_family=True) if spot.species is not None else ():
            names += [n for n in (sp.cn, sp.jp) if n]
        return tuple(names)

    def farm_plates_plain(self, names):
        """
        Every kibo plate on this screenshot reads as a plain kibo of `names` (shiny.name_is_plain: name and glyph
        width) without the word SPECIAL above it, and there is at least one.

        Returns:
            list[KiboPlate] | None: The plates, None if a plate is not surely plain or there is none.
                `_farm_plate_special` is (plate, name) of one of a special kibo then, else None. `_farm_plate_hidden` is
                the one plate that is not read, if something of the HUD or the edge of the picture is over it
        """
        from tasks.kibo.plate import plate_scale
        from tasks.kibo.shiny import name_is_plain, plate_name, plate_name_width, plate_word
        image, self._farm_plate_special, self._farm_plate_hidden = self.device.image, None, None
        plates = self.farm_kill_plates()
        if not plates:
            return None
        for plate in plates:
            if self.kibo_is_special(plate):
                self._farm_plate_special = plate, plate.name or plate_name(image, plate)
                logger.warning(f'Plate {plate} of a special kibo: {self._farm_plate_special[1]!r}')
                self.kibo_unread_at = time.time()
                return None
        # Until every one of them is read
        before, self.kibo_unread_at = self.kibo_unread_at, time.time()
        unread = []
        for plate in plates:
            name = plate_name(image, plate)
            width = plate_name_width(image, plate)
            if not name_is_plain(name, width, names):
                logger.info(f'Plate {plate} not surely plain: {name!r} {width}px')
            elif plate_word(image, plate):
                logger.info(f'Plate {plate} not surely plain: something is or may be written above it')
            else:
                continue
            unread.append(plate)
            if len(unread) > 1 or not is_plate_covered(plate.icon, plate_scale(image, plate) or plate.scale,
                                                       image.shape):
                return None
        if unread:
            self._farm_plate_hidden, = unread
            return None
        self.kibo_unread_at = before
        return plates

    def farm_plates_look(self, names):
        """
        farm_plates_plain() before the first strike. A plate behind a button or cut by the edge of the picture is not
        read there, and that says nothing about its kibo: the view is turned to it, once in a visit, and everything is
        read again. The button is never taken for a clean place. Any other doubt stays one.

        Returns:
            list[KiboPlate] | None: As farm_plates_plain(), of the new view after a turn
        """
        unread_at = self.kibo_unread_at
        plates, hidden = self.farm_plates_plain(names), self._farm_plate_hidden
        if hidden is None or self._farm_uncovered:
            return plates
        from tasks.kibo.plate import plate_scale
        self._farm_uncovered, start = True, time.time()
        hidden = replace(hidden, scale=plate_scale(self.device.image, hidden) or hidden.scale)
        plates, result = self._farm_uncover(hidden, names)
        if plates is not None:
            # Nothing else was unread. What the looks before this visit did not read is older than KIBO_QUIET
            self.kibo_unread_at = unread_at
        took = time.time() - start
        self._farm_uncovers = *self._farm_uncovers, (took, plates is not None)
        logger.attr('KiboUncover', f'{hidden.icon}, size {hidden.scale:.2f}: {result}, {took:.1f}s. In this run '
                                   f'{len(self._farm_uncovers)}, plain {sum(plain for _, plain in self._farm_uncovers)}'
                                   f', {sum(seconds for seconds, _ in self._farm_uncovers):.0f}s')
        return plates

    def _farm_uncover(self, hidden, names):
        """
        Args:
            hidden (KiboPlate): Of this screenshot, with its size

        Returns:
            tuple[list[KiboPlate] | None, str]: The plates of the new view if every one is plain and the hidden one
                surely one of them, else None. And why, for the log
        """
        degree = plate_turn(hidden.icon[0], hidden.scale, OPEN_X)
        if (is_plate_kept_up(hidden.icon, hidden.scale, OPEN_X)
                or plate_after(*hidden.icon, hidden.scale, degree) is None):
            return None, 'no turn helps'
        beside = [plate for plate in self.farm_kill_plates() if plate.icon != hidden.icon]
        start, watch = time.time(), self.joystick.look

        def watched():
            # A marker shows before the view rests
            if watch is not None:
                watch()
            self.special_look(interval=0., fight=True)

        self.joystick.look = watched
        try:
            turn = self.joystick.camera_turn_rest(degree)
        finally:
            self.joystick.look = watch
            # Where it points is read anew by the walk
            self.map_camera = None
        if not turn.seen:
            return None, 'the turn did not come'
        self.device.screenshot()
        first, held = self.farm_plates_plain(names), self._farm_uncover_held(start)
        if first is None or held:
            return None, held or self._farm_uncover_unread()
        # The word SPECIAL comes a moment after its plate, and the turn brought plates that were not in the picture
        for _ in self.loop(timeout=Timer(WORD_SECONDS)):
            self.special_look(interval=0., fight=True)
            if held := self._farm_uncover_held(start):
                return None, held
        self.device.screenshot()
        self.special_look(interval=0., fight=True)
        if held := self._farm_uncover_held(start):
            return None, held
        plates = self.farm_plates_plain(names)
        if plates is None:
            return None, self._farm_uncover_unread()
        return self._farm_uncover_found(hidden, beside, turn.degrees, first, plates)

    def _farm_uncover_held(self, since):
        """
        Returns:
            str: What ends the look at the turned view at once: a sign of a special kibo, farm_kill_unsure() goes to it,
                or a fight. '' if nothing does
        """
        if self.field_marker_sign(since):
            self.special_look_now()
            return 'a sign of a special kibo'
        return 'a fight' if self.is_special_hidden() else ''

    def _farm_uncover_unread(self):
        if self._farm_plate_special is not None:
            return 'the plate of a special kibo'
        return 'still covered' if self._farm_plate_hidden is not None else 'not every plate is plain, or there is none'

    def _farm_uncover_found(self, hidden, beside, degree, first, plates):
        """
        Args:
            hidden (KiboPlate): Before the turn
            beside (list[KiboPlate]): The others before the turn
            degree (float): She was turned by
            first (list[KiboPlate]): The plain ones when the view stood
            plates (list[KiboPlate]): Those WORD_SECONDS later

        Returns:
            tuple[list[KiboPlate] | None, str]: See _farm_uncover()
        """
        from tasks.combat.field import KIBO_PLATE_PERSIST_PX, NAME_AGAIN_SIZE
        from tasks.kibo.plate import PLATE_READ_MOST, plate_scale
        sizes = {plate.icon: plate_scale(self.device.image, plate) or plate.scale for plate in plates}
        if max(sizes.values()) > PLATE_READ_MOST:
            return None, f'a plate of size {max(sizes.values()):.2f}, how a special one reads there is not known'
        if any(all(math.dist(plate.icon, other.icon) > KIBO_PLATE_PERSIST_PX for other in first) for plate in plates):
            return None, 'another plate came'
        place = plate_after(*hidden.icon, hidden.scale, degree)
        near = [icon for icon in sizes if place is not None and math.dist(icon, place) <= UNCOVER_PX]
        if len(near) != 1:
            return None, f'{len(near)} plates where it should be, {place}'
        icon, = near
        off = math.dist(icon, place)
        others = [plate_after(*plate.icon, plate.scale, degree) for plate in beside]
        if any(other is not None and math.dist(icon, other) <= off for other in others):
            return None, 'the plate there may be the one that was beside it'
        size = plate_size_after(hidden.icon[0], hidden.scale, degree)
        if not 1 / NAME_AGAIN_SIZE <= sizes[icon] / size <= NAME_AGAIN_SIZE:
            return None, f'the plate there has size {sizes[icon]:.2f}, not {size:.2f}'
        return plates, f'plain, turned {degree:.0f} degrees, {off:.0f} px off'

    def farm_kill_plates(self):
        """
        Returns:
            list[KiboPlate]: Every plate that has a word in whether something is struck: also at the edges of the
                picture and at its very top, where a tall kibo right beside her has it, cut off or not
        """
        from tasks.combat.field import KIBO_START_AREA
        from tasks.kibo.plate import guard_levels, guard_plates, has_label
        image = self.device.image
        plates = [plate for plate in guard_plates(image) if has_label(image, plate)]
        return plates + guard_levels(image, area=KIBO_START_AREA, known=plates)

    def farm_kill_missed(self, known, names):
        """
        Before every strike, on the picture it was chosen on: a plate that farm_kill_plates() overlooked has to read
        plain like the others (farm_plates_plain()). One of a special kibo is what this visit is about from here on
        (farm_special_spot()), in the fight too as with a marker there, and nothing is thrown at the plain one.

        Args:
            known (list[KiboPlate]): farm_kill_plates() of this screenshot
            names (tuple[str, ...]): farm_plain_names()

        Returns:
            str: '' if every one does. One that does is not told to anybody: its bar is not that of the kibo that was
                read. Else what farm_kill_plain() returns: 'unsure', nothing is struck for KIBO_QUIET then, or for a
                special one what became of it, 'missed' or 'special'
        """
        from tasks.kibo.shiny import (
            is_rare_name, is_shiny_name, name_is_plain, plate_name, plate_name_width, plate_word)

        def reads(image, plate):
            name, word = plate_name(image, plate), plate_word(image, plate)
            if word == 'special' or is_shiny_name(name) or is_rare_name(name):
                return name, 'special'
            return name, word or ('' if name_is_plain(name, plate_name_width(image, plate), names) else 'name')

        held = self.field_missed_look(known, reads)
        if not held:
            return ''
        self.kibo_unread_at = time.time()
        return self.farm_kill_special(*self._field_missed_special) if held == 'special' else 'unsure'

    def farm_kill_special(self, plate, name):
        """
        A plate on this screenshot tells a special kibo: that is what the visit is about, nothing is struck and no card
        goes to the plain one.

        Returns:
            str: What became of it, 'missed' or 'special', see farm_special_spot()
        """
        return self.farm_special_named(self.field_special_named(plate, name))

    def farm_special_named(self, named):
        """
        A special kibo beside the plain one of the hunt, by its plate: it is what the visit is about from here on

        Args:
            named (SpecialNamed):

        Returns:
            str: As farm_special_spot(), 'special' too if its name was not read again
        """
        named = self.field_special_sure(named)
        if named is None:
            return 'special'
        # The lock on the plain one holds the view
        self.kibo_lock_off()
        return self.farm_special_spot(named.name, named.bearing, word=named.word)

    def farm_kill_unsure(self):
        """
        Returns:
            str: What farm_kill_plain() returns when a look does not allow a strike: 'unsure', or what became of a
                special kibo that a plate or a marker of it told
        """
        special, self._farm_plate_special = self._farm_plate_special, None
        if special is not None:
            return self.farm_kill_special(*special)
        return self.farm_special_sight() if self.is_special_waiting() else 'unsure'

    def farm_kill_plain(self, spot):
        """
        Shiny hunt: clear a plain kibo of a camp by attacks, its respawn may be a special one. Two checks, each one
        vetoes: every plate in sight reads plain (name and glyph width), and no special kibo of the big map
        (census, farm_special_look) is within 40 m; both on two screenshots in a row before the first attack and on
        every screenshot of the bout. Basic attacks only (skills and ultimates reach the kibo around); a second kibo
        coming into the fight stops them too. Anything not sure is left to star-link, and so is every species whose
        闪光 variant has no name of its own (shiny.FLASH_NAMED).

        Nothing is struck for KIBO_QUIET seconds after a plate that was not read, here or on the look round, nor without
        a scan from the mount that saw nothing special (special_clear_scan). On a client whose marker nobody saw yet
        there is no such scan. All of that means a card, not a wait. A kibo whose plate no picture showed is not known.
        Only for a plate behind a button or at the edge the view is turned once first (farm_plates_look()).

        Returns:
            str: 'killed', 'unsure' (nothing attacked, or attacks stopped), or what became of a special kibo that a
                plate or the scan told, 'missed' or 'special' (farm_special_spot())

        Pages:
            in: page_main, facing a kibo of the spot
            out: page_main
        """
        from tasks.combat.enemy import enemy_bars
        from tasks.combat.field import FIGHT_LOCKON

        from tasks.kibo.shiny import PROOF_ORDINARY, enemy_proof

        names = self.farm_plain_names(spot)
        if not names:
            return 'unsure'
        family = [s.id for s in species_family(spot.species)] if spot.species is not None else ()
        if enemy_proof(name=names[0], species=family) != PROOF_ORDINARY:
            # Whatever SpecialKibo.Unproven says: a hunt has the cards for what is not proven. That the plates read
            # one of these names is checked twice below
            return 'unsure'
        self.device.screenshot()
        self._farm_plate_special, self._farm_uncovered = None, False
        if not self.farm_kill_allowed(names):
            # The scan from the mount too: it sees one farther away than she does on foot
            return self.farm_kill_unsure()
        # She was on the mount meanwhile, and what stands here may have walked
        self.device.screenshot()
        first = self.farm_plates_look(names)
        if first is None or self.farm_special_near():
            return self.farm_kill_unsure()
        self.device.screenshot()
        turned = self._farm_uncovered
        second = self.farm_plates_look(names)
        if second is not None and self._farm_uncovered is not turned:
            # Both looks are at the same view
            first = second
            self.device.screenshot()
            second = self.farm_plates_plain(names)
        if second is None or len(second) != len(first) or self.farm_special_near():
            return self.farm_kill_unsure()
        if held := self.farm_kill_missed(second, names):
            return held
        logger.info(f'Plain kibo confirmed on two frames: {second}, clearing by basic attacks')
        self.field_tap(FIGHT_LOCKON)
        limit = Timer(KILL_SECONDS).start()
        quiet = Timer(2, count=4)
        attack = Timer(KILL_ATTACK_INTERVAL)
        # Where the plates were on the last look without a bar, when that was, and (x, y, when) of its bar
        shown, read, known = [plate.icon for plate in second], time.time(), None
        try:
            for _ in self.loop():
                if limit.reached():
                    logger.info('Kibo not cleared in time, left to star-link')
                    return 'unsure'
                if self.farm_special_near():
                    return self.farm_kill_unsure()
                image, now = self.device.image, time.time()
                plates = self.farm_kill_plates()
                if plates and self.farm_plates_plain(names) is None:
                    logger.warning('A plate not surely plain in the fight, attacks stop')
                    return self.farm_kill_unsure()
                # Those beside her too, half under the minimap
                bars = enemy_bars(image, near=True)
                if len(bars) > 1:
                    logger.warning('A second kibo joined the fight, attacks stop')
                    return 'unsure'
                if bars:
                    x, y = bars[0].x, bars[0].y
                    before, at = ([known[:2]], known[2]) if known else (shown, read)
                    off = min((math.dist(place, (x, y)) for place in before), default=math.inf)
                    logger.info(f'Bar at {x}, {y}, {off:.0f} px from {"itself" if known else "a plate"} '
                                f'{now - at:.1f}s ago, {len(plates)} of {len(shown)} plates')
                    # With every plate still up it is the bar of one beside it that no look showed
                    if (off > KILL_BAR_PX or now - at > KILL_BAR_SECONDS
                            or not known and len(plates) >= len(shown)):
                        logger.warning('Not surely the bar of the kibo that was read, attacks stop')
                        return 'unsure'
                    known = x, y, now
                elif plates:
                    # Calm again, or not hit yet
                    shown, read, known = [plate.icon for plate in plates], now, None
                if not plates and not bars:
                    quiet.start()
                    if quiet.reached():
                        logger.info('Kibo cleared')
                        return 'killed'
                    continue
                quiet.clear()
                if not attack.reached():
                    continue
                if held := self.farm_kill_missed(plates, names):
                    logger.warning('A plate was overlooked in the fight, attacks stop')
                    return held
                if not self.is_picture_late():
                    self.field_attack(taps=1)
                    attack.reset()
        finally:
            self.control_release()

    def farm_kill_allowed(self, names):
        """
        The checks before the two looks at its plate, the quick ones first.

        Returns:
            bool: If something may be struck here at all
        """
        from tasks.combat.field import KIBO_QUIET
        if time.time() - self.kibo_unread_at < KIBO_QUIET:
            logger.info('A plate was not read a moment ago, no attack')
            return False
        if self.farm_plates_look(names) is None or self.farm_special_near():
            return False
        if self.is_special_here(census=False):
            # One in sight, one that was left here, or one that was gone in the catch without a proof
            logger.info('A special kibo is or was near, no attack')
            return False
        if game_lang() not in SCAN_CLIENTS:
            return False
        # One from before the last fight, or from 30 m away, does not tell what is next to her now
        before, self._special_clear = self._special_clear, None
        clear = self.special_clear_scan()
        if clear:
            # It counts for this kibo alone
            self._special_clear = before
        else:
            logger.info('No scan from the mount that saw nothing special, no attack')
        return clear

    def farm_special_near(self):
        """
        Returns:
            bool: If a special kibo of the big map (census) is within 40 m: the second veto of the shiny hunt
        """
        special = self.field_special_kibo()
        if special is not None:
            logger.warning(f'Special kibo of the big map near {special}: no attack')
            return True
        return False

    def farm_special_look(self, plane):
        """
        The big map at the farm: the markers the server puts near special kibo (星异 / 星耀 / 星彩闪烁点, 珍迹奇波) in
        view go into the census, each new one recorded. The shiny hunt does this after each teleport, before any
        attack.

        Pages:
            in: Any
            out: page_main
        """
        from tasks.map.keywords import MapPlane
        from tasks.stroll.census import CENSUS_MERGE, KIBO_KINDS, Census
        plane_obj = MapPlane.find(plane)
        if plane_obj is None or not self.bigmap_plane_set(plane_obj):
            self.ui_goto_main()
            return
        census = Census(ConfigFile(self.config, 'census'))
        since = time.time() - 86400
        for marker in self.bigmap_markers():
            kind = KIBO_KINDS.get(marker.kind.id) if marker.kind is not None else None
            if kind is None or marker.position is None:
                continue
            if census.near(plane, marker.position, (kind,), CENSUS_MERGE, since=since) is None:
                self.farm_shiny_found('seen', f'{marker.kind.cn} ({marker.position[0]:.0f}, {marker.position[1]:.0f})')
            census.add(plane, kind, marker.position)
        census.save()
        self.ui_goto_main()

    def farm_hunt_spot(self, spot, card='cheapest', reserve=5, max_throws=5):
        """
        Shiny-hunt visit of a camp: a plain kibo is cleared by attacks (farm_kill_plain), a special one or one not
        surely plain is caught by star-link (farm_wild_spot).

        Returns:
            str: 'killed', or what farm_wild_spot() returns
        """
        from tasks.kibo.kibo import KIBO_FAR_Y
        from tasks.kibo.shiny import plate_name
        if not self._farm_special_at or self._farm_synced_at > self._farm_special_at:
            # What the last teleport showed: special kibo markers into the census before any attack
            self.farm_special_look(spot.plane)
            self._farm_special_at = time.time()
        self.kibo_follower_away()
        # What flies above her cannot be hit
        bearing = self.kibo_look(above=False)
        if bearing is None:
            return 'none'
        plate = self.kibo_sighted_plate
        if plate is not None and self.kibo_is_special(plate):
            word = self.kibo_sighted_word
            name = 'SPECIAL' if word else plate.name or plate_name(self.device.image, plate)
            return self.farm_special_spot(name, bearing, word=word)
        plate_y = self.kibo_sighted['plate_y'] if self.kibo_sighted else 0
        flying = spot.species is not None and spot.species.id in FLYING_SPECIES
        self.kibo_approach(bearing, far=plate_y < KIBO_FAR_Y and not flying, plate_y=plate_y)
        # One the codex lacks is worth more than its respawn
        new = self.kibo_sighted_plate is not None and self.kibo_is_new(self.kibo_sighted_plate)
        result = 'unsure' if new else self.farm_kill_plain(spot)
        if result in ('killed', 'missed', 'special'):
            # With a special one beside it no card goes to the plain one
            return result
        return self.farm_wild_spot(spot, card=card, reserve=reserve, max_throws=max_throws)

    def farm_marker(self, sight):
        """
        React to a special kibo at a boss of the route (the player's setting, SpecialKibo).

        Args:
            sight (SpecialSight | None):

        Returns:
            bool: If the farm may fight here: none is near, or it is caught or gone
        """
        if sight is None:
            return True
        self.control_release()
        if self.handle_special_marker():
            return True
        logger.warning('A special kibo stays near this boss, no fight here for a while')
        return False

    def farm_boss_spot(self, spot, boss_card, boss_reserve, max_throws, shiny_action):
        """
        Returns:
            BossCatchOutcome:
        """
        def on_shiny(name, screenshot=''):
            status = 'seen' if shiny_action in ('starlink_only', 'catch') else 'left'
            self.farm_shiny_found(status, name, screenshot=screenshot, fighting=shiny_action == 'catch')

        outcome = self.boss_weaken_and_catch(
            spot.boss, card=boss_card, reserve=boss_reserve, max_throws=max_throws, shiny_action=shiny_action,
            on_shiny=on_shiny,
        )
        if outcome.told and self._farm_stats is not None:
            self._farm_stats.shiny('caught' if outcome.status == 'caught' else 'seen', outcome.shiny_name)
        elif outcome.status == 'caught' and outcome.shiny_name:
            self.farm_shiny_found('caught', outcome.shiny_name, screenshot=outcome.screenshot)
        return outcome

    def _farm_select(self, state, spots_list, now_ts, blocked, cur_plane, cur_pos, spot_value):
        """
        The next spot: the best ready one that shows its kibo without a teleport; a teleport is made for a batch of
        respawns at once, not for each (live 12-20: one per camp, 13 teleports in 30 min).

        Returns:
            tuple[FarmSpot | None, float]: The spot and the seconds until it is ready
        """
        pace = self.kibo_pace()
        batch = state.reload_batch(spots_list, now_ts, blocked)
        unsynced = {s.key for s in spots_list if state.needs_reload(s)}
        spot, wait = select_next_farm_spot(
            spots_list, state.ready, now_ts, blocked=set(blocked) | unsynced, current_plane=cur_plane,
            current_pos=cur_pos, value=spot_value, pace=pace)
        if batch and (spot is None or wait > 0):
            spot, wait = select_next_farm_spot(
                batch, state.ready, now_ts, blocked=blocked, current_plane=cur_plane, current_pos=cur_pos,
                value=spot_value, pace=pace)
        elif spot is None or wait > RELOAD_PATIENCE:
            spot, wait = select_next_farm_spot(
                spots_list, state.ready, now_ts, blocked=blocked, current_plane=cur_plane, current_pos=cur_pos,
                value=spot_value, pace=pace)
        return spot, wait

    def kibo_farm(
        self,
        species_spec,
        count=10,
        method='auto',
        family=True,
        card='cheapest',
        card_reserve=5,
        boss_card='boss',
        boss_reserve=5,
        max_throws=5,
        shiny_action='abort',
        max_wait=MAX_RESPAWN_WAIT,
        now_fn=time.time,
        sleep_fn=None,
        boss_id=0,
        action='catch',
    ):
        """
        Farm a species (or its evolution family) round its spots: the world boss, the camps.

        The spots respawn on their own clocks (boss 60 s after a clear, at most BOSS_DAILY_LIMIT clears a day;
        camps 600 s), kept in FarmState so a run that ends
        or restarts goes on with the same clocks. The next spot is the ready one nearest to the character
        (select_next_farm_spot); when none is ready the farm waits for the first one up to `max_wait`, beyond
        that the run ends and `self.kibo_farm_next` says when to come back.

        Returns:
            int: Kibo caught in this call
        """
        logger.hr(f'Kibo farm: {species_spec} ({method}, family={family}, target={count})', level=2)
        self.kibo_card_unreadable = False
        self.kibo_farm_next = None
        self.kibo_farm_closed = False
        if sleep_fn is None:
            def _wait_screenshots(seconds: float):
                from alasio.base.timer import Timer
                wait_timer = Timer(max(float(seconds), 0.0)).start()
                while not wait_timer.reached():
                    self.device.screenshot()

            sleep_fn = _wait_screenshots

        locked = set(getattr(self, 'teleport_locked', ()))
        if not getattr(self.config, 'is_template_config', False):
            from tasks.map.world.teleports import TeleportRecord
            locked |= {t.id for t in TeleportRecord.for_config(self.config.config_name).teleports()}
        spots_list = resolve_farm_spots(
            species_spec,
            include_family=family,
            method=method,
            locked=locked,
            boss_id=boss_id,
            trial=first_trial_load(self.config),
        )
        if not spots_list:
            logger.warning(f'No reachable farm spots found for {species_spec!r} (method={method})')
            if not boss_id:
                farm_nowhere(species_spec, include_family=family)
            return 0
        spots_list = CampStory.for_config(self.config).open(spots_list)
        if not spots_list:
            self.kibo_farm_closed = True
            return 0
        logger.info(f'Farm spots ({len(spots_list)}): {[s.detail for s in spots_list[:8]]}')

        if self.kibo_log is None and not getattr(self.config, 'is_template_config', False):
            from tasks.kibo.target import KiboSpotLog
            self.kibo_log = KiboSpotLog.for_config(self.config)
        self.kibo_no_card = False
        self.kibo_boss_no_card = False
        self.kibo_box_full = False
        if action == 'catch' and kibo_room_kept(self.config):
            # The others of the family would only end the run
            first = set() if kibo_room_special(self.config) else first_catches(
                self.config, {s.species.id for s in spots_list})
            spots_list = [s for s in spots_list if s.species.id in first]
            if not spots_list:
                self.kibo_box_full = True
                return 0
        self._farm_card_min = {}
        state = self.kibo_farm_state()
        stats = self._farm_stats = FarmStats(start=now_fn())
        self._farm_uncovers = ()

        has_wild = any(s.kind != 'boss' for s in spots_list)
        blocked = set(state.unreachable)
        now_ts = now_fn()
        boss_daily = self.kibo_boss_daily(now=now_ts)

        def block_bosses(reason):
            logger.warning(f'{reason}, boss spots left out')
            for s in spots_list:
                if s.kind == 'boss':
                    blocked.add(s.key)

        for s in spots_list:
            if s.kind == 'boss' and self.field_must_leave(boss=s.boss):
                self.field_unproven_log(f'刷种路线上的头目 {s.boss.cn}', f'Boss {s.boss.cn} of the farm route')
                blocked.add(s.key)
        for s in spots_list:
            if s.kind == 'boss' and s.boss is not None and boss_daily.is_exhausted(s.boss.id, now=now_ts):
                blocked.add(s.key)
                logger.info(f'{s.detail} cleared {boss_daily.count(s.boss.id, now=now_ts)} times today '
                            f'(limit {BOSS_DAILY_LIMIT}), left out')

        def boss_cards_out():
            """
            Returns:
                bool: If the farm has to stop (no other spots to farm)
            """
            self.kibo_boss_no_card = True
            if method == 'auto' and has_wild:
                block_bosses(f'Boss cards down to the reserve {boss_reserve}')
                return False
            logger.warning(f'No {boss_card} cards left above BossCardReserve {boss_reserve}')
            self.kibo_no_card = True
            return True

        stock = self.kibo_card_stock()
        if any(s.kind == 'boss' and s.key not in blocked for s in spots_list):
            if not boss_card_choice(stock_record=stock, reserve=boss_reserve, card=boss_card)[0]:
                if boss_cards_out():
                    return 0

        boss_failures = 0
        wild_failures = 0
        # Per spot, how many times in a row its kibo knocked her out of star-link mode
        knocks = {}
        last_plane = 0
        last_pos = None
        stay = None
        first = state.first_sweep(spots_list, blocked)
        if first:
            # Everything respawned at 04:00 with 5x the odds of a special kibo: each spot once, the best first
            logger.info(f'Kibo farm: first sweep since the 04:00 refresh, {len(first)} spots')

        def spot_value(spot, travel):
            cost = travel + VISIT_SECONDS.get(spot.kind, 25.) + (RELOAD_SECONDS if state.needs_reload(spot) else 0.)
            worth = BOSS_WORTH if spot.kind == 'boss' else 1.
            return state.chance(spot) * worth / max(cost, 1.)

        def plan_pick(done, plane, here):
            ready = [s for s in spots_list if s.key not in blocked | done and state.ready.get(s.key, 0.) <= now_ts]
            return select_next_farm_spot(ready, {}, now_ts, current_plane=plane, current_pos=here, value=spot_value,
                                         pace=self.kibo_pace())[0]

        log_plan(plan_pick, spot_value, state.chance, getattr(self.minimap, 'plane', 0),
                 getattr(self.minimap, 'position', None), self.kibo_pace())

        while stats.caught < count:
            now_ts = now_fn()
            if turn_stopped(self.config):
                break
            if time_up(self.kibo_farm_deadline):
                logger.info('Kibo farm: time is up')
                break
            cur_plane = getattr(self.minimap, 'plane', 0) or last_plane
            cur_pos = getattr(self.minimap, 'position', None)
            if cur_pos is None and cur_plane == last_plane:
                cur_pos = last_pos
            state.synced = max(state.synced, self._farm_synced_at)
            if stay is not None:
                # A camp of several kibo: the next one of it, right here
                spot, wait, stay = stay, 0., None
            else:
                spot, wait = self._farm_select(state, spots_list, now_ts, blocked, cur_plane, cur_pos, spot_value)
            if spot is None:
                logger.warning('No farm spot left today (boss limit, special kibo, no cards)')
                break
            # The bosses whose number of the game is wanted on the way, see BossCountMixin
            bosses = [spot.boss] if spot.kind == 'boss' and spot.boss is not None else []
            if bosses and (BOSS_LOOK_SECONDS <= wait <= max_wait
                           or boss_daily.is_exhausted(spot.boss.id, now=now_ts)):
                # She waits here anyway, or our own kills say it is used up: the game has the last word
                if not self.boss_left_today(spot.boss, boss_daily, now=now_ts):
                    blocked.add(spot.key)
                    logger.info(f'{spot.detail} has no fight left today, left out until 04:00')
                    continue
            if wait > max_wait:
                self.kibo_farm_next = now_ts + wait
                logger.info(f'Next spot {spot.detail} is ready in {wait:.0f}s, the run ends here')
                break
            if wait > 0:
                logger.info(f'Waiting {wait:.0f}s for {spot.detail}')
                target_ts = now_ts + wait
                while True:
                    rem = target_ts - now_fn()
                    if rem <= 0 or turn_stopped(self.config):
                        break
                    self.device.stuck_record_clear()
                    sleep_fn(min(rem, 10.0))
                stats.wait_s += wait
                if turn_stopped(self.config):
                    break

            if spot.kind == 'boss' and self.special_elite_at(spot.plane, spot.position):
                # No way leads there. Its fights of today are not lost, the special one may be caught in between
                state.ready[spot.key] = now_fn() + LEFT_SECONDS
                stats.visit(spot, 'special')
                continue

            t0 = now_fn()
            try:
                with self.boss_count_on_way(bosses, lambda: boss_daily, now_fn=now_fn):
                    if state.needs_reload(spot):
                        due = sum(1 for s in spots_list if s.key not in blocked and state.needs_reload(s)
                                  and state.ready.get(s.key, 0.) <= now_fn())
                        logger.info(f'{due} spots respawned since the last teleport, out and back first')
                        if self.farm_reload_spot(spot):
                            state.synced = max(now_fn(), self._farm_synced_at)
                    arrived = self.farm_goto_spot(spot)
            except BossUsedUp:
                blocked.add(spot.key)
                continue
            finally:
                stats.travel_s += now_fn() - t0
            if not arrived and spot.kind == 'boss' and self.special_elite_at(spot.plane, spot.position):
                # Seen on this way
                state.ready[spot.key] = now_fn() + LEFT_SECONDS
                stats.visit(spot, 'special')
                continue
            if self.kibo_no_stand and spot.kind != 'boss':
                blocked.add(spot.key)
                stats.visit(spot, 'unseen')
                continue
            if not arrived:
                state.ready[spot.key] = now_fn() + 300.0
                if self.walk_given_up or spot.kind == 'boss':
                    state.walk_given_up(spot, now_fn())
                    blocked |= state.unreachable
                    state.save()
                stats.visit(spot, 'unreachable')
                if spot.kind == 'boss':
                    boss_failures += 1
                    if boss_failures >= self.BOSS_FAILURES_IN_ROW:
                        block_bosses('Boss not reached several times in a row')
                else:
                    wild_failures += 1
                    if wild_failures >= self.FAILURES_IN_ROW:
                        logger.warning('Too many spots not reached in a row, wild spots left out')
                        for s in spots_list:
                            if s.kind != 'boss':
                                blocked.add(s.key)
                continue
            last_plane, last_pos = spot.plane, spot.position

            t0 = now_fn()
            if spot.kind == 'boss':
                if not self.farm_marker(self.special_look_now()):
                    state.ready[spot.key] = now_fn() + LEFT_SECONDS
                    stats.visit(spot, 'special')
                    continue
                outcome = self.farm_boss_spot(spot, boss_card, boss_reserve, max_throws, shiny_action)
                # The respawn counts from here, the look falls into the wait for it
                now_ts = now_fn()
                stats.fight_s += now_ts - t0
                if outcome.status == 'refused':
                    # It goes on hitting her: away first, the look below takes up to 20 s
                    self.field_retreat()
                # The fight hid the marker of a special kibo near
                safe = self.farm_marker(self.special_after_fight())
                status = outcome.status
                if status == 'none' and self.farm_near_only:
                    status = 'unreachable'
                stats.visit(spot, status)
                if status in BOSS_SEEN:
                    state.absent.pop(spot.key, None)
                if status != 'unreachable':
                    state.given_up.pop(spot.key, None)
                if status in ('caught', 'died'):
                    boss_failures = 0
                    state.boss_cleared(spot, now_ts)
                    if spot.boss is not None:
                        cleared = boss_daily.add(spot.boss.id, now=now_ts)
                        boss_daily.save()
                        if cleared >= BOSS_DAILY_LIMIT:
                            # Asked once more before the next visit
                            self.boss_count_forget(spot.boss)
                            logger.info(f'{spot.detail} cleared {cleared} times today')
                    if status == 'caught':
                        stats.caught += 1
                        stats.boss_caught += 1
                        self.kibo_caught_add(spot.target)
                        stock = self.kibo_card_stock()
                        if (stats.caught < count
                                and not boss_card_choice(stock_record=stock, reserve=boss_reserve, card=boss_card)[0]
                                and boss_cards_out()):
                            break
                    else:
                        stats.boss_died += 1
                elif status == 'no_boss_cards':
                    if boss_cards_out():
                        break
                elif status == 'card_unreadable':
                    self.kibo_card_unreadable = True
                    break
                elif status == 'box_full':
                    self.kibo_box_full = True
                    logger.warning('奇波小屋没有空位可用，停止星结（不会自动放生）')
                    break
                elif status in ('shiny', 'unproven'):
                    # Left alone, never attacked; it stays until the 04:00 reset or the player catches it. Or it may be
                    # one: not again in this run
                    blocked.add(spot.key)
                elif status == 'retreat':
                    logger.warning('Team HP low at the boss, boss spots left out')
                    block_bosses('Team HP low at the boss')
                elif status == 'none':
                    # Not seen is not used up: the game is asked before the next visit, or its clears of today tell
                    if spot.boss is not None:
                        self.boss_count_forget(spot.boss)
                    retry = state.boss_absent(spot, now_ts)
                    cleared = boss_daily.count(spot.boss.id, now=now_ts) if spot.boss is not None else 0
                    logger.info(f'{spot.detail} not seen, {cleared} of {BOSS_DAILY_LIMIT} clears today, the next look '
                                f'in {retry // 60} min')
                elif status == 'unreachable':
                    logger.info(f'{spot.detail} not reached, whether it is there is not known')
                    state.walk_given_up(spot, now_fn())
                    blocked |= state.unreachable
                    boss_failures += 1
                    if boss_failures >= self.BOSS_FAILURES_IN_ROW:
                        block_bosses('Boss not reached several times in a row')
                else:
                    # Escaped, missed, refused, timeout: the boss may still be up and aggroed
                    if hasattr(self, 'field_retreat') and status != 'refused':
                        self.field_retreat()
                    # From here: the way out can take longer, and a run of one visit would begin a second one
                    state.ready[spot.key] = now_fn() + 15
                    boss_failures += 1
                    if boss_failures >= self.BOSS_FAILURES_IN_ROW:
                        block_bosses('Boss not caught several times in a row')
                if not safe:
                    state.ready[spot.key] = max(state.ready.get(spot.key, 0.), now_fn() + LEFT_SECONDS)
            else:
                before = self.knocked_out = knocks.get(spot.key, 0)
                self.aim_late = False
                if action == 'hunt':
                    res = self.farm_hunt_spot(spot, card=card, reserve=card_reserve, max_throws=max_throws)
                else:
                    res = self.farm_wild_spot(spot, card=card, reserve=card_reserve, max_throws=max_throws)
                stats.catch_s += now_fn() - t0
                stats.visit(spot, res)
                knocks[spot.key] = self.knocked_out
                if res == 'none' and self.knocked_out > before:
                    # Not empty: she was hit before a card flew
                    res = 'missed'
                elif res == 'none' and self.aim_late:
                    # Neither empty nor there, it was not looked at in time: again soon
                    logger.info(f'[KiboFarmVisit] {spot.detail}: the picture was late, that tells nothing')
                    res = 'late'
                near_only = self.farm_near_only and res == 'none'
                if res == 'special':
                    # Left as the player set it: no fight and no other throw around it for a while
                    state.ready[spot.key] = now_fn() + LEFT_SECONDS
                    state.save()
                    continue
                if res in ('none', 'caught', 'missed', 'killed') and not near_only and not (
                        res == 'none' and self.kibo_unsure()):
                    state.learn(spot, res != 'none')
                now_ts = now_fn()
                if res == 'killed':
                    # Plain, cleared by attacks: its respawn may hold a special one
                    stats.killed += 1
                    wild_failures = 0
                    state.wait_kibo(spot, now_ts)
                    state.cleared[spot.key] = now_ts
                elif res == 'caught':
                    stats.caught += self.caught_times
                    wild_failures = 0
                    self.kibo_caught_add(spot.target, self.caught_times)
                    # A camp of several kibo: stay for the next one, the visit after the last finds it empty
                    state.wait_kibo(spot, now_ts)
                    state.cleared[spot.key] = now_ts
                    if spot.kind == 'fight' and int(getattr(spot.target, 'item_id', 1) or 1) > 1:
                        stay = spot
                elif near_only:
                    state.walk_given_up(spot, now_ts)
                    blocked |= state.unreachable
                elif res == 'none':
                    if spot.key in state.cleared and spot.back(state.cleared[spot.key]) > now_ts:
                        # Emptied by the farm itself: back when it respawns
                        state.wait_respawn(spot, spot.back(state.cleared.pop(spot.key)))
                    else:
                        # Emptied by someone else at an unknown time, or not up today
                        state.cleared.pop(spot.key, None)
                        # (live 12-20: back after half the clock, 21 of 26 visits found the same camps empty)
                        state.camp_absent(spot, now_ts)
                        wild_failures += 1
                elif res == 'missed':
                    # A kibo is there and got away from the throws: again soon
                    state.wait_kibo(spot, now_ts + MISSED_RETRY_SECONDS)
                    if knocks[spot.key] >= KNOCK_OUTS:
                        logger.warning(f'Knocked out {knocks[spot.key]} times in a row at {spot.detail}, '
                                       f'left until it respawns')
                        state.wait_respawn(spot, spot.back(now_ts))
                        knocks[spot.key] = 0
                elif res in KIBO_OVER:
                    # The one there stays as it is, the next one may have another level or place
                    state.wait_respawn(spot, spot.back(now_ts))
                elif res == 'no_card':
                    self.kibo_no_card = True
                    break
                elif res == 'card_unreadable':
                    self.kibo_card_unreadable = True
                    break
                elif res == 'box_full':
                    self.kibo_box_full = True
                    logger.warning('奇波小屋没有空位可用，停止星结（不会自动放生）')
                    break
                else:
                    state.wait_kibo(spot, now_ts + MISSED_RETRY_SECONDS)
                if wild_failures >= self.FAILURES_IN_ROW:
                    logger.warning('Too many empty spots in a row, wild spots left out')
                    for s in spots_list:
                        if s.kind != 'boss':
                            blocked.add(s.key)
            state.save()
            stats.log(now_fn())

        if wild_failures >= self.FAILURES_IN_ROW and self.kibo_farm_next is None:
            # The spots ran dry for now: back when some had time to respawn
            self.kibo_farm_next = now_fn() + FARM_EMPTY_PAUSE
        state.save()
        stats.log(now_fn(), final=True)
        stats.dashboard(self.config, now_fn())
        if self.kibo_follower_was_out:
            self.ui_goto_main()
            self.follower_set(True)
        return stats.caught
