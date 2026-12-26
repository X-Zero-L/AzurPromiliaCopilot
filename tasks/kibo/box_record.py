"""
What the 奇波盘点 read of 奇波小屋: config/<config name>.kibo_box.json, every kibo of every house with its verdict.

    record = BoxRecord.for_config(self.config)
    record.house_set(3, rows)
    record.judge(keep=1)
    record.save()
    for kibo in record.best(20):
        ...
"""
import time
from collections import Counter
from dataclasses import asdict, dataclass, field, fields, replace
from typing import Dict, Iterable, List, Sequence, Tuple

from module.base.server_day import server_day
from module.config.config_file import ConfigFile
from tasks.kibo.box_rules import KiboRecord, parse_kibo_genes
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.value import (
    ATTR_NAME, COMBAT, FACTOR_GOLD, PARTNER, SPECIAL, STAT_ATTR, UNKNOWN, ValueContext, grade_rank, judge)

# Verdicts of the report, in its order
REPORT_VERDICTS = (SPECIAL, COMBAT, PARTNER)
# A kibo of this level was raised by somebody
RAISED_LEVEL = 20
# Released kibo kept in the record
RELEASED_LIMIT = 500
# Kibo a day that give the reward of a release. Live 12-25 (CN): 26 kibo on five pages gave one each, the next page of
# ten showed 4. The texts have 今日奇波放生额外奖励已达上限 and 当日放生可获得星结徽记已达上限, the tables no number
RELEASE_REWARDS = 30


@dataclass
class BoxKibo:
    house: int
    row: int
    col: int
    # The number under the kibo: a slot that still shows it holds the same kibo, it is not read again
    score: int = 0
    species_id: int = 0
    name: str = ''
    level: int = 0
    stats: Dict[str, str] = field(default_factory=dict)
    genes: List[str] = field(default_factory=list)
    shiny: bool = False
    starlight: bool = False
    rare: bool = False
    crown: bool = False
    # A crown of any colour. False in records before 12-25: a kibo is read again before a release
    any_crown: bool = False
    # Factors on a gold chip, whatever name was read on them. 0 in records before 12-26, as above
    gold: int = 0
    locked: bool = False
    # Carried by a character, or on duty in the homestead
    used: bool = False
    working: bool = False
    # Unix time of the look that told these two, 0 if there was none since a task of APC last gave a kibo of this
    # species a place, see marks_drop(): only the 放生 mode shows them
    marked: int = 0
    # Parts of the panel that were not read (KiboRecord.unread)
    unread: List[str] = field(default_factory=list)
    # Times it was read with the same result
    reads: int = 0
    verdict: str = UNKNOWN
    reasons: List[str] = field(default_factory=list)

    @classmethod
    def of_record(cls, record: KiboRecord, house: int, row: int, col: int, score: int) -> 'BoxKibo':
        return cls(
            house=house, row=row, col=col, score=score, species_id=record.species_id, name=record.species_name,
            level=record.level, stats=dict(record.stats), genes=list(record.genes), shiny=record.is_shiny,
            starlight=record.is_starlight, rare=record.is_rare, crown=record.has_crown, any_crown=record.any_crown,
            gold=record.has_gold_factor, locked=record.is_locked,
            used=record.is_in_team, working=record.is_working, unread=list(record.unread), reads=1)

    @property
    def slot(self) -> Tuple[int, int, int]:
        return self.house, self.row, self.col

    def kibo_record(self) -> KiboRecord:
        return KiboRecord(
            species_id=self.species_id, species_name=self.name, is_shiny=self.shiny, is_starlight=self.starlight,
            is_rare=self.rare, has_crown=self.crown, any_crown=self.any_crown, is_locked=self.locked,
            is_in_team=self.used, is_working=self.working, stats=dict(self.stats), genes=list(self.genes),
            has_gold_factor=self.gold, level=self.level, unread=tuple(self.unread))

    def found(self) -> 'BoxKibo':
        """
        The kibo without the factor every one of its species has: 锐不可当 of 小浮蝶 is gold and tells nothing. Of
        several innate factors a species gets one at random, there a gold one was found.
        """
        species = KiboSpecies.instances.get(self.species_id)
        own = species.innate_dna if species is not None and len(species.innate_dna) == 1 else ()
        genes = [(text, gene) for text in self.genes for gene in parse_kibo_genes(text)]
        gold = sum(gene.dna_id in own and gene.rarity >= FACTOR_GOLD for _, gene in genes)
        return replace(self, genes=[text for text, gene in genes if gene.dna_id not in own],
                       gold=max(self.gold - gold, 0))

    def same_read(self, other: 'BoxKibo') -> bool:
        """If two reads tell the same kibo: everything a decision rests on"""
        return all(getattr(self, name) == getattr(other, name) for name in (
            'score', 'species_id', 'name', 'level', 'stats', 'genes', 'shiny', 'starlight', 'rare', 'crown',
            'any_crown', 'gold', 'unread'))

    def text(self) -> str:
        return (f'{self.house:02d}号小屋 {self.row + 1}排{self.col + 1}列 {self.name} Lv.{self.level}: '
                f'{"，".join(self.reasons)}')

    def full_text(self) -> str:
        """With all grades and factors, what the log of a release needs"""
        stats = ' '.join(f'{ATTR_NAME[attr]}{self.stats.get(key, "?")}' for key, attr in STAT_ATTR.items())
        return (f'{self.house:02d}号小屋 {self.row + 1}排{self.col + 1}列 {self.name} Lv.{self.level} '
                f'评分{self.score} {stats} 因子 {"、".join(self.genes) or "无"}')


def marks_drop(config, species: int | str = 0):
    """
    To be called before a kibo is put in a squad, a duel deck, on the ranch or to work: nobody knows any more who of its
    species is free, until KiboBox looks at the pills again.

    Args:
        config:
        species: Its KiboSpecies id or CN name. If it is not known no kibo of the box counts as looked at
    """
    file = ConfigFile(config, 'kibo_box')
    if not file.exists():
        return
    record = BoxRecord(file)
    ids = {s.id for s in KiboSpecies.instances.values() if species in (s.id, s.cn)}
    kibo = [k for k in record.kibo if k.marked and (not ids or k.species_id in ids)]
    for k in kibo:
        k.marked = 0
    if kibo:
        record.save()


class BoxRecord:
    def __init__(self, file: ConfigFile):
        self.file = file
        data = file.load()
        names = {f.name for f in fields(BoxKibo)}
        # House -> kibo of it, house -> unix time of the last full look
        self.houses: Dict[int, List[BoxKibo]] = {}
        self.times: Dict[int, int] = {}
        for house, row in (data.get('houses') or {}).items():
            self.times[int(house)] = int(row.get('time', 0))
            self.houses[int(house)] = [BoxKibo(**{k: v for k, v in kibo.items() if k in names})
                                       for kibo in row.get('kibo') or []]
        # What 自动放生 let go: {'time', 'species_id', 'text'}, newest last
        self.gone: List[dict] = list(data.get('released') or [])
        # The game day on which 放生确认 gave less than one reward a kibo
        self.reward_day: str = str(data.get('reward_day') or '')
        # Runs in a row that ended because the kibo selected were not those of the list
        self.differs: int = int(data.get('differs') or 0)
        # The last count of every house: {'time', 'occupied', 'capacity'}, {} if there is none. 'time' is from before
        # the first house, so whatever came in later, caught or hatched or given, is not in it
        self.fill: Dict[str, int] = dict(data.get('fill') or {})

    @classmethod
    def for_config(cls, config) -> 'BoxRecord':
        return cls(ConfigFile(config, 'kibo_box'))

    def save(self):
        self.file.save({'houses': {
            str(house): {'time': self.times.get(house, 0), 'kibo': [asdict(k) for k in kibo]}
            for house, kibo in sorted(self.houses.items())}, 'released': self.gone[-RELEASED_LIMIT:],
            'reward_day': self.reward_day, 'differs': self.differs, 'fill': self.fill})

    @property
    def kibo(self) -> List[BoxKibo]:
        return [kibo for _, house in sorted(self.houses.items()) for kibo in house]

    def at(self, house, row, col):
        return next((k for k in self.houses.get(house, ()) if (k.row, k.col) == (row, col)), None)

    def house_set(self, house: int, kibo: Iterable[BoxKibo], now=None):
        """The kibo of a house just looked through; one read the same as before counts one read more"""
        out = []
        for new in kibo:
            old = self.at(house, new.row, new.col)
            if old is not None and old is not new and old.same_read(new):
                new.reads = old.reads + 1
            out.append(new)
        self.houses[house] = out
        self.times[house] = int(time.time() if now is None else now)

    def due(self, houses: Sequence[int], days: float, now=None) -> List[int]:
        """Houses not looked through for `days`, the longest ago first"""
        now = time.time() if now is None else now
        late = [h for h in houses if now - self.times.get(h, 0) >= days * 86400]
        return sorted(late, key=lambda h: (self.times.get(h, 0), h))

    def replace(self, new: BoxKibo):
        """The kibo of a slot read again"""
        self.houses[new.house] = [new if k.slot == new.slot else k for k in self.houses[new.house]]

    def released(self, house: int, kibo: Iterable[BoxKibo], now=None):
        """Kibo gone from a house. Their slots stay empty, the others keep their places (live 12-25)"""
        kibo = list(kibo)
        if not kibo:
            return
        now = int(time.time() if now is None else now)
        self.gone += [{'time': now, 'species_id': k.species_id, 'text': k.full_text()} for k in kibo]
        slots = {k.slot for k in kibo}
        self.houses[house] = [k for k in self.houses[house] if k.slot not in slots]

    def look_again(self, houses: Iterable[int]) -> Dict[int, int]:
        """
        Forget when these houses were looked through, on disk as well: before a release, which may break off with kibo
        gone that are still recorded here.

        Returns:
            dict[int, int]: The times, to put back when all of them are as planned
        """
        times = {house: self.times.get(house, 0) for house in houses}
        self.times.update(dict.fromkeys(times, 0))
        self.save()
        return times

    def filled(self, fill: Dict[int, int], capacity: int, start: float):
        """
        Args:
            fill: House -> kibo in it, of a count that left no house out
            capacity: Slots of all of them
            start: Unix time before the first house was counted
        """
        self.fill = {'time': int(start), 'occupied': sum(fill.values()), 'capacity': int(capacity)}

    def rewards_left(self, now=None) -> int:
        """Kibo that may still go today with a reward each, as far as APC knows: the player releases by hand as well"""
        today = server_day(now)
        if self.reward_day == today:
            return 0
        return max(RELEASE_REWARDS - sum(server_day(row.get('time', 0)) == today for row in self.gone), 0)

    def rewards_over(self, now=None):
        """The game gives no more for today"""
        self.reward_day = server_day(now)

    def mains(self) -> List[BoxKibo]:
        """
        The kibo the player fights with, the ones partners are for: carried by a character, and the highest of a
        species that was raised at all
        """
        top = {}
        for k in self.kibo:
            if k.species_id and k.level >= RAISED_LEVEL:
                top[k.species_id] = max(top.get(k.species_id, 0), k.level)
        return [k for k in self.kibo if k.used or top.get(k.species_id) == k.level]

    def context(self, keep: int = 1) -> ValueContext:
        return ValueContext.of([k.kibo_record() for k in self.kibo], used=[k.kibo_record() for k in self.mains()],
                               keep=keep)

    def judge(self, keep: int = 1):
        """Verdict of every kibo from all that was read"""
        context = self.context(keep)
        for kibo in self.kibo:
            value = judge(kibo.kibo_record(), context)
            kibo.verdict, kibo.reasons = value.verdict, list(value.reasons)

    def verdict_counts(self) -> Dict[str, int]:
        return dict(Counter(k.verdict for k in self.kibo))

    def valuable(self) -> int:
        return sum(1 for k in self.kibo if k.verdict in REPORT_VERDICTS)

    def best(self, count: int = 20) -> List[BoxKibo]:
        """The kibo worth the player's attention, the best kinds first"""
        rows = [k for k in self.kibo if k.verdict in REPORT_VERDICTS]
        rows.sort(key=lambda k: (REPORT_VERDICTS.index(k.verdict), -max(map(grade_rank, k.stats.values()), default=0),
                                 -len(k.reasons), k.slot))
        return rows[:count]
