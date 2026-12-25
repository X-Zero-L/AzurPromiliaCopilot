"""
Generate tasks/grow/keywords/gear_advice.py: the gear the game itself recommends for each character, and the attributes
of every piece. With --icons also assets/grow/icons, the pictures of the pieces.

- accessory_set: the gear sets, with the skills of their 2 and 4 piece effect;
- accessory, accessory_main: the main and the element attribute of a piece at each level;
- accessory_recommend: per character and 星识等级 (15, 30, 45) one piece of gear for each slot.

Reads the raw tables of AzurPromiliaData (output/tables-<version>/tables); the data repo is not a runtime dependency,
the generated module is committed (docs/DATA.md).

    python -m dev_tools.gear_extract --tables /path/to/tables-35614636 [--tables-jp /path/to/tables-jp-3538220]
    python -m dev_tools.gear_extract --tables ... --check      # exit 1 if gear_advice.py is outdated
    python -m dev_tools.gear_extract --tables ... --icons /path/to/export

The export has icons.json, one entry per accessory.texture with the keys `accessory:<id>`, and the sprites as PNG.
"""
import argparse
import hashlib
import io
import json
import os
import sys

from dev_tools.keyword_extract import ICON_SIZE, Module

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT = 'tasks/grow/keywords/gear_advice.py'
ICONS = 'assets/grow/icons'


def load(folder, name):
    with open(os.path.join(folder, 'tables', f'{name}.json'), encoding='utf-8') as f:
        return json.load(f)


def names(folder, name):
    """Row id -> text of the column `name`, {} without a folder"""
    if not folder:
        return {}
    table = load(folder, name)
    texts = next(iter(table['texts'].values()), {})
    return {r['id']: texts.get(str(r['name']), '') for r in table['rows']}


def parse_skills(text):
    """'2#19998200|4#19998201' -> ((2, 19998200), (4, 19998201))"""
    return tuple(tuple(int(x) for x in part.split('#')) for part in text.split('|') if part)


def main_stats(tables):
    """
    Returns:
        dict[int, tuple]: Gear id -> ((name of the attribute, (its value at level 0, 1, ..)), ...). The names are those
            of the game (battleInfoName): 攻击 is a number, 攻击% a share in ‱. Before the share of the 品阶
    """
    table = load(tables, 'accessory_main')
    texts = next(iter(table['texts'].values()), {})
    groups = {}
    for row in sorted(table['rows'], key=lambda r: (r['groupId'], r['level'])):
        attributes = groups.setdefault(row['groupId'], {})
        attributes.setdefault(texts[str(row['battleInfoName'])], []).append(row['value'])
    out = {}
    for row in load(tables, 'accessory')['rows']:
        stats = {**groups.get(row['mainAttr'], {}), **groups.get(row['elementAttr'], {})}
        if stats:
            out[row['id']] = tuple((name, tuple(values)) for name, values in stats.items())
    return out


def generate(tables, tables_jp=None):
    version = f'resources {os.path.basename(os.path.normpath(tables)).removeprefix("tables-")}'
    module = Module(OUTPUT, ['GearAdvice', 'GearMain', 'GearSet'], version)
    cn, jp = names(tables, 'accessory_set'), names(tables_jp, 'accessory_set')
    for row in sorted(load(tables, 'accessory_set')['rows'], key=lambda r: r['id']):
        ident = row['id']
        module.add('GearSet', f'GearSet_{ident}', comment=cn[ident], id=ident, name=f'GearSet_{ident}', cn=cn[ident],
                   en='', jp=jp.get(ident, ''), skills=parse_skills(row['skill']))
    rows = load(tables, 'accessory_recommend')['rows']
    for row in sorted(rows, key=lambda r: (r['heroId'], r['lv'])):
        ident = row['heroId'] * 100 + row['lv']
        module.add('GearAdvice', f'GearAdvice_{ident}', id=ident, name=f'GearAdvice_{ident}', cn='', en='', jp='',
                   hero=row['heroId'], level=row['lv'], gear=tuple(row[f'recommend{i}'] for i in range(1, 6)))
    pieces = names(tables, 'accessory')
    for ident, stats in sorted(main_stats(tables).items()):
        module.add('GearMain', f'GearMain_{ident}', comment=pieces[ident], id=ident, name=f'GearMain_{ident}', cn='',
                   en='', jp='', stats=stats)
    content = module.render().replace(
        '# ``` python -m dev_tools.keyword_extract --data <AzurPromiliaData projection> ```',
        '# ``` python -m dev_tools.gear_extract --tables <AzurPromiliaData>/output/tables-<version> ```')
    return content, len(rows)


def write_icons(export):
    """
    Args:
        export (str): Folder with icons.json

    Returns:
        int: Pieces with a picture, one each (147 of 147 differ)
    """
    from PIL import Image
    with open(os.path.join(export, 'icons.json'), encoding='utf-8') as f:
        records = [r for r in json.load(f) if r['status'] == 'exported']
    folder = os.path.join(ROOT, ICONS)
    os.makedirs(folder, exist_ok=True)
    index = {}
    for record in records:
        with open(os.path.join(export, record['file']), 'rb') as f:
            data = f.read()
        name = hashlib.sha256(data).hexdigest()[:16] + '.webp'
        with Image.open(io.BytesIO(data)) as image:
            image = image.convert('RGBA')
            size = list(image.size)
            image.thumbnail((ICON_SIZE, ICON_SIZE), Image.LANCZOS)
            image.save(os.path.join(folder, name), format='WEBP', lossless=True, exact=True)
        for key in record['keys']:
            index[key.split(':')[1]] = {'file': name, 'source_size': size}
    used = {entry['file'] for entry in index.values()}
    for file in os.listdir(folder):
        if file.endswith('.webp') and file not in used:
            os.remove(os.path.join(folder, file))
    with open(os.path.join(folder, 'index.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump({'icons': dict(sorted(index.items()))}, f, indent=1)
        f.write('\n')
    return len(index)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--tables', required=True, help='folder with tables/accessory_recommend.json')
    parser.add_argument('--tables-jp', help='the same of the JP client, for the Japanese names')
    parser.add_argument('--check', action='store_true', help='only report if the generated file is outdated')
    parser.add_argument('--icons', help='export with icons.json and the sprites, writes assets/grow/icons')
    args = parser.parse_args(argv)
    if args.icons:
        print(f'{ICONS}: written, {write_icons(args.icons)} pieces')
    content, count = generate(args.tables, args.tables_jp)
    path = os.path.join(ROOT, OUTPUT)
    old = open(path, encoding='utf-8').read() if os.path.exists(path) else None
    if old == content:
        print(f'{OUTPUT}: up to date, {count} rows')
        return 0
    if args.check:
        print(f'{OUTPUT}: outdated')
        return 1
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(content)
    print(f'{OUTPUT}: written, {count} rows')
    return 0


if __name__ == '__main__':
    sys.exit(main())
