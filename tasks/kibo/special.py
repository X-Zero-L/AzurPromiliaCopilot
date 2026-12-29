"""
What every task of the open world does about a special kibo (异色 / 闪光 / 星彩, 珍迹): the look for its marker on the
world HUD (tasks/kibo/marker.py) on every walk and in every fight, and the player's reaction to it, the settings
SpecialKibo.OffColor / Flash / StarColor / Rare. World has SpecialWatch, so no task needs anything of its own:

    walk    World.world_hud_interrupts() -> is_special_marker stops the walk, handle_special_marker() reacts, the
            walk goes on. Seen for one look only, it is looked for again from the mount first
    fight   FieldWorldGuard.field_special_kibo() -> field_fight() lets go of every button and reacts

The reaction runs in SpecialKiboCatch (tasks/kibo/special_catch.py), a task object of its own on the same device.

A special kibo is never attacked. The one exception is a 珍迹 kibo without any tag or marker when the player chose
`weaken` for it.
"""
import math
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace

import numpy as np
from alasio.base.timer import Timer
from alasio.logger import logger

from module.base.lang import game_lang
from module.base.words import has_any_word
from module.exception import SCHEDULER_ERRORS
from module.turns import turn_stopped
from tasks.kibo.keywords.rare_spot import RARE_SPOTS
from tasks.kibo.lost_cards import LostCards
from tasks.kibo.marker import (
    MARKER_FAR, MARKER_RANGE, MARKER_RANGE_RIDE, MinimapSpecial, SpecialMarker, is_minimap_plain, marker_bearing,
    marker_turn, minimap_special, rare_markers, special_markers)
from tasks.kibo.shiny import RARE_SPECIES, is_rare_name, is_shiny_name  # noqa: F401 (some take it from here)
from tasks.kibo.special_plate import PlateSearch, SpecialPlate, special_fight_plates, special_plates
from tasks.kibo.special_record import ELITE_NEAR, SpecialPlaces, elite_at
from tasks.kibo.special_ride import SpecialRideLog
from tasks.map.control.state import is_riding
from tasks.map.control.waypoint import KeepOff, ensure_waypoints

# Seconds between two looks on the frames of a walk or a fight (~50 ms each); a hit is looked at again on the next
# frame, two in a row count
LOOK_INTERVAL = 1.
LOOK_CONFIRM = 2
# A yellow ring runs over the figure on the minimap about once a second and hides it for half of that: so long the
# second look is waited for
RING_SECONDS = 1.
# A fight hides the marker, the word SPECIAL above the HP bar tells it then (tasks/kibo/special_plate.py). Without a
# bar in sight the whole screen is looked at for it, at most every so many seconds
PLATE_INTERVAL = 3.
# With one too, in a thread (PlateSearch): above the bars alone it was read on 47 of 63 pictures of a fight that show
# it, the bar of a special kibo is missed as often as any other (12-23). Seconds between two searches, and how old the
# picture of a result may be: on a loaded host a search took up to 5 s (12-25), and a new picture has to confirm it
SEARCH_INTERVAL = 2.
SEARCH_OLD = 12.
# A special kibo that was left (the player's setting, no card, out of reach): its marker is not followed again within
# this many metres for this many seconds
LEFT_METRES = 50.
LEFT_SECONDS = 1800
# But a try that never came as near as its marker reaches on foot looked for it at the wrong place (live 12-25: 65 m,
# its marker showed again on the way back). Seen again it is tried again, so many tries in all
LEFT_TRIES = 3
# Two readings of the same marker, px
SAME_MARKER = 160
# Seen on one look only (12-24 08:03: twice at 115 m while she got on the mount, she rode past): the place is looked at
# again from the mount, the first one near it in LEFT_SECONDS. No fight is started near it for this many seconds
ONCE_SECONDS = 300
# Farther than this from where she saw it she was taken elsewhere, metres
ONCE_METRES = 150.
# So many looks from the mount in LEFT_SECONDS that found nothing: the next ones are only written down. Something else
# looks like the marker then (none did in 22 h of logs up to 12-24)
ONCE_CHECKS = 3
# A fight hides the marker, it comes back about 5 s after it (recordings of 12-20): seconds without a sign of a fight
# before its absence tells anything
FIGHT_HIDES = 6.
# The look for a special kibo before a fight (special_clear_scan): the game searches farther than on foot when the
# character gets on a mount (marker.py). Seconds watched after it, and how long and how far from there the result
# counts. Less than the 35 m of the marker on foot
CLEAR_WATCH = 4.
CLEAR_FRAMES = 5
CLEAR_SECONDS = 90
CLEAR_METRES = 30.
# Clients whose marker was seen in recordings: on another one a scan that saw nothing says nothing
SCAN_CLIENTS = ('cn',)
# The looks of the way here prove the same without a stop (is_special_seen_clear). Closer than about 12 m the marker is
# out, and a kibo that near may stand behind a tree with its plate: every place within COVER_METRES of her has to have
# been between LOOK_BLIND and LOOK_REACH on COVER_LOOKS looks of the last CLEAR_SECONDS, COVER_SECONDS from the first to
# the last: a stream that stands still shows one picture for seconds. Only looks from the mount: the
# marker reaches farther there (seen from 61 to 188 m, 12-23 10:46, on 25 pictures of 25 from the first on). A fight
# hides it, sometimes with nothing of the fight in the picture (12-23 17:36, chased by three), but not the figure on the
# minimap
COVER_METRES = 20.
COVER_LOOKS = 3
COVER_SECONDS = 2.
LOOK_BLIND = 14.
LOOK_REACH = 60.
# Two pictures closer in time may show the same moment, seconds. Her place is that of the picture before, and the mount
# flies on at so many metres a second (12-25 00:08, 128 m in 10.6 s): so much less counts as seen. Read longer ago it is
# none
LOOK_APART = .5
LOOK_PLACE = 1.
LOOK_SPEED = 12.
# Clients on which the absence of the marker on the way here proves anything. None: on 12-25 13:24 she got on 156 m from
# where a special kibo stood and flew there. At 79, 59, 47 and 35 m neither the marker nor the figure on the minimap
# showed; she got off and on again, 8 s after the last of these, and the marker was there on the first picture, at 28 m.
# The proof comes back when it is known what makes the marker show, and when no recording with one within LOOK_REACH
# counts as clear
LOOK_CLIENTS = ()
# A 珍迹 kibo has a marker of its own, no look is kept for that. It only stands at its places (RARE_SPOTS): nothing is
# proven this close to one, metres
RARE_AROUND = 50.

# A 珍迹 kibo of the census (its mark on the big map, tasks/stroll/census.py) this close to a walk is gone to, metres,
# if it was seen since this many seconds, looked up every so often
RARE_METRES = 80.
RARE_AGE = 2 * 86400
RARE_INTERVAL = 5.

# The way back to all special kibo that were left, before the first teleport of a task: after so many seconds no other
# place is begun, the next task goes on with them. A place took 35 to 570 s, half of them up to 185 s (12-25 and 12-26,
# twelve places): about three a task
BACK_SECONDS = 600
# Errors on the way that end it, not one place only
BACK_ERRORS = 2
# Ends of a try after which no other one is caught either: no card left, too many of them lost today, a stop or the
# reset, a team that nothing heals
ENDS_ALL = ('box_full', 'no_card', 'lost', 'stopped', 'weak')

# A way to an elite of the open world, which may be a special one itself (12-26 a 星彩 one, 12-24 most likely another):
# it ends so many metres off for a look, a landing too. On foot the marker shows from 35 m, an elite notices her within
# 10 m and walks 6 m about its place
ELITE_OFF = 22.
ELITE_LAND = 25.
ELITE_ALARM = 12.
ELITE_LOOK = 2.
# Until the HUD is back at the end of that way
ELITE_HUD = 5.
# Seconds a look counts, for a way that goes on after a stop. An elite is back 60 s after its fight (spawnerReborn 6|60)
# and that one may be special as well, one of 1,200 to 2,600 (pet_special_boss_prob): whoever stands there within these
# seconds is the one that was looked at
ELITE_SECONDS = 60
# id of WorldBoss -> time.time() of that look, for all tasks of the process
_ELITE_LOOKS = {}

# Seconds without a sign of a fight or a special kibo before the follower kibo comes out
FOLLOWER_QUIET = 1.
# Not empty while the follower kibo was to come out and stays away, for every task object like _LEFT. A WorldBoss in it
# is the elite it was put away for, see special_elite_look() and follower_elite_out()
_FOLLOWER_DUE = []

# Kinds, the settings of the same name, and the reactions
OFF_COLOR, FLASH, STAR_COLOR, RARE = 'OffColor', 'Flash', 'StarColor', 'Rare'
KIND_CN = {OFF_COLOR: '异色', FLASH: '闪光', STAR_COLOR: '星彩', RARE: '珍迹', '': '特殊'}

# (plane, x, z, time, places she stood at on the way) of the special kibo that were left, for all tasks of the process
_LEFT = []
# The same of the 珍迹 ones: none of these is why a 异色 / 闪光 / 星彩 one beside it stays
_RARE_LEFT = []
# The same of the signs seen for one look only
_ONCE = []
# The same of the ones that a plate told and that were gone in the catch: without their marker that is no proof. Nothing
# is struck there and no plate starts another search for a while, a marker that shows is one to go to
_PLATE_GONE = []
# When a look from the mount for one of these found nothing, time.time()
_ONCE_EMPTY = []


@dataclass
class SpecialSight:
    # Or its plate (SpecialPlate), None if only the minimap shows it
    marker: SpecialMarker | None
    plane: int
    # The player and the camera when it was seen, None if unknown
    here: tuple
    camera: float
    # Left a while ago (the player's setting, no card, out of reach): nothing is attacked, it is not followed again
    left: bool = False
    # Its place on the minimap, world (x, z), if it was seen there
    on_minimap: tuple = None
    # On its rim: only the direction is known, the kibo may be farther
    on_rim: bool = False

    @property
    def metres(self):
        """
        Returns:
            int: Of its marker or plate, 0 if none was read or if it is none a marker tells: one with 549 m read for 54
                was kept as another kibo 530 m off, and gone back to (12-25)
        """
        metres = self.marker.distance if self.marker is not None else 0
        return metres if metres <= MARKER_FAR else 0

    @property
    def position(self):
        """
        Returns:
            tuple[float, float] | None: Where the kibo is, world (x, z): by the minimap, which shows it on the mount
                whatever its height is, else the distance along the bearing of the marker. None if the position is
                unknown or the marker points off screen
        """
        if self.marker is None or self.on_minimap is not None and not self.on_rim:
            return self.on_minimap
        if self.on_minimap is not None and self.here is not None:
            # On the rim its direction, how far the marker tells
            farther = max(self.metres / max(math.dist(self.here, self.on_minimap), 1.), 1.)
            return (self.here[0] + (self.on_minimap[0] - self.here[0]) * farther,
                    self.here[1] + (self.on_minimap[1] - self.here[1]) * farther)
        if self.here is None or self.camera is None or not self.metres or self.marker.side:
            return None
        bearing = math.radians(marker_bearing(self.marker, self.camera))
        return (self.here[0] + self.metres * math.sin(bearing),
                self.here[1] + self.metres * math.cos(bearing))

    @property
    def about(self):
        """
        Returns:
            tuple[float, float] | None: `position`, for a marker at the edge of the screen its distance to that side
        """
        if self.position is not None or not self.metres or self.here is None or self.camera is None:
            return self.position
        bearing = math.radians(self.camera + marker_turn(self.marker))
        return (self.here[0] + self.metres * math.sin(bearing),
                self.here[1] + self.metres * math.cos(bearing))


COMPASS = ('北', '东北', '东', '东南', '南', '西南', '西', '西北')
COMPASS_JA = ('北', '北東', '東', '南東', '南', '南西', '西', '北西')
COMPASS_EN = ('north', 'north-east', 'east', 'south-east', 'south', 'south-west', 'west', 'north-west')


def special_where(metres, bearing, high=False, height=0.):
    """
    Args:
        metres (float): 0 if unread
        bearing (float): World bearing of the kibo, degrees
        high (bool): If it is above the picture
        height (float): Metres it is above her, negative below, 0 if unknown

    Returns:
        tuple[str, str, str]: For module.notify.text(), 「东北方向 44 米，在高处」, '44 m to the north-east, high up',
            「北東へ44m、高い所」
    """
    side = round(bearing / 45) % 8
    zh, en, ja = f'{COMPASS[side]}方向', f'to the {COMPASS_EN[side]}', f'{COMPASS_JA[side]}の方向'
    if metres:
        zh, en, ja = f'{zh} {metres:.0f} 米', f'{metres:.0f} m {en}', f'{ja}{metres:.0f}m'
    if height:
        zh, en, ja = (f'{zh}，{"高" if height > 0 else "低"} {abs(height):.0f} 米左右',
                      f'{en}, about {abs(height):.0f} m {"up" if height > 0 else "down"}',
                      f'{ja}、約{abs(height):.0f}m{"上" if height > 0 else "下"}')
    elif high:
        zh, en, ja = f'{zh}，在高处', f'{en}, high up', f'{ja}、高い所'
    return zh, en, ja


def special_kind(name, marker=True):
    """
    Args:
        name (str): Name read off its plate, '' if unreadable
        marker (bool): If the marker shows for it

    Returns:
        str: Kind, the rarer half of a double one; '' if nothing tells
    """
    if has_any_word(name or '', '星彩'):
        return STAR_COLOR
    if has_any_word(name or '', '闪光'):
        return FLASH
    if has_any_word(name or '', '异色'):
        return OFF_COLOR
    if marker:
        # With the marker and without a tag in its name: 闪光. Read clean, 「显影松野厕」 was a 星彩松野鹿 (live 12-23)
        return FLASH if is_species_name(name) else ''
    return RARE if is_rare_name(name, misread=0) else ''


def is_species_name(name):
    """
    Returns:
        bool: If it is the plain name of a species and nothing else, CN or JP
    """
    from tasks.kibo.keywords import KiboSpecies
    return bool(name) and any(name in (species.cn, species.jp) for species in KiboSpecies.instances.values())


def species_cut(name):
    """
    Args:
        name (str): Read off a plate, with a part of the plate next to it at times: 「闪光乐乐蛙乐乐」 (12-22)

    Returns:
        str: Up to the end of the species in it, the longest one; as it is without one
    """
    from tasks.kibo.keywords import KiboSpecies
    known = [n for species in KiboSpecies.instances.values() for n in (species.cn, species.jp) if n and n in name]
    if not known:
        return name
    species = max(known, key=len)
    return name[:name.index(species) + len(species)]


def special_reaction(config, kind):
    """
    Args:
        kind (str): '' if it could not be told

    Returns:
        str: 'catch', 'notify', 'wait', and 'weaken' for a 珍迹 kibo. A kind that could not be told: what the player
            chose if it is the same for the three tagged ones, else 'notify'
    """
    group = getattr(config, 'SpecialKibo', None)
    if kind == RARE:
        return getattr(group, RARE, 'notify')
    if kind:
        return getattr(group, kind, 'catch')
    chosen = {getattr(group, k, 'catch') for k in (OFF_COLOR, FLASH, STAR_COLOR)}
    return chosen.pop() if len(chosen) == 1 else 'notify'


def special_left_add(plane, position, now=None, rows=None, stood=()):
    """
    Args:
        now (float): Time of the try, one for all places of it
        stood (iterable[tuple[float, float]]): Where she stood on the way to it, () if no try is to follow
    """
    if plane and position is not None:
        rows = _LEFT if rows is None else rows
        rows.append((int(plane), float(position[0]), float(position[1]), time.time() if now is None else now,
                     tuple(stood)))


def is_special_left(plane, position, now=None, rows=None, metres=LEFT_METRES):
    """
    Args:
        rows (list): _LEFT, _RARE_LEFT or _ONCE
        metres (float): How near

    Returns:
        bool: If a special kibo near this position was left (or seen once) a while ago
    """
    now = time.time() if now is None else now
    rows = _LEFT if rows is None else rows
    rows[:] = [row for row in rows if now - row[3] < LEFT_SECONDS]
    return position is not None and any(
        row[0] == plane and math.dist(row[1:3], position) <= metres for row in rows)


def special_left_again(plane, position, now=None):
    """
    Args:
        position (tuple[float, float] | None): Where one that was left is seen now

    Returns:
        float: Metres from there to the nearest place she stood when it was tried, if that is out of reach of its marker
            on foot and it is to be tried again. 0 if not
    """
    now = time.time() if now is None else now
    if position is None:
        return 0.
    rows = [row for row in _LEFT if row[0] == plane and now - row[3] < LEFT_SECONDS]
    if any(not row[4] and math.dist(row[1:3], position) <= LEFT_METRES for row in rows):
        # For what the player set
        return 0.
    # By its time: one try may have told two places
    tries = {row[3]: min(math.dist(place, position) for place in row[4]) for row in rows if row[4]}
    tries = [metres for metres in tries.values() if metres <= MARKER_RANGE_RIDE]
    return min(tries) if tries and len(tries) < LEFT_TRIES and min(tries) > MARKER_RANGE else 0.


def special_left_forget(plane, position):
    """One that was left near this position is tried again"""
    _LEFT[:] = [row for row in _LEFT if row[0] != plane or math.dist(row[1:3], position) > LEFT_METRES]


def circle_places(middle, radius, step=5.):
    """
    Returns:
        list[tuple[float, float]]: Places that fill a circle on the map, (x, z)
    """
    rings = [radius * (n + 1) / math.ceil(radius / step) for n in range(math.ceil(radius / step))]
    return [tuple(middle)] + [
        (middle[0] + ring * math.sin(math.radians(turn)), middle[1] + ring * math.cos(math.radians(turn)))
        for ring in rings for turn in range(0, 360, 30)]


class SpecialWatch(SpecialRideLog):
    """
    Mixin of World: the look for the marker, and the reaction.
    """
    # False for a task object that must not be interrupted by it
    SPECIAL_WATCH = True
    # From special_way_begin() to special_follower_back(): this way leads to a special kibo
    _special_way = False
    # The walks of route_walk() run the handler of what stopped them, a goto() of its own would only end
    _special_armed = False
    # Hits in a row, the last one, the time of the last look
    _special_hits = 0
    _special_last = None
    _special_time = 0.
    _special_plate_time = 0.
    # The PlateSearch of a fight, and the picture it found the word on
    _special_search = None
    _special_plate_image = None
    # The first of these hits, (SpecialSight, screenshot)
    _special_first = None
    # The SpecialSight that was confirmed
    special_sight = None
    # The one seen for one look only and not looked at again yet, and when, time.time()
    special_once = None
    _special_once_at = 0.
    # (time, plane, position) of the last mount scan without a marker
    _special_clear = None
    # Looked for places to go back to, once per task object
    _special_went_back = False
    # How the last try of the last reaction ended, SpecialKiboCatch._special_end
    _special_ended = ''
    # When the last fight ended, time.time(): the marker is hidden for FIGHT_HIDES more
    _special_fight_at = 0.
    # When a look saw a sign, when one from the mount saw a fight, and those without any sign: (time of the picture,
    # plane, (x, z), metres it may be off), and some pixels of the last picture
    _special_sign_at = 0.
    _special_hidden_at = 0.
    _special_looks = ()
    _special_look_pixels = None
    # Taps of follower_elite_out(), and the time.time() of the last one
    _elite_taps = 0
    _elite_tap_at = 0.

    """
    The own follower kibo: it fights what is near, a special kibo too (live 12-23, called out beside a 星彩松野鹿)
    """

    def follower_set(self, out):
        """
        NavState.follower_set(), the one way the follower comes out: not in a fight, and not near a special kibo. Then
        it stays away until the next teleport.

        Returns:
            bool: If the button shows the state

        Pages:
            in: page_main
        """
        _FOLLOWER_DUE[:] = []
        if out and not self.follower_may_come():
            logger.warning('出战奇波先不放出来：附近有战斗或特殊奇波 / '
                           'The follower kibo stays away: a fight or a special kibo is near')
            if self.follower_state() == 'out':
                super().follower_set(False)
            self.follower_later()
            return False
        return super().follower_set(out)

    @staticmethod
    def follower_later(elite=None):
        """
        The follower kibo stays away here, it comes out after the next teleport

        Args:
            elite (WorldBoss | None): Or in the fight with it, see follower_elite_out()
        """
        _FOLLOWER_DUE[:] = [elite or True]

    def follower_elite_out(self):
        """
        The boss of a fight showed its ordinary name, or none in the time it is waited for: the follower kibo that was
        put away for special_elite_look() comes out beside the first strikes. For every look of that fight, nothing
        waits here: one tap, and one more if the button does not change. A task that wants it away took over what is
        due.

        Pages:
            in: page_main, in a fight
        """
        if not _FOLLOWER_DUE or _FOLLOWER_DUE[0] is True:
            return
        state = self.follower_state()
        if state == 'out':
            logger.info(f'The follower kibo is out again, {_FOLLOWER_DUE[0].cn} is an ordinary one')
            _FOLLOWER_DUE.clear()
        elif state == 'away' and time.time() - self._elite_tap_at >= self.FOLLOWER_INTERVAL:
            if self._elite_taps >= 2:
                logger.warning('Follower set out: no change on the HUD, it comes after the next teleport')
                self.follower_later()
                return
            self._elite_taps, self._elite_tap_at = self._elite_taps + 1, time.time()
            self.follower_tap()

    @staticmethod
    def follower_due_take():
        """
        A task that puts the follower kibo away for itself and brings it back at its end takes over what is due.

        Returns:
            bool: If it was to come out after the next teleport
        """
        due = bool(_FOLLOWER_DUE)
        _FOLLOWER_DUE.clear()
        return due

    def follower_may_come(self):
        """
        Returns:
            bool: If two looks show neither a fight nor a special kibo. Up to FIGHT_HIDES after a fight, which hides
                the marker

        Pages:
            in: page_main
        """
        quiet = Timer(max(FOLLOWER_QUIET, FIGHT_HIDES - (time.time() - self._special_fight_at)), count=1).start()
        for _ in self.loop(timeout=FIGHT_HIDES * 2, skip_first=False):
            if not self.is_in_main():
                continue
            if self.is_special_hidden() or self.is_special_here():
                return False
            if quiet.reached():
                return True
        return False

    """
    The ways to an elite
    """

    def goto(self, *waypoints):
        """
        MapControl.goto(). A way of a task to an elite stops outside its alarm: what stands there is not known, and once
        it attacks, the marker of a special one is hidden and the own kibo hits it. To one that is known as special no
        way of a task goes, that is for special_go_back().

        Returns:
            list[str]: As MapControl.goto(), also 'special' if a special elite was left there
        """
        waypoints = ensure_waypoints(waypoints)
        elite = self.special_elite_ahead(waypoints[-1]) if waypoints else None
        if elite is None:
            return super().goto(*waypoints)
        if self.is_elite_special(elite):
            logger.warning(f'{elite.cn} 是特殊奇波，不过去打 / The elite there is a special kibo, no way to it')
            return ['special']
        metres = math.dist(self.minimap.position, elite.position)
        if metres <= ELITE_ALARM or time.time() - _ELITE_LOOKS.get(elite.id, 0) < ELITE_SECONDS:
            return super().goto(*waypoints)
        if metres <= ELITE_LAND:
            # As near as that way would end. In a fight nothing would show
            if not self.is_special_hidden() and not self.special_elite_look(elite):
                return ['is_special_marker']
            return super().goto(*waypoints)
        keep = KeepOff(elite.position, ELITE_OFF, ELITE_LAND)
        results = super().goto(*waypoints[:-1], replace(waypoints[-1], keep_off=keep))
        if not results or results[-1] != 'arrive':
            return results
        for _ in self.loop(timeout=ELITE_HUD, skip_first=False):
            if self.is_in_main():
                break
            self.ui_additional()
        else:
            # No look without it, and she is not where the way was to end
            logger.warning(f'Elite {elite.cn}: no HUD {ELITE_OFF:.0f} m from it')
            return [*results[:-1], 'timeout']
        # The corners inside that distance are still ahead
        reached = len(waypoints) - 1
        while reached and math.dist(waypoints[reached - 1].position[:2], elite.position) < ELITE_OFF:
            reached -= 1
        rest = super().goto(*waypoints[reached:]) if self.special_elite_look(elite) else ['is_special_marker']
        return ['arrive'] * reached + rest

    def special_elite_ahead(self, end):
        """
        Args:
            end (Waypoint): The end of a way

        Returns:
            WorldBoss | None: The elite there, on the walk of a task that looks for special kibo. None for one that has
                no special form
        """
        if self._special_way or not self._special_armed or not self.SPECIAL_WATCH or self.minimap.position is None:
            return None
        elite = elite_at(self.minimap.plane, tuple(end.position)[:2])
        return elite if elite is not None and elite.pet else None

    def is_elite_special(self, elite):
        """
        Returns:
            bool: If a special kibo was seen at its place and is not caught
        """
        return is_special_left(elite.plane_id, elite.position, metres=ELITE_NEAR) \
            or SpecialPlaces.for_config(self.config).is_elite_special(elite)

    def special_elite_at(self, plane, position):
        """
        For a task before its way: goto() leads to no special elite, and a visit left out for one is no failure.

        Returns:
            WorldBoss | None: The elite whose place this is, if it is known as a special kibo now
        """
        elite = elite_at(plane, tuple(position)[:2]) if self.SPECIAL_WATCH else None
        return elite if elite is not None and elite.pet and self.is_elite_special(elite) else None

    def special_elite_look(self, elite):
        """
        The own kibo is put away, that takes about as long as the marker needs. A look that shows nothing is no proof,
        the name on the bar is: it comes out in the fight once that is read, else after the next teleport.

        Returns:
            bool: If no special kibo showed

        Pages:
            in: page_main
            out: page_main, on foot
        """
        logger.info(f'Elite {elite.cn}: a look from outside its alarm')
        looked = Timer(ELITE_LOOK, count=3).start()
        self.ensure_on_foot()
        due = bool(_FOLLOWER_DUE)
        if self.follower_state() == 'out':
            self.follower_set(False)
            due = True
        if due:
            self.follower_later(elite)
            self._elite_taps, self._elite_tap_at = 0, 0.
        for _ in self.loop(timeout=ELITE_LOOK * 3):
            if self.is_special_marker():
                if due:
                    self.follower_later()
                return False
            if looked.reached() and not self._special_hits:
                break
        if not self.is_special_hidden():
            _ELITE_LOOKS[elite.id] = time.time()
        return True

    def is_special_here(self, census=True):
        """
        Args:
            census (bool): False to leave out what only the big map showed, up to a day ago. A fight hides the marker,
                without one it shows by itself

        Returns:
            bool: If a special kibo is near: its marker, its figure on the minimap or its plate on this screenshot, one
                that was left near here or gone in the catch, one seen for one look and not looked at again, or one the
                big map showed
        """
        from tasks.combat.field import SPECIAL_KIBO_AGE, SPECIAL_KIBO_METRES
        from tasks.stroll.census import special_kibo_near
        image = self.device.image
        if special_markers(image) or minimap_special(image, near=True) is not None or special_plates(image):
            return True
        if self._special_hits and time.time() - self._special_sign_at < RING_SECONDS or self.is_special_once():
            return True
        plane, here = self.minimap.plane, self.minimap.position
        if not plane or here is None:
            return False
        if census:
            self.rare_look()
        if is_special_left(plane, here) or is_special_left(plane, here, rows=_PLATE_GONE):
            return True
        return census and (self.rare_near() or special_kibo_near(
            self.config, plane, here, metres=SPECIAL_KIBO_METRES, since=time.time() - SPECIAL_KIBO_AGE)) is not None

    # Place of the 珍迹 kibo this run saw, (plane, x, z)
    _rare_seen = None

    def rare_places(self):
        """
        Returns:
            list[tuple[float, float]]: Places (x, z) of the 珍迹 kibo of this map whose kibo the client would show here
        """
        _, _, reach, points = RARE_SPOTS.get(self.minimap.plane, (0, (), 0, ()))
        here = self.minimap.position
        return [(x, z) for x, _, z in points if here is not None and math.dist(here, (x, z)) <= reach]

    def rare_look(self):
        """
        Look for the marker of a 珍迹 kibo near the places of one, until she is near one that was seen. It never
        attacks, but what stands beside it does, and hitting back hits it too. special_markers() does not see it, and
        the big map shows it only when opened near it

        Pages:
            in: page_main
        """
        if self.rare_near() is not None or not self.rare_places():
            return
        markers = rare_markers(self.device.image)
        if not markers:
            return
        about = self.special_sight_of(markers[0]).about
        # How far it is was not read: that does not change which place it is
        if about is not None or self._rare_seen is None or self._rare_seen[0] != self.minimap.plane:
            self.rare_seen_add(about)

    def rare_seen_add(self, about=None):
        """
        A 珍迹 kibo was seen. There is one a map at a time and a fight may hide what shows it: its place counts for the
        run (rare_near)

        Args:
            about (tuple[float, float] | None): World (x, z) of it as far as known, None for close by
        """
        places = self.rare_places()
        if not places:
            return
        about = about or self.minimap.position
        place = min(places, key=lambda place: math.dist(about, place))
        if self._rare_seen == (self.minimap.plane, *place):
            return
        self._rare_seen = (self.minimap.plane, *place)
        logger.warning(f'附近有珍迹奇波，它旁边不打 / 珍迹 kibo near, no fight beside it: about {about} on '
                       f'{self.minimap.plane}, its place {place}')

    def rare_near(self):
        """
        Returns:
            tuple | None: ('rare_kibo', x, z, now) like special_kibo_near(), if she is near what rare_look() saw
        """
        from tasks.combat.field import SPECIAL_KIBO_METRES
        if self._rare_seen is None or self.minimap.position is None:
            return None
        plane, *place = self._rare_seen
        if plane != self.minimap.plane or math.dist(self.minimap.position, place) > SPECIAL_KIBO_METRES:
            return None
        return 'rare_kibo', *place, int(time.time())

    def is_rare_only(self):
        """
        Returns:
            bool: If a 珍迹 kibo is known near, by this run or the big map, and the big map has no 异色 / 闪光 / 星彩
                one there. The mark of a 珍迹 one stays for a day, also when it is caught
        """
        from module.config.config_file import ConfigFile
        from tasks.combat.field import SPECIAL_KIBO_AGE, SPECIAL_KIBO_METRES
        from tasks.stroll.census import Census
        plane, here = self.minimap.plane, self.minimap.position
        if not plane or here is None:
            return False
        marks, since = Census(ConfigFile(self.config, 'census')), time.time() - SPECIAL_KIBO_AGE
        special, rare = (marks.near(plane, here, (kind,), SPECIAL_KIBO_METRES, since=since)
                         for kind in ('special_kibo', 'rare_kibo'))
        return special is None and (rare is not None or self.rare_near() is not None)

    def teleport(self, teleport):
        from tasks.map.keywords import Teleport
        self.special_go_back()
        arrived = super().teleport(teleport)
        if arrived and _FOLLOWER_DUE:
            # The place of the landing is looked up, the caller sets it only after this
            teleport = Teleport.find(teleport)
            self.map_init(teleport.arrival_plane, teleport.landing)
            self.follower_set(True)
        return arrived
    _rare_time = 0.
    _rare_position = None

    @contextmanager
    def special_watch_off(self):
        """
        No look for the marker inside, e.g. a timed challenge that a detour would fail
        """
        previous = self.SPECIAL_WATCH
        self.SPECIAL_WATCH = False
        try:
            yield
        finally:
            self.SPECIAL_WATCH = previous

    def _special_plate_look(self):
        """
        Returns:
            list[SpecialPlate]: Plates with the word SPECIAL, in a fight and close by no marker shows. Beside the bars
                of a fight they come from a picture up to SEARCH_OLD s ago, a look at this one has to confirm them
        """
        from tasks.combat.enemy import enemy_bars
        image, self._special_plate_image = self.device.image, None
        bars = enemy_bars(image)
        plates = special_fight_plates(image, bars) if bars else []
        if plates:
            return plates
        now = time.time()
        if self._special_hits:
            self._special_plate_time = now
            return special_plates(image)
        found = self._special_plate_found(now)
        if found:
            return found
        if bars:
            if now - self._special_plate_time >= SEARCH_INTERVAL and self._special_search.start(image, now):
                self._special_plate_time = now
            return []
        if now - self._special_plate_time < PLATE_INTERVAL:
            return []
        self._special_plate_time = now
        return special_plates(image)

    def _special_plate_found(self, now):
        """
        What the search beside the bars found, asked without a bar in sight too: it may be gone by then

        Args:
            now (float): time.time()

        Returns:
            list[SpecialPlate]: None of a picture from before the end of the last fight
        """
        if self._special_search is None:
            self._special_search = PlateSearch()
        plates, shown, image = self._special_search.take()
        if plates and (now - shown > SEARCH_OLD or shown <= self._special_fight_at):
            logger.info(f'SPECIAL was read on a picture {now - shown:.1f} s old, not of this fight: {plates}')
            return []
        self._special_plate_image = image if plates else None
        return plates

    def special_look(self, interval=LOOK_INTERVAL, fight=False):
        """
        Look for the marker on this screenshot, at most every `interval` seconds. On the mount its figure on the
        minimap is looked for on every one: right over it nothing else shows, and that is over in two seconds.

        Args:
            interval (float):
            fight (bool): Look for the word SPECIAL too, which stands above it in a fight and close by

        Returns:
            SpecialSight | None: On the second frame in a row with the marker

        Pages:
            in: page_main
        """
        if not self.SPECIAL_WATCH or self.device.image is None:
            return None
        now = time.time()
        if not self._special_hits and now - self._special_time < interval:
            # 6 ms, not the 50 of a whole look
            small, markers = minimap_special(self.device.image) if is_riding(self.device.image) else None, []
            if small is None:
                self.special_ride_look([])
                return None
        else:
            self._special_time = now
            self.rare_look()
            markers = special_markers(self.device.image)
            if not markers and fight:
                markers = self._special_plate_look()
            small = None if markers else minimap_special(self.device.image)
        self.special_ride_look(markers, small)
        if small is not None:
            markers = [small]
        if (not markers and isinstance(self._special_last, MinimapSpecial)
                and now - self._special_sign_at < RING_SECONDS):
            # The ring runs over it: the picture after that tells
            return None
        if not markers:
            if self._special_hits:
                self._special_seen_once()
            else:
                self._special_look_keep(now)
            self._special_hits, self._special_last, self._special_first = 0, None, None
            return None
        # Whatever it is, the looks before did not see it
        self._special_sign_at, self._special_looks = now, ()
        marker = markers[0]
        last = self._special_last
        same = last is not None and any(math.dist(last.point, m.point) <= SAME_MARKER for m in markers)
        self._special_hits = self._special_hits + 1 if same else 1
        self._special_last = marker
        if self._special_first is None:
            image = self._special_plate_image if isinstance(marker, SpecialPlate) else None
            self._special_first = (self.special_sight_of(marker, on_minimap=small is not None),
                                   self.device.image if image is None else image)
        if self._special_hits < LOOK_CONFIRM:
            return None
        first = self._special_first[0]
        self._special_hits, self._special_last, self._special_first = 0, None, None
        self._special_clear = self.special_once = None
        _ONCE_EMPTY.clear()
        self.special_sight = sight = self.special_sight_of(marker, on_minimap=small is not None, before=first)
        logger.warning(f'附近有特殊奇波 / Special kibo near: {marker} on {sight.plane} from {sight.here}')
        self.special_ride_missed(sight.plane, sight.about or sight.here)
        return sight

    def _special_look_keep(self, now):
        """
        Keep a look from the mount without any sign of a special kibo, unless a fight hides the marker or her place is
        not known

        Pages:
            in: page_main
        """
        if not is_riding(self.device.image):
            return
        if self.is_special_hidden():
            self._special_hidden_at = now
            return
        looks, tracker, image = self._special_looks, self.minimap, self.device.image
        pixels, before = image[::24, ::24], self._special_look_pixels
        self._special_look_pixels = pixels.copy()
        shown = self.device.frame_time or now
        if (now - max(self._special_hidden_at, self._special_fight_at) < FIGHT_HIDES
                or looks and shown - looks[-1][0] < LOOK_APART or before is not None and np.array_equal(pixels, before)
                or not tracker.plane or tracker.position is None or (age := now - tracker.position_time) > LOOK_PLACE
                or not self.is_in_main() or not is_minimap_plain(image)):
            return
        self._special_looks = (*(look for look in looks if now - look[0] <= CLEAR_SECONDS),
                               (shown, tracker.plane, tuple(tracker.position), age * LOOK_SPEED))

    def is_special_seen_clear(self):
        """
        Returns:
            bool: If the looks of the way here prove that nothing special is near (special_seen_since)
        """
        return bool(self.special_seen_since())

    def is_rare_place(self):
        """
        Returns:
            bool: If a 珍迹 kibo may stand near, no look for the marker proves that none does
        """
        here = self.minimap.position
        points = RARE_SPOTS[self.minimap.plane][3] if self.minimap.plane in RARE_SPOTS else ()
        return here is not None and any(math.dist((x, z), here) <= RARE_AROUND for x, _, z in points)

    def special_seen_since(self):
        """
        If the looks of the way here prove that no 异色 / 闪光 / 星彩 kibo is within COVER_METRES: none of them saw a
        sign, and each place was far enough and near enough for the marker on several. After a sign there is no proof
        for CLEAR_SECONDS. None for a boss either, nor for what comes later: is_special_here() is asked on a new picture
        before anything is attacked.

        Returns:
            float: When the oldest look the proof needs was taken, time.time(). 0. if there is no proof
        """
        plane, here, now = self.minimap.plane, self.minimap.position, time.time()
        if (not self.SPECIAL_WATCH or game_lang() not in LOOK_CLIENTS or self._special_hits or not plane or here is None
                or now - max(self._special_hidden_at, self._special_fight_at) < FIGHT_HIDES
                or now - self._special_sign_at < CLEAR_SECONDS):
            return 0.
        looks = [look for look in self._special_looks if look[1] == plane and now - look[0] <= CLEAR_SECONDS]
        if len(looks) < COVER_LOOKS:
            return 0.
        if self.is_rare_place():
            return 0.
        since = now
        for spot in circle_places(here, COVER_METRES):
            seen = sorted((at for at, _, place, off in looks
                           if LOOK_BLIND + off < math.dist(place, spot) < LOOK_REACH - off), reverse=True)
            # The newest looks that are enough for this place
            enough = next((at for at in seen[COVER_LOOKS - 1:] if seen[0] - at >= COVER_SECONDS), None)
            if enough is None:
                return 0.
            since = min(since, enough)
        return since

    def special_sight_of(self, marker, on_minimap=False, before=None):
        """
        Args:
            marker (SpecialMarker | SpecialPlate | MinimapSpecial): Seen now
            on_minimap (bool): If it is its figure on the minimap
            before (SpecialSight): Of the look before: a ring runs over the figure on the minimap at times

        Returns:
            SpecialSight:
        """
        from tasks.story.marker import star_world
        plane, here = self.minimap.plane, self.minimap.position
        camera = getattr(getattr(self.minimap, 'result', None), 'camera', None)
        icon = marker if on_minimap else None
        if isinstance(marker, SpecialMarker):
            icon = minimap_special(self.device.image)
        place = star_world(self.minimap, icon) if icon is not None else None
        sight = SpecialSight(marker=None if on_minimap else marker, plane=plane, here=here,
                             camera=camera if camera is not None else self.map_camera,
                             on_minimap=place, on_rim=place is not None and icon.on_rim)
        if place is None and before is not None and before.on_minimap is not None and isinstance(marker, SpecialMarker):
            sight.on_minimap, sight.on_rim = before.on_minimap, before.on_rim
        # Its own place counts too: from the mount it shows beyond LEFT_METRES
        sight.left = ((is_special_left(plane, here) or is_special_left(plane, sight.position))
                      and not special_left_again(plane, sight.position))
        return sight

    def _special_seen_once(self):
        """
        A sign that was gone on the next look is no special kibo yet, but it is written down, and the walk looks again
        from the mount (is_special_marker). A plate shows only close by, where the marker or the plate shows again.
        """
        from tasks.combat.boss_catch import mask_and_save_boss_screenshot
        sight, image = self._special_first
        place = sight.about or sight.here
        known = sight.left or is_special_left(sight.plane, place, rows=_ONCE)
        plate = isinstance(sight.marker, SpecialPlate)
        _ONCE_EMPTY[:] = [at for at in _ONCE_EMPTY if time.time() - at < LEFT_SECONDS]
        often = len(_ONCE_EMPTY) >= ONCE_CHECKS
        then = ('已经看过这里 / looked at before' if known else '不是标志 / a plate, not followed' if plate else
                f'前 {ONCE_CHECKS} 次都没再看到 / the last {ONCE_CHECKS} looks found nothing' if often else
                '稍后上坐骑再看一次 / looked at again from the mount')
        logger.warning(f'特殊奇波的标志只看到一眼，先不算 / Special kibo seen on one look only, gone on the next: '
                       f'{sight.marker or "minimap"} on {sight.plane} from {sight.here}, about {place}; {then}')
        if known:
            return
        mask_and_save_boss_screenshot(image, prefix='special_once')
        special_left_add(sight.plane, place, rows=_ONCE)
        if not plate and not often:
            self.special_once, self._special_once_at = sight, time.time()
            # Only the newer one is kept: a confirmed one that was left stays here, nobody takes it
            self.special_sight = None

    def special_look_now(self):
        """
        special_look() for a fight: seen once, the second look is at once, not after the next hits

        Returns:
            SpecialSight | None:

        Pages:
            in: page_main
        """
        sight = self.special_look(fight=True)
        if sight is None and self._special_hits:
            self.special_seen_first()
            self.device.screenshot()
            sight = self.special_look(interval=0., fight=True)
        return sight

    def special_seen_first(self):
        """
        A sign of a special kibo on one look of a fight, before the next one tells if it is one. Overridden where
        something is attacked
        """

    def special_after_fight(self, timeout=20.):
        """
        Look for the marker where a fight just ended, until it had the time to show again (FIGHT_HIDES). The boss farm
        of 12-20 went on under one for over an hour.

        Returns:
            SpecialSight | None: None also if a fight hid it all the time

        Pages:
            in: page_main
        """
        if not self.SPECIAL_WATCH:
            return None
        quiet = Timer(FIGHT_HIDES).start()
        for _ in self.loop(timeout=timeout):
            if not self.is_in_main():
                continue
            if self.is_special_hidden():
                quiet.reset()
                continue
            # Its plate too: within about 12 m no marker shows
            sight = self.special_look(interval=0., fight=True)
            if sight is not None:
                return sight
            if quiet.reached() and not self._special_hits:
                once, here = self.special_once, self.minimap.position
                if once is not None and None not in (once.about, here) and math.dist(once.about, here) <= CLEAR_METRES:
                    logger.info('Special kibo seen on one look only: not here, looked at after the fight')
                    self.special_once = None
                return None
        logger.info('No look for a special kibo, the fight goes on')
        return None

    def is_special_hidden(self):
        """
        Returns:
            bool: If a fight hides the marker now: an enemy's bar, native auto battle or the combo counter
        """
        from tasks.combat import enemy
        is_combo = getattr(self, 'is_combo', None)
        return bool(enemy.enemy_bars(self.device.image) or self.is_field_combat() or (is_combo and is_combo()))

    def is_special_marker(self):
        """
        The check of the walks (World.world_hud_interrupts)

        Returns:
            bool: On a confirmed one, and on one seen for one look only, for another look
        """
        if not self._special_armed:
            return False
        sight = self.special_look()
        if sight is not None:
            return not sight.left
        return self.SPECIAL_WATCH and not self._special_hits and not self.nav_flying and self.is_special_once()

    def is_special_once_near(self):
        """
        Returns:
            bool: The same as is_special_once(), and nothing is forgotten by asking
        """
        once = self.special_once
        return (once is not None and once.plane == self.minimap.plane and self._special_once_away() <= ONCE_METRES
                and time.time() - self._special_once_at < ONCE_SECONDS)

    def _special_once_away(self):
        once, here = self.special_once, self.minimap.position
        return math.dist(once.here, here) if None not in (once.here, here) else 0.

    def is_special_once(self):
        """
        Returns:
            bool: If a sign seen for one look only waits for another look, near here. One whose time is over, or that is
                too far away, is forgotten
        """
        if self.special_once is None:
            return False
        if self.is_special_once_near():
            return True
        away, seconds = self._special_once_away(), time.time() - self._special_once_at
        logger.warning(f'Special kibo seen on one look only: not looked at again, {away:.0f} m away on '
                       f'{self.minimap.plane} after {seconds:.0f} s')
        self.special_once = None
        return False

    def is_rare_kibo(self):
        """
        The check of the walks for a 珍迹 kibo near that the big map or its marker showed. Where the player wants only a
        message: once for one whose marker was seen (the big map sends its own)

        Returns:
            bool:
        """
        now = time.time()
        if not (self._special_armed and self.SPECIAL_WATCH) or now - self._rare_time < RARE_INTERVAL:
            return False
        self._rare_time = now
        plane, here = self.minimap.plane, self.minimap.position
        if not plane or here is None:
            return False
        seen = self._rare_seen
        if seen is not None and (seen[0] != plane or math.dist(here, seen[1:]) > RARE_METRES):
            seen = None
        only_told = special_reaction(self.config, RARE) == 'notify'
        if only_told and seen is None:
            return False
        from module.config.config_file import ConfigFile
        from tasks.kibo.rare_record import RareRecord
        from tasks.stroll.census import Census
        # Its mark on the census stays for two days, also of one that was caught or tried often enough
        record = RareRecord.for_config(self.config)
        if record.is_over(plane) or only_told and record.row(plane).get('told'):
            return False
        row = None if only_told else Census(ConfigFile(self.config, 'census')).near(
            plane, here, ('rare_kibo',), RARE_METRES, since=now - RARE_AGE)
        row = row or seen
        if row is None or is_special_left(plane, row[1:3], now=now, rows=_RARE_LEFT):
            return False
        self._rare_position = (row[1], row[2])
        logger.warning(f'附近有珍迹奇波 / 珍迹 kibo near: {self._rare_position} on {plane}')
        return True

    def handle_rare_kibo(self):
        """
        Returns:
            bool: If it is caught or gone

        Pages:
            in: page_main
            out: page_main, on foot
        """
        position, self._rare_position = self._rare_position, None
        plane, place = self.minimap.plane, position or self.minimap.position
        result = self._special_react(lambda catcher: catcher.rare_run(position))
        # Caught or not, its mark on the census stays for two days
        special_left_add(plane, place, rows=_RARE_LEFT)
        if result not in ('caught', 'gone'):
            return False
        # The next one comes with the next refresh
        self._rare_seen = None
        return True

    def handle_rare_plate(self, name):
        """
        A plate here has the name of a 珍迹 kibo, nothing else tells one from an ordinary kibo: the task that read it
        neither attacks it nor throws a card at it, what is done is up to SpecialKibo.Rare as with one on the big map.

        Args:
            name (str): As read, for the log

        Returns:
            bool: If it is caught or gone. False if it was left, now or a while ago, or is over until the next one comes

        Pages:
            in: page_main
            out: page_main, on foot
        """
        from tasks.kibo.rare_record import RareRecord
        plane = self.minimap.plane
        self.rare_seen_add()
        if is_special_left(plane, self.minimap.position, rows=_RARE_LEFT):
            logger.info(f'珍迹 kibo on the plate: {name}, left a while ago')
            return False
        if RareRecord.for_config(self.config).is_over(plane):
            logger.info(f'珍迹 kibo on the plate: {name}, over until the next one comes, left alone')
            return False
        logger.warning(f'名牌上是珍迹奇波，按「特殊奇波」的珍迹设置处理 / 珍迹 kibo on the plate: {name}')
        self._rare_position = None
        return self.handle_rare_kibo()

    def special_go_back(self):
        """
        Before the first teleport of a task, whatever it does in the world: back to the special kibo that a run before
        saw and did not get, one after the other, if the player wants them caught (SpecialPlaces). A failed task and a
        restart of the game do not end that, a few tries do. What is not reached in BACK_SECONDS is for the next task.

        Pages:
            in: Any
            out: page_main if it went, Any
        """
        if self._special_went_back or not self.SPECIAL_WATCH:
            return
        self._special_went_back = True
        from tasks.kibo.box_full import kibo_box_room
        from tasks.kibo.special_record import SpecialPlaces
        limit, done, errors = Timer(BACK_SECONDS).start(), [], 0
        while True:
            # For every place: the player may have changed it, and each catch takes a place in the house
            kinds = {kind for kind in (OFF_COLOR, FLASH, STAR_COLOR) if special_reaction(self.config, kind) == 'catch'}
            row = SpecialPlaces.for_config(self.config).due(
                plane=self.minimap.plane, position=self.minimap.position, kinds=kinds, done=done)
            if row is None:
                return
            if done and (limit.reached() or turn_stopped(self.config)):
                logger.info(f'{len(done)} 个地方去过了，剩下的特殊奇波留给下一个任务 / '
                            f'{len(done)} places done, the special kibo that are left are for the next task')
                return
            if LostCards.for_config(self.config).is_over(special=True) or not kibo_box_room(self):
                return
            done.append(SpecialPlaces.key(row))
            logger.warning(f'还有一只特殊奇波没抓到，先回去找它 / A special kibo is not caught yet, back to it: {row}')
            try:
                self._special_react(lambda catcher: catcher.special_back(row))
            except SCHEDULER_ERRORS:
                # The try is counted, the other places are due for the next task
                raise
            except Exception as e:
                from tasks.combat.boss_catch import mask_and_save_boss_screenshot
                logger.exception(e)
                mask_and_save_boss_screenshot(self.device.image, prefix='special_error')
                errors += 1
                if errors >= BACK_ERRORS:
                    return
                self.ui_goto_main()
                continue
            if self._special_ended in ENDS_ALL:
                return

    def _special_react(self, run):
        """
        Args:
            run (callable): run(SpecialKiboCatch) -> result

        Returns:
            str: Its result
        """
        from tasks.kibo.special_catch import SpecialKiboCatch
        catcher = SpecialKiboCatch(self.config, device=self.device)
        # The same tracker and stick: the walk of this task goes on from where the catch ended
        for name in ('minimap', 'joystick'):
            catcher.__dict__[name] = getattr(self, name)
        catcher.map_camera = self.map_camera
        try:
            result = run(catcher)
        finally:
            self.nav_riding = self.nav_flying = False
            self.map_camera = None
        self._special_ended = catcher._special_end
        self.device.screenshot()
        return result

    def handle_special_marker(self):
        """
        React to the special kibo special_look() saw, as the player set it, and to the others near it. Nothing is
        attacked. One seen for one look only is looked for again first (SpecialKiboCatch.special_check).

        Returns:
            bool: If it is gone: caught, or no longer here. False if one was left where it is

        Pages:
            in: page_main
            out: page_main, on foot
        """
        sight, self.special_sight = self.special_sight, None
        once, self.special_once = self.special_once, None
        if sight is not None and sight.left:
            return False
        if sight is None and once is not None:
            sight = self._special_react(lambda catcher: catcher.special_check(once))
            if sight is None:
                _ONCE_EMPTY.append(time.time())
                return True
            _ONCE_EMPTY.clear()
            if sight.left:
                return False
        again = special_left_again(sight.plane, sight.position) if sight is not None else 0.
        if again:
            logger.info(f'Special kibo: tried before, but {again:.0f} m off where it shows now, once more')
        return self._special_react(lambda catcher: catcher.special_all(sight)) in ('caught', 'gone')

    def special_plate_spot(self, name, bearing, word=False):
        """
        React to a special kibo that is known by its plate, as the player set it: looked at for its marker first, that
        leads to it. Without one it is searched for around here. In a fight too, like a marker seen in one. For tasks
        with FieldCombat, it lets go of every button first.

        Args:
            name (str): On the plate. 'SPECIAL' for a bar, which has no name, and with `word`
            bearing (float | None): World bearing of the plate, None if it is not known
            word (bool): If the word SPECIAL was read, whatever the name below it is

        Returns:
            str: 'caught', 'gone' or 'left', now or a while ago. That it is gone is no proof here: without its marker
                its place is not known, and it may stand behind something

        Pages:
            in: page_main
            out: page_main, on foot
        """
        self.control_release()
        rare = not word and is_rare_name(name) and not is_shiny_name(name)
        plane, here = self.minimap.plane, self.minimap.position
        if not rare and (is_special_left(plane, here) or is_special_left(plane, here, rows=_PLATE_GONE)):
            # Its marker need not show for the second visit: CatchCards is for one kibo, not for each visit. A 珍迹 one
            # has a list of its own
            logger.info(f'Special kibo on the plate: {name}, left a while ago')
            return 'left'
        self._special_ended = ''
        # A look round turned on while the plate was read
        self.joystick.camera_rest()
        if bearing is not None and not self.camera_set(bearing, threshold=10):
            # A lock-on that is still on may hold the view
            logger.info(f'Special kibo on the plate: the view did not turn to {bearing:.0f}')
        self.device.screenshot()
        # One left on the way here is another one, and nobody took it
        self.special_sight, since = None, time.time()
        self.special_look_now()
        self.control_release()
        if rare and self.special_sight is None:
            # A 珍迹 one has no such marker. With one it is a 星彩 one of its species, its tag was misread
            return self._special_plate_end(self.handle_rare_plate(name))
        if (self.special_sight is None and self.special_once is None and self._special_sign_at < since
                and not word and not is_shiny_name(name) and self.is_rare_only()):
            # A bar has no name, and what is known here is the 珍迹 beside it: no other one to search for
            logger.info('Only a 珍迹 kibo is known here, no special one to search for')
            return 'left'
        if self.special_sight is None:
            # The plate was the second sign: it is searched for, and rests here if it is not found
            self.special_once = None
        return self._special_plate_end(self.handle_special_marker())

    def _special_plate_end(self, over):
        return 'left' if not over else 'caught' if self._special_ended == 'caught' else 'gone'

    def special_plate_gone(self, plane, position):
        """
        One that its plate told was gone in the catch (special_plate_spot())
        """
        special_left_add(plane, position, rows=_PLATE_GONE)

    def is_special_plate_gone(self):
        """
        Returns:
            bool: If one that its plate told was gone in the catch near here, a while ago
        """
        return is_special_left(self.minimap.plane, self.minimap.position, rows=_PLATE_GONE)

    def special_clear_scan(self):
        """
        Look whether a special kibo is near: get on the mount, which makes the game search farther than on foot
        (marker.py), and watch for the marker. False in a fight, which hides it, and where the mount does
        not come.

        It counts for CLEAR_SECONDS and CLEAR_METRES. It tells nothing about a boss, a 珍迹 kibo, or what comes during
        the fight.

        Returns:
            bool: If no marker showed

        Pages:
            in: page_main
            out: page_main, on foot
        """
        if self.is_special_clear():
            return True
        if not self.SPECIAL_WATCH or not self.is_in_main() or self.is_field_combat() or not self.nav_mount_allowed():
            return False
        if self.is_mounted():
            self.mount_set(False)
        if not self.mount_set(True):
            return False
        seen, frames = None, 0
        quiet = Timer(FIGHT_HIDES).start()
        for _ in self.loop(timeout=CLEAR_WATCH + FIGHT_HIDES):
            if self.is_in_main():
                if self.is_special_hidden():
                    break
                frames += 1
                seen = seen or self.special_look(interval=0., fight=True) or self.is_special_once()
                figure = None if seen else minimap_special(self.device.image, near=True)
                if figure is not None:
                    # Right next to her, where no marker shows. A doubtful one on one picture: a sign for who asks after
                    # the scan too, and like every one seen once it is looked at again before it counts as a kibo
                    seen, self._special_sign_at, self._special_clear = True, time.time(), None
                    self.special_once, self.special_sight = self.special_sight_of(figure, on_minimap=True), None
                    self._special_once_at = time.time()
            if seen or quiet.reached() and frames >= CLEAR_FRAMES and not self._special_hits:
                break
        self.ensure_on_foot()
        if seen or self._special_hits or not quiet.reached() or frames < CLEAR_FRAMES:
            return False
        self._special_clear = (time.time(), self.minimap.plane, self.minimap.position)
        logger.info('No special kibo within reach of the mount scan')
        return True

    def is_special_clear(self):
        """
        Returns:
            bool: If a scan close by a moment ago saw no special kibo
        """
        if self._special_clear is None:
            return False
        at, plane, position = self._special_clear
        here = self.minimap.position
        return (time.time() - at <= CLEAR_SECONDS and plane == self.minimap.plane and position is not None
                and here is not None and math.dist(here, position) <= CLEAR_METRES)
