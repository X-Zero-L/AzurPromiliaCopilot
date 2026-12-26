"""
The name of one special kibo out of all looks at its plate. The glyphs are 8 px high, a single look reads them right in
one of two to one of ten: 萤萤 was read 蓝萤, 萤壶, 莹堂, 童萤, 萤莹 and never once right (live 12-25 14:16). How well
each known name fits the picture of the line tells more than the glyphs read.

One look has to be sure of the name, and all of them together still. A kibo that stands still behind a plant gives the
same picture again and again: four times the same doubtful look added up to 库库 for a 库库尔.

118 name lines of twelve special kibo met 12-22 to 12-25, each alone and without its place: 111 were named right, none
wrong, however often one was repeated. 6 of the other 7 are of that 库库尔. All looks of one kibo named each of them.
"""
import math
import re
from collections import Counter, deque
from functools import lru_cache

import cv2
import numpy as np

from alasio.base.image.imfile import crop
from alasio.logger import logger

from module.base.lang import game_lang
from module.ocr.models import OCR_MODEL
from tasks.kibo.keywords import KiboSource, KiboSpecies

# Words before the name on a plate. A 闪光 one has none, the word SPECIAL above it alone tells it
TAGS = {'cn': ('', '异色', '星彩'), 'jp': ('', '異彩の', '星彩の')}
# How much the line is enlarged, as for reading it
ZOOM = 4
# Looks kept until the name is asked for, each takes 0.15 s then
LOOKS = 4
# Logarithm of the likelihood of the name that fits best. Below it the line is another text
FIT = -20.
# What one look can say against a name at most: a look at something else must not outweigh the others
AGAINST = 12.
# How much more likely than the next species, on one look and over all of them. A wrong one was up to 5.3 before the
# right one on a look. And than the same name with another word before it, there it was 1.6
SURE = 8.
SURE_TAG = 4.
# A name farther to the right of the middle of its plate, in widths of the word SPECIAL, has something before it that is
# hidden: a word of two glyphs moves it by 0.2, those read whole were up to 0.05 off
ASIDE = 0.1
# Where a kibo lives by the game data and the level read: of ten special ones met 12-24 and 12-25 nine stood within 11 m
# of a fight of their species, at its level or one below. What that counts
NEAR_METRES = 25
NEAR_LEVELS = 1
NEAR = 4.
# Behind the name on the showcase of a species the codex did not have, read 飞NEW, 咩鸣狼 NEW and 猎燃狂鲨NEV
BADGE = 'NEW'
BADGE_READ = re.compile(r'\s*NE[WV]$')
# Before the name on the notice of a catch, the level is not always there
LEVEL_READ = re.compile(r'Lv\.?\s*\d+\s*')
# As SURE, for the large type of a showcase or a notice. 972 lines with the names of both games, drawn with the fonts of
# the game and blurred: the best was right on all of them, for the 91 whose text was no name by 4.5 and more
SURE_LARGE = 3.
# As FIT, for the same: they fitted by -5 and more unless blurred beyond reading. Of a kibo APC does not know yet the
# best other name fits by -8.3 and less, but for four of 124: 夜蝠 in a 小夜蝠 (-5), 浮蝶 in a 小浮蝶, クックル for a
# クック, チョフコ for a チョノコ (-7)
FIT_LARGE = -8.


def split_tag(name):
    """
    Args:
        name (str): e.g. '异色蓝羽西格'

    Returns:
        tuple[str, str]: ('异色', '蓝羽西格'), the first one '' without such a word
    """
    name = re.sub(r'[^぀-ヿ一-鿿·]', '', name or '')
    tag = max((tag for tags in TAGS.values() for tag in tags if name.startswith(tag)), key=len)
    return tag, name[len(tag):]


def species_near(plane, position, level=0):
    """
    Args:
        plane (int):
        position (tuple[float, float] | None): World (x, z)
        level (int): As read, 0 if unknown

    Returns:
        set[int]: KiboSpecies ids with a fight there, at that level on one of the map levels; of a camp with changing
            kibo those of every list
    """
    if position is None:
        return set()
    return {source.id for source in KiboSource.instances.values()
            for (there, x, z), levels in [*((f[:3], f[5]) for f in source.fights),
                                          *((f[:3], f[4]) for f in source.random_fights)]
            if there == plane and math.dist((x, z), position) <= NEAR_METRES
            and (not level or any(abs(level - known) <= NEAR_LEVELS for known in levels))}


@lru_cache(maxsize=2)
def known_names(lang):
    """
    Returns:
        tuple[tuple[str, ...], tuple[str, ...]]: The names of all that can be caught, and the lines they can make: each
            name with each of TAGS before it, name by name
    """
    names = tuple(sorted({name for species in KiboSpecies.instances.values()
                          if species.catchable and (name := getattr(species, lang, ''))}))
    return names, tuple(tag + name for name in names for tag in TAGS[lang])


def line_fits(line, lang):
    """
    Args:
        line (np.ndarray): Picture of one line, RGB
        lang (str): Of TAGS

    Returns:
        np.ndarray | None: How well it fits, of the shape (names, TAGS), None if it is another text
    """
    line = cv2.resize(line, None, fx=ZOOM, fy=ZOOM, interpolation=cv2.INTER_CUBIC)
    fits = OCR_MODEL.rec_among(line, known_names(lang)[1])[2]
    return fits.reshape(-1, len(TAGS[lang])) if fits.max() >= FIT else None


@lru_cache(maxsize=2)
def every_name(lang):
    """
    Returns:
        tuple[str, ...]: The names of all kibo, also of those that come out of an egg only
    """
    return tuple(sorted({name for species in KiboSpecies.instances.values() if (name := getattr(species, lang, ''))}))


def name_by_picture(line, text, lang):
    """
    The name on a line of large type whose text is no name. The reader takes the best character at each place on its own
    and leaves a rare one out: 飞鳐 was 飞 and 飞解 on every look (live 12-26 00:45, a first catch).

    Args:
        line (np.ndarray): Picture of the line, RGB
        text (str): As read
        lang (str): Of TAGS

    Returns:
        str: '异色飞鳐', '' if no name fits it, or two do
    """
    level = LEVEL_READ.match(text)
    level = level.group() if level else ''
    names = every_name(lang)
    lines = tuple(level + tag + name + badge for name in names for tag in TAGS[lang] for badge in ('', BADGE))
    fits = OCR_MODEL.rec_among(line, lines)[2].reshape(len(names), len(TAGS[lang]), 2).max(axis=2)
    name, tag = np.unravel_index(np.argmax(fits), fits.shape)
    fit, before = fits[name, tag], ahead(fits.max(axis=1), name)
    logger.info(f'No name in {text!r}: {TAGS[lang][tag]}{names[name]} fits {fit:.1f}, {before:.1f} before the next')
    if fit < FIT_LARGE or before < SURE_LARGE or ahead(fits[name], tag) < SURE_TAG:
        return ''
    return TAGS[lang][tag] + names[name]


def read_name(ocr, image, candidates=None):
    """
    The name of a kibo that was got, on its showcase or on the notice of a catch

    Args:
        ocr (Ocr): Of the line
        image (np.ndarray): Screenshot
        candidates (list[KiboSpecies]): Only these

    Returns:
        tuple[KiboSpecies | None, str, bool]: The species, its name as read (异色蓝羽西格尼), and if the badge of a new
            species stands behind it
    """
    text = ocr.ocr_single_line(image)
    name = BADGE_READ.sub('', text).strip()
    lang = game_lang() if game_lang() in TAGS else 'cn'
    plain = split_tag(name)[1]
    if plain and plain not in every_name(lang):
        # Close to a name is not enough: ドゥル reads ドウル, and that has another one in it, ウル
        name = name_by_picture(crop(image, ocr.area, copy=False), name, lang) or name
    return (KiboSpecies.find_ocr(split_tag(name)[1], candidates=candidates), name,
            BADGE_READ.search(text) is not None)


def ahead(row, index):
    """
    Returns:
        float: How much more one of the numbers is than the best of the others
    """
    return row[index] - np.delete(row, index).max()


class NameVotes:
    """
        votes = NameVotes('cn')
        votes.add(plate)
        votes.name(plane, position)     # '萤萤', '' if the looks do not tell
    """

    def __init__(self, lang='cn'):
        self.lang = lang if lang in TAGS else 'cn'
        # (picture, SpecialPlate.aside) not looked at yet, and how well the names fit those before
        self.lines = deque(maxlen=LOOKS)
        self.looks = []
        # For the log
        self.reads = Counter()
        self.levels = Counter()

    def add(self, plate):
        """
        Args:
            plate (SpecialPlate):
        """
        if plate.line is not None:
            self.lines.append((plate.line, plate.aside))
            self.reads[plate.name] += 1
        if plate.level:
            self.levels[plate.level] += 1

    @property
    def level(self):
        """
        Returns:
            int: The one read most, 0 if none
        """
        return self.levels.most_common(1)[0][0] if self.levels else 0

    def told(self, plane=0, position=None):
        """
        Args:
            plane (int): Where it is
            position (tuple[float, float] | None): World (x, z), None if not known

        Returns:
            tuple[KiboSpecies | None, str | None]: And the word before its name, None if that is not told
        """
        while self.lines:
            line, aside = self.lines.popleft()
            fits = line_fits(line, self.lang)
            if fits is None:
                continue
            if aside > ASIDE:
                # A plain name is no better than one with a word that does not show
                fits = np.maximum(fits, fits[:, :1])
            self.looks.append(np.maximum(fits - fits.max(), -AGAINST))
        if not self.looks:
            return None, None
        names, _ = known_names(self.lang)
        near = species_near(plane, position, self.level)
        near_names = {getattr(KiboSpecies.instances[i], self.lang) for i in near}
        lives = np.array([NEAR * (name in near_names) for name in names])
        together = sum(self.looks)
        best = int(np.argmax(together.max(axis=1) + lives))
        # Of all together, and of the look that is surest of it: by its picture alone, another one may live there too
        if min(ahead(together.max(axis=1) + lives, best),
               max(ahead(look.max(axis=1), best) for look in self.looks)) < SURE:
            return None, None
        same = [s for s in KiboSpecies.instances.values() if s.catchable and getattr(s, self.lang) == names[best]]
        # Two species can have one name
        species = min(same, key=lambda s: (s.id not in near, s.id))
        tag = int(np.argmax(together[best]))
        sure = min(ahead(together[best], tag), max(ahead(look[best], tag) for look in self.looks))
        return species, TAGS[self.lang][tag] if sure >= SURE_TAG else None

    def name(self, plane=0, position=None):
        """
        Returns:
            str: '星彩棕木鹿', the plain name for a 闪光 one, '' if the looks do not tell it or not its kind
        """
        species, tag = self.told(plane, position)
        return '' if species is None or tag is None else tag + getattr(species, self.lang)
