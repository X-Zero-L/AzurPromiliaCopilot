"""
Which 星结卡 a slot of the star-link column shows, told by the picture of the card.

The colour alone does not tell: the game's own picture of 幻彩的星结卡 has the median hue of a blue card, and one it has
not enough coloured pixels for passes as white (measured on the texture, 12-25). At the end of a column without purple
and gold cards it would be the second blue one, the first choice of a player who wants the best card thrown.

CARD_PICTURES are the ten pictures of the client (pet_catchitem.cardBgImg, tex_battle_bg_card_<n>), weakest card first.
On 3100 cards of 620 screenshots, CN and JP, the right one has 0.83 to 0.94 and 幻彩的星结卡 0.57 at most, 0.27
below it or more. Softened to 640x360 the right one still has 0.79. No screenshot with 幻彩的星结卡 is kept: drawn into
one, it has 0.91 there and any other card 0.62.
"""
import os
from functools import lru_cache

import cv2
import numpy as np
from alasio.ext import env

from module.base.imread import imread
from tasks.kibo.keywords import StarlinkCardKind

CARD_PICTURES = 'assets/kibo/card/pictures/starlink_cards.webp'
# Size of each of them
PICTURE = (60, 86)
# What of it is compared: without the frame, which is drawn apart on the selected card, and the lower end with the count
PART = (slice(10, 66), slice(9, 51))
# Corners of the whole picture on screen, from the upper left corner of CARD_SMALL or CARD_BIG on it. The column leans
# by 4 degrees. On the selected card the picture is larger than its frame, which cuts it off
CORNERS_SMALL = ((-14.8, -24.), (36.8, -25.6), (41.9, 52.6), (-9.7, 54.4))
CORNERS_BIG = ((-15.5, -29.9), (50.8, -31.7), (57.7, 70.7), (-8.6, 72.5))
SIMILARITY = 0.72
# Less than that: surely not 幻彩的星结卡 with this similarity to an ordinary card, and so much more than to that one.
# Where there is no card the best one has 0.35
ORDINARY = 0.55
ORDINARY_LEAD = 0.15
# Px from a card up to the one above it, and if that is the big one. The column has the same steps on every screenshot
PLACES_ABOVE = ((84, False), (85, False), (103, False), (116, True))


@lru_cache(maxsize=1)
def _pictures():
    """
    Returns:
        list[tuple[StarlinkCardKind, np.ndarray]]: Each card with the part of its picture that is compared
    """
    strip = cv2.cvtColor(imread(os.path.join(str(env.PROJECT_ROOT), CARD_PICTURES)), cv2.COLOR_BGR2RGB)
    kinds = sorted(StarlinkCardKind.instances.values(), key=lambda kind: kind.rarity_order)
    width = PICTURE[0]
    return [(kind, _normal(strip[:, i * width:(i + 1) * width])) for i, kind in enumerate(kinds)]


def _normal(picture):
    # One mean for the three channels: the colour counts, how bright the card is drawn does not
    part = picture[PART].astype(np.float32)
    part -= part.mean()
    return part / max(float(np.linalg.norm(part)), 1e-6)


def card_similarities(image, corner, selected):
    """
    Args:
        image: Screenshot, RGB
        corner (tuple[int, int]): Upper left one of CARD_SMALL or CARD_BIG on the card
        selected (bool): If it is the big one

    Returns:
        list[tuple[float, StarlinkCardKind]]: Best first
    """
    corners = np.array(CORNERS_BIG if selected else CORNERS_SMALL, np.float32) + np.array(corner, np.float32)
    width, height = PICTURE
    flat = np.array([[0, 0], [width, 0], [width, height], [0, height]], np.float32)
    seen = _normal(cv2.warpPerspective(image, cv2.getPerspectiveTransform(corners, flat), PICTURE))
    return sorted(((float((seen * picture).sum()), kind) for kind, picture in _pictures()),
                  key=lambda row: row[0], reverse=True)


def card_kind(similarities):
    """
    Args:
        similarities (list): card_similarities()

    Returns:
        StarlinkCardKind | None: None if no picture fits, such as while the column fades in
    """
    similarity, kind = similarities[0]
    return kind if similarity >= SIMILARITY else None


def is_ordinary_card(similarities):
    """
    That a card is not 幻彩的星结卡 takes less than to tell which one it is.

    Args:
        similarities (list): card_similarities()

    Returns:
        bool: If an ordinary card fits, and that much better than 幻彩的星结卡 does
    """
    similarity, kind = similarities[0]
    if kind.fixed or similarity < ORDINARY:
        return False
    return similarity - next(value for value, other in similarities if other.fixed) >= ORDINARY_LEAD


def is_card_above(image, corner):
    """
    A card whose marker was not matched, e.g. a white one before a bright sky.

    Args:
        image: Screenshot, RGB
        corner (tuple[int, int]): Upper left one of CARD_SMALL or CARD_BIG on the first card that was found

    Returns:
        bool: If the picture of a card is in the place above it
    """
    x, y = corner
    return any(card_similarities(image, (x, y - up), big)[0][0] >= ORDINARY for up, big in PLACES_ABOVE)
