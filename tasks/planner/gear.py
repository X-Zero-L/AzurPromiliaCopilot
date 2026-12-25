"""
Which gear a character is to wear: a whole set and a weapon of its own element.

The basis is the game's own table (accessory_recommend, GearAdvice): five pieces per character from 星识等级 15, 30
and 45 on. One correction the community guides agree on (hohzuki, GameKee, read 2026-12-22): the two sets that buff
the team belong to a kind of damage. 行旅磨锋 raises the elemental damage of the team, 陷阵勇志 its 超限 damage, so a
supporter the table gives one of the two wears the one its squad's damage dealer profits from.
Whether the effect of two such sets in one squad adds up is not said in their texts, and not tested: the table itself
gives both supporters of a squad the same set.
"""
from dataclasses import dataclass, field

from tasks.combat.keywords import CharacterKit
from tasks.grow.keywords import Gear, GearAdvice, GearSet

WEAPON = 1
EARRING = 4
RING = 5
# 行旅磨锋: a damage dealer that hits directly; 陷阵勇志: one that lives on 超限
SET_DIRECT = 11
SET_OVERLOAD = 12

# The order the guides raise gear in (hohzuki, AppMedia, read 2026-12-22): +8 gives 65 % of the main stat of +15 for a
# quarter of its 尤尼, so the pieces that carry the damage get there first, then the damage dealer's go on to +12
GOAL_FIRST = 8
GOAL_CARRY = 12
# A 上装 or 下装 that is to be replaced
GOAL_SPARE = 5
KEY_CARRY = (WEAPON, EARRING, RING)
KEY_SUPPORT = (RING,)


@dataclass
class GearPlan:
    """The pieces a character is to wear"""
    # Slot 1 .. 5 -> Gear
    pieces: dict = field(default_factory=dict)
    # GearSet id of the slots 2 .. 5, 0 if they are of none
    set: int = 0
    # 'game' the table as it is, 'carry' its set changed for the damage dealer of the squad
    source: str = 'game'
    # The set of the game's table, before the change for the damage dealer
    game_set: int = 0
    # Gear ids of the weapons the game recommends to a character of the same element
    weapons: tuple = ()

    def keeps(self, gear):
        """
        Args:
            gear (Gear):

        Returns:
            bool: If the character goes on wearing this piece, so that it is worth raising all the way
        """
        if gear.slot == WEAPON:
            return gear.id in self.weapons
        return bool(gear.set) and gear.set in (self.set, self.game_set)

    def missing(self, gear):
        """
        Args:
            gear (iterable[GearState]): What the character wears

        Returns:
            list[Gear]: Pieces of the plan it does not wear, by slot, those of a slot that was not read left out
        """
        worn = {piece.slot: piece.gear for piece in gear}
        return [piece for slot, piece in sorted(self.pieces.items()) if worn.get(slot) not in (0, piece.id)]

    def text(self):
        gear_set = GearSet.instances.get(self.set)
        weapon = self.pieces.get(WEAPON)
        return ' + '.join(k.cn for k in (weapon, gear_set) if k is not None)


def advised_set(pieces):
    """
    Returns:
        int: GearSet id all the pieces beside the weapon share, 0 if they are of several or of none
    """
    sets = {piece.set for slot, piece in pieces.items() if slot != WEAPON}
    return sets.pop() if len(sets) == 1 else 0


def set_pieces(gear_set, element, player_level):
    """
    The pieces the game picks when it recommends a set: their main stats come in one version per element, so a
    character of the same element is looked for first, then one without an element (the avatar).

    Returns:
        dict[int, Gear]: Slot 2 .. 5 -> piece, {} if the set is recommended to nobody at this 星识等级
    """
    found = {}
    for kit in sorted(CharacterKit.instances.values(), key=lambda k: k.id):
        advice = GearAdvice.of(kit.id, player_level)
        if advice is None:
            continue
        pieces = {slot: Gear.find(ident) for slot, ident in enumerate(advice.gear, start=1)}
        if advised_set(pieces) == gear_set:
            found.setdefault(int(kit.element or 0), pieces)
    pieces = found.get(element) or found.get(0) or next(iter(found.values()), {})
    return {slot: piece for slot, piece in pieces.items() if slot != WEAPON}


def element_weapons(element, player_level):
    """
    Returns:
        tuple[int]: Gear ids of the weapons the game recommends to the characters of an element
    """
    out = set()
    for kit in CharacterKit.instances.values():
        advice = GearAdvice.of(kit.id, player_level)
        if advice is not None and int(kit.element or 0) == element:
            out.add(advice.gear[0])
    return tuple(sorted(out))


def is_carry(name, squad=()):
    """
    Args:
        name (str): CharacterKit cn
        squad (iterable[str]): Names of its squad, () if it is planned alone

    Returns:
        bool: If it is the damage dealer its squad is built around; alone, if it is a damage dealer
    """
    from tasks.tool.team_guide import make_squad
    main = make_squad(squad or (name,)).main
    return main is not None and main.name == name


def gear_goals(gear, plan, carry):
    """
    The levels gear is raised to, in the order of the guides.

    Args:
        gear (iterable[GearState]): What the character wears
        plan (GearPlan | None): What it is to wear, None: every piece is worth raising
        carry (bool): is_carry()

    Returns:
        tuple[dict[int, int], ...]: Slot -> level of each of three steps: the pieces that carry the damage to +8,
            those of the damage dealer to +12, then the rest: the pieces of the plan to their highest level. A piece
            the plan replaces stops at +8 where it carries the damage, at +5 elsewhere
    """
    first, second, rest = {}, {}, {}
    key = KEY_CARRY if carry else KEY_SUPPORT
    for piece in gear:
        keyword = Gear.find_or_none(piece.gear) if piece.gear else None
        if keyword is None:
            continue
        keep = plan is None or plan.keeps(keyword)
        if piece.slot in key:
            first[piece.slot] = GOAL_FIRST
            if carry and keep:
                second[piece.slot] = GOAL_CARRY
        rest[piece.slot] = keyword.max_level if keep else GOAL_FIRST if piece.slot in KEY_CARRY else GOAL_SPARE
    return first, second, rest


def gear_order(members, guide=True, wait=None):
    """
    The order the gear of a squad is raised in, a piece once per step it has a part in.

    Args:
        members (list[tuple[iterable[GearState], GearPlan | None, bool]]): What each wears, its plan, is_carry()
        guide (bool): Setting GearOrder: the steps of gear_goals(), in each the damage dealer and the pieces that carry
            the damage first. False: every piece to its end, one member after the other
        wait (tuple[int, int]): (number of the member, slot) of a piece in the bag that goes on once it can be raised.
            Its turn is in the list with the level 0, before that of the piece worn there

    Returns:
        list[tuple[int, int, int, int]]: (step, number of the member, slot, level to raise it to)
    """
    out = []
    if wait is not None and guide:
        who, slot = wait
        out.append(((0, not members[who][2], slot not in KEY_CARRY, who, slot), (0, who, slot, 0)))
    for who, (gear, plan, carry) in enumerate(members):
        if guide:
            goals = gear_goals(gear, plan, carry)
        else:
            goals = {piece.slot: Gear.find(piece.gear).max_level for piece in gear if piece.gear},
        levels = {piece.slot: piece.level for piece in gear}
        for step, own in enumerate(goals):
            for slot, goal in own.items():
                if goal > levels[slot]:
                    key = (step, not carry, slot not in KEY_CARRY, who, slot) if guide else (who, slot)
                    out.append((key, (step, who, slot, goal)))
    return [entry for _, entry in sorted(out)]


def gear_plan(name, squad, player_level):
    """
    Args:
        name (str): CharacterKit cn, AVATAR for the avatar
        squad (iterable[str]): Names of its squad, itself included
        player_level (int): 星识等级

    Returns:
        GearPlan | None: None if the game recommends nothing yet
    """
    from tasks.tool.team_guide import make_squad
    kit = CharacterKit.find_or_none(name)
    advice = GearAdvice.of(kit.id, player_level) if kit is not None else None
    if advice is None:
        return None
    plan = GearPlan(pieces={slot: Gear.find(ident) for slot, ident in enumerate(advice.gear, start=1)})
    plan.set = plan.game_set = advised_set(plan.pieces)
    plan.weapons = element_weapons(int(kit.element or 0), player_level)
    carry = make_squad(squad).main
    if carry is None or carry.name == kit.cn or plan.set not in (SET_DIRECT, SET_OVERLOAD):
        return plan
    wanted = SET_OVERLOAD if carry.overload else SET_DIRECT
    if wanted == plan.set:
        return plan
    pieces = set_pieces(wanted, int(kit.element or 0), player_level)
    if pieces:
        plan.pieces.update(pieces)
        plan.set = wanted
        plan.source = 'carry'
    return plan


def gear_stage(missing, sources):
    """
    The stage of 武备获取 to run: the one whose pool holds the most of the missing pieces, counted once per character
    that misses it.

    Args:
        missing (list[Gear]): Pieces missing, all planned characters together
        sources (list[Source]): Stages at the difficulty they are fought

    Returns:
        Source | None: None if no stage gives any of them
    """
    wanted = [(sum(piece.id in source.gear for piece in missing), source) for source in sources if source.gear]
    count, source = max(wanted, key=lambda w: w[0], default=(0, None))
    return source if count else None
