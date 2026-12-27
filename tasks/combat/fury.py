"""
The word 「FURY」 under the HP bar at the top. By the game's table an elite of the open world gets into its rage once in
a fight, from the later of half its HP and about 60 s on. A boss with several HP bars shows it as its next bar begins.
What that does to a fight is measured for few of them: FuryLog writes down when it shows and what both sides lose
meanwhile, and changes nothing.
"""
import os
from functools import cache

import cv2
from alasio.base.image.imfile import crop
from alasio.logger import logger

from module.base.imread import imread

# 255 on the strokes of the word, 0 on the dots between them, 128 is not asked
WORD = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../assets/combat/fury/word.webp')
WORD_AREA = (606, 78, 676, 104)
# The share of orange strokes less that of orange dots between them: 0.52 and more on 110 pictures with the whole word,
# 0.02 at most on 2,000 others
WORD_LEAST = .35
# Seconds from the first look without the word to the one that ends it, an effect may lie over it
WORD_GONE = .6


@cache
def _word():
    word = imread(WORD, cv2.IMREAD_GRAYSCALE)
    return word == 255, word == 0


def is_fury(image):
    """
    Args:
        image (np.ndarray): 1280x720 RGB screenshot

    Returns:
        bool: If 「FURY」 shows under the HP bar at the top
    """
    red, green, blue = (part.astype(int) for part in cv2.split(crop(image, WORD_AREA, copy=False)))
    orange = (red >= 150) & (red - blue >= 70) & (red - green >= 25)
    strokes, between = _word()
    return bool(orange[strokes].mean() - orange[between].mean() >= WORD_LEAST)


class FuryLog:
    """
    One look() per look of a fight by hand, end() when it is over
    """

    def __init__(self):
        # When the word showed first and last, and the first look without it, 0 if there is none
        self.begun = self.seen_at = self.gone_at = 0.
        self.name = ''
        # What was read on the first look, and on the first one without the word
        self.first = self.after = ''

    def look(self, image, now, hp=None, slot=None, name='', since=0.):
        """
        Args:
            image (np.ndarray):
            now (float): time.time()
            hp (float | None): Own HP of the member on the field
            slot (int | None): Its slot
            name (str): Of the enemy, '' if not read
            since (float): Seconds of the fight so far
        """
        if is_fury(image):
            self.seen_at, self.gone_at, self.after = now, 0., ''
            if not self.begun:
                self.begun, self.name = now, name or 'boss'
                self.first = self._state(image, hp, slot)
                logger.attr('Fury', f'{self.name}, {since:.0f} s into the fight, {self.first}')
        elif self.begun:
            if not self.gone_at:
                self.gone_at, self.after = now, self._state(image, hp, slot)
            elif now - self.gone_at >= WORD_GONE:
                self.end()

    def end(self):
        if self.begun:
            logger.attr('Fury', f'{self.name}, over after {self.seen_at - self.begun:.0f} s, from {self.first} to '
                                f'{self.after or "the end of the fight"}')
        self.begun, self.gone_at, self.after = 0., 0., ''

    @staticmethod
    def _state(image, hp, slot):
        # boss_catch.py imports the controller, that needs this file
        from tasks.combat.boss_catch import boss_bar
        bar = boss_bar(image)
        its = 'unread' if bar is None or bar.ratio is None else f'{bar.ratio:.1%}'
        return (f'its HP {its}, {bar.lives if bar is not None else "?"} bars left, '
                f'own HP {"unread" if hp is None else f"{hp:.0%}"} (slot {slot})')
