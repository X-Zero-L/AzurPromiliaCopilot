"""Read the level and name tags of the wild kibo beside a guarded chest against the camp's roster. Read only.

PL10311, 13 saved screenshots: the card icon of a name plate was found on 6, the pair of `Lv.N` and a species
name under it on 12. Nothing here moves, taps, attacks or throws; tasks/explore/minigames/camp_catch.py acts on it.
"""
import re
from dataclasses import dataclass

import numpy as np

from alasio.logger import logger
from module.base.lang import game_lang
from module.ocr.ocr import Ocr
from tasks.kibo.keywords import source
from tasks.kibo.keywords.classes import KiboSource

# The field without the minimap and the buttons, in two blocks of at most 420000 pixels each.
# They overlap by 40 rows so that a tag on the seam is whole in one of them.
MAX_OCR_PIXELS = 420000
FIELD_UPPER = (245, 40, 1100, 290)
# The lower one goes on under the buttons: a turn of 84 degrees between two looks left a third of the ground beside her
# unseen when it ended at 800, JP 12-26 18:22 PL10307: a guard 3 m off, its tag at (1086, 488), was passed for 2 minutes
# No wider than 960 px: the text detector makes a wider picture smaller, and a far tag is 11 px high as it is
FIELD_LOWER = (190, 250, 1150, 600)
# Left of the lower block, under the quest tracker and above the mount and walk buttons. PL20307 12-15 10:22:51: a
# 棕木鹿 beside the character had its 30 px Lv.57 tag at (62, 375)-(160, 430), outside both blocks
FIELD_LEFT = (0, 355, 250, 520)

# A species name starts this far from the left edge of its level and from the level's lower edge.
# 20 pairs on the 13 screenshots: -1..+7 and -5..-1.
# Both scale with the height of the level tag, which grows when a kibo is close: PL20288, Lv.68 35 px high with its
# name 9 px left of it.
NAME_DX = (-8, 10)
NAME_DY = (-8, 4)
NAME_SCALE_X = (-.6, .7)
NAME_SCALE_Y = (-.6, .35)
# Height of a level tag, px, from which the name under it reads reliably: PL20281 啵啵丁 under 11-16 px tags read as
# 暖暖丁 / 咳破丁 / 吸版丁, under a 20 px one right; PL20288 布鲁达 under 14 px right
NEAR_TAG = 17
# The card icon of a plate from the upper left corner of its level tag, in heights of the tag. PL10311: Lv.22 at
# (869, 165), 21 px high, its icon at (930, 176); PL20288: Lv.68 at (732, 198), 35 px high, its icon at (845, 215).
PLATE_DX = (1.5, 4.5)
PLATE_DY = (-.5, 1.5)
# Left of, above, right of and under the icon of a plate, px at scale 1: where its level and its name are. 7 to 4
# heights of a far level tag (17 px), its icon may be on either side of it
PLATE_PART = (120, 40, 120, 70)
# Its size if that could not be measured: a level tag of 35 px is still whole in it
PLATE_PART_UNKNOWN = 2.

EMPTY, UNKNOWN, PENDING, CONFIRMED, DUPLICATE = 'empty', 'unknown', 'pending', 'confirmed', 'duplicate'

_LEVEL = re.compile(r'[Ll][Vv]\.?\s*(\d{1,2})\W{0,2}')
_LEVEL_LIKE = re.compile(r'[Ll][Vv]')
# A letter of a name: hanzi, on JP kanji and kana
_LETTER = {'cn': re.compile(r'[一-鿿]'), 'jp': re.compile(r'[一-鿿ぁ-ゖァ-ヺ]')}


class FieldOcr(Ocr):
    """What stands in the field can be any text. Only the number of boxes goes to the log."""

    def _log(self, result, start_time):
        logger.attr(self.name, f'{len(result)} boxes')


OCR_CAMP_LABELS_UPPER = FieldOcr(FIELD_UPPER, name='OCR_CAMP_LABELS_UPPER')
OCR_CAMP_LABELS_LOWER = FieldOcr(FIELD_LOWER, name='OCR_CAMP_LABELS_LOWER')
OCR_CAMP_LABELS_LEFT = FieldOcr(FIELD_LEFT, name='OCR_CAMP_LABELS_LEFT')


@dataclass(frozen=True)
class Label:
    # None where `Lv` was read without a clean one or two digit number
    level: int | None
    # Text read under the level, '' if none
    name: str
    # Upper left corner of the level
    x: int
    y: int
    # Height of the level tag
    h: int = 16


@dataclass(frozen=True)
class Reading:
    # EMPTY: no level tag. UNKNOWN: a near tag naming something else, or no tag naming a guard.
    # PENDING: guards named, nothing else named, not yet seen twice. CONFIRMED: so on two different screenshots.
    # DUPLICATE: the same picture as the last one, which is no second sighting.
    status: str
    # ((species id, level, x, y, height), ...) of this screenshot, empty unless PENDING or CONFIRMED
    guards: tuple = ()
    # ((x, y, height), ...) of every level tag of this screenshot, the guards' and the unreadable ones
    tags: tuple = ()


def plate_part(icon, scale):
    """
    Args:
        icon (tuple[int, int]): Of a KiboPlate
        scale (float): plate_scale(), 0 if that is not known

    Returns:
        tuple[int, int, int, int]: Area of the screen with the level and the name of the plate
    """
    scale = max(1., scale or PLATE_PART_UNKNOWN)
    left, up, right, down = (int(round(side * scale)) for side in PLATE_PART)
    x, y = int(icon[0]), int(icon[1])
    return max(0, x - left), max(0, y - up), min(1280, x + right), min(720, y + down)


def _boxes(image, area=None):
    """[(text, x1, y1, x2, y2), ...] of the three blocks or of `area`, a tag in the overlap once."""
    found = []
    blocks = (OCR_CAMP_LABELS_UPPER, OCR_CAMP_LABELS_LOWER, OCR_CAMP_LABELS_LEFT)
    if area is not None:
        blocks = FieldOcr(area, name='OCR_PLATE_LABELS'),
    for ocr in blocks:
        for result in ocr.detect_and_ocr(image):
            text = (result.ocr_text or '').strip()
            box = tuple(int(v) for v in result.box)
            if text and all(text != other[0] or abs(box[0] - other[1]) > 6 or abs(box[1] - other[2]) > 6
                            for other in found):
                found.append((text, *box))
    return found


def read_labels(image, area=None):
    """
    Args:
        area (tuple[int, int, int, int]): Only there, such as plate_part(). The whole field takes 1.7 s in three
            blocks, the part around one plate about a seventh of that (12-25)

    Returns:
        list[Label]: Every `Lv` tag in the field with the text right under it. Text without a level above it,
            such as the quest tracker, is not a label.
    """
    if getattr(image, 'shape', None) != (720, 1280, 3):
        return []
    boxes = _boxes(image, area)
    letter = _LETTER[game_lang()]
    labels = []
    for text, x1, y1, _, y2 in boxes:
        if not _LEVEL_LIKE.search(text):
            continue
        match = _LEVEL.fullmatch(text)
        level = int(match[1]) if match and int(match[1]) > 0 else None
        h = max(1, y2 - y1)
        dx = min(NAME_DX[0], NAME_SCALE_X[0] * h), max(NAME_DX[1], NAME_SCALE_X[1] * h)
        dy = min(NAME_DY[0], NAME_SCALE_Y[0] * h), max(NAME_DY[1], NAME_SCALE_Y[1] * h)
        under = [(abs(u1 - x1) + abs(v1 - y2), name) for name, u1, v1, _, _ in boxes
                 if letter.search(name) and not _LEVEL_LIKE.search(name)
                 and dx[0] <= u1 - x1 <= dx[1] and dy[0] <= v1 - y2 <= dy[1]]
        labels.append(Label(level, min(under)[1] if under else '', x1, y1, h))
    return labels


def species_names():
    """{name: species id} of every kibo species of the shipped keywords, as the client writes them."""
    lang = game_lang()
    return {name: kibo.id for kibo in vars(source).values()
            if isinstance(kibo, KiboSource) and (name := getattr(kibo, lang))}


def name_of(text, names, every):
    """
    Args:
        text (str): Name read under a level tag
        names (dict): {name: species id} of the roster
        every (dict): species_names()

    Returns:
        int | None: The roster species of the name: read whole, or with one character misread when the name has
            three or more and no other species is as close. A prefix (异色, 星彩, ...) or a missing character is no name
    """
    if text in names:
        return names[text]
    close = [name for name in every if len(name) == len(text) >= 3
             and sum(a != b for a, b in zip(name, text)) == 1]
    if len(close) == 1 and close[0] in names:
        return names[close[0]]
    return None


def roster_names(roster):
    """{name: species id} of a camp guarded by wild kibo as the client writes them, {} for any other camp."""
    if roster is None or not roster.catchable:
        return {}
    known = {kibo.id: getattr(kibo, game_lang()) for kibo in vars(source).values() if isinstance(kibo, KiboSource)}
    if any(not known.get(species) for species in roster.species):
        return {}
    return {known[species]: species for species in roster.species}


class CampLabels:
    """One instance per visit. Give it successive screenshots of the world HUD taken from a still view."""

    def __init__(self, roster):
        self.names = roster_names(roster)
        self.every = species_names()
        self.previous = None
        self.view = None

    def reset(self):
        self.previous = None
        self.view = None

    def observe(self, image):
        """
        Returns:
            Reading: CONFIRMED when this and the previous different screenshot both show only roster species,
                each by its whole name with a level. The guards wander (PL10168: three sightings 2 s apart, never
                twice at the same place), so where they stand is not compared
        """
        if getattr(image, 'shape', None) != (720, 1280, 3):
            self.reset()
            return Reading(UNKNOWN)
        view = image[40:600:4, 150:1100:4].astype(np.int16)
        if self.view is not None and np.count_nonzero(np.abs(view - self.view).max(axis=2) > 12) < 8:
            return Reading(DUPLICATE)
        self.view = view
        labels = read_labels(image)
        if not labels:
            self.previous = None
            return Reading(EMPTY)
        # A prefix, a suffix, a misread character, a name of another species, a level alone: not known.
        tags = tuple((label.x, label.y, label.h) for label in labels)
        guards = []
        for label in labels:
            kibo = name_of(label.name, self.names, self.every)
            if kibo is not None and label.level is not None:
                guards.append((kibo, label.level, label.x, label.y, label.h))
            elif label.name and label.h >= NEAR_TAG:
                # A readable name of something else beside the guards: a prefix (异色, 星彩), another species, or a
                # misread that a closer view may fix
                self.previous = None
                return Reading(UNKNOWN, tags=tags)
            # A tag without a name, or a name too small to read (PL20281: 啵啵丁 under a 14 px Lv.51 read as
            # 暖暖丁 / 咳破丁 / 酸该丁, under a 20 px one as 啵啵丁), neither confirms nor blocks
        if not guards:
            self.previous = None
            return Reading(UNKNOWN, tags=tags)
        guards = tuple(sorted(guards))
        previous, self.previous = self.previous, guards
        return Reading(PENDING if previous is None else CONFIRMED, guards, tags)


def unlabelled_plates(plates, reading):
    """
    Args:
        plates (list[KiboPlate]): Card icons of name plates on the same screenshot
        reading (Reading): Its tags

    Returns:
        list[KiboPlate]: Icons with no level tag left of them: a plate whose tag was not read is no known guard
    """
    tags = reading.tags or tuple(guard[2:] for guard in reading.guards)
    return [plate for plate in plates
            if not any(PLATE_DX[0] * h <= plate.icon[0] - x <= PLATE_DX[1] * h
                       and PLATE_DY[0] * h <= plate.icon[1] - y <= PLATE_DY[1] * h for x, y, h in tags)]
