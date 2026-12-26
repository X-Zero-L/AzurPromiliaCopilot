"""
Whose HP bar is at the top of the screen, all through a fight: a second boss may join, and it may be a special one.

A reading of the name takes 0.2 s, far too long for every look. The white letters stand still over whatever is behind
them, so a look only checks if the strokes of the last plain name are still there (BossLetters, 0.4 ms). It is read
again when they are not, and when the bar was gone for a moment.
"""
import cv2
import numpy as np

from tasks.combat.boss_catch import (
    OCR_BOSS_NAME,
    boss_name_is_special,
    boss_name_is_unclear,
    boss_name_says_special,
    is_boss_name,
    is_plate_text,
)

# Re-check the name every so many seconds while it is not known
BOSS_NAME_OCR_INTERVAL = 1.5
# Seconds from its first bar on in which nothing is pressed until its name was read: it may say 星彩
BOSS_NAME_SECONDS = 3
# Readings of a bar that is there with no name in them, and seconds without that bar, after which it is left alone. On a
# slow host 3 s were two readings, and then it was fought (live 12-24 20:22, a plate over a head that time)
BOSS_UNREAD_READINGS = 5
BOSS_HIDDEN_SECONDS = 5
# And at least as many looks without it: on a slow host 5 s are three, and an effect hides it on some of them
BOSS_HIDDEN_LOOKS = 6
# A stroke of a letter: so light in every colour, and so much lighter than the dark edge around it
STROKE_LIGHT = 190
STROKE_EDGE = 70
# So light it stays, and on so many of the strokes. The same name mostly has 0.96 and more (1,685 bars of 12-20 to
# 12-25). Drawn with a font, 炎鬃霸主 and 铁鬃霸主 have 0.89, a 星彩 form and its plain one up to 0.62
STROKE_STAYS = 170
STROKE_SHARE = 0.92
# Fewer of them are no name: one of two letters has about 100
STROKES_LEAST = 60


class BossLetters:
    """
    The strokes of the letters over the HP bar on one look
    """

    def __init__(self, image):
        """
        Args:
            image (np.ndarray): Screenshot, RGB
        """
        x1, y1, x2, y2 = OCR_BOSS_NAME
        part = image[y1:y2, x1:x2]
        light = part.min(axis=2)
        dark = cv2.erode(part.max(axis=2), np.ones((5, 5), np.uint8))
        self.strokes = (light >= STROKE_LIGHT) & (light.astype(np.int16) - dark >= STROKE_EDGE)
        self.number = int(self.strokes.sum())

    def __bool__(self):
        return self.number >= STROKES_LEAST

    def share(self, image):
        """
        Returns:
            float: How much of them is still there on another look
        """
        x1, y1, x2, y2 = OCR_BOSS_NAME
        light = image[y1:y2, x1:x2].min(axis=2)
        return float((light[self.strokes] >= STROKE_STAYS).mean()) if self.number else 0.

    def same(self, image):
        """
        Returns:
            bool: If the same name stands there
        """
        return bool(self) and self.share(image) >= STROKE_SHARE


class BossNames:
    """
    The names read off the boss bar in one fight, one look() per look at the screen:

        special = names.look(image, bar is not None, now, ends)   # its name if a special one stands there
        if names.is_given_up(now): ...                      # it is left alone
        if names.wait(now): ...                             # nothing is pressed

    Nothing is pressed before its name was read twice, and without a name it is left alone. Not `strict`, for the fights
    of a quest: once is enough, and after BOSS_NAME_SECONDS it is fought without.
    """

    def __init__(self, read, boss=None, confirm=0.6, strict=True):
        """
        Args:
            read (callable): Name on a screenshot, boss_name_ocr()
            boss (WorldBoss | None): Whose name is expected
            confirm (float): Seconds after which a second look confirms the first one. A bar that was gone for as long
                may be that of another boss
            strict (bool): If it may not be hit without its name
        """
        self.strict = strict
        self.read = read
        self.boss = boss
        self.confirm = confirm
        # Every plain name read in this fight, once
        self.names = []
        # Looks in a row with a bar, when the first and the last of them was, and readings since then
        self.looks = 0
        self.since = self.last = 0.
        self.reads = 0
        self.read_at = 0.
        # Since when a bar whose name is not known is shown, the looks with it since then, and those without it since
        # the last of them
        self.first = 0.
        self.seen = self.gone = 0
        self.known = False
        # Readings since then that told nothing, and if a name was read twice since the bar is shown
        self.unread = 0
        self.confirmed = False
        # Plain readings of the name that is shown, one after the other. Two are enough, as long as its letters stay
        self.plain = 0
        self.name = ''
        self.letters = None
        self.same = False
        # Readings that say a special one, and the first one that does or may, with its time
        self.hits = 0
        self.doubt = None
        # If what looks like a bar on this look is the plate over the head of an elite. What the last reading of one
        # said, and when that was
        self.is_plate = False
        self.plate = False
        self.plate_at = 0.

    def look(self, image, shown, now, ends=None):
        """
        Args:
            image (np.ndarray): Screenshot, RGB
            shown (bool): If there is a boss bar on it
            now (float): time.time()
            ends (int | None): Ends of the bar that show, boss_bar_ends(). None or 2: nothing to ask

        Returns:
            str: Name of a special boss, it must not be hit. '' if none is known of
        """
        self.is_plate = ends in (0, 1) and self._is_plate(image, now, ends)
        if ends in (0, 1):
            shown = not self.is_plate
        elif ends:
            self.plate_at = 0.
        if shown:
            self._shown(image, now)
            return self._read(image, now) if self._is_due(now) else ''
        self.looks = self.reads = 0
        self.gone += 1
        if self.seen == 1 and not self.plain and not self.doubt and self._is_gone(now):
            # On one look only, with no name: whatever it was, it starts anew if it comes back
            self.first, self.seen, self.unread = 0., 0, 0
        if (self.confirmed if self.strict else self.names) and now - self.last >= self.confirm:
            # It faded out with its boss: nothing to wait for before the next one
            self.known = True
        return ''

    def unsure(self, now):
        """
        Returns:
            str: A name that may be special, and nothing since then says that it is a plain one. It is left alone
        """
        return self.doubt[0] if self.doubt and now - self.doubt[1] >= BOSS_NAME_SECONDS else ''

    def wait(self, now):
        """
        Returns:
            bool: If the name of the boss has to be read before anything is pressed, also while its bar is hidden for a
                look
        """
        return bool(self.doubt) or bool(self.first) and not self.known and (
            self._is_nameless or now - self.first < BOSS_NAME_SECONDS)

    def is_given_up(self, now):
        """
        Returns:
            bool: If its name could not be read, and it may not be hit without
        """
        return self._is_nameless and bool(self.first) and not self.known and not self.doubt and (
            self.unread >= BOSS_UNREAD_READINGS or self._is_gone(now))

    def is_shown(self, now):
        """
        Returns:
            bool: If the bar is there for more than a look
        """
        return self.looks >= 2 and now - self.since >= self.confirm

    @property
    def _is_nameless(self):
        """
        Returns:
            bool: If this bar may not be hit however long its name is waited for. Not one that had its name twice, and
                has an effect over it since then
        """
        return self.strict and not self.confirmed

    @property
    def needed(self):
        """
        Returns:
            int: Plain readings of a name after which it is known
        """
        return 2 if self.strict else 1

    def _is_gone(self, now):
        return now - self.last >= BOSS_HIDDEN_SECONDS and self.gone >= BOSS_HIDDEN_LOOKS

    def _is_plate(self, image, now, ends):
        """
        Only a part of the outline of a bar shows: the plate over the head of an elite that stands close, `Lv.63 ELITE`,
        or a boss bar with an effect over its ends. The text tells. With one end of a bar there, nothing read is no
        proof of a plate.

        Returns:
            bool: If it is such a plate
        """
        if self.letters is not None and self.letters.same(image):
            return False
        if now - self.plate_at >= self.confirm:
            self.plate_at = now
            text = self.read(image)
            self.plate = is_plate_text(text) if ends else not is_boss_name(text)
        return self.plate

    def _shown(self, image, now):
        same = self.letters is not None and self.letters.same(image)
        if not self.looks:
            self.since = now
            if self.known and not same and now - self.last >= self.confirm:
                # Back after a moment with other letters, it may be the bar of another one
                self.plain = min(self.plain, 1)
                if self.strict:
                    self.known, self.confirmed, self.first = False, False, now
                    self.plain = self.unread = self.seen = 0
        if self.same and not same:
            self.reads = 0
        self.first = self.first or now
        self.known = self.known or same and self.plain >= self.needed
        self.same = same
        self.looks += 1
        self.seen += 1
        self.gone = 0
        self.last = now

    def _is_due(self, now):
        if self.plain >= 2 and self.same:
            return False
        if self.doubt or self.looks == 1 and self.plain < 2:
            return True
        if self.strict and self.known and self.letters and not self.same:
            # Other letters than those of the name that is known: read before the next hit
            return True
        quick = self.reads < 2 or not self.known and (self._is_nameless or now - self.first < BOSS_NAME_SECONDS)
        return now - self.read_at >= (self.confirm if quick else BOSS_NAME_OCR_INTERVAL)

    def _read(self, image, now):
        """
        Returns:
            str: Name of a special boss, '' if it does not surely say so
        """
        self.reads += 1
        self.read_at = now
        name = self.read(image)
        if boss_name_is_special(name, boss=self.boss):
            self.hits += 1
            self.plain = 0
            self.doubt = self.doubt or (name, now)
            return name if boss_name_says_special(name) or self.hits >= 2 else ''
        if boss_name_is_unclear(name, boss=self.boss):
            # A letter too many: no plain one, and alone no special one either
            self.plain = 0
            self.doubt = self.doubt or (name, now)
            return ''
        if not is_boss_name(name):
            # 「Lv.63 ELITE」 or nothing: that does not say whose bar it is. Other letters than those of the last name
            # are waited for, as on the first bar
            if self.known and self.letters and not self.same:
                self.known, self.first, self.unread = False, now, 0
            self.unread += 1
            return ''
        if name not in self.names:
            self.names.append(name)
            if self.plain >= 2:
                # Another one, to be confirmed as the first one was
                self.plain, self.reads = 0, 1
                self.confirmed, self.first = False, now
        if self.strict and self.plain and name != self.name and not self.same:
            # Two readings of two names say nothing about either
            if self.plain >= 2:
                self.confirmed, self.first, self.unread = False, now, 0
            self.plain = 0
            self.unread += 1
        else:
            self.unread = 0
        self.name = name
        self.plain += 1
        self.known = self.plain >= self.needed
        self.confirmed = self.confirmed or self.plain >= 2
        if not self.same:
            self.letters = BossLetters(image)
            self.same = bool(self.letters)
        if self.plain >= 2:
            self.hits, self.doubt = 0, None
        return ''
