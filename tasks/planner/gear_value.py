"""
What a squad is worth in other gear: whether pieces of the gear plan are put on over the ones it wears.

A piece out of the bag is at +0 and the one it replaces has weeks of materials in it, and four pieces of a set that
raises the whole squad may be taken apart for it. So the whole squad is compared, as it would be at the end of the run:
with the levels the materials at hand pay, in the order Grow raises them, the pieces one member takes off handed on to
the next.

It is a calculation from the attributes and set effects of the game data, not measured in a fight:
- damage is attack x elemental damage x the average crit, the 超限 part of who lives on it without crit;
- what else a member has (kibo, 灵子, 星赐) is not known: every comparison is made with little and with a lot of crit
  and elemental damage beside the gear, and the worst of them counts;
- energy, cooldown and 架势破坏 count half of what the game itself puts in their place on a piece;
- the entries (词条) of a piece are not read and not counted, neither is defence in what it survives.
"""
from collections import Counter
from dataclasses import dataclass, field, replace
from functools import lru_cache
from itertools import product
from typing import Dict, List, Tuple

from tasks.grow.keywords import Gear, GearMain
from tasks.planner.gear import WEAPON, GearPlan, gear_order
from tasks.planner.model import GearState, UNI, gear_quality_value

"""
Attributes, by their name in the game (GearMain.stats). Shares are ‱
"""
ATTACK, ATTACK_SHARE = '攻击', '攻击%'
DEFENCE, DEFENCE_SHARE = '防御', '防御%'
HP, HP_SHARE = '生命', '生命%'
CRIT, CRIT_DAMAGE = '暴击率', '暴击伤害'
HEAL = '治疗加成%'
OVERLOAD, OVERLOAD_CRIT = '超限强度', '超限会心率'
ENERGY, COOLDOWN, BREAK = '能量回复增幅%', '技能冷却减免%', '破韧值'
# 火属性伤害 and so on
ELEMENT_DAMAGE = '{}属性伤害'
# Not on a piece, of set effects only: damage of any element, of 超限 hits
DAMAGE, OVERLOAD_DAMAGE = '伤害', '超限伤害'

# What the game puts in one place: a +15 piece of the highest rarity has 攻击 15 %, or 160 of 超限强度, or ...
FULL_SHARE = 1500
FULL = {OVERLOAD: 160, ENERGY: 1500, COOLDOWN: 500, BREAK: 90}
# Of those the ones that are no damage by themselves count this much
SIDE = 0.5
# Part of the damage of a character that lives on 超限 that is 超限 damage. No text says it
OVERLOAD_PART = 0.6
# A change is worth saving for from here on
NEXT_GAIN = 1.02
# What a member has beside its gear: (crit rate, crit damage, elemental damage). The game starts everybody at 5 % / 50 %
BESIDE = ((0.05, 0.5, 0.0), (0.05, 0.5, 0.4), (0.45, 0.9, 0.0), (0.45, 0.9, 0.4))
# Part of the damage of the squad that is the damage dealer's
CARRY_PART = 0.6


@dataclass(frozen=True)
class SetEffect:
    """Effects of a set in numbers. Those that need something first (入场, 星鸣技, stacks) are taken as always on"""
    # 2 pieces
    two: Tuple[Tuple[str, int], ...] = ()
    # 4 pieces, who wears them
    four: Tuple[Tuple[str, int], ...] = ()
    # 4 pieces, everybody in the squad. Two members with the same set are counted once
    squad: Tuple[Tuple[str, int], ...] = ()


# GearSet id -> effect, from the texts of its two skills (skill_level, 35614636)
SETS = {
    7: SetEffect(two=((OVERLOAD, 120),), four=((OVERLOAD_DAMAGE, 2400),)),
    # 超限强度 +16 % for 30 s, and 8 % through the defence
    8: SetEffect(two=((OVERLOAD_CRIT, 800),), four=((OVERLOAD_DAMAGE, 2400),)),
    # 暴击伤害 +3.5 % for 15 s per crit, up to ten times: CRIT_STACKS
    9: SetEffect(two=((CRIT, 800),), four=((CRIT_DAMAGE, 3500),)),
    # and 8 % more on an enemy whose 架势 is broken
    10: SetEffect(two=((ATTACK_SHARE, 1000),), four=((ATTACK_SHARE, 1200),)),
    11: SetEffect(two=((ATTACK_SHARE, 1000),), squad=((DAMAGE, 2500),)),
    12: SetEffect(two=((OVERLOAD, 120),), squad=((OVERLOAD_DAMAGE, 2000),)),
    # +2.5 % for 30 s, up to six times
    13: SetEffect(two=((BREAK, 60),), squad=((DAMAGE, 1500),)),
    14: SetEffect(two=((BREAK, 60),), squad=((BREAK, 90),)),
    # to whom it heals
    15: SetEffect(two=((HEAL, 2000),), squad=((ATTACK_SHARE, 1500),)),
    16: SetEffect(two=((ENERGY, 1000),), squad=((ENERGY, 2000),)),
}
CRIT_STACKS = 9
# Two hits a second for the 15 s of a stack: ten stacks from this crit rate on
CRIT_STACKS_FULL = 1 / 3


@dataclass
class Wearer:
    """A member of the squad with what it wears"""
    # Roster row
    row: int
    name: str
    # Slot -> piece. A slot that was read as empty is not in it
    gear: Dict[int, GearState]
    plan: GearPlan
    # Of the page 详情, with the gear on
    hp: int
    attack: int
    defence: int
    # Character of its element in the names of the attributes, '' for none
    element: str = ''
    carry: bool = False
    overload: bool = False
    heals: bool = False
    # Its hits count from 防御, not from 攻击
    defends: bool = False


@dataclass(frozen=True)
class Move:
    """Member number `who` puts `piece` on"""
    who: int
    piece: GearState


@dataclass
class Outlook:
    """A squad in other gear at the end of the run, against the gear it wears"""
    # Damage of the squad, 1 for as much as in the gear of now, raised with the same materials
    damage: float = 1.0
    # Name -> HP of each member, 1 for as much as now, or what it heals if that is less
    survives: Dict[str, float] = field(default_factory=dict)

    @property
    def weakest(self):
        """
        Returns:
            tuple[str, float]: The member who loses the most HP
        """
        return min(self.survives.items(), key=lambda item: item[1], default=('', 1.0))

    @property
    def worth(self):
        """
        How much damage the squad does before a member falls: auto battle does not step aside, so with 30 % less HP it
        has 30 % less time. More HP than now is no gain in it.
        """
        return self.damage * min(self.weakest[1], 1.0)

    @property
    def better(self):
        return self.damage >= 1 and self.worth >= 1


@dataclass
class Choice:
    """What to put on, and how the squad does with it"""
    moves: Tuple[Move, ...] = ()
    outlook: Outlook = field(default_factory=Outlook)
    # Level of each new piece at the end, in the order of `moves`
    levels: Tuple[int, ...] = ()


@lru_cache(maxsize=None)
def piece_stats(gear, level, quality):
    """
    Returns:
        tuple[tuple[str, float], ...]: Attributes of a piece as the page shows them, the share of its 品阶 on top
    """
    main = GearMain.find_or_none(gear)
    if main is None:
        return ()
    share = 1 + gear_quality_value(GearState(slot=0, gear=gear, quality=quality)) / 10000
    return tuple((name, values[min(level, len(values) - 1)] * share) for name, values in main.stats)


def gear_sets(gear):
    """
    Args:
        gear (Iterable[GearState]):

    Returns:
        Counter: GearSet id -> pieces worn
    """
    keywords = (Gear.find_or_none(piece.gear) for piece in gear if piece.gear)
    return Counter(keyword.set for keyword in keywords if keyword is not None and keyword.set)


def gear_stats(gear, page=False):
    """
    Args:
        gear (dict[int, GearState]): Slot -> piece
        page (bool): Only what the page 详情 has in its numbers: not the effects of four pieces, they come in a fight

    Returns:
        dict[str, float]: Attribute -> sum of the pieces and of their sets
    """
    out = Counter()
    for piece in gear.values():
        out.update(dict(piece_stats(piece.gear, piece.level, piece.quality)))
    for gear_set, count in gear_sets(gear.values()).items():
        effect = SETS.get(gear_set, SetEffect())
        if count >= 2:
            out.update(dict(effect.two))
        if count >= 4 and not page:
            out.update(dict(effect.four))
    return out


def squad_stats(gears):
    """
    Args:
        gears (list[dict[int, GearState]]): What each member wears

    Returns:
        dict[str, float]: Attribute -> what the sets of four give to everybody, each set once
    """
    whole = {gear_set for gear in gears for gear_set, count in gear_sets(gear.values()).items() if count >= 4}
    out = Counter()
    for gear_set in whole:
        out.update(dict(SETS.get(gear_set, SetEffect()).squad))
    return out


def scaled(shown, was, now, flat, share):
    """
    An attribute of the page in other gear: what the member has of its own is worked out of the number shown.

    Args:
        shown (int): On the page, in the gear of `was`
        was (dict[str, float]): gear_stats(page=True) of what it wears
        now (dict[str, float]): Of the other gear
        flat (str): Name of the attribute as a number
        share (str): As a share
    """
    own = max(shown - was[flat], 0) / (1 + was[share] / 10000)
    return own * (1 + now[share] / 10000) + now[flat]


def wearer_changed(wearer, gear):
    """
    Args:
        wearer (Wearer):
        gear (dict[int, GearState]): What it wears now

    Returns:
        Wearer: With what its page 详情 shows then
    """
    was, now = gear_stats(wearer.gear, page=True), gear_stats(gear, page=True)
    return replace(wearer, gear=gear, hp=round(scaled(wearer.hp, was, now, HP, HP_SHARE)),
                   attack=round(scaled(wearer.attack, was, now, ATTACK, ATTACK_SHARE)),
                   defence=round(scaled(wearer.defence, was, now, DEFENCE, DEFENCE_SHARE)))


def member_damage(wearer, gear, squad, beside):
    """
    Args:
        wearer (Wearer):
        gear (dict[int, GearState]): What it would wear
        squad (dict[str, float]): squad_stats()
        beside (tuple[float, float, float]): A row of BESIDE

    Returns:
        float: Its damage, to be compared with that of the same member in other gear only
    """
    was = gear_stats(wearer.gear, page=True)
    now = gear_stats(gear)
    now.update(squad)
    if wearer.defends:
        power = scaled(wearer.defence, was, now, DEFENCE, DEFENCE_SHARE)
    else:
        power = scaled(wearer.attack, was, now, ATTACK, ATTACK_SHARE)
    crit, crit_damage, element = beside
    crit = min(crit + now[CRIT] / 10000, 1)
    bonus = now[CRIT_DAMAGE] / 10000
    if gear_sets(gear.values())[CRIT_STACKS] >= 4:
        bonus -= dict(SETS[CRIT_STACKS].four)[CRIT_DAMAGE] / 10000 * (1 - min(crit / CRIT_STACKS_FULL, 1))
    hit = 1 + crit * (crit_damage + bonus)
    if wearer.overload:
        over = 1 + now[OVERLOAD_DAMAGE] / 10000 + now[OVERLOAD_CRIT] / 10000 * crit_damage \
            + now[OVERLOAD] / FULL[OVERLOAD] * FULL_SHARE / 10000
        hit = hit * (1 - OVERLOAD_PART) + over * OVERLOAD_PART
    element += now[DAMAGE] / 10000
    if wearer.element:
        element += now[ELEMENT_DAMAGE.format(wearer.element)] / 10000
    side = sum(now[name] / FULL[name] for name in (ENERGY, COOLDOWN, BREAK)) * FULL_SHARE / 10000 * SIDE
    return power * (1 + element) * hit * (1 + side)


def member_survives(wearer, gear):
    """
    Args:
        wearer (Wearer):
        gear (dict[int, GearState]): What it would wear

    Returns:
        float: HP it has then of the HP it has now, or what it heals of that if it is a healer and that is less
    """
    was, now = gear_stats(wearer.gear, page=True), gear_stats(gear, page=True)
    left = scaled(wearer.hp, was, now, HP, HP_SHARE) / wearer.hp
    if wearer.heals:
        power = scaled(wearer.attack, was, now, ATTACK, ATTACK_SHARE) / wearer.attack
        left = min(left, power * (1 + now[HEAL] / 10000) / (1 + was[HEAL] / 10000))
    return left


def squad_outlook(wearers, gears, against):
    """
    Args:
        wearers (list[Wearer]):
        gears (list[dict[int, GearState]]): What each would wear
        against (list[dict[int, GearState]]): What each would wear without the change: the damage counts against that,
            the same materials would have gone into it. The HP counts against now: a member that gets less of the
            materials has lost nothing

    Returns:
        Outlook:
    """
    others = sum(not wearer.carry for wearer in wearers)
    carries = len(wearers) - others
    parts = []
    for wearer in wearers:
        if not carries or not others:
            parts.append(1 / len(wearers))
        else:
            parts.append(CARRY_PART / carries if wearer.carry else (1 - CARRY_PART) / others)
    new, old = squad_stats(gears), squad_stats(against)
    damage = min(
        sum(part * member_damage(wearer, gear, new, beside) / (member_damage(wearer, was, old, beside) or 1)
            for wearer, part, gear, was in zip(wearers, parts, gears, against))
        for beside in BESIDE)
    survives = {wearer.name: member_survives(wearer, gear) for wearer, gear in zip(wearers, gears)}
    return Outlook(damage=round(damage, 4), survives=survives)


def gear_raised(wearers, gears, stock, guide=True):
    """
    What Grow makes of the gear in this run: the pieces in the order of gear_order(), an item one of them is short of is
    not spent on those behind it.

    Args:
        wearers (list[Wearer]):
        gears (list[dict[int, GearState]]): What each wears
        stock (dict[tuple, int] | None): Item -> amount that may be spent. None: enough for the first step of the
            guide, and nothing beyond it
        guide (bool): Setting GearOrder

    Returns:
        list[dict[int, GearState]]: The same with the levels they get to
    """
    out = [dict(gear) for gear in gears]
    left = dict(stock) if stock is not None else {}
    short, stopped = set(), set()
    order = gear_order([(tuple(gear.values()), wearer.plan, wearer.carry) for wearer, gear in zip(wearers, gears)],
                       guide=guide or stock is None)
    for step, who, slot, goal in order:
        if stock is None:
            if step == 0:
                out[who][slot] = replace(out[who][slot], level=max(goal, out[who][slot].level))
            continue
        piece = out[who][slot]
        level = piece.level
        while level < goal and (who, slot) not in stopped:
            cost = [((table, ident), amount) for table, ident, amount in Gear.find(piece.gear).levels[level]]
            lacks = {item for item, amount in cost if item in short or left.get(item, 0) < amount}
            if lacks:
                short |= lacks
                stopped.add((who, slot))
                break
            for item, amount in cost:
                left[item] -= amount
            level += 1
        out[who][slot] = replace(piece, level=level)
        if UNI in short:
            break
    return out


def gear_ways(wearer, who, loose):
    """
    Args:
        wearer (Wearer):
        who (int): Its number
        loose (list[GearState]): Pieces nobody wears

    Returns:
        list[tuple[Move, ...]]: Every way to put on some of them that belong to its plan, nothing first. A slot has one
            to offer: the piece the plan names, else one of its set
    """
    best = {}
    for piece in loose:
        gear = Gear.find(piece.gear)
        named = wearer.plan.pieces.get(piece.slot)
        old = wearer.gear.get(piece.slot)
        if old is not None and not old.gear:
            # Not read what is there
            continue
        if named is None or gear != named and (piece.slot == WEAPON or not gear.set or gear.set != wearer.plan.set):
            continue
        if old is not None:
            if old.gear == piece.gear:
                if piece.level <= old.level:
                    continue
            elif old.gear == named.id or gear != named and Gear.find(old.gear).set == wearer.plan.set:
                # A piece of the set for another one of it is no step towards the plan
                continue
        key = gear == named, gear.rarity, piece.level, piece.quality
        if piece.slot not in best or key > best[piece.slot][0]:
            best[piece.slot] = key, piece
    options = [(None, Move(who, piece)) for _, (_, piece) in sorted(best.items())]
    return [tuple(move for move in way if move is not None) for way in product(*options)]


def gear_moved(gears, loose, moves):
    """
    Returns:
        tuple[list[dict[int, GearState]], list[GearState]]: What everybody wears after the moves, and what is loose then
    """
    gears, loose = [dict(gear) for gear in gears], list(loose)
    for move in moves:
        loose.remove(move.piece)
        old = gears[move.who].get(move.piece.slot)
        if old is not None:
            loose.append(old)
        gears[move.who][move.piece.slot] = move.piece
    return gears, loose


def gear_choices(wearers, loose, stock, guide=True):
    """
    The ways to put on the loose pieces. The damage dealer chooses first, the others take what suits them best out of
    the rest and of what it took off.

    Args:
        wearers (list[Wearer]): The damage dealer first
        loose (list[GearState]): Pieces nobody wears
        stock (dict[tuple, int] | None): As in gear_raised()
        guide (bool): Setting GearOrder

    Returns:
        list[Choice]: The best first, also those that leave the squad weaker (Outlook.better)
    """
    gears = [wearer.gear for wearer in wearers]
    against = gear_raised(wearers, gears, stock, guide)

    def look(moves):
        raised = gear_raised(wearers, gear_moved(gears, loose, moves)[0], stock, guide)
        return Choice(moves=moves, outlook=squad_outlook(wearers, raised, against),
                      levels=tuple(raised[move.who][move.piece.slot].level for move in moves))

    out = []
    for first in gear_ways(wearers[0], 0, loose) if wearers else ():
        moves = first
        for who in range(1, len(wearers)):
            _, rest = gear_moved(gears, loose, moves)
            ways = [look(moves + way) for way in gear_ways(wearers[who], who, rest)]
            moves = max(ways, key=choice_key).moves
        if moves:
            out.append(look(moves))
    return sorted(out, key=choice_key, reverse=True)


def choice_key(choice):
    """The most worth first, as good as equal the most pieces of the plans"""
    return round(choice.outlook.worth, 2), len(choice.moves), choice.outlook.worth


def choice_cost(choice):
    """
    Returns:
        Counter: Item -> amount that raises the new pieces to the levels of the choice
    """
    need = Counter()
    for move, level in zip(choice.moves, choice.levels):
        need.update(Gear.find(move.piece.gear).cost(move.piece.level, level))
    return need


def gear_missing(choice, stock):
    """
    Args:
        choice (Choice): Of next_choice()
        stock (dict[tuple, int]):

    Returns:
        dict[tuple, int]: Item -> amount that lacks for it
    """
    return {item: amount - stock.get(item, 0) for item, amount in choice_cost(choice).items()
            if amount > stock.get(item, 0)}


def gear_kept(wearers, choice, stock):
    """
    What the other gear is not to take before the choice can be paid: the items this run would leave too little of.

    Args:
        wearers (list[Wearer]):
        choice (Choice): Of next_choice()
        stock (dict[tuple, int]):

    Returns:
        set[tuple]: Items. Never the 尤尼: with few of them no gear would be raised for weeks
    """
    gears = [wearer.gear for wearer in wearers]
    left = Counter(stock)
    for before, after in zip(gears, gear_raised(wearers, gears, stock)):
        for slot, piece in before.items():
            if after[slot].level > piece.level:
                left.subtract(Gear.find(piece.gear).cost(piece.level, after[slot].level))
    return {item for item, amount in choice_cost(choice).items() if item != UNI and left[item] < amount}


def next_choice(wearers, loose):
    """
    The change to save for when none is good yet: of those that make the squad stronger with the pieces of the first
    step of the guide at their level, the one with the least 尤尼 to it.

    Returns:
        Choice | None:
    """
    choices = [choice for choice in gear_choices(wearers, loose, None)
               if choice.outlook.better and choice.outlook.worth > NEXT_GAIN]
    return min(choices, key=lambda choice: (choice_cost(choice)[UNI], -choice.outlook.worth), default=None)


def wearers_of(members, squad: List[str]):
    """
    Args:
        members (list[tuple[int, str, tuple[GearState], GearPlan, Stats]]): Roster row, name, what it wears, its plan,
            its page 详情
        squad (list[str]): All names of the squad

    Returns:
        list[Wearer]: The damage dealer first
    """
    from tasks.combat.keywords import CharacterKit
    from tasks.tool.team_guide import ELEMENT_CHAR, make_squad, member_of
    from tasks.tool.team_plan import _descriptions
    main = make_squad(squad).main
    out = []
    for row, name, gear, plan, stats in members:
        member = member_of(name)
        text = ' '.join(_descriptions(CharacterKit.find(name)))
        out.append(Wearer(
            row=row, name=name, gear={piece.slot: piece for piece in gear}, plan=plan, hp=stats.hp,
            attack=stats.atk, defence=stats.defence, element=ELEMENT_CHAR.get(member.element, ''),
            carry=main is not None and main.name == member.name, overload=member.overload, heals=member.heals,
            defends=text.count('防御力') > text.count('攻击力')))
    return sorted(out, key=lambda wearer: not wearer.carry)
