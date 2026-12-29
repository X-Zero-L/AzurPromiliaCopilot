"""
Special kibo (异色 / 闪光 / 星彩 / 珍迹): how one is told on the screen, and the record of each one the kibo farm
saw or caught and of each one hatched.

Variants of a species in the client data (numbers of pet.petDailyRefreshProb, texts of world_filter_mark 9901-9905):
1 异色, 2 闪光, 3 闪光异色, 4 星彩, 5 闪光星彩. Names: pet.nameSp「异色小浮蝶」for 异色, pet.petColorName「星彩小浮蝶」
for 星彩; JP「異彩のハルウ」/「星彩のハルウ」. A name with one of SHINY_WORDS (JP: words_jp.json) is a special kibo.

The other way round is NOT true: of the 196 species that can be 闪光 only the four of FLASH_NAMED have a name for it (it
says 异色). 库库尔, 萤萤, 木灵苞 and 岩甲蜥, seen as 闪光 from 12-22 to 12-25, had their plain name on the plate and no
word before it, only SPECIAL above it (plate_word()). A 珍迹 kibo has the plain name of its species too, and that
species is what tells it.

So a plain name is no proof, and neither is a big map without a marker (the markers 9901-9905 look like those of the
呱呱 letters, not of every special kibo). What proves an ordinary enemy is its group: world_enemy_group.groupType 1 says
「不能刷出特殊奇波」. enemy_proof() is the one place that decides, the setting SpecialKibo.Unproven what the tasks do
with an enemy that is not proven.

Odds from the client data (pet.petDailyRefreshProb / petOnceRefreshProb, pet_special_boss_prob, per million):
小浮蝶 / 浮蝶 / 幻蝶 3238 on the 04:00 spawn and 647 on a respawn; the 森彩灵蝶 boss 2832 and 566.

    record = ShinyRecord.for_config(config)
    record.add('caught', '异色小浮蝶', plane=100000, position=(-300, 24), screenshot=path)
    record.save()
"""
import difflib
import re
import time
from collections import Counter
from dataclasses import replace
from functools import lru_cache

import cv2
import numpy as np
from alasio.base.image.imfile import crop
from alasio.logger import logger

from module.base.lang import game_lang
from module.base.words import has_any_word, variants
from module.config.config_file import ConfigFile
from module.ocr.models import OCR_MODEL
from module.ocr.ocr import Ocr
from tasks.kibo.box_rules import RARE_SPECIES
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.keywords.ordinary import ORDINARY_GROUPS
from tasks.kibo.name_votes import split_tag
from tasks.kibo.plate import PLATE_AREA, guard_levels, has_label, kibo_plates_fast, plate_icon, plate_scale
from tasks.kibo.special_plate import PURPLE, read_special

# CN words of the special variants, has_any_word() matches their JP words too
SHINY_WORDS = ('异色', '闪光', '星彩', '珍迹')
# The name line under the icon of a wild kibo plate, from the icon centre (measured on 小浮蝶 plates at 5-25 m:
# 「Lv.27」left of the icon, the name centred below it, 8 px glyphs). Wide enough for「异色小浮蝶」
PLATE_NAME_OFFSET = (-64, 5, 30, 20)
# For plate_species(), px on a plate of normal size from its icon. The plate with room for a tag before the name, and
# the rows of the name in it
NAME_AREA = (-66, -14, 28, 20)
NAME_ROWS = (5, 18)
# Where the icon is: radius, and the share of white from which on something is there (.10-.27 with an icon). The ring
# around it
NAME_CARD = 7
NAME_CARD_WHITE = .06
NAME_RING = 10
# Middle of the name: that of 「Lv.N」, or that of 「Lv.N」 and the icon. How far it may be off: a hidden tag moves it
# by one glyph. 75 plates of 12-23: up to 1.6
NAME_MIDDLE = {False: -18.8, True: -13.7}
NAME_OFF = 2.2
# To the left it may be farther off, a hidden tag moves it to the right: up to 3.0 on 40 plates of camps, 12-24
NAME_OFF_LEFT = 3.6
# What looks like the icon and is not proven one: a light on a leaf before a plate without it, with a hidden tag, has
# the name 2.4 to the right of where it is on a plate with the icon
NAME_ICON = .55
NAME_OFF_ICON = 0.
# JP, 130 plates of 12-23: with the icon .1 to 2.6 farther left. None without it was seen, so none of those is sure. A
# tag has three glyphs, hidden it moves the name by 9
NAME_MIDDLE_JP = {True: -14.9}
# Width of a glyph, and how much a line may be off the name read. The same plates: 19.3-24.3 for three glyphs, 35.3-41.3
# for five
NAME_GLYPH = 7.5
NAME_GLYPH_JP = 6.5
NAME_WIDE = 3.
# Flowers and the text of a tracker beside the name are white strokes too and make the line wider: then the glyphs of
# the name alone tell where it stands, on 23 of the 32 plates refused for the place at 12-25 19:23. Middle of the first
# and the last one, how far it may be off as NAME_OFF_LEFT and NAME_OFF: on 357 plates that were read -3.3 to 2.6, half
# of them within .6. With a hidden tag before it 5.9 and more to the right (201 plates, 6 species), and 2.4 on a plate
# without the icon that has a light where that would be. And px from one glyph to the next, 6.2 to 9.2 on those plates
NAME_OFF_GLYPHS = (-3.6, 1.)
NAME_PITCH = (6., 9.2)
# Languages with recorded plates of both words that can stand before a name, 异色 and 星彩: covered by hand, none of
# them passed (test_name_glyphs.py)
NAME_GLYPHS_PROVEN = ('cn',)
# The name is white, whatever shines through: difference of the channels
NAME_COLOUR = 70
# How much the plate is enlarged, and the widest gap between two glyphs then
NAME_ZOOM = 3
NAME_GAP = 14
# Logarithm of the likelihood of the name that fits best, and how much more likely it has to be than any other one.
# Plates of 12-23 and 12-24: 菇噜噜 read as 碧咖咖 -13.9 and 10.5, a part of a name behind grass 7.7
NAME_FIT = -20.
NAME_SURE = 8.
# The same for a catch, where a wrong one costs a look: a true name behind grass has 3.3, words of the scene and menus
# up to 2.9 (3,459 frames). Below NAME_SURE the fit has to be better, 48 of 49 true ones have -14 at least
NAME_SURE_CATCH = 3.
NAME_FIT_CATCH = -16.
# How much less likely than the text read character by character it may be. A species that is not known is read well: on
# 271 plates of 12-19 to 12-24 with their own species left out, the name most like it was 10 and more behind the text.
# Of the right names 17 are farther off
NAME_OFF_TEXT = 9.
# So much more for names with a glyph the model hardly knows (啵 啪 鳐 蜥 鹫 鸮 ...): how far each was behind the text
# when it was drawn as on a far plate, the middle of six drawings, all of them the best fit. 8 of 26 plates of 啵啵丁
# were given up as 「酸酸丁」 and the like (12-19 to 12-25). With its own name left out of the list, no drawing of one
# of the 248 species passes because of this. One glyph of a tag before one of them may pass (色小暮鸮, 彩烈豹): only
# NAME_WIDE and NAME_OFF refuse it then. From 11 on NAME_FIT is the limit
NAME_BEHIND = {
    '飞鳐': 13, '兔耳鳐': 12, '噼啪丁': 11, '穿甲蜥': 10, '啵啵丁': 10, '小狮鹫': 9, '焰翎龙': 8, '星鳐': 8,
    '小暮鸮': 8, '夜猫鸮': 8, '晶晶萤': 8, '幽幽稻草人': 8, '岩甲蜥': 7, '钻山蜥': 7, '风翼狮鹫': 7, '导电螳': 7,
    '电锯螳': 7, '椒鸡': 7, '薇薇安的狮鹫': 7, '三角蜥': 6, '覆甲犰': 6, '竖耳蝠': 6, '烈豹': 6, '蓬尾狐': 6,
    '阿兹莱霆': 6, '角斗蜥': 5, '小芽狐': 5,
}
# A 闪光 kibo says its plain name in the middle of its plate, no tag (库库尔, 萤萤, 木灵苞, 岩甲蜥): only the word
# SPECIAL above tells. Where that is, px of a plate of normal size: half its width from the middle of the plate, rows
# from the icon
WORD_HALF = 22
WORD_ROWS = (-19, -8)
# Something is written there from this share of px on that are light in every channel and lighter than what is around
# them: .027 and more on 151 plates with the word, 16 of 238 ordinary ones have more than .01 (white flowers, buttons)
WORD_WHITE = 140
WORD_STROKES = .01
# Or the right end of its glow shows, a share of the right half with some room around it. Two small words on a light
# sky have .018 and .027 (JP 12-28, a 星彩 one), they were taken for nothing at .03. Of 466 looks at ordinary plates
# that were empty then one has more than .008: the red aura of a 环影猴, .0295. Of the cut-outs of 12-25 one has .0096,
# so not lower. Violet flowers above others reached .071, those have strokes or a button there, too. Known limit: the
# letters of the two have strokes of .0055 and .0064, so a leaf before the violet end of such a word leaves nothing.
# Or it is so light all over that white letters do not show
WORD_GLOW = .01
WORD_LIGHT = .3
WORD_ROOM = (6, 5)
# The word is read this far around its middle
WORD_REACH = (55, 22)
# It comes a moment after its plate: twice a 星彩 one had none, and .5 and .7 s later it had (12-23 17:31 and 17:32).
# The picture before those shows no plate yet, so it took 1.2 and 1.4 s at most. Every plate is looked at that long
# before the first hit
WORD_SECONDS = 1.5
# The two ends of its glow in a range that takes in pale ones, through leaves, in haze or far off: word_colours(). With
# PURPLE and TEAL a word that is read has .14 only. In this range the stronger end has .5 and more on some 300 words of
# CN and JP pictures, also on those in the open that are not read. Of the 14 places in the open that were taken for a
# word on 12-29 without being one 8 have .06 at most, the others show sky or flowers of these colours and stay doubtful
WORD_TEAL = ((68, 38, 80), (106, 255, 255))
WORD_PURPLE = ((115, 28, 80), (162, 255, 255))
WORD_COLOUR = .1
# Middle and size of an end, and how far off it may be
WORD_END = (16.5, 11, 7, 5)
# What another plate covers: to each side of its middle, above and below the row of its icon
WORD_PLATE = (45, 9, 22)
# Client languages where that takes a doubtful word back. JP has two kibo with the word on its pictures, no 闪光 one
WORD_COLOURS_PROVEN = ('cn',)
# Buttons and pictures of the world HUD, what stands behind them is not seen: map, scan, menu, team, card, fight
WORD_HUD = ((0, 0, 245, 205), (275, 22, 332, 78), (680, 22, 1255, 78), (1090, 120, 1255, 312), (1170, 350, 1240, 412),
            (800, 350, 1240, 690))
# KiboSpecies ids whose 闪光 variant has a name of its own (pet.nameSp, second entry): 小浮蝶 浮蝶 幻蝶 森彩灵蝶. Only
# for these a plain name means a plain kibo
FLASH_NAMED = frozenset({500043, 500044, 500045, 500185})
# What enemy_proof() says about an enemy
PROOF_ORDINARY = 'ordinary'
PROOF_SPECIAL = 'special'
PROOF_UNPROVEN = 'unproven'
# Rows kept in the record of those that were only seen or left
SHINY_RECORD_LIMIT = 200


def is_shiny_name(text):
    """
    Args:
        text (str): A kibo name read off the screen

    Returns:
        bool: If the name is the one of a special variant
    """
    return bool(text) and has_any_word(text, *SHINY_WORDS)


def is_rare_name(text, misread=1):
    """
    The other half of is_shiny_name(): a 珍迹 kibo has no word before its name, only its species tells it.

    Args:
        text (str): A kibo name read off the screen, CN or JP, with a tag, a level or spaces around it at times
        misread (int): Characters that may be wrong. Every other species, tagged or not, is three and more away from
            these names. 0 where the answer allows something, as a hit on a 珍迹 kibo (special_kind)

    Returns:
        bool: If it is the name of a species of RARE_SPECIES
    """
    clean = _clean(text)
    names = [name for i in RARE_SPECIES for name in (KiboSpecies.instances[i].cn, KiboSpecies.instances[i].jp) if name]
    return any(sum(a != b for a, b in zip(name, clean[at:])) <= misread
               for name in names for at in range(len(clean) - len(name) + 1))


def enemy_proof(groups=(), name='', species=(), special=False):
    """
    Whether an enemy can be a special kibo. Every task that attacks in the open world asks here.

    Args:
        groups (tuple[int, ...]): world_enemy_group ids of what stands here, () if not known
        name (str): Its name read off the screen, '' if not read
        species (tuple[int, ...]): KiboSpecies ids it can be, together with `name`
        special (bool): If a marker or a letter tells of a special kibo here

    Returns:
        str: PROOF_SPECIAL, never attacked; PROOF_ORDINARY; PROOF_UNPROVEN if nothing tells
    """
    if special or is_shiny_name(name) or is_rare_name(name):
        return PROOF_SPECIAL
    if groups and all(group in ORDINARY_GROUPS for group in groups):
        return PROOF_ORDINARY
    if name and species and all(i in FLASH_NAMED for i in species):
        return PROOF_ORDINARY
    return PROOF_UNPROVEN


def unproven_strict(config):
    """
    Returns:
        bool: If the player wants enemies that are not proven ordinary left alone (SpecialKibo.Unproven)
    """
    return getattr(getattr(config, 'SpecialKibo', None), 'Unproven', 'usual') == 'strict'


def plate_name(image, plate):
    """
    The name on a wild kibo plate, read once when the plate is chosen as the target.

    Args:
        image: Screenshot, RGB
        plate (KiboPlate):

    Returns:
        str: '' if unreadable
    """
    if plate.name is not None:
        return plate.name
    x, y = plate.icon
    dx1, dy1, dx2, dy2 = (int(round(d * plate.scale)) for d in PLATE_NAME_OFFSET)
    area = (max(x + dx1, 0), max(y + dy1, 0), min(x + dx2, 1280), min(y + dy2, 720))
    if area[2] - area[0] < 20 or area[3] - area[1] < 8:
        return ''
    plate.name = Ocr(area, name='OCR_PLATE_NAME').ocr_single_line(image).strip()
    return plate.name


def _name_line(image, plate):
    """
    The name line of a plate enlarged, its glyphs are 8 px high on a far one and read badly as they are.

    Returns:
        tuple[tuple, float, float, bool, float]: Where the glyphs of the line are on the screen, their width, how far
            their middle is off the middle of a plate, both on a plate of normal size, if the icon is proven or surely
            not there, and that middle from the icon
        str: Why there is none: no glyphs, or the icon or the colour of the name is not that of an ordinary kibo
    """
    x, y = plate.icon
    left, top, right, bottom = (int(round(d * plate.scale)) for d in NAME_AREA)
    if x + left < 0 or y + top < 0 or x + right > image.shape[1] or y + bottom > image.shape[0]:
        return 'edge'
    size = [(NAME_AREA[i + 2] - NAME_AREA[i]) * NAME_ZOOM for i in (0, 1)]
    area = cv2.resize(np.ascontiguousarray(image[y + top:y + bottom, x + left:x + right]), size,
                      interpolation=cv2.INTER_CUBIC)
    luma = cv2.cvtColor(area, cv2.COLOR_RGB2GRAY)
    rows, columns = np.ogrid[:size[1], :size[0]]
    from_icon = np.hypot(columns / NAME_ZOOM + NAME_AREA[0], rows / NAME_ZOOM + NAME_AREA[1])
    icon = sure = plate_icon(image, plate)
    if not icon and (luma[from_icon < NAME_CARD] > 170).mean() >= NAME_CARD_WHITE:
        # No proof, and not nothing either: the icon in bad light, or a light on a leaf in front of the plate
        icon = plate_icon(image, plate, similarity=NAME_ICON)
        if not icon:
            return 'icon'
    else:
        sure = True
    middle = (NAME_MIDDLE_JP if game_lang() == 'jp' else NAME_MIDDLE).get(icon)
    if middle is None:
        return 'icon'
    # White strokes on whatever is behind them, without the ring of the icon
    glyphs = (cv2.morphologyEx(luma, cv2.MORPH_TOPHAT, np.ones((15, 15), np.uint8)) > 45) & (luma > 150)
    glyphs[from_icon < NAME_RING] = False
    line = slice(*((row - NAME_AREA[1]) * NAME_ZOOM for row in NAME_ROWS))
    columns = np.where(glyphs[line].sum(axis=0) >= 2)[0]
    if not len(columns):
        return 'no name'
    centre = (middle - NAME_AREA[0]) * NAME_ZOOM
    runs = np.split(columns, np.where(np.diff(columns) > NAME_GAP)[0] + 1)
    first, last = min(runs, key=lambda r: max(r[0] - centre, centre - r[-1], 0))[[0, -1]]
    strokes = area[line, first:last + 1][glyphs[line, first:last + 1]].astype(int)
    if np.median(strokes.max(axis=1) - strokes.min(axis=1)) > NAME_COLOUR:
        return 'colour'
    box = [int(round(value / NAME_ZOOM * plate.scale)) for value in (first - 6, line.start, last + 7, line.stop)]
    box = (x + left + max(box[0], 0), y + top + box[1], x + left + box[2], y + top + box[3])
    return box, (last - first + 1) / NAME_ZOOM, ((first + last) / 2 - centre) / NAME_ZOOM, sure, middle


class OcrPlateSpecies(Ocr):
    def __init__(self, area, scale):
        super().__init__(area, name='OCR_PLATE_SPECIES')
        self.zoom = NAME_ZOOM / scale

    def pre_process(self, image):
        return cv2.resize(image, None, fx=self.zoom, fy=self.zoom, interpolation=cv2.INTER_CUBIC)

    def ocr_among(self, image, names):
        """
        Args:
            image (np.ndarray): Screenshot
            names (dict[str, int]): {name: species id} of every species

        Returns:
            tuple[str, str, float, float, float]: The text read character by character, the name that fits best, how
                well (NAME_FIT), how much less than the text (NAME_OFF_TEXT), and how much better than the best other
                species and the best name with a word of a special kibo before it (NAME_SURE)
        """
        start = time.time()
        lines = _name_lines(tuple(names))
        text, own, fits = OCR_MODEL.rec_among(self.pre_process(crop(image, self.area, copy=False)), lines)
        order = np.argsort(-fits)
        best = lines[order[0]]
        others = (fits[i] for i in order[1:] if names.get(lines[i]) != names.get(best))
        fit, sure = float(fits[order[0]]), float(fits[order[0]] - next(others))
        self._log(f'{text}, {best} {fit:.1f}, {own - fit:.1f} behind the text, {sure:.1f} before the next', start)
        return text, best, fit, own - fit, sure


def name_glyphs(image, plate, box, name, middle):
    """
    Where the glyphs of a name stand, whatever is beside them.

    Args:
        image: Screenshot, RGB
        plate (KiboPlate): Its scale is that of plate_scale()
        box (tuple): Of the line, by _name_line()
        name (str): That fits it best
        middle (float): Where the middle of a name is on such a plate, from the icon

    Returns:
        tuple[float, float]: How far the middle of the first and the last glyph is off that, and px from one glyph to
            the next, both on a plate of normal size. None if they are not found
    """
    line = OcrPlateSpecies(box, plate.scale)
    places = OCR_MODEL.rec_places(line.pre_process(crop(image, box, copy=False)), name)
    if len(places) < 2:
        return None
    first, last = ((box[0] + place / line.zoom - plate.icon[0]) / plate.scale for place in (places[0], places[-1]))
    return (first + last) / 2 - middle, (last - first) / (len(places) - 1)


def _is_name_in_place(image, plate, box, text, name, middle, sure):
    """
    If the whole name was read, and its glyphs themselves stand where those of a name without a tag do.

    Args:
        image: Screenshot, RGB
        plate (KiboPlate): Its scale is that of plate_scale()
        box (tuple): Of the line, by _name_line()
        text (str): Read there
        name (str): That fits it best
        middle (float): Where the middle of a name is on such a plate, from the icon
        sure (bool): If the icon is proven or surely not there

    Returns:
        bool: Never in a language without NAME_GLYPHS_PROVEN, the measure is only written down there
    """
    start = time.time()
    found = name_glyphs(image, plate, box, name, middle)
    if found is None:
        return False
    off, pitch = found
    inside = (_clean(text) == _clean(name)
              and NAME_OFF_GLYPHS[0] <= off <= (NAME_OFF_GLYPHS[1] if sure else NAME_OFF_ICON)
              and NAME_PITCH[0] <= pitch <= NAME_PITCH[1])
    proven = game_lang() in NAME_GLYPHS_PROVEN
    logger.info(f'Plate {name}: read as {text}, its glyphs {off:+.1f} off the middle, {pitch:.1f} apart, '
                f'{"in place" if inside else "not in place"}{"" if proven else ", only written down"}, '
                f'{time.time() - start:.3f}s')
    return inside and proven


@lru_cache(maxsize=4)
def _name_lines(names):
    """
    Returns:
        tuple[str, ...]: The names, and each with every word of a special kibo before it
    """
    words = [text for word in SHINY_WORDS for text in variants(word)]
    return names + tuple(word + name for word in (*words, *(f'{word}の' for word in words)) for name in names)


def plate_word(image, plate):
    """
    The word SPECIAL above a plate, the only thing that tells a 闪光 kibo from an ordinary one of its species. Asked
    wherever a plain name is to mean an ordinary kibo: not looked at is not the same as not there.

    Args:
        image: Screenshot of the world HUD, RGB
        plate (KiboPlate):

    Returns:
        str: 'special' if the word is read there. 'word' if it is not sure: its place is not in the picture or behind a
            button, or something light is there that is not read. '' if surely nothing is written there
    """
    x, y, scale = _word_plate(image, plate)
    if _is_word_open(image, x, y, scale) and not _is_word_like(image, x, y, scale):
        return ''
    word = read_special(image, (x, y + sum(WORD_ROWS) / 2 * scale), reach=[int(size * scale) for size in WORD_REACH])
    return 'word' if word is None else 'special'


def word_colours(image, plate, plates=()):
    """
    How much of the glow behind the word SPECIAL is above a plate: teal at its left end, purple at its right end. For a
    plate_word() of 'word', where nothing is read. Little of both on one picture is no proof, the word comes a moment
    after its plate (WORD_SECONDS). Something without colour over both ends, a message or a bar, is not told from
    nothing there.

    Args:
        image: Screenshot of the world HUD, RGB
        plate (KiboPlate):
        plates (list[KiboPlate]): Every plate of the screenshot

    Returns:
        tuple[float, float] | None: Shares of the two ends. None if that is not known: a part of its place is outside
            the picture, behind a button or behind another plate
    """
    x, y, scale = _word_plate(image, plate)
    if not _is_word_open(image, x, y, scale):
        return None
    left, right, up, down = _word_box(x, y, scale)
    for other in plates:
        if other.icon == plate.icon:
            continue
        middle, row, size = _word_plate(image, other)
        wide, above, below = WORD_PLATE
        if (left < middle + wide * size and right > middle - wide * size
                and up < row + below * size and down > row - above * size):
            return None
    middle, end, wide, high = WORD_END
    half, top = middle + end / 2 + wide, WORD_ROWS[0] - high
    size = int(2 * half * NAME_ZOOM), int((WORD_ROWS[1] + high - top) * NAME_ZOOM)
    step = scale / NAME_ZOOM
    area = cv2.warpAffine(image, np.float32([[step, 0, x - half * scale], [0, step, y + top * scale]]), size,
                          flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
    hsv, box = cv2.cvtColor(area, cv2.COLOR_RGB2HSV), end * NAME_ZOOM
    shares = []
    for colour, side in ((WORD_TEAL, np.s_[:, :size[0] // 2]), (WORD_PURPLE, np.s_[:, size[0] // 2:])):
        share = cv2.boxFilter(cv2.inRange(hsv, *colour)[side].astype(np.float32) / 255, -1, (box, box),
                              borderType=cv2.BORDER_CONSTANT)
        shares.append(float(share.max()))
    return shares[0], shares[1]


def _word_plate(image, plate):
    """
    Returns:
        tuple[float, float, float]: Middle of a plate and y of its icon on the screen, and its scale
    """
    scale = plate_scale(image, plate) or plate.scale
    x, y = plate.icon
    return x + NAME_MIDDLE[plate_icon(image, replace(plate, scale=scale))] * scale, y, scale


def _word_box(x, y, scale):
    """
    Returns:
        tuple[float, float, float, float]: left, right, top and bottom of the word above a plate
    """
    return x - WORD_HALF * scale, x + WORD_HALF * scale, y + WORD_ROWS[0] * scale, y + WORD_ROWS[1] * scale


def _is_word_open(image, x, y, scale):
    """
    Returns:
        bool: If the whole place of the word is in the picture and not behind a button (WORD_HUD)
    """
    left, right, up, down = _word_box(x, y, scale)
    return (left >= 0 and up >= 0 and right <= image.shape[1] and down <= image.shape[0]
            and not any(left < x2 and right > x1 and up < y2 and down > y1 for x1, y1, x2, y2 in WORD_HUD))


def _is_word_like(image, x, y, scale):
    """
    Args:
        image: Screenshot, RGB
        x (float): Middle of a plate on the screen
        y (float): Of its icon
        scale (float): Of the plate

    Returns:
        bool: If something is written above it, or could be
    """
    wide, high = WORD_ROOM
    half, top = WORD_HALF + wide, WORD_ROWS[0] - high
    size = 2 * half * NAME_ZOOM, (WORD_ROWS[1] + high - top) * NAME_ZOOM
    step = scale / NAME_ZOOM
    place = np.float32([[step, 0, x - half * scale], [0, step, y + top * scale]])
    area = cv2.warpAffine(image, place, size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_REPLICATE)
    white = area.min(axis=2)
    strokes = (cv2.morphologyEx(white, cv2.MORPH_TOPHAT, np.ones((15, 15), np.uint8)) > 45) & (white > WORD_WHITE)
    word = np.s_[high * NAME_ZOOM:-high * NAME_ZOOM, wide * NAME_ZOOM:-wide * NAME_ZOOM]
    glow = cv2.inRange(cv2.cvtColor(area[:, half * NAME_ZOOM:], cv2.COLOR_RGB2HSV), *PURPLE) > 0
    return bool(strokes[word].mean() >= WORD_STROKES or glow.mean() >= WORD_GLOW
                or (white[word] > 200).mean() >= WORD_LIGHT)


def plate_reading(image, plate, names):
    """
    The species of a plate that surely names an ordinary kibo. A name stands in the middle of its plate, so 「异色」 or
    「星彩」 before it makes the line two glyphs wider, and one glyph off the middle if something hides them: the line
    has to be as wide as the name and in the middle, and no other name, nor one with such a word, may fit the picture
    nearly as well. A 闪光 kibo has no such word: plate_word() has to find nothing above the plate. A 珍迹 one is told
    by its name.

    Args:
        image: Screenshot, RGB
        plate (KiboPlate):
        names (dict[str, int]): {name: species id} of every species

    Returns:
        tuple[int, str, str]: KiboSpecies id, 0 if it is not sure, the text read, and why it is not sure: 'size',
            'edge', 'icon', 'no name', 'colour', 'text', 'special', 'place' or 'word', '' if it is
    """
    from tasks.explore.minigames.camp_labels import name_of
    scale = plate_scale(image, plate)
    if not scale:
        return 0, '', 'size'
    plate = replace(plate, scale=scale)
    found = _name_line(image, plate)
    if isinstance(found, str):
        return 0, '', found
    box, width, off, sure, middle = found
    text, name, fit, behind, before = OcrPlateSpecies(box, plate.scale).ocr_among(image, names)
    if fit < NAME_FIT or before < NAME_SURE:
        return 0, text, 'text'
    if name not in names or names[name] in RARE_SPECIES:
        return 0, name, 'special'
    if behind > NAME_OFF_TEXT + NAME_BEHIND.get(name, 0):
        return 0, text, 'text'
    jp = game_lang() == 'jp'
    if jp and (not sure or name_of(text, names, names) != names[name]):
        # On JP the text read has to say the same, there are too few plates of it to do without
        return 0, name, 'text'
    glyph = NAME_GLYPH_JP if jp else NAME_GLYPH
    left = NAME_OFF if jp else NAME_OFF_LEFT
    if (not (-left <= off <= (NAME_OFF if sure else NAME_OFF_ICON) and abs(width - len(name) * glyph) <= NAME_WIDE)
            and not _is_name_in_place(image, plate, box, text, name, middle, sure)):
        logger.info(f'Plate {name}: {width:.0f} wide, {off:+.1f} off the middle, icon proven: {sure}, something may '
                    f'stand before the name')
        return 0, name, 'place'
    word = plate_word(image, plate)
    if word:
        logger.info(f'Plate {name}: {"SPECIAL is" if word == "special" else "something may be"} written above it')
        return 0, name, word
    return names[name], name, ''


def plate_species(image, plate, names):
    """
    Returns:
        int: KiboSpecies id of plate_reading()
    """
    return plate_reading(image, plate, names)[0]


def plate_ordinary(image, plate):
    """
    plate_reading() for a task without names of its own.

    Returns:
        tuple[str, str]: The text read, and why it does not surely name an ordinary kibo, '' if it does
    """
    return plate_reading(image, plate, _kibo_names(game_lang()))[1:]


def is_kibo_name(name):
    """
    Whether the text below a 「Lv.」 is a name at all: an enemy with an HP bar has none there, and neither has a word of
    the scene that looks like a level. Which kibo it is matters less, a single glyph is misread now and then.
    """
    return len(_clean(name)) >= 2


def plate_kibo(image, plate):
    """
    The name of the kibo a plate without the icon belongs to, for a catch. More is taken for a kibo here than
    plate_reading() is sure of: a word of a special one before the name does not matter, a card is all it gets. NOT for
    anything that attacks.

    On 132 plates by their 「Lv.」 of 700 kept frames (12-20 to 12-24) 78 had a proven icon, 18 got a name, all of them
    kibo, and none of the bars of bosses and enemies did.

    Args:
        image: Screenshot, RGB
        plate (KiboPlate): Of guard_levels()

    Returns:
        str: '' if it names none that can be caught: an enemy, a word of the scene, nothing readable
    """
    line = _name_line(image, plate)
    if isinstance(line, str):
        name = plate_name(image, plate)
        if is_shiny_name(name):
            return name
        species = KiboSpecies.find_ocr(name) if is_kibo_name(name) else None
        return getattr(species, game_lang()) if species is not None and species.catchable else ''
    names = _kibo_names(game_lang())
    text, name, fit, _, before = OcrPlateSpecies(line[0], plate.scale).ocr_among(image, names)
    if before < NAME_SURE_CATCH or fit < (NAME_FIT if before >= NAME_SURE else NAME_FIT_CATCH):
        return ''
    # With a word of a special kibo before it it is none of the names
    return name if name not in names or KiboSpecies.instances[names[name]].catchable else ''


@lru_cache(maxsize=None)
def _kibo_names(lang):
    """
    Args:
        lang (str): game_lang()

    Returns:
        dict[str, int]: {name: species id}, of a name with several the one to be caught
    """
    names = {}
    for species in sorted(KiboSpecies.instances.values(), key=lambda s: (not s.catchable, s.id)):
        name = getattr(species, lang, '')
        if name:
            names.setdefault(name, species.id)
    return names


def catch_plates(image, area=PLATE_AREA, unread=None):
    """
    The plates a catch may go for: those with the icon, and those of a species that was never caught, which has none.
    An enemy has a 「Lv.」 too, so the latter only by their name.

    Args:
        image: Screenshot, RGB
        area (tuple): (x1, y1, x2, y2) to look in
        unread (list[KiboPlate]): Gets those without the icon whose name was not read

    Returns:
        list[KiboPlate]: `level` only for those without the icon, with their `name`
    """
    plates = [plate for plate in kibo_plates_fast(image, area=area) if has_label(image, plate)]
    for plate in guard_levels(image, area=area, known=plates, fine=True):
        if plate_icon(image, plate):
            # In bad light, or larger than a far one
            plates.append(replace(plate, level=False))
            continue
        name = plate_kibo(image, plate)
        if name:
            plates.append(replace(plate, name=name))
        else:
            logger.info(f'No kibo by its name: {plate}')
            if unread is not None:
                unread.append(plate)
    return plates


class ShinyRecord:
    """
    config/<config>.kibo_shiny.json: every special kibo the farm met or an egg held, newest last.
    Rows: {'time', 'status' ('seen' | 'caught' | 'left' | 'hatched'), 'name', 'plane', 'position', 'screenshot'},
    'species' (KiboSpecies id) of a caught one if known, and 'unread' for a name that could not be read
    """

    def __init__(self, file, readonly=False):
        self.file = file
        self.readonly = readonly
        data = file.load() if (not readonly and file.exists()) else {}
        self.rows = list(data.get('rows') or [])

    @classmethod
    def for_config(cls, config):
        return cls(ConfigFile(config, 'kibo_shiny'), readonly=bool(getattr(config, 'is_template_config', False)))

    def add(self, status, name, plane=0, position=None, screenshot='', now=None, species=0, unread=False):
        row = {
            'time': int(time.time() if now is None else now),
            'status': status,
            'name': name,
            'plane': int(plane or 0),
            'position': [round(position[0], 1), round(position[1], 1)] if position else None,
            'screenshot': screenshot,
        }
        if species:
            row['species'] = int(species)
        if unread:
            row['unread'] = True
        self.rows.append(row)
        # Those the player got stay, got() counts them
        passed = [row for row in self.rows if row.get('status') not in ('caught', 'hatched')]
        for old in passed[:-SHINY_RECORD_LIMIT]:
            self.rows.remove(old)
        logger.warning(f'[KiboShiny] {status}: {name} at {plane} {row["position"]}')
        return row

    def name_seen(self, name, since, species=0):
        """
        The sightings since a time whose name could not be read get the one the catch told.

        Args:
            name (str): As in add()
            since (float): Unix time
            species (int): KiboSpecies id, 0 if unknown
        """
        for row in self.rows:
            if row.get('status') == 'seen' and row.get('time', 0) >= int(since) and row.get('unread'):
                row['name'] = name
                del row['unread']
                if species:
                    row['species'] = int(species)

    def got(self):
        """
        Returns:
            Counter: {KiboSpecies id: special ones caught or hatched}, without those whose species is not known
        """
        got = Counter()
        for row in self.rows:
            if row.get('status') not in ('caught', 'hatched'):
                continue
            # 「星彩奇波 星彩尾火羊」 of a caught one, 「异色火花雀」 of a hatched one
            name = row['name'].split(' ', 1)[-1]
            species = None if name.endswith('奇波') else KiboSpecies.find_ocr(split_tag(name)[1])
            if ident := row.get('species') or getattr(species, 'id', 0):
                got[ident] += 1
        return got

    def count(self, status, since=0):
        return sum(1 for r in self.rows if r.get('status') == status and r.get('time', 0) >= since)

    def save(self):
        if not self.readonly:
            self.file.save({'rows': self.rows})


# Screen px of one glyph of a plate name (小浮蝶 spans 24 px on a plate of 12-20); a special name is two glyphs
# longer (异色 / 星彩, JP 異彩の / 星彩の)
PLATE_GLYPH_PX = 8
# Luma of the white name glyphs
PLATE_NAME_WHITE = 200


def _clean(text):
    return re.sub(r'[^぀-ヿ一-鿿]', '', text or '')


def plate_width(width, plate):
    """
    Width on a plate as it would be on one of normal size, for PLATE_GLYPH_PX. The size of a plate found by its 「Lv.」
    is known in steps of 1.15: as wide as it may be, so that a big plate with a tag does not pass for a plain one.
    """
    return int(round(width / plate.scale * 1.07)) if plate.level else width


def plate_name_width(image, plate):
    """
    Width of the white glyphs of the name line of a plate, px of a plate of normal size, 0 if none.
    """
    x, y = plate.icon
    dx1, dy1, dx2, dy2 = (int(round(d * plate.scale)) for d in PLATE_NAME_OFFSET)
    x1, y1, x2, y2 = max(x + dx1, 0), max(y + dy1, 0), min(x + dx2, 1280), min(y + dy2, 720)
    if x2 - x1 < 8 or y2 - y1 < 4:
        return 0
    luma = cv2.cvtColor(np.ascontiguousarray(image[y1:y2, x1:x2]), cv2.COLOR_RGB2GRAY)
    cols = np.where((luma >= PLATE_NAME_WHITE).sum(axis=0) >= 2)[0]
    if not len(cols):
        return 0
    return plate_width(int(cols[-1] - cols[0] + 1), plate)


def name_is_plain(text, width, names):
    """
    Whether a plate surely names a plain (not special) kibo of `names`: the read text is as long as one of the
    names and close to it, and the glyphs on the screen are as wide as that name. A special name is two glyphs
    longer on both counts; anything else (a part read, a wide glow behind the plate) is not sure.

    Args:
        text (str): Name read off the plate
        width (int): plate_name_width()
        names (iterable[str]): Plain names it may be (CN and JP)

    Returns:
        bool:
    """
    if is_shiny_name(text):
        return False
    clean = _clean(text)
    if not clean or width <= 0:
        return False
    for name in names:
        name = _clean(name)
        if not name or len(clean) != len(name):
            continue
        if difflib.SequenceMatcher(None, clean, name).ratio() < 0.6:
            continue
        # Glyphs measured as wide as the name: not wider (a special name), not much narrower (glyphs not found)
        if len(name) * PLATE_GLYPH_PX * 0.6 <= width <= (len(name) + 1) * PLATE_GLYPH_PX:
            return True
    return False
