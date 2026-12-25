"""
What the homestead is short of, config/<config>.needs.json through ConfigFile:

    {"version": 1, "time": 1796172000,
     "items": {"common_item:303000": 40},          # the sum of the sources, read by Gather (tasks/gather/needs.py)
     "sources": {"home": {...}, "orders": {...}},  # the part of each task: Home (buildings, forge), HomeProduce
     "make": {"common_item:353016": 30},           # products the forge lacks, made by HomeProduce
     "crops": {"common_item:400101": 520}}         # what 家园循环模式 wants sown, read by HomeFarm alone: WorldShop
                                                   # buys and Gather collects what is in "items"

Keys are "<table>:<id>", values amounts. Each task writes its own source; the other sources stay.
"""
import time

from module.config.config_file import ConfigFile


def needs_file(config):
    return ConfigFile(config, 'needs')


def needs_key(ref):
    return f'{ref[0]}:{ref[1]}'


def needs_ref(key):
    """
    Returns:
        tuple[str, int] | None: (table, id) of a key, None if it is none
    """
    table, _, ident = key.partition(':')
    if not table or not ident.isdigit():
        return None
    return table, int(ident)


def needs_load(config, part='items'):
    """
    Args:
        config (Config):
        part (str): 'items' for everything short, 'make' for lacking products, 'reserve' for Priority 1 totals,
            'crops' for what the home loop wants sown

    Returns:
        dict[tuple[str, int], int]: (table, id) -> amount, {} without a file
    """
    file = needs_file(config)
    if config.is_template_config or not file.exists():
        return {}
    out = {}
    for key, amount in file.load().get(part, {}).items():
        ref = needs_ref(key)
        if ref is not None and amount > 0:
            out[ref] = int(amount)
    return out


def needs_save(config, source, short, make=None, reserve=None, crops=None):
    """
    Write the part of a task, the parts of the others stay.

    Args:
        config (Config):
        source (str): 'home' or 'orders'
        short (dict[tuple[str, int], int]): (table, id) -> amount short
        make (dict[tuple[str, int], int] | None): Products the forge/construct lack, None to keep existing
        reserve (dict[tuple[str, int], int] | None): Total quantities reserved for forge/construct, None to keep
        crops (dict[tuple[str, int], int] | None): What the home loop wants sown, None to keep
    """
    if config.is_template_config:
        return
    file = needs_file(config)
    data = file.load() if file.exists() else {}
    sources = data.get('sources', {})
    sources[source] = {needs_key(ref): int(n) for ref, n in sorted(short.items()) if n > 0}
    items = {}
    for part in sources.values():
        for key, amount in part.items():
            items[key] = items.get(key, 0) + amount
    if make is None:
        make = data.get('make', {})
    else:
        make = {needs_key(ref): int(n) for ref, n in sorted(make.items()) if n > 0}
    if reserve is None:
        reserve = data.get('reserve', {})
    else:
        reserve = {needs_key(ref): int(n) for ref, n in sorted(reserve.items()) if n > 0}
    if crops is None:
        crops = data.get('crops', {})
    else:
        crops = {needs_key(ref): int(n) for ref, n in sorted(crops.items()) if n > 0}
    file.save({'time': int(time.time()), 'items': items, 'sources': sources, 'make': make, 'reserve': reserve,
               'crops': crops})
