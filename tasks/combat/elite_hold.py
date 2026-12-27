"""
Nothing is hit near an elite or a boss before its name is known, also while its bar does not show: one of the open world
may be 异色 / 星彩, and only the name over its bar tells. BossNames waits from the first look at the bar on. Before that
any other enemy's red bar, the COMBO counter or native auto battle is a fight for field_fight(), and what is meant for
that enemy may reach the elite beside it.

Near is by its own place, the battle field of its row (battleRadius, 20 to 32 m): it walks up to 6 m about its place
and turns back at the edge. 266 fights of the logs of 12-09 to 12-27 were in there: 42, the last one on 12-13, were
begun by hand before a bar was read. All 402 names read in there were the one of the elite whose place it is: any other
name says nothing about it.

Away from all of these places only the plate over a head tells of an elite, `Lv.63ELITE`, and only at the top middle of
the picture, where the name of a boss is read: 3 of 472 fights, each at an ordinary camp and in the middle of the fight.
One elsewhere in the picture is not noticed. Nor is the plate of a second one in a fight where a name was read already:
that one is only told by its own bar, or by its place.

She does not stand there and take it: when she is hit, or no bar comes, she goes out of the battle field. What comes
after her is fought there, but not one with the plate of an elite. Nobody knows whose that is, and a hit on a special
kibo is worse than a lost visit. It is hit back only if
- it hurts her after she went away once,
- its plate was read twice as `Lv.63ELITE` with nothing else on it,
- a complete look for the marker of a special kibo was clear before the fight, that is the scan from the mount,
  CLEAR_SECONDS (90) and CLEAR_METRES (30, the marker shows from 35 on foot) old and far at most, and no sign since,
- no boss bar without a name showed, and
- it did not come out of the battle field of an elite: that one needs its name.
Else she leaves.
"""
import math
import re
import time
from dataclasses import dataclass

from alasio.logger import logger

from tasks.combat.boss_catch import boss_name_fits, is_plate_text
from tasks.world.keywords import WorldBoss

# Seconds a bar may take after the first sign of a fight. In the logs it came within 5 s, but for one boss that was not
# near yet (9.6 s)
BAR_SECONDS = 6.
# Own HP lost meanwhile, as a share, that ends the wait
HURT = .03
# Ways out of a battle field before the fight is left (she may run back into it after an enemy), and metres beyond its
# edge, her place on the map is a metre off
OUT_TRIES = 2
OUT_SPARE = 6.
UNREAD = '看不清的等级牌 / a plate that is not read'
# Readings of a plate with nothing else on it after which it counts as read
PLAIN_READINGS = 2
# A plate with the level and ELITE and nothing else, also misread as `LV.63EI.ITE`: no letter of a word like 异色 or
# SPECIAL, not one that an icon or the scene behind it looks like either
_PLAIN_RE = re.compile(r'\W*L[VY]\W?(\d{1,2})\W*E[LIT1\W]{2,4}E\W*', re.I)


@dataclass(frozen=True)
class ProvenEnemy:
    """Enemies whose plain name the caller read on their own plates: the plate of an elite there is one of them"""
    # As they were read, for the log
    names: tuple
    levels: tuple
    # World (x, z) of their place, and metres about it
    place: tuple
    metres: float

    def covers(self, text, here):
        """
        Args:
            text (str): The plate, `Lv.63ELITE`
            here (tuple[float, float] | None): Her place

        Returns:
            bool: If it is surely one of them
        """
        level = _PLAIN_RE.fullmatch(text)
        return (level is not None and int(level.group(1)) in self.levels
                and here is not None and math.dist(here, self.place) <= self.metres)


def elite_field(plane, here, spare=0.):
    """
    Args:
        plane (int):
        here (tuple[float, float]):
        spare (float): Metres beyond its edge that count too

    Returns:
        WorldBoss | None: The elite or boss of the open world in whose battle field this is, the nearest one
    """
    inside = [(math.dist(boss.position, here), boss.id) for boss in WorldBoss.instances.values()
              if boss.plane_id == plane and math.dist(boss.position, here) <= boss.battle_radius + spare]
    return WorldBoss.instances[min(inside)[1]] if inside else None


class EliteHold:
    """
    One look() per look of field_fight() that shows a fight, after BossNames had its look:

        order = hold.look(now, hp)      # '' to fight, 'wait' to press nothing, 'out' to go out of its battle field,
                                        # 'leave' to give the fight up
        if order == 'out': hold.went()  # Once she is out
    """

    def __init__(self, task, names, boss=None, proven=None):
        """
        Args:
            task (FieldCombat):
            names (BossNames): Of this fight
            boss (WorldBoss | None): The one she came for
            proven (ProvenEnemy | None):
        """
        self.task = task
        self.names = names
        self.boss = boss
        self.proven = proven
        # Asked now: she moves and time passes in the fight
        self.begun = time.time()
        self.clear = task.field_marker_clear()
        # If a name was read as often as needed, and ids of the elites near whom it was theirs
        self.named = False
        self.fields = set()
        # First look of this wait, and her own HP at best since then
        self.since = self.hp = None
        self.outs = 0
        # Plates of BossNames that were looked at, and what the first one of an elite said that is not proven
        self.plates = 0
        self.elite = ''
        # Its level, and how often it was read plainly
        self.level = ''
        self.plain = 0
        # She went away from it, and it may be hit back
        self.away = self.back = False
        # The elite out of whose battle field she went
        self.known = None

    def look(self, now, hp):
        """
        Args:
            now (float): time.time()
            hp (float | None): Own HP, None if its bar is not read

        Returns:
            str: '', 'wait', 'out' or 'leave'
        """
        lost = self.task.field_here() is None
        # Where her place is not known, `near` is any elite of the map: no name has to be the one of that. Nor is she
        # looked for any more once a name was read
        near = self.boss if lost and self.names.confirmed else self.task.field_elite_near(self.boss)
        if self._is_named(near, now):
            return ''
        unread = self._plate_look()
        if near is None and not unread and (not self.elite or self.back):
            self.since = self.hp = None
            return ''
        who = near.cn if near is not None else self.elite or UNREAD
        if self.since is None:
            self.since = now
            logger.info(f'Near {near.cn}, its name is not known yet: nothing is hit' if near is not None else
                        f'{who} over a head and no name: nothing is hit')
        if hp is not None:
            self.hp = max(self.hp or 0., hp)
        hurt = hp is not None and self.hp - hp >= HURT
        if not hurt and now - self.since < BAR_SECONDS:
            return 'wait'
        if not self.names.strict:
            # The quest goes on only with this fight
            self.named = True
            return ''
        why = (f'生命 {self.hp:.0%} 掉到 {hp:.0%}', f'HP {self.hp:.0%} to {hp:.0%}') if hurt else (
            f'{BAR_SECONDS:.0f} 秒没有血条', f'no bar for {BAR_SECONDS:.0f} s')
        if near is None and (self.away or self.known is not None):
            missing = self._missing(unread, hurt)
            if not missing:
                self.back = True
                self.since = self.hp = None
                logger.attr('EliteBack', f'{self.elite} came after her, {why[1]}, read {self.plain} times, no special '
                                         f'kibo on the look before: hit back')
                return ''
            logger.warning(f'{who}：离开后还在追，认不准是不是特殊奇波，不打，离开（{why[0]}） / '
                           f'It came after her and is not proven an ordinary one, left: {missing} ({why[1]})')
            return 'leave'
        if self.outs >= OUT_TRIES:
            logger.warning(f'{who}：名字还不知道，可能是异色/特殊奇波，不打，离开（{why[0]}） / '
                           f'Its name is not known, back in its battle field once more, left ({why[1]})')
            return 'leave'
        logger.warning(f'{who}：名字还不知道，可能是异色/特殊奇波，不打，先离开它的地盘（{why[0]}） / '
                       f'Its name is not known, nothing is hit, out of its battle field ({why[1]})')
        if near is not None:
            self.known = near if not lost or near is self.boss else None
        elif self.names.is_plate or self.elite:
            self.away = True
            # Not read at all: whatever comes after her now may be that one
            self.elite = self.elite or UNREAD
        return 'out'

    def went(self):
        """
        She is out of the battle field
        """
        self.outs += 1
        self.since = self.hp = None

    def _is_named(self, near, now):
        """
        Args:
            near (WorldBoss | None): In whose battle field she is

        Returns:
            bool: If the name of what stands here is known: that of `near`, or of the one out of whose battle field she
                went, and of no other one
        """
        names = self.names
        if not names.strict:
            # In a quest BossNames had its own wait for the bar that shows
            self.named = self.named or bool(names.first)
            return self.named
        whose = near or self.known
        if names.confirmed and (whose is None or boss_name_fits(names.name, whose) is not False):
            if not self.named or whose is not None and whose.id not in self.fields:
                logger.attr('EliteName', f'{names.name}, known {now - (self.since or names.first):.1f} s after the '
                                         f'first sign of it, nothing was hit near it before')
            self.named = True
            if whose is not None:
                self.fields.add(whose.id)
        return self.named if whose is None else whose.id in self.fields

    def _plate_look(self):
        """
        Look at the plates that were read since the last look

        Returns:
            bool: If there is one now that is not read
        """
        plates, self.plates = self.names.plates[self.plates:], len(self.names.plates)
        for text in plates:
            if self.proven is not None and self.proven.covers(text, self.task.field_here()):
                continue
            plain = _PLAIN_RE.fullmatch(text)
            if plain and plain.group(1) == self.level:
                self.plain += 1
            elif plain:
                # The first one, or another one
                self.elite, self.level, self.plain, self.back = text, plain.group(1), 1, False
            elif is_plate_text(text, stray=True) and self.proven is None:
                self.elite = self.elite or text
        # One of the guards that were read, or nobody's: only as long as it stands there
        return self.names.is_plate and not _PLAIN_RE.fullmatch(self.names.plates[-1])

    def _missing(self, unread, hurt):
        """
        Returns:
            str: What is not proven of the one that came after her, '' if it may be hit back
        """
        if self.known is not None:
            return f'it may be {self.known.cn}, whose name was not read'
        if unread or self.plain < PLAIN_READINGS:
            return f'its plate was read {self.plain} times{", not now" if unread else ""}'
        if self.names.first or self.names.forgotten:
            return 'there was a boss bar without a name'
        if not self.clear or self.task.field_marker_sign(self.begun):
            return 'no complete and clear look for a special kibo before the fight'
        return '' if hurt else 'it does not hurt her'
