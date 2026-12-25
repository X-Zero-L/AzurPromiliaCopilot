"""
Setting GearEquip `plan`: a member puts on the pieces its gear plan names (tasks/planner/gear.py) that lie in the bag.

装备替换 lists the pieces of a slot three in a row, by the game's order: the rarity first, in each the pieces somebody
wears, the portrait of who does on the cell, then the loose ones. A cell shows a picture, its 品阶 and its level, no
name. Every piece has a picture of its own, so the cells are told apart with those of the game data (assets/grow/icons),
and the name on the right is compared once a cell is tapped, before anything is put on. It costs nothing and can be put
back; a piece with a portrait is never taken.
"""
import json
import os
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations

import cv2
import numpy as np
from alasio.base.image.color import rgb2gray
from alasio.base.timer import Timer
from alasio.ext import env
from alasio.logger import logger

from assets.base.popup.asset import POPUP_CONFIRM
from assets.grow.soul.asset import SOUL_REPLACE_CHECK
from assets.planner.asset import REPLACE_EQUIP
from module.base.base import match_image
from module.base.button import ClickButton
from module.base.frames import save_frame
from module.ocr.ocr import Digit, Ocr
from tasks.grow.keywords import Gear, GearQuality
from tasks.item.icon import ItemIcon
from tasks.planner.gear import WEAPON, gear_plan, is_carry
from tasks.planner.model import GearState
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
# From the center of a cell, (x1, y1, x2, y2). The portrait stands on the right end of the bar
CELL_LEVEL = (-32, 33, 27, 53)
CELL_QUALITY = (-4, -54, 46, -31)
CELL_WEARER = (29, 36, 41, 48)
WEARER_BRIGHT = 120
# Three rows up. The list is through when a drag moves nothing
LIST_DRAG = ((270, 560), (270, 200))
LIST_DRAGS = 12
# Presses on 替换 for one piece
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
    gear: int
    level: int
    # GearQuality id, 0 if not read
    quality: int
    button: ClickButton

    @property
    def rank(self):
        """The level first: it was paid for, the next 品阶 is 10 % of the main stat at most"""
        return self.level, self.quality


def gear_text(gear, level, quality):
    """'汹潮 +12 精良' for the log, 'nothing' for an empty slot"""
    keyword = Gear.find_or_none(gear) if gear else None
    grade = GearQuality.find_or_none(quality) if quality else None
    return ' '.join(text for text in (keyword.cn if keyword is not None else 'nothing', f'+{level}' if keyword else '',
                                      grade.cn if grade is not None else '') if text)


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


def set_effects(gear):
    """
    Args:
        gear (Iterable[int]): Gear ids of the slots, 0 for one not known

    Returns:
        int: Pieces that count for the effects of 2 and of 4 pieces of a set
    """
    sets = Counter(keyword.set for keyword in map(Gear.find_or_none, filter(None, gear)) if keyword and keyword.set)
    return sum(4 if n >= 4 else 2 if n >= 2 else 0 for n in sets.values())


def wear_picks(gear, plan, offers):
    """
    Which of the loose pieces of the plan are put on: as many as possible, but
    - not over a piece of the recommended sets, or a weapon of the character's kind, that has a higher level;
    - only as many as give back the set effects they take apart: one piece of the new set does not break up four of the
      old one, two do (two and two), and so does the whole set.

    Args:
        gear (Iterable[GearState]): What the character wears
        plan (GearPlan):
        offers (dict[int, GearOffer]): Slot -> loose piece of the plan

    Returns:
        list[int]: Slots
    """
    worn = {piece.slot: piece for piece in gear}
    slots = []
    for slot, offer in sorted(offers.items()):
        old = worn.get(slot)
        keyword = Gear.find_or_none(old.gear) if old is not None and old.gear else None
        if keyword is not None and plan.keeps(keyword) and offer.level < old.level:
            continue
        slots.append(slot)
    weapon = [slot for slot in slots if slot == WEAPON]
    rest = [slot for slot in slots if slot != WEAPON]
    now = {slot: piece.gear for slot, piece in worn.items()}
    effects = set_effects(now.values())
    for count in range(len(rest), 0, -1):
        for picked in combinations(rest, count):
            if set_effects({**now, **{slot: offers[slot].gear for slot in picked}}.values()) >= effects:
                return weapon + list(picked)
    return weapon


def replace_page(image, gear):
    """
    What a page of the list says about a piece.

    Args:
        image (np.ndarray): Screenshot of 装备替换, the tab of its slot
        gear (Gear):

    Returns:
        tuple[list[GearOffer], bool, bool]: Its cells without a portrait, if every picture that could be it is drawn,
            and if there may be more of it further down: the list goes down in rarity, only the piece of the
            character itself comes before all others
    """
    cells = replace_cells(image)
    rarities = [cell_rarity(image, cell) for cell in cells]
    loose = [cell for cell, rarity in zip(cells, rarities)
             if rarity in (None, gear.rarity) and not cell_worn(image, cell)]
    offers = []
    for cell in loose:
        if not cell_is_gear(image, cell, gear):
            continue
        level = Digit(cell_area(cell, CELL_LEVEL), name='GearCellLevel').ocr_single_line(image)
        quality = GearQuality.find_ocr(
            Ocr(cell_area(cell, CELL_QUALITY), name='GearCellQuality').ocr_single_line(image))
        offers.append(GearOffer(gear=gear.id, level=level, quality=quality.id if quality is not None else 0,
                                button=ClickButton(cell_area(cell, (-25, -25, 25, 25)), name='REPLACE_CELL')))
    below = [rarity is not None and rarity < gear.rarity for rarity in rarities[-len(REPLACE_COLUMNS):]]
    return offers, bool(cells) and all(cell_drawn(image, cell) for cell in loose), not all(below)


class GrowWear(PlannerScan):
    # Roster row -> Gear.slot -> screenshot of its list on 装备替换, from the read of what the member wears
    gear_pages = {}

    def grow_gear_wear(self, rows, player_level):
        """
        The loose pieces of the plans, the damage dealer's first. Setting GearEquip `plan` puts them on. `empty` only
        notes those in sight when the gear worn was read, for the report of the day: that takes no time in the game.

        Args:
            rows (list[int]): Roster rows of the team
            player_level (int): 星识等级

        Returns:
            dict[str, list[str]]: Character -> pieces of its plan that lie in the bag and are not worn at the end

        Pages:
            in: Any
            out: page_character
        """
        wear = self.config.Grow.GearEquip == 'plan'
        members = self.grow_gear_read(rows)
        squad = [name for name, _ in members.values()]
        left = {}
        for row in sorted(members, key=lambda row: (not is_carry(members[row][0], squad), rows.index(row))):
            name, gear = members[row]
            plan = gear_plan(name, squad, player_level)
            if gear is None or plan is None:
                continue
            wanted = {piece.slot: piece for piece in plan.missing(gear)}
            offers = {}
            ask = {}
            for slot, piece in wanted.items():
                image = self.gear_pages.get(row, {}).get(slot)
                found, drawn, more = replace_page(image, piece) if image is not None else ([], False, True)
                if found:
                    offers[slot] = max(found, key=lambda offer: offer.rank)
                if found or more or not drawn:
                    ask[slot] = piece
            if wear and ask:
                self.character_show(row)
                if not self.soul_replace_open():
                    continue
                offers = {slot: self.gear_offer_find(piece) for slot, piece in ask.items()}
                offers = {slot: offer for slot, offer in offers.items() if offer is not None}
            for offer in offers.values():
                logger.attr('GearOffer', f'{name}: {gear_text(offer.gear, offer.level, offer.quality)}')
            picks = wear_picks(gear, plan, offers)
            stay = [wanted[slot].cn for slot in offers if slot not in picks]
            if stay:
                logger.info(f'{name} keeps what it wears instead of {stay}: a higher level, or a set effect')
            worn = {piece.slot: piece for piece in gear}
            for slot in picks:
                piece = self.gear_put_on(wanted[slot]) if wear else None
                if piece is None:
                    left.setdefault(name, []).append(wanted[slot].cn)
                    continue
                old = worn.get(slot) or GearState(slot=slot, gear=0)
                logger.attr('GearWear', f'{name}: {gear_text(old.gear, old.level, old.quality)} -> '
                                        f'{gear_text(piece.gear, piece.level, piece.quality)}')
                worn[slot] = piece
                self.gear_worn[row] = tuple(piece for _, piece in sorted(worn.items()))
                self.raised.add(row)
            if wear and ask:
                self.gear_leave()
        self.gear_pages = {}
        logger.attr('GearLoose', left)
        return left

    def gear_offer_find(self, gear):
        """
        Look for a piece nobody wears, from the top of the list on.

        Args:
            gear (Gear):

        Returns:
            GearOffer | None: The one with the highest level, its button in sight

        Pages:
            in: 装备替换
            out: 装备替换, the tab of its slot
        """
        if not self.replace_tab_open(gear.slot):
            return None
        best, last, found = None, None, []
        for drags in range(LIST_DRAGS + 1):
            found, more = self.gear_page_read(gear)
            best = max([*found, *([best] if best else [])], key=lambda offer: offer.rank, default=None)
            page = self.image_crop(REPLACE_LIST)
            if not more or drags == LIST_DRAGS or (last is not None and match_image(page, last)):
                break
            last = page
            self.device.drag(*LIST_DRAG, name='REPLACE_LIST_DRAG')
        if best is None or best in found:
            return best
        for _ in range(LIST_DRAGS):
            self.device.drag(*LIST_DRAG[::-1], name='REPLACE_LIST_DRAG_UP')
            found, _ = self.gear_page_read(gear)
            again = next((offer for offer in found if offer.rank == best.rank), None)
            if again is not None:
                return again
        return None

    def gear_page_read(self, gear):
        """
        Returns:
            tuple[list[GearOffer], bool]: As replace_page(), once the list stands still and its pictures are there

        Pages:
            in: 装备替换
        """
        self.wait_until_stable(REPLACE_LIST, timeout=Timer(3, count=6))
        found, more = [], True
        for _ in self.loop(timeout=3):
            found, drawn, more = replace_page(self.device.image, gear)
            if drawn:
                break
        return found, more

    def gear_put_on(self, gear):
        """
        Put a loose piece on. 替换 is pressed only with its name on the right, and no question is agreed to: the one
        known, 此装备已被其他角色穿戴，是否替换, would take it from somebody.

        Args:
            gear (Gear):

        Returns:
            GearState | None: The piece once the page shows 卸下 for it

        Pages:
            in: 装备替换
            out: 装备替换, the tab of its slot
        """
        offer = self.gear_offer_find(gear)
        if offer is None:
            logger.warning(f'{gear.cn} is not in the list again')
            return None
        presses = 0
        refused = False
        tap = Timer(2, count=3)
        for _ in self.loop(timeout=25):
            if self.appear(POPUP_CONFIRM):
                if self.handle_popup_cancel():
                    logger.warning(f"The game asks about {gear.cn}, cancel: "
                                   f"{save_frame(self.device.image, 'grow', 'wear_question')}")
                    refused = True
                continue
            if not self.appear(SOUL_REPLACE_CHECK):
                continue
            if refused:
                return None
            if self.gear_title_read() == (gear.cn, offer.level):
                if self.replace_is_equipped():
                    quality = self.gear_quality_read()
                    return GearState(slot=gear.slot, gear=gear.id, level=offer.level,
                                     quality=quality.id if quality is not None else offer.quality)
                if presses < WEAR_PRESSES and self.appear_then_click(REPLACE_EQUIP, interval=4):
                    presses += 1
                continue
            if not presses and tap.reached_and_reset():
                self.device.click(offer.button)
        logger.warning(f"{gear.cn} +{offer.level} not put on: {save_frame(self.device.image, 'grow', 'wear')}")
        return None
