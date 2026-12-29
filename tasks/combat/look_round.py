"""
The look behind her before the first strike at an ordinary kibo that stands still (ParticleFarm, the shiny hunt). The
picture is about 91 degrees wide: a kibo beside or behind her is in none of the looks before. On 12-29 five of six views
to the back had a plate that the front did not have, three of them one that was not read.

It turns the view by 90 degrees three times, always the same way, and with a fourth turn back to the front. It comes on
top of the scan from the mount and never replaces it.

A sign of a special kibo there counts from the first day on: LookRound.sign, whoever looks reacts. So does one that is
not sure (`wary`): nothing is struck then, and nobody is called. Everything else is only logged for now (12-29): what a
rule about the other plates that are not read would have held back, and how old the pictures are at the first strike.
So a round without a sign does NOT say that nobody special is there. Not seen are
    - a kibo right before her whose plate is above the picture: the turn to the back shows it only if it stands beside
      the camera
    - one whose plate is faded, behind a button or cut at the edge of a view, or that has none
    - the word SPECIAL of one whose plate came into the picture with the turn, for up to WORD_SECONDS (`soon`)
What was seen on a side is never a target: everything in front is read anew after it.
"""
import math
import time
from dataclasses import dataclass, field

from alasio.logger import logger

from module.base.frames import save_frame
from tasks.combat.enemy import enemy_bars
from tasks.kibo.plate import PLATE_READ_MOST, guard_missed, plate_scale
from tasks.kibo.shiny import WORD_SECONDS, plate_ordinary
from tasks.map.resource.resource import angle_diff

# Degrees of a turn, and how many show another side
ROUND_TURN = 90.
ROUND_STOPS = 3
# No further turn is begun after so many seconds
ROUND_SECONDS = 10.
# Degrees by which the view may miss the front at the end
ROUND_BACK = 15.
# Seconds until another picture of a side with a plate that is not read
ROUND_AGAIN = .5
# At the first strike the oldest picture may be so many seconds old, and she may have gone so far
ROUND_VALID = 10.
ROUND_METRES = 3.
# From this size on a plate that is not read would hold the strike back: about 11 and 8 m from the camera, which is 5 m
# behind her. Which of them is what the first logs are for
ROUND_SIZES = (1., 1.3)
# So much larger on the second picture, one step of LEVEL_STEP: it comes nearer
ROUND_GROWN = 1.15
# Signs of a special kibo that are not sure: these hold at any size
ROUND_SIGNS = ('word', 'special', 'colour')
# Her HP fell by this share: something hits her
ROUND_HIT = .03


@dataclass
class SidePlate:
    """A plate of a side that does not surely name an ordinary kibo"""
    side: int
    icon: tuple
    size: float
    why: str
    text: str
    # What the second picture has there: 'gone', 'larger', 'still', or 'new' for one that only that one shows
    after: str = ''

    def holds(self, size):
        """
        Returns:
            bool: If a rule by this size would hold the strike back
        """
        return self.why in ROUND_SIGNS or self.after == 'larger' or self.size >= size

    def __str__(self):
        return f'{self.side}: {self.icon} {self.size:.2f} {self.why} {self.text!r} {self.after}'.rstrip()


@dataclass
class LookRound:
    # World (x, z) she stood at
    place: tuple | None = None
    # (degrees from the front, when its picture came) of every side that was looked at
    sides: list = field(default_factory=list)
    unread: list = field(default_factory=list)
    # How many name an ordinary kibo, and of these the ones that had no WORD_SECONDS to show the word SPECIAL
    read: int = 0
    soon: int = 0
    # ('name', SpecialNamed) or ('marker', None), None without a sign of a special kibo
    sign: tuple | None = None
    # Why it was not finished: 'sign', 'near', 'fight', 'turn', 'time', '' if every side was looked at. 'near' is a
    # special kibo that no picture shows now: one that was left or gone here, one of the big map, a sign that went out
    end: str = ''
    # If the view is known to look to the front again
    back: bool = False
    seconds: float = 0.

    @property
    def whole(self):
        return not self.end and self.back

    @property
    def wary(self):
        """
        Returns:
            bool: If a special kibo may be here: something is written above a plate, one has another colour, or 'near'
        """
        return self.end == 'near' or any(plate.why in ROUND_SIGNS for plate in self.unread)

    def held(self):
        """
        Returns:
            dict[str, bool]: What each rule would have done: every plate that is not read, or by its size
        """
        return {'strict': bool(self.unread),
                **{f'{size:.1f}': any(plate.holds(size) for plate in self.unread) for size in ROUND_SIZES}}

    def age(self):
        """
        Returns:
            float: Seconds since the oldest picture of a side
        """
        return time.time() - min((shown for _, shown in self.sides), default=0.)

    def metres(self, here):
        return math.inf if here is None or self.place is None else math.dist(here, self.place)

    def is_valid(self, here):
        return self.whole and self.age() <= ROUND_VALID and self.metres(here) <= ROUND_METRES


def is_plate_there(plate, icon):
    from tasks.combat.field import KIBO_PLATE_PERSIST_PX
    return math.dist(plate.icon, icon) <= KIBO_PLATE_PERSIST_PX


class LookRoundMixin:
    """For FieldWorldGuard"""

    def look_round(self):
        """
        Nothing may be locked on, that holds the view. With a sign of a special kibo or in a fight the view stays where
        it is, else it is turned to the front again.

        Returns:
            LookRound:

        Pages:
            in: page_main
            out: page_main
        """
        start = time.time()
        look = LookRound(place=self.minimap.position)
        front = self.minimap.update(self.device.image, rotation=False).camera
        hp = self._round_hp()
        if self.is_special_here():
            # Nothing is struck here anyway (field_special_now), and only what a picture shows is handed over
            look.end, look.back = self._round_marker(look), True
            self._round_log(look)
            return look
        watch, turned = self.joystick.look, 0.

        def watched():
            # The pictures of the turn too: a marker shows before its side is looked at
            if watch is not None:
                watch()
            self.special_look(interval=0., fight=True)

        self.joystick.look = watched
        try:
            for stop in range(1, ROUND_STOPS + 1):
                if time.time() - start > ROUND_SECONDS:
                    look.end = 'time'
                    break
                turn = self.joystick.camera_turn_rest(ROUND_TURN)
                turned += turn.degrees
                if not turn.seen:
                    look.end = 'turn'
                    break
                look.end = self._round_side(look, round(stop * ROUND_TURN), start, hp)
                if look.end:
                    break
            if look.end not in ('sign', 'fight'):
                look.back = self._round_back(turned, front, known=look.end != 'turn')
                if self.field_marker_sign(start):
                    # On the way back
                    look.end = self._round_marker(look)
        finally:
            self.joystick.look = watch
            # Where it points is read anew by the walk
            self.map_camera = None
        look.seconds = time.time() - start
        self._round_log(look)
        return look

    @staticmethod
    def _round_log(look):
        unread = '; '.join(str(plate) for plate in look.unread)
        logger.attr('LookRound', f'{len(look.sides)} sides in {look.seconds:.1f}s, {look.end or "whole"}, to the front '
                                 f'again: {look.back}, {look.read} read ({look.soon} just came), may be special: '
                                 f'{look.wary}, not read [{unread}], would hold: {look.held()}')

    def look_round_struck(self, look):
        """
        The line of the first strike after it

        Args:
            look (LookRound | None): The last one of this visit
        """
        if look is None:
            logger.attr('LookRoundStrike', 'no look round before it')
            return
        now, here = time.time(), self.minimap.position
        ages = ', '.join(f'{side}: {now - shown:.1f}s' for side, shown in look.sides)
        logger.attr('LookRoundStrike', f'{ages}, {look.metres(here):.1f} m from there, whole: {look.whole}, '
                                       f'valid: {look.is_valid(here)}, would hold: {look.held()}')

    def _round_hp(self):
        return self.hp_ratio() if self.is_hp_bar() else None

    def _round_back(self, turned, front, known):
        """
        Args:
            turned (float): Degrees since the front
            front (float | None): Where the view looked then
            known (bool): If every turn was seen

        Returns:
            bool: If the view looks there again
        """
        if known:
            turn = self.joystick.camera_turn_rest(angle_diff(0., turned))
            if turn.seen and abs(angle_diff(turned + turn.degrees, 0.)) <= ROUND_BACK:
                return True
        return front is not None and bool(self.camera_set(front, threshold=ROUND_BACK))

    def _round_side(self, look, side, start, hp):
        """
        Read one side

        Returns:
            str: Why the round ends here, '' if it goes on
        """
        shown = getattr(self.device, 'frame_time', None) or time.time()
        look.sides.append((side, shown))
        plates = self._round_plates()
        if end := self._round_sign(look, plates, start) or self._round_fight(hp):
            return end
        first = [plate.icon for plate, *_ in plates]
        unread = [SidePlate(side, plate.icon, size, why, text) for plate, size, text, why in plates if why]
        look.read += len(plates) - len(unread)
        look.soon += sum(not why for *_, why in plates) if time.time() - shown < WORD_SECONDS else 0
        if not unread:
            return ''
        save_frame(self.device.image, 'look_round', f'{side}', quick=True)
        for _ in self.loop(timeout=ROUND_AGAIN):
            pass
        plates = self._round_plates()
        if end := self._round_sign(look, plates, start) or self._round_fight(hp):
            return end
        for plate in unread:
            self._round_again(look, plate, plates)
        look.unread += [SidePlate(side, plate.icon, size, why, text, 'new') for plate, size, text, why in plates
                        if why and not any(is_plate_there(plate, icon) for icon in first)]
        return ''

    @staticmethod
    def _round_again(look, plate, plates):
        """
        What the second picture of a side says about a plate that was not read. Only its name frees it: one that is not
        found again has the size it had, and a sign on it stays.
        """
        near = [row for row in plates if is_plate_there(row[0], plate.icon)]
        if not near:
            plate.after = 'gone'
        else:
            _, size, text, why = min(near, key=lambda row: math.dist(row[0].icon, plate.icon))
            if not why:
                look.read += 1
                return
            plate.after = 'larger' if size >= plate.size * ROUND_GROWN else 'still'
            plate.size = max(size, plate.size)
            if why in ROUND_SIGNS and plate.why not in ROUND_SIGNS:
                plate.why, plate.text = why, text
        look.unread.append(plate)

    def _round_plates(self):
        """
        Returns:
            list[tuple]: (plate, size, text, why it does not surely name an ordinary kibo) of the plates of this picture
        """
        from tasks.combat.field import KIBO_START_AREA
        image, rows = self.device.image, []
        shown = self.field_plates_shown()
        missed = guard_missed(image, area=KIBO_START_AREA, known=shown)
        for plate in shown + missed:
            text, why = plate_ordinary(image, plate)
            if plate in missed and plate.scale > PLATE_READ_MOST:
                # As field_missed_look(): how a special one of that size reads is not known
                why = why or 'size'
            rows.append((plate, plate_scale(image, plate) or plate.scale, text, why))
        return rows

    def _round_sign(self, look, plates, start):
        """
        Returns:
            str: 'sign' or 'near' if this picture has one of a special kibo, or one on the way here had. '' if not
        """
        for plate, _, text, why in plates:
            if why == 'special':
                look.sign = 'name', self.field_special_named(plate, text)
                return 'sign'
        return self._round_marker(look) if self.field_marker_sign(start) else ''

    def _round_marker(self, look):
        """
        Returns:
            str: 'sign' if a picture shows a marker, the word or a figure on the minimap. What only a record tells is
                'near': handed over it would be searched for from nothing, with cards, at every visit
        """
        # Seen on one picture the next one tells: where it is, or that it is to be looked for again (special_once)
        self.special_look_now()
        if self.special_sight is None and not self.is_special_once_near():
            return 'near'
        look.sign = 'marker', None
        return 'sign'

    def _round_fight(self, hp):
        """
        Returns:
            str: 'fight' if one began: a bar, the combo counter or auto battle shows, or something hits her
        """
        if self.is_special_hidden() or enemy_bars(self.device.image, near=True):
            return 'fight'
        for again in (False, True):
            if again:
                # One picture of her HP may be misread
                self.device.screenshot()
            now = self._round_hp()
            if None in (now, hp) or now >= hp - ROUND_HIT:
                return ''
        return 'fight'
