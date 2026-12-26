"""
潜能训练 on the device: one kibo trained with partners of the box, until nothing is left to gain.

A partner is gone for good, so it is told three times, and any difference ends the trainings of the run:
1. tasks/kibo_grow/train.py picks from what the 奇波盘点 recorded, and every one picked is read again in its house.
2. On 选择陪练奇波 the panel of the partner has to show the score, the six grades and the factors of the record, without
   a crown, a mark or a lock, and what it shows has to pass the rules once more. 训练 is pressed right after that: the
   page behind it shows no more than the score.
3. That page has to show one kibo of this score, and nothing that comes back but the one 星语果 a kibo gives on a day.
   Its 确认 is tapped once. A question of the game is always answered with 取消.

Off by default, and on it still trains only where training_open() says so, asked once more right before 确认.
"""
import time
from collections import Counter
from dataclasses import replace
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from alasio.base.timer import Timer
from alasio.logger import logger

from assets.base.page.asset import MENU_BACK
from assets.base.popup.asset import POPUP_CONFIRM
from assets.grow.kibo.asset import FEED_BUTTON, FEED_CHECK
from assets.kibo.box.asset import RELEASE_PAGE_CANCEL, RELEASE_PAGE_CHECK
from assets.kibo_grow.asset import ITEM_TIP, PARTNER_CHECK, TRAIN_HELP
from module.base.button import ClickButton
from module.config.config_file import ConfigFile
from module.ocr.ocr import Digit, Ocr
from tasks.base.page import page_kibo
from tasks.grow.character import POPUP_BLANK
from tasks.kibo.box import KiboBox, species_named
from tasks.kibo.box_inspector import (
    RELEASE_PAGE_OK, kibo_factor_chip, kibo_factor_names, kibo_gold_pixels, kibo_parse_stat_grade, kibo_score_bars,
    kibo_stat_grade, release_page_rewards, release_page_scores)
from tasks.kibo.box_record import BoxKibo, BoxRecord
from tasks.kibo.release import specials_unseen
from tasks.kibo.shiny import ShinyRecord
from tasks.kibo.value import ATTR_NAME, STAT_ATTR
from tasks.kibo_planner.model import kibo_plan_load

from .feed import TIP_CLOSE, KiboFeed
from .plan import GrowLog
from .train import TrainPick, TrainRules, partner_stays, train_next, train_series, training_open, wanted_families

# The name of the item in the game
SUPPLY_NAME = '潜能训练补给'
# 奇波喂食: 潜能, and its red mark when a kibo of the box could train this one
TRAIN_ENTER = ClickButton((1140, 470, 1220, 494), name='TRAIN_ENTER')
TRAIN_MARK = (1216, 458, 1236, 480)
# 潜能训练: 攻击, the one of the six floating buttons that is at the same place on CN and JP. Each opens the partners
TRAIN_STAT = ClickButton((1200, 270, 1226, 296), name='TRAIN_STAT')
# 选择陪练奇波, the same on CN and JP: the button of each stat, a white disc on the one that is trained
STAT_BUTTONS = {
    'hp': (1030, 65), 'atk': (1203, 211), 'def': (1181, 422), 'mdef': (988, 506), 'crit': (786, 357),
    'spd': (823, 134)}
# The grades of the kibo that is trained, 1.2 times the letters of 奇波小屋. 0.81 and more on the right letter, the next
# 0.17 lower, 0.46 at most while they float in (seven frames)
TRAINED_GRADES = {
    'hp': (999, 130), 'atk': (1104, 213), 'def': (1082, 339), 'mdef': (956, 384), 'crit': (835, 304),
    'spd': (870, 193)}
# The panel of the partner: its grades as large as in 奇波小屋, its score, two rows of two factors
PARTNER_GRADES = {
    'hp': (598, 210), 'atk': (675, 273), 'def': (660, 363), 'mdef': (565, 399), 'crit': (477, 338), 'spd': (502, 258)}
# With a crown, or any other mark behind it, the bar is shorter and the number 24 px further left
OCR_PARTNER_SCORE = Digit((608, 134, 663, 155), name='OCR_PARTNER_SCORE')
PARTNER_FACTOR_X = ((464, 598), (607, 741))
PARTNER_FACTOR_Y = (545, 575)
# The partners, three a row, the best first. A hint lies over the fourth row
CARD_COLUMNS = (102, 235, 368)
CARD_ROWS = (185, 590)
CARDS_SHOWN = 9
CARD_PAGES = 5
# 潜能训练补给 below the stats, a tap opens its tip. 训练, yellow with a partner and grey without: its lower part, 确认
# of the page it opens ends at y 659 and a late tap must not meet it
TRAIN_SUPPLY = ClickButton((1016, 564, 1044, 592), name='TRAIN_SUPPLY')
TRAIN_START = ClickButton((960, 666, 1100, 684), name='TRAIN_START')
# The page with 确认: what comes back stands from here to the right, one item takes 130 px
REFUND_ONE = (650, 310, 830, 425)
REFUND_MORE = (830, 310, 1240, 425)
# Trainings of one kibo, trainings kept in the record file
TRAIN_MOST = 12
TRAIN_LOG = 200


def flat(image, area) -> bool:
    """If there is nothing but paper: std 3 there, 31 and more with an item on it"""
    x1, y1, x2, y2 = area
    return float(image[y1:y2, x1:x2].std(axis=(0, 1)).mean()) < 8


class KiboTrain(KiboFeed):
    # Something was not as planned: no training any more in this run
    train_stopped = False

    def train_marked(self) -> bool:
        """The red mark of 潜能: 53 to 88 px with it, 0 without (eight frames, CN and JP)"""
        x1, y1, x2, y2 = TRAIN_MARK
        patch = self.device.image[y1:y2, x1:x2].astype(int)
        return int(((patch[..., 0] > 190) & (patch[..., 1] < 110) & (patch[..., 2] < 110)).sum()) >= 25

    def train_ready(self) -> bool:
        """If 训练 is yellow, (241, 213, 112) against (131, 131, 127)"""
        red, _, blue = self.image_color((870, 655, 900, 660))
        return red - blue > 60

    def train_stat(self) -> str:
        """The stat with the white disc, 251 against 145 at most. '' while they move"""
        image = self.device.image
        on = [stat for stat, (x, y) in STAT_BUTTONS.items() if np.median(image[y - 14:y + 15, x - 18:x - 13]) > 200]
        return on[0] if len(on) == 1 else ''

    def train_grades(self) -> Dict[str, str]:
        """The six grades of the kibo that is trained, {} while one of them is not read"""
        image = self.device.image
        stats = {stat: kibo_stat_grade(image, stat, TRAINED_GRADES, scale=1.2, least=0.78) for stat in TRAINED_GRADES}
        if not any(stats.values()):
            return {}
        for stat, (x, y) in TRAINED_GRADES.items():
            if not stats[stat]:
                # SSS has no letter yet, and the other two that begin with an S have one
                text = Ocr((x - 8, y - 6, x + 100, y + 28), name='OCR_TRAINED_STAT').ocr_single_line(image)
                if not kibo_parse_stat_grade(text).startswith('S'):
                    return {}
                stats[stat] = 'SSS'
        return stats

    def train_cards(self) -> List[Tuple[int, int, int]]:
        """(x, y, score) of the partners on the screen, by the bar with the score under each"""
        image = self.device.image
        return [(x, y, Digit((x - 8, y - 11, x + 34, y + 11), name='OCR_PARTNER_CARD').ocr_single_line(image))
                for x, y in kibo_score_bars(image, CARD_COLUMNS, CARD_ROWS, end=34)]

    def train_panel(self, partner: BoxKibo) -> Optional[BoxKibo]:
        """
        Returns:
            BoxKibo | None: `partner` with the grades and factors the panel shows. None if it shows another score, or
                this one with a crown or a mark, or a factor without a name
        """
        image = self.device.image
        if OCR_PARTNER_SCORE.ocr_single_line(image) != partner.score:
            return None
        chips = [((x1 + 58, y - 12, x2, y + 12), chip) for y in PARTNER_FACTOR_Y for x1, x2 in PARTNER_FACTOR_X
                 if (chip := kibo_factor_chip(image[y - 7:y + 7, x1 + 70:x2 - 3]))]
        genes = kibo_factor_names(image, [area for area, _ in chips])
        if len(genes) != len(chips):
            return None
        return replace(partner, stats={stat: kibo_stat_grade(image, stat, PARTNER_GRADES) for stat in PARTNER_GRADES},
                       genes=genes, gold=sum(chip == 'gold' for _, chip in chips))

    """
    The pages
    """

    def train_enter(self) -> bool:
        """
        Pages:
            in: 奇波喂食, tab 果实
            out: 选择陪练奇波 if True
        """
        for _ in self.loop(timeout=(20, 20)):
            if self.appear(PARTNER_CHECK):
                return True
            if self.appear(TRAIN_HELP):
                self.click_interval(TRAIN_STAT, interval=3)
                continue
            if self.appear(FEED_CHECK) and self.appear(FEED_BUTTON):
                self.click_interval(TRAIN_ENTER, interval=3)
        logger.warning('潜能训练 did not open')
        return False

    def train_leave(self):
        """
        Pages:
            in: any page of 潜能训练
            out: 奇波喂食, tab 果实
        """
        # Between two pages nothing shows for a moment
        dark = Timer(1.5, count=3)
        for _ in self.loop(timeout=(60, 30)):
            if self.appear(FEED_CHECK) and self.appear(FEED_BUTTON):
                break
            if self.appear(POPUP_CONFIRM):
                self.handle_popup_cancel()
                continue
            if self.appear(RELEASE_PAGE_CHECK):
                self.appear_then_click(RELEASE_PAGE_CANCEL, interval=3)
                continue
            if self.appear(ITEM_TIP):
                self.click_interval(TIP_CLOSE, interval=2)
                continue
            if self.appear(TRAIN_HELP):
                self.appear_then_click(MENU_BACK, interval=2)
                continue
            # The show of a training and what comes back, closed by a tap
            dark.start()
            if dark.reached():
                self.click_interval(POPUP_BLANK, interval=3)

    def train_read(self) -> Dict[str, str]:
        """
        Returns:
            dict: The grades of the kibo that is trained, twice the same, {} if not read. With a partner picked the
                page shows the grade the training may lead to

        Pages:
            in: 选择陪练奇波, no partner picked
        """
        last = {}
        for _ in self.loop(timeout=(12, 12)):
            now = self.train_grades() if self.appear(PARTNER_CHECK) and not self.train_ready() else {}
            if now and now == last:
                return now
            last = now
        logger.warning('潜能训练: the grades of the kibo were not read')
        return {}

    def train_card(self, stat: str, partner: BoxKibo) -> Optional[ClickButton]:
        """
        Returns:
            ClickButton | None: The card of the partner, None if there is none of its score, or two, or it has a lock

        Pages:
            in: 选择陪练奇波
            out: 选择陪练奇波, the partners for `stat`
        """
        x, y = STAT_BUTTONS[stat]
        button = ClickButton((x - 14, y - 14, x + 14, y + 14), name=f'TRAIN_{stat.upper()}')
        last, pages = None, 0
        still = Timer(0.6, count=2)
        for _ in self.loop(timeout=(30, 30)):
            if not self.appear(PARTNER_CHECK):
                continue
            if self.train_stat() != stat:
                self.click_interval(button, interval=3)
                last = None
                continue
            cards = self.train_cards()
            if cards != last:
                last = cards
                still.reset()
                continue
            if not still.reached():
                continue
            found = [card for card in cards if card[2] == partner.score]
            if len(found) == 1:
                x, y, _ = found[0]
                if kibo_gold_pixels(self.device.image[y - 55:y - 14, x + 26:x + 52]) >= 25:
                    logger.warning(f'潜能训练: {partner.score} has a lock')
                    return None
                return ClickButton((x - 20, y - 56, x + 20, y - 24), name='TRAIN_PARTNER')
            pages += 1
            if found or len(cards) < CARDS_SHOWN or pages >= CARD_PAGES:
                break
            # Never seen with more than one page. Between two columns, where a tap picks nothing
            self.device.swipe((168, 460), (168, 220))
            still.reset()
        logger.warning(f'潜能训练: no single partner of score {partner.score}, the page shows '
                       f'{[card[2] for card in last or ()]}')
        return None

    def train_partner_set(self, card: ClickButton, partner: BoxKibo, trained: BoxKibo, rules: TrainRules) -> bool:
        """
        Returns:
            bool: If the panel shows, twice in a row, the partner as it was recorded and nothing that protects it. Then
                it is picked, and 训练 is the next to press

        Pages:
            in: 选择陪练奇波
        """
        # One tap, a second one could take it back
        self.device.click(card)
        seen, reason, same = None, '', 0
        for _ in self.loop(timeout=(8, 8)):
            now = self.train_panel(partner) if self.appear(PARTNER_CHECK) and self.train_ready() else None
            if now is None:
                same = 0
                continue
            seen, reason = now, partner_stays(now, trained, rules)
            if not reason and seen.stats == partner.stats and seen.gold == partner.gold \
                    and Counter(seen.genes) == Counter(partner.genes):
                same += 1
                if same >= 2:
                    return True
                continue
            same = 0
        logger.warning(f'潜能训练：陪练与记录不符，不训练。{reason}。页面上 {seen.full_text() if seen else "没读到"}，'
                       f'记录是 {partner.full_text()}')
        return False

    def train_page_right(self, partner: BoxKibo) -> bool:
        """If the page with 确认 shows this one kibo and gives back nothing but the 星语果 of a day"""
        image = self.device.image
        return (release_page_scores(image) == [partner.score] and flat(image, REFUND_MORE)
                and (flat(image, REFUND_ONE) or release_page_rewards(image) == 1))

    def train_start(self, partner: BoxKibo) -> bool:
        """
        训练, and the page it opens compared with the partner.

        Pages:
            in: 选择陪练奇波, the partner picked and compared
            out: the page with 确认 if True
        """
        right = 0
        # Its parts are drawn one after another
        read = Timer(5, count=5)
        for _ in self.loop(timeout=(20, 15)):
            if self.appear(POPUP_CONFIRM):
                logger.warning(f'潜能训练：游戏另有提示，取消：{self.dialog_text()}')
                return False
            if self.appear(RELEASE_PAGE_CHECK):
                read.start()
                right = right + 1 if self.train_page_right(partner) else 0
                if right >= 2:
                    return True
                if read.reached():
                    break
                continue
            if self.appear(PARTNER_CHECK) and self.train_ready():
                self.click_interval(TRAIN_START, interval=5)
        image = self.device.image
        logger.warning(f'潜能训练：确认页不是计划的那一只，取消。页面上 {release_page_scores(image)}，'
                       f'返还 {release_page_rewards(image)}，计划 {partner.score}')
        return False

    def train_confirm(self) -> bool:
        """
        确认, tapped once: the partner is gone. 选择陪练奇波 shows for a moment, then the training, its result and what
        comes back, each closed by a tap.

        Returns:
            bool: If the show came and went. Else nobody knows if the partner is gone

        Pages:
            in: the page with 确认
            out: 选择陪练奇波 if True
        """
        self.device.click(RELEASE_PAGE_OK)
        shown = False
        # Between two pages neither shows for a moment, the training takes 6 s
        dark = Timer(1.5, count=3)
        page = Timer(10, count=10).start()
        for _ in self.loop(timeout=(60, 40)):
            if self.appear(POPUP_CONFIRM):
                logger.warning(f'潜能训练：游戏另有提示，取消：{self.dialog_text()}')
                return False
            if self.appear(RELEASE_PAGE_CHECK):
                dark.clear()
                if page.reached():
                    break
                continue
            if self.appear(PARTNER_CHECK):
                dark.clear()
                if shown:
                    return True
                continue
            dark.start()
            if dark.reached():
                shown = True
            if shown:
                self.click_interval(POPUP_BLANK, interval=2)
        logger.warning('潜能训练：点了确认之后没有看到训练结果')
        return False

    """
    One kibo
    """

    def train_partners(
            self, trained: BoxKibo, record: BoxRecord, rules: TrainRules, supplies: int) -> Optional[List[BoxKibo]]:
        """
        Returns:
            list[BoxKibo] | None: The partners for the trainings to come, each read again in its house just now. None
                if the record has none, no house was opened then

        Pages:
            in: Any
            out: page_kibo, or as before if None
        """
        read, out, opened = set(), set(self.train_kept(record.kibo)), False
        # One that was read once has its second time here
        first = replace(rules, reads=1)
        box = KiboBox(self.config, device=self.device)
        while todo := [k for k in train_series(trained, [k for k in record.kibo if k.slot not in out], first, supplies)
                       if k.slot not in read]:
            if not opened:
                self.ui_ensure(page_kibo)
                opened = True
            for house in sorted({k.house for k in todo}):
                rows = [k for k in todo if k.house == house]
                done = read if box.box_confirm_reads(house, rows, record) else out
                done.update(k.slot for k in rows)
            record.save()
            out |= {k.slot for k in record.kibo if k.slot in read and partner_stays(k, trained, rules)}
        return [k for k in record.kibo if k.slot in read - out] if opened else None

    def train_once(self, pick: TrainPick, trained: BoxKibo, record: BoxRecord, rules: TrainRules,
                   log: GrowLog) -> bool:
        """
        One training.

        Returns:
            bool: If it went as planned, `trained` has its new grades then

        Pages:
            in: 选择陪练奇波, no partner picked
            out: 选择陪练奇波, no partner picked, if True
        """
        partner, name = pick.partners[0], ATTR_NAME[STAT_ATTR[pick.stat]]
        logger.hr(f'潜能训练 {name} {pick.start}', level=3)
        logger.info(f'陪练 {partner.full_text()}')
        card = self.train_card(pick.stat, partner)
        if card is None or not self.train_partner_set(card, partner, trained, rules) or not self.train_start(partner):
            return False
        if not training_open(self.config):
            logger.warning('潜能训练：确认页核对无误，但这一项还没有开放，取消')
            return False
        # Whatever happens from here on, its house is looked through again unless the training ended as planned
        times = record.look_again([partner.house])
        if not self.train_confirm():
            log.add(f'潜能训练 {name}：点了确认，没有看到结果，陪练可能已经用掉：{partner.full_text()}')
            return False
        record.released(partner.house, [partner])
        record.times.update(times)
        record.save()
        now = self.train_read()
        grade = now.get(pick.stat, '?')
        log.add(f'潜能训练 {name} {pick.start} -> {grade}（补给 {pick.supplies}，用掉陪练 {partner.full_text()}）')
        self.train_log_add(trained, name, pick.start, grade, partner)
        for button in (card, TRAIN_START, RELEASE_PAGE_OK, POPUP_BLANK):
            self.device.click_record_remove(button)
        if not now or grade not in pick.odds \
                or any(now[stat] != trained.stats[stat] for stat in now if stat != pick.stat):
            logger.warning(f'潜能训练：练完是 {now}，练之前 {trained.stats}，应当是 {list(pick.odds)} 之一')
            return False
        trained.stats = now
        return True

    def train_log_add(self, trained: BoxKibo, name: str, start: str, grade: str, partner: BoxKibo):
        """What was used up, for the player: saved at once"""
        data = self.record.load()
        rows = list(data.get('trained') or [])
        rows.append({'time': int(time.time()), 'kibo': trained.name, 'stat': name, 'from': start, 'to': grade,
                     'partner': partner.full_text()})
        self.record.save({**data, 'trained': rows[-TRAIN_LOG:]})

    def train_kibo(self, species, score: int, house: int, log: GrowLog) -> bool:
        """
        潜能训练 of the kibo on 奇波喂食, one after another while there are partners and supplies for a better grade.

        Args:
            species (KiboSpecies):
            score: Its score
            house: Its house
            log:

        Returns:
            bool: If 奇波喂食 shows this kibo afterwards

        Pages:
            in: 奇波喂食 of the kibo, tab 果实
            out: 奇波喂食 of the kibo, tab 果实, if True
        """
        if self.train_stopped or not score or not self.train_marked():
            return True
        record, rules = BoxRecord.for_config(self.config), self.train_rules()
        if not house:
            log.add('潜能训练：没读到它在几号小屋，不训练')
            return True
        if not self.train_spares(species, score, record.kibo):
            return True
        trained = BoxKibo(house=house, row=-1, col=-1, score=score, species_id=species.id, name=species.cn)
        supplies = 0
        if self.train_enter():
            trained.stats = self.train_read()
            supplies = self.tip_count(TRAIN_SUPPLY, SUPPLY_NAME) if trained.stats else 0
        logger.info(f'潜能训练 {species.cn}: {trained.stats}, supplies {supplies}')
        self.train_leave()
        partners = self.train_partners(trained, record, rules, supplies)
        if partners is None:
            return True
        if not self.train_return(species, score, house):
            log.add('潜能训练：没有回到要训练的奇波，不训练')
            return False
        if not partners or not self.train_enter() or self.train_read() != trained.stats:
            self.train_leave()
            return True
        for _ in range(TRAIN_MOST):
            pick = train_next(trained, partners, rules, supplies)
            if pick is None:
                break
            if not self.train_once(pick, trained, record, rules, log):
                self.train_stopped = True
                log.add('潜能训练：与计划不符，这次运行不再训练')
                break
            supplies -= pick.supplies
            partners = [kibo for kibo in partners if kibo.slot != pick.partners[0].slot]
        self.train_leave()
        return True

    def train_rules(self) -> TrainRules:
        return TrainRules(grade_ceiling=self.config.KiboGrow.TrainingGrade)

    def train_kept(self, box: Sequence[BoxKibo]) -> Dict[Tuple[int, int, int], str]:
        """
        Returns:
            dict[tuple, str]: Slot -> why it is no partner whoever is trained, all of them if nobody knows what the
                player wants to keep:
                - the species he keeps (a setting of 自动放生), and what the growth plan counts on
                - a line with fewer special ones marked in the box than the player got by the record, as for a release
                - the leveling queue of TeamSet, ten a row there and six a row in the box
                - what 选择陪练奇波 cannot tell: two of a species with the same score, more factors than it shows
        """
        species, wrong = species_named(self.config.cross_get('KiboBox', 'KiboBox', 'ReleaseKeepSpecies', ''))
        plan = kibo_plan_load(self.config)
        if wrong or not plan.goals:
            why = f'自动放生的保留种类里有认不出的名字 {wrong}' if wrong else '没有奇波规划，不知道哪些种类还要用'
            logger.warning(f'潜能训练：{why}，不训练')
            return {kibo.slot: why for kibo in box}
        unseen = specials_unseen(box, ShinyRecord.for_config(self.config).got())
        wanted = wanted_families(plan)
        queue = {(int(row.get('house') or 0), *divmod(int(row.get('row') or 0) * 10 + int(row.get('col') or 0), 6))
                 for row in ConfigFile(self.config, 'team').load().get('kibo_targets') or []}
        scores = Counter((kibo.species_id, kibo.score) for kibo in box)
        room = len(PARTNER_FACTOR_X) * len(PARTNER_FACTOR_Y)
        out = {}
        for kibo in box:
            if kibo.species_id in species:
                out[kibo.slot] = '保留的种类'
            elif kibo.species_id in wanted:
                out[kibo.slot] = '养成 / 图鉴目标的种类'
            elif kibo.species_id in unseen:
                out[kibo.slot] = '小屋里的特殊奇波比记录的少'
            elif kibo.slot in queue:
                out[kibo.slot] = '编队的升级队列'
            elif scores[kibo.species_id, kibo.score] > 1:
                out[kibo.slot] = '有一只评分相同'
            elif len(kibo.genes) > room:
                out[kibo.slot] = '因子太多，陪练页显示不全'
        return out

    def train_spares(self, species, score: int, box: Sequence[BoxKibo]) -> bool:
        """If a kibo of the box may be used up for one of this species, whatever its grades are"""
        trained = BoxKibo(house=0, row=0, col=0, score=score, species_id=species.id)
        rules, kept = replace(self.train_rules(), reads=1), self.train_kept(box)
        stay = Counter(kept.get(kibo.slot) or partner_stays(kibo, trained, rules) for kibo in box
                       if kibo.species_id == species.id)
        spare = stay.pop('', 0)
        logger.info(f'潜能训练 {species.cn}：可当陪练 {spare} 只，留下 {dict(stay)}')
        return spare > 0

    def train_return(self, species, score: int, house: int) -> bool:
        """
        From the partners back to the kibo that is trained.

        Pages:
            in: page_kibo
            out: 奇波喂食 of the kibo if True
        """
        self.ui_ensure(page_kibo)
        if not self.kibo_house_goto(house) or not self.box_select(species, score):
            return False
        self.kibo_feed_open()
        now, _, shown = self.feed_kibo_read()
        return now is species and shown == score

