"""
Generate tasks/particle/keywords/camp.py: the fight groups of the open world whose kibo drop 元素微粒.

A kibo of the field drops particles when it is defeated. The chain of the game tables:
objects.json enemy_fixed / enemy_random / boss row (ref = world_enemy_group id) -> world_enemy_group.enemyList
(enemy_pack ids, one per member) -> enemy_pack.levelStepDrop ('27#<drop>#<rolls>' per enemy level step, ENEMY_LEVEL_STEP
10|20|...|100|9999) -> drop rows of <drop> (one row picked per roll by weight, min..max of a currency 700-708).
The drops 240<a><b> hold the particles of the two elements of the kibo (one row each, single-element kibo twice),
which is enemy.petId -> pet.element through the element -> particle pairs below (checked on every pack).

The ref of an enemy_random row is a row of world_enemy_group_random: the camp draws its group from the lists there, by
the hour and by whether 群星的试炼·一 is done. Its ParticleCamp has the kibo of all of them and what every one of them
gives; without such a particle, or with hours without a group, there is none.

world_enemy_group.enemyAI -> world_ai.subTrees ('<n>#<world_ai id>|..'), their path and paramBool tell which kibo run
after her ('chase'), are frightened by her (TagBool_IsFrightenable) or begin a fight ('.._enterbattle', bosses and
elites) by themselves. Those that only walk away from her ('escape_1') are not among them.

Reads the raw tables of AzurPromiliaData (CN/tables) and the placements of assets/map/<plane>/objects.json; the data
repo is not a runtime dependency, the generated module is committed (docs/DATA.md).

    python -m dev_tools.particle_extract --data /path/to/AzurPromiliaData
    python -m dev_tools.particle_extract --data ... --check      # exit 1 if camp.py is outdated
"""
import argparse
import json
import os
import sys
from collections import defaultdict

from dev_tools.keyword_extract import Module

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT = 'tasks/particle/keywords/camp.py'
PLANES = (100000, 101000, 200000)
# Camps, and the bosses and elites (强敌 / 头目) with their own groups
CATEGORIES = ('enemy_fixed', 'enemy_random', 'boss')
PARTICLES = range(700, 709)
# In the path or the tags of a world_ai row: its kibo may begin a fight before it is hit
WARY = ('chase', 'isfrightenable', 'enterbattle')


def load_rows(folder, name):
    with open(os.path.join(folder, 'CN', 'tables', f'{name}.json'), encoding='utf-8') as f:
        return json.load(f)['rows']


def split_ints(text, sep='|'):
    return [int(x) for x in str(text or '').split(sep) if x.strip().lstrip('-').isdigit()]


def random_list(text):
    """
    Args:
        text (str): Of world_enemy_group_random, '1#5116,50,5149,50|2#5200,100': hours#group,weight,.. with the hours
            0 for always, 1 day, 2 night

    Returns:
        dict[int, list[int]]: Hours -> world_enemy_group ids
    """
    out = {}
    for part in str(text or '').split('|') if text else ():
        hours, _, pairs = part.partition('#')
        out.setdefault(int(hours), []).extend(split_ints(pairs, sep=',')[::2])
    return out


class Tables:
    def __init__(self, folder):
        self.groups = {r['id']: r for r in load_rows(folder, 'world_enemy_group')}
        self.random = {r['id']: r for r in load_rows(folder, 'world_enemy_group_random')}
        self.packs = {r['id']: r for r in load_rows(folder, 'enemy_pack')}
        self.enemies = {r['id']: r for r in load_rows(folder, 'enemy')}
        self.pets = {r['id']: r for r in load_rows(folder, 'pet')}
        self.behaviours = {r['id']: r for r in load_rows(folder, 'world_ai')}
        self.drops = defaultdict(list)
        for r in load_rows(folder, 'drop'):
            self.drops[r['dropId']].append(r)
        game = {r['title']: r['value'] for r in load_rows(folder, 'game')}
        self.level_steps = tuple(split_ints(game['ENEMY_LEVEL_STEP']))
        self.version = self._version(folder)

    @staticmethod
    def _version(folder):
        path = os.path.join(folder, 'apc', 'manifest.json')
        if not os.path.exists(path):
            return 'CN tables'
        with open(path, encoding='utf-8') as f:
            manifest = json.load(f)
        return f"client {manifest.get('client_version', '')}, data {manifest.get('data_version', '')}"

    def expected(self, drop_id):
        """
        Returns:
            dict[int, float]: currency id -> particles one roll of the drop gives on average
        """
        out = defaultdict(float)
        by_group = defaultdict(list)
        for r in self.drops.get(drop_id, ()):
            by_group[r['dropGroupId']].append(r)
        for rows in by_group.values():
            total = sum(r['weight'] for r in rows)
            if total <= 0:
                continue
            for r in rows:
                if r['itemId'] in PARTICLES:
                    out[r['itemId']] += r['weight'] / total * (r['minValue'] + r['maxValue']) / 2
        return out

    def pack_particles(self, pack_id):
        """
        Returns:
            dict[int, tuple[float, ...]]: currency id -> particles a defeat of the pack gives, per level step
        """
        pack = self.packs.get(pack_id)
        if pack is None or pack.get('worldDifDrop') == 1:
            return {}
        steps = [s.split('#') for s in str(pack.get('levelStepDrop') or '').split('|') if s]
        out = defaultdict(lambda: [0.] * len(steps))
        for i, step in enumerate(steps):
            if len(step) < 3:
                continue
            for item, value in self.expected(int(step[1])).items():
                out[item][i] += value * int(step[2])
        return {k: tuple(v) for k, v in out.items() if any(v)}

    def camp_groups(self, kind, ref):
        """
        Returns:
            list[int]: world_enemy_group ids that may stand at a camp, [] if it is empty by day or by night
        """
        if kind != 'enemy_random':
            return [ref] if ref in self.groups else []
        out = []
        for column in ('enemyGroupRandom', 'conditionCompleteEnemyGroup'):
            lists = random_list(self.random[ref][column])
            for hours in (1, 2) if lists else ():
                groups = lists.get(0, []) + lists.get(hours, [])
                if not groups:
                    return []
                out += groups
        return list(dict.fromkeys(out))

    def group_particles(self, group_id):
        """
        Returns:
            dict[int, list[float]]: currency id -> particles a clear of the group gives, per level step
        """
        total = defaultdict(lambda: [0.] * len(self.level_steps))
        for pack_id in split_ints(self.groups[group_id]['enemyList']):
            for item, steps in self.pack_particles(pack_id).items():
                for i, value in enumerate(steps[:len(self.level_steps)]):
                    total[item][i] += value
        return total

    def is_wary(self, group_id):
        """
        Returns:
            bool: If a kibo of the group may begin a fight by itself. True if its behaviour is not known
        """
        ids = split_ints(self.groups[group_id]['enemyAI'])
        rows = [self.behaviours.get(i) for i in ids]
        rows += [self.behaviours.get(int(part.split('#')[1])) for row in rows if row
                 for part in str(row['subTrees'] or '').split('|') if '#' in part]
        return not ids or any(row is None or any(word in f"{row['path']}{row['paramBool']}".lower() for word in WARY)
                              for row in rows)

    def pack_pet(self, pack_id):
        pack = self.packs.get(pack_id)
        enemy = self.enemies.get(pack['enemyId']) if pack else None
        return enemy.get('petId') or 0 if enemy else 0


def placed_groups():
    """
    Returns:
        dict[int, tuple[str, int]]: ref of the camps on the maps, see Tables.camp_groups() -> category, placements
    """
    out = {}
    for plane in PLANES:
        path = os.path.join(ROOT, 'assets', 'map', str(plane), 'objects.json')
        with open(path, encoding='utf-8') as f:
            objects = json.load(f)['objects']
        for category in CATEGORIES:
            for row in objects.get(category, ()):
                if row[6]:
                    kind, count = out.get(row[6], (category, 0))
                    if (kind == 'enemy_random') != (category == 'enemy_random'):
                        raise ValueError(f'{row[6]} is an enemy group and a row of world_enemy_group_random')
                    out[row[6]] = (kind, count + 1)
    return out


def element_particles(tables):
    """
    Element id -> particle currency, from the packs themselves: a single-element kibo's drop has one currency.

    Returns:
        dict[int, int]:
    """
    pairs = {}
    for pack_id in tables.packs:
        pet = tables.pets.get(tables.pack_pet(pack_id))
        drops = tables.pack_particles(pack_id)
        if pet is None or not drops:
            continue
        elements = split_ints(pet['element'])
        if len(elements) == 1 and len(drops) == 1:
            pairs.setdefault(elements[0], set()).add(next(iter(drops)))
    out = {}
    for element, items in sorted(pairs.items()):
        if len(items) != 1:
            raise ValueError(f'Element {element} drops several particles {items}')
        out[element] = items.pop()
    return out


def generate(folder):
    from tasks.kibo.keywords import KiboSpecies

    tables = Tables(folder)
    pairs = element_particles(tables)
    placed = placed_groups()
    module = Module(OUTPUT, ['ParticleCamp'], tables.version)
    count = 0
    for group_id in sorted(placed):
        kind, placements = placed[group_id]
        groups = tables.camp_groups(kind, group_id)
        species, drops = [], []
        for group in groups:
            total = tables.group_particles(group)
            pets = [pet for pack_id in split_ints(tables.groups[group]['enemyList'])
                    if (pet := tables.pack_pet(pack_id)) in tables.pets]
            # Members that are kibo of these elements: the elements drop what the data says
            for pet in pets if total else ():
                for element in split_ints(tables.pets[pet]['element']):
                    if element in pairs and pairs[element] not in total:
                        raise ValueError(f'Group {group}: {pet} of element {element} without its particle')
            species += [pet for pet in dict.fromkeys(pets) if pet not in species]
            drops.append(total)
        total = {item: [min(values) for values in zip(*(d[item] for d in drops))]
                 for item in set(drops[0]).intersection(*drops)} if drops else {}
        if not total:
            continue
        cn = '/'.join(dict.fromkeys(KiboSpecies.instances[p].cn for p in species if p in KiboSpecies.instances))
        jp = '/'.join(dict.fromkeys(KiboSpecies.instances[p].jp for p in species if p in KiboSpecies.instances))
        module.add('ParticleCamp', f'ParticleCamp_{group_id}', comment=cn, **dict(
            id=group_id, name=f'ParticleCamp_{group_id}', cn=cn or str(group_id), en='', jp=jp,
            kind=kind,
            species=tuple(species),
            members=min(len(split_ints(tables.groups[group]['enemyList'])) for group in groups),
            particles=tuple((item, tuple(round(v, 2) for v in total[item])) for item in sorted(total)),
            placements=placements,
            wary=any(tables.is_wary(group) for group in groups),
        ))
        count += 1
    content = module.render()
    content = content.replace(
        '# ``` python -m dev_tools.keyword_extract --data <AzurPromiliaData projection> ```',
        '# ``` python -m dev_tools.particle_extract --data <AzurPromiliaData> ```')
    pairs_text = 'ELEMENT_PARTICLE = {' + ', '.join(f'{k}: {v}' for k, v in sorted(pairs.items())) + '}\n'
    steps_text = 'ENEMY_LEVEL_STEP = ' + repr(tables.level_steps) + '\n'
    content = content.replace(
        f'# Data: {tables.version}\n',
        f'# Data: {tables.version}\n\n'
        f'# Element (element_type) -> its 元素微粒 (currency), from the drops of single-element kibo\n{pairs_text}'
        f'# Upper enemy levels of the steps of ParticleCamp.particles (game ENEMY_LEVEL_STEP)\n{steps_text}')
    return content, count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data', default=os.environ.get('APC_DATA_RAW'),
                        help='AzurPromiliaData root with CN/tables, default $APC_DATA_RAW')
    parser.add_argument('--check', action='store_true', help='only report if the generated file is outdated')
    args = parser.parse_args(argv)
    if not args.data:
        parser.error('--data is required')
    content, count = generate(args.data)
    path = os.path.join(ROOT, OUTPUT)
    old = open(path, encoding='utf-8').read() if os.path.exists(path) else None
    if old == content:
        print(f'{OUTPUT}: up to date, {count} camps')
        return 0
    if args.check:
        print(f'{OUTPUT}: outdated')
        return 1
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(content)
    print(f'{OUTPUT}: written, {count} camps')
    return 0


if __name__ == '__main__':
    sys.exit(main())
