"""
KiboGrow (奇波养成执行): grows the battle kibo KiboPlanner names, on the device, within the plan and the reserves.

Order for each kibo of the active squad (the plan's combat goals), all on 奇波喂食 opened from 角色 like Grow's
TeamKibo, and on 奇波小屋 for 因子突变:
1. 进化 to the next stage on the way to the plan's final species, when the level allows and the item is there.
2. 源脉 (星魂) up to the plan's stage, a press only while 尤尼 stays above the reserve after the most the stage's
   node can take, with PlanFirst also above what the characters of the growth plan still take; 前往升级 (the kibo
   level) or 源脉果 or 回响 that are short end it. The screen shows the stage, not the node in it, so the presses are
   counted from run to run (`vein` of the record): what the next one takes is known before the tap, and KiboPlanner
   plans only the rest. Not for a kibo that TeamSet is about to replace.
3. 因子果实 of a planned or recommended factor the kibo does not hold as good, into a free slot.
4. 因子突变 charges, while the plan's target factor is missing and up to the day's budget.
潜能训练 (tasks/kibo_grow/train_page.py, off by default: it uses partner kibo up) comes before 进化, for the kibo in
TeamSet's leveling queue as well. Levels are Grow's (TeamKibo).

Follows Grow (tasks/grow/grow.py): one state loop per screen, the plan decides in tasks/kibo_grow/plan.py.
"""
import re
import time

import numpy as np

from alasio.base.scheduler.task_entry import alasio_task
from alasio.base.timer import Timer
from alasio.ext.cache import cached_property
from alasio.logger import logger

from assets.base.page.asset import MENU_BACK
from assets.base.popup.asset import POPUP_CONFIRM
from assets.grow.character.asset import DETAIL_TAB_ON
from assets.grow.kibo.asset import FEED_BUTTON, FEED_CHECK, KIBO_CHECK, KIBO_DETAIL, TEAM_CHECK
from assets.grow.kibo.asset import FEED_CONFIRM, FRUIT_CHECK
from assets.kibo_grow.asset import (
    EVOLVE_CHECK, FACTOR_DETAIL, FACTOR_FRUIT, FACTOR_NEW, MUTATION_APPLY, MUTATION_BUTTON, MUTATION_KEEP,
    MUTATION_REPLACE, MUTATION_RESULT, VEIN_BREAK, VEIN_INFUSE, VEIN_LEVEL, VEIN_STAGE, VEIN_TAB_ON)
from module.base.button import ClickButton
from module.base.lang import game_lang
from module.base.server_day import server_day
from module.base.words import has_any_word
from module.config.config_file import ConfigFile
from module.ocr.ocr import Digit, Ocr, TotalCounter
from tasks.base.page import page_kibo
from tasks.grow.character import POPUP_BLANK
from tasks.grow.kibo import KIBO_SPRITE
from tasks.item.keywords import Item
from tasks.kibo.box_record import BoxRecord
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo_planner import catalog
from tasks.kibo_planner.model import kibo_plan_load
from tasks.planner.model import UNI, key_text, plan_load, plan_save, plan_unsure, uni_ahead
from tasks.planner.scan import PlannerScan

from .feed import cjk
from .plan import (
    FACTOR_SLOTS, STAGES, GrowLog, GrowTarget, MutationStop, VeinBudget, dna_by_name, factor_fruit_wanted, fruit_dna,
    mutation_keep, evolve_items as evolve_items_of, evolve_next,
    grow_targets, kibo_replaced,
    target_of, vein_cost, vein_node, vein_others, vein_presses, vein_short, vein_target, vein_track,
    vein_unlock_level, vein_unpaid, vein_wait_text)
from .train import kibo_named, queue_rows, training_open
from .train_page import KiboTrain

# 奇波喂食: the evolution badge on the portrait
EVOLVE_BADGE = ClickButton((1212, 158, 1246, 194), name='EVOLVE_BADGE')
# 奇波喂食: the factor chips under the radar open 因子详情, every factor in 2 columns. The popup moves with its rows
# (title y 248 / 349 / 436 for 4 / 3 / 2 rows), each row's names 52 + 101 * row below the title. The chips themselves
# show 3 rows and the 星识 notice of a capped kibo covers the third, so the popup is what is read.
FACTOR_LIST = ClickButton((790, 532, 1000, 558), name='FACTOR_LIST')
FACTOR_DETAIL_CLOSE = ClickButton((960, 190, 1060, 250), name='FACTOR_DETAIL_CLOSE')
FACTOR_COLUMNS = (230, 465)
# 奇波喂食 fruits: the cards of 因子果实 below their label, 2 per row
FACTOR_CARD_X = (40, 315)
FACTOR_CARD_PITCH = 125
# Tabs of 奇波喂食
FRUIT_TAB = ClickButton((460, 18, 640, 48), name='FRUIT_TAB')
VEIN_TAB = ClickButton((640, 18, 830, 48), name='VEIN_TAB')
# 源脉: the stage (蜕变阶段 1/5), the attack it shows (each press raises it), the first material
OCR_VEIN_STAGE = TotalCounter((1022, 79, 1052, 96), totals=(STAGES,), name='OCR_VEIN_STAGE')
OCR_VEIN_ATK = Digit((1000, 414, 1080, 440), name='OCR_VEIN_ATK')
VEIN_MATERIALS = tuple(ClickButton((x - 30, 552, x + 30, 592), name=f'VEIN_MATERIAL_{i}')
                       for i, x in enumerate((1012, 1045, 979, 1078, 946)))
# 源脉: a point in each petal near its tip, clockwise. That of a finished stage is white (230 to 236, 249 to 252, 254),
# half filled grey (187, 193, 192), empty (138, 146, 160), and blue (184, 215, 240) for a moment after a press
VEIN_PETALS = ((1040, 157), (1096, 241), (1048, 329), (953, 303), (948, 196))
VEIN_PETAL_DONE = 230
# 源脉: the panel of what the next press gives (stats of a 注能, skills of a 源脉蜕变)
VEIN_PANEL = (790, 405, 1240, 545)
# 编队 of a kibo: its box, "05奇波小屋5号", two digits and then the name, which the player may choose (01 7Home)
OCR_TEAM_BOX = Ocr((190, 520, 340, 552), name='OCR_TEAM_BOX')
# 奇波小屋: 因子突变 charges of the selected kibo (x2)
OCR_MUTATION_CHARGES = Digit((898, 657, 930, 680), name='OCR_MUTATION_CHARGES')
# 因子突变 result: the factor it added; a full kibo's roll: the old factor above, the new one below
OCR_MUTATION_FACTOR = Ocr((452, 364, 870, 394), name='OCR_MUTATION_FACTOR')
OCR_MUTATION_OLD = Ocr((445, 248, 700, 276), name='OCR_MUTATION_OLD')
OCR_MUTATION_NEW = Ocr((445, 428, 700, 456), name='OCR_MUTATION_NEW')
# Days a growth plan tells what the characters take
PLAN_DAYS = 3
# The text of a 提示 dialog, read only once the dialog is there, to confirm only the dialog expected
OCR_POPUP_TEXT = Ocr((300, 338, 980, 374), name='OCR_POPUP_TEXT')


def panel_changed(before, after, pixels=100):
    """
    If two crops of the same panel differ: more than `pixels` pixels changed strongly. Live 12-18: a 注能 changing
    the stats' digits 271, a 源脉蜕变 489, the glow of the same panel 20, a still one 0.
    """
    if before is None or after is None or before.shape != after.shape:
        return False
    diff = np.abs(before.astype(np.int16) - after.astype(np.int16)).max(axis=2)
    return int((diff > 60).sum()) > pixels


def box_number(text):
    """The two digits before the name of a box, never one of the name: 「01 7Home」, 「我的3号」"""
    found = re.match(r'\W*(\d{2})', text or '')
    return int(found.group(1)) if found else 0


class KiboGrow(KiboTrain, PlannerScan):
    """
    Pages:
        in: Any
        out: page_kibo or page_character
    """

    plan = None
    # If this run trains, and if a later one does instead
    training = False
    train_later = False

    @property
    def record(self):
        return ConfigFile(self.config, 'kibo_grow')

    """
    Reading 奇波喂食
    """

    def factors_parse(self):
        """
        Returns:
            list[KiboDna] | None: The factors of 因子详情 on the current screenshot, None if one of them is not known
        """
        titles = self.match_multi(FACTOR_DETAIL, search=None)
        if not titles:
            return None
        title = (titles[0].area[1] + titles[0].area[3]) // 2
        image = self.device.image
        out = []
        for row in range(4):
            y = title + 52 + 101 * row
            if y > 660:
                break
            for x in FACTOR_COLUMNS:
                ocr = Ocr((x, y - 11, x + 192, y + 11), name='OCR_FACTOR_NAME')
                text = cjk(ocr.ocr_single_line(image))
                dna = dna_by_name(text)
                if dna is None and text.strip('·'):
                    # A card with a name on it, not a free slot
                    logger.info(f'Factor not known: {text}')
                    return None
                if dna is not None and dna not in out:
                    out.append(dna)
        return out

    def factors_read(self):
        """
        Factors of the kibo, from 因子详情, read twice the same.

        Returns:
            list[KiboDna] | None: None if they were not read. That is not a kibo without factors: a fruit fed or a
                mutation rolled for one it has already cannot be undone

        Pages:
            in: 奇波喂食, tab 果实
            out: 奇波喂食, tab 果实
        """
        factors, last = None, None
        stable = Timer(0.6, count=2).start()
        for _ in self.loop(timeout=15):
            if self.appear(FACTOR_DETAIL):
                now = self.factors_parse()
                if now is None or now != last:
                    last = now
                    stable.reset()
                    continue
                if stable.reached():
                    factors = now
                    break
                continue
            if self.appear(FEED_CHECK):
                self.click_interval(FACTOR_LIST, interval=3)
        for _ in self.loop(timeout=15):
            if not self.appear(FACTOR_DETAIL):
                break
            self.click_interval(FACTOR_DETAIL_CLOSE, interval=2)
        logger.attr('Factors', [d.cn for d in factors] if factors is not None else 'not read')
        return factors

    def screen_settle(self, seconds=1.0):
        """Screenshots until `seconds` passed, after a swipe or a page flip whose end shows nothing to wait for."""
        timer = Timer(seconds, count=2).start()
        for _ in self.loop(timeout=seconds + 5):
            if timer.reached():
                break

    def kibo_enter(self):
        """
        Open 奇波喂食 of the kibo of the selected character through 编队, reading on the way the box it lives in.

        Returns:
            int: Box number of the kibo (05 of 05奇波小屋5号), 0 if not read

        Pages:
            in: page_character, tab 详情, the character selected
            out: 奇波喂食 of its kibo
        """
        box = 0
        # The box label fades in with 编队; without it after a while the kibo is still grown, only not mutated
        box_wait = Timer(3, count=5)
        for _ in self.loop(timeout=30):
            if self.appear(FEED_CHECK):
                break
            if self.appear(TEAM_CHECK):
                if not box:
                    box = box_number(OCR_TEAM_BOX.ocr_single_line(self.device.image))
                    box_wait.start()
                if (box or box_wait.reached()) and self.is_kibo_detail():
                    if self.get_interval_timer(KIBO_DETAIL, interval=3).reached():
                        self.device.click(KIBO_DETAIL)
                        self.interval_reset(KIBO_DETAIL, interval=3)
                continue
            if self.appear(DETAIL_TAB_ON):
                if self.get_interval_timer(KIBO_SPRITE, interval=3).reached():
                    self.device.click(KIBO_SPRITE)
                    self.interval_reset(KIBO_SPRITE, interval=3)
                continue
        self.wait_until_stable(FEED_BUTTON)
        logger.attr('KiboBox', box)
        return box

    def tab_set(self, vein):
        """
        Pages:
            in: 奇波喂食
            out: 奇波喂食, tab 源脉 if vein else 果实
        """
        for _ in self.loop(timeout=15):
            if vein and self.appear(VEIN_TAB_ON) and self.appear(VEIN_STAGE):
                break
            if not vein and self.appear(FEED_CHECK) and not self.appear(VEIN_TAB_ON) and self.appear(FEED_BUTTON):
                break
            if self.appear(FEED_CHECK):
                self.click_interval(VEIN_TAB if vein else FRUIT_TAB, interval=3)

    """
    Evolution
    """

    def evolve(self, target: GrowTarget, species, level, score, log: GrowLog):
        """
        Evolve the kibo one stage on the way to the plan's final species, again while the next one is allowed.

        Returns:
            KiboSpecies: The species after

        Pages:
            in: 奇波喂食, tab 果实
            out: 奇波喂食, tab 果实
        """
        for _ in range(3):
            nxt = evolve_next(species, target, level)
            if nxt is None:
                return species
            # Asked for each form, the one just reached may have common ones to train with as well
            why = self.evolve_waits(species, score) if self.config.KiboGrow.Training else ''
            if why:
                log.add(f'可进化 {species.cn} -> {nxt.cn}，先不进化：{why}。不想等可以关掉潜能训练')
                return species
            logger.hr(f'Evolve {species.cn} -> {nxt.cn}', level=3)
            if species.evo_items and not self.items_owned(species):
                log.add(f'进化 {species.cn}->{nxt.cn}: 缺 {species.evo_items}')
                return species
            confirmed = False
            timeout = Timer(20).start()
            for _ in self.loop(timeout=60):
                if self.appear(EVOLVE_CHECK):
                    if self.appear_then_click(POPUP_CONFIRM, interval=3):
                        confirmed = True
                        timeout.reset()
                    continue
                if self.appear(FEED_CHECK) and self.appear(FEED_BUTTON):
                    if confirmed:
                        now, level, score = self.feed_kibo_read()
                        if now is not None and now.id != species.id:
                            break
                        continue
                    if self.click_interval(EVOLVE_BADGE, interval=4):
                        continue
                if timeout.reached():
                    logger.warning('Evolution did not start')
                    return species
                if confirmed and self.click_interval(POPUP_BLANK, interval=3):
                    # Evolution show and its result, closed by taps below
                    continue
            log.add(f'进化 {species.cn} -> {now.cn} (Lv{level}, 消耗 {species.evo_items or "无"})')
            logger.info(f'Evolved {species.cn} -> {now.cn}')
            self.team_record_rename(species.cn, now.cn)
            species = now
        return species

    def items_owned(self, species):
        """
        If the stock KiboPlanner last read (the bag, BagBox / Planner) holds the items of an evolution: 499xxx
        are bought in 闪亮奇珍, an evolution without them is not tried.
        """
        stock = self.plan.stock if self.plan is not None else {}
        for key, count in evolve_items_of(species).items():
            if stock.get(key, 0) < count:
                logger.info(f'Evolution item {key} {stock.get(key, 0)}/{count}')
                return False
        return True

    def team_record_rename(self, old, new):
        """TeamSet's record of the squads names the kibo: an evolved kibo keeps its place under its new name."""
        file = ConfigFile(self.config, 'team')
        data = file.load()
        changed = False
        for squad in (data.get('kibo') or {}).values():
            for name, kibo in list((squad or {}).items()):
                if kibo == old:
                    squad[name] = new
                    changed = True
        if changed:
            file.save(data)

    """
    源脉 (星魂)
    """

    def uni_read(self):
        """
        尤尼 owned, from the tip of the 尤尼 among the materials of 源脉.

        Pages:
            in: 奇波喂食, tab 源脉, a node to press
        """
        for button in VEIN_MATERIALS:
            count = self.tip_count(button, '尤尼')
            if count:
                logger.attr('Uni', count)
                return count
        return 0

    def vein_panel(self):
        x1, y1, x2, y2 = VEIN_PANEL
        return self.device.image[y1:y2, x1:x2].copy()

    def vein_petals(self):
        """
        Returns:
            int: Petals of the finished stages, 0 to 5
        """
        image = self.device.image
        return sum(image[y - 3:y + 4, x - 3:x + 4, 1].mean() > VEIN_PETAL_DONE for x, y in VEIN_PETALS)

    def vein_state(self):
        """
        Returns:
            tuple[int, str, int]: stage, 0 if it is not read or not the one after the petals that are done, button
                ('infuse', 'break', 'level', '' none), attack shown
        """
        image = self.device.image
        stage, _, total = OCR_VEIN_STAGE.ocr_single_line(image)
        if total != STAGES or stage > STAGES:
            stage = 0
        if self.appear(VEIN_INFUSE):
            button = 'infuse'
        elif self.appear(VEIN_BREAK):
            button = 'break'
        elif self.appear(VEIN_LEVEL):
            button = 'level'
        else:
            button = ''
        if button and stage != self.vein_petals() + 1:
            stage = 0
        return stage, button, OCR_VEIN_ATK.ocr_single_line(image)

    def vein_stable(self, stage=0):
        """
        Args:
            stage (int): The only one there can be, 0 for any. The page may show the one before for a moment

        Returns:
            tuple[int, str, int]: vein_state(), of the last look if it did not get there
        """
        last, stable = None, Timer(0.6, count=2).start()
        state = (0, '', 0)
        for _ in self.loop(timeout=8):
            state = self.vein_state()
            if state != last:
                last = state
                stable.reset()
                continue
            if state[0] and stage in (0, state[0]) and stable.reached():
                break
        return state

    def vein_replaced(self, owner, species):
        """
        Returns:
            str: The kibo that is being raised to take the place of this one, '' if none is or the queue of TeamSet is
                not raised (Grow.QueueKibo)
        """
        if not self.config.cross_get('Grow', 'Grow', 'QueueKibo', True):
            return ''
        return kibo_replaced(ConfigFile(self.config, 'team').load().get('kibo_targets') or [], owner, species)

    def vein_ahead(self):
        """
        Returns:
            int | None: With PlanFirst the 尤尼 the characters of the growth plan still take, which 源脉 leaves beside
                UniReserve. None if the plan does not know all of it

        By the game data (12-25, three characters at Lv80) 10,000 尤尼 in a better piece of gear or in levels give the
        squad 0.5 % to 3 %. In the 源脉 stages II to V it is 0.4 % to 0.7 % for the kibo of the damage dealer, and less
        than 0.5 % for all others together (two fights of 12-26: 20 % of the damage against 1 %).
        """
        if not self.config.KiboGrow.PlanFirst:
            return 0
        plan = plan_load(self.config)
        if plan is None or time.time() - plan.time > PLAN_DAYS * 86400:
            logger.info(f'No growth plan of the last {PLAN_DAYS} days, only UniReserve is kept')
            return 0
        unsure = plan_unsure(plan)
        if unsure:
            logger.info(f'The growth plan does not know all that these take: {unsure}')
            return None
        return uni_ahead(plan)

    @cached_property
    def veins(self):
        """
        Returns:
            dict[str, dict]: Who carries the kibo -> where its 源脉 stands: `species` (the final one), `stage`, `node`
                (the next press, 0 not known), `atk` (shown then, 0 not known), `day` it was seen, `short` of the
                bag for the next press
        """
        return dict(self.record.load().get('vein') or {})

    def vein_next(self, target: GrowTarget, stage, button, atk):
        """
        Returns:
            int: The node of the stage the next press is for, from 1, 0 if not known. 源脉蜕变 is the last one; which
                注能 it is only the count of the runs before tells, if the kibo has the attack it had then: a press by
                hand changes it, and so does another kibo of the species
        """
        nodes = [n for n in catalog.starsoul_nodes(target.final) if n.group == stage]
        if button == 'break':
            return len(nodes)
        row = self.veins.get(target.goal.owner) or {}
        if (row.get('species'), row.get('stage')) == (target.final.id, stage) and row['atk'] in (0, atk) \
                and row['node'] < len(nodes):
            return row['node']
        return 0

    def vein_find(self, species, stage, bag):
        """
        Which 注能 it is by its materials, if the bag does not pay all of the stage and nobody counted the presses.

        Returns:
            int: Node of the stage, 0 if the bag pays them all or the page does not tell one it does not pay

        Pages:
            in: 奇波喂食, tab 源脉, a 注能 to press
        """
        unpaid = vein_unpaid(species, stage, bag)
        names = self.vein_materials() if unpaid else set()
        return next((node for node, items in unpaid.items() if names & self.vein_names(items)), 0)

    def vein_materials(self):
        """
        Returns:
            set[str]: Names on the tips of the materials of the 注能 on the page, those that were read

        Pages:
            in: 奇波喂食, tab 源脉, a 注能 to press
        """
        # One or three materials have one in the middle, two do not
        names = {self.tip_name(VEIN_MATERIALS[0])}
        names |= {self.tip_name(button) for button in (VEIN_MATERIALS[3:] if any(names) else VEIN_MATERIALS[1:3])}
        logger.attr('VeinMaterials', names - {''})
        return names - {''}

    @staticmethod
    def vein_names(items):
        """
        Args:
            items (Iterable[tuple]): (table, id)

        Returns:
            set[str]: Their names as vein_materials() has them
        """
        lang = game_lang()
        return {cjk(Item.find(ident).text(lang)) for _, ident in items}

    def vein_note(self, target: GrowTarget, stage, node, atk=0, short=None):
        self.veins[target.goal.owner] = {
            'species': target.final.id, 'stage': stage, 'node': node, 'atk': atk, 'day': server_day(),
            'short': [[key_text(item), count] for item, count in (short or {}).items()]}

    def vein_bag(self, spent=()):
        """
        Args:
            spent (Iterable[tuple]): (table, id, amount) that 源脉 took since the last call

        Returns:
            dict[tuple, int]: The bag as Planner read it last without what was used up since, {} if that is too long ago
                or did not get to the end of the bag
        """
        plan = plan_load(self.config)
        if plan is None or not plan.stock_full or time.time() - plan.time > PLAN_DAYS * 86400:
            return {}
        if spent:
            plan.spend(spent)
            plan_save(self.config, plan)
        return {item: max(count - plan.spent.get(item, 0), 0) for item, count in plan.stock.items()}

    def vein_grow(self, target: GrowTarget, species, log: GrowLog):
        """
        Press 注能 / 源脉蜕变 up to the plan's stage while 尤尼 stays above the reserve.

        Returns:
            int: Presses done

        Pages:
            in: 奇波喂食
            out: 奇波喂食, tab 源脉
        """
        track = vein_track(species)
        stop_stage, stop_break = vein_target(track, target.starsoul, self.config.KiboGrow.VeinStage)
        if not stop_stage:
            return 0
        replaced = self.vein_replaced(target.goal.owner, species)
        if replaced:
            log.add(f'源脉 不注能: {replaced} 等级够了会换上来')
            return 0
        ahead = self.vein_ahead()
        if ahead is None:
            log.add('源脉 这次不注能: 养成规划有没读到的内容，不知道角色还要用多少尤尼')
            return 0
        self.tab_set(vein=True)
        stage, button, atk = self.vein_stable()
        node = self.vein_next(target, stage, button, atk) if stage else 0
        # Counted by an earlier run: a wrong count would hold it back for ever
        old = button == 'infuse' and node and self.veins[target.goal.owner]['day'] != server_day()
        logger.attr('Vein', f'stage {stage}/{STAGES} node {node or "?"} {button}, '
                            f'plan stage {stop_stage} break {stop_break}')
        if stage and button not in ('infuse', 'break'):
            if button == 'level':
                self.vein_note(target, stage, 1, atk)
            need = vein_unlock_level(track, stage)
            log.add(f'源脉 阶段{stage}: ' + (f'需奇波等级 {need}' if button == 'level' else '无可注能'))
            return 0
        # 尤尼 from the tip of the material on a 注能 node. The skills of a 源脉蜕变 cover the materials: one that comes
        # first goes by the stock Planner read last, Grow may have spent of that since
        budget = None
        reserve = self.config.KiboGrow.UniReserve + ahead
        done = 0
        bag, short = self.vein_bag(), {}
        # Never more than there are up to the last stage, whatever the screen says
        for _ in range(max(vein_presses(track, stage, stop_stage), 1)):
            if not stage:
                # Neither the last stage nor what a press takes is known then
                log.add('源脉 阶段没读到，不再注能')
                break
            if stage > stop_stage or (stage == stop_stage and button == 'break' and not stop_break):
                logger.info('源脉 at the plan')
                break
            if button not in ('infuse', 'break'):
                if button == 'level':
                    log.add(f'源脉 阶段{stage}: 需奇波等级 {vein_unlock_level(track, stage)}')
                break
            node = node or self.vein_find(species, stage, bag)
            press = vein_node(species, stage, node)
            short = vein_short(species, press, bag)
            if short and old and not done:
                # Not by a name that is missing: one tip that does not open would do
                names = self.vein_materials()
                if names & self.vein_names(vein_others(species, stage, node)):
                    logger.warning(f'源脉 阶段{stage}: the page asks for {names}, not for what 注能 {node} takes. '
                                   f'The count is forgotten')
                    node, press, short = 0, None, {}
            if short:
                log.add(vein_wait_text(species, stage, node, short))
                break
            cost = vein_cost(track, stage)
            if button == 'infuse' and (budget is None or not budget.read):
                uni = self.uni_read()
                if not uni:
                    log.add(f'源脉 停在阶段{stage}: 尤尼没读到，不动保留的尤尼')
                    break
                budget = VeinBudget(uni=uni, reserve=reserve, read=True)
            elif budget is None:
                uni = int(self.plan.stock.get(UNI, 0)) if self.plan is not None else 0
                logger.attr('Uni', f'{uni} (planner stock)')
                budget = VeinBudget(uni=uni, reserve=reserve)
            if not budget.allows(cost):
                log.add(f'源脉 停在阶段{stage}: 尤尼 {budget.uni - budget.spent} 留 {budget.reserve}'
                        + (f'（角色养成还要 {ahead}）' if ahead else ''))
                break
            what = '注能' if button == 'infuse' else '源脉蜕变'
            before = self.vein_panel()
            self.device.click(VEIN_INFUSE if button == 'infuse' else VEIN_BREAK)
            # A press taken changes the panel (the stats a node adds, the skills of a stage, the next stage); one
            # the game refuses (源脉果, 回响 short) leaves it and shows a toast above
            changed = False
            for _ in self.loop(timeout=6):
                if panel_changed(before, self.vein_panel()):
                    changed = True
                    break
            if not changed:
                log.add(f'源脉 阶段{stage} {what} 未生效 (源脉果 / 回响 不足)')
                break
            self.screen_settle(1.5)
            budget.pay(cost)
            done += 1
            # Taken: a whole 源脉 is fifteen 注能 and five 源脉蜕变
            self.device.click_record_remove(VEIN_INFUSE)
            self.device.click_record_remove(VEIN_BREAK)
            log.add(f'源脉 阶段{stage} {what} (尤尼至多 {cost})')
            if press is not None:
                cost = catalog.starsoul_node_cost(species, press)
                bag = self.vein_bag([(*item, count) for item, count in cost.items() if item != UNI])
                node += 1
            if button == 'break':
                self.vein_note(target, stage + 1, 1)
            if stage == stop_stage and button == 'break':
                # The last press of the last stage: what the screen says next is not needed to know it
                logger.info('源脉 at the plan')
                return done
            # A 注能 stays in its stage, a 源脉蜕变 leads to the next one. Any other number is misread
            expected, node = (stage + 1, 1) if button == 'break' else (stage, node)
            stage, button, atk = self.vein_stable(expected)
            if stage and stage != expected:
                logger.warning(f'源脉 stage {stage} read, {expected} expected')
                stage = 0
        if stage:
            self.vein_note(target, stage, node, atk, short)
        return done

    """
    因子突变 on 奇波小屋
    """

    def popup_confirm_if(self, *words):
        """
        Confirm the 提示 dialog on screen only if its text has one of `words`, else cancel it.

        Returns:
            bool: If confirmed
        """
        text = OCR_POPUP_TEXT.ocr_single_line(self.device.image)
        if has_any_word(text, *words):
            return self.handle_popup_confirm(interval=3)
        logger.warning(f'Unexpected dialog: {text}')
        self.handle_popup_cancel(interval=3)
        return False

    def mutation_roll(self, target: GrowTarget):
        """
        One 因子突变 of the selected kibo. A kibo with a free slot gets a factor; a full one is offered a new factor in
        place of an old one, taken only if mutation_keep() says so (保持 keeps the old one, after a 提示).

        Returns:
            tuple[KiboDna | None, KiboDna | None] | None: (factor gone, factor come); (None, new) for an added factor,
                (old, None) for a roll that kept the old factor; None if no result showed

        Pages:
            in: page_kibo, the kibo selected
            out: page_kibo
        """
        result, choice = None, None
        for _ in self.loop(timeout=40):
            if self.appear(MUTATION_REPLACE):
                if choice is None:
                    image = self.device.image
                    old = dna_by_name(cjk(OCR_MUTATION_OLD.ocr_single_line(image)))
                    new = dna_by_name(cjk(OCR_MUTATION_NEW.ocr_single_line(image)))
                    choice = 'apply' if mutation_keep(old, new, target) else 'keep'
                    result = (old, new) if choice == 'apply' else (old, None)
                    logger.info(f'Mutation {old.cn if old else "?"} -> {new.cn if new else "?"}: {choice}')
                self.appear_then_click(MUTATION_APPLY if choice == 'apply' else MUTATION_KEEP, interval=3)
                continue
            if self.appear(POPUP_CONFIRM):
                # 保持: 放弃后新的因子将消失，您确认要放弃突变吗?
                self.popup_confirm_if('突变')
                continue
            if self.appear(MUTATION_RESULT):
                if result is None:
                    result = (None, dna_by_name(cjk(OCR_MUTATION_FACTOR.ocr_single_line(self.device.image))))
                self.click_interval(POPUP_BLANK, interval=2)
                continue
            if self.appear(KIBO_CHECK):
                # The button is gone with the last charge
                if result is not None:
                    break
                self.appear_then_click(MUTATION_BUTTON, interval=4)
        return result

    def mutations_today(self):
        """
        Returns:
            dict[str, int]: Owner and final species of a kibo -> its 因子突变 of this game day. The task may run again
                on a day, after KiboBox
        """
        data = self.record.load().get('mutated') or {}
        return dict(data.get('rolls') or {}) if data.get('day') == server_day() else {}

    def mutate(self, target: GrowTarget, species, factors, log: GrowLog):
        """
        Roll the kibo's 因子突变 charges under the stop rule.

        Pages:
            in: page_kibo, the kibo selected
            out: page_kibo
        """
        name = f'{target.goal.owner}:{target.final.cn}'
        stop = MutationStop(budget=self.config.KiboGrow.MutationBudget, used=self.mutations_today().get(name, 0))
        owned = list(factors)
        for _ in range(stop.budget + 1):
            self.device.screenshot()
            charges = OCR_MUTATION_CHARGES.ocr_single_line(self.device.image) if self.appear(MUTATION_BUTTON) else 0
            if not stop.next_roll(charges, owned, target):
                logger.info(f'Mutation stops: {stop.reason}')
                break
            rolled = self.mutation_roll(target)
            # One without a result may have taken a charge as well
            stop.used += 1
            self.record.save({**self.record.load(), 'mutated': {
                'day': server_day(), 'rolls': {**self.mutations_today(), name: stop.used}}})
            if rolled is None:
                logger.warning('Mutation stops: the result of the roll did not show')
                break
            gone, come = rolled
            self.device.click_record_remove(MUTATION_BUTTON)
            self.device.click_record_remove(POPUP_BLANK)
            if gone is None:
                log.add(f'因子突变 新增 {come.cn if come else "?"} (突变次数 {charges} -> {charges - 1})')
            elif come is None:
                log.add(f'因子突变 {gone.cn} 保持 (新因子更差, 突变次数 {charges} -> {charges - 1})')
            else:
                log.add(f'因子突变 {gone.cn} -> {come.cn} (突变次数 {charges} -> {charges - 1})')
            if gone is not None and come is not None and gone in owned:
                owned.remove(gone)
            if come is not None:
                owned.append(come)
                if come.id in target.target_dna:
                    log.add(f'因子突变 命中目标因子 {come.cn}')
        return owned

    """
    因子果实
    """

    def factor_cards(self):
        """
        The 因子果实 cards on the fruits of 奇波喂食.

        Returns:
            list[tuple[KiboDna, ClickButton]]: The factor each card gives and where to tap it
        """
        labels = self.match_multi(FACTOR_FRUIT, search=None)
        if not labels:
            return []
        top = labels[0].area[3] + 18
        image = self.device.image
        out = []
        for row in range(3):
            y0 = top + FACTOR_CARD_PITCH * row
            if y0 + 100 > 700:
                break
            for x0 in FACTOR_CARD_X:
                lines = [Ocr((x0 + 12, y0 + y, x0 + 185, y0 + y + 19), name='OCR_FACTOR_CARD').ocr_single_line(image)
                         for y in (39, 57)]
                dna = fruit_dna(''.join(lines).replace(' ', ''))
                if dna is not None:
                    out.append((dna, ClickButton((x0 + 20, y0 + 20, x0 + 200, y0 + 90), name=f'FACTOR_CARD_{dna.id}')))
        logger.attr('FactorFruits', [d.cn for d, _ in out])
        return out

    def fruit_panel_open(self):
        for _ in self.loop(timeout=20):
            if self.appear(FRUIT_CHECK):
                break
            if self.appear(FEED_CHECK) and self.appear_then_click(FEED_BUTTON, interval=3):
                continue
        self.wait_until_stable(FEED_CONFIRM)

    def factor_fruit_feed(self, target: GrowTarget, factors, log: GrowLog):
        """
        Feed the 因子果实 the plan wants, one at a time, each into a free slot.

        Returns:
            list[KiboDna]: Factors after

        Pages:
            in: 奇波喂食, tab 果实
            out: 奇波喂食, tab 果实
        """
        owned = list(factors)
        for _ in range(FACTOR_SLOTS):
            if len(owned) >= FACTOR_SLOTS:
                break
            self.fruit_panel_open()
            pick = next(((dna, button) for dna, button in self.factor_cards()
                         if factor_fruit_wanted(dna, owned, target)), None)
            if pick is None:
                self.fruit_close()
                break
            dna, button = pick
            logger.info(f'Feed 因子果实 {dna.cn}')
            fed = False
            self.device.click(button)
            self.screen_settle(1.5)
            for _ in self.loop(timeout=30):
                if self.appear(FACTOR_NEW):
                    fed = True
                    self.click_interval(POPUP_BLANK, interval=2)
                    continue
                if self.appear(FRUIT_CHECK):
                    if fed:
                        continue
                    self.appear_then_click(FEED_CONFIRM, interval=3)
                    continue
                if self.appear(POPUP_CONFIRM):
                    self.popup_confirm_if('因子', '喂食')
                    continue
                if self.appear(FEED_CHECK) and self.appear(FEED_BUTTON):
                    break
            if not fed:
                log.add(f'因子果实 {dna.cn} 未喂上')
                break
            owned.append(dna)
            log.add(f'因子果实 +{dna.cn} (消耗 1 个)')
        return owned

    def fruit_close(self):
        for _ in self.loop(timeout=15):
            if self.appear(FEED_CHECK) and self.appear(FEED_BUTTON):
                break
            if self.appear(FRUIT_CHECK):
                self.appear_then_click(MENU_BACK, interval=3)

    """
    The task
    """

    def grow_one(self, row, targets):
        """
        Args:
            row (int): Roster row of a team member
            targets (list[GrowTarget]):

        Returns:
            GrowLog | None: None if the plan has no goal for this character, or for another kibo of it

        Pages:
            in: Any
            out: 奇波喂食 of its kibo, or page_kibo after 因子突变, page_character if it has no goal
        """
        owner = self.character_detail(row)[2]
        targets = [target for target in targets if target.goal.owner == owner]
        if not targets:
            logger.info(f'Row {row} {owner}: no kibo of it to grow by the plan and KiboGrow.Members')
            return None
        box = self.kibo_enter()
        species, level, score = self.feed_kibo_read()
        target = target_of(targets, species)
        if target is None:
            logger.info(f'{owner} has {species.cn if species else "?"} with it, the plan is for '
                        f'{" / ".join(t.name for t in targets)}: not grown')
            return None
        log = GrowLog(kibo=f'{target.goal.owner}:{species.cn}')
        logger.hr(f'{target.goal.owner}: {species.cn} Lv{level} -> {target.final.cn}', level=2)
        factors = self.factors_read()
        if factors is None and (self.config.KiboGrow.FactorFruit or self.config.KiboGrow.Mutation):
            logger.warning('The factors of the kibo were not read, no 因子果实 is fed and no 因子突变 is rolled')
            log.add('因子没读到，本次不喂因子果实、不做因子突变')
        if self.config.KiboGrow.FactorFruit and factors is not None:
            factors = self.factor_fruit_feed(target, factors, log)
        if self.config.KiboGrow.Vein:
            self.vein_grow(target, species, log)
            self.tab_set(vein=False)
        if self.training and not self.train_kibo(species, score, box, log):
            return log
        # Last of this page: a training partner must be of the same form, an evolved kibo has lost the common ones of
        # its first form for good. 源脉 and factors are the same before and after
        if self.train_later:
            log.add('潜能训练和进化：等今天的奇波小屋整理跑完再做')
        elif self.config.KiboGrow.Evolve:
            species = self.evolve(target, species, level, score, log)
        else:
            nxt = evolve_next(species, target, level)
            if nxt is not None:
                log.add(f'可进化 {species.cn} -> {nxt.cn}，未开启进化（先练完潜能再进化）')
        if self.config.KiboGrow.Mutation and box and factors is not None:
            _, _, score = self.feed_kibo_read()
            self.ui_ensure(page_kibo)
            if not self.kibo_house_goto(box):
                log.add(f'因子突变：奇波小屋没有翻到 {box} 号，这次没做')
            elif self.box_select(species, score):
                self.mutate(target, species, factors, log)
        for line in log.actions:
            logger.info(f'[{log.kibo}] {line}')
        return log

    def training_on(self) -> bool:
        if not self.config.KiboGrow.Training:
            return False
        if training_open(self.config):
            return True
        logger.warning('潜能训练还没有开放：设置已经打开，但这个版本还不会用掉任何奇波')
        return False

    def train_waits(self) -> bool:
        """
        If KiboBox is still to run: a partner needs its look of today at who carries a kibo and who works, and the
        shorter ago that was, the less the player can have changed by hand. KiboBox calls this task when it is done:
        the training comes then, and 进化 after it, everything else does not wait
        """
        if self.config.single_task:
            return False
        pending, _ = self.config.get_task_schedule()
        return any(task.TaskName == 'KiboBox' for task in pending)

    def train_queue(self):
        """
        潜能训练 of the kibo TeamSet has in its leveling queue, after those that are carried already.

        Returns:
            list[GrowLog]:

        Pages:
            in: Any
            out: page_kibo or 奇波喂食
        """
        logs, box = [], BoxRecord.for_config(self.config).kibo
        for row in queue_rows(self.config, self.config.KiboGrow.Members):
            # TeamSet writes the CN name whatever the game speaks
            species = next((s for s in KiboSpecies.instances.values() if s.cn == row.get('kibo')), None)
            if self.train_stopped:
                break
            if species is None or not self.train_spares(species, 0, box) \
                    or not self.kibo_queue_enter(row):
                continue
            _, level, score = self.feed_kibo_read()
            member = row.get('member', '')
            log = GrowLog(kibo=f'{member}:{species.cn}')
            logger.hr(f'编队队列 {member}: {species.cn} Lv{level}', level=2)
            self.train_kibo(species, score, int(row['house']), log)
            for line in log.actions:
                logger.info(f'[{log.kibo}] {line}')
            logs.append(log)
        return logs

    def train_named(self):
        """
        潜能训练 of the kibo the player names by their place in 奇波小屋 (KiboGrow.TrainingKibo). If one of them is not
        the kibo KiboBox saw there no kibo is a partner in this run, see train_blocked().

        Returns:
            list[GrowLog]:

        Pages:
            in: Any
            out: page_kibo or 奇波喂食
        """
        logs = []
        for kibo in kibo_named(self.config.KiboGrow.TrainingKibo)[0]:
            if self.train_stopped:
                break
            # The training before wrote to it
            record = BoxRecord.for_config(self.config)
            there = record.at(*kibo.slot)
            index = kibo.row * 6 + kibo.col
            if there is None or not self.train_spares(kibo.species, there.score, record.kibo) \
                    or not self.kibo_queue_enter(
                        {'kibo': kibo.species.cn, 'house': kibo.house, 'row': index // 10, 'col': index % 10}):
                continue
            _, level, score = self.feed_kibo_read()
            log = GrowLog(kibo=str(kibo))
            logger.hr(f'指定训练 {kibo} Lv{level}', level=2)
            if score == there.score:
                self.train_kibo(kibo.species, score, kibo.house, log)
            else:
                # It was raised since, or another one of the species stands there: KiboBox reads it anew
                record.look_again([kibo.house])
                log.add(f'潜能训练：盘点里它的评分是 {there.score}，现在是 {score}，等下次盘点核对过再练')
            for line in log.actions:
                logger.info(f'[{log.kibo}] {line}')
            logs.append(log)
        return logs

    @alasio_task('KiboGrow')
    def run(self):
        self.training = self.training_on()
        self.train_later = self.training and self.train_waits()
        if self.train_later:
            self.training = False
            logger.info('潜能训练：今天的奇波小屋整理还没跑，等它看过谁带着、谁在工作再练，进化也等到练完。其他的现在做')
        plan = self.plan = kibo_plan_load(self.config)
        targets = grow_targets(plan, carry=self.config.KiboGrow.Members == 'carry')
        logger.attr('GrowTargets', [f'{t.goal.owner}:{t.name}->{t.final.cn}' for t in targets])
        logs = []
        if targets:
            self.character_enter()
            rows = self.roster_team_rows()
            for row in rows:
                log = self.grow_one(row, targets)
                if log is not None:
                    logs.append(log)
            self.kibo_leave()
        if self.training:
            logs += self.train_named() + self.train_queue()
        self.record.save({**self.record.load(), 'kibo': {log.kibo: log.actions for log in logs}, 'vein': self.veins})
        self.config.task_delay(server_update=True)
