"""
Setting GearEquip `plan`: the members put on the pieces of their gear plans (tasks/planner/gear.py) that lie in the bag,
if the squad is no weaker for it at the end of the run (tasks/planner/gear_value.py). What the damage dealer takes off
goes to a member whose set it belongs to. Else everything stays as it is, the report of the day says what it takes, and
the materials the next change needs are not spent on other gear.

装备替换 lists the pieces of a slot three in a row, by the game's order: the rarity first, in each the pieces somebody
wears, the portrait of who does on the cell, then the loose ones. A cell shows a picture, its 品阶 and its level, no
name. Every piece has a picture of its own, so the cells are told apart with those of the game data (assets/grow/icons),
and the name on the right is compared once a cell is tapped, before anything is put on. It costs nothing and can be put
back; a piece with a portrait is never taken, and nothing is ever smelted.
"""
import json
import os
import time
from dataclasses import asdict, dataclass
from functools import lru_cache

import cv2
import numpy as np
from alasio.base.image.color import rgb2gray
from alasio.base.timer import Timer
from alasio.ext import env
from alasio.logger import logger

from assets.base.popup.asset import POPUP_CONFIRM
from assets.grow.soul.asset import SOUL_REPLACE_CHECK
from assets.planner.asset import REPLACE_EQUIP
from module.base.button import ClickButton
from module.base.frames import save_frame
from module.ocr.ocr import Digit, Ocr
from module.ui.draggable_list import DragList
from tasks.grow.keywords import Gear, GearQuality
from tasks.item.icon import ItemIcon
from tasks.planner.gear import WEAPON, gear_plan
from tasks.planner.gear_value import (
    gear_choices, gear_kept, gear_missing, gear_moved, next_choice, wearer_changed, wearers_of)
from tasks.planner.model import UNI, GearState, item_text, plan_load
from tasks.planner.scan import PlannerScan

GEAR_ICONS = 'assets/grow/icons'
# Screen pixels per source pixel of a picture in the list, a pixel of its size changes a lot. Then where its center is
# in the cell: 6 px more or less, the game does not center all of them
SCALE_REPLACE = (0.326, 0.333, 0.34)
PICTURE = (1, -12)
PICTURE_SHIFT = 7
# Of the 156 cells of 13 frames (CN and JP) the best picture was 0.71 to 0.97 alike, the next one 0.53 at most. It also
# has to be the best of its rarity, see cell_is_gear()
GEAR_SIMILARITY = 0.6
# The list between its header and the button bar
REPLACE_LIST = ClickButton((100, 120, 445, 638), name='REPLACE_LIST')
# About three of its four rows further at a time
GEAR_LIST = DragList('GEAR_LIST', area=REPLACE_LIST, drag_vector=(0.6, 0.7), far_vector=(0.7, 0.85))
REPLACE_COLUMNS = (158, 271, 384)
# The bar "+0" at the bottom of a cell: 20 px of one dark grey (15 on the selected cell, its frame shines on the lower
# end), from 32 px below the center of the cell on. Its left end has neither the number nor a portrait
BAR_LEFT = (-44, -24)
BAR_GREY = (45, 95)
BAR_SPREAD = 18
BAR_HEIGHT = (13, 24)
BAR_DOWN = 32
# The middle of the picture, plain background until the game has drawn it. The spread of its pixels
CELL_PICTURE = (-20, -32, 20, 8)
PICTURE_SPREAD = 12
# The left edge of a cell beside the picture has the color of the rarity, 98 cells within 4 of these. The shine of the
# selected cell covers it, the spread of its pixels is 11 to 12 then, else 7 at most
CELL_EDGE = (-46, -4, -42, 6)
EDGE_SPREAD = 9
EDGE_COLORS = np.array([(228, 230, 230), (220, 236, 229), (221, 233, 238), (230, 226, 238), (237, 230, 220)])
EDGE_NEAR = 6
# The highest Gear.rarity
RARITY = 4
# From the center of a cell, (x1, y1, x2, y2). The portrait stands on the right end of the bar
CELL_LEVEL = (-32, 33, 27, 53)
CELL_QUALITY = (-4, -54, 46, -31)
CELL_WEARER = (29, 36, 41, 48)
WEARER_BRIGHT = 120
# Taps on the cell of one piece, and presses on 替换 for it
CELL_TAPS = 3
WEAR_PRESSES = 2


class GearIcon(ItemIcon):
    """The picture of a piece of gear, `item` is its Gear"""
    @staticmethod
    @lru_cache(maxsize=1)
    def index():
        """
        Returns:
            dict[str, dict]: Gear id -> {file, source_size}
        """
        with open(os.path.join(str(env.PROJECT_ROOT), GEAR_ICONS, 'index.json'), encoding='utf-8') as f:
            return json.load(f)['icons']

    @property
    def icon_file(self):
        return f"{GEAR_ICONS}/{self.index()[str(self.item.id)]['file']}"

    @property
    def source_size(self):
        return tuple(self.index()[str(self.item.id)]['source_size'])


@lru_cache(maxsize=8)
def gear_icons(slot):
    """
    Returns:
        dict[int, GearIcon]: Gear id -> picture of every piece that goes in a slot
    """
    return {gear.id: GearIcon(gear) for gear in Gear.instances.values()
            if gear.slot == slot and str(gear.id) in GearIcon.index()}


@dataclass
class GearOffer:
    """A piece in the list of 装备替换 that nobody wears"""
    # Its quality is 0 if not read
    piece: GearState
    cell: tuple

    @property
    def button(self):
        return ClickButton(cell_area(self.cell, (-25, -25, 25, 25)), name='REPLACE_CELL')


def gear_text(piece):
    """'汹潮 +12 精良' for the log, 'nothing' for None"""
    keyword = Gear.find_or_none(piece.gear) if piece is not None and piece.gear else None
    if keyword is None:
        return 'nothing'
    grade = GearQuality.find_or_none(piece.quality) if piece.quality else None
    return f'{keyword.cn} +{piece.level}' + (f' {grade.cn}' if grade is not None else '')


def gear_same(piece, other):
    """
    Returns:
        bool: If the two are the same piece, as far as the list tells: a 品阶 that was not read is no difference
    """
    return (piece.gear, piece.level) == (other.gear, other.level) \
        and (piece.quality == other.quality or not piece.quality or not other.quality)


def replace_cells(image):
    """
    Args:
        image (np.ndarray): Screenshot of 装备替换

    Returns:
        list[tuple[int, int]]: Center of the picture of each cell that is in sight as a whole, by row
    """
    _, y1, _, y2 = REPLACE_LIST.area
    cells = []
    for x in REPLACE_COLUMNS:
        strip = rgb2gray(image[y1:y2, x + BAR_LEFT[0]:x + BAR_LEFT[1]]).astype(np.int16)
        dark = (strip.min(axis=1) >= BAR_GREY[0]) & (strip.max(axis=1) <= BAR_GREY[1]) \
            & (strip.max(axis=1) - strip.min(axis=1) <= BAR_SPREAD)
        edges = np.flatnonzero(np.diff(np.concatenate(([0], dark.astype(np.int8), [0]))))
        for top, bottom in zip(edges[::2], edges[1::2]):
            y = y1 + int(top) - BAR_DOWN
            if BAR_HEIGHT[0] <= bottom - top <= BAR_HEIGHT[1] and y - 54 >= y1:
                cells.append((x, y))
    # The rows of the three columns are a pixel apart at most
    return sorted(cells, key=lambda cell: (round(cell[1] / 20), cell[0]))


def cell_area(cell, area):
    return cell[0] + area[0], cell[1] + area[1], cell[0] + area[2], cell[1] + area[3]


def cell_worn(image, cell):
    """
    Returns:
        bool: If the cell has the portrait of somebody who wears the piece
    """
    x1, y1, x2, y2 = cell_area(cell, CELL_WEARER)
    return int(rgb2gray(image[y1:y2, x1:x2]).max()) > WEARER_BRIGHT


def cell_rarity(image, cell):
    """
    Returns:
        int | None: Gear.rarity of the piece, None on the selected cell
    """
    x1, y1, x2, y2 = cell_area(cell, CELL_EDGE)
    pixels = image[y1:y2, x1:x2].reshape(-1, 3)
    if pixels.std(axis=0).max() > EDGE_SPREAD:
        return None
    away = np.linalg.norm(EDGE_COLORS - pixels.mean(axis=0), axis=1)
    return int(away.argmin()) if away.min() <= EDGE_NEAR else None


def cell_alike(image, cell, icon):
    """
    Returns:
        float: How much the picture of the cell is like the one of a piece, 0 to 1
    """
    best = 0.
    for scale in SCALE_REPLACE:
        rgb, mask = icon.template(scale)
        height, width = rgb.shape[:2]
        x, y = cell[0] + PICTURE[0] - width // 2 - PICTURE_SHIFT, cell[1] + PICTURE[1] - height // 2 - PICTURE_SHIFT
        seen = image[y:y + height + 2 * PICTURE_SHIFT, x:x + width + 2 * PICTURE_SHIFT]
        alike = cv2.matchTemplate(seen, rgb, cv2.TM_CCOEFF_NORMED, mask=mask)
        best = max(best, float(alike[np.isfinite(alike)].max(initial=0)))
    return best


def cell_drawn(image, cell):
    """
    Returns:
        bool: If the picture is there: the game loads them after the cells
    """
    x1, y1, x2, y2 = cell_area(cell, CELL_PICTURE)
    return image[y1:y2, x1:x2].std() > PICTURE_SPREAD


def cell_is_gear(image, cell, gear):
    """
    Returns:
        bool: If the picture of the cell is the one of the piece, and not more like that of another one of the slot
    """
    icons = gear_icons(gear.slot)
    alike = cell_alike(image, cell, icons[gear.id]) if gear.id in icons else 0
    # Another rarity has another background, and the selected cell shows its name
    return alike >= GEAR_SIMILARITY and all(
        cell_alike(image, cell, icon) <= alike for ident, icon in icons.items()
        if ident != gear.id and icon.item.rarity == gear.rarity)


def gear_wanted(members):
    """
    Args:
        members (list[tuple[tuple[GearState], GearPlan]]): What each of the squad wears, and its plan

    Returns:
        dict[int, tuple[list[Gear], list[Gear]]]: Slot -> the pieces plans name that are not worn, and the others of
            the sets they name
    """
    out = {}
    for gear, plan in members:
        worn = {piece.slot: piece.gear for piece in gear}
        for slot, named in plan.pieces.items():
            if worn.get(slot) == named.id:
                continue
            names, others = out.setdefault(slot, ([], []))
            if named not in names:
                names.append(named)
            if slot != WEAPON and plan.set:
                others += [piece for piece in Gear.instances.values()
                           if piece.set == plan.set and piece.slot == slot and piece not in others]
    return {slot: (names, [piece for piece in others if piece not in names]) for slot, (names, others) in out.items()}


def replace_page(image, gears):
    """
    What a page of the list says about some pieces.

    Args:
        image (np.ndarray): Screenshot of 装备替换, the tab of their slot
        gears (list[Gear]):

    Returns:
        tuple[list[GearOffer], bool, int]: Their cells without a portrait, if every picture that could be one of them
            is drawn, and the highest rarity there may be further down: the list goes down in rarity, only the piece
            of the character itself comes before all others
    """
    cells = replace_cells(image)
    rarities = [cell_rarity(image, cell) for cell in cells]
    wanted = {gear.rarity for gear in gears}
    loose = [cell for cell, rarity in zip(cells, rarities)
             if (rarity is None or rarity in wanted) and not cell_worn(image, cell)]
    offers = []
    for cell in loose:
        gear = next((gear for gear in gears if cell_is_gear(image, cell, gear)), None)
        if gear is None:
            continue
        level = Digit(cell_area(cell, CELL_LEVEL), name='GearCellLevel').ocr_single_line(image)
        quality = GearQuality.find_ocr(
            Ocr(cell_area(cell, CELL_QUALITY), name='GearCellQuality').ocr_single_line(image))
        offers.append(GearOffer(cell=cell, piece=GearState(
            slot=gear.slot, gear=gear.id, level=level, quality=quality.id if quality is not None else 0)))
    below = max((RARITY if rarity is None else rarity for rarity in rarities[-len(REPLACE_COLUMNS):]), default=RARITY)
    return offers, bool(cells) and all(cell_drawn(image, cell) for cell in loose), below


class GrowWear(PlannerScan):
    # Roster row -> Gear.slot -> screenshot of its list on 装备替换, from the read of what the member wears
    gear_pages = {}

    def grow_gear_wear(self, rows, player_level):
        """
        The loose pieces of the plans. Setting GearEquip `plan` puts on what makes the squad no weaker. `empty` only
        looks at those in sight when the gear worn was read, for the report of the day: that takes no time in the game.

        Args:
            rows (list[int]): Roster rows of the team
            player_level (int): 星识等级

        Returns:
            dict: What lies in the bag at the end and what it would do, for grow_record(). {} for nothing

        Pages:
            in: Any
            out: page_character
        """
        wear = self.config.Grow.GearEquip == 'plan'
        members = self.grow_gear_read(rows)
        squad = [name for name, _ in members.values()]
        plans = {row: gear_plan(name, squad, player_level) for row, (name, _) in members.items()}
        # A member whose name was not read is not among them
        if len(members) < len(rows) or any(
                gear is None or plans[row] is None for row, (_, gear) in members.items()):
            logger.info('Gear or plan of a member not known: what a change does to the squad cannot be told, none')
            return {}
        wanted = gear_wanted([(gear, plans[row]) for row, (_, gear) in members.items()])
        loose = self.gear_loose_read(rows, wanted, look=wear)
        if not loose:
            return {}
        logger.attr('GearLoose', [gear_text(piece) for piece in loose])
        wearers = wearers_of([(row, name, gear, plans[row], self.gear_page_stats(row))
                              for row, (name, gear) in members.items()], squad)
        if not all(wearer.hp and wearer.attack for wearer in wearers):
            logger.warning('HP or attack of a member not read, no change of gear is weighed')
            return {}
        guide = self.config.Grow.GearOrder == 'guide'
        stock = self.gear_stock()
        start = time.perf_counter()
        choices = gear_choices(wearers, loose, stock, guide=guide)
        self.gear_choices_log(wearers, choices, time.perf_counter() - start)
        if not wear or not choices or not choices[0].outlook.better:
            return self.gear_left(wearers, loose, stock, choices, keep=wear and guide)
        if self.gear_wear_choice(wearers, choices[0]):
            gears, loose = gear_moved([wearer.gear for wearer in wearers], loose, choices[0].moves)
            wearers = [wearer_changed(wearer, gear) for wearer, gear in zip(wearers, gears)]
            choices = gear_choices(wearers, loose, stock, guide=guide)
        # The materials of this run go into what was put on
        return self.gear_left(wearers, loose, stock, choices)

    def gear_left(self, wearers, loose, stock, choices, keep=False):
        """
        What is still in the bag, and the next change to save for.

        Args:
            wearers (list[Wearer]):
            loose (list[GearState]):
            stock (dict[tuple, int]):
            choices (list[Choice]): gear_choices() as things are now
            keep (bool): Keep the materials of the next change from the gear behind it in the order of the guide

        Returns:
            dict: As grow_gear_wear()
        """
        ids = {piece.gear for piece in loose}
        names = {}
        for wearer in wearers:
            worn = {piece.gear for piece in wearer.gear.values()}
            pieces = [piece.cn for _, piece in sorted(wearer.plan.pieces.items())
                      if piece.id in ids and piece.id not in worn]
            if pieces:
                names[wearer.name] = pieces
        if not names:
            return {}
        out = {'pieces': names}

        def note(choice):
            who, survives = choice.outlook.weakest
            return {'damage': round(choice.outlook.damage, 2), 'who': who, 'hp': round(survives, 2),
                    'pieces': [Gear.find(move.piece.gear).cn for move in choice.moves]}

        def planned(choice):
            return sum(move.piece.gear == wearers[move.who].plan.pieces[move.piece.slot].id for move in choice.moves)

        if choices and choices[0].outlook.better:
            out['better'] = note(choices[0])
        elif choices:
            out['whole'] = note(max(choices, key=lambda choice: (planned(choice), choice.outlook.damage)))
            after = next_choice(wearers, loose)
            if after is not None:
                pieces = [f'{Gear.find(move.piece.gear).cn} +{level}' for move, level in zip(after.moves, after.levels)]
                missing = gear_missing(after, stock)
                waits = {}
                for move, level in zip(after.moves, after.levels):
                    if level > move.piece.level:
                        waits.setdefault(wearers[move.who].name, []).append((asdict(move.piece), level))
                # The Planner reads what is in a bill: an item of none before is not known, it may be in the bag
                out['next'] = {
                    **note(after), 'pieces': pieces, 'waits': waits,
                    'missing': {item_text(item): amount for item, amount in missing.items() if item in stock},
                    'unread': [item_text(item) for item in missing if item not in stock]}
                if keep:
                    kept = gear_kept(wearers, after, stock)
                    logger.info(f'Kept for {pieces}: {[item_text(item) for item in kept]}')
                    # The order of the guide: the damage dealer, then by slot
                    first = min(after.moves, key=lambda move: (move.who, move.piece.slot))
                    self.gear_wait = wearers[first.who].row, first.piece.slot, kept
                    # Drops of a commission call Grow again
                    self.grow_short.update('uni' if item == UNI else 'gear' for item in missing)
        logger.attr('GearLeft', out)
        return out

    def gear_choices_log(self, wearers, choices, seconds):
        logger.attr('GearChoices', f'{len(choices)} in {seconds:.1f} s')
        for choice in choices[:3]:
            who, survives = choice.outlook.weakest
            moves = [f'{wearers[move.who].name} {gear_text(move.piece)} (+{level})'
                     for move, level in zip(choice.moves, choice.levels)]
            logger.attr('GearChoice', f'squad damage x{choice.outlook.damage:.2f}, HP {who} x{survives:.2f}: {moves}')

    def gear_stock(self):
        """
        Returns:
            dict[tuple, int]: Materials for gear, of the last Planner run less what Grow used up since. {} without one:
                no level is counted on then
        """
        plan = plan_load(self.config)
        spent = plan.spent if plan is not None else {}
        # The 尤尼 and the particles are without it already
        return {item: max(amount - (spent.get(item, 0) if item[0] == 'common_item' else 0), 0)
                for item, amount in self.star_stock(plan).items()}

    def gear_page_stats(self, row):
        """
        Returns:
            Stats: Of the page 详情 with the gear the member wears now

        Pages:
            in: Any
            out: page_character
        """
        stats = self.member(row).stats
        if stats is None or not (stats.hp and stats.atk) or row in self.raised:
            stats = self.member_look(row).stats
        return stats

    def gear_loose_read(self, rows, wanted, look=True):
        """
        The loose pieces of the bag that belong to a plan. The list of a slot is the same for all members, the
        screenshot of any of them does. Pieces of a set that no plan names only count where they are in sight.

        Args:
            rows (list[int]): Roster rows of the team
            wanted (dict[int, tuple[list[Gear], list[Gear]]]): gear_wanted()
            look (bool): Open 装备替换 for what the screenshots do not tell

        Returns:
            list[GearState]:

        Pages:
            in: Any
            out: page_character
        """
        found, ask = [], []
        for slot, (names, others) in sorted(wanted.items()):
            page = next((self.gear_pages[row][slot] for row in rows if slot in self.gear_pages.get(row, {})), None)
            offers, drawn, below = replace_page(page, names + others) if page is not None else ([], False, RARITY)
            if look and (not drawn or below >= min(piece.rarity for piece in names)):
                ask.append(slot)
            else:
                found += [offer.piece for offer in offers]
        if ask:
            self.character_show(rows[0])
            if self.soul_replace_open():
                for slot in ask:
                    found += self.gear_offers_find(slot, *wanted[slot])
            self.gear_leave()
        return found

    def gear_page_read(self, gears):
        """
        Returns:
            tuple[list[GearOffer], int]: Once the pictures are there, see replace_page(): the offers, and the highest
                rarity there may be further down

        Pages:
            in: 装备替换, the list standing still
        """
        found, below = [], RARITY
        for _ in self.loop(timeout=3):
            found, drawn, below = replace_page(self.device.image, gears)
            if drawn:
                break
        return found, below

    def gear_offers_find(self, slot, names, others=()):
        """
        Look for pieces nobody wears, through the list as far as the rarity of `names` goes.

        Args:
            slot (int): Gear.slot
            names (list[Gear]):
            others (list[Gear]): Taken along where they are in sight

        Returns:
            list[GearState]:

        Pages:
            in: 装备替换
            out: 装备替换, the tab of the slot
        """
        if not self.replace_tab_open(slot):
            return []
        self.wait_until_stable(REPLACE_LIST, timeout=Timer(3, count=6))
        lowest = min(gear.rarity for gear in names)
        pieces = {}
        for _ in self.loop(timeout=90, skip_first=False):
            offers, below = self.gear_page_read([*names, *others])
            page = {}
            for offer in offers:
                piece = offer.piece
                page.setdefault((piece.gear, piece.level, piece.quality), []).append(piece)
            # A row may be on two views: as many of a kind as one view shows
            for key, same in page.items():
                pieces[key] = max(pieces.get(key, []), same, key=len)
            if below < lowest or not GEAR_LIST.drag(self):
                break
        return [piece for same in pieces.values() for piece in same]

    def gear_offer_find(self, piece):
        """
        Args:
            piece (GearState): Of gear_offers_find(), or one a member took off

        Returns:
            GearOffer | None: Its cell in sight, looked for from here and then from the top of the list on

        Pages:
            in: 装备替换, the tab of its slot
            out: 装备替换
        """
        gear = Gear.find(piece.gear)

        def find():
            offers, below = self.gear_page_read([gear])
            offer = next((offer for offer in offers if gear_same(offer.piece, piece)), None)
            # False: it cannot be further down either
            return offer or (None if below >= gear.rarity else False)

        self.wait_until_stable(REPLACE_LIST, timeout=Timer(3, count=6))
        offer = find()
        if not offer:
            GEAR_LIST.drag_to_start(self)
            offer = GEAR_LIST.insight(self, find=find)
        return offer or None

    def gear_wear_choice(self, wearers, choice):
        """
        Put on all pieces of a choice, or none: a part of it may leave the squad weaker, so what was put on is taken
        back if one of them is refused. Those for an empty slot come last, nothing can take them out of it again.

        Args:
            wearers (list[Wearer]):
            choice (Choice):

        Returns:
            bool: If all are worn now

        Pages:
            in: Any
            out: page_character
        """
        shown = None
        done = []

        def put_on(wearer, piece, old):
            nonlocal shown
            if shown != wearer.row:
                if shown is not None:
                    self.gear_leave()
                shown = wearer.row
                self.character_show(wearer.row)
                if not self.soul_replace_open():
                    return False
            if not self.gear_put_on(piece, old):
                return False
            logger.attr('GearWear', f'{wearer.name}: {gear_text(old)} -> {gear_text(piece)}')
            worn = {own.slot: own for own in self.gear_worn.get(wearer.row, ())}
            self.gear_worn[wearer.row] = tuple(own for _, own in sorted({**worn, piece.slot: piece}.items()))
            self.raised.add(wearer.row)
            return True

        moves = [(wearers[move.who], move.piece, wearers[move.who].gear.get(move.piece.slot)) for move in choice.moves]
        moves.sort(key=lambda move: move[2] is None)
        for wearer, piece, old in moves:
            if not put_on(wearer, piece, old):
                break
            done.append((wearer, piece, old))
        whole = len(done) == len(moves)
        if not whole:
            logger.warning(f'{gear_text(moves[len(done)][1])} not put on, back to the gear before')
            for wearer, piece, old in reversed(done):
                # There is nothing to put on again over a slot that was empty
                if old is not None and not put_on(wearer, old, piece):
                    logger.warning(f'{wearer.name} still wears {gear_text(piece)} instead of {gear_text(old)}')
            # A piece that did not show in time may be on all the same: read again what these members wear
            for wearer, _, _ in moves[:len(done) + 1]:
                self.gear_worn.pop(wearer.row, None)
        self.gear_leave()
        return whole

    def gear_put_on(self, piece, old):
        """
        Put a loose piece on. 替换 is pressed only with its name on the right and no portrait on its cell, and no
        question is agreed to: the one known, 此装备已被其他角色穿戴，是否替换, would take it from somebody.

        Args:
            piece (GearState):
            old (GearState | None): What the slot has now, None for nothing

        Returns:
            bool: Once the page shows 卸下 for the piece

        Pages:
            in: 装备替换
            out: 装备替换, the tab of its slot
        """
        gear = Gear.find(piece.gear)
        if not self.replace_tab_open(gear.slot):
            return False
        offer = self.gear_offer_find(piece)
        if offer is None:
            logger.warning(f'{gear_text(piece)} is not in the list')
            return False
        if old is None and self.replace_is_equipped():
            logger.warning(f'The slot of {gear.cn} was read as empty, but has a piece')
            return False
        taps = presses = 0
        refused = False
        tap = Timer(2, count=3)
        for _ in self.loop(timeout=25, skip_first=False):
            if self.appear(POPUP_CONFIRM):
                if self.handle_popup_cancel():
                    logger.warning(f"The game asks about {gear.cn}, cancel: "
                                   f"{save_frame(self.device.image, 'grow', 'wear_question')}")
                    refused = True
                continue
            if not self.appear(SOUL_REPLACE_CHECK):
                continue
            if refused:
                return False
            if self.gear_title_read() == (gear.cn, piece.level):
                if self.replace_is_equipped():
                    if presses:
                        return True
                    # The name comes before the button: that is the 卸下 of the piece before
                    continue
                if presses < WEAR_PRESSES and not cell_worn(self.device.image, offer.cell) \
                        and self.appear_then_click(REPLACE_EQUIP, interval=4):
                    presses += 1
                continue
            if not presses and tap.reached_and_reset():
                if taps >= CELL_TAPS:
                    break
                self.device.click(offer.button)
                taps += 1
        logger.warning(f"{gear_text(piece)} not put on: {save_frame(self.device.image, 'grow', 'wear')}")
        return False
