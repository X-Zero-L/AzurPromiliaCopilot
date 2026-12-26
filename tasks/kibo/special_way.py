"""
The ways to a special kibo. Whatever a way looks like, a walk, a flight, a teleport before it or a revive in the middle:
the own kibo is away before its first step, and neither a corner nor a landing is nearer to the kibo than its end.

The own kibo fights what fights beside it, a special one too, and nothing here can stop that. 12-26 07:10:20 a way that
was to end 34 m from a 星彩 elite came down 6 m from it, and the own kibo was put away 25 s later.
"""
from dataclasses import replace

from alasio.logger import logger

from tasks.kibo.kibo import FOLLOWER_READ, KiboCatch
from tasks.kibo.special_record import ELITE_NEAR, elite_at
from tasks.map.control.waypoint import KeepOff, ensure_waypoints
from tasks.map.resource.resource import distance

# Seconds for the button of the own kibo to be read, and degrees the view is turned by for another try: over a bright
# scene it is not
FOLLOWER_SECONDS = 2
FOLLOWER_TURNS = (0, 60, 60, 60)
# As long as the own kibo is not away for sure: metres to the special kibo a way ends at, a fight reaches less far
FOLLOWER_METRES = 40.
# An end of a way this far from the kibo or farther is a distance to keep, a nearer one is on its way up to it
KEEP_LEAST = 10.
# A landing is 4 m off, half of them less
KEEP_LANDING = 3.
# An elite notices her within 10 m (weakAlertRadius of all 27, 9 for some) and walks up to 6 m about its place
# (world_obj_property): metres to its place on foot, and for a landing. A flyer may go on for 25 m without the stick
ELITE_METRES = 17.
ELITE_LANDING = 40.


class SpecialWay(KiboCatch):
    # Where it was seen last, world (x, z), and a place it is looked for at
    _special_at = None
    _special_to = None
    # On the way out of a fight
    _special_flees = False
    # The signs are those of a 珍迹 kibo, not of the special ones
    _rare = False
    # The own kibo was read as away, and no teleport or revive came after that
    _special_follower_in = False

    def special_way_begin(self, place=None):
        """
        From here on the own kibo is put away before each way, and no way comes nearer to it than its end.

        Args:
            place (tuple[float, float] | None): Where the kibo is thought to be, if it was not seen yet
        """
        self._special_way, self._special_to = True, place

    def goto(self, *waypoints):
        waypoints = ensure_waypoints(waypoints)
        if not self._special_way or self._special_flees or self._rare or not waypoints:
            return super().goto(*waypoints)
        end = waypoints[-1]
        if not self.special_follower_sure():
            place = self._special_at or self._special_to or end.position
            logger.warning(f'Special kibo: the own kibo is not away, the way ends {FOLLOWER_METRES:.0f} m from it')
            keep = KeepOff(tuple(place)[:2], FOLLOWER_METRES, FOLLOWER_METRES + KEEP_LANDING, or_land=False)
            results = super().goto(*waypoints[:-1], replace(end, keep_off=keep))
            if results and results[-1] != 'arrive' or not self.special_follower_sure():
                return results if results and results[-1] != 'arrive' else [*results[:-1], 'follower']
            # The corners are behind her
            waypoints = waypoints[-1:]
            return [*results[:-1], *super().goto(replace(end, keep_off=self.special_keep_off(end)))]
        return super().goto(*waypoints[:-1], replace(end, keep_off=self.special_keep_off(end)))

    def special_keep_off(self, end):
        """
        Args:
            end (Waypoint): The end of a way

        Returns:
            KeepOff | None: What no corner and no landing of it is nearer to than its end
        """
        place, metres = tuple(end.position)[:2], end.get_threshold(True)
        for at in (self._special_at, self._special_to, place):
            elite = elite_at(self.minimap.plane, at)
            if elite is not None:
                # To it, or past it to another side
                metres = metres if distance(place, elite.position) <= ELITE_NEAR else 0.
                return KeepOff(elite.position, max(metres, ELITE_METRES), max(metres, ELITE_LANDING), or_land=False)
        if metres < KEEP_LEAST:
            return None
        return KeepOff(place, metres, metres + KEEP_LANDING)

    def teleport(self, *args, **kwargs):
        self._special_follower_in = False
        return super().teleport(*args, **kwargs)

    def handle_world_dead(self, *args, **kwargs):
        dead = super().handle_world_dead(*args, **kwargs)
        if dead:
            self._special_follower_in = False
        return dead

    def follower_set(self, out):
        if out:
            # Its button may not be readable at the next way
            self._special_follower_in = False
        return super().follower_set(out)

    def special_follower_away(self):
        """
        The own kibo is put away. Its button is unread for a moment while it comes out, or over a bright scene: that is
        no proof that it is away.

        Returns:
            bool: If its button says so
        """
        for _ in self.loop(timeout=FOLLOWER_SECONDS, skip_first=False):
            if self.follower_state():
                FOLLOWER_READ[:] = [True]
                break
        else:
            logger.warning('Special kibo: the button of the own kibo is not readable')
        self.kibo_follower_away()
        away = self.follower_state() == 'away'
        self._special_follower_in = self._special_follower_in or away
        return away

    def special_follower_sure(self):
        """
        Before a way to a special kibo.

        Returns:
            bool: If the own kibo is away for sure: its button says so now, or said so since the last teleport and is
                not readable now. Also if this player never had a button that could be read

        Pages:
            in: page_main
        """
        if self._special_follower_in and self.follower_state() != 'out':
            return True
        for turn in FOLLOWER_TURNS:
            if turn:
                self.special_look_aside(turn)
            if self.special_follower_away():
                return True
        if FOLLOWER_READ:
            return False
        logger.warning('Special kibo: no button of an own kibo found, on without')
        self._special_follower_in = True
        return True

    def special_follower_back(self, over):
        """
        The end of the ways to a special kibo: the own kibo comes out again if it was out before.

        Args:
            over (bool): If no special kibo is here any more; else after the next teleport
        """
        self._special_way = False
        if not self.kibo_follower_was_out:
            return
        if over and self.is_in_main():
            self.follower_set(True)
        else:
            self.follower_later()
