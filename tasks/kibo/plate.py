"""
Name plates of wild kibo.

A wild kibo carries a plate above it, on the world HUD and in star-link mode: 「Lv.N」 in a dark box with the name
below. The round icon right of the box (a white card glyph in a cyan ring) is the count of the star-link catches of the
species: the ring is lit by a fifth per catch. A species that was never caught has no icon (live 12-23: 木兜兜 and
林蓬蓬, 0 / 5, seen from 5 m in 13 pictures, and on 44 kept pictures no icon without a lit ring).

    plates = kibo_plates(self.device.image)         # those with the icon
    plates = kibo_level_plates(self.device.image)   # every plate, by its Lv.
    plates = guard_plates(self.device.image)        # both, before anything is attacked
    plates[0].body  # where to put the crosshair

The body of the kibo is below the icon, a little to the left (PLATE_BODY, measured on 嘟噜 and 萤萤 at 5-20 m, day and
night). A plate near the camera is larger, up to twice.
"""
import math
import re
from dataclasses import dataclass

import cv2
import numpy as np

from alasio.base.image.color import rgb2luma

from assets.kibo.plate.asset import KIBO_PLATE_ICON, KIBO_PLATE_LEVEL
from module.base.button import get_button
from module.ocr.ocr import Ocr
from tasks.combat.enemy import enemy_bars


# The body of a kibo from the centre of the icon of its plate, screen px: measured on 10 labelled frames of
# 嘟噜, 目绒兔 and 萤萤 at 5-20 m, day and night (r4 / r5 sessions): dx -7 to -18, mean -13; dy 30 to 47, mean 38.
# The plate keeps this offset at any distance, the hit cylinder is 0.5 m: ~62 px at 5 m, ~31 at 10 m, ~16 at 20 m
PLATE_BODY = (-13, 38)
# Plates are looked for in this area: the card column, the buttons and the top bar never carry one
PLATE_AREA = (100, 40, 1180, 640)
# The star of lock-on on the body: px of a plate of normal size to a side of PLATE_BODY and below the icon
PLATE_STAR = (45, 50, 180)
# The dot of the crosshair in the plain ring looks like the icon (0.66-0.69), a plate is never right on it
CROSSHAIR_DOT = (640, 360)


@dataclass
class KiboPlate:
    # Centre of the icon of the plate
    icon: tuple
    similarity: float
    # Size of the plate against that of a far one
    scale: float = 1.
    # Found by its 「Lv.」: whether it has the icon is not known, `icon` is where that would be
    level: bool = False
    # Read once by plate_name(), None if not yet
    name: str | None = None

    @property
    def body(self):
        return (self.icon[0] + int(round(PLATE_BODY[0] * self.scale)),
                self.icon[1] + int(round(PLATE_BODY[1] * self.scale)))

    def distance(self, point):
        return math.hypot(self.body[0] - point[0], self.body[1] - point[1])

    def __str__(self):
        return f'KiboPlate({self.icon[0]}, {self.icon[1]}, {self.similarity:.2f})'

    __repr__ = __str__


def kibo_plates(image, area=PLATE_AREA, similarity=None):
    """
    Args:
        image: Screenshot, RGB
        area (tuple): (x1, y1, x2, y2) to look in
        similarity (float): None for the similarity of KIBO_PLATE_ICON

    Returns:
        list[KiboPlate]: Best first
    """
    templates = get_button(KIBO_PLATE_ICON).templates
    similarity = templates[0].similarity if similarity is None else similarity
    th, tw = templates[0].image_luma.shape[:2]
    x1, y1, x2, y2 = area
    luma = rgb2luma(image[y1:y2, x1:x2])
    # The icon over a dark scene, the sky, bright grass: the best of the frames
    res = np.max([cv2.matchTemplate(luma, t.image_luma, cv2.TM_CCOEFF_NORMED) for t in templates], axis=0)
    res[~np.isfinite(res)] = -1
    plates = []
    while True:
        _, sim, _, (x, y) = cv2.minMaxLoc(res)
        if sim < similarity:
            break
        res[max(y - 12, 0):y + 13, max(x - 12, 0):x + 13] = -1
        icon = (x + x1 + tw // 2, y + y1 + th // 2)
        if abs(icon[0] - CROSSHAIR_DOT[0]) <= 4 and abs(icon[1] - CROSSHAIR_DOT[1]) <= 4:
            continue
        plates.append(KiboPlate(icon=icon, similarity=round(float(sim), 3)))
    return plates


def _half_templates():
    templates = get_button(KIBO_PLATE_ICON).templates
    return [cv2.resize(t.image_luma, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA) for t in templates]


_HALF = []


def kibo_plates_fast(image, area=PLATE_AREA, similarity=None, pre=0.6):
    """
    kibo_plates() for every frame of a walk: the icon is looked for at half size first (a sixteenth of the work),
    each candidate is confirmed at full size in a small window around it. kibo_plates() takes ~0.3 s on the host
    (four 16 px templates over the whole scene), too slow for the 0.3 s screenshots of the navigator.

    Args:
        image: Screenshot, RGB
        area (tuple): (x1, y1, x2, y2) to look in
        similarity (float): None for the similarity of KIBO_PLATE_ICON
        pre (float): Similarity a half-size candidate needs

    Returns:
        list[KiboPlate]: Best first
    """
    templates = get_button(KIBO_PLATE_ICON).templates
    if not _HALF:
        _HALF.extend(_half_templates())
    similarity = templates[0].similarity if similarity is None else similarity
    th, tw = templates[0].image_luma.shape[:2]
    x1, y1, x2, y2 = area
    luma = rgb2luma(image[y1:y2, x1:x2])
    small = cv2.resize(luma, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    res = np.max([cv2.matchTemplate(small, t, cv2.TM_CCOEFF_NORMED) for t in _HALF], axis=0)
    res[~np.isfinite(res)] = -1
    plates = []
    for _ in range(40):
        _, sim, _, (x, y) = cv2.minMaxLoc(res)
        if sim < pre:
            break
        res[max(y - 6, 0):y + 7, max(x - 6, 0):x + 7] = -1
        wx, wy = max(x * 2 - 8, 0), max(y * 2 - 8, 0)
        window = luma[wy:y * 2 + th + 8, wx:x * 2 + tw + 8]
        if window.shape[0] < th or window.shape[1] < tw:
            continue
        full = np.max([cv2.matchTemplate(window, t.image_luma, cv2.TM_CCOEFF_NORMED) for t in templates], axis=0)
        full[~np.isfinite(full)] = -1
        _, sim, _, (px, py) = cv2.minMaxLoc(full)
        if sim < similarity:
            continue
        icon = (wx + px + x1 + tw // 2, wy + py + y1 + th // 2)
        if abs(icon[0] - CROSSHAIR_DOT[0]) <= 4 and abs(icon[1] - CROSSHAIR_DOT[1]) <= 4:
            continue
        if any(abs(icon[0] - p.icon[0]) <= 12 and abs(icon[1] - p.icon[1]) <= 12 for p in plates):
            continue
        plates.append(KiboPlate(icon=icon, similarity=round(float(sim), 3)))
    plates.sort(key=lambda p: -p.similarity)
    return plates


# Sizes of the 「Lv.」 against the template, that of a kibo right before the camera
LEVEL_SCALES = (.4, .46, .53, .61, .7, .81, .93, 1.07, 1.23, 1.41)
# Size of the template's plate against that of a far one, whose icon KIBO_PLATE_ICON is
LEVEL_FAR = .41
# The scene is made smaller instead of the template larger: the template is matched at this size
LEVEL_SEARCH = .52
# The first look is smaller, and takes less for a 「Lv.」; from one size to the next in LEVEL_SCALES
LEVEL_COARSE = .42
LEVEL_PRE = .56
LEVEL_STEP = 1.15
# From this size on the sizes around the best one are tried too: a step moves the icon of a big plate by its ring (as of
# 12-24: 「Lv.」 .84 and no icon, .98 between two)
LEVEL_BIG = .93
# From the middle of the 「Lv.」 to that of the icon, on a far plate
LEVEL_ICON = (24, -2)
# How far the icon may be from there, plate_icon()
ICON_NEAR = 3
# Similarity of an icon that is somewhat off the size of its plate, how much brighter its ring has to be than what is
# inside and outside, and on what share of its way: .75-.97 on most plates with the icon, up to .69 on those without
ICON_OFF_SIZE = .55
RING_EDGE = 12
RING_SHARE = .75
# The tracker of the quests names levels too (「Lv.77呼姆猴」)
TRACKER_AREA = (40, 150, 300, 300)
# The HP bar of an enemy from the middle of its 「Lv.」, on a far one
BAR_X = ((-18, 45), (-32, 31))
BAR_Y = (7, 19)
# It begins under the emblems of the elements, up to two of them
BAR_LEFT = -50
BAR_EDGE = 24
# All ten bars of old frames had 1.0 of the width, the most of 49 plates of kibo .87
BAR_SHARE = .95
# Its fill, on a far one: where it begins by the number of emblems before the level, px to a side of that, where its
# middle is and how thick it is. 312 bars of fights (12-14 to 12-25) are at most so far off, but for effects over them
FILL_LEFT = (-20, -33.5, -48)
FILL_ASIDE = 4.5
FILL_Y = (9.3, 12.7)
FILL_HEIGHT = (1, 5.5)
# So much of it is a bar by itself, less of it needs a line under so much of the text
FILL_LONG = 20
FILL_SHORT = 3
FILL_SHARE = .75
# The HP bar of her own, over a kibo that stands low on the screen: a line as straight as theirs (live 12-25, 星彩浮云)
OWN_BAR = (501, 650, 778, 658)


def kibo_level_plates(image, area=PLATE_AREA, similarity=None):
    """
    The plates of every wild kibo, also of a species that was never caught: by the 「Lv.」 at any size. A small picture
    first, on every second size, then the places that look like it at LEVEL_SEARCH: 90 ms against 430 for every size at
    once, the same 35 plates of 35 on old frames.

    An enemy with an HP bar has a 「Lv.」 too, see has_bar(), and a word of the scene may look like one: read the name
    before a kibo is walked to.

    Args:
        image: Screenshot, RGB
        area (tuple): (x1, y1, x2, y2) to look in
        similarity (float): None for the similarity of KIBO_PLATE_LEVEL

    Returns:
        list[KiboPlate]: Best first
    """
    button = get_button(KIBO_PLATE_LEVEL).templates[0]
    similarity = button.similarity if similarity is None else similarity
    small, exact = (cv2.resize(button.image_luma, None, fx=size, fy=size, interpolation=cv2.INTER_AREA)
                    for size in (LEVEL_COARSE, LEVEL_SEARCH))
    th, tw = small.shape[:2]
    eh, ew = exact.shape[:2]
    x1, y1, x2, y2 = area
    luma = rgb2luma(np.ascontiguousarray(image[y1:y2, x1:x2]))
    found = []
    for scale in LEVEL_SCALES[::2]:
        zoom = LEVEL_COARSE / scale
        scene = _zoomed(luma, zoom)
        if scene.shape[0] < th or scene.shape[1] < tw:
            continue
        res = cv2.matchTemplate(scene, small, cv2.TM_CCOEFF_NORMED)
        res[~np.isfinite(res)] = -1
        for _ in range(12):
            _, sim, _, (x, y) = cv2.minMaxLoc(res)
            if sim < LEVEL_PRE:
                break
            res[max(y - th, 0):y + th + 1, max(x - tw, 0):x + tw + 1] = -1
            cx, cy = (x + tw / 2) / zoom, (y + th / 2) / zoom
            best = None
            sizes = [scale / LEVEL_STEP, scale, scale * LEVEL_STEP]
            margin = 14 if scale >= LEVEL_BIG else 6
            # Grows while it is walked through
            for near in sizes:
                size = LEVEL_SEARCH / near
                left, top = (max(int(at - length / size / 2 - margin), 0) for at, length in ((cx, ew), (cy, eh)))
                part = _zoomed(luma[top:int(cy + eh / size / 2 + margin), left:int(cx + ew / size / 2 + margin)], size)
                if part.shape[0] < eh or part.shape[1] < ew:
                    continue
                close = cv2.matchTemplate(part, exact, cv2.TM_CCOEFF_NORMED)
                close[~np.isfinite(close)] = -1
                _, sim, _, (px, py) = cv2.minMaxLoc(close)
                if best is None or sim > best[0]:
                    best = sim, near, left + (px + ew / 2) / size, top + (py + eh / 2) / size
                if near is sizes[-1] and scale >= LEVEL_BIG and len(sizes) < 8:
                    around = best[1] / LEVEL_STEP ** .5, best[1] * LEVEL_STEP ** .5
                    sizes += [other for other in around if all(abs(other / size - 1) > .02 for size in sizes)]
            if best is None or best[0] < similarity:
                continue
            sim, near, cx, cy = best
            size = near / LEVEL_FAR
            icon = (int(round(cx + x1 + LEVEL_ICON[0] * size)), int(round(cy + y1 + LEVEL_ICON[1] * size)))
            found.append(KiboPlate(icon=icon, similarity=round(float(sim), 3), scale=round(size, 2), level=True))
    plates = []
    for plate in sorted(found, key=lambda p: -p.similarity):
        x, y = plate.icon
        if TRACKER_AREA[0] <= x <= TRACKER_AREA[2] and TRACKER_AREA[1] <= y <= TRACKER_AREA[3]:
            continue
        if all(not _same_plate(plate, p) for p in plates):
            plates.append(plate)
    return plates


def plate_icon(image, plate, similarity=None):
    """
    If a plate surely has the icon. The size of a plate found by its 「Lv.」 is known in steps, and its icon, somewhat
    off that size, looks less like the template than a far one does: then its ring has to be there too. A white dot is
    as much like the template (up to .66), but has no ring.

    Args:
        image: Screenshot, RGB
        plate (KiboPlate):
        similarity (float): None for a proof, else how much of the icon is enough

    Returns:
        bool:
    """
    if not plate.level:
        return True
    templates = get_button(KIBO_PLATE_ICON).templates
    size = templates[0].image_luma.shape[0] + 2 * ICON_NEAR
    x, y = plate.icon
    best = -1.
    for step in (1 / LEVEL_STEP, 1., LEVEL_STEP):
        half = size / 2 * plate.scale * step
        x1, y1, x2, y2 = (int(round(value)) for value in (x - half, y - half, x + half, y + half))
        if x1 < 0 or y1 < 0 or x2 > image.shape[1] or y2 > image.shape[0]:
            continue
        luma = cv2.resize(rgb2luma(np.ascontiguousarray(image[y1:y2, x1:x2])), (size, size),
                          interpolation=cv2.INTER_AREA if x2 - x1 > size else cv2.INTER_LINEAR)
        best = max(best, *(cv2.matchTemplate(luma, template.image_luma, cv2.TM_CCOEFF_NORMED).max()
                           for template in templates))
    if similarity is not None:
        return bool(best >= similarity)
    return bool(best >= templates[0].similarity or best >= ICON_OFF_SIZE and _icon_ring(image, plate))


def plate_scale(image, plate):
    """
    Returns:
        float: Size of a plate found by its icon, which is looked for in the size of a far one only: that of its
            「Lv.」, 0 if that is not found
    """
    if plate.level:
        return plate.scale
    x, y = plate.icon
    area = (max(x - 90, 0), max(y - 24, 0), min(x + 10, image.shape[1]), min(y + 24, image.shape[0]))
    sizes = [level.scale for level in kibo_level_plates(image, area=area)
             if math.dist(level.icon, plate.icon) <= 6 * level.scale]
    return sizes[0] if sizes else 0.


# The number of the 「Lv.N」 from the icon of a plate of normal size: px to its left and right end, half its height
LEVEL_TEXT = (50, 9, 9)


def plate_level(image, plate):
    """
    Args:
        image: Screenshot, RGB
        plate (KiboPlate): On it

    Returns:
        int: The level on it, 0 if not readable. A digit may be lost or wrong (4 of 76 plates of 12-20/21), compare it
            with what can be there
    """
    x, y = plate.icon
    left, near, half = (int(round(d * plate.scale)) for d in LEVEL_TEXT)
    text = Ocr((max(x - left, 0), max(y - half, 0), max(x - near, 1), y + half),
               name='OCR_PLATE_LEVEL').ocr_single_line(image)
    found = re.findall(r'\d{1,3}', text)
    return int(found[-1]) if found else 0


def plate_over(image, plate, point):
    """
    If a plate is that of the kibo with the star of lock-on on it (lockon.lock_star), PLATE_STAR

    Args:
        image: Screenshot, RGB
        plate (KiboPlate):
        point (tuple[int, int]): On the screen

    Returns:
        float: px of a plate of normal size it is off to a side, inf if it is not
    """
    scale = plate_scale(image, plate) or plate.scale
    side = abs((point[0] - plate.icon[0]) / scale - PLATE_BODY[0])
    below = (point[1] - plate.icon[1]) / scale
    return side if side <= PLATE_STAR[0] and PLATE_STAR[1] <= below <= PLATE_STAR[2] else math.inf


def _icon_ring(image, plate):
    """
    Returns:
        bool: If there is a thin ring, brighter than what is inside and outside of it, where that of the icon is
    """
    x, y = plate.icon
    half = int(round(18 * plate.scale))
    if x < half or y < half or x + half >= image.shape[1] or y + half >= image.shape[0]:
        return False
    # The ring is cyan, blue tells it best
    blue = np.ascontiguousarray(image[y - half:y + half + 1, x - half:x + half + 1, 2])
    lit = 0.
    for dx in (-1.5, 0, 1.5):
        for dy in (-1.5, 0, 1.5):
            # A row per angle, a column per px of a plate of normal size
            around = cv2.warpPolar(blue, (15, 32), (half + dx * plate.scale, half + dy * plate.scale), 15 * plate.scale,
                                   cv2.INTER_LINEAR | cv2.WARP_POLAR_LINEAR).astype(int)
            ring = around[:, 6:10].max(axis=1) - RING_EDGE
            lit = max(lit, ((ring > around[:, 4:7].min(axis=1)) & (ring > around[:, 10:13].min(axis=1))).mean())
    return lit >= RING_SHARE


def _zoomed(luma, zoom):
    return cv2.resize(luma, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_AREA if zoom < 1 else cv2.INTER_LINEAR)


def _same_plate(plate, other):
    scale = max(plate.scale, other.scale)
    return (abs(plate.icon[0] - other.icon[0]) <= 24 * scale
            and abs(plate.icon[1] - other.icon[1]) <= 14 * scale)


def has_bar(image, plate, bars=()):
    """
    If the 「Lv.N」 of a plate stands over an HP bar: something that fights, no calm kibo. A straight line right under
    it, wider than the text, whatever its colour (red, green, nearly empty), or the fill where that of a bar begins.
    A kibo has its name there.

    Args:
        image: Screenshot, RGB
        plate (KiboPlate): Of kibo_level_plates()
        bars (list[EnemyBar]): enemy_bars() of the screenshot: a hit may cover all but a piece of a bar
    """
    scale = plate.scale
    x = plate.icon[0] - LEVEL_ICON[0] * scale
    y = plate.icon[1] - LEVEL_ICON[1] * scale
    if any(BAR_Y[0] * scale <= bar.y - y <= BAR_Y[1] * scale
           and x + BAR_LEFT * scale <= bar.x <= x + 20 * scale and bar.x + bar.w >= x for bar in bars):
        return True
    if (x + BAR_X[1][0] * scale < OWN_BAR[2] and x + BAR_X[0][1] * scale > OWN_BAR[0]
            and y + BAR_Y[0] * scale - 2 < OWN_BAR[3] and y + BAR_Y[1] * scale + 5 > OWN_BAR[1]):
        return False
    line = max(_line_share(image, (int(x + left * scale), int(x + right * scale)), y, scale) for left, right in BAR_X)
    if line >= BAR_SHARE:
        return True
    fill = _fill_length(image, x, y, scale)
    return bool(fill >= FILL_LONG or fill >= FILL_SHORT and line >= FILL_SHARE)


def _fill_length(image, x, y, scale):
    """
    The fill of the HP bar of a level, red for an enemy and green for her own kibo. An effect over the bar breaks its
    line: on 12-25 she stood still beside the guards of 20398 because of that, 13 of 149 pictures showed 「a kibo」.

    Args:
        image: Screenshot, RGB
        x, y (float): Middle of the 「Lv.」
        scale (float): Of the plate

    Returns:
        float: Its length in px of a far plate, FILL_LONG and more for all of a long one, 0 for none
    """
    left, top = int(x + (FILL_LEFT[-1] - FILL_ASIDE - 2) * scale), int(y + (FILL_Y[0] - FILL_HEIGHT[1]) * scale)
    right, bottom = int(x + (FILL_LEFT[0] + FILL_ASIDE + FILL_LONG) * scale) + 1, int(y + 2 * FILL_Y[1] * scale)
    left, right, bottom = max(left, 0), min(right, image.shape[1]), min(bottom, image.shape[0])
    if top < 0 or bottom - top < 3 or right - left < 3:
        return 0.
    red, green, blue = np.moveaxis(image[top:bottom, left:right].astype(np.int16), 2, 0)
    length = 0.
    for fill in ((red > 150) & (red - green > 70) & (red - blue > 70),
                 (green > 130) & (green - red > 60) & (green - blue > 5)):
        fill = cv2.morphologyEx(fill.astype(np.uint8), cv2.MORPH_OPEN, np.ones((1, max(int(3 * scale), 3)), np.uint8))
        for x1, y1, wide, high, area in cv2.connectedComponentsWithStats(fill)[2][1:]:
            begin, middle = (left + x1 - x) / scale, (top + y1 + high / 2 - y) / scale
            # What the edge of the screen cuts off may begin anywhere
            if (left + x1 > 0 and area >= .5 * wide * high and FILL_HEIGHT[0] <= high / scale <= FILL_HEIGHT[1]
                    and FILL_Y[0] <= middle <= FILL_Y[1]
                    and any(abs(begin - start) <= FILL_ASIDE for start in FILL_LEFT)):
                length = max(length, wide / scale)
    return length


def _line_share(image, columns, y, scale):
    """
    Returns:
        float: Share of the columns with the upper and the lower edge of a straight line under the 「Lv.」
    """
    x1, x2 = columns
    y1, y2 = int(y + BAR_Y[0] * scale) - 2, int(y + BAR_Y[1] * scale) + 5
    if x1 < 0 or y1 < 0 or x2 > image.shape[1] or y2 > image.shape[0]:
        return 0.
    part = image[y1:y2, x1:x2].astype(np.int16)
    # Share of the width with an edge at each height
    edges = (np.abs(part[2:] - part[:-2]).max(axis=2) > BAR_EDGE).mean(axis=1)
    return max((min(upper, edges[k + 2:k + 3 + int(7 * scale)].max(initial=0.)) for k, upper in enumerate(edges)),
               default=0.)


def guard_plates(image, area=PLATE_AREA):
    """
    For everything that must not hit a kibo: the plates with the icon, and those that only have their 「Lv.」.

    Args:
        image: Screenshot, RGB
        area (tuple): (x1, y1, x2, y2) to look in

    Returns:
        list[KiboPlate]:
    """
    plates = kibo_plates_fast(image, area=area)
    return plates + guard_levels(image, area=area, known=plates)


def guard_levels(image, area=PLATE_AREA, known=()):
    """
    Args:
        image: Screenshot, RGB
        area (tuple): (x1, y1, x2, y2) to look in
        known (list[KiboPlate]): Plates found already, left out

    Returns:
        list[KiboPlate]: By their 「Lv.」, without those of enemies with an HP bar
    """
    levels = [level for level in kibo_level_plates(image, area=area)
              if not any(_same_plate(level, p) for p in known)]
    bars = enemy_bars(image) if levels else []
    return [level for level in levels if not has_bar(image, level, bars)]


def has_label(image, plate):
    """
    A plate carries 「Lv.N」 in a dark box left of its icon. A firefly above the PL10222 tent matched the icon at
    0.71 with a flat night sky there (grey std 2.3); real plates measured 28-48, near or far, day or night.
    """
    x, y = plate.icon
    if plate.level or getattr(image, 'shape', None) is None or x < 44 or y < 6:
        return True
    level = cv2.cvtColor(np.ascontiguousarray(image[y - 6:y + 6, x - 44:x - 10]), cv2.COLOR_RGB2GRAY)
    return level.size == 0 or float(level.std()) >= 12.
