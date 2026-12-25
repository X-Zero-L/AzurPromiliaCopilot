"""
Loader for extra open-world exploration and respawning harvest coordinates distilled from
AzurPromiliaData (`assets/map/explore_extra.json`):
- `reborn_egg_targets(plane)`: 98 respawning wild Kibo Egg nests (world_reborn_pos groups 1501 & 1502)
- `reborn_chest_targets(plane)`: 97 daily-respawning Silver Chest / Mimic spots (groups 1007..1012, 1020..1023)
- `scenic_targets(plane)`: 18 Scenic Photo Points (`景观点`, explore.json exploreType=4)
- `facility_targets(plane)`: 35 World Exploration Facilities (`建造增效设施`, explore.json exploreType=2)
- `boss_targets(plane)`: 27 Open-World Bosses (`强敌挑战` / `头目挑战`, explore.json exploreType=3 & 8)
- `puzzle_spawner_meta(spawner_id)`: element attribute & blueprint metadata for map puzzles
"""
import json
import math
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Optional

from tasks.map.keywords import MapPlane, MapRegion
from tasks.map.route.record import WILD_EGG_CYCLE
from tasks.map.route.target import RouteTarget

EXTRA_PATH = Path(__file__).resolve().parents[3] / 'assets' / 'map' / 'explore_extra.json'
# Offset synthetic object IDs for world_reborn_pos entries so they never collide with worldmap_* IDs
REBORN_EGG_ID_BASE = 9_100_000
REBORN_CHEST_ID_BASE = 9_200_000
BOSS_ID_BASE = 9_300_000
BOSS_CHEST_ID_BASE = 9_600_000


def _pid(plane) -> int:
    return MapPlane.find(plane).id


@lru_cache(maxsize=1)
def load_explore_extra(path: Path = EXTRA_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding='utf-8'))


def reborn_egg_targets(plane) -> list[RouteTarget]:
    """
    Respawning wild Kibo Egg spawn nests on `plane` from `world_reborn_pos.json`
    (Group 1501: 51 spots on 新芽山谷, 20 active per 3-day cycle; Group 1502: 47 spots on 弗利斯城邦, 30 active).
    The group is filled anew every three days at 04:00 (rebornCycle 3|3|4), taken nests and empty ones alike.
    """
    pid = _pid(plane)
    rows = load_explore_extra().get('reborn_eggs', {}).get(str(pid), ())
    out = []
    for x, z, y, rid, gid in rows:
        out.append(RouteTarget(
            position=(float(x), float(z)),
            kind='kibo_egg',
            object_id=REBORN_EGG_ID_BASE + int(rid),
            spawner=550001 if pid == 100000 else 550018,
            plane=pid,
            height=float(y),
            region=int(gid),
            reborn=WILD_EGG_CYCLE,
        ))
    return out


@lru_cache(maxsize=1)
def reborn_fill() -> dict:
    """
    Share of the spots of a respawn group that are filled at a time (world_reborn_group rebornQuantity), 1 where the
    group fills all of them.

    Returns:
        dict[int, float]: Group id -> 0..1, e.g. 20 of 51 nests of 新芽山谷
    """
    extra = load_explore_extra()
    planes = [rows for kind in ('reborn_eggs', 'reborn_chests') for rows in extra[kind].values()]
    spots = Counter(row[4] for rows in planes for row in rows)
    return {gid: min(extra['groups'][str(gid)]['quantity'] / count, 1.) or 1. for gid, count in spots.items()}


@lru_cache(maxsize=1)
def _chest_groups() -> dict:
    """Object id of a daily chest spot -> its respawn group"""
    return {REBORN_CHEST_ID_BASE + int(row[3]): int(row[4])
            for rows in load_explore_extra()['reborn_chests'].values() for row in rows}


def chest_fill(target) -> float:
    """
    Returns:
        float: Share of the days a chest is there: the filled share of the group of a daily spot, 1 for any other chest
    """
    return reborn_fill().get(_chest_groups().get(target.object_id), 1.)


def chest_group(target) -> tuple[int, list[RouteTarget]]:
    """
    Returns:
        tuple[int, list[RouteTarget]]: Chests the server places a day in the group of a daily spot, and the spots of
            the group; (0, []) for any other chest
    """
    groups = _chest_groups()
    gid = groups.get(target.object_id)
    if gid is None:
        return 0, []
    spots = [t for t in reborn_chest_targets(target.plane) if groups[t.object_id] == gid]
    return load_explore_extra()['groups'][str(gid)]['quantity'], spots


def snap_egg_height(plane, position: tuple[float, float], radius: float = 15.0) -> float:
    """
    Match a dynamic bigmap Kibo Egg marker `(x, z)` to its nearest known 3D nest height `y`
    in `reborn_eggs`, returning `0.0` when no known nest lies within `radius` metres.
    """
    pid = _pid(plane)
    rows = load_explore_extra().get('reborn_eggs', {}).get(str(pid), ())
    best_d = radius
    best_y = 0.0
    for x, z, y, _rid, _gid in rows:
        d = math.hypot(position[0] - x, position[1] - z)
        if d <= best_d:
            best_d = d
            best_y = float(y)
    return best_y


def reborn_chest_targets(plane) -> list[RouteTarget]:
    """
    Daily-respawning Silver Chest / Mimic spots on `plane` (`world_reborn_pos.json`
    groups 1007..1012, 1020..1023; `reborn='2'` daily 04:00 reset).
    """
    pid = _pid(plane)
    rows = load_explore_extra().get('reborn_chests', {}).get(str(pid), ())
    out = []
    for x, z, y, rid, _group in rows:
        # A respawn group can cross several region boundaries, particularly in Fris.
        region = MapRegion.at(pid, x, z)
        out.append(RouteTarget(
            position=(float(x), float(z)),
            kind='chest',
            object_id=REBORN_CHEST_ID_BASE + int(rid),
            spawner=50060 if pid != 101000 else 50062,
            plane=pid,
            height=float(y),
            region=region.id if region else 0,
            reborn='2',
        ))
    return out


def scenic_targets(plane) -> list[RouteTarget]:
    """
    Scenic Photo Points (`景观点`, explore.json exploreType=4, 10 EXP each):
    10 on 新芽山谷 (100000) and 8 on 弗利斯城邦 (101000). Never respawn (`reborn=''`).
    """
    pid = _pid(plane)
    rows = load_explore_extra().get('scenic', {}).get(str(pid), ())
    out = []
    for x, z, y, oid, explore_id, area_id in rows:
        out.append(RouteTarget(
            position=(float(x), float(z)),
            kind='scenic',
            object_id=int(oid),
            spawner=6040000,
            plane=pid,
            height=float(y),
            region=int(area_id),
            ref=int(explore_id),
            reborn='',
        ))
    return out


def facility_targets(plane) -> list[RouteTarget]:
    """
    World Exploration Facilities (`建造增效设施`, explore.json exploreType=2, 15 EXP each):
    19 on 新芽山谷 (100000) and 16 on 弗利斯城邦 (101000). Never respawn (`reborn=''`).
    """
    pid = _pid(plane)
    rows = load_explore_extra().get('facilities', {}).get(str(pid), ())
    out = []
    for x, z, y, oid, explore_id, area_id, spawner_id, _cid, _gid, _mat in rows:
        out.append(RouteTarget(
            position=(float(x), float(z)),
            kind='facility',
            object_id=int(oid),
            spawner=int(spawner_id),
            plane=pid,
            height=float(y),
            region=int(area_id),
            ref=int(explore_id),
            reborn='',
        ))
    return out


def facility_materials(plane, object_id: int) -> list[tuple[int, int]]:
    """
    Return the Lv.1 build/repair material list `[(item_id, count), ...]` for a world facility.
    Only common farmable world materials (wood/stone/ore/fiber); zero premium currency.
    """
    pid = _pid(plane)
    for row in load_explore_extra().get('facilities', {}).get(str(pid), ()):
        if int(row[3]) == int(object_id):
            mat_str = str(row[9] or '')
            out = []
            for part in mat_str.split('|'):
                segs = part.split('#')
                if len(segs) == 3 and segs[1].isdigit() and segs[2].isdigit():
                    out.append((int(segs[1]), int(segs[2])))
            return out
    return []


def facility_sign_position(plane, object_id: int) -> Optional[tuple[float, float]]:
    """
    Return the rotated world `(x, z)` coordinate of a facility's interactive `建造` signboard
    (`worldmap` transform + `home_collection_world.objectOffset`), or None when unavailable.
    """
    _pid(plane)
    raw = load_explore_extra().get('facility_signs', {}).get(str(int(object_id)))
    if isinstance(raw, (list, tuple)) and len(raw) >= 2:
        return float(raw[0]), float(raw[1])
    return None


# Main-Story `appearCond` gates on `弗利斯城邦 (101000)` world bosses (`worldmap_101` / `world_filter_mark`):
BOSS_APPEAR_CONDITIONS = {
    1011001: '12045#102030#37',
    1011002: '12045#102035#24',
}


def boss_targets(plane, max_level: Optional[int] = None) -> list[RouteTarget]:
    """
    Open-World Bosses (`强敌挑战` / `头目挑战`, explore.json exploreType=3 & 8, 15 EXP + first-kill chest):
    15 on 新芽山谷 (100000) and 12 on 弗利斯城邦 (101000). First-kill exploration credit never respawns.
    """
    pid = _pid(plane)
    rows = load_explore_extra().get('bosses', {}).get(str(pid), ())
    out = []
    for x, z, y, boss_id, region_id, enemy_id, _chest_id, _radius, lv1, _lv2 in rows:
        if max_level is not None and int(lv1) > int(max_level):
            continue
        out.append(RouteTarget(
            position=(float(x), float(z)),
            kind='boss',
            object_id=BOSS_ID_BASE + int(boss_id),
            spawner=int(enemy_id),
            plane=pid,
            height=float(y),
            region=int(region_id),
            ref=int(boss_id),
            reborn='',
            appear=BOSS_APPEAR_CONDITIONS.get(int(boss_id), ''),
        ))
    return out


def boss_meta(plane, boss_id: int) -> Optional[dict]:
    """Return metadata dict (`first_chest_id`, `battle_radius`, `lv1`, `lv2`) for a `WorldBoss`."""
    pid = _pid(plane)
    for row in load_explore_extra().get('bosses', {}).get(str(pid), ()):
        if int(row[3]) == int(boss_id):
            return {
                'boss_id': int(row[3]),
                'region_id': int(row[4]),
                'enemy_id': int(row[5]),
                'first_chest_id': int(row[6]),
                'battle_radius': int(row[7]),
                'lv1': int(row[8]),
                'lv2': int(row[9]),
            }
    return None


@lru_cache(maxsize=None)
def boss_arenas(plane: int) -> tuple:
    """
    Args:
        plane (int): Plane id

    Returns:
        tuple: (x, z, battle_radius) of the fight of each open-world boss on `plane`
    """
    rows = load_explore_extra().get('bosses', {}).get(str(plane), ())
    return tuple((float(row[0]), float(row[1]), float(row[7])) for row in rows)


def boss_chest_targets(plane) -> list[RouteTarget]:
    """
    First-kill Golden Chests (`spawner=50103`, `boss_first_chest_drop.json`) spawned at each
    Open-World Boss's arena (`15` on 新芽山谷, `12` on 弗利斯城邦).
    `ref` stores `boss_id` so `Chest` can sweep chests of already-defeated bosses that were
    not yet opened, without visiting undefeated bosses prematurely.
    """
    pid = _pid(plane)
    rows = load_explore_extra().get('bosses', {}).get(str(pid), ())
    out = []
    for x, z, y, boss_id, region_id, _enemy_id, chest_id, _radius, _lv1, _lv2 in rows:
        cid = int(chest_id) if int(chest_id) > 0 else int(boss_id)
        out.append(RouteTarget(
            position=(float(x), float(z)),
            kind='chest',
            object_id=BOSS_CHEST_ID_BASE + cid,
            spawner=50103,
            plane=pid,
            height=float(y),
            region=int(region_id),
            ref=int(boss_id),
            reborn='',
        ))
    return out


def node_row_names(spawner_id: int) -> list[str]:
    """
    Returns:
        list[str]: What the 采集 row of a node says where that is none of its items, CN then JP (派派树, ペペツリー),
            [] for a node named after its item
    """
    return list(load_explore_extra().get('node_rows', {}).get(str(int(spawner_id)), ()))


def puzzle_spawner_meta(spawner_id: int) -> Optional[dict]:
    """
    Look up element & blueprint metadata for a `kibo_puzzle` / `spirit_puzzle` / `creature_puzzle` / `repair`
    spawner ID (returns dict with `kind`, `name`, `blueprint`, `element_id`, `element`, or None).
    """
    return load_explore_extra().get('puzzle_spawners', {}).get(str(int(spawner_id)))


def regional_explore_kibos(plane=None, region_id: Optional[int] = None) -> list[int]:
    """
    Return unique `KiboSpecies` IDs counted by the official `探索度 -> 星结奇波` panel
    (`explore.json` `exploreType` 5 & 9: 102 entries across 新芽山谷, 58 across 弗利斯城邦),
    preserving region order and optionally filtered by `plane` or `region_id`.
    """
    from tasks.map.keywords import MapRegion

    raw = load_explore_extra().get('regional_kibos', {})
    target_pid = _pid(plane) if plane is not None else None
    seen: set[int] = set()
    out: list[int] = []
    for area_str, ids in sorted(raw.items(), key=lambda kv: int(kv[0])):
        aid = int(area_str)
        if region_id is not None and aid != int(region_id):
            continue
        if target_pid is not None:
            reg = MapRegion.instances.get(aid)
            if reg is None or reg.plane_id != target_pid:
                continue
        for sid in ids:
            isid = int(sid)
            if isid not in seen:
                seen.add(isid)
                out.append(isid)
    return out


def regional_egg_chances(species) -> list[tuple[int, float]]:
    """
    Args:
        species (int): KiboSpecies id of regional_explore_kibos()

    Returns:
        list[tuple[int, float]]: (KiboEgg id, chance 0..1) of the eggs that can hatch it, the best chance first.
            A hatched kibo counts for 星结奇波 like a caught one
    """
    return [(int(egg), float(chance))
            for egg, chance in load_explore_extra().get('regional_eggs', {}).get(str(int(species)), ())]


def nest_hatch_chances(plane, level=0) -> dict[int, float]:
    """
    Args:
        plane: MapPlane keyword or id
        level (int): 地图等级 of the map, better eggs from level to level; 0 if not known, the lowest then

    Returns:
        dict[int, float]: Species of regional_explore_kibos() -> chance that the egg of a filled nest hatches it, {} for
            a map without nests
    """
    extra = load_explore_extra()
    levels = extra.get('nest_eggs', {}).get(str(_pid(plane)), {})
    shares = dict(levels.get(str(level)) or levels.get('1') or ())
    out = {}
    for species in extra.get('regional_eggs', {}):
        chance = sum(shares.get(egg, 0.) * hatch for egg, hatch in regional_egg_chances(species))
        if chance:
            out[int(species)] = chance
    return out


@lru_cache(maxsize=8)
def story_object_ids(plane) -> frozenset[int]:
    """
    Return `worldmap_<scene>` object IDs flagged `isstory == 1` on `plane`.
    These are story-cutscene / quest-only instances (e.g. 5 story Wumi and 5 story puzzles on 100000,
    7 story puzzles on 101000) that do NOT exist in free open-world exploration and are excluded from
    official `探索度` totals.
    """
    pid = _pid(plane)
    raw = load_explore_extra().get('story_objects', {}).get(str(pid), ())
    return frozenset(int(x) for x in raw)

