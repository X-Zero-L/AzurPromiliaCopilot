"""
Decisions of the codex track, from the game data and the account state (the codex record):
which egg the hatchery starts first and which 星结卡 a hatch takes; the shops buy their eggs in this order too
(tasks/shop/planner.py).

Why the card does not matter for a hatch: pet_catchitem holds catch parameters only (catchModulus, pity
counters), plus the 星彩 / 异色 roll of 幻彩的星结卡; the talents and factors of a hatched kibo come from its egg
(pet_egg.petBuilderRuleId -> pet_builder) and its labour scores from its species (pet_home_talent ranges, fixed
when the kibo is obtained). The card stays with the kibo as the frame of its card. So a hatch takes the weakest
card the account can spare, the strong ones stay for catching.
"""
from module.config.config_file import ConfigFile
from tasks.codex.keywords import EggHatch
from tasks.kibo.card import CARDS
from tasks.kibo.keywords import KiboEgg, KiboSpecies
from tasks.map.route.extra import regional_egg_chances

# A species whose labour score can reach this is worth more rolls (the economy's wanted list: 50-75 ranges)
LABOUR_WANTED = 50
# Work types the homestead needs most, the first the most (status/economy.md "Labour wanted", 2026-12-03: 浇水 and
# 锻造 are thin, then 燃火 and 手工 for the order chains and the second buildings, then 照料 for the hatcheries);
# it orders eggs of equally strong species. KiboLabour ids
LABOUR_PRIORITY = (6, 11, 1, 2, 9, 5, 3, 4, 7)
# Card colours a hatch may take; purple and gold catch bosses and rare kibo
HATCH_FAMILIES = ('white', 'green', 'blue')


def labour_best(species):
    """
    Returns:
        int: The highest labour score the species can roll, 0 if it does not work at home
    """
    keyword = KiboSpecies.instances.get(int(species))
    if keyword is None:
        return 0
    return max((max(work.score) for work in keyword.labour if work.score), default=0)


def labour_order(config=None, file=None):
    """
    Work types by need: the short ones first, the most short first (more places at the buildings than kibo of
    that type in the labour pool, config/<name>.labour.json that HomeLabour writes), then LABOUR_PRIORITY.

    Args:
        config (Config | str): Config whose labour file to read, or its name
        file (ConfigFile): The file itself, for tests

    Returns:
        tuple[int, ...]: KiboLabour ids
    """
    if file is None and config is not None:
        file = ConfigFile(config, 'labour')
    short = {}
    if file is not None:
        for labour, row in file.load().get('types', {}).items():
            gap = int(row.get('places', 0)) - int(row.get('pool', 0))
            if gap > 0:
                short[int(labour)] = gap
    rest = [t for t in LABOUR_PRIORITY if t not in short]
    ordered = sorted(short, key=lambda t: (-short[t], LABOUR_PRIORITY.index(t) if t in LABOUR_PRIORITY else 99))
    return tuple(ordered + rest)


def labour_need(species, order=LABOUR_PRIORITY):
    """
    Args:
        species (int):
        order (tuple[int, ...]): Work types by need, labour_order()

    Returns:
        int: Place in `order` of the most needed work type of the species, len(order) if none
    """
    keyword = KiboSpecies.instances.get(int(species))
    works = keyword.labour if keyword is not None else ()
    places = [order.index(w.labour) for w in works if w.labour in order]
    return min(places, default=len(order))


def egg_gains(gains):
    """
    What a random egg is expected to bring for 星结奇波 of 探索度, where a hatched kibo counts like a caught one.

    Args:
        gains (dict[int, float]): KiboSpecies id of a species never star-linked -> worth of its first star-link

    Returns:
        dict[int, float]: KiboEgg id -> expected worth, only eggs that have one. Eggs of one name have the same: nothing
            on its card tells if a 普通奇波蛋·冰 is of 新芽山谷 or of 弗利斯城邦
    """
    single = {}
    for species, gain in gains.items():
        for egg, chance in regional_egg_chances(species):
            single[egg] = single.get(egg, 0.) + chance * gain
    alike = {}
    for egg in KiboEgg.instances.values():
        alike.setdefault(egg.cn, []).append(egg.id)
    out = {}
    for eggs in alike.values():
        mean = sum(single.get(egg, 0.) for egg in eggs) / len(eggs)
        if mean:
            out.update(dict.fromkeys(eggs, mean))
    return out


def egg_rank(egg, record, order=LABOUR_PRIORITY, priority=None, gains=None):
    """
    Sort key of an egg in the hatchery, the smallest first:
    1. eggs that always hatch a species the codex lacks, the larger the share of such species the earlier;
    2. when `priority` (`egg_id -> bonus`) is supplied, KiboPlanner goal eggs rank ahead of generic eggs (0.5 vs 1..4)
       while keeping `tier == 0` for codex-completing sure eggs;
    3. eggs that always hatch a species with a strong labour score (LABOUR_WANTED), the best score first;
    4. other named eggs, then eggs with a hint or a pity count of a species (闪耀的奇波蛋·火: 似乎含有青华幼狐);
    5. random eggs; a rarer egg first, it rolls better talents (pet_builder);
    6. of equal ones the egg more likely to hatch a species the 探索度 still wants (`gains`).

    Args:
        egg (KiboEgg):
        record (CodexRecord | None):
        order (tuple[int, ...]): Work types by need, labour_order(), breaks ties of equal scores
        priority (dict[int, float] | None): Optional KiboPlanner egg priority bonuses
        gains (dict[int, float] | None): egg_gains()

    Returns:
        tuple:
    """
    hatch = EggHatch.instances.get(egg.id)
    species = hatch.species if hatch is not None else ()
    sure = hatch is not None and hatch.sure
    missing = (
        sum(1 for s in species if record is not None and record.is_missing(s)) / len(species)
        if species
        else 0.
    )
    labour = max((labour_best(s) for s in species), default=0)
    need = min((labour_need(s, order) for s in species), default=len(order))
    if sure and missing > 0:
        tier = 0
    elif sure and labour >= LABOUR_WANTED:
        tier = 1
    elif sure:
        tier = 2
    elif species:
        tier = 3
    else:
        tier = 4
    gain = gains.get(egg.id, 0.) if gains else 0.
    if priority is None:
        return tier, -missing, -labour, need, -egg.rarity, -gain, egg.id
    bonus = float(priority.get(egg.id, 0.0)) if priority else 0.0
    eff_tier = 0 if tier == 0 else (0.5 if bonus > 0 else tier)
    return eff_tier, -bonus, -missing, -labour, need, -egg.rarity, -gain, egg.id


def hatch_card(cards, reserve):
    """
    The card of a hatch: the weakest of HATCH_FAMILIES with more than `reserve` left, so catching keeps
    `reserve` of each kind.

    Args:
        cards (dict[StarlinkCardKind, int]): Cards the game offers and how many the account has
        reserve (int):

    Returns:
        StarlinkCardKind | None: None if no card can be spared
    """
    for card in CARDS:
        if card.colour in HATCH_FAMILIES and cards.get(card, 0) > reserve:
            return card
    return None
