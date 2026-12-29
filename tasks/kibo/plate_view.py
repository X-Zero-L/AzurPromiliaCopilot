"""
Where the kibo of a plate stands around her, and the turn of the view that shows it (view_turn())
"""
import math

from tasks.kibo.shiny import NAME_AREA, WORD_HUD, WORD_ROWS
from tasks.map.resource.resource import CAMERA_FOCAL, view_shown, view_spot, view_turn

# How far a kibo stands is told by the size of its plate: 1 at so many metres from the camera and further, nearer it
# grows. The camera is some metres behind her, so what stands beside her is not where the screen has it. Both from one
# kibo whose place is known (蓝角刺, a rock until she stood at 1.8 m, live 12-25 10:47): 78 degrees off, and its plate
# high on the screen was taken for a far one, 11 m of runs past it. With them the other near plates of two slots stand
# within the 6 m a kibo walks around its camp, and 4 of 4 aims that found nothing were 20 to 78 degrees off
PLATE_METRES = 10.4
# From this size on
PLATE_NEAR = 1.1
# One that is no bigger: after 14 turns by the angle on the screen and a walk of 1.4 s 11 were still on the same side of
# the middle (12-24 to 12-26). 12 to 14 m fit best
PLATE_FAR_METRES = 12.
# The largest that was seen, right beside the camera
PLATE_LARGEST = 3.5
# Metres from her up to which a kibo shows its plate at all
PLATE_SHOWN = 10.
# What is drawn over the scene: buttons, portraits, the map, and the lines of the tracked quests below it
VIEW_HUD = (*WORD_HUD, (45, 222, 240, 355))
# Level, name and the place of the word SPECIAL, px of a plate of normal size from its icon
PLATE_TEXT = (-46, -19, 9, 18)
# Where a plate is turned to, about the middle: up there no button is between 332 and 680, and her own figure stands to
# the right of it
OPEN_X = 580


def plate_metres(size):
    """
    Args:
        size (float): Of a plate, 0 if it is not known

    Returns:
        float: Metres from the camera to its kibo
    """
    return PLATE_METRES / size if size >= PLATE_NEAR else PLATE_FAR_METRES


def plate_turn(x, size, to=640):
    """
    Args:
        x (float): Of the plate on the screen
        size (float): Of the plate, 0 if it is not known
        to (float): Where it is to be

    Returns:
        float: Degrees to turn the view for that, positive is clockwise
    """
    return view_turn(x, plate_metres(size), to)


def plate_after(x, y, size, degree):
    """
    Args:
        x (float): Of the plate on the screen
        y (float | None): None if it is not known
        size (float): Of the plate, 0 if it is not known
        degree (float): The view was turned by. She did not walk

    Returns:
        tuple[int, int | None] | None: Where it is on the screen then, None if that is beside or behind the camera. On
            25 recorded turns y is off by 48 px in the middle
    """
    spot = view_spot(x, plate_metres(size))
    shown = view_shown(spot, degree)
    if shown is None:
        return None
    if y is not None:
        y = int(round(360 - (360 - y) * view_shown(spot)[1] / shown[1]))
    return int(round(shown[0])), y


def plate_size_after(x, size, degree):
    """
    Args:
        x (float): Of the plate on the screen
        size (float): Of the plate
        degree (float): The view was turned by. She did not walk

    Returns:
        float: Its size then: the camera goes round her, so what stands beside her is nearer to it or farther away. 0 if
            it is beside or behind the camera
    """
    shown = view_shown(view_spot(x, plate_metres(size)), degree)
    if shown is None:
        return 0.
    metres = shown[1] / math.cos(math.atan2(shown[0] - 640, CAMERA_FOCAL))
    return max(PLATE_METRES / metres, 1.)


def is_plate_topped(icon, size):
    """
    Args:
        icon (tuple[int, int]): Of the plate
        size (float): Of the plate, 0 if it is not known

    Returns:
        bool: If the place of the word SPECIAL above it is over the top of the picture, or a part of it. Without a size
            if it can be
    """
    return icon[1] + WORD_ROWS[0] * (size or PLATE_LARGEST) < 0


def is_plate_kept_up(icon, size, to):
    """
    Args:
        to (float): Where a turn of the view would bring it, x

    Returns:
        bool: If it is at the top of the picture (is_plate_topped()) and still is after that turn. What stands beside
            her, nearer to the camera than she, is behind her then and its plate farther down: from 749, 28 of size 2.6
            to 542, 98 with 175 degrees (live 12-28 09:04). One that stands before her stays where it is. False
            without a size: where it stands is not known then
    """
    if not size:
        return False
    after = plate_after(*icon, size, plate_turn(icon[0], size, to))
    return is_plate_topped(icon, size) and (after is None or is_plate_topped(after, size))


def is_plate_covered(icon, size, shape=(720, 1280)):
    """
    Args:
        icon (tuple[int, int]): Of the plate
        size (float): Of the plate, 0 if it is not known
        shape (tuple): Height and width of the screenshot

    Returns:
        bool: If a part of what is written on it is behind the HUD or outside the picture: no look from here reads it.
            On the 308 plates not read of 84 camps (12-25, 12-26) these are 70 of the 79 that stood behind something
    """
    size = size or 1.
    x, y = icon
    left, up, right, down = (value * size for value in NAME_AREA)
    if x + left < 0 or y + up < 0 or x + right > shape[1] or y + down > shape[0]:
        return True
    left, up, right, down = (value * size + icon[k % 2] for k, value in enumerate(PLATE_TEXT))
    return any(left < x2 and right > x1 and up < y2 and down > y1 for x1, y1, x2, y2 in VIEW_HUD)
