"""
The plate of a special kibo close by: the word SPECIAL in white letters on a glow from teal to purple, above its level
and name while it is calm and above its HP bar while it fights. It takes the place of the marker (tasks/kibo/marker.py)
within about 12 m, also in a fight, where no marker shows. Leaves and rocks in front of it hide parts of it, the marker
is back then (live 12-22, 岩甲蜥). It comes a moment after its plate, .5 and .7 s on two looks at a 星彩松野鹿 (12-23).
If it is above one certain plate, also where the search below does not look: shiny.plate_word().

The same letters in the CN and JP client, they are no text of the language. The glow says where to look, the letters
are read there: 7 px high at 10 m, a template of them is not told apart from grass.
"""
import math
import re
import threading
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher

import cv2
import numpy as np
from alasio.logger import logger

from module.base.once import once_a_picture
from module.ocr.ocr import Ocr

WORD = 'SPECIAL'
# Hue ranges (0-180) of the left and the right end of the glow, saturation and value at least
TEAL = ((72, 71, 101), (100, 255, 255))
PURPLE = ((122, 51, 101), (155, 255, 255))
# Sizes looked at as a share of the plate in arm's reach (word 89 px wide), the ends of the glow and the way from the
# middle to each of them at that size, px
GLOW_SCALES = (0.4, 0.6, 0.85, 1.1)
GLOW_END = (34, 24)
GLOW_REACH = 33
# Share of both ends that has to be coloured: 0.21-0.83 on the plates seen
GLOW_SHARE = 0.18
GLOW_CANDIDATES = 4
# Where a plate can be, without the HUD. Of 83 pictures of a fight that show the word (12-23) it was read on 66: it was
# not looked for near the top and the left edge (10), and the glow beside the skill buttons took the places (4). With
# both it is read on 80, the last three are under a flash or another icon
PLATE_AREA = (170, 30, 1110, 600)
# px read around the glow, and how much larger
READ_REACH = (75, 32)
READ_SCALE = 3
# From the word down to the middle of the kibo, in widths of the word
BODY_BELOW = 1.75
# Metres to the kibo times the width of the word: 36 px at 10 m
WIDTH_METRES = 360.
# Its name is in the middle below the word: px off to a side and down to it, in widths of the word (0.5 down on the
# plates seen). The plate of another kibo may stand in front of it (12-24, 摩空球 before a 辣鸡)
NAME_ASIDE = 0.35
NAME_DOWN = (0.35, 0.8)
# Room around the line of the name: to the sides in heights of it, above and below in px
LINE_ROOM = (0.5, 1)
LEVEL_TEXT = re.compile(r'L[vy]\.?\s?(\d\d?)(?!\d)', re.I)
# px around the word to read it alone, and around the last place to find its glow again
WORD_REACH = (60, 16)
TRACK_REACH = (170, 110)
# Skill buttons glow in the same colours, also left of them
HUD_AREAS = ((880, 340, 1280, 720), (750, 500, 880, 720))
# Star-link mode has nothing at the top and the right edge, and no button there glows so. A kibo at arm's length has its
# plate there (12-25: the word at 148 and 1147 px across, neither was looked at). More places are read: the card in her
# hand takes two of them. Of 296 pictures of 12-25 the word was found on 63 so, on 49 with those of the world HUD
STAR_AREA = (110, 10, 1270, 600)
STAR_CANDIDATES = 6
# Around the HP bar of an enemy: the word is above its level, px left and right of the bar's middle, above its top
BAR_SIDES = 95
BAR_ABOVE = 62


class OcrSpecialPlate(Ocr):
    def pre_process(self, image):
        # Letters of 7 px at 10 m
        return cv2.resize(image, None, fx=READ_SCALE, fy=READ_SCALE, interpolation=cv2.INTER_CUBIC)


@dataclass
class SpecialPlate:
    # Middle and width of the word, screen px
    point: tuple
    width: int
    text: str = WORD
    # As SpecialMarker.side: it is on screen
    side: str = ''
    # What was read below the word, '' if nothing
    name: str = ''
    # Read between them, 0 if not
    level: int = 0
    # Picture of the line that name was read from, None without a name
    line: np.ndarray | None = field(default=None, repr=False, compare=False)
    # How far that name is to the right of the middle, in widths of the word
    aside: float = 0.

    @property
    def body(self):
        """
        Returns:
            tuple[int, int]: Screen point of the kibo itself
        """
        return self.point[0], int(self.point[1] + self.width * BODY_BELOW)

    @property
    def distance(self):
        """
        Returns:
            int: Metres to it, estimated
        """
        return max(int(round(WIDTH_METRES / self.width)), 1)

    def __str__(self):
        return f'SpecialPlate({self.point}, {self.width}px, {self.text!r})'


def is_special_word(text):
    """
    Args:
        text (str): As read, letters behind a leaf are missing

    Returns:
        bool:
    """
    text = ''.join(c for c in str(text).upper().replace('$', 'S') if c.isalpha() and c.isascii())
    if not 4 <= len(text) <= 9:
        return False
    same = sum(block.size for block in SequenceMatcher(None, text, WORD, autojunk=False).get_matching_blocks())
    return same >= 4 and 2 * same / (len(text) + len(WORD)) >= 0.6


def glow_candidates(image, area=PLATE_AREA, share=GLOW_SHARE, star=False):
    """
    Args:
        image: Screenshot, RGB
        area (tuple): Where to look
        share (float): Of both ends that has to be coloured
        star (bool): If it shows star-link mode, not the world HUD

    Returns:
        list[tuple[int, int]]: Points with teal to the left and purple to the right, best first
    """
    x1, y1, x2, y2 = area
    hsv = cv2.cvtColor(image[y1:y2, x1:x2], cv2.COLOR_RGB2HSV)
    teal = cv2.inRange(hsv, *TEAL).astype(np.float32) / 255
    purple = cv2.inRange(hsv, *PURPLE).astype(np.float32) / 255
    best = np.zeros(teal.shape, np.float32)
    for scale in GLOW_SCALES:
        reach = int(GLOW_REACH * scale)
        if teal.shape[1] <= reach * 2:
            continue
        size = (int(GLOW_END[0] * scale) | 1, int(GLOW_END[1] * scale) | 1)
        left, right = cv2.boxFilter(teal, -1, size), cv2.boxFilter(purple, -1, size)
        part = best[:, reach:-reach]
        np.maximum(part, np.minimum(left[:, :-2 * reach], right[:, 2 * reach:]), out=part)
    for hx1, hy1, hx2, hy2 in () if star else HUD_AREAS:
        best[max(hy1 - y1, 0):max(hy2 - y1, 0), max(hx1 - x1, 0):max(hx2 - x1, 0)] = 0
    points = []
    while len(points) < (STAR_CANDIDATES if star else GLOW_CANDIDATES):
        _, value, _, (x, y) = cv2.minMaxLoc(best)
        if value < share:
            break
        points.append((x + x1, y + y1))
        best[max(y - 25, 0):y + 25, max(x - 50, 0):x + 50] = 0
    return points


def read_special(image, point, reach=READ_REACH):
    """
    Read the word around a point.

    Returns:
        SpecialPlate | None:
    """
    height, width = image.shape[:2]
    x1, y1 = max(int(point[0] - reach[0]), 0), max(int(point[1] - reach[1]), 0)
    x2, y2 = min(int(point[0] + reach[0]), width), min(int(point[1] + reach[1]), height)
    if x2 - x1 < 30 or y2 - y1 < 12:
        return None
    rows = []
    for row in OcrSpecialPlate((x1, y1, x2, y2), name='OCR_SPECIAL_PLATE').detect_and_ocr(image):
        # The box is in px of the larger picture, from the corner of the area
        left, top, right, bottom = row.box
        middle = x1 + ((left + right) // 2 - x1) // READ_SCALE, y1 + ((top + bottom) // 2 - y1) // READ_SCALE
        rows.append((middle, max(int((right - left) / READ_SCALE), 30), row.ocr_text, (bottom - top) / READ_SCALE))
    for middle, width, text, _ in rows:
        if is_special_word(text):
            row = name_row(middle, width, rows)
            return SpecialPlate(
                middle, width, text, level=level_below(middle, width, rows), name=row[2].strip() if row else '',
                line=name_line(image, middle, row), aside=(row[0][0] - middle[0]) / width if row else 0.)
    return None


def name_row(point, width, rows):
    """
    Args:
        point (tuple[int, int]): Middle of the word
        width (int): Of the word
        rows (list[tuple]): (middle, width, text, height) of what was read around it

    Returns:
        tuple | None: The row with the name on the same plate
    """
    return min((row for row in rows if abs(row[0][0] - point[0]) <= NAME_ASIDE * width
                and NAME_DOWN[0] * width <= row[0][1] - point[1] <= NAME_DOWN[1] * width
                and not row[2].isascii()), key=lambda row: row[0][1], default=None)


def name_line(image, point, row):
    """
    Args:
        image: Screenshot, RGB
        point (tuple[int, int]): Middle of the word
        row (tuple | None): Of name_row()

    Returns:
        np.ndarray | None: The line of the name, as far to both sides of the word: what stands before a name may have
            been missed
    """
    if row is None:
        return None
    (x, y), wide, _, high = row
    half = abs(x - point[0]) + wide / 2 + high * LINE_ROOM[0]
    x1, x2 = max(int(point[0] - half), 0), int(point[0] + half) + 1
    y1, y2 = max(int(y - high / 2 - LINE_ROOM[1]), 0), int(y + high / 2 + LINE_ROOM[1]) + 1
    return image[y1:y2, x1:x2].copy()


def level_below(point, width, rows):
    """
    Args: as name_row()

    Returns:
        int: Level on the same plate, 0 if it was not read. The icon behind it may be read as a third digit
    """
    for (x, y), _, text, _ in rows:
        level = LEVEL_TEXT.search(text)
        if level and abs(x - point[0]) <= NAME_ASIDE * width and 0 < y - point[1] < NAME_DOWN[1] * width:
            return int(level.group(1))
    return 0


def special_plate_read(image, plate):
    """
    Returns:
        SpecialPlate: The plate with this word, read once more if it has no name yet. Close by it is larger than what is
            read around a glow
    """
    if plate.name:
        return plate
    (x, y), width = plate.point, plate.width
    near = read_special(image, (x, int(y + width * 0.35)), reach=(max(width * 1.1, READ_REACH[0]), width * 0.6))
    return near if near is not None and near.name else plate


def track_special(image, plate):
    """
    The glow of a word that was read a moment ago in star-link mode, ~3 ms where a reading takes half a second. It is no
    proof, before a card flies the word is read again.

    Args:
        image: Screenshot, RGB
        plate (SpecialPlate): Where it is expected now

    Returns:
        SpecialPlate | None:
    """
    (x, y), (dx, dy) = plate.point, TRACK_REACH
    area = (max(x - dx, STAR_AREA[0]), max(y - dy, STAR_AREA[1]),
            min(x + dx, STAR_AREA[2]), min(y + dy, STAR_AREA[3]))
    if area[2] - area[0] < 120 or area[3] - area[1] < 60:
        return None
    points = glow_candidates(image, area, star=True)
    return replace(plate, point=min(points, key=lambda p: math.dist(p, plate.point))) if points else None


@once_a_picture
def special_plates(image, star=False):
    """
    Args:
        image: Screenshot, RGB
        star (bool): If it shows star-link mode, not the world HUD

    Returns:
        list[SpecialPlate]:
    """
    plates = []
    for point in glow_candidates(image, STAR_AREA if star else PLATE_AREA, star=star):
        plate = read_special(image, point)
        # Two glows can belong to one word
        if plate is not None and all(math.dist(plate.point, other.point) > plate.width for other in plates):
            plates.append(plate)
    return plates


class PlateSearch:
    """
    special_plates() in a thread of its own, one at a time: reading the places of a picture takes up to seconds on a
    small host, and nobody dodges meanwhile. OpenCV and the OCR run without the GIL.

        search = PlateSearch()
        search.start(image, shown)
        ...
        plates, shown, image = search.take()
    """

    def __init__(self):
        self.thread = None
        self.result = None

    def start(self, image, shown):
        """
        Args:
            image: Screenshot, RGB
            shown (float): time.time() of it

        Returns:
            bool: False while the last search runs
        """
        if self.thread is not None:
            return False
        self.thread = threading.Thread(target=self._run, args=(image.copy(), shown), name='PlateSearch', daemon=True)
        self.thread.start()
        return True

    def _run(self, image, shown):
        plates = []
        try:
            plates = special_plates(image)
        except Exception as e:
            logger.warning(f'The search for the word SPECIAL failed: {e!r}')
        self.result = plates, shown, image

    def take(self):
        """
        Returns:
            tuple[list[SpecialPlate], float, np.ndarray | None]: What was found, when that picture was taken, and the
                picture, once for each search. ([], 0., None) if there is nothing new
        """
        if self.thread is None or self.thread.is_alive():
            return [], 0., None
        result, self.thread, self.result = self.result, None, None
        return result or ([], 0., None)


def special_fight_plates(image, bars=None):
    """
    The word above the HP bars only, for the looks of a fight: the glow costs ~1 ms a bar, the letters are read where
    it shows.

    Args:
        image: Screenshot, RGB
        bars (list[EnemyBar] | None): enemy_bars()

    Returns:
        list[SpecialPlate]:
    """
    if bars is None:
        from tasks.combat.enemy import enemy_bars
        bars = enemy_bars(image)
    plates = []
    for bar in bars:
        x, y = int(bar.center[0]), int(bar.y)
        area = (max(x - BAR_SIDES, 0), max(y - BAR_ABOVE, 0), min(x + BAR_SIDES, image.shape[1]), y)
        if area[3] - area[1] < 20:
            continue
        points = glow_candidates(image, area)[:1]
        plates += [plate for plate in (read_special(image, point) for point in points) if plate is not None]
    return plates
