from dataclasses import dataclass
from typing import NamedTuple, Optional, Tuple

from module.ocr.keyword import Keyword


class LevelStep(NamedTuple):
    level: int
    # Experience from this level to the next one, 0 at the last level
    exp: int
    # 星识等级 the account needs to be at this level (condition 2004 of the game), 0 if none
    player_level: int


class RankStep(NamedTuple):
    """A breakthrough rank (突破) of a 灵子. Characters and kibo have none: their levels need a 星识等级, that is all"""
    rank: int
    # Highest level at this rank
    level_cap: int
    # Cost of the breakthrough to the next rank: ((table, id, amount), ...), () at the last rank
    cost: Tuple[tuple, ...]
    # Needed for the breakthrough to the next rank, 0 if none: the world level (condition 2009, see WorldDifficulty;
    # no 灵子 rank asks for one), 星识等级 (condition 2004)
    world_difficulty: int
    player_level: int


@dataclass(repr=False, eq=False)
class GrowLine(Keyword):
    """
    How one kind of thing levels up: 角色 (GrowLine_1), 奇波 (GrowLine_2), 灵子 of rarity 2 / 3 / 4
    (GrowLine_12 / 13 / 14). The game uses the same curve for every character and every kibo, the same curve and
    ranks for every 灵子 of a rarity. A character's or a kibo's level cap is the 星识等级 its levels need and nothing
    else (no breakthrough: the game's 临阶 ranks of a character need a level but cap none).
    """

    # hero, kibo, soul
    kind: str
    # Rarity of the 灵子, 0 for heroes and kibo
    rarity: int
    levels: Tuple[LevelStep, ...]
    # Breakthrough ranks from the lowest, () if there are none (characters, kibo)
    ranks: Tuple[RankStep, ...]
    # 尤尼 a level-up costs per experience point (game constants HERO / WEAPON / PET_LEVELUP_GOLD, ‱): 0.2 for
    # characters and 灵子, 0 for kibo
    gold_per_exp: float = 0.

    @classmethod
    def hero(cls) -> 'GrowLine':
        return cls.instances[1]

    @classmethod
    def kibo(cls) -> 'GrowLine':
        return cls.instances[2]

    @classmethod
    def soul(cls, rarity) -> 'GrowLine':
        return cls.instances[10 + rarity]

    @property
    def max_level(self) -> int:
        return self.levels[-1].level

    def step(self, level) -> LevelStep:
        return self.levels[min(max(level, 1), self.max_level) - 1]

    def level_limit(self, player_level, rank=None) -> int:
        """
        Args:
            player_level (int): 星识等级 of the account
            rank (int): Breakthrough rank, None to ignore the ranks

        Returns:
            int: Highest level that can be reached
        """
        limit = 1
        for step in self.levels:
            if step.player_level > player_level:
                break
            limit = step.level
        if rank is not None and self.ranks:
            limit = min(limit, self.rank_cap(rank))
        return limit

    def rank_cap(self, rank) -> int:
        for step in self.ranks:
            if step.rank == rank:
                return step.level_cap
        return self.max_level

    def rank_of_cap(self, cap) -> Optional[RankStep]:
        """The lowest rank whose level cap is `cap`, None if no rank has it"""
        for step in self.ranks:
            if step.level_cap == cap:
                return step
        return None

    def exp_to(self, level, exp, target) -> int:
        """
        Args:
            level (int): Current level
            exp (int): Experience already in the current level
            target (int): Level to reach

        Returns:
            int: Experience needed to reach `target`, 0 if already there
        """
        if target <= level:
            return 0
        need = sum(self.step(lv).exp for lv in range(level, min(target, self.max_level)))
        return max(need - exp, 0)

    def level_after(self, level, exp, add, limit) -> Tuple[int, int, int]:
        """
        Args:
            level (int): Current level
            exp (int): Experience already in the current level
            add (int): Experience added
            limit (int): Highest level allowed

        Returns:
            tuple[int, int, int]: (level, experience in that level, experience lost over the limit)
        """
        exp += add
        while level < limit:
            need = self.step(level).exp
            if need <= 0 or exp < need:
                break
            exp -= need
            level += 1
        if level >= limit:
            return level, 0, exp
        return level, exp, 0


@dataclass(repr=False, eq=False)
class ExpItem(Keyword):
    """An experience item: 星脉结晶 for characters and 灵子, 星语果 for kibo. The name is the item name."""

    # common_item id
    item: int
    # Experience one item gives
    exp: int
    # hero_soul (characters and 灵子) or kibo
    target: str
    quality: int

    @classmethod
    def of(cls, target):
        """Experience items of a target, smallest first"""
        return sorted((i for i in cls.instances.values() if i.target == target), key=lambda i: i.exp)

    @property
    def item_keyword(self):
        from tasks.item.keywords import Item
        return Item.find(self.item)


@dataclass(repr=False, eq=False)
class WorldDifficulty(Keyword):
    """
    A world level (世界等级) of the game's world_difficulty table, e.g. 普通 (lv.1-lv.50): condition 2009
    (WorldDifficulty) is met when its level is at most the highest one whose task is finished. 1 and 2 have no task
    (met from the start); 3 .. 7 name server-side tasks the client has no row for. No character, kibo or 灵子 level
    cap uses it. Not a map's 世界难度 (world_difficulty_city, opened by the 群星的试炼 quests).
    """

    # Level range of the enemies, e.g. 'lv.1-lv.50'
    note: str
    # Quest that unlocks it, 0 if none
    task: int


@dataclass(repr=False, eq=False)
class Soul(Keyword):
    """A 灵子 (soulessence), e.g. 远古秘钥. Its rarity picks its level curve, GrowLine.soul(rarity)."""

    rarity: int
    # Character role (position) its passive is for, 0 for any
    profession: int
    # Exp it gives as level-up material
    fodder_exp: int

    @property
    def line(self) -> 'GrowLine':
        return GrowLine.soul(self.rarity)


@dataclass(repr=False, eq=False)
class TalentRank(Keyword):
    """A 星赐临阶 rank of a character (talent_rank), cn is the character's name; TalentRank.of(hero) gives its ranks"""

    hero: int
    # 1 .. 12, I .. XII on the page
    rank: int
    # The 5 TalentRune ids slotted at this rank, in table order, repeats kept
    runes: Tuple[int, ...]
    # The 临阶 to the next rank: ((table, id, amount), ...), 尤尼 and from VI a boss material; () at the last rank
    cost: Tuple[tuple, ...]
    # Character level this rank asks (rankLevelLimit): 1 for II .. IV, 60, 70, 80, 90, 100 from V
    level: int
    # Raw condition and attributes of the table
    condition: str = ''
    attributes: str = ''
    visible: bool = True

    @classmethod
    def of(cls, hero) -> list:
        """Ranks of a character, the lowest first"""
        return sorted((r for r in cls.instances.values() if r.hero == hero), key=lambda r: r.rank)

    @property
    def rune_keywords(self) -> list:
        return [TalentRune.find(i) for i in self.runes]


@dataclass(repr=False, eq=False)
class TalentRune(Keyword):
    """A 星赐 rune (talent_rune), cn is its item name, e.g. 狼神之影·烁"""

    # common_item id of the rune
    item: int
    # Item rarity: 0 荧, 1 烁, 2 辉, 3 耀, 4 煌
    quality: int
    # The tier of the name, e.g. '烁'
    tier: str
    # 尤尼 to slot it (equipRuneThroughCoin)
    uni: int
    # What slotting it also takes: ((table, id, amount), ...), the particles (currency 700 ..) and items
    cost: Tuple[tuple, ...]
    # (skill slot, levels) the rune raises, () for an attribute rune
    skill: Tuple[int, ...] = ()
    attributes: str = ''
    # 'ATTRGIFT' (属性·星赐) or 'SKILLGIFT' (技能·星赐)
    type: str = ''
    # Obtained as it is (from boxes and drops), else only made (RuneRecipe)
    drop: bool = True

    @classmethod
    def of_item(cls, item) -> Optional['TalentRune']:
        for rune in cls.instances.values():
            if rune.item == item:
                return rune
        return None


@dataclass(repr=False, eq=False)
class RuneRecipe(Keyword):
    """A rune made from runes (talent_rune_compose), id and cn are the made rune item's"""

    # ((table, id, amount), ...)
    materials: Tuple[tuple, ...]
    # Raw unlock condition, e.g. '13044#1#1' (主线委托 stage 1 cleared)
    condition: str = ''


@dataclass(repr=False, eq=False)
class RuneBox(Keyword):
    """An item whose gift list has runes (星赐启辉礼盒, 首领星赐秘礼), id and cn are the item's"""

    # ((table, id, amount), ...) as giftBagReward lists them
    contents: Tuple[tuple, ...]
    # common_item.useType, raw
    use_type: int = 0


@dataclass(repr=False, eq=False)
class Gear(Keyword):
    """
    A piece of gear (accessory), cn is its name, e.g. 卓行先锋之戒 (the 装备替换 page adds +level). levels[n] is the
    cost from level n to n + 1, () at the max level.
    """

    # 0 .. 4
    rarity: int
    # 1 weapon, 2 body, 3 legs, 4 earring, 5 ring (accessory.type)
    slot: int
    # accessory.setId, 0 if none
    set: int
    position: int
    # Costs to the next level per level: (((table, id, amount), ...), ...)
    levels: Tuple[Tuple[tuple, ...], ...]
    element: int = 0

    @property
    def max_level(self) -> int:
        return len(self.levels) - 1

    def cost(self, level, target=None) -> dict:
        """
        Args:
            level (int): Current level
            target (int): Level to reach, the max level if None

        Returns:
            dict: (table, id) -> amount from `level` to `target`
        """
        target = self.max_level if target is None else min(target, self.max_level)
        out = {}
        for step in self.levels[level:target]:
            for table, ident, amount in step:
                out[(table, ident)] = out.get((table, ident), 0) + (amount or 0)
        return out


@dataclass(repr=False, eq=False)
class GearQuality(Keyword):
    """A 品阶 of gear (accessory_quality): 新手, 进阶, 精良, 史诗, 传奇"""

    # Share of the attributes it gives, ‱
    value: int


@dataclass(repr=False, eq=False)
class GrowConstant(Keyword):
    """A numeric game constant for growth & cultivation (game / grow_constants)"""

    key: str = ''
    value: int = 0

    @classmethod
    def get(cls, key: str, default: int = 0) -> int:
        for item in cls.instances.values():
            if item.key == key:
                return item.value
        return default



@dataclass(repr=False, eq=False)
class GearSet(Keyword):
    """A gear set (accessory_set), Gear.set is its id"""

    # ((pieces worn, skill id), ...)
    skills: Tuple[Tuple[int, int], ...] = ()


@dataclass(repr=False, eq=False)
class GearMain(Keyword):
    """The attributes of a piece of gear by level (accessory_main), its id is the one of the Gear"""

    # ((name in the game, its value at level 0, 1, ..), ...): 攻击 a number, 攻击% and the like a share in ‱. The page
    # shows them with the share of the 品阶 on top
    stats: Tuple[Tuple[str, Tuple[int, ...]], ...]


@dataclass(repr=False, eq=False)
class GearAdvice(Keyword):
    """The gear the game recommends for a character from a 星识等级 on (accessory_recommend)"""

    # CharacterKit id
    hero: int
    # 星识等级: 15, 30, 45
    level: int
    # Gear ids of the slots 1 .. 5: weapon, body, legs, earring, ring
    gear: Tuple[int, ...]

    @classmethod
    def of(cls, hero, player_level):
        """
        Returns:
            GearAdvice | None: The highest row this 星识等级 reached, None below the first
        """
        rows = [r for r in cls.instances.values() if r.hero == hero and r.level <= player_level]
        return max(rows, key=lambda r: r.level, default=None)
