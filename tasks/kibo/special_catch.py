"""
The reaction to a special kibo nearby (SpecialWatch.handle_special_marker): walk to it by its marker, read its name,
do what the player chose for its kind.

catch       star-link with the best card allowed until it is caught, gone, or the cards kept back are reached. It is
            never attacked; the follower kibo is put away and native auto battle is held off. A card flies only while
            its marker or the word SPECIAL of its plate (tasks/kibo/special_plate.py) is above the crosshair
notify      one push message, the task goes on
wait        one push message, then APC stops for the player
weaken      珍迹 only (rare_run)

珍迹: 星云伊欧 and 绒心布里尼, at most one per map, new on Monday and Thursday, two star-links of each a week. The
client data gives a catch HP to bosses only, so star-link opens at any HP and a low HP only raises the rate. A defeated
kibo can not be linked [players' guides], it is lost until the next refresh. So the rate is read first, which hits
nothing, and only a low one is raised by single hits. A 珍迹 kibo can be a 异色 / 闪光 / 星彩 one as well (0.5 % of
them): any tag or marker means cards only.
It has signs of its own, which take turns like those of a special one: its marker with the 「?」 and the name on its
plate. The whole catch goes by them (_rare), so its ordinary neighbours are neither thrown at nor hit. Caught live
12-22: 星云伊欧 Lv.45, 78.5 % at full HP with a 闪耀 card.
"""
import math
import re
import time
from dataclasses import dataclass, replace
from datetime import datetime

import numpy as np
from alasio.base.timer import Timer
from alasio.ext.cache import cached_property
from alasio.logger import logger

from assets.kibo.catch.asset import STARLINK_ENTER
from module.base.lang import game_lang
from module.base.server_day import RESET_HOUR, next_reset, server_now
from module.device.control import TouchBuilder
from module.exception import RequestHumanTakeover
from module.ocr.ocr import Ocr
from module.turns import turn_stopped
from tasks.combat.enemy import enemy_bars
from tasks.combat.field import FIGHT_LOCKON, SEARCH_RUN, SEARCH_STOP
from tasks.explore.minigames.camp_labels import read_labels
from tasks.kibo.box_full import kibo_box_free, kibo_box_is_full
from tasks.kibo.catch import (
    AIM_CANCEL_X, AIM_GAIN, AIM_GAIN_Y, AIM_ON, AIM_UP, AIM_UP_LEAST, AIM_UP_MOST, CROSSHAIR, KNOCK_OUTS,
    REFUNDS_IN_ROW, VIEW_PITCH, AimStopped, wild_fly_sweep)
from tasks.kibo.elite_weaken import EliteWeaken
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.keywords.rare_spot import RARE_SPOTS
from tasks.kibo.lost_cards import LostCards
from tasks.kibo.marker import (
    MARKER_FAR, MARKER_RANGE, MARKER_RANGE_RIDE, MINIMAP_SIMILARITY, SpecialMarker, marker_bearing,
    marker_over_crosshair, marker_turn, minimap_special, rare_markers, special_markers)
from tasks.kibo.name_votes import ASIDE, NameVotes
from tasks.kibo.plate import PLATE_BODY, KiboPlate, guard_plates, has_label, plate_scale
from tasks.kibo.rare_record import EMPTY_TRIES, RARE_WEEK, RareRecord, rare_week_caught
from tasks.kibo.shiny import PLATE_GLYPH_PX, PLATE_NAME_OFFSET, is_shiny_name, plate_name, plate_width, plate_word
from tasks.kibo.special import (
    ENDS_ALL, FIGHT_HIDES, KIND_CN, RARE, RARE_SPECIES, SpecialSight, is_rare_name, is_special_left, special_kind,
    special_left_add, special_left_forget, special_reaction, special_where, species_cut)
from tasks.kibo.special_plate import (
    WORD_REACH, read_special, special_fight_plates, special_plate_read, special_plates, track_special)
from tasks.kibo.special_record import SpecialPlaces, elite_at, is_other, species_told
from tasks.map.control.camera_drag import TURN_SECONDS
from tasks.map.control.state import is_riding
from tasks.map.control.waypoint import Waypoint
from tasks.map.resource.resource import angle_diff, distance
from tasks.map.route.ground import floor_ahead
from tasks.map.route.navmesh import load_navmesh
from tasks.story.marker import star_world

# Star-link from this close, metres; farther only if there is no way closer (it reaches ~26 m)
CATCH_METRES = 10.
CATCH_REACH = 25.
# The marker goes out within about 12 m. This close to where it was seen last, its plate is looked for
CLOSE_METRES = 16.
# After an aim that found nothing she stands this far from it, and as far off as STAND_REACH is near enough then: its
# marker shows from 10 m on, in star-link mode too. The 星彩浮云 of 12-25 walked after her: nothing in 26 looks from 10
# and 5 m, thrown on the third look from 17
STAND_METRES = 17.
STAND_REACH = 20.
# From another side, when something is between: metres from it, and the sides, degrees from where it was tried first
AROUND_METRES = 8.
AROUND_TURNS = (60, -60, 120, -120, 180)
AROUND_SECONDS = 15
# Looks of a whole circle: a plate is read up to 41 degrees off the middle, four of them would pass one between
ROUND_LOOKS = 5
# Seconds for a 珍迹 kibo (SpecialKibo.CatchMinutes for the others), walks between looks, throws between two looks at
# the HP, looks without a sign of it in a fight before it is left
RARE_SECONDS = 420
# Without a time limit (CatchMinutes 0) it is left after so many rounds in a row without a card used up, and so many
# minutes before the daily reset
IDLE_ROUNDS = 12
RESET_MINUTES = 10
APPROACH_STEPS = 8
# Turns towards a marker off screen before it is taken as it is
APPROACH_TURNS = 6
# The same above or below the picture, where the walks tell more (CROSS_TURNS)
STEEP_TURNS = 2
# The distance of the marker counts the height too. Metres walked towards the kibo that tell the height from the way on
# the map (way_left), and metres of height from which it stands on another level
WAY_METRES = 5.
HEIGHT_METRES = 6.
# How well two layers of the ground have to fit the height its marker tells, metres. The radius round its place in which
# they are looked for, and the one in which some ground is near enough to throw from, if there is any
LAYER_FIT = 8.
LAYER_RADIUS = 5.
REACH_RADIUS = 15.
# Ground this much below a kibo is another layer for a flight to it, and the least metres from it a flight ends at.
# Flown on the mesh of the floating island of 12-24, to 14 places all over it: 5 of 126 ended in the valley, all to two
# places at its edge; 9 with 4 m, 11 with 10 m everywhere
LAYER_DEEP = 20.
LAYER_NEAR = 2.5
# The ground so close to her may be hers: from six places below the deck of a bridge (12-25) 1 m tells that she may be
# below it, on it too, for the ground goes on under it. And how often a catch flies to its layer, by a teleport mostly
LAYER_HERS = 2.
LAYER_WAYS = 2
# As a share of the way on the map: from this height on a kibo at the lower edge is below her. Behind her and higher up
# by that much its marker is at the upper edge
BELOW_SHARE = 0.75
# Above or below the picture the marker tells no direction to walk in. From so many metres on the figure on the minimap
# of the mount is asked, then come degrees from the camera's and metres of the walks for looks from three places, and
# how many looks before the last one count
PLACE_METRES = 12.
CROSS_TURNS = (0, 90, 180)
CROSS_METRES = 12.
LOOKS_KEPT = 3
# The least spread of those places, metres
LOOKS_SPREAD = 4.
# Metres walked in the direction of a kibo on the rim of the minimap before the next look
RIM_METRES = 40.
SPECIAL_THROWS = 3
# After so many cards in a row that came back she goes to another side of it
REFUNDS_AROUND = (2, 4)
# Out of its reach: calm once nothing told of a fight for so long, given up after the limit
CALM_SECONDS = 5.
CALM_LIMIT = 40
LOST_LOOKS = 4
# Before star-link: turns towards its marker at the edge, and degrees to look around by if no sign shows
FRONT_TURNS = 3
FRONT_LOOKS = (55, -110)
# The aim at its own sign: seconds, px of its body from the crosshair, looks without a lock there, finger offsets that
# look for a sign out of the picture, and where the word is once it is locked. Its body is so many px x metres below
# the marker. The release while the finger moves, as the throw that caught the first one (12-22)
AIM_SECONDS = 25
AIM_NEAR = (45, 90)
AIM_UNLOCKED = 6
# Seconds of these looks at least, one where only the glow of the word is followed takes 0.3 s
AIM_UNLOCKED_SECONDS = 5.
# Seconds on a lock whose word can not be read, or with another kibo in front of it: then from another side
AIM_HIDDEN_SECONDS = 8.
# The level of its own plate from the word, in widths of the word: 0.34-0.50 right, 0.20-0.29 down on the frames seen,
# up to 1.0 right with its last letters hidden. The nearest plate of another one on that side stood at 1.8.
# The body below another plate: px of a plate of normal size to a side, and down
OWN_LEVEL = ((0.2, 1.2), (0.12, 0.45))
FRONT_BODY = (45, 15, 180)
FRONT_AREA = (440, 60, 840, 345)
# Another one that stands before it from every side gets the card, that clears the way: with room for both in the kibo
# house. With less it is left after so many more looks
OTHER_ROOM = 2
OTHER_LOOKS = 3
# Star-links that have to tell that its rate is 0 %, no card flies at that
ZERO_LOOKS = 2
AIM_LOOK = ((0, 0), (0, -25), (0, 25))
# Then to the side it was seen on last and to the other, across only: it walked past her (12-25: 6 aims at one 2-8 m off
# looked 15 degrees to each side and found nothing)
AIM_ASIDE = (95, 190, -95, -190)
# Px of the body of a 珍迹 kibo from the crosshair by its plate: a card at the bottom of its plate came back (12-27)
AIM_NEAR_RARE = (40, 40)
# Locked without its word: at arm's length that is above the picture (4 of those 6 had the rate in every look). Finger
# px up for a look, half of the picture, and how many of them: after 180 px its head was in the picture, not its word
AIM_ABOVE = -90
AIM_ABOVES = 3
# Degrees off the middle on the world HUD from which the first look goes there at once, and seconds that counts
AIM_FROM = 10
AIM_FROM_SECONDS = 10.
AIM_WORD = (640, 275)
# Finger px that turn the view by a degree
AIM_DEGREE = 2.6
# The same for a marker above the picture, and how often
AIM_RISE = -40
AIM_RISES = 4
# Px of a drag on the world HUD that lifts the view for one, and how often on a way
LIFT_VIEW = 80
LIFTS = 2
# Degrees of a lift, 54 for two on the pictures of 12-25; the view stays so on foot. Px of the focal length
LIFT_DEGREES = 27.
VIEW_FOCAL = 623.5
AIM_WORD_REACH = (110, 85)
MARKER_BODY = 680.
SPECIAL_RELEASE_STEPS = 6
# Below this HP the character runs first, twice at most
ESCAPE_HP = 0.3
ESCAPES = 2
# Away from the fight with a special kibo: metres, directions from the kibo that are tried. In calm a card hit at 65 and
# 80 %, in the fight the plate was lost (live 12-23). Below this HP another member comes in, or the team is healed: two
# kibo took a member from 30 % to 4 % in 70 s
WITHDRAW_METRES = 40.
WITHDRAW_TURNS = (0, 90, -90)
# A long way back ends so far from it, out of reach of the own kibo
TRAVEL_METRES = 30.
# One seen for one look only: nothing from this close to its place on the mount, where the marker showed within 96 m,
# and it is not there
CHECK_METRES = 50.
# From the mount: turns until its marker is in the picture, seconds for its figure on the minimap, which a yellow ring
# runs over every second, and degrees from it that are turned at once
RIDE_TURNS = 4
FIGURE_SECONDS = 3.
FIGURE_TURN = 25.
# Px between two looks at its figure on her arrow
FIGURE_SAME = 4.
# So far from the place told from there she gets down: on foot the marker shows from 12 to 35 m. Metres
RIDE_SHORT = 20.
# After a try the others near are looked for from the mount. The picture shows the markers of about 65 degrees: so many
# turns of so many degrees, until as many have a place as showed at one time
SIGHT_TURNS = 5
SIGHT_TURN = 60
# One seen this close to where one was left is that one, metres: the marker counts the height too. The three of 12-26
# stood 51, 60 and 88 m from each other
APART_METRES = 30.
# So many tries in a row at one place, and ways back to it if others were met there
ALL_TRIES = 5
BACK_WAYS = 3
# Looks around from about the same place, she slides 4 m with each ride: metres between two of them, and how many
SAME_METRES = 10.
SAME_LOOKS = 3
# A distance on its marker fits the one before within what she moved and so many metres, and two looks from one place
# tell the same within so many. Looks for one that does
READ_METRES = 12.
READ_SAME = 3.
READ_LOOKS = 4
# Walks at most, each after the first only if the one before brought her this much nearer
CHECK_WAYS = 3
CHECK_NEARER = 10.
# The same for the place on the minimap
MINIMAP_SECONDS = 2
# The HUD after a throw
HUD_SECONDS = 3
REST_HP = 0.5
HEALED_HP = 0.9
# Seconds without the marker after a catch: it was the special one
GONE_SECONDS = 2.5
# That it is gone is told from this far off its place, metres: close by the marker is out by itself
GONE_METRES = 22.
# Metres she goes for that look at least: where it was is only known to a few
GONE_STEP = 4.
# Card colours thrown, best first, by SpecialKibo.Card (never 1000091 幻彩的星结卡, which is not in FAMILIES)
CARD_ORDER = {
    'best': ('gold', 'purple', 'blue', 'green', 'white'),
    'purple': ('purple', 'blue'),
    'blue': ('blue', 'green'),
}
# 珍迹: hits between two looks at the rate, hits at most, one hit that takes this share of its bar ends the hitting,
# and so does a bar this short: a critical hit of the Lv.80 team took 437 of about 9900 HP at Lv.35 (12-22). Levels it
# may be above the team
RARE_HITS = 2
RARE_HITS_MAX = 40
# A 珍迹 kibo that knocked her out KNOCK_OUTS times gets one more round once it is calm: two of a week, no other spot
RARE_ROUNDS = 2
RARE_HIT_SHARE = 0.20
RARE_LOW_SHARE = 0.35
RARE_LEVEL_MARGIN = 5
# Levels it may be below the team to be hit at all, cards only beyond: 35 is what the hit above was worked out for
# (4-11 % of a Lv.45 one, whose HP is an estimate). Nothing tells beforehand what a first hit takes
RARE_LEVEL_BELOW = 35
# Seconds after a tap in which its parts land (0.5-1.3 s, 12-22), then without a change of the bar, and at most
RARE_HIT_SECONDS = 1.5
RARE_SETTLE_SECONDS = 0.6
RARE_SETTLE_LIMIT = 5.
# A mark this close to a place of the data is its kibo, metres
RARE_SPOT_METRES = 60.
# Luma of the letters of its name, and the widest gap between two of them, px
RARE_NAME_WHITE = 130
RARE_NAME_GAP = 6
# The body of a 珍迹 kibo from the icon of its plate, px, and how much lower a plate of twice the size has it. Its plate
# hangs 1 m above its spine, not close over its back as that of the small ones PLATE_BODY is from: 66-93 px as long as
# the plate is no larger than a far one (14 to 7 m), 109 at 1.12, 113 at 1.29 and 163 at 1.48 (12-15 and 12-27)
RARE_BODY = (-22, 80)
RARE_BODY_GROWS = 150
# Metres its plate is taken for, it shows from about 15 on
RARE_PLATE_METRES = 10
# How near it is by the size of its plate: so many metres from the camera at normal size, and the camera so far behind
# her. Below 1.12 the size tells no more. From this size on it is beside or behind her and star-link shows its feet
# or nothing: 22 of 25 aims of 12-28 were empty, its plate was 1.48 to 3.22 large before 11 of them. After an empty
# aim a smaller one is too close already
RARE_CAMERA = (4.9, 3.3)
RARE_CLOSE = (1.25, 1.12)
# She goes so far off then, metres: the way straight away from it, or beside that, over floor she sees with no other
# kibo on it. The least way that is of use, degrees around another plate, how far off the view the way may be, so many
# ways looked at, and how often in one catch: it comes after her. Never farther than RARE_ROAM from where she went first
RARE_STAND = 9.
RARE_STEP_TURNS = (0, 35, -35, 70, -70, 105, -105)
RARE_STEP_LEAST = 4.
RARE_STEP_ASIDE = 25.
RARE_STEP_VIEW = 30.
RARE_STEP_WAYS = 3
RARE_STEPS = 6
RARE_ROAM = 20.
# Seconds for its plate, whose turn may be the marker's, seconds of looks that prove it alone, over which every marker
# and plate has its turn, and px from the middle of what is hit
RARE_PLATE_SECONDS = 6.
RARE_ALONE_SECONDS = 2.
RARE_HIT_REACH = 200
# Metres for a hit after one that reached nothing
RARE_HIT_METRES = 4.
# The level above an HP bar, from its upper left corner, px. That of an elite stands farther right, between two icons
# and the word ELITE
RARE_BAR_LEVEL = (-2, -21, 62, -2)
RARE_BAR_ELITE = (-2, -21, 130, -2)
# Where that level ends, as a share of the full bar from its left end: 0.44-0.48 on bars of 88-184 px
RARE_BAR_FULL = 0.47
# From its HP bar down to its body, px
RARE_BAR_BODY = 45


@dataclass
class RideFix:
    """
    Where it is, told from the mount (special_ride): on foot the marker reaches 35 m only, the figure is out.
    """
    # 'up' or 'down' if it is above or below the picture
    steep: str
    # World bearing of it, metres by the marker, and the bearing of the camera
    bearing: float
    metres: float
    camera: float
    # If it told where it is (_special_at), not only the direction
    told: bool = True


@dataclass
class RareSign:
    """The plate with the name of a 珍迹 kibo, or its HP bar in a fight: a sign as SpecialMarker and SpecialPlate"""
    point: tuple
    body: tuple
    name: str = ''
    side: str = ''
    distance: int = RARE_PLATE_METRES

    # Width of the name, px of a plate of normal size, and the size of this one
    width: int = 0
    scale: float = 1.

    @property
    def place(self):
        """
        Returns:
            tuple[float, float]: About so many metres ahead of her and to the right, below 0 behind her and to the left
        """
        metres = RARE_CAMERA[0] / self.scale
        return metres - RARE_CAMERA[1], metres * (self.point[0] - CROSSHAIR[0]) / VIEW_FOCAL

    @property
    def is_plain(self):
        """If it surely has no 异色 / 闪光 / 星彩 tag: nothing but the name was read, and it is no wider than that"""
        glyphs = len(self.name) * PLATE_GLYPH_PX
        return is_rare_plain(self.name) and glyphs * 0.6 <= self.width <= glyphs + PLATE_GLYPH_PX


def way_left(before, metres_before, here, metres, bearing):
    """
    The way on the map to a kibo, from the distance of its marker on two looks and the way walked between them. The
    marker counts the height too, which is the same on both.

    Args:
        before (tuple[float, float]): Position of the first look
        metres_before (float): Distance of the marker there
        here (tuple[float, float]): Position now
        metres (float): Distance of the marker now
        bearing (float): Of the kibo now, degrees

    Returns:
        float | None: Metres, None if she did not walk towards it far enough to tell
    """
    dx, dy = here[0] - before[0], here[1] - before[1]
    towards = dx * math.sin(math.radians(bearing)) + dy * math.cos(math.radians(bearing))
    if abs(towards) < WAY_METRES:
        return None
    left = (metres_before ** 2 - metres ** 2 - dx ** 2 - dy ** 2) / (2 * towards)
    return min(max(left, 0.), metres) if left > -WAY_METRES else None


def place_by_distances(looks):
    """
    The place of a kibo on the map, whatever its height is, from the distance of its marker at three places or more
    that are not in one line. No direction is needed.

    Args:
        looks (list[tuple[tuple[float, float], float]]): Position and metres of each look, the newest last

    Returns:
        tuple[float, float] | None: World (x, z), None if the places are too close together or in one line, or if it
            moved between the looks
    """
    if len(looks) < 3:
        return None
    (x, z), metres = looks[-1]
    ways = np.array([(px - x, pz - z) for (px, pz), _ in looks[:-1]])
    if np.linalg.svd(ways, compute_uv=False)[-1] < LOOKS_SPREAD:
        return None
    squares = [(way ** 2).sum() - far ** 2 + metres ** 2 for way, (_, far) in zip(ways, looks)]
    dx, dz = np.linalg.lstsq(2 * ways, np.array(squares), rcond=None)[0]
    return (float(x + dx), float(z + dz)) if math.hypot(dx, dz) <= metres + WAY_METRES else None


def kibo_layer(here, there, around, up, known=None):
    """
    The ground a kibo stands on, where the map has layers: a floating island 204 m above the valley (live 12-24: seen
    28 m off from the air above it, then looked for on the valley floor for five minutes).

    Args:
        here (list[float]): Heights of the layers where she stands
        there (list[float]): Those where the kibo is
        around (list[float]): Those within reach of it
        up (float): Metres it is above her
        known (float | None): Her height, if the walk knows it. It tells between layers that fit, no more: after a fall
            it is an old one

    Returns:
        tuple[float | None, float | None, bool]: Height of that ground, None if the layers do not tell it; of the
            ground she stands on, then, None if that may be another one too; if it is out of reach, above or below all
            ground there by more than a star-link reaches, whichever layer she is on
    """
    fits = [(abs(b - a - up), a, b) for a in here for b in there if abs(b - a - up) <= LAYER_FIT]
    if known is not None and any(abs(a - known) <= LAYER_FIT for _, a, _ in fits):
        fits = [fit for fit in fits if abs(fit[1] - known) <= LAYER_FIT]
    if fits:
        _, hers, layer = min(fits)
        if any(abs(b - layer) > LAYER_FIT for _, _, b in fits):
            return None, None, False
        return layer, hers if all(abs(a - hers) <= LAYER_FIT for _, a, _ in fits) else None, False
    floats = bool(here and around) and all(abs(a + up - b) > CATCH_REACH for a in here for b in around)
    return None, None, floats


def layer_room(mesh, place, height, metres):
    """
    A flight gets off as soon as it is near enough, over whatever is below: with 30 m, flown on the mesh, 11 of 18 to
    the kibo of 12-24 ended in the valley 200 m under the edge of its island.

    Args:
        mesh (NavMesh): Of the plane
        place (tuple[float, float]): Where the way goes
        height (float): Of the ground there
        metres (float): Near enough

    Returns:
        float: At most metres, less if there is deep ground within that, LAYER_NEAR at least
    """
    room = LAYER_NEAR
    while room < metres:
        ring = min(room + 2., metres)
        for turn in range(0, 360, 15):
            point = (place[0] + ring * math.sin(math.radians(turn)), place[1] + ring * math.cos(math.radians(turn)))
            ground = [y for t in mesh.candidates(point, radius=0.5) if mesh.contains(t, point)
                      and (y := float(mesh.height(t, point))) <= height + LAYER_DEEP]
            if ground and max(ground) < height - LAYER_DEEP:
                return room
        room = ring
    return metres


def rare_height(plane, position):
    """
    Returns:
        float | None: Height of the place of the 珍迹 kibo of a map next to a position, None if none is near
    """
    points = RARE_SPOTS[plane][3] if plane in RARE_SPOTS else ()
    near = [(math.dist((x, z), position), height) for x, height, z in points]
    return min(near)[1] if near and min(near)[0] <= RARE_SPOT_METRES else None


def is_rare_plain(name):
    """
    Returns:
        bool: If the text is the name of a 珍迹 kibo and nothing else, not 「色星云伊欧」 with a part of a tag
    """
    return bool(name) and any(name in (KiboSpecies.instances[i].cn, KiboSpecies.instances[i].jp) for i in RARE_SPECIES)


def rare_name_width(image, plate):
    """
    Returns:
        int: Width of the name under a plate, px of a plate of normal size: 29-33 for four letters. The scene left of
            it can be as bright, so it ends at the first gap wider than one between letters
    """
    x, y = plate.icon
    dx1, dy1, dx2, dy2 = (int(round(d * plate.scale)) for d in PLATE_NAME_OFFSET)
    name = image[max(y + dy1, 0):y + dy2, max(x + dx1, 0):x + dx2]
    columns = np.flatnonzero((name.min(axis=2) >= RARE_NAME_WHITE).sum(axis=0) >= 2)
    if not len(columns):
        return 0
    gaps = np.flatnonzero(np.diff(columns) > RARE_NAME_GAP * plate.scale)
    return plate_width(int(columns[-1] - columns[gaps[-1] + 1 if len(gaps) else 0] + 1), plate)


def is_rare_part(name):
    """
    Returns:
        bool: If it is the name of a 珍迹 kibo, tagged or not, or a part of it that no other species has: under a lock
            the rate covers the end of the name
    """
    if is_rare_name(name, misread=0):
        return True
    return len(name) >= 3 and {i for i, species in KiboSpecies.instances.items()
                               if name in species.cn or name in species.jp} <= RARE_SPECIES and any(
        name in cn or name in jp for cn, jp in ((KiboSpecies.instances[i].cn, KiboSpecies.instances[i].jp)
                                                for i in RARE_SPECIES))


def bar_share(image, bar):
    """
    HP by the bar over an enemy. Its size changes with the distance, the level above it changes with it.

    Returns:
        float: 0 to 1, 0 if the level is not found
    """
    # Right of the element's icon
    text = image[max(bar.y - 20, 0):max(bar.y - 4, 0), bar.x + 17:bar.x + 110]
    columns = np.flatnonzero((text.min(axis=2) > 170).any(axis=0))
    if not len(columns):
        return 0.
    # Up to the first wide gap: what is bright behind it is the scene
    gaps = np.flatnonzero(np.diff(columns) > 10)
    end = 18 + columns[gaps[0] if len(gaps) else -1]
    return min(bar.w * RARE_BAR_FULL / end, 1.)


def rare_body(plate):
    """
    Args:
        plate (KiboPlate): Of a 珍迹 kibo

    Returns:
        tuple[int, int]: Middle of its body, px
    """
    x, y = plate.icon
    return (x + round(RARE_BODY[0] * plate.scale),
            y + round(RARE_BODY[1] + RARE_BODY_GROWS * (plate.scale - 1)))


def rare_plates(image):
    """
    Returns:
        list[RareSign]: Plates with the name of a 珍迹 kibo, tagged or not
    """
    named = [(plate, plate_name(image, plate)) for plate in guard_plates(image) if has_label(image, plate)]
    return [RareSign(plate.icon, rare_body(plate), name, width=rare_name_width(image, plate), scale=plate.scale)
            for plate, name in named if is_rare_part(name)]


class SpecialSeen(Exception):
    """Ends the walk of special_check(), with the SpecialSight"""


class SpecialKiboCatch(EliteWeaken):
    # No look for the marker on its own walks
    SPECIAL_WATCH = False
    # A lock after a hit is the same kibo again
    CATCH_PACK = False
    # The walks with it, special_check() and special_back()
    _special_checking = False
    # This is the way back
    _special_went_back = True
    # special_check() was where it was seen and saw nothing
    _special_not_there = False
    # Another task is to try it again if this one does not get it
    _special_again = True
    # If the last try ended because the kibo house is full: its place is kept, but for a run with room
    _special_no_room = False
    # Nor is it gone, and no card catches it
    _special_no_more = False
    # If this try counts as a whole one: it read a catch rate, 0 % too, no side locks it, or it ended in an error
    _special_whole = False
    # How the last try ended, a key of special_result(), '' if no card could be thrown
    _special_end = ''
    # The most markers at one time since it began: so many kibo stand here
    _special_most = 0
    # Which one it is as far as it was read, (KiboSpecies id, special_kind())
    _special_who = 0, ''
    # SpecialPlaces.key() of its row, and that row as it was before this try, None for a new one
    _special_row = None
    _special_before = None
    # Key of the row special_back() goes to, and if that one was tried
    _special_goal = None
    _special_goal_tried = False
    # In special_all(): the follower kibo stays away until the last one is done
    _special_all_on = False
    # Rows of those that special_all() tried and left, with their _special_who: the next one is none of them, unless
    # nothing else shows
    _special_tried = {}
    _special_alone = False
    kibo_on_way = ''

    special_name = ''
    special_shot = ''
    # Where it is for the player, in Chinese and English (special_where), None if unknown
    special_place = None
    # Its place by its figure on the minimap, (position, metres) of the last look at its marker, metres it is above her
    _special_icon = None
    _special_seen = ()
    _special_height = 0.
    # Height of the ground it stands on, None if not told. If it is out of reach above all ground there, and where she
    # stood when that was told first
    _special_y = None
    _special_floats = False
    _special_floats_from = None
    _special_seen_saved = False
    # If that is a guess: so far in the direction of its figure on the rim of the minimap
    _special_guess = False
    # The RideFix of the last ride for the approach, False if its marker only told a side
    _special_ridden = None
    # If its marker was farther off than it reaches on foot
    _special_far_off = False
    # Where she stood on the way to it, for a sighting after it was left (special.special_left_again)
    _special_stood = ()
    # The sides it was tried from (special_around), and the first of them
    _special_side = 0
    _special_from = 0.
    # map_camera as it was when the game turned the view, and where she was, see special_view()
    _special_swung = None
    # Degrees the view looks up, None if not known: an aim turned it
    _special_pitch = None
    # The last distance that was believed, and how sure that is: (where she stood, metres, looks)
    _special_read = None
    # Where she looked around last, and how often there
    _special_looked = None, 0
    # Ways to its layer in this catch that did not lead to it, and if its figure was found on her arrow last
    _special_ways = 0
    _special_on_arrow = False
    # Star-link throws at the sign of a special kibo only (special_aim)
    _special_only = False
    # What was done since when, special_step()
    _special_steps = ()
    _special_since = 0.
    # If the view was lifted, by the aim or on the way
    _special_lifted = False
    # Degrees off the middle of the picture its sign was seen last, and when
    _special_aside = 0., 0.
    # It walked past her at arm's length: she stays STAND_METRES off. None once that was no use from any side either
    _special_off = False
    # WorldBoss it may be, None if it stands at the place of none
    _special_elite = None
    # Why the rate was 0 % at the last lock, KiboCatchUI.aim_zero_why
    _special_zero_why = ''
    _special_word = None
    # If only its glow was followed on the last look
    _special_tracked = False
    # If the last aim ended on a lock that could not be told to be its own
    _special_covered = False
    # If it ended so because of another kibo at the crosshair
    _special_other = False
    # The Timer of the whole catch, None for a 珍迹 kibo
    _special_limit = None
    # It is caught or gone, the follower kibo may come out again
    _special_over = False
    # Its level by its plate, no (more) hits at it, the share of its HP after the last one, 0 before the first
    _rare_level = 0
    _rare_hits_over = False
    _rare_share = 0.
    _rare_hits = 0
    # A card or a hit was at it, it fights and has an HP bar for its name. Cards that were used up
    _rare_awake = False
    _rare_cards = 0
    # Where she stood before the first step off it
    _rare_home = None
    # The red X turned the view by a whole circle, no view cone was read since
    _rare_swung = False
    # The share before the last hit, and the most one hit took
    _rare_before = 1.
    _rare_strongest = 0.

    """
    Signs
    """

    def special_look(self, *args, **kwargs):
        if not self.SPECIAL_WATCH:
            # Its own walks stop for none, but what a ride shows is written down
            self.special_ride_look()
        return super().special_look(*args, **kwargs)

    def sign_markers(self):
        """
        Returns:
            list[SpecialMarker]: Markers on this screenshot of what is caught
        """
        if self._rare:
            return rare_markers(self.device.image)
        image = self.device.image
        markers = special_markers(image)
        self._special_most = max(self._special_most, len(markers))
        self.special_ride_look(markers, minimap_special(image) if not markers and is_riding(image) else None)
        return markers

    def signs(self):
        """
        Returns:
            list[SpecialMarker | SpecialPlate | RareSign]: Its markers, else its plates
        """
        image = self.device.image
        return self.sign_markers() or (
            (rare_plates(image) or self.rare_bar_sign()) if self._rare else self.special_heard(special_plates(image)))

    @cached_property
    def special_votes(self):
        """
        Returns:
            NameVotes: All looks at the plate of this one, special_run() begins anew
        """
        return NameVotes(game_lang())

    def special_heard(self, plates):
        """
        Each look at its plate has a vote for its name, see NameVotes. Not with two such plates in the picture: which
        one is its own is not known.

        Args:
            plates (list[SpecialPlate]): As read on one screenshot

        Returns:
            list[SpecialPlate]: `plates`
        """
        if len(plates) == 1:
            self.special_votes.add(plates[0])
        return plates

    @staticmethod
    def special_told(sign):
        """
        Args:
            sign (SpecialMarker | SpecialPlate):

        Returns:
            str: Its name if this one look tells its kind. A plain one has to stand in the middle of its plate: beside
                it is a 异色 or 星彩 one with that word hidden, no 闪光
        """
        name = species_cut(getattr(sign, 'name', ''))
        return name if is_shiny_name(name) or special_kind(name) and sign.aside <= ASIDE else ''

    def special_voted(self):
        """
        Returns:
            tuple[KiboSpecies | None, str]: What all looks together tell, and its name with the word before it, '' if
                that word is not told
        """
        place = self.minimap.plane, self._special_at or self.minimap.position
        return self.special_votes.told(*place)[0], self.special_votes.name(*place)

    """
    Record
    """

    def field_must_leave(self, groups=(), boss=None):
        # Whatever fights on its walks can be the special one: the walk goes on, nothing is hit back. The hits at a
        # 珍迹 kibo (rare_weaken) do not ask
        return True

    def handle_walk_combat(self):
        # Out of the fight at any HP: a walk that ends below FLEE_HP leaves her beside the kibo
        return True if self._special_flees else super().handle_walk_combat()

    def special_frame(self, what, image=None):
        """
        Keep a UID-masked frame, the evidence of what a special kibo looks like. Seconds on a slow computer.

        Args:
            what (str): Goes into the name of the file
            image (np.ndarray): None for the current screenshot

        Returns:
            str: Path, '' if not saved
        """
        from tasks.combat.boss_catch import mask_and_save_boss_screenshot
        return mask_and_save_boss_screenshot(
            self.device.image if image is None else image, prefix=f'special_{what}')

    @cached_property
    def rare_record(self):
        return RareRecord.for_config(self.config)

    @property
    def rare_species(self):
        """
        Returns:
            int: KiboSpecies id of the 珍迹 kibo of this map, 0 without one
        """
        return RARE_SPOTS[self.minimap.plane][0] if self.minimap.plane in RARE_SPOTS else 0

    def special_report(self, status, kind, action, plane=None, end=False, position=None):
        """
        Record (config/<config>.kibo_shiny.json), dashboard, push message.

        Args:
            status (str): 'seen', 'caught', 'left'
            kind (str): Kind or ''
            action (tuple[str, str, str]): What APC did, for the message, see module.notify.text()
            plane (int | None): Map it is somewhere on, None if it is here
            end (bool): If the player is told how it ended, one more message after the one that it was seen
            position (tuple[float, float] | None): World (x, z) of it, None for where she is
        """
        from module.notify import notify_shiny
        from tasks.kibo.shiny import ShinyRecord
        from tasks.map.keywords import MapPlane
        label = f'{KIND_CN[kind]}奇波'
        name = self.special_name
        if not name and status == 'caught' and self.caught_kibo is not None:
            # Its species is known, the word before the name is not
            name = getattr(self.caught_kibo, game_lang())
        if name:
            label += f' {name}'
        position = position or (self.minimap.position if plane is None else None)
        plane = plane or self.minimap.plane
        record = ShinyRecord.for_config(self.config)
        species = 0
        if status == 'caught':
            species = self.caught_kibo.id if self.caught_kibo is not None else self.rare_species if self._rare else 0
        record.add(status, label, plane=plane, position=position, screenshot=self.special_shot, species=species,
                   unread=not name)
        if status == 'caught' and name:
            record.name_seen(label, since=self._special_since, species=species)
        record.save()
        with self.config.batch_set():
            if status == 'caught':
                self.config.KiboShinyCaught.add()
            elif not self._special_seen_saved:
                self.config.KiboShinySeen.add()
                self._special_seen_saved = True
        plane_obj = MapPlane.find(plane) if plane else None
        # The label carries the status: the message of the catch is not a repeat of the one of the sighting
        notify_shiny(self.config, label=label + ('（已抓到）' if status == 'caught' else ''),
                     plane=plane_obj.cn if plane_obj is not None else '', position=position,
                     action=action, screenshot=self.special_shot,
                     result='caught' if status == 'caught' else 'left' if end else '')

    """
    Approach
    """

    def special_step(self, step):
        """
        One step of the way from the first sign to the end, special_end() writes them down in one line.
        """
        self._special_steps = (*self._special_steps, f'{step} {time.time() - self._special_since:.0f}s')

    def special_steps_clear(self, seen):
        self._special_steps, self._special_since = (), time.time()
        self._special_lifted = False
        self.special_step(seen)

    def special_marker(self, seconds=1.2):
        """
        Returns:
            SpecialMarker | None: The best marker within a moment
        """
        for _ in self.loop(timeout=seconds, skip_first=False):
            if not self.is_in_main():
                self.ui_additional()
                continue
            markers = self.sign_markers()
            if markers:
                return markers[0]
        return None

    def special_search(self, ride=False):
        """
        The marker is not in view: look around, then get on the mount, which makes the game search farther (marker.py).

        Args:
            ride (bool): On the mount first, its direction is known and it is too far for the marker (12-24: 16 s of
                looking around at 34 m, the marker showed 3 s after the ride began)

        Returns:
            SpecialMarker | None:
        """
        if self.is_special_hidden():
            # A fight hides it everywhere
            return None
        ridden = ride and self.special_ride_ready()
        if ridden:
            marker = self.special_ride()
            if marker is not None or self._special_icon is not None:
                return marker
        marker = self.special_marker(seconds=FIGHT_HIDES)
        if marker is not None:
            return marker
        for _ in range(3):
            self.special_look_aside(90)
            marker = self.special_sign(seconds=1.2)
            if marker is not None:
                return marker
        if not ridden and self.special_ride_ready():
            return self.special_ride()
        return None

    def mount_set(self, ride):
        rode = self.is_mounted()
        done = super().mount_set(ride)
        if self.is_mounted() != rode:
            self._special_swung, self._special_pitch = (self.map_camera, self.minimap.position), VIEW_PITCH
        return done

    def fly_land(self, *args, **kwargs):
        done = super().fly_land(*args, **kwargs)
        self._special_swung, self._special_pitch = (self.map_camera, self.minimap.position), VIEW_PITCH
        return done

    def map_init(self, *args, **kwargs):
        # A teleport or a revive: neither how the view looks up is known then, nor a distance from there
        self._special_pitch = self._special_read = None
        return super().map_init(*args, **kwargs)

    def special_view(self, arrow=True):
        """
        The game turns the view back behind her when she gets on the mount, gets off it and lands. What was known before
        is wrong then, by all the turns since her last walk (live 12-25: 9 by the turns of eight rides, 208 on the view
        cone, and she flew away from a kibo 71 m off). Her arrow on the minimap tells it then: 6 degrees off the view
        after it stood still, at three rides and three landings of 12-25.

        Args:
            arrow (bool): False if the view was turned by hand since then

        Returns:
            float | None: map_camera, None since then until a walk or the view cone tells it anew
        """
        if self._special_swung is not None and self.map_camera == self._special_swung[0]:
            at, here = self._special_swung[1], self.minimap.position
            # On foot she goes where the stick points, the view stays
            arrow = arrow and (None in (at, here) or distance(at, here) <= SAME_METRES)
            self.map_camera = self.minimap.update_rotation(self.device.image) if arrow else None
        self._special_swung = None
        return self.map_camera

    def special_ride_ready(self):
        """
        Get on the mount, what was known of the view ends with that (special_view).

        Returns:
            bool: If she rides
        """
        ready = not self._rare and not self.is_field_combat() and self.mount_set(True)
        self.special_view()
        return ready

    def special_ride(self, seconds=4):
        """
        Its marker is turned to and its place is fixed before she gets off: at 70 to 79 m she got off, turned to where
        it had been and saw nothing on foot, eight times in 135 s (live 12-25).

        Args:
            seconds (float): For its marker

        Returns:
            SpecialMarker | None: Its marker while she rides, _special_ridden tells where it is; else _special_icon is
                set if its figure is on the minimap

        Pages:
            in: page_main, on the mount
            out: page_main, on foot
        """
        self._special_ridden = None
        marker = self.special_marker(seconds=seconds)
        if marker is None:
            # Its figure on the minimap goes out with the ride
            self.special_figure()
            self.special_here()
            self.special_on_minimap()
        else:
            marker = self.special_ahead(marker)
            self._special_ridden = self.special_ride_fix(marker) or False
        self.ensure_on_foot()
        return marker

    def special_ahead(self, marker):
        """
        Turn until its marker is in the picture, or above or below it.

        Args:
            marker (SpecialMarker):

        Returns:
            SpecialMarker: The last one seen

        Pages:
            in: page_main, on the mount
            out: page_main, on the mount
        """
        last, lifts = 0., 0
        icon = self.special_figure() if marker.side else None
        camera = self.special_camera(self.special_here().camera) if icon is not None else None
        if camera is not None and abs(angle_diff(icon.bearing, camera)) > FIGURE_TURN:
            # At once: one behind her and higher up shows above the picture too
            self.special_look_aside(angle_diff(icon.bearing, camera))
            marker = self.special_marker() or marker
        for _ in range(RIDE_TURNS + LIFTS):
            turn = marker_turn(marker) if marker.side else 0.
            if marker.side == 'up' and not turn and not last and icon is None:
                # Ahead or behind her, from the side it shows which
                turn = 90.
            if marker.side == 'up' and not turn and lifts < LIFTS:
                lifts += 1
                self._special_lifted = True
                self.special_lift_view()
                marker = self.special_marker() or marker
                continue
            if not turn or self.special_below(marker) or abs(turn) > 90 and abs(last) > 90:
                # In the picture, or below her: not behind her
                break
            if turn * last < 0:
                # Turned past it: a marker at the edge tells the side only
                turn = math.copysign(min(abs(turn), abs(last) / 2), turn)
            last = turn
            self.special_look_aside(turn)
            marker = self.special_marker() or marker
        return marker

    def special_figure(self):
        """
        Returns:
            MinimapSpecial | None: Its figure on the minimap within a moment, the screenshot is the one that shows it.
                Only the mount shows it

        Pages:
            in: page_main
        """
        self._special_on_arrow, before = False, None
        for _ in self.loop(timeout=FIGURE_SECONDS, skip_first=False):
            icon = minimap_special(self.device.image, near=True)
            if icon is None and is_riding(self.device.image):
                continue
            if icon is None or icon.similarity >= MINIMAP_SIMILARITY:
                return icon
            # On her arrow: two looks have to tell the same
            if before is not None and distance(before.point, icon.point) <= FIGURE_SAME:
                self._special_on_arrow = True
                return icon
            before = icon
        return None

    def special_ride_fix(self, marker):
        """
        Args:
            marker (SpecialMarker): Of special_ahead()

        Returns:
            RideFix | None: None if it only tells a side

        Pages:
            in: page_main, on the mount
            out: page_main, on the mount
        """
        self.special_figure()
        steep = marker.side if marker.side in ('up', 'down') else ''
        if steep == 'down':
            # Below her, not behind her
            marker = replace(marker, side='')
        # An old place is no fix, this look has to tell one
        known, self._special_at = (self._special_at, self._special_guess), None
        bearing, metres, camera = self.special_locate(marker, steep=steep)
        told = self._special_at is not None
        if camera is None or not told and not steep:
            self._special_at, self._special_guess = known
            if camera is None or marker.side:
                logger.info(f'Special kibo: {marker} does not come into the picture')
                return None
        return RideFix(steep, bearing, metres, camera, told)

    def special_ride_from_here(self, fix):
        """
        Args:
            fix (RideFix): Told a moment ago, she slid on since

        Returns:
            tuple[float, float, float]: As special_locate(), from where she got off

        Pages:
            in: page_main, on foot
        """
        self.special_here()
        here, at = self.minimap.position, self._special_at
        if not fix.told or None in (here, at) or distance(here, at) <= 1:
            return fix.bearing, fix.metres, fix.camera
        return (math.degrees(math.atan2(at[0] - here[0], at[1] - here[1])) % 360,
                math.hypot(distance(here, at), self._special_height), fix.camera)

    def special_stands(self):
        """
        Returns:
            tuple: Where she stood on the way to it, () if it was left for what the player set
        """
        return self._special_stood if self._special_again else ()

    def special_found(self):
        """
        Returns:
            tuple[float, float] | None: Where it stood last, None if only its direction is known
        """
        return None if self._special_guess else self._special_at

    def special_check(self, sight):
        """
        A sign seen for one look only: look from the mount here, then on the way to its place, until it shows again or
        CHECK_METRES from there nothing does.

        Args:
            sight (SpecialSight): What was seen

        Returns:
            SpecialSight | None: Seen again, None if not

        Pages:
            in: page_main
            out: page_main, on foot
        """
        logger.hr('Special kibo, seen once', level=2)
        self._special_icon = None
        place, again = sight.about, None
        # Only a message: its marker again is enough, she does not go near
        ways = CHECK_WAYS if self.special_reactions() != {'notify'} else 0
        self._special_not_there = hidden = False
        before = far = math.inf
        for way in range(ways + 1):
            self.special_way_begin(place)
            if self.is_special_hidden():
                why, hidden = 'a fight hides it', True
                break
            again = self.special_check_look()
            here = self.minimap.position
            far = distance(here, place) if None not in (here, place) else math.inf
            why = f'{far:.0f} m from its place' if far < math.inf else 'its place is not known'
            if again is None and self.is_special_hidden():
                # One that began while she looked, by the kibo itself it may be (12-26 07:10:23, a 星彩 elite taken for
                # gone): nothing that is not seen now is gone
                why, hidden = f'a fight hides it, {why}', True
                break
            if again is not None or far <= CHECK_METRES or far == math.inf or way == ways:
                break
            if before - far < CHECK_NEARER:
                why += ', no way closer'
                break
            before = far
            logger.info(f'Special kibo: not seen from here, on to ({place[0]:.0f}, {place[1]:.0f}), {far:.0f} m')
            self.SPECIAL_WATCH = self._special_checking = True
            try:
                self.kibo_goto(self.minimap.plane, place, threshold=CHECK_METRES, allow_teleport=False)
            except SpecialSeen as e:
                again = e.args[0]
                break
            finally:
                self.SPECIAL_WATCH = self._special_checking = False
            if self.special_once is not None:
                # For one look once more: nearer, or ahead now
                place, self.special_once = self.special_once.about or place, None
                before = math.inf
        self.ensure_on_foot()
        self._special_not_there = again is None and not hidden and far <= CHECK_METRES
        if self._special_goal is None:
            # special_back() does that for its ways
            self.special_follower_back(over=again is None and not hidden)
        if again is not None:
            logger.warning(f'Special kibo: seen again, {again.marker or "on the minimap"}, at {again.position}')
        else:
            logger.warning(f'Special kibo: not seen again from the mount, {why}, the task goes on')
        return again

    def special_back(self, row):
        """
        Back to a special kibo that an earlier run saw and did not get, on any map. Others that are met on the way are
        tried too, but its own place is looked at in any case (12-26 05:42: a 闪光猪古力 was caught 51 m from the place
        of a 星彩苗鸡, and nobody went on to that one).

        Args:
            row (dict): Its place, of SpecialPlaces

        Returns:
            str: As special_run()

        Pages:
            in: Any
            out: page_main, on foot
        """
        logger.hr('Special kibo, back to it', level=1)
        plane, place = row['plane'], (row['x'], row['z'])
        self._special_goal, self._special_goal_tried = SpecialPlaces.key(row), False
        # Before the way: one that ends in an error is a try too
        self.special_goal_update(SpecialPlaces.count)
        special_left_forget(plane, place)
        for _ in range(BACK_WAYS):
            sight = self.special_back_way(row)
            if sight is None and self.minimap.plane == plane and self._special_not_there:
                logger.warning(f'Special kibo: not at its place any more, {place}')
                self.special_goal_update(None)
                self.special_follower_back(over=True)
                return 'gone'
            if sight is None:
                self.special_goal_update(SpecialPlaces.nothing_told)
                self.special_follower_back(over=False)
                return 'left'
            result = self.special_all(sight)
            if self._special_goal_tried or SpecialPlaces.for_config(self.config).find(self._special_goal) is None:
                return result
            if self._special_end in ENDS_ALL:
                break
            logger.info(f'Special kibo: that was another one, on to {place}')
        # Nobody looked for this one
        self.special_goal_update(SpecialPlaces.no_try)
        return 'left'

    def special_goal_update(self, change):
        """
        Args:
            change (callable | None): change(row) for the row special_back() goes to, None to remove it
        """
        places = SpecialPlaces.for_config(self.config)
        row = places.find(self._special_goal)
        if row is None:
            return
        if change is None:
            places.remove(row)
        else:
            change(row)
        places.save()

    def special_back_way(self, row):
        """
        Args:
            row (dict): Of SpecialPlaces

        Returns:
            SpecialSight | None: Of it, or of another one on the way. _special_not_there if she was at its place and
                nothing but those left a moment ago showed

        Pages:
            in: Any
            out: page_main, on foot after a look
        """
        plane, place = row['plane'], (row['x'], row['z'])
        self._special_not_there = False
        self.special_way_begin(place)
        self.SPECIAL_WATCH = self._special_checking = True
        try:
            near, teleport = self.special_layer_start(plane, place, row.get('y'), CHECK_METRES)
            # Over deep ground its marker shows from the air already: she would get off there, below it
            self.SPECIAL_WATCH = self._special_checking = near >= CHECK_METRES
            arrived = self.kibo_goto(plane, place, threshold=near, height=row.get('y'), allow_teleport=teleport)
            here = self.minimap.position if self.minimap.plane == plane else None
            if not arrived and row.get('y') is not None and (here is None or distance(here, place) > CHECK_METRES):
                # No way to that layer: from another one of this map it may show
                self.SPECIAL_WATCH = self._special_checking = True
                self.kibo_goto(plane, place, threshold=CHECK_METRES)
        except SpecialSeen as e:
            return e.args[0]
        finally:
            self.SPECIAL_WATCH = self._special_checking = False
        if self.minimap.plane != plane:
            return None
        sight = self.special_check(SpecialSight(
            marker=None, plane=plane, here=self.minimap.position, camera=None, on_minimap=place))
        if sight is None or not sight.left:
            return sight
        # That may be one that was left near it
        others, here = self.special_others(), self.minimap.position
        self._special_not_there = others == [] and here is not None and distance(here, place) <= CHECK_METRES
        return others[0] if others else None

    def special_check_look(self):
        """
        Returns:
            SpecialSight | None: Its marker, turned to, or its figure on the minimap, within a moment on the mount. On
                foot, where the mount does not come, the marker reaches 35 m

        Pages:
            in: page_main
            out: page_main, on the mount
        """
        if self.is_special_hidden():
            return None
        self.special_ride_ready()
        marker = self.special_marker(seconds=FIGHT_HIDES)
        self.special_here()
        if marker is None:
            # Close to it only the minimap shows it (live 12-25: 8 m from it and 22 m below it, "gone")
            icon = self.special_figure()
            return None if icon is None else self.special_sight_of(icon, on_minimap=True)
        sight = self.special_sight_of(marker)
        if sight.on_minimap is not None and not sight.on_rim:
            return sight
        # At the edge it tells the side only, ahead its place
        marker = self.special_ahead(marker)
        self.special_here()
        return self.special_sight_of(marker)

    def handle_special_marker(self):
        if self._special_checking:
            # The walk of special_check() ends as soon as the marker is confirmed
            raise SpecialSeen(self.special_sight)
        return super().handle_special_marker()

    def is_special_once(self):
        # Seen for one look on the walk of special_check(): that goes on to it, the walk does not stop
        return not self._special_checking and super().is_special_once()

    def is_rare_kibo(self):
        return not self._special_checking and super().is_rare_kibo()

    def special_look_aside(self, turn):
        """
        Turn the camera, and remember where it looks now.

        Returns:
            bool: If it is known to look there. A side that was only ordered was not looked at
        """
        known = self.special_view()
        turn, seen = self.joystick.camera_turn_rest(turn)
        self._special_aside = self._special_aside[0] - turn, self._special_aside[1]
        if known is not None:
            self.map_camera = (known + turn) % 360
        return seen

    def special_lift_view(self, lifts=1.):
        """
        Args:
            lifts (float): How far, negative to lower it
        """
        way = round(LIFT_VIEW * lifts)
        start, steps = 260 + max(way, 0), 4 * math.ceil(abs(lifts))
        builder = TouchBuilder(self.device, contact=2)
        builder.down(640, start).commit().wait(30)
        for step in range(1, steps + 1):
            builder.move(640, start - way * step // steps).commit().wait(20)
        builder.wait(60).up().commit().send()
        if self._special_pitch is not None:
            pitch = self._special_pitch + LIFT_DEGREES * lifts
            # Where the game stops it is not known
            self._special_pitch = pitch if pitch <= VIEW_PITCH + LIFT_DEGREES * (LIFTS + .5) else None
        # Looked at while it still turns, the marker would be above the picture once more
        for _ in self.loop(timeout=TURN_SECONDS):
            pass

    def special_camera(self, camera):
        """
        The view cone may be read the wrong way round (live 12-23: 1 where the turns had led to 167, it walked away from
        a kibo 32 m off), for seconds: more readings of it tell nothing. The turns do, on foot they were 6 degrees off
        after 476 (12-23), from the walk or the ride before them on.

        Args:
            camera (float | None): As the view cone tells it

        Returns:
            float | None: The bearing of the camera
        """
        known = self.special_view()
        if self._rare_swung and camera is not None:
            self._rare_swung = False
            logger.info(f'珍迹 kibo: view cone {camera} after the red X, by the turns {known}')
        if camera is None or (known is not None and abs(angle_diff(camera, known)) > 90):
            logger.info(f'Special kibo: view cone {camera}, by the turns {known}')
            return known
        self.map_camera = camera
        return camera

    def special_here(self):
        """
        Where she is. Star-link mode and the ride hide the minimap for longer than her place is kept, and a place found
        anew counts from the second look on (live JP 12-23: "no way closer" at 14 m, and left with its figure on the
        minimap).

        Returns:
            MinimapResult: Of the last look
        """
        result = self.minimap.update(self.device.image)
        if self.minimap.position is None:
            self.special_step('place looked for')
            # A new picture: the same one twice confirms nothing
            for _ in self.loop(timeout=MINIMAP_SECONDS, skip_first=False):
                result = self.minimap.update(self.device.image)
                if self.minimap.position is not None:
                    break
        return result

    def special_on_minimap(self):
        """
        Its figure on the minimap: the direction without the camera, and the place on the map, whatever its height is.

        Returns:
            MinimapSpecial | None: _special_at is set if she is on the map
        """
        icon = None if self._rare else minimap_special(self.device.image, near=self._special_on_arrow)
        if icon is None:
            return None
        here = self.minimap.position
        place = star_world(self.minimap, icon)
        if here is not None and place is not None:
            if icon.on_rim:
                angle = math.radians(icon.bearing)
                place = here[0] + RIM_METRES * math.sin(angle), here[1] + RIM_METRES * math.cos(angle)
            # On the rim it may be farther: a direction, no place
            self._special_at = None if icon.on_rim else place
            self._special_guess = False
            self._special_icon = place
        return icon

    def special_escape(self):
        """
        Low HP, or knocked out again and again: run back, nothing is hit
        """
        logger.warning(f'Special kibo: run away from it, HP {self.hp_ratio():.0%}')
        self.field_kibo_away()
        self.field_retreat()

    def special_hands_on(self):
        """
        A touch of the stick keeps native auto battle off: it takes over ~30 s after the last input, and would hit it.
        """
        if self.is_auto_fighting():
            self.joystick_hold(dx=0, dy=40, duration=0.1)

    def special_calm(self, limit=CALM_LIMIT):
        """
        Out of its reach, nothing pressed but the stick to end native auto battle.

        Args:
            limit (float): Seconds

        Returns:
            bool: If the fight ended
        """
        quiet = Timer(CALM_SECONDS, count=3).start()
        for _ in self.loop(timeout=limit, skip_first=False):
            if not self.is_in_main():
                self.ui_additional()
                continue
            if self.is_special_hidden():
                quiet.reset()
                self.special_hands_on()
            elif quiet.reached():
                return True
        logger.warning('Special kibo: the fight does not end')
        return False

    def special_face(self):
        """
        Turn the camera until the kibo is ahead, for its direction (special_place). On the ellipse the marker only
        tells the side.
        """
        for _ in range(5):
            marker = self.special_marker()
            if marker is None:
                return
            turn = marker_turn(marker) if marker.side else 0.
            if not turn:
                camera = self.special_camera(self.minimap.update(self.device.image).camera)
                if camera is not None:
                    self.special_place = special_where(marker.distance, marker_bearing(marker, camera),
                                                       high=marker.side == 'up')
                return
            self.special_look_aside(turn)

    def special_sign(self, seconds=1.2):
        """
        Returns:
            SpecialMarker | SpecialPlate | None: The best marker within a moment, else its plate: close by and in a
                fight the word SPECIAL above its name takes the place of the marker
        """
        for _ in self.loop(timeout=seconds, skip_first=False):
            if not self.is_in_main():
                self.ui_additional()
                continue
            signs = self.signs()
            if signs:
                sign = min(signs, key=lambda sign: bool(sign.side))
                self._special_aside = math.degrees(math.atan2(sign.point[0] - CROSSHAIR[0], VIEW_FOCAL)), time.time()
                if sign.side:
                    self._special_aside = 0., 0.
                return sign
        return None

    def special_below(self, marker):
        """
        A marker at the lower edge is behind her, or below. Its distance counts the height too, the map does not: the
        minimap shows on the mount how far it is there, else it is as far as the marker shows at most.

        Args:
            marker (SpecialMarker | SpecialPlate):

        Returns:
            float: Metres it is below her, 0 if it may be behind her
        """
        if self._rare or marker.side != 'down' or not marker.distance:
            return 0.
        image, here = self.device.image, self.minimap.position
        icon = minimap_special(image)
        place = star_world(self.minimap, icon) if icon is not None and not icon.on_rim else None
        if place is not None and here is not None:
            way = distance(here, place)
        else:
            way = MARKER_RANGE_RIDE if is_riding(image) else MARKER_RANGE
        height = math.sqrt(max(marker.distance ** 2 - way ** 2, 0.))
        return height if height > max(BELOW_SHARE * way, HEIGHT_METRES) else 0.

    def special_there(self, metres, bearing, high):
        """
        Where it is, for the player.
        """
        self.special_place = special_where(metres, bearing, high=high, height=self._special_height)

    def special_locate(self, sign, steep=''):
        """
        Remember where it stands (_special_at), from a sign on screen.

        Args:
            sign (SpecialMarker | SpecialPlate):
            steep (str): 'up' or 'down' if it is above or below the picture: its distance is mostly height

        Returns:
            tuple[float, float, float | None]: Its bearing, metres, and the camera's, None if the camera is unreadable
        """
        result = self.special_here()
        here, camera = result.position or self.minimap.position, self.special_camera(result.camera)
        if camera is None:
            return 0., 0., None
        # First: a second look at the distance is another picture, the ring may be over the figure there
        icon = self.special_on_minimap()
        sign = self.special_distance(sign, here)
        bearing, metres = marker_bearing(sign, camera), sign.distance or CATCH_METRES * 2
        self._special_height = 0.
        ray = None if steep else self.special_ray(sign)
        if icon is not None:
            if abs(angle_diff(icon.bearing, bearing)) > 45:
                logger.info(f'Special kibo: {bearing:.0f} by its marker, {icon.bearing:.0f} on the minimap')
            bearing = icon.bearing
        if here is None or (icon is None and not steep and sign.side and marker_turn(sign)):
            return bearing, metres, camera
        rim = icon is not None and icon.on_rim
        if rim and sign.distance:
            # Farther than the minimap shows: so far in its direction, at most. High above or far below it is nearer
            far = min(metres, RIM_METRES) if steep else metres
            self._special_at = (here[0] + far * math.sin(math.radians(bearing)),
                                here[1] + far * math.cos(math.radians(bearing)))
            self._special_guess = True
        place = self._special_at if icon is not None and not rim else None
        if icon is None and sign.distance:
            self._special_seen = [*self._special_seen[-LOOKS_KEPT:], (here, metres)]
            place = place_by_distances(self._special_seen)
            if place is not None and distance(here, place) > 1:
                bearing = math.degrees(math.atan2(place[0] - here[0], place[1] - here[1])) % 360
            if place is None and ray:
                bearing, flat = (camera + ray[0]) % 360, metres * math.cos(math.radians(ray[1]))
                place = (here[0] + flat * math.sin(math.radians(bearing)),
                         here[1] + flat * math.cos(math.radians(bearing)))
            way = way_left(*self._special_seen[-2], here, metres, bearing) \
                if place is None and not steep and len(self._special_seen) > 1 else None
            if way is not None:
                place = (here[0] + way * math.sin(math.radians(bearing)),
                         here[1] + way * math.cos(math.radians(bearing)))
        if place is not None and sign.distance and distance(here, place) <= sign.distance:
            # The marker counts the height, the map does not
            height = math.sqrt(sign.distance ** 2 - distance(here, place) ** 2)
            # Below the crosshair of a lifted view it may be above her too
            sure = ray or steep or sign.side or not self._special_lifted or sign.point[1] < CROSSHAIR[1]
            if height >= HEIGHT_METRES and sure:
                above = ray[1] > 0 if ray else (
                    (steep or sign.side) == 'up' or (not steep and sign.point[1] < CROSSHAIR[1]))
                self._special_height = height if above else -height
        if steep and place is None and not rim:
            self._special_at = None
            up = sign.distance if steep == 'up' else -sign.distance
            layer = self.special_layer(here, here, up, radius=REACH_RADIUS)[0] if abs(up) > TRAVEL_METRES else None
            if layer is not None:
                # About straight above or below her on another layer of the map: where on it is told there
                self._special_at, self._special_guess = here, True
                self._special_height, self._special_y = up, layer
        elif place is None and icon is None and sign.distance:
            place = (here[0] + sign.distance * math.sin(math.radians(bearing)),
                     here[1] + sign.distance * math.cos(math.radians(bearing)))
        if place is not None:
            self._special_at, self._special_guess = place, False
            if sign.distance:
                self._special_y, floats = self.special_layer(here, place, self._special_height)
                self.special_out_of_reach(here, floats)
        self.special_elite_told()
        return bearing, metres, camera

    def special_ray(self, sign):
        """
        One look at its marker in the picture tells its direction and how high it is: from eight places round the same
        kibo, 10 to 78 m off and with it 14 m below to 28 m above her (12-25), all told a place within 8 m of it.

        Args:
            sign (SpecialMarker | SpecialPlate):

        Returns:
            tuple[float, float] | None: Degrees to the side of the camera's bearing, and above the horizon. None if it
                is not in the picture, or not known how high the view looks
        """
        if self._special_pitch is None or not isinstance(sign, SpecialMarker) or sign.side or not sign.distance:
            return None
        pitch = math.radians(self._special_pitch)
        x, y = (sign.point[0] - 640) / VIEW_FOCAL, (360 - sign.point[1]) / VIEW_FOCAL
        ahead, up = math.cos(pitch) - y * math.sin(pitch), y * math.cos(pitch) + math.sin(pitch)
        return math.degrees(math.atan2(x, ahead)), math.degrees(math.atan2(up, math.hypot(x, ahead)))

    def special_distance(self, sign, here):
        """
        Its distance may be misread, a digit is lost or one too many: 850, 9 and 2 m between 81 and 92 (live 12-25),
        801 at 10 m. It does not jump, she has not moved.

        Args:
            sign (SpecialMarker | SpecialPlate):
            here (tuple[float, float] | None): Where she is

        Returns:
            SpecialMarker | SpecialPlate: With the distance that fits the one before within some looks, with that one if
                none does. The first one of all counts from the second look on. 0 if it is none a marker tells
        """
        if here is None or not isinstance(sign, SpecialMarker) or not sign.distance:
            return sign
        at, metres, looks = self._special_read or (here, sign.distance, 0)
        way, first, again = distance(here, at), sign, False
        slack = way + READ_METRES if looks else READ_SAME
        for look in range(READ_LOOKS):
            if look:
                self.device.screenshot()
                new = self.special_marker()
                if new is None or not new.distance:
                    # Not seen or not read, that does not confirm the one before
                    continue
                sign, again = new, True
            if sign.distance <= MARKER_FAR and abs(sign.distance - metres) <= slack and (looks or again):
                self._special_read = here, sign.distance, looks + 1
                return sign
            if not looks:
                metres = sign.distance
        logger.info(f'Special kibo: {first.distance} m on its marker, {metres} m from {way:.0f} m off before')
        if way <= READ_METRES and (looks > 1 or looks and not again):
            # The next ones may be right, against so many before
            self._special_read = at, metres, min(looks, READ_LOOKS) - (first.distance <= MARKER_FAR)
            return replace(first, distance=metres)
        far = sign.distance > MARKER_FAR
        self._special_read = (here, sign.distance, 1) if again and not far else None
        return replace(sign, distance=0) if far else sign

    def special_out_of_reach(self, here, floats):
        """
        Its height comes from its distance and its place, and the place may be wrong: told from two places only.
        """
        first = self._special_floats_from if floats else None
        self._special_floats = first is not None and (self._special_floats or distance(first, here) >= WAY_METRES)
        self._special_floats_from = (first or here) if floats else None

    def special_layer(self, here, place, up, radius=LAYER_RADIUS):
        """
        Args:
            here (tuple[float, float]): Where she stands
            place (tuple[float, float]): Where the kibo is
            up (float): Metres it is above her
            radius (float): Of its place

        Returns:
            tuple[float | None, bool]: Height of the ground the kibo stands on and if it is out of reach, as
                kibo_layer(). Unknown in the air. The way there starts on the layer it tells for her
        """
        mesh = getattr(self.nav_walk(), 'mesh', None)
        if mesh is None or mesh.vertex_y is None or self.is_flying():
            return None, False

        def layers(point, radius):
            return [float(mesh.height(t, point)) for t in mesh.candidates(point, radius=radius)]

        known = self.nav_height_here(here)
        layer, hers, floats = kibo_layer(
            layers(here, LAYER_RADIUS / 2), layers(place, radius), layers(place, REACH_RADIUS), up, known=known)
        if hers is not None and abs(up) >= HEIGHT_METRES and (known is None or abs(hers - known) > LAYER_FIT):
            self.nav_height_set(hers, here)
        return layer, floats

    def special_up(self, here, metres, steep):
        """
        Its height, where its marker told the metres and only its figure on the minimap the place (_special_at).

        Args:
            here (tuple[float, float]): Where she stands
            metres (float): By its marker
            steep (str): 'up' or 'down'
        """
        height = math.sqrt(max(metres ** 2 - distance(here, self._special_at) ** 2, 0.))
        self._special_height = 0. if height < HEIGHT_METRES else height if steep == 'up' else -height
        self._special_y, floats = self.special_layer(here, self._special_at, self._special_height)
        self.special_out_of_reach(here, floats)

    def special_below_it(self, plane, here, place, height):
        """
        Args:
            plane (int): The map
            here (tuple[float, float]): Where she stands
            place (tuple[float, float]): Where the kibo is
            height (float): Of the ground there

        Returns:
            bool: If she may stand under or beside that ground: a short flight ends at the stone below it or on a ledge
                (live 12-25: 12 m below the deck of a bridge, "arrived")
        """
        mesh = getattr(self.nav_walk(plane), 'mesh', None)
        if mesh is None or distance(here, place) > TRAVEL_METRES:
            return False
        known = self.nav_height_here(here)
        lowest = [known] if known is not None else [
            float(mesh.height(t, here)) for t in mesh.candidates(here, radius=LAYER_HERS)]
        return bool(lowest) and min(lowest) < height - HEIGHT_METRES

    def special_layer_start(self, plane, place, height, metres, teleport=True):
        """
        The start of a way to the ground a special kibo stands on. If it ends close to the kibo, the teleport is made
        here: it brings out the own kibo, which is put away before the way goes on.

        Args:
            plane (int): Its map
            place (tuple[float, float]):
            height (float | None): Of that ground, None if not known
            metres (float): Near enough for this way
            teleport (bool): If it may start with one

        Returns:
            tuple[float, bool]: `threshold` and `allow_teleport` for the way
        """
        mesh = getattr(self.nav_walk(plane), 'mesh', None) if height is not None else None
        near = metres if mesh is None else layer_room(mesh, place, height, metres)
        if near >= metres or not teleport:
            return near, teleport
        logger.info(f'Special kibo: deep ground round its place, the way ends within {near:.0f} m')
        here = self.world_position(toward=(plane, place))
        here = here[1] if here is not None and here[0].id == plane else None
        # From a landing it is flown to from above
        start = self.world_start(plane, place, here, radius=near, height=height,
                                 landing=here is not None and self.special_below_it(plane, here, place, height))
        if start is not None and start.kind == 'teleport':
            self.special_follower_away()
        return near, start is None

    def special_front(self):
        """
        Turn until its sign is in the picture: in star-link mode a look takes 3 s and more, and shows less (12-24: twice
        started with the kibo beside the picture, 26 and 42 s without a throw).

        Returns:
            SpecialMarker | SpecialPlate | None: Its sign, None if there is none in front and to both sides
        """
        sign = self.special_sign()
        last = 0.
        for _ in range(FRONT_TURNS):
            turn = marker_turn(sign) if sign is not None and sign.side else 0.
            if not turn:
                break
            if turn * last < 0:
                # Turned past it: a marker at the edge tells the side only
                turn = math.copysign(min(abs(turn), abs(last) / 2), turn)
            last = turn
            self.special_look_aside(turn)
            sign = self.special_sign()
        if sign is not None:
            return sign
        # The marker goes out close by: it is beside her, or hidden
        for turn in FRONT_LOOKS:
            self.special_look_aside(turn)
            sign = self.special_sign()
            if sign is not None:
                return sign
        self.special_look_aside(-sum(FRONT_LOOKS))
        return None

    def special_turn(self):
        """
        Turn to where it was seen last.
        """
        here = self.minimap.position
        if self._special_at is not None and here is not None and distance(here, self._special_at) > 1:
            self.camera_set(math.degrees(math.atan2(self._special_at[0] - here[0], self._special_at[1] - here[1])),
                            threshold=10)
            self._special_aside = 0., 0.

    def special_far(self, sign):
        """
        Args:
            sign (SpecialMarker | SpecialPlate):

        Returns:
            bool: If no star-link is tried at this distance. A 珍迹 kibo is walked to by its place on the map
        """
        return not self._rare and sign.distance > CATCH_REACH

    def special_farther(self, sign):
        """
        Args:
            sign (SpecialMarker | SpecialPlate | RareSign):

        Returns:
            bool: If she goes on to it. A 珍迹 one gets no card by its marker: 12-28 the lock was on another kibo, the
                marker 25 m off
        """
        if self._rare:
            return isinstance(sign, SpecialMarker) and sign.distance > CATCH_METRES
        return self.special_far(sign)

    def special_too_far(self):
        """
        Returns:
            bool: If its marker on this screenshot tells it is out of reach. Close by the marker goes out and the plate
                shows, a marker far off is another one's then
        """
        markers = self.sign_markers()
        if not markers or not all(self.special_far(marker) for marker in markers) \
                or special_plates(self.device.image):
            return False
        logger.info(f'Special kibo: {markers[0].distance} m off, too far for star-link')
        return True

    def special_metres(self):
        """
        Returns:
            float: To where it was seen last, inf if unknown
        """
        here = self.minimap.position
        if self._special_at is None or here is None:
            return math.inf
        return distance(here, self._special_at)

    def special_elite_told(self):
        """
        At the place of an elite it may be that one, a 星彩 one stood there on 12-26. An elite attacks who comes within
        10 m, and then its fight hides the marker and the own team is hit: it is looked at and thrown at from
        STAND_METRES off its place, for all of this try. Its place is known better than a marker tells it.
        """
        elite = None if self._rare else elite_at(self.minimap.plane, self._special_at)
        if elite is None:
            return
        if self._special_elite is None:
            logger.info(f'Special kibo: at the place of the elite {elite.cn}, from {STAND_METRES:.0f} m off')
            self.special_step('elite, from outside')
        self._special_elite, self._special_off = elite, True
        self._special_at = self._special_to = tuple(elite.position)

    def is_special_elite(self):
        """
        Returns:
            bool: If it is the elite itself as far as is known, not another kibo beside it
        """
        elite = self._special_elite
        return elite is not None and bool(elite.pet) and not is_other(
            {'species': elite.pet, 'kind': ''}, species=self._special_who[0])

    def special_near_enough(self):
        """
        Returns:
            float: Metres she walks up to where it was seen last, without a sign of it. Not close to one she stands off
        """
        return STAND_METRES if self._special_off else CATCH_METRES

    def special_around(self):
        """
        A rock or a bush is between: the kibo is locked from another side of it. The sides are gone through over the
        whole catch, the next one with each call. A 珍迹 one goes elsewhere once a card has reached it, and close by it
        has no marker: a look all round before each way if no sign of it is in view (12-27: five ways round the place it
        had left, 3.5 minutes).

        Returns:
            SpecialMarker | SpecialPlate | None: Its sign from there

        Pages:
            in: page_main
            out: page_main, on foot
        """
        while self._special_at is not None and self._special_side < len(AROUND_TURNS):
            # With a sign in view something is between: that is no reason to look elsewhere
            sign = self.rare_look_round() if self._rare and self.special_sign() is None else None
            if sign is not None:
                return sign
            here = self.minimap.position
            if here is None:
                return None
            if self._special_side == 0:
                self._special_from = math.atan2(here[0] - self._special_at[0], here[1] - self._special_at[1])
            angle = self._special_from + math.radians(AROUND_TURNS[self._special_side])
            self._special_side += 1
            metres = STAND_METRES if self._special_off else AROUND_METRES
            spot = self._special_at[0] + metres * math.sin(angle), self._special_at[1] + metres * math.cos(angle)
            logger.info(f'Special kibo, from another side: ({spot[0]:.0f}, {spot[1]:.0f})')
            if self._rare:
                # Not a way of 100 m round a fence for a side 8 m off
                self.goto(Waypoint(spot, threshold=3., blocked_threshold=6., timeout=AROUND_SECONDS))
            else:
                self.world_goto(self.minimap.plane, spot, threshold=3., allow_teleport=False)
            self.ensure_on_foot()
            self.special_turn()
            sign = self.special_sign()
            if sign is not None:
                self.special_locate(sign)
                return sign
        if self._special_off and self._special_elite is None and self._special_side >= len(AROUND_TURNS):
            # Not from any side of the far places: close to it again, and not off a second time
            self._special_off = None
        return None

    def special_approach(self, position=None, around=False):
        """
        Walk to the kibo until it is close and in the middle of the screen.

        Args:
            position (tuple[float, float] | None): Where it was estimated to be
            around (bool): It could not be locked from here: from another side

        Returns:
            SpecialMarker | SpecialPlate | None: Its sign, None if it is not here (any more) or there is no way to it

        Pages:
            in: page_main
            out: page_main, on foot
        """
        self.ensure_on_foot()
        # A revive or a teleport brings it out, and it would hit the kibo
        self.special_follower_away()
        if position is not None:
            self._special_at = position
            self.special_elite_told()
        if around:
            sign = self.special_around()
            if sign is not None and not self.special_farther(sign):
                return sign
        nearest = math.inf
        blocked = turns = lifts = sinks = 0
        # Farther than the marker reaches her on foot: looked for from the mount first
        ride, self._special_far_off = self._special_far_off, False
        last = 0.
        behind = False
        sides = set()
        placed = risen = backed = False
        gone_to = self._special_at is None
        travelled = layered = False
        steep = ''
        cross = 0
        self._special_seen = []
        for _ in range(APPROACH_STEPS + APPROACH_TURNS + LIFTS + 2 + len(CROSS_TURNS) * (STEEP_TURNS + 1)):
            if self._special_limit is not None and self._special_limit.reached():
                return None
            if not self.is_in_main():
                for _ in self.loop(timeout=self.NAV_COVERED * 2):
                    if self.is_in_main() or self.nav_uncover():
                        break
            if self.minimap.position is not None:
                self._special_stood = (*self._special_stood, tuple(self.minimap.position))
            ridden = None
            marker = self.special_sign()
            if marker is None and self.special_metres() <= (STAND_REACH if self._special_off else CLOSE_METRES):
                # So close the marker is gone, its plate is off screen or behind something
                self.special_turn()
                marker = self.special_sign()
                if marker is None and self._special_guess:
                    # It is farther on in that direction, not behind a rock here (12-24: five sides of an empty place,
                    # 130 s, the kibo 40 m on). The search below finds its marker or its figure on the minimap
                    logger.info('Special kibo: only its direction was known, not here')
                    self._special_at, self._special_guess = None, False
                    gone_to = ride = True
                    continue
                marker = marker or self.special_around()
                if marker is None or not self.special_farther(marker):
                    return marker
                # It was thought to be here, its marker tells it is not: on to it
                logger.info(f'Special kibo: not here, {marker.distance} m off')
            if marker is None:
                if not gone_to and self._special_at is not None and (
                        position is not None or self.special_metres() > CATCH_REACH):
                    # Back to where it stood, after a fight 40 m away or from a node
                    if self.special_metres() > WITHDRAW_METRES * 2 and not travelled:
                        # The way may teleport or end in a revive: the own kibo is put away before the last metres
                        travelled = True
                        self.world_goto(self.minimap.plane, self._special_at, threshold=TRAVEL_METRES,
                                        allow_teleport=not self._rare)
                        self.ensure_on_foot()
                        self.special_follower_away()
                    else:
                        gone_to = True
                        self.goto(Waypoint(self._special_at, threshold=self.special_near_enough(), timeout=40))
                    continue
                self._special_icon = self._special_ridden = None
                marker, ride = self.special_search(ride=ride), False
                ridden = self._special_ridden
                if marker is None and self._special_icon is not None:
                    here = self.minimap.position
                    if blocked >= 2:
                        return None
                    self.goto(Waypoint(self._special_icon, threshold=self.special_near_enough(), timeout=40))
                    if None in (here, self.minimap.position) or distance(here, self.minimap.position) < WAY_METRES:
                        blocked += 1
                    continue
                if marker is None:
                    return None
            if marker.side not in sides:
                # A frame of the marker at each edge and on screen, for the detector's tests
                sides.add(marker.side)
                self.special_frame(f'marker_{marker.side or "inside"}_{marker.distance}m')
            if ridden is False:
                # Only its side is known, and on foot it is out of sight
                here, (looked, looks) = self.minimap.position, self._special_looked
                if None not in (here, looked) and distance(here, looked) > SAME_METRES:
                    looked, looks = here, 0
                self._special_looked = looked or here, looks + 1
                if looks + 1 >= SAME_LOOKS:
                    logger.warning(f'Special kibo: {SAME_LOOKS} looks around from here brought her no nearer')
                    return None
                ride = True
                continue
            if ridden is None and marker.side == 'up' and lifts < LIFTS:
                # An aim before may have left the view low: it is above the picture, not above her
                lifts += 1
                self._special_lifted = True
                self.special_step('view lifted')
                self.special_lift_view()
                continue
            if ridden is None and marker.side == 'down' and (self._special_pitch or VIEW_PITCH) > VIEW_PITCH + 1:
                # Lifted from another place: it is below that picture, not behind her
                self.special_lift_view((VIEW_PITCH - self._special_pitch) / LIFT_DEGREES)
                continue
            turn = marker_turn(marker) if marker.side and ridden is None else 0.
            steep = ridden.steep if ridden else marker.side if marker.side in ('up', 'down') else ''
            below = self.special_below(marker) if ridden is None else 0.
            if below:
                # Not behind her: live 12-24 she turned round 140 m above it and never went down
                self.special_step(f'{below:.0f} m below')
                if self.is_flying() and sinks < LIFTS:
                    sinks += 1
                    self.nav_flying = True
                    self.fly_land(dismount=True, quick=True, drop_height=below)
                    self._special_read = None
                    continue
                marker, turn = replace(marker, side=''), 0.
            if abs(turn) > 90:
                if behind:
                    # Down there again after the turn round: it is not behind her but far below
                    marker, turn = replace(marker, side=''), 0.
                behind = True
            if turn and turns < (STEEP_TURNS if steep else APPROACH_TURNS):
                turns += 1
                if turn * last < 0:
                    # Turned past it: a marker at the edge tells the side only
                    turn = math.copysign(min(abs(turn), abs(last) / 2), turn)
                last = turn
                self.special_look_aside(turn)
                continue
            turns, last, behind = 0, 0., False
            bearing, metres, camera = self.special_ride_from_here(ridden) if ridden \
                else self.special_locate(marker, steep=steep)
            here = self.minimap.position
            if camera is None:
                self.special_look_aside(30)
                continue
            self.special_there(marker.distance, bearing, marker.side == 'up')
            if self._special_elite is not None and not backed and self.special_metres() < STAND_METRES - 2:
                # It was not known to be one before
                backed = True
                self.special_walk_off(STAND_METRES - self.special_metres() + 2)
                self.special_turn()
                continue
            near = STAND_REACH if self._special_off else CATCH_METRES
            if metres <= near or (blocked and metres <= CATCH_REACH):
                self.special_step(f'there, {metres:.0f} m')
                if metres <= near:
                    # The way up led to it, it may again after a rest at a node
                    self._special_ways = 0
                self.camera_set(bearing, threshold=8)
                self._special_aside = 0., 0.
                return self.special_front() or marker
            if blocked >= 2 or here is None:
                logger.warning(f'No way closer to the special kibo than {metres:.0f} m')
                sign = self.special_around()
                return None if sign is not None and self.special_far(sign) else sign
            if not placed and not ridden and metres > PLACE_METRES and steep and self._special_at is None:
                # High above her or far below: its figure on the minimap of the mount tells where on the map
                placed = True
                if self.special_ride_ready():
                    self.special_step('placed from the mount')
                    self.special_ride()
                    ridden = self._special_ridden or None
                    if self._special_ridden is None and None not in (
                            self._special_read, self._special_at, self.minimap.position) and distance(
                            self._special_read[0], self.minimap.position) <= SAME_METRES:
                        # So close to it only its figure shows from the mount. Its metres are those that were believed
                        # here, not at the first sight 60 m back
                        self.special_up(self.minimap.position, self._special_read[1], steep)
                    if ridden:
                        steep = ridden.steep
                        bearing, metres, camera = self.special_ride_from_here(ridden)
                    here = self.minimap.position or here
            if steep and self._special_at is None and cross < len(CROSS_TURNS):
                # High above or far below, where on the map is not known: looks from places not in one line tell it
                angle = math.radians(bearing + CROSS_TURNS[cross])
                cross += 1
                self.goto(Waypoint((here[0] + CROSS_METRES * math.sin(angle), here[1] + CROSS_METRES * math.cos(angle)),
                                   threshold=2., blocked_threshold=4., timeout=15))
                continue
            if self._special_height and self._special_at is not None:
                # On another level: the way there may lead around
                ground = self.nav_height_here(here)
                height = None if ground is None else ground + self._special_height
                # Not on her own ground: 20 m on its marker and 18.5 m on the map are 7.6 m of height already
                above = self._special_y is not None and self._special_height > LAYER_FIT and (
                    ground is None or self._special_y - ground > LAYER_FIT)
                logger.info(f'Special kibo at ({self._special_at[0]:.0f}, {self._special_at[1]:.0f}), '
                            f'{self._special_height:+.0f} m'
                            + (f', on the ground at {self._special_y:.0f} m' if self._special_y is not None else '')
                            + (', out of reach' if self._special_floats else ''))
                if self._special_y is not None and not layered and self._special_ways < LAYER_WAYS and (
                        abs(self._special_height) > TRAVEL_METRES or above and (
                            risen or self.nav_has_roof_above(
                                self.minimap.plane, here,
                                self._special_y - self._special_height if ground is None else ground))):
                    # On another layer of the map: flown to once, or by a teleport, which brings out the own kibo. So is
                    # one above a roof, or where the short way up did not lead to it
                    layered = True
                    self._special_ways += 1
                    self.special_step(f'to its layer {self._special_height:+.0f} m')
                    near, teleport = self.special_layer_start(
                        self.minimap.plane, self._special_at, self._special_y, TRAVEL_METRES, teleport=not self._rare)
                    self.world_goto(self.minimap.plane, self._special_at, threshold=near, height=self._special_y,
                                    allow_teleport=teleport)
                    self._special_seen, self._special_read = [], None
                    self.ensure_on_foot()
                    self.special_follower_away()
                    continue
                risen = risen or above
                if not self.world_goto(self.minimap.plane, self._special_at,
                                       threshold=STAND_METRES if self._special_off else CATCH_METRES / 2,
                                       height=self._special_y if self._special_y is not None else height,
                                       allow_teleport=False):
                    # Straight up the slope (live 12-23: 12 m were left)
                    self.goto(Waypoint(self._special_at, threshold=STAND_METRES if self._special_off else 3.,
                                       blocked_threshold=6., timeout=30))
                # Its height above her is another one now, and so is its distance
                self._special_seen, self._special_read = [], None
                self.ensure_on_foot()
            elif self._special_elite is not None and self._special_at is not None:
                self.goto(Waypoint(self._special_at, threshold=STAND_METRES, blocked_threshold=6., timeout=30))
            else:
                # A distance in the air or down a cliff is longer than the way on the map: at most what is left of it
                step = min(metres, self.special_metres()) if ridden and ridden.told else metres
                step -= RIDE_SHORT if ridden and metres > MARKER_RANGE else (
                    STAND_METRES - 2 if self._special_off else CATCH_METRES * 0.7)
                target = (here[0] + step * math.sin(math.radians(bearing)),
                          here[1] + step * math.cos(math.radians(bearing)))
                self.goto(Waypoint(target, threshold=3., blocked_threshold=6., timeout=30))
            if metres >= nearest - 3 or (self.minimap.position is not None
                                         and distance(self.minimap.position, here) < 2):
                blocked += 1
            nearest = min(nearest, metres)
        return None

    def special_read_name(self, marker=None):
        """
        Name on the plate nearest to the marker (or to the middle of the screen).

        Returns:
            str: '' if no plate can be read
        """
        if marker is not None and marker.side:
            # Not in the picture, every plate there is that of another kibo (12-24: an ordinary 冰灵偶, taken for 闪光)
            return ''
        point = marker.point if marker is not None else (640, 300)
        for _ in self.loop(timeout=1.5, skip_first=False):
            plates = [p for p in guard_plates(self.device.image) if has_label(self.device.image, p)]
            if not plates:
                continue
            plate = min(plates, key=lambda p: math.dist(p.icon, point))
            name = species_cut(plate_name(self.device.image, plate))
            if name:
                self._special_plate = plate
                return name
        return ''

    def special_name_here(self, sign=None):
        """
        Args:
            sign (SpecialMarker | SpecialPlate): Of the approach a moment ago

        Returns:
            str: Its name, below the word SPECIAL where that shows: the plate of another kibo may be nearer or in front
                of it (12-24: 摩空球 told, a 辣鸡 caught). Beside a marker only if that is in the picture now and close,
                and with a tag: a 闪光 one has the plain name of its species, but the word above it as the others
                (12-22 乐乐蛙), so a plain name without the word is that of an ordinary kibo near (12-25: 小黑小白 for
                a 星彩黑白无安 17 m off). '' if not
        """
        if name := self.special_told(sign):
            return name
        self.special_sign()
        word = False
        for _ in self.loop(timeout=1.5, skip_first=False):
            plates = special_plates(self.device.image)
            if not plates and not word:
                break
            word = True
            plates = self.special_heard([special_plate_read(self.device.image, plate) for plate in plates])
            if name := next(filter(None, map(self.special_told, plates)), ''):
                return name
        if word:
            return self.special_voted()[1]
        sign = next((s for s in self.signs() if not s.side and not self.special_far(s)), None)
        name = self.special_read_name(sign) if sign is not None else ''
        return name if is_shiny_name(name) else ''

    def special_name_thrown(self):
        """
        A name that could not be read before is read where the card flew: its plate was in the middle of the picture
        then, the word above it just read. After the star-link, reading would keep that from being watched.
        """
        thrown, self._special_thrown = self._special_thrown, None
        if thrown is None or self.special_name:
            return
        plate, = self.special_heard([special_plate_read(*thrown)])
        name = self.special_told(plate) or self.special_voted()[1]
        if name:
            logger.attr('SpecialKibo', f'{special_kind(name)} {name!r}, read at the throw')
            self.special_name = name

    _special_plate = None
    # Picture and plate of the last throw
    _special_thrown = None

    """
    Catch
    """

    def special_target(self, near=None):
        """
        Where the kibo is on this screenshot, by its own sign only.

        Args:
            near (SpecialPlate | None): The word as it was read last, where it is expected now

        Returns:
            tuple[tuple[int, int], str] | None: Screen point of its body and what tells it, None without a sign
        """
        image = self.device.image
        plate = track_special(image, near) if near is not None else None
        self._special_tracked = plate is not None
        if plate is not None:
            self._special_word = plate
            return plate.body, 'plate'
        target = self.rare_target() if self._rare else None
        if target is not None:
            return target
        marker = marker_over_crosshair(image, rare=self._rare)
        if marker is None:
            markers = [marker for marker in self.sign_markers() if not marker.side]
            marker = min(markers, key=lambda m: math.dist(m.point, CROSSHAIR)) if markers else None
        if marker is not None:
            # The rate covers the metres below the marker once it is locked
            metres = marker.distance or min(self.special_metres(), CATCH_METRES)
            below = min(max(MARKER_BODY / max(metres, 1), 30), 130)
            return (int(marker.point[0]), int(marker.point[1] + below)), 'marker'
        if self._rare:
            return None
        plate = read_special(image, AIM_WORD, reach=AIM_WORD_REACH)
        if plate is None:
            plates = special_plates(image, star=True)
            plate = min(plates, key=lambda p: math.dist(p.body, CROSSHAIR)) if plates else None
        if plate is None:
            return None
        self.special_heard([plate])
        self._special_word = plate
        return plate.body, 'plate'

    def special_word_ahead(self):
        """
        The last look before a card flies, on the screenshot that shows the lock: the word itself, above the crosshair.
        The glow it was followed by may be that of something else, and the kibo walks on.

        Returns:
            bool:
        """
        followed, image = self._special_word, self.device.image
        near = track_special(image, followed) or followed
        plate = read_special(image, near.point, reach=WORD_REACH)
        self._special_word = plate
        if plate is None:
            return False
        # Something beside the word may be read as a part of it
        self._special_word = plate = replace(plate, width=min(plate.width, followed.width))
        x, y = plate.body
        return abs(x - CROSSHAIR[0]) <= AIM_NEAR[0] and abs(y - CROSSHAIR[1]) <= AIM_NEAR[1]

    @staticmethod
    def is_own_level(plate, word):
        """
        Args:
            plate (KiboPlate): Of any kibo
            word (SpecialPlate): SPECIAL

        Returns:
            bool: If both are of one plate
        """
        right, down = ((plate.icon[i] - word.point[i]) / word.width for i in (0, 1))
        return OWN_LEVEL[0][0] <= right <= OWN_LEVEL[0][1] and OWN_LEVEL[1][0] <= down <= OWN_LEVEL[1][1]

    def special_other_ahead(self, marker=False):
        """
        Args:
            marker (bool): If its marker is what the aim goes by, no word was read then

        Returns:
            bool: If the plate of another kibo tells that this one stands at the crosshair, before it or behind it: the
                lock may be on that one
        """
        image = self.device.image
        plates = [plate for plate in guard_plates(image, area=FRONT_AREA) if has_label(image, plate)]
        if not plates:
            return False
        words = special_plates(image) if marker else [self._special_word]
        for plate in plates:
            if any(self.is_own_level(plate, word) for word in words):
                continue
            scale = plate_scale(image, plate) or plate.scale
            aside = abs((CROSSHAIR[0] - plate.icon[0]) / scale - PLATE_BODY[0])
            if aside <= FRONT_BODY[0] and FRONT_BODY[1] <= (CROSSHAIR[1] - plate.icon[1]) / scale <= FRONT_BODY[2]:
                logger.info(f'Special kibo: {plate} is at the crosshair too, no throw')
                return True
        return False

    def special_other_taken(self):
        """
        Returns:
            bool: If the card may go to the other one: it stood before it from every side, and the house has room
        """
        free = kibo_box_free(self.config)
        return self._special_side >= len(AROUND_TURNS) and (free is None or free >= OTHER_ROOM)

    def special_aim_covered(self, timer):
        """
        Args:
            timer (Timer): Of this aim, runs from the first lock that could not be told to be its own

        Returns:
            bool: If it was waited for long enough
        """
        if not timer.started():
            timer.start()
        self._special_covered = timer.reached()
        if self._special_covered:
            logger.info('Special kibo: hidden on the lock, no throw, from another side')
        return self._special_covered

    def special_aim(self, min_rate=0.):
        """
        starlink_aim() for a special kibo: the crosshair goes to its marker or the word SPECIAL on its plate, and the
        card flies only while one of them stands above the crosshair and the game shows a lock. Without a sign nothing
        is thrown: the lock can be on any kibo nearby (12-22: two 闪耀 cards went to others), and the rate tells
        nothing, a 闪耀 card has 100 % at a special one too.

        Args:
            min_rate (float): Cancelled with aim_low_rate below this rate, percent; at 0 % always, with aim_zero_rate

        Returns:
            bool: If thrown

        Pages:
            in: star-link mode, the throw button not held
            out: star-link mode, the card thrown or the aim cancelled
        """
        self.aim_last = self.aim_error = None
        self.aim_rate = 0.
        self.aim_how = ''
        self.aim_low_rate = self.aim_zero_rate = self.aim_full = False
        self.aim_zero_why = ''
        self.aim_progress = None
        self.aim_offset = (0, 0)
        self._special_word = None
        self._special_covered = self._special_other = False
        thrown = False
        stopped = zero_shot = lost_shot = None
        blind = turns = rises = looks = above = 0
        since, unlocked = time.time(), Timer(AIM_UNLOCKED_SECONDS, count=AIM_UNLOCKED)
        covered = Timer(AIM_HIDDEN_SECONDS, count=3)
        # Seconds and px off the crosshair of each look, for the log
        way = []
        # Where the finger looks around from, the way it went when the sign was lost, and if the lock is its own
        base, lost, own = (0, 0), None, False
        hold = self.aim_hold()
        if hold is None:
            return False
        # The side it was seen on last, px
        side, seen = self._special_aside
        if time.time() - seen > AIM_FROM_SECONDS:
            side = 0.
        around = AIM_LOOK + tuple((round(math.copysign(1, side) * px), 0) for px in AIM_ASIDE)
        try:
            if abs(side) > AIM_FROM:
                base = round(side * AIM_DEGREE), 0
                hold.move(base, wait=300)
            for _ in self.loop(timeout=AIM_SECONDS):
                self.aim_check()
                looks += 1
                target = self.special_target(self._special_word)
                if target is None:
                    self._special_word = None
                    if own and self.is_target_locked():
                        # Leaves hide the plate and the marker in turns (12-22): held on the lock until one shows
                        if self.special_aim_covered(covered):
                            break
                        continue
                    own = False
                    # Its marker at the edge tells the side, else on the way it was seen last. Nothing is thrown there
                    # The nearest of several, one with an unread distance may be near
                    aside = min((marker for marker in self.sign_markers() if marker.side),
                                key=lambda marker: marker.distance or CATCH_REACH, default=None)
                    if aside is not None and self.special_far(aside):
                        logger.info(f'The special kibo is {aside.distance} m off, no throw')
                        break
                    turn = marker_turn(aside) if aside is not None else 0.
                    rise = 0
                    if aside is not None and aside.side == 'up' and rises < AIM_RISES:
                        # The view is too low for it, and a way up looks like one to the side in part
                        rises += 1
                        self._special_lifted = True
                        self.special_step('aim lifted')
                        rise, turn = AIM_RISE, turn / 2
                    if rise or turn and turns < APPROACH_TURNS:
                        turns += not rise
                        base, lost = (hold.offset[0] + round(turn * AIM_DEGREE), hold.offset[1] + rise), None
                        hold.move(base, wait=300)
                        continue
                    if lost is not None:
                        base, lost = (hold.offset[0] + lost[0], hold.offset[1] + lost[1]), None
                        hold.move(base, wait=300)
                        continue
                    if not self._rare and above < AIM_ABOVES and (above or self.is_target_locked()):
                        above += 1
                        self._special_lifted = True
                        self.special_step('aim above')
                        hold.move((hold.offset[0], hold.offset[1] + AIM_ABOVE), wait=300)
                        continue
                    if blind >= len(around):
                        logger.info('No sign of the special kibo in star-link mode, no throw')
                        if self._rare:
                            lost_shot = self.device.image
                        break
                    hold.move((base[0] + around[blind][0], base[1] + around[blind][1]), wait=300)
                    blind += 1
                    continue
                body, sign = target
                above = 0
                ex, ey = body[0] - CROSSHAIR[0], body[1] - CROSSHAIR[1]
                way.append(f'{time.time() - since:.1f}s {ex:+d},{ey:+d}')
                near = AIM_NEAR_RARE if self._rare and sign == 'plate' else AIM_NEAR
                ahead = abs(ex) <= near[0] and abs(ey) <= near[1]
                own = ahead and (own or not self._special_tracked)
                if ahead:
                    # The word took up to a second to read
                    self.aim_screenshot()
                    if self.is_target_locked():
                        word = True
                        if sign == 'plate' and self._special_word is not None:
                            word = self.special_word_ahead()
                            if self._special_word is None:
                                # Looked for from here, not from where the finger went down
                                base, lost = hold.offset, None
                            other = word and self._special_word is not None and self.special_other_ahead()
                            if self._special_word is None or other and not self.special_other_taken():
                                if self.special_aim_covered(covered):
                                    self._special_other = other
                                    break
                                continue
                        elif sign == 'marker' and (self._rare or self.special_other_ahead(marker=True)
                                                   and not self.special_other_taken()):
                            # Live 12-26: its marker 17 m off, an ordinary one nearer to her 50 px below it got the
                            # card. The plate of a 珍迹 one takes turns with its marker, until then nothing flies
                            if self.special_aim_covered(covered):
                                self._special_other = not self._rare
                                break
                            if max(abs(ex), abs(ey)) <= AIM_ON:
                                continue
                            # The lock goes to what is nearest to the crosshair: onto its own body
                            word = False
                        if word:
                            self.aim_how = f'special {sign}'
                            # The number fades and comes back. No card at 0 %, and none at a rate nobody knows
                            rate = self.aim_rate_read()
                            self.aim_rate, self.aim_zero_rate = rate or 0., rate == 0
                            self._special_whole = self._special_whole or rate is not None
                            if self.aim_zero_rate and self.aim_zero_why and not self._special_zero_why:
                                zero_shot = self.device.image
                            if self.aim_zero_rate:
                                self._special_zero_why = self.aim_zero_why
                            self.aim_progress = self.starlink_progress()
                            self.aim_error = (ex, ey) if (ex, ey) != (0, 0) else (1, 0)
                            self.aim_offset = hold.offset
                            self.aim_low_rate = 0 < self.aim_rate < min_rate
                            thrown = self.aim_rate > 0 and not self.aim_low_rate
                            if rate is None:
                                logger.info('The rate could not be read, no card')
                            break
                        if sign == 'plate':
                            # It walked on, or the middle of its glow is ahead and that of the word is not: after the
                            # word
                            body = self._special_word.body
                            ex, ey = body[0] - CROSSHAIR[0], body[1] - CROSSHAIR[1]
                        own = False
                    else:
                        if not unlocked.started():
                            unlocked.start()
                        if unlocked.reached():
                            if self._special_tracked and not self.special_word_ahead() and self._special_word is None:
                                # It was the glow of something else
                                unlocked.clear()
                                base, lost = hold.offset, None
                                continue
                            logger.info('The special kibo is ahead, but the game does not lock it from here')
                            break
                    if max(abs(ex), abs(ey)) <= AIM_ON:
                        self.aim_nudge(hold)
                        continue
                x, y = hold.offset
                step = round(ex / AIM_GAIN * 0.8), round(ey / AIM_GAIN_Y * 0.8)
                lost = None if own else step
                hold.move((x + step[0], y + step[1]), wait=180)
                if self._special_word is not None:
                    px, py = self._special_word.point
                    self._special_word = replace(self._special_word, point=(
                        px - round(step[0] * AIM_GAIN), py - round(step[1] * AIM_GAIN_Y)))
        except AimStopped as e:
            stopped = e
        finally:
            if thrown:
                hold.release_moving(steps=SPECIAL_RELEASE_STEPS)
                if self._special_word is not None:
                    self._special_thrown = self.device.image, self._special_word
                self.special_frame('throw')
            elif stopped is not None:
                self.aim_stop(hold, stopped)
            elif self._rare and not self.aim_low_rate and not self.aim_zero_rate:
                # Let go where the finger went down a card hit a neighbour that no lock showed, and that one fought
                # (12-28). And the view stops at its lowest while the finger goes on: back up there each aim ended
                # higher than it began, in the sky after ten. After the X it is at its highest, catch() levels it
                self.aim_x(hold)
            else:
                self.aim_cancel(hold)
            # aim_stop() and aim_cancel() may end on the red X as well
            on_x = hold.point == AIM_CANCEL_X
            if on_x or self.aim_up > AIM_UP_LEAST:
                # catch() levels the view by that. An aim that ended anywhere else leaves it where it is, but counts if
                # the one before it ended on the X
                self.aim_up = min(self.aim_up - hold.offset[1] * AIM_UP, AIM_UP_MOST)
            self._rare_swung = self._rare and on_x
            if zero_shot is not None:
                # Not before the finger is off the button
                self.special_frame('hp_high', image=zero_shot)
            if lost_shot is not None:
                self.special_frame('lost', image=lost_shot)
            self._special_pitch = None
            if self.special_view(arrow=False) is not None:
                # The view stays where the finger turned it, thrown or not
                self.map_camera = (self.map_camera + hold.offset[0] / AIM_DEGREE) % 360
        if thrown:
            logger.info(f'Star-link throw ({self.aim_how}) at {hold.offset[0]:+d},{hold.offset[1]:+d}, '
                        f'rate {self.aim_rate}%')
        logger.attr('SpecialAim', f'{looks} looks, {time.time() - since:.1f}s, thrown: {thrown}, '
                                  f'way {" ".join(way[:30])}')
        return thrown

    def _level_camera_pitch(self):
        # A fixed drag down: after an aim that went up a little, she looked at the ground and the kibo was out of the
        # picture (live JP 12-23). Only if a bright sky hides the HUD, or by as much as the aim went up. Never in
        # star-link mode
        if self._special_only:
            for _ in self.loop(timeout=HUD_SECONDS, skip_first=False):
                if self.is_in_starlink():
                    return
                if self.is_in_main():
                    if self.aim_up > AIM_UP_LEAST:
                        break
                    return
        super()._level_camera_pitch()

    def starlink_aim(self, *args, **kwargs):
        if self._special_only:
            return self.special_aim(min_rate=kwargs.get('min_rate', 0.))
        return super().starlink_aim(*args, **kwargs)

    def special_throw_log(self):
        """
        What the way it is caught is judged by, before every star-link: a line and a frame. The rate and what became of
        the card are in KiboThrows.
        """
        here, limit = self.minimap.position, self._special_limit
        parts = [
            'fight' if self.is_special_hidden() else 'calm',
            f'HP {self.hp_ratio():.0%}' if self.is_hp_bar() else 'HP unread',
            f'own kibo {self.follower_state() or "unread"}',
            f'{self.special_metres():.0f} m, height {self._special_height:+.0f}',
            f'she {"unknown" if here is None else f"({here[0]:.0f}, {here[1]:.0f})"}',
        ]
        if limit is not None:
            parts.append(f'{limit.current_time():.0f} s of {limit.limit:.0f}')
        logger.attr('SpecialThrow', ', '.join(parts))
        self.special_frame('star')

    def special_throw(self, throws, min_rate=0.):
        """
        Star-link at what is in the middle of the screen. Its own auto battle and kibo do not hit it.

        Returns:
            str: catch()
        """
        self.special_follower_away()
        self.special_throw_log()
        self._special_covered = self._special_other = False
        extra = {}
        if self._special_only:
            # Its own aim. Not locked on to: that would take whatever stands nearest
            extra = {'use_plates': False}
        elif self._kibo_spot_has_aggro_bar():
            # Its plate gave way to an HP bar: it fights. Locking on is no attack
            self.field_tap(FIGHT_LOCKON)
            extra = {'sweep': wild_fly_sweep, 'use_plates': False}
        self.special_hands_on()
        group = self.config.SpecialKibo
        return self.catch(card=CARD_ORDER[group.Card], reserve=group.CardReserve, throws=throws, min_rate=min_rate,
                          keep_room=False, **extra)

    def special_gone(self):
        """
        Returns:
            bool | None: If neither its marker, its plate nor its figure on the minimap shows, as long as no fight may
                hide it. None if that can not be told.
                Within about 10 m the marker is out and its plate is only seen by who looks at it, with nothing in
                between: one that stood behind her was reported gone and followed her (live 12-23), another one after
                looks to all four sides (12-25: its marker showed 18 s later, on the way to the next camp). So where
                its place is known the last look is from GONE_METRES off it
        """
        if self._special_at is not None and self.special_metres() > MARKER_RANGE - CATCH_METRES:
            # Too far from where it stood to tell
            return False
        if self._special_at is not None and not self._rare:
            return self.special_quiet(GONE_SECONDS) and self.special_gone_from_off()
        if not self.special_quiet(FIGHT_HIDES + GONE_SECONDS):
            return False
        around = True
        for _ in range(3):
            around &= self.special_look_aside(90)
            if not self.special_quiet(GONE_SECONDS):
                return False
        if not around:
            logger.info('Special kibo: not every side was looked at, that it is gone is not proven')
        return around or None

    def special_gone_from_off(self):
        """
        The look from GONE_METRES off its place, where the marker shows in every direction, through walls and floors:
        on the mount, or on foot where that does not come.

        Returns:
            bool | None: If nothing shows. False if a fight may hide it, None without a way off its place

        Pages:
            in: page_main
            out: page_main, on foot
        """
        for turn in WITHDRAW_TURNS:
            metres = self.special_metres()
            if metres < GONE_METRES:
                # So far that way that GONE_METRES are between them
                along, across = metres * math.cos(math.radians(turn)), metres * math.sin(math.radians(turn))
                self.special_walk_off(max(math.sqrt(GONE_METRES ** 2 - across ** 2) - along, GONE_STEP), turn)
            else:
                self.special_walk_off(GONE_STEP, turn)
            # Unknown where she is: that is no way off
            if CLOSE_METRES <= self.special_metres() < math.inf:
                break
        else:
            logger.info('Special kibo: no way off its place, that it is gone is not proven')
            return None
        if self.is_special_hidden():
            return False
        seconds = FIGHT_HIDES + GONE_SECONDS
        if not self.special_ride_ready():
            return self.special_quiet(seconds)
        self._special_icon = None
        marker = self.special_ride(seconds=seconds)
        return marker is None and self._special_icon is None and not self.is_special_hidden()

    def special_walk_off(self, metres, turn=0):
        """
        Away from its place, which has to be known as hers has.

        Args:
            metres (float): From here
            turn (float): Degrees off the direction straight away from it
        """
        here, kibo = self.minimap.position, self._special_at
        if here is None or kibo is None:
            return
        angle = math.atan2(here[0] - kibo[0], here[1] - kibo[1]) + math.radians(turn)
        self.goto(Waypoint((here[0] + metres * math.sin(angle), here[1] + metres * math.cos(angle)),
                           threshold=metres / 5, blocked_threshold=metres * 3 / 8, timeout=metres * 5 / 8))
        self.ensure_on_foot()

    def special_stand_off(self):
        """
        An aim found nothing and its marker is out: it is at arm's length, where its plate leaves the picture of
        star-link mode and it walks past her. From STAND_METRES on the marker shows as well.

        Returns:
            bool: If she went
        """
        metres = self.special_metres()
        if self._rare or self._special_off is None or metres >= STAND_METRES or self.sign_markers():
            return False
        logger.info(f'Special kibo: too close to aim, {STAND_METRES:.0f} m off')
        self.special_step('stand off')
        self._special_off = True
        self.special_walk_off(STAND_METRES - metres + 2)
        self.special_turn()
        return True

    def special_quiet(self, seconds):
        """
        Returns:
            bool: If nothing shows of it, nor of a fight, for so many seconds
        """
        quiet = Timer(seconds, count=2).start()
        for _ in self.loop(timeout=30, skip_first=False):
            if not self.is_in_main():
                self.ui_additional()
                continue
            if self.signs() or self.special_on_minimap() is not None:
                return False
            if self.is_special_hidden():
                if not self._rare:
                    # Out of the fight first
                    return False
                quiet.reset()
            if quiet.reached():
                return True
        return False

    def special_tired(self):
        """
        Returns:
            bool: If the member on the field has less than REST_HP
        """
        return self.is_hp_bar() and self.hp_ratio() < REST_HP

    def special_withdraw(self):
        """
        Away from the kibo until the fight is over, and healthy again. The rate its cards gained stays.

        Returns:
            bool: If it is calm

        Pages:
            in: page_main
            out: page_main, on foot
        """
        logger.info('Special kibo: away from the fight, back once it is calm')
        self.special_step('withdraw')
        self._special_flees = True
        try:
            return self._special_withdraw()
        finally:
            self._special_flees = False

    def _special_withdraw(self):
        for turn in WITHDRAW_TURNS:
            if self.minimap.position is None or self._special_at is None:
                self.field_kibo_away()
                self.field_retreat()
            else:
                self.special_walk_off(WITHDRAW_METRES, turn)
            if self.special_calm(limit=CALM_SECONDS * 3):
                self.special_rest()
                return True
        return False

    def special_rest(self):
        """
        The healthiest member comes in; if none has REST_HP, the star node of the map heals the team. special_approach()
        walks back from there.

        Pages:
            in: page_main, no fight
            out: page_main
        """
        if not self.special_tired():
            return
        sides, slots = self.team_side_hp(), self.team_side_slots()
        best = max(((hp or 0., slot) for hp, slot in zip(sides, slots) if slot is not None), default=(0., None))
        if best[0] >= REST_HP and self.team_active_set(best[1]):
            return
        nodes = [node for node in self.world_teleports(self.minimap.plane)
                 if node.kind == 'star_node' and node.position and node.landing]
        here = self._special_at or self.minimap.position
        if not nodes or here is None:
            return
        node = min(nodes, key=lambda node: distance(node.landing, here))
        logger.info(f'Special kibo: the team is healed at {node.cn}')
        if not self.teleport(node):
            self.ui_goto_main()
            return
        self.map_init(node.arrival_plane, node.landing)
        # The game brings it out after a teleport
        self.special_follower_away()
        self.goto(Waypoint(tuple(node.position), threshold=3.2, timeout=15))
        self.ensure_on_foot()
        for _ in self.loop(timeout=8):
            if not self.is_hp_bar() or self.hp_ratio() >= HEALED_HP:
                break

    def special_step_back(self):
        """
        It fights at arm's length: a few metres away, where star-link opens and the lock holds, then face it again.
        Nothing is hit.
        """
        logger.info('Special kibo: step back from the fight')
        self.field_kibo_away()
        self.special_turn()

    def special_catch(self, marker, kind):
        """
        Throw at it as long as its marker or its plate is here, for CatchMinutes, with CatchCards cards and down to the
        cards kept back. One card a time: a kibo that fights is thrown at in calm only, she flies out of the fight
        first and comes back. A 珍迹 one is weakened, so its fight goes on.
        It is left when it knocks her out of star-link mode KNOCK_OUTS times in a row, a 珍迹 one after RARE_ROUNDS of
        that.

        Returns:
            str: 'caught', 'gone', 'no_card', 'box_full', 'knocked', 'limit', 'weak', 'zero' (the rate is 0 %),
                'refunded' (REFUNDS_IN_ROW cards came back), 'far' (an elite that is not locked from outside its
                alarm), 'crowded' (another one before it from every side and no room for both), 'left', 'stopped' (see
                special_unlimited_end); 'special' if another special kibo is next to a 珍迹
        """
        self._special_only = True
        try:
            return self._special_catch()
        finally:
            self._special_only = False

    def special_unlimited_end(self, idle):
        """
        What ends a try without a time limit (CatchMinutes 0). With one only that is asked.

        Args:
            idle (int): Rounds in a row without a card used up

        Returns:
            str: '' to go on, 'left' after too many of them, 'stopped' for a stop of the scheduler or the daily reset
        """
        if self._special_limit is not None:
            return ''
        now = server_now()
        if turn_stopped(self.config) or 0 < (RESET_HOUR * 60 - now.hour * 60 - now.minute) % 1440 <= RESET_MINUTES:
            logger.info('Special kibo: left for a stop or the daily reset')
            return 'stopped'
        if idle >= IDLE_ROUNDS:
            logger.warning(f'Special kibo: {idle} rounds in a row without a card used up')
            return 'left'
        return ''

    def _special_catch(self):
        limit = (self._special_limit or Timer(RARE_SECONDS).start()) if self._rare else self._special_limit
        max_cards = self.config.SpecialKibo.CatchCards
        cards = idle = 0
        escapes = lost = unlocked = unreadable = crowded = zero = walled = refunds = 0
        rested = False
        rounds = RARE_ROUNDS if self._rare else 1
        steps, stepped, empty = 0, False, False
        self.knocked_out = 0
        while limit is None or not limit.reached():
            end = '' if self._rare else self.special_unlimited_end(idle)
            if end:
                return end
            idle += 1
            if self._rare and self.special_near():
                logger.warning('A special kibo is here: cards only')
                return 'special'
            calmed = False
            if not self._rare and self.special_too_far():
                # No card reaches it, and the lock is on another kibo there
                lost += 1
                if self.special_approach() is None and self.special_gone():
                    return 'gone'
                if lost >= LOST_LOOKS:
                    break
                continue
            if not self._rare and (self.is_special_hidden() or not rested and self.special_tired()):
                calm = self.special_withdraw()
                # Nothing heals the team: not tried again before every throw
                rested = calm and self.special_tired()
                if calm and self.is_hp_bar() and self.hp_ratio() < ESCAPE_HP:
                    return 'weak'
                if not calm or self.special_approach() is None:
                    if self.special_gone():
                        return 'gone'
                    lost += 1
                    if lost >= LOST_LOOKS:
                        break
                    continue
            if self._rare and self.hp_ratio() < ESCAPE_HP and self.is_hp_bar() and escapes < ESCAPES:
                escapes += 1
                self.special_escape()
                around, result = False, 'escape'
            elif self._rare and not stepped and steps < RARE_STEPS and self.rare_step_off(empty):
                # Faced again, then the aim comes whether it followed her or not
                stepped, steps = True, steps + 1
                around, result = False, 'step'
            else:
                stepped = False
                result = self.special_throw(throws=SPECIAL_THROWS if self._rare else 1, min_rate=self.rare_min_rate())
                logger.attr('SpecialCatch', f'{result}, {self.throws_log}')
                self.special_step(f'star-link {result}')
                self.special_name_thrown()
                # One that missed comes back
                used = sum(row.get('result') != 'miss_refunded' for row in self.throws_log)
                cards += used
                empty = result == 'none' and not self.knocked_out
                if self._rare:
                    self._rare_cards += used
                    self._rare_awake = self._rare_awake or any(
                        row.get('result') == 'hit_failed' for row in self.throws_log)
                if used:
                    idle = 0
                for row in self.throws_log:
                    refunds = refunds + 1 if row.get('result') == 'miss_refunded' else 0
                if not self._rare and self.throws_log:
                    # A card flew: knocked out after it is no way that is closed, and the rate was not 0 %
                    self.knocked_out = zero = 0
                if self.knocked_out >= KNOCK_OUTS:
                    rounds -= 1
                    logger.warning(f'Special kibo: knocked out {self.knocked_out} times in a row, '
                                   + ('one more round once it is calm' if rounds else 'leave it'))
                    self.special_escape()
                    if not rounds or not self.special_calm():
                        return 'knocked'
                    self.knocked_out = 0
                    calmed = True
                elif result == 'caught':
                    # Only what stood under its sign was thrown at. Another species, or an unread one: the marker is
                    # looked for as long as a fight may hide it
                    self.special_frame('caught')
                    # Another one near has a try of its own, special_all() looks for it
                    if self.is_special_caught() or self.special_sign(seconds=FIGHT_HIDES + GONE_SECONDS) is None:
                        return 'caught'
                    logger.warning('A special kibo is still here: another one, or another kibo was caught')
                elif result == 'no_card':
                    return 'no_card'
                elif result == 'card_unreadable':
                    unreadable += 1
                    if unreadable >= 3:
                        # No shortage: it is tried again another time
                        return 'left'
                    logger.warning(f'Special kibo: card_unreadable ({unreadable}/3), retrying')
                elif not self._rare and max_cards > 0 and cards >= max_cards:
                    logger.warning(f'Special kibo: {cards} cards thrown, the most the player set')
                    return 'limit'
                elif result == 'box_full':
                    return 'box_full'
                elif refunds >= REFUNDS_IN_ROW:
                    logger.warning(f'Special kibo: {refunds} cards in a row came back')
                    return 'refunded'
                elif self._rare and (result == 'low_rate' or result == 'zero_rate' and not (
                        self._rare_hits_over or self.aim_zero_why == 'level')):
                    # Only a plain 珍迹 is hit
                    self.rare_weaken()
                elif result == 'zero_rate':
                    zero += 1
                    if zero >= ZERO_LOOKS:
                        return 'zero'
                elif result == 'refused' or self._rare and self.is_special_hidden():
                    self.special_step_back()
                    # From another place, until the time for it is up: a restart would lose it
                    self.device.click_record_remove(STARLINK_ENTER)
                # Nothing locked twice in a row: something is between. Knocked out says nothing about that
                unlocked = unlocked + 1 if result == 'none' and not self.knocked_out else 0
                around = unlocked >= 2 or result == 'none' and self._special_covered
                if not self._rare and self.throws_log and refunds in REFUNDS_AROUND:
                    # What the cards hit stands between
                    around = True
                if result == 'none' and self._special_other and self._special_side >= len(AROUND_TURNS):
                    crowded += 1
                    if crowded >= OTHER_LOOKS:
                        return 'crowded'
                elif result == 'none' and self._special_elite is not None and self._special_side >= len(AROUND_TURNS):
                    walled += 1
                    if walled >= OTHER_LOOKS:
                        return 'far'
                if around:
                    unlocked = 0
                elif unlocked:
                    self.special_stand_off()
            if result != 'card_unreadable':
                unreadable = 0
            if self.special_approach(around=around) is not None:
                lost = 0
                if calmed:
                    self.rare_calmed()
                continue
            if self.special_gone():
                return 'gone'
            lost += 1
            if lost >= LOST_LOOKS:
                break
        return 'left'

    """
    珍迹
    """

    def special_caught_voted(self):
        """
        Neither its showcase nor its notice told which one was caught: its plate did, over all looks. Written down for
        its species as any other catch.
        """
        self.caught_kibo, name = self.special_voted()
        logger.attr('SpecialCaught', f'{self.caught_kibo} {name!r}, by the plate: {dict(self.special_votes.reads)}')
        if self.caught_kibo is None:
            return
        # What its showcase read is no species
        self.caught_name = ''
        self._catch_record_add(panel=False)
        # One look can take 库库尔 for 库库, all together do not
        self.special_name = name or self.special_name

    def is_special_caught(self):
        """
        Returns:
            bool: If the species caught is the one of the name on its plate
        """
        species = self.caught_kibo
        return species is not None and any(name and name in self.special_name for name in (species.cn, species.jp))

    def special_near(self):
        """
        Returns:
            bool: If a 异色 / 闪光 / 星彩 kibo shows, next to the 珍迹 one or this one itself: nothing is hit then
        """
        image = self.device.image
        return bool(special_markers(image) or special_plates(image) or special_fight_plates(image))

    def rare_look_round(self):
        """
        Returns:
            RareSign | SpecialMarker | None: Its sign on one of the other sides of her, the view is on it then
        """
        for _ in range(ROUND_LOOKS - 1):
            self.special_look_aside(360 / ROUND_LOOKS)
            sign = self.special_sign()
            if sign is not None:
                logger.info('珍迹 kibo: found by a look round')
                self.special_step('look round')
                if sign.side:
                    # Its marker at an edge is beside or behind her still, no aim reaches it there (12-28)
                    sign = self.special_front() or sign
                self.special_locate(sign)
                return sign
        self.special_look_aside(360 / ROUND_LOOKS)
        return None

    def rare_plate(self, seconds=1.2):
        """
        Returns:
            RareSign | None: Its plate within a moment, it takes turns with its marker
        """
        for _ in self.loop(timeout=seconds, skip_first=False):
            signs = rare_plates(self.device.image)
            if signs:
                return min(signs, key=lambda sign: math.dist(sign.body, CROSSHAIR))
        return None

    def rare_step_off(self, empty):
        """
        Before star-link: at arm's length its plate is above the picture there and its body beside it, no aim gets on it
        (12-28). She runs until RARE_STAND metres are between them, over floor of the map only. Nothing is hit.

        Args:
            empty (bool): If the aim before this found nothing: near enough to be too close then, or not seen at all

        Returns:
            bool: If she went. Not in a fight, not without her place and view, nor without a free way

        Pages:
            in: page_main
            out: page_main, on foot
        """
        if self.is_special_hidden():
            return False
        sign = self.rare_plate()
        if sign is None and (not empty or self.sign_markers()):
            # Its marker is out close by
            return False
        if sign is not None and sign.scale < RARE_CLOSE[bool(empty)]:
            return False
        mesh = load_navmesh(self.minimap.plane) if self.minimap.plane else None
        fix = self.field_search_fix(seconds=MINIMAP_SECONDS) if mesh is not None else None
        if fix is None or mesh.vertex_y is None or mesh.tags is None:
            logger.info('珍迹 kibo: too close to aim, her place or the map is not known, no step back')
            return False
        here, view = tuple(fix.position), self.special_camera(fix.camera)
        # Without its plate straight back from where she looks
        ahead, right = sign.place if sign is not None else (0.5, 0.)
        turn = math.radians(view)
        kibo = (here[0] + ahead * math.sin(turn) + right * math.cos(turn),
                here[1] + ahead * math.cos(turn) - right * math.sin(turn))
        metres = distance(here, kibo)
        away = math.degrees(math.atan2(here[0] - kibo[0], here[1] - kibo[1]))
        height = self.nav_height_here(here)
        # Hers may not be known, and the ground have more than one layer: that of its place of the data then
        heights = (height,) if height is not None else (None, rare_height(self.minimap.plane, here))
        home, looks = self._rare_home or here, 0
        for turn in RARE_STEP_TURNS:
            heading, aside = (away + turn) % 360, metres * math.sin(math.radians(turn))
            # So far that way that RARE_STAND metres are between them
            way = math.sqrt(max(RARE_STAND ** 2 - aside ** 2, 0.)) - metres * math.cos(math.radians(turn))
            free = max(floor_ahead(mesh, here, heading, way + SEARCH_STOP, height=y) for y in heights) - SEARCH_STOP
            way, east, north = min(way, free), math.sin(math.radians(heading)), math.cos(math.radians(heading))
            if way < RARE_STEP_LEAST or distance((here[0] + way * east, here[1] + way * north), home) > RARE_ROAM:
                continue
            if looks >= RARE_STEP_WAYS:
                break
            looks += 1
            if abs(angle_diff(heading, view)) > RARE_STEP_VIEW:
                if not self.special_look_aside(angle_diff(heading, view)):
                    view = None
                    break
                view = heading
                self.device.screenshot()
            if self.is_special_hidden():
                break
            if self.rare_way_taken(heading, view):
                continue
            logger.info(f'珍迹 kibo: {metres:.0f} m off, too close to aim, {way:.0f} m to {heading:.0f}'
                        + ('' if sign is None else f', its plate {sign.scale:.2f}'))
            self.special_step('step back')
            self.joystick.camera = view
            self._rare_home = home
            self.joystick.hold(heading, way / SEARCH_RUN, run=True)
            self.special_here()
            self._special_at, self._special_guess = kibo, False
            self.special_turn()
            return True
        logger.info('珍迹 kibo: too close to aim, no free way off')
        if looks and view != fix.camera:
            # It is where it was, the view looks along a way
            self._special_at, self._special_guess = kibo, False
            self.special_turn()
        return False

    def rare_way_taken(self, heading, view):
        """
        Args:
            heading (float): World bearing of a way
            view (float): Of the camera

        Returns:
            bool: If another kibo stands there on this screenshot: it would fight, or get the card
        """
        image = self.device.image
        for plate in guard_plates(image):
            off = view + math.degrees(math.atan2(plate.icon[0] - CROSSHAIR[0], VIEW_FOCAL)) - heading
            if abs(angle_diff(off, 0)) <= RARE_STEP_ASIDE and has_label(image, plate) \
                    and not is_rare_part(plate_name(image, plate)):
                return True
        return False

    def rare_target(self):
        """
        Its plate or its bar. Only they let a card fly, its marker leads there

        Returns:
            tuple[tuple[int, int], str] | None:
        """
        signs = rare_plates(self.device.image)
        if signs:
            return min(signs, key=lambda sign: math.dist(sign.body, CROSSHAIR)).body, 'plate'
        bar = self.rare_bar_sign()
        return (bar[0].body, 'bar') if bar else None

    def rare_bar(self):
        """
        Returns:
            EnemyBar | None: Its HP bar: the only one on screen, with the level of its plate above it. Not that of an
                elite, bar_share() reads 2.4 times too much on it (12-28), so nothing is hit by that
        """
        image = self.device.image
        bars = enemy_bars(image)
        if len(bars) != 1:
            return None
        found = re.search(r'(\d{1,3})$', self.rare_bar_text(bars[0], RARE_BAR_LEVEL))
        return bars[0] if found and int(found.group(1)) == self._rare_level else None

    def rare_bar_text(self, bar, area):
        """
        Returns:
            str: What stands above an HP bar
        """
        x1, y1, x2, y2 = area
        return Ocr((max(bar.x + x1, 0), max(bar.y + y1, 0), bar.x + x2, max(bar.y + y2, 1)),
                   name='OCR_BAR_LEVEL').ocr_single_line(self.device.image).strip()

    def rare_bar_elite(self):
        """
        Returns:
            EnemyBar | None: Its HP bar as an elite, also next to those of others that fight: the only one with its
                level and the word ELITE. For cards only
        """
        own = []
        for bar in enemy_bars(self.device.image):
            text = self.rare_bar_text(bar, RARE_BAR_ELITE)
            found = re.search(r'Lv\D{0,2}(\d{1,3})\s*E\s*L\s*I', text, re.IGNORECASE)
            if found and int(found.group(1)) == self._rare_level:
                own.append(bar)
        return own[0] if len(own) == 1 else None

    def rare_bar_sign(self):
        """
        Returns:
            list[RareSign]: Its HP bar, which its name gave way to when it was hit, by her or by a card
        """
        bar = self.rare_bar() or self.rare_bar_elite() if self._rare_share or self._rare_awake else None
        if bar is None:
            return []
        x, y = bar.center
        return [RareSign((x, y), (x, y + RARE_BAR_BODY))]

    def rare_level(self):
        """
        Returns:
            int: Level on its plate, 0 if unreadable or the plate is not that of a plain one
        """
        for _ in self.loop(timeout=RARE_PLATE_SECONDS, skip_first=False):
            signs = rare_plates(self.device.image)
            if not all(sign.is_plain for sign in signs):
                return 0
            for sign in signs:
                x, y = sign.point
                left, near, half = (int(round(d * sign.scale)) for d in (50, 9, 9))
                text = Ocr((max(x - left, 0), max(y - half, 0), x - near, y + half),
                           name='OCR_PLATE_LEVEL').ocr_single_line(self.device.image)
                found = re.search(r'(\d{1,3})', text)
                if found:
                    return int(found.group(1))
        return 0

    def rare_beatable(self):
        """
        Returns:
            bool | None: If the team is strong enough for it. None for cards only: a level is not known, or the team
                is so far above it that the first hit could be too much
        """
        level = self._rare_level = self.rare_level()
        self.config.GrowTeamLevel.update()
        team = int(self.config.GrowTeamLevel.Value or 0)
        logger.attr('RareLevel', f'kibo {level}, team {team}')
        if not level or not team or team - level > RARE_LEVEL_BELOW:
            return None
        return level <= team + RARE_LEVEL_MARGIN

    def rare_count(self, plane):
        """
        One more try at the kibo of a map, kept before it starts: it may end in an error, 「wait」 always does.
        """
        if plane in RARE_SPOTS:
            row = self.rare_record.row(plane)
            row['tries'] = row.get('tries', 0) + 1
            if special_reaction(self.config, RARE) == 'wait':
                row['state'] = 'done'
            self.rare_record.save()

    def rare_count_back(self, plane):
        """
        What rare_count() counted was no try: nothing could be caught, whatever was done
        """
        if plane in RARE_SPOTS:
            row = self.rare_record.row(plane)
            row['tries'] = max(row.get('tries', 0) - 1, 0)
            self.rare_record.save()

    def rare_count_empty(self, plane):
        """
        A try without a hit and without a card used up says nothing about the kibo: it is not one of the CATCH_TRIES,
        for the first EMPTY_TRIES of a refresh. Those after them count, she does not go there for ever.
        """
        if plane not in RARE_SPOTS:
            return
        row = self.rare_record.row(plane)
        if row.get('empties', 0) >= EMPTY_TRIES:
            return
        row['empties'] = row.get('empties', 0) + 1
        logger.info(f'珍迹 kibo: no card was used up, not counted as a try ({row["empties"]}/{EMPTY_TRIES})')
        self.rare_count_back(plane)

    def rare_told(self, plane):
        """
        Returns:
            bool: If the player was told of the kibo of a map before, since the last refresh. From now on yes
        """
        if plane not in RARE_SPOTS:
            return False
        row = self.rare_record.row(plane)
        told, row['told'] = row.get('told', False), True
        self.rare_record.save()
        return told

    def rare_week_done(self, plane):
        """
        Args:
            plane (int): Map of the kibo, the character can be on another one

        Returns:
            bool: If this week's star-links of this species are used up, by the record of what APC caught
        """
        caught = rare_week_caught(self.config, plane)
        logger.attr('RareWeek', f'{plane} {caught}/{RARE_WEEK}')
        return caught >= RARE_WEEK

    def rare_min_rate(self):
        """
        Returns:
            float: Percent below which no card flies, a 珍迹 one is weakened first then. 0 to throw at any rate
        """
        return 0. if not self._rare or self._rare_hits_over else float(self.config.SpecialKibo.RareRate)

    def rare_alone(self):
        """
        Returns:
            bool: If a hit can only be at the 珍迹 kibo. Before the first one: its own sign ahead, no HP bar and no
                special kibo on any look, and its plain name on two. After it: its HP bar and no second one. Never a
                level tag of anything else
        """
        if self._rare_share:
            bar = None if self.special_near() else self.rare_bar()
            return bar is not None and self.rare_labels(bar)
        ahead, plain = False, 0
        watched = Timer(RARE_ALONE_SECONDS).start()
        for _ in self.loop(timeout=RARE_PLATE_SECONDS, skip_first=False):
            image = self.device.image
            if self.special_near() or enemy_bars(image):
                return False
            plates = rare_plates(image)
            if not all(sign.is_plain for sign in plates):
                return False
            if any(plate_word(image, KiboPlate(sign.point, 1., sign.scale)) for sign in plates):
                return False
            plain += bool(plates)
            signs = self.sign_markers() or plates
            if signs:
                ahead = any(not sign.side and abs(sign.point[0] - 640) <= RARE_HIT_REACH for sign in signs)
            if watched.reached() and plain >= 2:
                return ahead and self.rare_labels()
        return False

    def rare_labels(self, bar=None):
        """
        Args:
            bar (EnemyBar | None): Its own HP bar, with a level above it

        Returns:
            bool: If every level tag on screen is its own. The 火岩灵 next to it have one without the icon of a kibo
        """
        return all(is_rare_plain(label.name)
                   or bar is not None and abs(label.x - bar.x) <= 40 and 0 <= bar.y - label.y <= 40
                   for label in read_labels(self.device.image))

    def rare_settled(self, seconds):
        """
        Its HP after a hit, whose parts land one after the other.

        Args:
            seconds (float): Within which a part can still land

        Returns:
            float: Share, 0 if its bar is not in sight or does not come to rest
        """
        share, seen = 0., Timer(seconds).start()
        still = Timer(RARE_SETTLE_SECONDS, count=2)
        for _ in self.loop(timeout=RARE_SETTLE_LIMIT):
            bar = self.rare_bar()
            # Late pictures agree on the HP from before the hit
            now = bar_share(self.device.image, bar) if bar is not None and not self.is_picture_late() else 0.
            if not now or abs(now - share) > 0.01:
                share = now
                still.reset()
                if not now and seen.reached():
                    return 0.
                continue
            if seen.reached() and still.reached():
                return share
        return 0.

    def rare_calmed(self):
        """
        Back at it after its fight ended. With its name again it is as before the first hit, its HP may be full: a hit
        needs what the first one needed. With its bar still there the measuring goes on.
        """
        if self._rare_share and rare_plates(self.device.image):
            self._rare_share, self._rare_before = 0., 1.

    def rare_weaken(self):
        """
        A few single hits, each one measured: no skill, no ultimate, no kibo. Once they are over, by a strong one, a
        short bar or anything else that could be hit, only cards are thrown.

        Pages:
            in: page_main
            out: page_main
        """
        for _ in range(RARE_HITS):
            if self.is_picture_late():
                logger.info('[RareWeaken] the picture is late, no hit now')
                return
            if self._rare_hits >= RARE_HITS_MAX or not self.rare_alone():
                logger.info('[RareWeaken] no more hits, cards only')
                self._rare_hits_over = True
                return
            if not self.is_field_locked_on():
                self.field_tap(FIGHT_LOCKON)
            if self._rare_share:
                # Read again: what landed late belongs to the hit before
                if self.rare_too_low(self.rare_settled(0)):
                    self._rare_hits_over = True
                    return
                self._rare_before = self._rare_share
            if self.is_picture_late():
                logger.info('[RareWeaken] the picture is late, no hit now')
                return
            self.field_attack(taps=1)
            self._rare_hits += 1
            # Its name goes, and its HP may not be readable then: its bar is its sign all the same
            self._rare_awake = True
            after = self.rare_settled(RARE_HIT_SECONDS)
            if not after and not self._rare_share and self._special_at is not None and self.rare_alone():
                # It still has its name: the hit did not reach it
                self.goto(Waypoint(self._special_at, threshold=RARE_HIT_METRES, timeout=8))
                continue
            logger.info(f'[RareWeaken] HP {self._rare_before:.0%} -> {after:.0%}')
            if self.rare_too_low(after):
                self._rare_hits_over = True
                return

    def rare_too_low(self, after):
        """
        Args:
            after (float): Share of its HP now, 0 if unreadable: it fled, died, or an effect hides the bar

        Returns:
            bool: If the next hit may be too much, one twice as strong as the strongest so far
        """
        self._rare_share = after or self._rare_share
        self._rare_strongest = max(self._rare_strongest, self._rare_before - after)
        return not after or self._rare_strongest > RARE_HIT_SHARE \
            or after <= max(RARE_LOW_SHARE, self._rare_strongest * 2 + 0.05)

    """
    Entry
    """

    def special_wait(self, kind):
        self.special_report('seen', kind, ('APC 已停下，等你上线处理', 'stopped, waiting for you',
                                          'APC は停止し、ご自身の対応を待っています'))
        raise RequestHumanTakeover('附近有特殊奇波，按设置停下等玩家处理 / Special kibo near, stopped for the player')

    def special_reactions(self):
        """
        Returns:
            set[str]: What the player chose for the three kinds with a marker
        """
        return {special_reaction(self.config, kind) for kind in ('OffColor', 'Flash', 'StarColor')}

    def special_place_keep(self, plane, place, tried=True):
        """
        Write down where it is, before anything can go wrong.

        Args:
            plane (int):
            place (tuple[float, float] | None): World (x, z)
            tried (bool): If a try begins. That at the row special_back() goes to is counted already
        """
        places = SpecialPlaces.for_config(self.config)
        before = {id(row): dict(row) for row in places.places}
        row = places.add(plane, place, apart=self._special_tried)
        if row is None:
            return
        self._special_before = before.get(id(row))
        if self._special_before is not None and places.key(self._special_before) == self._special_goal:
            self._special_goal_tried = True
        elif tried:
            places.count(row)
        self._special_row = places.key(row)
        places.save()

    def is_special_walked(self):
        """
        Returns:
            bool: If this is the one that special_all() left a moment ago, somewhere else now: nothing else shows, and
                it has the same name. The player's cards are for one try
        """
        left = [key for key, who in self._special_tried.items() if who == self._special_who]
        if not left or not self._special_alone or not all(self._special_who):
            return False
        logger.info(f'Special kibo: {self.special_name} again, it walked. No second try')
        places = SpecialPlaces.for_config(self.config)
        # One row, moved here, or none if the last try ended it
        self._special_again = any(places.find(key) is not None for key in left)
        self._special_tried = {key: who for key, who in self._special_tried.items() if key not in left}
        return True

    def special_place_no_try(self):
        places = SpecialPlaces.for_config(self.config)
        row = places.find(self._special_row)
        if row is not None:
            places.no_try(row)
            places.save()

    def special_place_named(self):
        """
        Which one it is as far as that is known now, by its plate, its showcase and its place. If another one stood at
        the place that was taken for its own, that row is again what it was, and this one has a row of its own.
        """
        places = SpecialPlaces.for_config(self.config)
        row, (species, kind) = places.find(self._special_row), self._special_who
        other, found = self._special_before, self.special_found()
        if row is None:
            return
        # Without a name: two at one time are two, and it stands where the other one can not be
        apart = other is not None and self._special_most > 1 and not (other['species'] or other['kind']) \
            and found is not None and distance(found, (other['x'], other['z'])) > APART_METRES
        if other is None or not apart and not is_other(other, species, kind):
            row.update(species=species or row['species'], kind=kind or row['kind'])
        else:
            logger.info(f'Special kibo: not the one that was left near here, {other}')
            row.update(species=species, kind=kind, y=None, tries=1, empty=0)
            places.places.append(other)
            self._special_before = None
            if places.key(other) == self._special_goal:
                self._special_goal_tried = False
        places.save()

    def special_place_end(self, plane):
        """
        After a try: its place as it is known now, or none. The rows of others stay.

        Args:
            plane (int): Where it was seen
        """
        self.special_place_named()
        places = SpecialPlaces.for_config(self.config)
        row = places.find(self._special_row)
        if row is None:
            return
        if self._special_over or not (self._special_again or self._special_no_room):
            places.remove(row)
        else:
            if self._special_at is not None and not self._special_guess and self.minimap.plane == plane:
                places.move(row, self._special_at, y=self._special_y)
            row['seen'] = int(time.time())
            if self._special_no_room:
                places.no_try(row)
            elif not self._special_whole:
                places.nothing_told(row)
            # Seen from elsewhere before, and never two at one time: that was this one
            for same in self.special_place_same(places, row) if self._special_most < 2 else ():
                row.update({name: max(same[name], row[name]) for name in ('tries', 'tried', 'empty')})
                row['y'] = same['y'] if row['y'] is None else row['y']
                places.remove(same)
            if self._special_floats:
                places.last_try(row)
            if self._special_no_more:
                places.no_more(row)
            self._special_row = places.key(row)
        places.save()

    def special_place_same(self, places, row):
        """
        Returns:
            list[dict]: The other rows that may be the same kibo
        """
        return [other for other in places.near(
            row['plane'], (row['x'], row['z']), species=row['species'], kind=row['kind'])
            if other is not row and places.key(other) not in self._special_tried]

    def special_place_alone(self, plane, place):
        """
        One was caught here and from the mount no other one shows: rows close by that may be the same one end too.

        Args:
            plane (int):
            place (tuple[float, float] | None): Where it was caught
        """
        if place is None:
            return
        places = SpecialPlaces.for_config(self.config)
        species, kind = self._special_who
        for row in places.near(plane, place, species=species, kind=kind):
            if places.key(row) not in self._special_tried:
                places.remove(row)
        places.save()

    def special_places_here(self):
        """
        The kibo house is full, nothing more can be caught: each one that shows from the mount has its place written
        down, for when there is room (12-26 04:08: three stood there, one had a row).

        Pages:
            in: page_main
            out: page_main, on foot
        """
        sights = [sight for sight in self.special_sights() or () if sight.position is not None]
        places = SpecialPlaces.for_config(self.config)
        row, found = places.find(self._special_row), self.special_found()
        if row is not None and found is None and sights:
            # Seen in passing, its marker at the edge told the side only
            own = min(sights, key=lambda sight: distance(sight.position, (row['x'], row['z'])))
            places.move(row, own.position)
            found = own.position
        keys = [*self._special_tried, *([places.key(row)] if row is not None else [])]
        for sight in sights:
            if found is not None and distance(sight.position, found) <= APART_METRES:
                continue
            other = places.add(sight.plane, sight.position, apart=keys)
            keys.append(places.key(other))
            special_left_add(sight.plane, sight.position)
            logger.warning(f'这里还有一只特殊奇波，位置记下了 / Another special kibo here, its place is kept: {other}')
        places.save()

    def special_sights(self):
        """
        The special kibo near here, from the mount. One has one marker: two at one time are two.

        Returns:
            list[SpecialSight] | None: Each with its place if that can be told. None if a fight hides them

        Pages:
            in: page_main
            out: page_main, on foot
        """
        self._special_most = 0
        first = self.special_check_look()
        if first is None and self.is_special_hidden():
            self.ensure_on_foot()
            return None
        sights = []
        if first is not None:
            if first.marker is not None and first.marker.side in ('up', 'down'):
                # Turned to, it is above or below the picture
                first = replace(first, marker=replace(first.marker, side=''))
            if first.marker is not None and self._special_most > 1:
                # The figure on the minimap may be that of another one
                first = replace(first, on_minimap=None, on_rim=False)
            sights += [first] if first.position is not None else []
        for turn in range(SIGHT_TURNS + 1):
            if len(sights) >= self._special_most:
                break
            if turn:
                self.special_look_aside(SIGHT_TURN)
                self.special_marker()
            camera, known = self.special_camera(self.special_here().camera), list(sights)
            for marker in self.sign_markers():
                sight = SpecialSight(marker, self.minimap.plane, self.minimap.position, camera)
                if sight.position is not None and all(
                        distance(other.position, sight.position) > APART_METRES for other in known):
                    sights.append(sight)
        self.ensure_on_foot()
        logger.info(f'Special kibo: {self._special_most} at one time from the mount, places '
                    f'{[tuple(round(n, 1) for n in sight.position) for sight in sights]}')
        return sights or ([first] if first is not None else [])

    def special_others(self):
        """
        Returns:
            list[SpecialSight] | None: special_sights() without those left a while ago, nearest first

        Pages:
            in: page_main
            out: page_main, on foot
        """
        sights, here = self.special_sights(), self.minimap.position
        if sights is None:
            return None
        sights = [sight for sight in sights if not (
            sight.left if sight.position is None
            else is_special_left(sight.plane, sight.position, metres=APART_METRES))]
        return sorted(sights, key=lambda sight: math.inf if None in (sight.position, here)
                      else distance(sight.position, here))

    def special_leave(self, sight):
        """
        The walks of this task leave it alone now: the player's limits are for one try.

        Args:
            sight (SpecialSight | None): As it was seen first
        """
        plane, place = (sight.plane, sight.position) if sight is not None else (self.minimap.plane, None)
        if self.minimap.plane == plane:
            # Not after a revive on another map
            place = place or self.minimap.position
        now = time.time()
        for known in (place, self.special_found()):
            special_left_add(plane, known, now=now, stood=self.special_stands())

    def special_all(self, sight):
        """
        special_run(), then the others that stand near, before the walk or a teleport takes her away: 12-26 05:40 three
        of them showed at one time, she left after the first.

        Args:
            sight (SpecialSight | None): What the walk or the fight saw

        Returns:
            str: As special_run(), 'left' if one of them was left

        Pages:
            in: page_main
            out: page_main, on foot
        """
        results, self._special_all_on, self._special_tried, self._special_alone = [], True, {}, False
        while len(results) < ALL_TRIES:
            result = self.special_run(sight)
            results.append(result)
            if result not in ('caught', 'gone'):
                self.special_leave(sight)
                if self._special_row is not None:
                    self._special_tried = {**self._special_tried, self._special_row: self._special_who}
            if self._special_end == 'box_full':
                self.special_places_here()
                break
            if (result == 'gone' or self._special_end in ENDS_ALL or 'catch' not in self.special_reactions()
                    or result != 'caught' and self._special_most < 2):
                break
            plane, place = self.minimap.plane, self.special_found()
            others = self.special_others()
            if not others:
                if others is not None and result == 'caught':
                    self.special_place_alone(plane, place)
                break
            sight, self._special_alone = others[0], self._special_most < 2
            logger.warning(f'这里还有一只特殊奇波 / Another special kibo is here: {sight.marker or "on the minimap"}, '
                           f'at {sight.position}')
        self._special_all_on, self._special_tried, self._special_alone = False, {}, False
        if self._special_over and self.kibo_follower_was_out and self.is_in_main():
            self.follower_set(True)
        return 'left' if 'left' in results else results[-1]

    def special_run(self, sight=None):
        """
        React to a special kibo near.

        Args:
            sight (SpecialSight | None): What the walk or the fight saw

        Returns:
            str: 'caught', 'gone' if it is not here any more, 'left'

        Raises:
            RequestHumanTakeover: If the player chose to be waited for

        Pages:
            in: page_main
            out: page_main, on foot
        """
        logger.hr('Special kibo', level=1)
        if sight is None:
            seen = 'called without a sight'
        elif sight.marker is None:
            seen = 'seen on the minimap'
        else:
            seen = f'seen by its {type(sight.marker).__name__}'
        self.special_steps_clear(seen)
        self._special_plate = self._special_thrown = None
        self._special_at = self._special_seen = self._special_icon = None
        self._special_end, self._special_most, self._special_who = '', 0, (0, '')
        self._special_row = self._special_before = None
        self._special_height = 0.
        self._special_y = self._special_floats_from = None
        self._special_floats = False
        self._special_side = 0
        self._special_aside, self._special_off, self._special_elite = (0., 0.), False, None
        self._special_zero_why, self._elite = '', None
        self._special_stood, self._special_looked = (), (None, 0)
        self._special_ways, self._special_read = 0, None
        marker = getattr(sight, 'marker', None)
        self._special_far_off = getattr(marker, 'distance', 0) > MARKER_RANGE
        here = getattr(sight, 'here', None)
        if isinstance(marker, SpecialMarker) and 0 < marker.distance <= MARKER_FAR and here is not None:
            # Seen on two looks
            self._special_read = tuple(here), marker.distance, 1
        self.special_name = ''
        self.special_votes = NameVotes(game_lang())
        self.special_place = None
        self.special_shot = self.special_frame('marker')
        every = {'catch'} if self._elite_ordered else self.special_reactions()
        if every == {'notify'}:
            self.special_face()
            zh, en, ja = self.special_place or ('', '', '')
            self.special_report('seen', '', (
                (f'它在{zh}。' if zh else '') + '只提醒，没有靠近，也没有攻击',
                (f'it is {en}; ' if en else '') + 'only told you, not approached, not attacked',
                (f'場所は{ja}です。' if ja else '') + 'お知らせだけです。近づかず、攻撃もしていません'))
            return 'left'
        if every == {'wait'}:
            self.special_wait('')
        self.special_way_begin(getattr(sight, 'about', None))
        self._special_over, self._special_again = False, 'catch' in every
        plane = self.minimap.plane
        place = (sight.about if sight is not None else None) or self.minimap.position
        self._special_no_room = self._special_no_more = self._special_whole = False
        if self._special_again and SpecialPlaces.for_config(self.config).is_elite_over(plane, place):
            logger.info('Special kibo: an elite that was tried enough, it is the same one until the next reset')
            self._special_again = False
            self.special_end()
            return 'left'
        lost = LostCards.for_config(self.config).is_over(special=True)
        if self._special_again and (lost or kibo_box_is_full(self.config)):
            # Nothing can be caught: it stays where it is, its place is kept for when there is room, or for tomorrow
            self.special_place_keep(plane, place, tried=False)
            before = self._special_before
            if before is not None and SpecialPlaces.key(before) == self._special_goal:
                # special_back() counted it before the way
                self.special_place_no_try()
            self._special_again = False
            self.special_face()
            result = self.special_result('lost' if lost else 'box_full', '')
            self.special_end()
            return result
        if self._special_again:
            self.special_place_keep(plane, place)
        try:
            minutes = self.config.SpecialKibo.CatchMinutes
            self._special_limit = Timer(minutes * 60).start() if minutes > 0 else None
            self._special_guess = sight is not None and sight.on_rim
            if not self.special_follower_sure():
                return self.special_result('follower', '')
            marker = self.special_approach(sight.position if sight is not None else None)
            gone = rested = False
            fights = unsure = rounds = 0
            while marker is None:
                if self._special_limit is not None and self._special_limit.reached():
                    break
                end = self.special_unlimited_end(rounds)
                if end == 'stopped':
                    return self.special_result(end, '')
                if end or self._special_looked[1] >= SAME_LOOKS:
                    break
                rounds += 1
                if self.is_special_hidden():
                    # A fight hides it
                    fights += 1
                    if fights >= LOST_LOOKS:
                        break
                    self.special_withdraw()
                elif not rested and self.special_tired():
                    rested = True
                    self.special_withdraw()
                else:
                    gone = self.special_gone()
                    if gone:
                        # Looked for where it stood, or only somewhere near
                        self._special_again = self._special_at is None or self._special_guess
                        break
                    unsure += gone is None
                    if unsure >= LOST_LOOKS or self._special_floats:
                        break
                    logger.info('Special kibo: still here, once more')
                marker = self.special_approach()
            if marker is None:
                zh, en, ja = self.special_place or ('', '', '')
                if gone is not False:
                    action = ('看到过它，走过去没有找到', 'it was seen, not found there',
                              '見かけましたが、その場所に行くといませんでした')
                else:
                    action = (f'它还在，在{zh}，走不过去，没有抓到' if zh else '它还在附近，走不过去，没有抓到',
                              f'it is still there, {en}, no way to it, not caught' if en
                              else 'it is still near, no way to it, not caught',
                              f'まだ{ja}にいますが、近づけず捕獲できませんでした' if ja
                              else 'まだ近くにいますが、近づけず捕獲できませんでした')
                self.special_report('left', '', action)
                return 'left'
            self.special_name = self.special_name_here(marker)
            if not special_kind(self.special_name) and len(every) > 1:
                # The player chose by the kind: one more look, from another side
                again = self.special_approach(around=True)
                marker = again or marker
                self.special_name = self.special_name_here(again)
            if not special_kind(self.special_name) and self._elite_ordered:
                # Its plate was not read, its name over the bar was
                self.special_name = self._elite_ordered
            kind = special_kind(self.special_name)
            self.special_shot = self.special_frame(kind.lower() or 'unread') or self.special_shot
            logger.attr('SpecialKibo', f'{kind or "?"} {self.special_name!r}')
            self._special_who = species_told(self.special_name), kind
            if self.is_special_walked():
                return 'left'
            self.special_place_named()
            reaction = 'catch' if self.is_elite_ordered(kind) else special_reaction(self.config, kind)
            if reaction == 'wait':
                # The player takes over from here
                self._special_again = False
                self.special_wait(kind)
            if reaction != 'catch':
                # Unread it may be one to catch: from another side, another time
                self._special_again = not kind
                self.special_report('seen', kind, (
                    '只提醒，没有攻击', 'only told you, not attacked',
                    'お知らせだけです。攻撃していません') if kind else (
                    '看不清是异色、闪光还是星彩，所以只提醒，没有攻击',
                    'its kind could not be read, so only told you, not attacked',
                    '異彩・輝く・星彩のどれか判別できないため、お知らせだけです。攻撃していません'))
                return 'left'
            # Whether it is an elite is told on the way to it
            self.special_report('seen', kind, (
                '正在用星结卡抓；它是野外头目而且血量过高时，按你的设置先打残再抓',
                'catching it with cards; if it is a field elite with too much HP it is weakened first, as you chose',
                'ステラカードで捕獲中です。フィールドの強敵で HP が高すぎる場合は、設定どおり先に弱らせます')
                if self.is_elite_weaken_chosen(kind) else (
                '正在用星结卡抓，绝不攻击', 'catching it with cards, never attacked',
                'ステラカードで捕獲中です。攻撃は一切しません') if self.special_name else (
                '名字看不清，按特殊奇波处理：正在用星结卡抓，绝不攻击',
                'its name could not be read, taken as a special one: catching it with cards, never attacked',
                '名前を読み取れないため、特殊なキボとして扱います。ステラカードで捕獲中で、攻撃は一切しません'))
            result = self.special_catch(marker, kind)
            if result == 'zero' and self.is_elite_weakened(kind):
                self.special_report('seen', kind, (
                    '血量过高抓不了，按你的设置先打残再抓',
                    'its HP is too high for a card, weakened first as you chose',
                    'HP が高すぎて捕獲できないため、設定どおり弱らせてから捕獲します'))
                result = self.elite_weaken()
            if result == 'caught' and self.caught_kibo is None:
                self.special_caught_voted()
                kind = special_kind(self.special_name) or kind
            # What the player set ended it, that is the same at the next try
            self._special_again = result not in ('limit', 'no_card', 'box_full')
            self._special_no_more = result in ('zero', 'hard')
            self._special_no_room = result == 'box_full'
            self._special_whole = self._special_whole or result == 'far'
            return self.special_result(result, kind or special_kind(self.special_name))
        except Exception:
            self._special_whole = True
            raise
        finally:
            self.special_place_end(plane)
            self.special_end()

    def rare_run(self, position, counted=False):
        """
        React to a 珍迹 kibo known near: its mark on the big map, or its marker on the HUD.

        Args:
            position (tuple[float, float] | None): World (x, z), None if only its marker or its plate was seen
            counted (bool): If rare_count() was called for this try

        Returns:
            str: As special_run()
        """
        logger.hr('珍迹奇波', level=1)
        self.special_steps_clear('珍迹 known near' if position is not None else '珍迹 seen by its marker or plate')
        self._special_plate = self._special_thrown = None
        self._special_at = self._special_y = self._special_floats_from = None
        self._special_floats = self._special_guess = False
        self._special_side = self._special_ways = 0
        self._special_off, self._special_elite = False, None
        plane = self.minimap.plane
        if plane in RARE_SPOTS:
            self.special_name = KiboSpecies.instances[RARE_SPOTS[plane][0]].cn
        reaction = special_reaction(self.config, RARE)
        if reaction == 'weaken':
            full = kibo_box_is_full(self.config, old=True)
            if full or LostCards.for_config(self.config).is_over(special=True):
                # Not a card may fly
                if counted:
                    self.rare_count_back(plane)
                return self.special_result('box_full' if full else 'lost', RARE)
        if reaction != 'notify' and not counted:
            self.rare_count(plane)
        if reaction == 'wait':
            self.special_wait(RARE)
        if reaction != 'weaken':
            if self.rare_told(plane):
                logger.info(f'珍迹 kibo on {plane}: the player was told of this one')
                return 'left'
            self.special_report('seen', RARE, ('只提醒，没有靠近，也没有攻击',
                                               'only told you, not approached, not attacked',
                                               'お知らせだけです。近づかず、攻撃もしていません'), position=position)
            return 'left'
        if self.rare_week_done(plane):
            self.special_report('left', RARE, ('这周的两只已经抓完了，没有动手',
                                               'the two of this week are caught, left alone',
                                               '今週の2体は捕獲済みのため、手を出していません'))
            return 'left'
        self._special_over = False
        try:
            self._rare = True
            self._special_limit = None
            self.special_follower_away()
            self._rare_hits = self._rare_share = self._rare_strongest = self._rare_cards = 0
            self._rare_awake, self._rare_home = False, None
            self._rare_before = 1.
            if position is not None:
                self.world_goto(plane, position, threshold=CATCH_METRES + 2, height=rare_height(plane, position),
                                allow_teleport=False)
            if self.special_approach(position) is None:
                self.special_report('left', RARE, ('走到标记处没有看到它，没有攻击',
                                                   'not seen at its mark, not attacked',
                                                   'マークの場所にいませんでした。攻撃していません'))
                return 'left'
            self.special_shot = self.special_frame('rare')
            beatable = self.rare_beatable()
            if beatable is False:
                self.special_report('left', RARE, ('它比队伍等级高太多，没有动手',
                                                   'too far above the level of the team, left alone',
                                                   'チームよりレベルが高すぎるため、手を出していません'))
                return 'left'
            self._rare_hits_over = beatable is None
            self.special_report('seen', RARE, ('正在抓：成功率够就直接星结，不够才先打残',
                                               'catching it with cards, weakened first if the rate is too low',
                                               '捕獲中です。捕獲率が足りなければ、先に弱らせます'))
            result = self.special_catch(None, RARE)
            if result == 'special':
                self._rare = False
                return self.special_all(None)
            if result == 'box_full':
                self.rare_count_back(plane)
            elif result in ('left', 'gone') and not self._rare_cards and not self._rare_hits:
                self.rare_count_empty(plane)
            if result == 'caught' and self.caught_kibo is None and plane in RARE_SPOTS:
                # Its notice was not read (12-22). The number of the last lock may be of a kibo beside it
                record = self.kibo_catch_record()
                record.caught(RARE_SPOTS[plane][0])
                record.save()
            if result == 'caught' and self.caught_kibo is not None and self.caught_kibo.id == self.rare_species:
                self.rare_record.row(plane)['state'] = 'done'
                self.rare_record.save()
            return self.special_result(result, RARE)
        finally:
            self._rare = False
            self.special_end()

    def special_result(self, result, kind):
        actions = {
            'caught': ('已用星结卡抓到', 'caught with a star-link card', 'ステラカードで捕獲しました'),
            'gone': ('它不见了，没有抓到', 'it is gone, not caught', 'いなくなり、捕獲できませんでした'),
            'no_card': ('星结卡用到保留数量了，没有抓到，它可能还在原地',
                        'down to the cards kept back, not caught, it may still be there',
                        'カードが保留枚数まで減ったため、捕獲できませんでした。まだその場にいるかもしれません'),
            'box_full': ('奇波小屋满了，抓不了，它可能还在原地；腾出位置后 APC 会回来抓它',
                         'the kibo house is full, nothing can be caught, it may still be there; make room and APC '
                         'comes back for it',
                         'キボ小屋が満杯で捕獲できません。まだその場にいるかもしれません。'
                         '枠を空けると APC が捕まえに戻ります'),
            'knocked': ('它每次都把星结打断，没有抓到，它可能还在原地',
                        'it broke off every star-link, not caught, it may still be there',
                        'スターリンクを毎回中断され、捕獲できませんでした。まだその場にいるかもしれません'),
            'weak': ('队伍血量太低，没能恢复，没有抓到，它可能还在原地',
                     'the team is too low and could not be healed, not caught, it may still be there',
                     'チームの HP が低く回復できなかったため、捕獲できませんでした。まだその場にいるかもしれません'),
            'limit': ('用掉的星结卡到设置的上限了，没有抓到，它可能还在原地',
                      'as many cards thrown as you set, not caught, it may still be there',
                      '設定した上限までカードを使いましたが、捕獲できませんでした。まだその場にいるかもしれません'),
            'crowded': ('别的奇波一直挡着它，小屋又放不下两只，没有扔卡，它可能还在原地；腾出位置更容易抓到它',
                        'another kibo stands before it from every side and the kibo house has no room for two, '
                        'no card thrown, it may still be there; make room, that makes it easier to catch',
                        'ほかのキボが前をふさぎ、小屋に2体分の空きもないため、カードを投げていません。'
                        'まだその場にいるかもしれません。枠を空けると捕まえやすくなります'),
            'zero': ('它的星结成功率是 0%，没有扔卡，也没有攻击',
                     'its catch rate is 0%, no card thrown, not attacked',
                     '捕獲率が 0% のため、カードを投げず、攻撃もしていません'),
            'refunded': (f'连续 {REFUNDS_IN_ROW} 张卡都没碰到它，飞回来了，没有抓到，它可能还在原地',
                         f'{REFUNDS_IN_ROW} cards in a row came back without touching it, not caught, it may still be '
                         f'there',
                         f'カードが{REFUNDS_IN_ROW}枚続けて当たらずに戻り、捕獲できませんでした。'
                         f'まだその場にいるかもしれません'),
            'lost': ('连续太多张星结卡没有抓到特殊奇波，今天不再对它们扔卡，它可能还在原地',
                     'too many star-link cards in a row caught no special kibo, none at them today any more, it may '
                     'still be there',
                     '特殊なキボに連続で多くのカードを使っても捕獲できなかったため、今日はもう使いません。'
                     'まだその場にいるかもしれません'),
            'far': ('从它的警戒范围外面，每个方向都锁不住它，没有扔卡，也没有攻击',
                    'no lock on it from any side outside the range it attacks at, no card thrown, not attacked',
                    '警戒範囲の外からはどの方向でもロックできず、カードを投げず、攻撃もしていません'),
            'hard': ('再打一下可能把它打死，所以停手了，没有抓到，它的血会回满',
                     'one more strike might have killed it, so it was left, not caught; it gets its HP back',
                     '次の一撃で倒してしまうおそれがあるため、攻撃をやめて離れました。捕獲できていません。'
                     'HP は元に戻ります'),
            'unsure': ('打的时候名字、血量或周围有一样看不清，所以停手离开了，没有抓到，它可能还在原地',
                       'its name, its HP or what stood around could not be read in the fight, so it was left, not '
                       'caught, it may still be there',
                       '戦闘中に名前・HP・周囲のどれかを読み取れなかったため、攻撃をやめて離れました。'
                       '捕獲できていません。まだその場にいるかもしれません'),
            'no_bar': ('打到一半它的血条不见了，没有抓到：可能被打死了，也可能脱离战斗回了原位',
                       'its HP bar went away in the fight, not caught: it may have been killed, or it went back to '
                       'its place',
                       '戦闘中に HP ゲージが消え、捕獲できませんでした。倒してしまったか、'
                       '戦闘を離れて元の場所に戻った可能性があります'),
            'follower': ('出战奇波收不回来，它会攻击特殊奇波，所以没有靠近，它可能还在原地',
                         'your own kibo could not be put away and would attack it, so not approached, it may still be '
                         'there',
                         '出撃中のキボを戻せず、攻撃してしまうおそれがあるため、近づいていません。'
                         'まだその場にいるかもしれません'),
            'left': ('试了很多次没有抓到，它可能还在原地', 'many tries, not caught, it may still be there',
                     '何度も試しましたが、捕獲できませんでした。まだその場にいるかもしれません'),
            'stopped': ('收到停止请求或快到每日重置，先离开了它，它可能还在原地',
                        'left for a stop or the daily reset, it may still be there',
                        '停止の指示か日付の更新が近いため、離れました。まだその場にいるかもしれません'),
        }
        if result == 'zero' and self._special_zero_why == 'level':
            actions[result] = ('等级过高，星结成功率是 0%，没有扔卡，也没有攻击',
                               'its level is too high, the catch rate is 0%, no card thrown, not attacked',
                               'レベルが高すぎて捕獲率が 0% のため、カードを投げず、攻撃もしていません')
        elif result == 'zero' and self._special_zero_why:
            from tasks.combat.boss_catch import boss_catch_hp_ratio
            zh = en = ja = ''
            if (elite := self._special_elite) is not None:
                most, last = f'{boss_catch_hp_ratio(elite):.0%}', len(elite.hp_bars) > 1
                zh = f'要先打到{"最后一管血的" if last else ""} {most} 以下才抓得到，'
                en = f': it can only be caught below {most} {"of its last HP bar" if last else "HP"}'
                ja = f'{"最後の HP ゲージ" if last else "HP"}を {most} 未満にすると捕獲できます。'
            actions[result] = (f'血量过高，星结成功率是 0%，{zh}没有扔卡，也没有攻击',
                               f'its HP is too high, the catch rate is 0%{en}, no card thrown, not attacked',
                               f'HP が高すぎて捕獲率が 0% です。{ja}カードを投げず、攻撃もしていません')
        if result == 'zero' and self._elite is not None:
            actions[result] = ('打到能抓的血量了，星结成功率还是 0%，没有扔卡',
                               'weakened to the HP it can be caught at, its catch rate is still 0%, no card thrown',
                               '捕獲できる HP まで弱らせましたが、捕獲率は 0% のままで、カードを投げていません')
        if result == 'zero' and self._rare:
            # That one may have been hit before
            actions[result] = tuple(text.replace('，也没有攻击', '').replace(', not attacked', '')
                                    .replace('投げず、攻撃もしていません', '投げていません')
                                    for text in actions[result])
        if result not in ('caught', 'gone') and self.special_place:
            (zh, en, ja), place = actions[result], self.special_place
            actions[result] = f'{zh}（{place[0]}）', f'{en} ({place[1]})', f'{ja}（{place[2]}）'
        if result not in ('caught', 'gone') and self.is_special_elite():
            (zh, en, ja), end = actions[result], datetime.fromtimestamp(next_reset()).strftime('%m-%d %H:%M')
            actions[result] = (f'{zh}。它是野外头目，最晚到 {end} 就会换成新的一只',
                               f'{en}. It is an elite of the open world, a new one stands there by {end} at the latest',
                               f'{ja}。フィールドボスなので、遅くとも {end} には新しい個体に入れ替わります')
        if result == 'caught' and self.caught_notice:
            # Only the species, without the tag: 黑白无安 for a 星彩 one (live 12-25). That is no 闪光
            if not self.is_special_caught():
                self.special_name = self.caught_name
        elif result == 'caught' and self.caught_name:
            # Its showcase tells the kind, 「星彩棕木鹿」; the plate of one that fights has no name
            self.special_name = self.caught_name
            if is_shiny_name(self.caught_name) or not kind:
                kind = special_kind(self.caught_name)
        elif result == 'caught' and not self.special_name and self.caught_kibo is None:
            actions[result] = ('已用星结卡抓到，名字看不清', 'caught with a star-link card, its name could not be read',
                               'ステラカードで捕獲しました。名前は読み取れませんでした')
        if result == 'caught' and not self._rare:
            self._special_who = (self.caught_kibo.id if self.caught_kibo is not None
                                 else species_told(self.special_name)), kind
        self._special_end = result
        if result == 'box_full':
            self.kibo_box_full_record().wait(f'{KIND_CN[kind]}奇波 {self.special_name}'.strip())
        self.special_report('caught' if result == 'caught' else 'left', kind, actions[result],
                            end=result in ('zero', 'refunded', 'lost'))
        self._special_over = result in ('caught', 'gone')
        return result if result in ('caught', 'gone') else 'left'

    def special_end(self):
        logger.attr('SpecialSteps', ' > '.join([*self._special_steps, 'over' if self._special_over else 'left']))
        self.kibo_card_stock().save()
        if self.kibo_follower_was_out:
            # Its throws, or the fight around it, hid the marker of another one until now
            self._special_fight_at = time.time()
        self.special_follower_back(over=self._special_over and not self._special_all_on)
