"""
The marker of a special kibo on the world HUD: near a 异色 / 闪光 / 星彩 kibo the game draws the coloured kibo figure of
the big map's special markers and the distance below it (「38m」). A kibo off screen has it on an ellipse around the
screen centre, with a small green arrow outwards, as a chest does (tasks/chest/indicator.py). It is the same for every
kind; a kibo with the marker and no tag in its name is a 闪光 one.

Known from the owner (「就和宝箱、蛋之类的一样」, picture confirmed 12-22), and from our own recordings of 12-20
06:38-07:59, where one flew 36 m above the 森彩灵蝶 boss and nobody noticed: 306 frames over nine visits.

- Range: 35 m on the map (world_area_unit_define 100, a circle of 35 m), however high. In the recordings it went out at
  50-51 m, 36 of them height
- On the mount farther [100 m, players' guides], smaller beyond the 35, but only as the game searches: when she
  gets on, and by our logs about every 15 s of the ride [not proven]. All 32 starts of a ride with one within 96 m on
  the map showed it within 3 s, 20 of them beyond the 35 m (5 kibo, 12-23 to 12-25), none of 5 from 116 to 184 m.
  Found once, it was followed up to 193 m
- Closer than about 12 m it is out. On the mount its figure stays on the minimap then, below her arrow (_on_arrow)
- In a fight with a boss it is hidden, and back about 5 s after the fight: nothing is proven by its absence then
- It stays for hours and over a restart of the game

A 珍迹 kibo has a marker of the same kind with the 「?」 icon of its mark on the big map (rare_markers, seen 12-22 from
36 m on). It takes turns with the name plate, one of the two shows.
"""
import math
import os
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np
from alasio.ext import env
from alasio.logger import logger

from module.base.imread import imread
from module.base.once import once_a_picture
from module.ocr.ocr import Digit
from tasks.map.control.state import is_riding
from tasks.map.resource.const import MINIMAP_CENTER, MINIMAP_CENTER_OFFSET, MINIMAP_RADIUS
from tasks.map.resource.resource import view_angle

# UI/Icon/MapNode/tex_icon_mapnode_specialqibo.png, the big map's markers 9901-9905 use it too
MARKER_ICON = 'assets/map/icons/d3f6505dda21b1ab.webp'
# UI/Icon/MapNode/tex_icon_mapnode_1001.png, the mark of a 珍迹 kibo on the big map, the minimap and the HUD
RARE_ICON = 'assets/map/icons/6e46fc376680dfb1.webp'
# Sizes of the icon on the 1280x720 screen as a share of the texture: 0.505 in the recordings, sharply. The PC layout
# of the guides' pictures has 0.40, the mobile layout is 1.26 times as large here as on the minimap
MARKER_SCALES = (0.495, 0.505, 0.515)
# Half a pixel of offset costs the sharp texture a quarter of its similarity (0.60-0.85), a blurred one nothing
MARKER_BLUR = 0.9
# First pass at a third of the size on (red + blue) / 2 - green, where the figure stands out: candidates above this
FIRST_SCALES = (0.505,)
FIRST_SIMILARITY = 0.70
FIRST_CANDIDATES = 10
FIRST_SHRINK = 3
# Second pass in colour at full size, at the middle size first and at the others only from MIDDLE_SIMILARITY on
MIDDLE_SCALE = 0.505
MIDDLE_SIMILARITY = 0.60
# 0.712 at most on 2480 recorded frames of all tasks without a marker; with one 0.815 at least on the 326 recorded,
# 0.788 on 2500 drawn. Nearer to the plain side: a false alarm costs a look (two in a row count), a miss the kibo
MARKER_SIMILARITY = 0.74
# Riding, she sees the kibo beyond MARKER_RANGE too, and the figure of such a one is drawn at 0.80 of its size: all 16
# of 12-23 and 12-24 (36-188 m, on the ellipse or not), none of 100 on foot. Not one was recognised until then, "seen
# on one look only" was the full one that went small as she got on the mount
FAR_FIRST_SCALE = 0.40
FAR_SCALES = (0.38, 0.39, 0.40, 0.41)
# A doubtful one is not dropped, it is looked at twice like every one (LOOK_CONFIRM, special_once). The metres below it
# count: from this many on it may be so much less similar, with fewer it has to be so much more, for a digit that was
# lost: of 56 real ones on 1927 frames from the mount one was small that near (23 m). Unread they tell nothing. What was
# none on these frames: 0.740 at most with metres, 「2m」 in a race, 0.733 without
FAR_DOUBT = 0.06
FAR_METRES = 30
# Centre and half axes of the ellipse that holds the markers, px. Measured on the recordings to 1 px
ORBIT_CENTRE = (640, 360)
ORBIT = (413, 232)
# From this share of the ellipse on the kibo is off screen
ORBIT_EDGE = 0.97
# The part of the screen a marker can be in: the ellipse, half an icon and some more
SEARCH_AREA = (190, 90, 1090, 630)
# The distance below the figure, from its centre
DISTANCE_AREA = (-27, 15, 29, 34)
# The same figure on the minimap, 1.26 times the size of the guides' pictures. Not seen in our recordings although
# the kibo was near, so its absence there tells nothing
MINIMAP_SCALES = (0.275, 0.29, 0.305)
MINIMAP_SIMILARITY = 0.80
# On the mount it is always there, in a fight too, which hides the marker on the screen. Every second a yellow ring runs
# over it: 26 of the 53 pictures of 12-23 with one are read, 45 are at least this similar. Without one 8 of 110 are
MINIMAP_DOUBT = 0.6
# Pixels from the player: a kibo farther than the minimap shows stands here. 54.9 to the west to 59.3 to the east on the
# 27 pictures of 12-22 to 12-25, the farthest one in between was at 38.2
MINIMAP_RIM = 53.
# Next to her its figure lies on her arrow, and the ring runs over it: 0.55 to 0.78 within 12 px of her on the pictures
# of 12-25 13:34, a sign of the map there 0.58 at most. So near it is looked for only by who knows that one is about:
# from this similarity on, so many px round her
MINIMAP_NEAR_SIMILARITY = 0.64
MINIMAP_NEAR = 20
# So it is compared without the pixels of her arrow, too: with at least this share of it to be seen, its middle within
# so many px of her, and as much blue and violet round her as it has, the ground of some places is violet all over. Of
# 58 pictures of 12-23 and 12-25 with it there 19 are over the similarity and 28 over the doubt, the ring hides it every
# second. Of 736 ridden ones without it none is over the similarity, but only 10 of them have that violet. The 110
# other icons of the big map drawn below her arrow come to 0.70 at most, the violet star of a quest and the dragon of a
# boss
MINIMAP_ARROW_SIMILARITY = 0.72
MINIMAP_ARROW_DOUBT = 0.6
MINIMAP_ARROW = 14
ARROW_SHARE = 0.4
VIOLET_PIXELS = 12, 120
MINIMAP_FIRST_SCALES = (0.29,)
MINIMAP_FIRST_CANDIDATES = 4
# The marker above the crosshair while a kibo is locked: the ring and the rate of the lock cover its lower part, the
# upper share of the figure is compared. 0.87 at least on the locks at a special kibo (12-22), 0.67 at most on 720
# recorded ones at others, 0.72 on 5900 frames of everything
LOCK_AREA = (575, 225, 705, 335)
LOCK_SHARE = 0.6
LOCK_SIMILARITY = 0.78
# The marker of a 珍迹 kibo: 0.94 at least on 60 frames with it, 0.72 at most on 280 without (12-22). Under a lock the
# rate covers more of it, 0.90 at least against 0.63
RARE_FIRST_SIMILARITY = 0.45
RARE_SIMILARITY = 0.82
RARE_LOCK_SHARE = 0.42
RARE_LOCK_SIMILARITY = 0.78
# Metres on the map within which the marker shows, on foot and on the mount
MARKER_RANGE = 35.
MARKER_RANGE_RIDE = 100.
# More metres than any marker tells, 193 is the most seen: a digit too many, 549 for 54 (12-25)
MARKER_FAR = 300.


@dataclass
class SpecialMarker:
    # Screen centre of the figure
    point: tuple
    # Metres to the kibo, 0 if unreadable
    distance: int
    # Where the kibo is when it is off screen: 'left', 'right', 'up', 'down', '' if it is on screen
    side: str = ''
    similarity: float = 0.

    def __str__(self):
        side = f', {self.side}' if self.side else ''
        return (f'SpecialMarker(({self.point[0]:.0f}, {self.point[1]:.0f}), {self.distance}m{side}, '
                f'{self.similarity:.2f})')

    __repr__ = __str__


def _contrast(image):
    image = image.astype(np.float32)
    return (image[..., 0] + image[..., 2]) / 2 - image[..., 1]


def marker_side(point):
    """
    Args:
        point (tuple): Screen centre of the figure

    Returns:
        str: 'left', 'right', 'up', 'down' for a marker on the ellipse, '' inside it: the kibo is where it is drawn
    """
    dx, dy = (point[0] - ORBIT_CENTRE[0]) / ORBIT[0], (point[1] - ORBIT_CENTRE[1]) / ORBIT[1]
    if math.hypot(dx, dy) < ORBIT_EDGE:
        return ''
    if abs(dx) >= abs(dy):
        return 'right' if dx > 0 else 'left'
    return 'down' if dy > 0 else 'up'


@lru_cache(maxsize=None)
def marker_template(scale, icon=MARKER_ICON):
    """
    Returns:
        tuple[np.ndarray, np.ndarray]: The figure in RGB at a scale of the texture, and its opaque pixels (float mask)
    """
    icon = imread(os.path.join(str(env.PROJECT_ROOT), icon), cv2.IMREAD_UNCHANGED)
    icon = cv2.cvtColor(icon, cv2.COLOR_BGRA2RGBA)
    alpha = icon[..., 3:4].astype(np.float32) / 255
    colour = cv2.resize(icon[..., :3] * alpha, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    alpha = cv2.resize(alpha, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    colour = np.clip(colour / np.maximum(alpha[..., None], 1e-3), 0, 255).astype(np.uint8)
    return colour, (alpha > 0.9).astype(np.float32)


@lru_cache(maxsize=None)
def _first_template(scale, icon=MARKER_ICON):
    colour, mask = marker_template(scale, icon)
    return _contrast(colour), mask


def _blur(image):
    return cv2.GaussianBlur(image, (0, 0), MARKER_BLUR)


@lru_cache(maxsize=None)
def _colour_template(scale, icon=MARKER_ICON):
    """The figure blurred within itself, nothing of the transparent part comes in"""
    colour, mask = marker_template(scale, icon)
    share = np.maximum(_blur(mask), 1e-3)[..., None]
    return np.clip(_blur(colour * mask[..., None]) / share, 0, 255).astype(np.uint8), mask


def _match(image, template, mask):
    result = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED, mask=mask)
    # Flat windows divide by zero
    result[~np.isfinite(result) | (result > 1.01)] = 0.
    return result


def _candidates(image, scales, shrink, number, similarity, icon=MARKER_ICON):
    """
    Yields:
        tuple[int, int]: Upper left corner of what looks like the figure in (red + blue) / 2 - green, within `shrink` px
    """
    if shrink > 1:
        image = cv2.resize(image, None, fx=1 / shrink, fy=1 / shrink, interpolation=cv2.INTER_AREA)
    image = _contrast(image)
    near = max(2, round(12 / shrink))
    known = []
    for scale in scales:
        template, mask = _first_template(scale / shrink, icon)
        result = _match(image, template, mask)
        for _ in range(number):
            _, score, _, (x, y) = cv2.minMaxLoc(result)
            if score < similarity:
                break
            result[max(0, y - near):y + near + 1, max(0, x - near):x + near + 1] = 0
            # The other size found it too
            if any(abs(x - a) <= 1 and abs(y - b) <= 1 for a, b in known):
                continue
            known.append((x, y))
            yield shrink * x, shrink * y


def _best(image, corner, scales, margin, icon=MARKER_ICON):
    """
    Returns:
        tuple[float, tuple[float, float]]: Similarity in colour next to a corner, best of the scales, and its centre
    """
    x0, y0 = max(0, corner[0] - margin), max(0, corner[1] - margin)
    h, w = _colour_template(scales[-1], icon)[0].shape[:2]
    window = _blur(image[y0:corner[1] + h + margin, x0:corner[0] + w + margin])
    best = (0., (0., 0.))
    for scale in scales:
        template, mask = _colour_template(scale, icon)
        h, w = template.shape[:2]
        if window.shape[0] < h or window.shape[1] < w:
            continue
        _, score, _, (dx, dy) = cv2.minMaxLoc(_match(window, template, mask))
        if score > best[0]:
            best = (float(score), (x0 + dx + w / 2, y0 + dy + h / 2))
    return best


def _markers(image, icon, first, similarity):
    """
    Args:
        image (np.ndarray): World HUD, RGB 1280x720
        icon (str): File of the marker's icon
        first (float): Similarity of the first pass
        similarity (float): Of the last one

    Returns:
        list[SpecialMarker]: Best match first
    """
    x1, y1, x2, y2 = SEARCH_AREA
    area = image[y1:y2, x1:x2]
    found = []

    def look(first_scales, middle, scales, far):
        for corner in _candidates(area, first_scales, FIRST_SHRINK, FIRST_CANDIDATES, first, icon):
            if _best(area, corner, (middle,), margin=6, icon=icon)[0] < MIDDLE_SIMILARITY:
                continue
            score, (x, y) = _best(area, corner, scales, margin=6, icon=icon)
            point = (x1 + x, y1 + y)
            if score < similarity - far * FAR_DOUBT or any(math.dist(point, other.point) < 20 for other in found):
                continue
            dx1, dy1, dx2, dy2 = DISTANCE_AREA
            text = (int(point[0] + dx1), int(point[1] + dy1), int(point[0] + dx2), int(point[1] + dy2))
            distance = Digit(text, name='OCR_SPECIAL_DISTANCE').ocr_single_line(image)
            if far and score < similarity + FAR_DOUBT * (0 if not distance else -1 if distance >= FAR_METRES else 1):
                continue
            found.append(SpecialMarker(point=point, distance=distance, side=marker_side(point),
                                       similarity=score))

    look(FIRST_SCALES, MIDDLE_SCALE, MARKER_SCALES, far=False)
    if is_riding(image):
        look((FAR_FIRST_SCALE,), FAR_FIRST_SCALE, FAR_SCALES, far=True)
    found.sort(key=lambda marker: -marker.similarity)
    return found


@once_a_picture
def special_markers(image):
    """
    Args:
        image (np.ndarray): World HUD, RGB 1280x720

    Returns:
        list[SpecialMarker]: Of 异色 / 闪光 / 星彩 kibo, best match first
    """
    found = _markers(image, MARKER_ICON, FIRST_SIMILARITY, MARKER_SIMILARITY)
    if found:
        logger.info(f'Special kibo marker: {found}')
    return found


@once_a_picture
def rare_markers(image):
    """
    Args:
        image (np.ndarray): World HUD, RGB 1280x720

    Returns:
        list[SpecialMarker]: Of a 珍迹 kibo, best match first
    """
    found = _markers(image, RARE_ICON, RARE_FIRST_SIMILARITY, RARE_SIMILARITY)
    if found:
        logger.info(f'珍迹 kibo marker: {found}')
    return found


def marker_over_crosshair(image, rare=False):
    """
    Args:
        image (np.ndarray): Star-link mode, the throw button held, RGB 1280x720
        rare (bool): The marker of a 珍迹 kibo, else of the special ones

    Returns:
        SpecialMarker | None: The marker of what the crosshair is on, its distance unread
    """
    x1, y1, x2, y2 = LOCK_AREA
    template, mask = _colour_template(MIDDLE_SCALE, RARE_ICON if rare else MARKER_ICON)
    h, w = template.shape[:2]
    rows = int(h * (RARE_LOCK_SHARE if rare else LOCK_SHARE))
    _, score, _, (dx, dy) = cv2.minMaxLoc(_match(_blur(image[y1:y2, x1:x2]), template[:rows], mask[:rows]))
    if score < (RARE_LOCK_SIMILARITY if rare else LOCK_SIMILARITY):
        return None
    return SpecialMarker(point=(x1 + dx + w / 2, y1 + dy + h / 2), distance=0, similarity=float(score))


@dataclass
class MinimapSpecial:
    # Screen centre of the figure on the minimap
    point: tuple
    similarity: float

    @property
    def offset(self):
        """
        Returns:
            tuple[float, float]: Screen pixels from the player on the minimap to it
        """
        (cx, cy), (dx, dy) = MINIMAP_CENTER, MINIMAP_CENTER_OFFSET
        return self.point[0] - (cx + 0.5 + dx), self.point[1] - (cy + 0.5 + dy)

    @property
    def bearing(self):
        """
        Returns:
            float: World bearing of the kibo, degrees: north is up on the minimap, no camera is needed
        """
        dx, dy = self.offset
        return math.degrees(math.atan2(dx, -dy)) % 360

    @property
    def on_rim(self):
        """
        Returns:
            bool: If the kibo may be farther than it is drawn
        """
        return math.hypot(*self.offset) >= MINIMAP_RIM


def _best_shown(window, shown):
    """
    As TM_CCOEFF_NORMED, but over the pixels that both the figure has and `shown` leaves.

    Args:
        window (np.ndarray): RGB, she stands in the middle
        shown (np.ndarray): 1. for the pixels that count, else 0.

    Returns:
        tuple[float, tuple[float, float]]: Similarity, best of the scales, and pixels from her to its middle
    """
    def total(picture, weights):
        return cv2.matchTemplate(picture, weights, cv2.TM_CCORR)

    best, r = (0., (0., 0.)), window.shape[0] // 2
    for scale in MINIMAP_SCALES:
        template, mask = _colour_template(scale)
        number = np.maximum(total(shown, mask), 1.)
        both = own = other = 0.
        for n in range(3):
            colour, seen = template[..., n].astype(np.float32), window[..., n].astype(np.float32)
            colours, seens = total(shown, colour * mask), total(seen * shown, mask)
            both = both + total(seen * shown, colour * mask) - colours * seens / number
            own = own + total(shown, colour ** 2 * mask) - colours ** 2 / number
            other = other + total(seen ** 2 * shown, mask) - seens ** 2 / number
        result = both / np.sqrt(np.maximum(own * other, 1.))
        h, w = mask.shape
        y, x = np.mgrid[:result.shape[0], :result.shape[1]]
        dx, dy = x + w / 2 - r - .5, y + h / 2 - r - .5
        result[(number < ARROW_SHARE * mask.sum()) | (np.maximum(abs(dx), abs(dy)) > MINIMAP_ARROW)] = 0.
        y, x = np.unravel_index(result.argmax(), result.shape)
        if best[0] < result[y, x] <= 1.01:
            best = float(result[y, x]), (float(dx[y, x]), float(dy[y, x]))
    return best


def _on_arrow(image):
    """
    The figure on the minimap where her arrow is drawn over it: she is right below or above the kibo, and its marker is
    out on the screen.

    Args:
        image (np.ndarray): World HUD, RGB 1280x720

    Returns:
        tuple[float, tuple[float, float]]: Similarity of the part the arrow leaves, and its middle on the screen
    """
    (cx, cy), (ox, oy) = MINIMAP_CENTER, MINIMAP_CENTER_OFFSET
    x0, y0, r = round(cx + ox), round(cy + oy), MINIMAP_ARROW + 20
    window = image[y0 - r:y0 + r + 1, x0 - r:x0 + r + 1]
    y, x = np.mgrid[-r:r + 1, -r:r + 1]
    away = np.hypot(x, y)
    violet = np.count_nonzero((_contrast(window) > 15) & (away <= MINIMAP_ARROW + 1))
    if not VIOLET_PIXELS[0] <= violet <= VIOLET_PIXELS[1]:
        return 0., (0., 0.)
    red, green, blue = (window[..., n].astype(np.int16) for n in range(3))
    arrow = (red > 185) & (red - blue > 60) & (green > 110) & (away <= 11)
    shown = 1 - cv2.dilate(arrow.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    shown = shown.astype(np.float32)
    # Blurred within what is left, nothing of the arrow comes in
    window = _blur(window * shown[..., None]) / np.maximum(_blur(shown), 1e-3)[..., None]
    score, (dx, dy) = _best_shown(window, shown)
    return score, (x0 + dx + .5, y0 + dy + .5)


@once_a_picture
def minimap_special(image, near=False):
    """
    The figure on the minimap, for a kibo whose marker on the screen is hidden or missed. On the mount it is looked for
    on her arrow as well.

    Args:
        image (np.ndarray): World HUD, RGB 1280x720
        near (bool): A doubtful one on her arrow counts too: one is known to be about, or it is asked before an attack

    Returns:
        MinimapSpecial | None:
    """
    (cx, cy), r = MINIMAP_CENTER, MINIMAP_RADIUS + 6
    x0, y0 = max(cx - r, 0), max(cy - r, 0)
    window = image[y0:cy + r, x0:cx + r]
    found = [_best(window, corner, MINIMAP_SCALES, margin=5)
             for corner in _candidates(window, MINIMAP_FIRST_SCALES, 1, MINIMAP_FIRST_CANDIDATES, FIRST_SIMILARITY)]
    score, (x, y) = max(found, default=(0., (0., 0.)))
    if score < MINIMAP_SIMILARITY:
        if not is_riding(image):
            return None
        score, (x, y) = _on_arrow(image)
        x, y = x - x0, y - y0
        if score < (MINIMAP_ARROW_DOUBT if near else MINIMAP_ARROW_SIMILARITY):
            if not near:
                return None
            h, w = _colour_template(MINIMAP_SCALES[-1])[0].shape[:2]
            dx, dy = MINIMAP_CENTER_OFFSET
            corner = round(cx + dx - w / 2) - x0, round(cy + dy - h / 2) - y0
            score, (x, y) = _best(window, corner, MINIMAP_SCALES, margin=MINIMAP_NEAR)
            if score < MINIMAP_NEAR_SIMILARITY:
                return None
    best = MinimapSpecial((x0 + x, y0 + y), score)
    logger.info(f'Special kibo on the minimap: {best}')
    return best


def is_minimap_plain(image):
    """
    Args:
        image (np.ndarray): World HUD, on the mount, RGB 1280x720

    Returns:
        bool: If nothing on the minimap looks like the figure, not even under the ring that runs over it or below her
            arrow
    """
    (cx, cy), r = MINIMAP_CENTER, MINIMAP_RADIUS + 6
    window = _blur(image[max(cy - r, 0):cy + r, max(cx - r, 0):cx + r])
    return _on_arrow(image)[0] < MINIMAP_ARROW_DOUBT and all(
        float(_match(window, *_colour_template(scale)).max()) < MINIMAP_DOUBT for scale in MINIMAP_SCALES)


# Above the picture and this many px from its middle a kibo is ahead, about 15 degrees: one at (633, 127), 23 m off and
# higher up, was turned to again and again and never walked to (live 12-23)
UP_AHEAD = 107


def marker_turn(marker):
    """
    Degrees to turn the camera so that a kibo off screen comes ahead. The ellipse keeps the direction of the camera's
    view: a kibo to the left is on the left half, however high it is, so turning to its side ends with it ahead.

    Args:
        marker (SpecialMarker): With a side

    Returns:
        float: To the right positive, 0 if it is ahead, above or below the picture
    """
    dx, dy = marker.point[0] - ORBIT_CENTRE[0], marker.point[1] - ORBIT_CENTRE[1]
    if marker.side == 'down' and abs(dx) < 60:
        # Behind the character
        return 120.
    if marker.side == 'up' and abs(dx) < UP_AHEAD:
        return 0.
    return math.copysign(min(max(math.degrees(math.atan2(abs(dx), abs(dy))), 20.), 70.), dx)


def marker_bearing(marker, camera):
    """
    Args:
        marker (SpecialMarker): On screen, or above it and turned to (marker_turn)
        camera (float): Bearing of the screen centre, degrees

    Returns:
        float: World bearing of the kibo, degrees
    """
    if marker.side:
        return (camera + marker_turn(marker)) % 360
    return (camera + view_angle(marker.point[0], marker.distance)) % 360
