"""
Decisions of KiboGrow, pure and offline: which kibo, which growth, how far, what is kept.

The plan is KiboPlanner's (config/<name>.kibo_planner.json): its combat goals name the battle kibo of the active squad
(current_species_id, from TeamSet's team.json) and the build to reach (species_id = final evolution, target_starsoul
nodes of 源脉, target_dna factors). KiboGrow grows nothing the plan does not name.

Game facts this follows (live 12-18, client 35102512):
- 源脉 (the game's 星魂, pet_starsoul) is the tab 源脉 of 奇波喂食: stage I..V (蜕变阶段 x/5), 注能 for a node and
  源脉蜕变 for the last node of a stage, each press spends at once (尤尼, from stage II 源脉果 and 回响 too).
  A stage asks a kibo level (前往升级 below it): 0, 50, 60, 70, 80. 回响 are asked by the 源脉蜕变 of stage II on and
  by the last 注能 of IV and V, 21 in all for a rare line; the bag has only those of its own line. A press the bag
  does not pay is refused with a toast, nothing is lost.
- 进化 is the badge of the portrait, its dialog says 奇波成长不可逆转; species with evoItems need the item. Off by
  default and done last: 潜能训练 takes a partner of the same form, so players train before they evolve. 源脉 (the
  same track for the whole family) and factors do not depend on the form.
- 潜能训练 releases its partner kibo (陪练奇波将被放生): off by default, see train.py. Potential also rises by the
  potential fruits (波力果 ... 灵晶果) fed like experience.
- 因子果实 gives the factor its description names (好胜之果 is 好胜·普通 or 好胜·优良, same name): fed only when it is
  a factor the plan or the species recommends and the kibo has a free slot (8 at most, no replacing).
- 因子突变 spends a charge of the kibo (x2 on the button) without a confirm: below 8 factors it adds a random factor.
"""
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from module.base.lang import game_lang
from tasks.item.keywords import Item
from tasks.kibo.keywords import KiboDna, KiboSpecies, KiboStarSoul
from tasks.kibo_planner import catalog
from tasks.kibo_planner.model import KiboGoal, KiboPlan
from tasks.planner.gear import is_carry
from tasks.planner.model import UNI

# Factors a kibo holds at most (奇波因子果 系统说明: 每只奇波最多拥有8个因子)
FACTOR_SLOTS = 8
# Roman numerals of the 源脉 stage above 蜕变阶段
STAGES = 5


@dataclass
class GrowTarget:
    """One kibo of the plan and how far it grows."""
    goal: KiboGoal
    # Species of the kibo as the plan last knew it, and the final one of its build
    species: KiboSpecies
    final: KiboSpecies
    # 源脉 nodes to reach (pet_starsoul nodes of its track, 0..21)
    starsoul: int = 21
    # Factors (KiboDna ids) the plan asks for, then the ones the species recommends
    target_dna: Tuple[int, ...] = ()
    recommend_dna: Tuple[int, ...] = ()

    @property
    def name(self):
        return self.species.cn

    @property
    def family(self) -> Tuple[int, ...]:
        return tuple(s.id for s in catalog.family_chain(self.species.id))


def grow_targets(plan: KiboPlan, carry: bool = False) -> List[GrowTarget]:
    """
    The kibo KiboPlanner names for growing: its combat goals with an owned kibo, in the plan's order (the active
    squad first). Codex and labour goals are kibo to catch, not to grow: 源脉, factors and potential are combat
    stats, a labour kibo works by its home talents. `carry`: only the one the damage dealer of the
    squad has with it now.
    """
    out = []
    for goal in plan.goals:
        if goal.kind != 'combat_build' or not goal.current_species_id:
            continue
        species = KiboSpecies.instances.get(int(goal.current_species_id))
        final = KiboSpecies.instances.get(int(goal.species_id)) or species
        if species is None:
            continue
        out.append(GrowTarget(
            goal=goal, species=species, final=final, starsoul=int(goal.target_starsoul or 0),
            target_dna=tuple(int(d) for d in goal.dna_ids or ()),
            recommend_dna=tuple(final.dna_recommend or species.dna_recommend or ()),
        ))
    if carry:
        # TeamSet's queue is of kibo that nobody carries yet
        out = [target for target in out if ':queue:' not in target.goal.goal_id]
        squad = [target.goal.owner for target in out]
        out = [target for target in out if is_carry(target.goal.owner, squad)]
    return out


def kibo_replaced(queue: Sequence[dict], owner: str, species: KiboSpecies) -> str:
    """
    The kibo TeamSet puts in the place of the one `owner` carries as soon as it has the level, '' if none does: what
    goes into the 源脉 of the one it carries does not come back. `queue`: team.json kibo_targets.
    """
    return next((line.get('kibo', '') for line in queue
                 if line.get('member') == owner and line.get('current') == species.cn), '')


def target_of(targets: Sequence[GrowTarget], species: Optional[KiboSpecies]) -> Optional[GrowTarget]:
    """The target a kibo read on the device belongs to: the same evolution family."""
    if species is None:
        return None
    for target in targets:
        if species.id in target.family:
            return target
    return None


def species_by_name(text: str) -> Optional[KiboSpecies]:
    """A kibo name read on 奇波喂食 (exact, or one wrong character) to its species."""
    text = (text or '').strip()
    if not text:
        return None
    by_name = {}
    lang = game_lang()
    for s in sorted(KiboSpecies.instances.values(), key=lambda s: s.id):
        by_name.setdefault(s.text(lang), s)
    if text in by_name:
        return by_name[text]
    near = [n for n in by_name if len(n) == len(text) and sum(a != b for a, b in zip(text, n)) <= 1]
    return by_name[near[0]] if len(near) == 1 else None


"""
Evolution
"""


def evolve_next(species: KiboSpecies, target: GrowTarget, level: int) -> Optional[KiboSpecies]:
    """
    The species to evolve into now, None if the kibo stays: it is the final of the plan already, below the level of
    the next stage, or the next stage is not on the way to the plan's final species.
    """
    chain = [s.id for s in catalog.family_chain(species.id)]
    if not species.evo_next or species.id not in chain or target.final.id not in chain:
        return None
    if chain.index(species.id) >= chain.index(target.final.id):
        return None
    if level < species.evo_level_need:
        return None
    return KiboSpecies.instances.get(species.evo_next)


def evolve_items(species: KiboSpecies) -> Dict[tuple, int]:
    """Items an evolution takes, {(table, id): count}."""
    out = {}
    for row in species.evo_items or ():
        table, ident, count = row
        out[(table, int(ident))] = out.get((table, int(ident)), 0) + int(count)
    return out


"""
源脉 (星魂)
"""


def vein_track(species: KiboSpecies) -> Optional[KiboStarSoul]:
    return KiboStarSoul.instances.get(species.starsoul_id) if species.starsoul_id else None


def vein_target(track: Optional[KiboStarSoul], nodes: int, highest: int = 5) -> Tuple[int, bool]:
    """
    Where 源脉 stops for a plan of `nodes` nodes: (stage, whether its 源脉蜕变 is pressed too).

    The screen shows the stage, not the node inside it, so the target is in stages: the stage of the last node
    planned, and its 源脉蜕变 only if that node is the stage's last. (0, False) grows nothing. `highest`: no stage
    beyond this one, which is finished.
    """
    if track is None or nodes <= 0:
        return 0, False
    real = [n for n in track.nodes if n.type in (1, 2)]
    if not real:
        return 0, False
    last = real[min(nodes, len(real)) - 1]
    if last.group > highest:
        return highest, True
    return last.group, last.type == 2


def vein_cost(track: Optional[KiboStarSoul], stage: int, item: tuple = ('currency', 2)) -> int:
    """Most of `item` one press of `stage` can take (the node inside it is not on screen): the budget kept per press."""
    if track is None:
        return 0
    costs = [dict(((t, int(i)), int(c)) for t, i, c in n.cost).get(item, 0)
             for n in track.nodes if n.group == stage and n.type in (1, 2)]
    return max(costs, default=0)


def vein_unlock_level(track: Optional[KiboStarSoul], stage: int) -> int:
    if track is None:
        return 0
    return min((n.unlock_level for n in track.nodes if n.group == stage), default=0)


def vein_presses(track: Optional[KiboStarSoul], stage: int, last: int) -> int:
    """Presses there are at most from the first node of `stage` to the end of stage `last`."""
    return sum(1 for n in track.nodes if stage <= n.group <= last and n.type in (1, 2)) if track is not None else 0


def vein_node(species: KiboSpecies, stage: int, node: int):
    """The press `node` of `stage` (StarSoulNode), from 1, None for 0: not known"""
    return next((n for n in catalog.starsoul_nodes(species) if (n.group, n.node) == (stage, node)), None)


def vein_short(species: KiboSpecies, node, stock: Dict[tuple, int]) -> Dict[tuple, int]:
    """
    What the bag lacks for a press, {(table, id): count}. Not 尤尼, which are read on the page (VeinBudget), and not
    what `stock` does not know.
    """
    if node is None:
        return {}
    return {item: count - stock[item] for item, count in catalog.starsoul_node_cost(species, node).items()
            if item != UNI and stock.get(item, count) < count}


def vein_unpaid(species: KiboSpecies, stage: int, stock: Dict[tuple, int]) -> Dict[int, set]:
    """
    The 注能 of `stage` the bag does not pay, by what tells them on the page: node -> the items it lacks that no 注能
    takes which the bag pays. In stage V four of them take 完美的源脉果: with 7 of these the tip does not tell the one
    for 5 from those for 10
    """
    nodes = [n for n in catalog.starsoul_nodes(species) if n.group == stage and n.type == 1]
    short = {n.node: set(vein_short(species, n, stock)) for n in nodes}
    paid = {item for n in nodes if not short[n.node] for item in catalog.starsoul_node_cost(species, n)}
    return {node: items - paid for node, items in short.items() if items - paid}


def vein_others(species: KiboSpecies, stage: int, node: int) -> set:
    """The items other 注能 of `stage` take and `node` does not: one of them on the page, and it is not `node`"""
    own = set(catalog.starsoul_node_cost(species, vein_node(species, stage, node)))
    return {item for n in catalog.starsoul_nodes(species) if n.group == stage and n.type == 1
            for item in catalog.starsoul_node_cost(species, n)} - own - {UNI}


def vein_wait_text(species: KiboSpecies, stage: int, node: int, short: Dict[tuple, int], lang: str = 'zh-CN') -> str:
    """星云伊欧 源脉 4 阶 3/4，还缺 2 个「星云伊欧的回响」"""
    zh = lang == 'zh-CN'
    press = vein_node(species, stage, node)
    place = catalog.starsoul_place(species, stage, node)
    items = [(Item.find_or_none(ident), count) for (_, ident), count in short.items()]
    if zh:
        lack = '、'.join(f'{count} 个「{item.cn if item else "?"}」' for item, count in items)
        return f'{species.cn} 源脉 {place}，{"蜕变" if press is not None and press.type == 2 else ""}还缺 {lack}'
    lack = ', '.join(f'{count} "{(item.en or item.cn) if item else "?"}"' for item, count in items)
    return f'{species.en or species.cn}: 源脉 stage {place.replace(" 阶", ",")} waits for {lack}'


@dataclass
class VeinBudget:
    """尤尼 a 源脉 run may spend: what was read minus the reserve, paid down by each press."""
    uni: int
    reserve: int
    spent: int = 0
    # From the screen, not from the stock of an earlier read
    read: bool = False

    def allows(self, cost: int) -> bool:
        return self.uni - self.spent - cost >= self.reserve

    def pay(self, cost: int):
        self.spent += cost


"""
Factors
"""

FACTOR_QUOTE = re.compile(r'[「『\[](.+?)[」』\]]')


def dna_text(dna, lang):
    """The name of a factor in a language, its dot as · (勇敢・普通 of the JP client too)"""
    return dna.text(lang).replace('・', '·')


def dna_by_name(text: str) -> Optional[KiboDna]:
    """A factor as the game writes it (好胜·优良, 伺机而动), OCR dots normalised."""
    text = (text or '').strip().replace(' ', '')
    for dot in '.・-—':
        text = text.replace(dot, '·')
    if not text:
        return None
    lang = game_lang()
    for dna in KiboDna.instances.values():
        if dna_text(dna, lang) == text:
            return dna
    # The dot of 机敏·普通 read as nothing
    for dna in KiboDna.instances.values():
        name = dna_text(dna, lang)
        if '·' in name and name.replace('·', '') == text:
            return dna
    return None


def fruit_dna(description: str) -> Optional[KiboDna]:
    """The factor of a 因子果实 card from its description: 使奇波获得因子「好胜·优良」。"""
    found = FACTOR_QUOTE.search(description or '')
    return dna_by_name(found.group(1)) if found else None


def dna_trait(dna: KiboDna) -> str:
    """The trait of a graded factor (好胜 of 好胜·优良), the whole name of an ungraded one."""
    return dna.cn.split('·')[0]


def factor_fruit_wanted(fruit: KiboDna, owned: Sequence[KiboDna], target: GrowTarget) -> bool:
    """
    If a 因子果实 is fed to the kibo: its factor is planned (target_dna) or recommended for the build, the kibo has a
    free slot, and it holds no factor of the same trait as good or better.
    """
    if len(owned) >= FACTOR_SLOTS:
        return False
    if fruit.id not in target.target_dna and fruit.id not in target.recommend_dna:
        return False
    for dna in owned:
        if dna.id == fruit.id:
            return False
        if dna_trait(dna) == dna_trait(fruit) and dna.rarity >= fruit.rarity:
            return False
    return True


@dataclass
class MutationStop:
    """Stop rule of 因子突变 (random): the target factor is there, the charges or the run's budget are spent."""
    budget: int
    used: int = 0
    reason: str = ''

    def next_roll(self, charges: int, owned: Sequence[KiboDna], target: GrowTarget) -> bool:
        owned_ids = {d.id for d in owned}
        if target.target_dna and set(target.target_dna) <= owned_ids:
            self.reason = 'target_reached'
        elif charges <= 0:
            self.reason = 'no_charge'
        elif self.used >= self.budget:
            self.reason = 'budget'
        elif len(owned) >= FACTOR_SLOTS:
            # A full kibo rolls a replacement, that choice is MutationChoice
            self.reason = ''
            return True
        else:
            self.reason = ''
            return True
        return False


def default_gold_genes(min_rarity=5):
    """
    Returns:
        set[int]: Factors never given away for another one: from rarity 5 (卓越), 6 are the special ones
    """
    return {d.id for d in KiboDna.instances.values() if d.rarity >= min_rarity}


def mutation_keep(old: Optional[KiboDna], new: Optional[KiboDna], target: GrowTarget,
                  gold: Optional[Iterable[int]] = None) -> bool:
    """
    A replacing mutation of a full kibo: keep the new factor only if it is planned, or better than the old one
    and the old one is neither gold (卓越 / 传说) nor planned. Unreadable means keep the old one.
    """
    if old is None or new is None:
        return False
    gold = set(default_gold_genes() if gold is None else gold)
    if old.id in target.target_dna or old.id in gold:
        return False
    if new.id in target.target_dna:
        return True
    return new.grade_score > old.grade_score


@dataclass
class GrowLog:
    """What one run did to one kibo, for the log and the record file."""
    kibo: str
    actions: List[str] = field(default_factory=list)

    def add(self, text: str):
        self.actions.append(text)
