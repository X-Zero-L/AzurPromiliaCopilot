"""
Extract extra open-world exploration & respawning gather placements from AzurPromiliaData:
- `reborn_eggs`: 98 wild Kibo Egg spawn points (world_reborn_pos groups 1501 & 1502)
- `reborn_chests`: 97 daily-respawning Silver Chest / Mimic spots (groups 1007..1012, 1020..1023)
- `scenic`: 18 Scenic Photo Points (`景观点`, explore.json exploreType=4)
- `facilities`: 35 World Exploration Facilities (`建造增效设施`, explore.json exploreType=2)
- `bosses`: 27 World Exploration Bosses & Elites (`强敌挑战`, exploreType=3 & 8, 3D heights from boss_first_chest_drop)
- `puzzle_spawners`: element attribute & blueprint metadata for kibo_puzzle / spirit_puzzle / creature_puzzle
- `regional_kibos`, `regional_eggs`: the species 星结奇波 of the 探索度 panel counts in each region, and the eggs that
  hatch them with the chance of each
- `nest_eggs`: what a filled nest of `reborn_eggs` holds at each level of the map (世界难度): the share of each egg
- `node_rows`: what the 采集 row of a node says where that is none of its items (派派树 for 普通派派), CN then JP

Run, with the table folders of the CN and the JP client:
    .venv/bin/python -m dev_tools.explore_extra_extract --tables <CN>/tables --tables-jp <JP>/tables
"""
import argparse
import json
import math
import re
from pathlib import Path

OUT_PATH = Path('assets/map/explore_extra.json')

SCENE_TO_PLANE = {100: 100000, 101: 101000, 200: 200000}
EGG_GROUPS = {1501, 1502}
CHEST_GROUPS = {1007, 1008, 1009, 1010, 1011, 1012, 1020, 1021, 1022, 1023}

ELEMENT_NAMES = {
    1: '火',
    2: '风',
    3: '地',
    4: '木',
    5: '冰',
    6: '水',
    7: '雷',
    8: '光',
    9: '暗',
}
_PUZZLE_ATTR_RE = re.compile(r'puzzleAttrs#(\d+)')


def _parse_pos(raw: str):
    x, y, z = map(float, str(raw).split('|'))
    return round(x, 3), round(z, 3), round(y, 3)


def extract_node_rows(tables_dir: Path, tables_jp: Path) -> dict:
    """
    Returns:
        dict[str, list[str]]: Spawner id -> [CN name, JP name] of the nodes whose name is none of their items'
    """
    from tasks.gather.interact import SPAWNER_ITEMS, name_match

    names: dict[int, list[str]] = {}
    for folder, lang in ((tables_dir, 'zh-CN'), (tables_jp, 'ja-JP')):
        table = json.loads((folder / 'world_spawner.json').read_text(encoding='utf-8'))
        texts = table['texts'][lang]
        for r in table['rows']:
            if int(r['id']) in SPAWNER_ITEMS:
                names.setdefault(int(r['id']), []).append(texts.get(str(r['name']), ''))
    out = {}
    for spawner, row in sorted(names.items()):
        items = SPAWNER_ITEMS[spawner]
        if len(row) == 2 and all(row) and not (
                name_match(row[0], [i.cn for i in items]) and name_match(row[1], [i.jp for i in items])):
            out[str(spawner)] = row
    return out


def _weights(raw) -> dict:
    """
    Args:
        raw (str): '500083#985|500138#985'

    Returns:
        dict[int, float]: Species -> share of 1
    """
    pairs = [part.split('#') for part in str(raw or '').split('|') if '#' in part]
    total = sum(int(weight) for _, weight in pairs)
    return {int(species): int(weight) / total for species, weight in pairs} if total else {}


def extract_egg_chances(tables_dir: Path, species) -> dict:
    """
    The chance of each egg to hatch a species. An egg rolls its rarity first (egg_prob_list: 神兽 SSR, 准神 SR,
    凡骨 5 to 1), then a species of the pool of that rarity (egg_poolitem.kipopool1 to 4 -> egg_pooltype). The pity
    counts and the kibo that is UP (guaranteegroup4 / 5) are left out: they are 神兽 and 准神 the pools have too.

    Returns:
        dict[str, list]: KiboSpecies id -> [KiboEgg id, chance 0..1], the best chance first
    """
    def rows(name):
        return json.loads((tables_dir / f'{name}.json').read_text(encoding='utf-8'))['rows']

    pools = {int(r['id']): _weights(r['poolTypeProb']) for r in rows('egg_pooltype')}
    rarity = {int(r['probList']): r for r in rows('egg_prob_list')}
    items = {int(r['id']): r for r in rows('egg_poolitem')}
    # Column of egg_poolitem -> columns of egg_prob_list
    kinds = {'kipopool1': ('SSR',), 'kipopool2': ('SR',), 'kipopool3': ('R4', 'R5'), 'kipopool4': ('R1', 'R2', 'R3')}
    out: dict[str, list] = {}
    for egg in rows('pet_egg'):
        item, chances = items.get(int(egg['id'])), rarity.get(int(egg.get('probList') or 0))
        if item is None or chances is None:
            continue
        found: dict[int, float] = {}
        for pool, names in kinds.items():
            share = sum(int(chances.get(f'probability_{name}') or 0) for name in names) / 10000
            for ident, weight in pools.get(int(item.get(pool) or 0), {}).items():
                found[ident] = found.get(ident, 0.) + share * weight
        for ident, chance in found.items():
            if ident in species and chance > 0:
                out.setdefault(str(ident), []).append([int(egg['id']), round(chance, 4)])
    return {k: sorted(v, key=lambda x: (-x[1], x[0])) for k, v in sorted(out.items())}


def extract_nest_eggs(tables_dir: Path) -> dict:
    """
    What a filled nest holds: world_reborn_pos.worldDiffRule names a row of world_reborn_action for each level, and
    that one the spawners with their weights. A spawner is an egg by its name and its model (pet_egg.worldItemId),
    which tells the two maps apart; 奇特的恩赞 / 丰壤奇波蛋 are no names of eggs, a nest showed 稀有的恩赞奇波蛋 on
    12-23.

    Returns:
        dict[str, dict[str, list]]: Plane id -> level -> [KiboEgg id, share 0..1], the largest share first
    """
    def table(name):
        data = json.loads((tables_dir / f'{name}.json').read_text(encoding='utf-8'))
        return data['rows'], data.get('texts', {}).get('zh-CN', {})

    eggs, egg_texts = table('pet_egg')
    spawners, spawner_texts = table('world_spawner')
    spawners = {int(r['id']): r for r in spawners}
    actions = {int(r['id']): r['actionList'] for r in table('world_reborn_action')[0]}

    def egg_of(spawner):
        name = spawner_texts[str(spawners[spawner]['name'])].replace('奇特的', '稀有的')
        same = [int(e['id']) for e in eggs if egg_texts.get(str(e['name'])) == name]
        placed = [int(e['id']) for e in eggs if e['worldItemId'] == spawners[spawner]['resourceId']]
        # 闪耀的奇波蛋·火 is the model of 灼华之蛋 (40003001), of a named egg and of a 恒光 one
        found = [i for i in same if i in placed] or same or [i for i in placed if i // 1000 == 40003]
        return min(found)

    out: dict[str, dict] = {}
    for r in table('world_reborn_pos')[0]:
        plane = SCENE_TO_PLANE.get(int(r.get('sceneId', 0)))
        if plane is None or int(r.get('groupId', 0)) not in EGG_GROUPS or str(plane) in out:
            continue
        levels = out[str(plane)] = {}
        for rule in r['worldDiffRule'].split('|'):
            level, action = (int(v) for v in rule.split('#'))
            pairs = [tuple(int(v) for v in part.split('#')) for part in actions[action].split('|')]
            total = sum(weight for weight, _ in pairs)
            levels[str(level)] = sorted(
                ([egg_of(spawner), round(weight / total, 4)] for weight, spawner in pairs), key=lambda x: (-x[1], x[0]))
    return out


def extract(tables_dir: Path, tables_jp: Path) -> dict:
    wrp = json.loads((tables_dir / 'world_reborn_pos.json').read_text(encoding='utf-8'))
    wrg = json.loads((tables_dir / 'world_reborn_group.json').read_text(encoding='utf-8'))
    wrg_map = {int(r['id']): r for r in wrg['rows']}

    reborn_eggs: dict[str, list] = {'100000': [], '101000': []}
    reborn_chests: dict[str, list] = {'100000': [], '101000': [], '200000': []}
    groups_meta: dict[str, dict] = {}

    for r in wrp['rows']:
        plane = SCENE_TO_PLANE.get(int(r.get('sceneId', 0)))
        if plane is None:
            continue
        gid = int(r.get('groupId', 0))
        x, z, y = _parse_pos(r['position'])
        row = [x, z, y, int(r['id']), gid]
        if gid in EGG_GROUPS:
            reborn_eggs.setdefault(str(plane), []).append(row)
        elif gid in CHEST_GROUPS:
            reborn_chests.setdefault(str(plane), []).append(row)
        if gid in EGG_GROUPS or gid in CHEST_GROUPS:
            g = wrg_map.get(gid, {})
            groups_meta[str(gid)] = {
                'cycle': str(g.get('rebornCycle', '')),
                'quantity': int(g.get('rebornQuantity', 0) or 0),
                'type': int(g.get('type', 0) or 0),
            }

    # Scenic photo points (exploreType == 4), adjusting by playable.objectAoiRanges spawner 30127 offset
    # (e.g. 终战之痕 oid=400295 beam sits 4.85m from worldmap anchor, outside its 1.0m interactRange!)
    ex = json.loads((tables_dir / 'explore.json').read_text(encoding='utf-8'))
    pl_map = {
        int(r['id']): r
        for r in json.loads((tables_dir / 'playable.json').read_text(encoding='utf-8'))['rows']
    }
    wm_cache = {}
    for scene in (100, 101, 200):
        wm = json.loads((tables_dir / f'worldmap_{scene}.json').read_text(encoding='utf-8'))
        wm_cache[scene] = {int(r['id']): r for r in wm['rows']}

    # Story-only quest props (`isstory == 1`) that share puzzle/wumi/chest spawners in worldmap_*
    # but are NOT part of open-world exploration (`explore.json` counts non-story objects only:
    # e.g. 23 non-story Wumi vs 5 `isstory=1` Wumi on 100000; 90 vs 5 puzzles on 100000; 75 vs 7 on 101000).
    story_objects: dict[str, list[int]] = {}
    for scene, plane in SCENE_TO_PLANE.items():
        s_ids = sorted(
            oid for oid, row in wm_cache.get(scene, {}).items()
            if int(row.get('isstory', 0) or 0) != 0
        )
        story_objects[str(plane)] = s_ids

    scenic: dict[str, list] = {'100000': [], '101000': []}
    for r in ex['rows']:
        if int(r.get('exploreType', 0) or 0) != 4:
            continue
        scene = int(r.get('regionid', 0) or 0)
        plane = SCENE_TO_PLANE.get(scene)
        if plane is None:
            continue
        wm = wm_cache.get(scene, {})
        for token in str(r.get('condition', '')).split('|'):
            if token.isdigit() and int(token) in wm:
                obj = wm[int(token)]
                x, z, y = _parse_pos(obj['position'])
                pl = pl_map.get(int(obj.get('expandId', 0) or 0), {})
                for ao in str(pl.get('objectAoiRanges', '') or '').split('|'):
                    parts = ao.split('#')
                    if len(parts) >= 5 and parts[1] == '30127':
                        x = round(x + float(parts[2]), 3)
                        y = round(y + float(parts[3]), 3)
                        z = round(z + float(parts[4]), 3)
                        break
                scenic[str(plane)].append([
                    x, z, y,
                    int(obj['id']),
                    int(r['id']),
                    int(r.get('areaid', 0) or 0),
                ])
                break

    # World Exploration Facilities (exploreType == 2, plus duplicate-type regional altars like 1600004 in 融冬湖)
    hcw = json.loads((tables_dir / 'home_collection_world.json').read_text(encoding='utf-8'))
    hbc = json.loads((tables_dir / 'home_building_collection.json').read_text(encoding='utf-8'))
    hcw_by_area_type: dict[tuple[int, int], list[dict]] = {}
    for r in hcw['rows']:
        key = (int(r.get('areaID', 0) or 0), int(r.get('collectionType', 0) or 0))
        hcw_by_area_type.setdefault(key, []).append(r)
    hbc_lv1_by_group = {}
    for r in hbc['rows']:
        if int(r.get('level', 0) or 0) == 1:
            hbc_lv1_by_group[int(r.get('groupId', 0) or 0)] = r

    facilities: dict[str, list] = {'100000': [], '101000': []}
    facility_signs: dict[str, list[float]] = {}
    seen_facility_oids: set[int] = set()
    for r in ex['rows']:
        if int(r.get('exploreType', 0) or 0) != 2:
            continue
        scene = int(r.get('regionid', 0) or 0)
        plane = SCENE_TO_PLANE.get(scene)
        if plane is None:
            continue
        area_id = int(r.get('areaid', 0) or 0)
        cond_parts = str(r.get('condition', '')).split('|')
        ctype = int(cond_parts[3]) if len(cond_parts) >= 4 and cond_parts[3].isdigit() else 0
        for hcw_row in hcw_by_area_type.get((area_id, ctype), ()):
            oid = int(hcw_row.get('worldMapObjectUnfixed', 0) or 0)
            if oid in seen_facility_oids:
                continue
            obj = wm_cache.get(scene, {}).get(oid)
            if not obj:
                continue
            seen_facility_oids.add(oid)
            x, z, y = _parse_pos(obj['position'])
            rot_raw = str(obj.get('rotation', '0|0|0') or '0|0|0').split('|')
            yaw_deg = float(rot_raw[1]) if len(rot_raw) >= 2 else 0.0
            off_raw = str(hcw_row.get('objectOffset', '0|0|0') or '0|0|0').split('|')
            if len(off_raw) >= 3:
                ox, _oy, oz = float(off_raw[0]), float(off_raw[1]), float(off_raw[2])
                rad = math.radians(yaw_deg)
                sx = round(x + ox * math.cos(rad) + oz * math.sin(rad), 3)
                sz = round(z - ox * math.sin(rad) + oz * math.cos(rad), 3)
                facility_signs[str(oid)] = [sx, sz]
            gid = int(hcw_row.get('groupId', 0) or 0)
            mat_str = str(hbc_lv1_by_group.get(gid, {}).get('material', '') or '')
            facilities[str(plane)].append([
                x, z, y,
                oid,
                int(r['id']),
                area_id,
                int(obj.get('spawnerId', 0) or 0),
                int(hcw_row.get('id', 0) or 0),
                gid,
                mat_str,
            ])

    # World Exploration Bosses & Elites (exploreType == 3 & 8, 15 on 100000 + 12 on 101000 = 27)
    from tasks.world.keywords import WorldBoss

    bfcd = json.loads((tables_dir / 'boss_first_chest_drop.json').read_text(encoding='utf-8'))
    bfcd_map = {int(r['id']): r for r in bfcd['rows']}
    bosses: dict[str, list] = {'100000': [], '101000': []}
    for b in sorted(
        WorldBoss.all(),
        key=lambda item: (item.plane_id, item.levels[0][1] if item.levels else 99, item.id),
    ):
        if str(b.plane_id) not in bosses:
            continue
        drop = bfcd_map.get(int(b.first_chest or 0))
        wf = str(drop.get('WorldFilter', '') or '') if drop else ''
        wf_parts = wf.split('|')
        y = 0.0
        if len(wf_parts) == 2 and wf_parts[0].isdigit() and wf_parts[1].isdigit():
            obj = wm_cache.get(int(wf_parts[0]), {}).get(int(wf_parts[1]))
            if obj and obj.get('position'):
                _, _, y = _parse_pos(obj['position'])
        lv_map = dict(b.levels or ())
        lv1 = int(lv_map.get(1, lv_map.get(2, 0)) or 0)
        lv2 = int(lv_map.get(2, lv1) or 0)
        bosses[str(b.plane_id)].append([
            round(float(b.position[0]), 3),
            round(float(b.position[1]), 3),
            y,
            int(b.id),
            int(b.region_id),
            int(b.enemy),
            int(b.first_chest or 0),
            int(b.battle_radius or 25),
            lv1,
            lv2,
        ])

    # Puzzle spawner element metadata from world_spawner + world_blueprint
    sp = json.loads((tables_dir / 'world_spawner.json').read_text(encoding='utf-8'))
    stxt = sp.get('texts', {}).get('zh-CN', {})
    bp = json.loads((tables_dir / 'world_blueprint.json').read_text(encoding='utf-8'))
    bp_map = {int(r['id']): r for r in bp['rows']}

    puzzle_spawners: dict[str, dict] = {}
    for r in sp['rows']:
        ot = int(r.get('objectType', 0) or 0)
        if ot not in (161, 162, 18, 14):
            continue
        sid = int(r['id'])
        bpid = int(r.get('blueprint', 0) or 0)
        bprow = bp_map.get(bpid, {})
        m = _PUZZLE_ATTR_RE.search(str(bprow.get('param', '')))
        elem_id = int(m.group(1)) if m else 0
        kind = {161: 'kibo_puzzle', 162: 'spirit_puzzle', 18: 'creature_puzzle', 14: 'repair'}[ot]
        name = stxt.get(str(r.get('name', '')), '')
        if elem_id or sid == 26013 or ot in (161, 162, 18):
            puzzle_spawners[str(sid)] = {
                'kind': kind,
                'name': name,
                'blueprint': bpid,
                'element_id': elem_id,
                'element': ELEMENT_NAMES.get(elem_id, ''),
            }

    # Regional Explore Kibos (exploreType == 5 & 9, 102 on 100000 + 58 on 101000 = 160)
    regional_kibos: dict[str, list[int]] = {}
    for r in ex['rows']:
        if int(r.get('exploreType', 0) or 0) not in (5, 9):
            continue
        area_id = int(r.get('areaid', 0) or 0)
        kibo_str = str(r.get('kibo', '') or '').strip()
        if area_id and kibo_str.isdigit():
            regional_kibos.setdefault(str(area_id), []).append(int(kibo_str))

    return {
        'columns': {
            'reborn_eggs': ['x', 'z', 'y', 'id', 'group'],
            'reborn_chests': ['x', 'z', 'y', 'id', 'group'],
            'scenic': ['x', 'z', 'y', 'id', 'explore_id', 'area_id'],
            'facilities': [
                'x', 'z', 'y', 'object_id', 'explore_id', 'area_id',
                'spawner_id', 'collection_id', 'group_id', 'materials',
            ],
            'bosses': [
                'x', 'z', 'y', 'boss_id', 'region_id', 'enemy_id',
                'first_chest_id', 'battle_radius', 'lv1', 'lv2',
            ],
        },
        'groups': groups_meta,
        'reborn_eggs': reborn_eggs,
        'reborn_chests': reborn_chests,
        'scenic': scenic,
        'facilities': facilities,
        'facility_signs': facility_signs,
        'bosses': bosses,
        'regional_kibos': regional_kibos,
        'regional_eggs': extract_egg_chances(tables_dir, {s for ids in regional_kibos.values() for s in ids}),
        'nest_eggs': extract_nest_eggs(tables_dir),
        'puzzle_spawners': puzzle_spawners,
        'story_objects': story_objects,
        'node_rows': extract_node_rows(tables_dir, tables_jp),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--tables', type=Path, required=True, help='tables folder of the CN client')
    parser.add_argument('--tables-jp', type=Path, required=True, help='tables folder of the JP client')
    args = parser.parse_args()
    payload = extract(args.tables, args.tables_jp)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(
        f'Wrote {OUT_PATH}: '
        f'reborn_eggs={ {p: len(v) for p, v in payload["reborn_eggs"].items()} }, '
        f'reborn_chests={ {p: len(v) for p, v in payload["reborn_chests"].items()} }, '
        f'scenic={ {p: len(v) for p, v in payload["scenic"].items()} }, '
        f'facilities={ {p: len(v) for p, v in payload["facilities"].items()} }, '
        f'bosses={ {p: len(v) for p, v in payload["bosses"].items()} }, '
        f'puzzle_spawners={len(payload["puzzle_spawners"])}, '
        f'node_rows={len(payload["node_rows"])}'
    )


if __name__ == '__main__':
    main()
