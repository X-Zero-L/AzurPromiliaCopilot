"""
The kibo picker of 快捷编队 (the list a slot's kibo opens): who each cell is, at which level, and the kibo of each slot.

A cell shows the kibo's pixel sprite (pet.petPixelIcon) on a pedestal and a label under it: its name with 显示名字 on,
"Lv.N" with it off, 家园中 / 骑乘中 instead of either while the kibo works in the homestead or is ridden. The labels are
small and the stream blurs them (柔风鹰 -> 柔风, 夜蝠 -> 夜, 冰灵仔 -> 南灵仔, two-character names often vanish), so the
species is told by its sprite (assets/home/ranch/kibo, dev_tools/ranch_sprites.py), the label only narrows the
candidates; the level is a digit read right of "Lv.". The slots on top show the same sprite a little smaller and the
level on a badge below it; an empty slot shows a grey placeholder that matches no sprite.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from module.ocr.ocr import Digit

# Cells: 3 rows of 10, the label's middle at (x, y)
KIBO_CELL_X0 = 145
KIBO_CELL_DX = 110
KIBO_CELL_Y = (412, 520, 630)
# The sprite stands above the label
CELL_SPRITE_TOP, CELL_SPRITE_BOTTOM, CELL_SPRITE_HALF = 75, 5, 50
CELL_SPRITE_SCALE = 0.7
# The slots: their kibo sprite and the level badge under it
SLOT_SPRITE_X = (503, 710, 910)
SLOT_SPRITE_AREA = (110, 225)
SLOT_SPRITE_LEFT, SLOT_SPRITE_RIGHT = 70, 50
SLOT_SPRITE_SCALE = 0.65
SLOT_LEVEL = ((505, 209, 545, 229), (707, 186, 750, 206), (910, 211, 950, 231))
# A sprite match this good is the species, when the next species is this far behind
SPRITE_SURE = 0.68
SPRITE_MARGIN = 0.06
# Most right ones match at 0.75-0.95: below it the log line of the house shows the match
SPRITE_NOTE = 0.75
# A lit (own) cell matching one of the squad's own kibo this well, this far ahead of the others, is that kibo
# (12-21: 0.37-0.58 for the right one, 0.09-0.29 for the others and for cells of other kibo)
OWN_SURE = 0.33
OWN_MARGIN = 0.08
# Spread of the pixels above a pedestal below which the cell is empty
CELL_EMPTY_STD = 15
# Sprites kept from the half-size search for the full-size one
COARSE_KEEP = 10
# The slot being edited, its glow behind the kibo: the wanted species this good is on it
SLOT_EDITED_SURE = 0.5
# A slot sprite this good is a kibo, below it the slot is empty
SLOT_SURE = 0.7
HOME_WORDS = ('家园',)
RIDE_WORDS = ('骑乘',)

OCR_KIBO_LEVELS = [
    [Digit((KIBO_CELL_X0 + c * KIBO_CELL_DX - 4, KIBO_CELL_Y[r] - 11, KIBO_CELL_X0 + c * KIBO_CELL_DX + 30,
            KIBO_CELL_Y[r] + 11), name=f'OCR_KIBO_LEVEL_{r}_{c}') for c in range(10)]
    for r in range(3)
]
OCR_SLOT_LEVELS = [Digit(area, name=f'OCR_TEAM_KIBO_LEVEL_{i}') for i, area in enumerate(SLOT_LEVEL, 1)]


def cell_xy(row: int, col: int) -> Tuple[int, int]:
    return KIBO_CELL_X0 + col * KIBO_CELL_DX, KIBO_CELL_Y[row]


@lru_cache(maxsize=1)
def fighters() -> Dict[int, str]:
    """species id -> name of every kibo that can be carried (a KiboSpecial of tier > 0) and has a sprite"""
    from tasks.combat.keywords import KiboSpecial
    from tasks.home.ranch import sprite
    from tasks.kibo.keywords import KiboSpecies
    out = {}
    for ident in KiboSpecial.instances:
        species = KiboSpecies.instances.get(ident)
        if species is None or not species.rarity or not species.cn:
            continue
        if sprite(ident) is not None:
            out[ident] = species.cn
    return out


@lru_cache(maxsize=1)
def jp_names() -> Dict[int, str]:
    """species id -> JP name of the kibo that can be carried"""
    from tasks.kibo.keywords import KiboSpecies
    return {i: KiboSpecies.instances[i].jp for i in fighters() if KiboSpecies.instances[i].jp}


@lru_cache(maxsize=None)
def _template(species: int, scale: float):
    from tasks.home.ranch import sprite
    image = sprite(species)
    if image is None:
        return None
    w, h = round(image.shape[1] * scale), round(image.shape[0] * scale)
    rgb = cv2.resize(image[:, :, :3], (w, h), interpolation=cv2.INTER_AREA)
    mask = (cv2.resize(image[:, :, 3], (w, h), interpolation=cv2.INTER_AREA) > 200).astype(np.uint8)
    return rgb, cv2.merge([mask, mask, mask])


def sprite_scores(window: np.ndarray, candidates: Iterable[int], scale: float,
                  coarse: int = COARSE_KEEP) -> List[Tuple[float, int]]:
    """
    (match, species) of the candidates' sprites in the window, best first. Many candidates are first matched at half
    size and only the best `coarse` of them at full size (a 218-sprite search costs a tenth of the full one).
    """
    candidates = list(candidates)
    if coarse and len(candidates) > coarse:
        small = cv2.resize(window, (window.shape[1] // 2, window.shape[0] // 2), interpolation=cv2.INTER_AREA)
        rough = _scores(small, candidates, scale / 2)
        candidates = [ident for _, ident in rough[:coarse]]
    return _scores(window, candidates, scale)


def _scores(window: np.ndarray, candidates: Iterable[int], scale: float) -> List[Tuple[float, int]]:
    out = []
    for ident in candidates:
        t = _template(ident, scale)
        if t is None:
            continue
        rgb, mask = t
        if rgb.shape[0] >= window.shape[0] or rgb.shape[1] >= window.shape[1]:
            continue
        result = cv2.matchTemplate(window, rgb, cv2.TM_CCOEFF_NORMED, mask=mask)
        result[~np.isfinite(result)] = 0
        out.append((float(result.max()), ident))
    out.sort(reverse=True)
    return out


@lru_cache(maxsize=1)
def twins() -> Dict[int, Tuple[int, ...]]:
    """species -> the species drawn with the very same sprite (火花雀 and 小火球, 加多利 and 木钉), lowest id first"""
    import hashlib
    import os
    from alasio.ext import env
    from tasks.home.ranch import SPRITE_FOLDER
    groups = {}
    for ident in sorted(fighters()):
        with open(os.path.join(str(env.PROJECT_ROOT), SPRITE_FOLDER, f'{ident}.webp'), 'rb') as f:
            groups.setdefault(hashlib.md5(f.read()).hexdigest(), []).append(ident)
    return {ident: tuple(group) for group in groups.values() for ident in group}


def _same_name_lead(scores: List[Tuple[float, int]], names: Dict[int, str]) -> float:
    """How far the best match leads the best one of another kibo (twins share a sprite, they count as one)"""
    if not scores:
        return 0.0
    best, ident = scores[0]
    group = set(twins().get(ident, (ident,)))
    other = next((s for s, i in scores[1:] if names.get(i) != names.get(ident) and i not in group), 0.0)
    return best - other


def _twin_pick(ident: int, narrowed: Sequence[int]) -> int:
    """Of species sharing one sprite: the one the label names, else the lowest id (the common catchable one)"""
    group = twins().get(ident, (ident,))
    named = [i for i in group if i in narrowed]
    return named[0] if named else group[0]


def label_candidates(text: str, names: Dict[int, str]) -> List[int]:
    """
    Species a label can be, best guesses first: its exact name, names with one wrong character, names sharing two
    characters with it (柔风 -> 柔风鹰), names sharing one (夜 -> 夜蝠, 小夜蝠 ...); [] for a label that says nothing.
    """
    text = (text or '').strip().lstrip('「『[').rstrip('」』]')
    if text.startswith('星彩'):
        # 星彩 kibo (another colouring) carry the species' name after the word
        text = text[2:]
    if not text:
        return []
    exact = [i for i, n in names.items() if n == text]
    if not exact:
        # the JP client labels kibo by their JP names
        exact = [i for i, n in jp_names().items() if n == text and i in names]
    if exact:
        return exact
    near = [i for i, n in names.items() if len(n) == len(text) and sum(a != b for a, b in zip(n, text)) <= 1]
    share2 = [i for i, n in names.items() if i not in near and len(set(n) & set(text)) >= min(2, len(set(text)))]
    return near + share2


def identify(window: np.ndarray, text: str, names: Optional[Dict[int, str]] = None,
             scale: float = CELL_SPRITE_SCALE) -> Tuple[int, float]:
    """
    The species of a cell from its sprite, the label narrowing the candidates first.

    Args:
        window: the area of the cell's sprite
        text: the label read with 显示名字 on ('' when blurred away, 家园中 / 骑乘中 for a busy kibo)

    Returns:
        (species id, match), (0, match) if unsure
    """
    names = names if names is not None else fighters()
    clean = '' if label_busy(text) else text
    narrowed = label_candidates(clean, names)
    if narrowed:
        scores = sprite_scores(window, narrowed, scale)
        if scores and scores[0][0] >= SPRITE_SURE and (len(narrowed) == 1 or _same_name_lead(scores, names) >= 0.03):
            return _twin_pick(scores[0][1], narrowed), scores[0][0]
    scores = sprite_scores(window, names, scale)
    if scores and scores[0][0] >= SPRITE_SURE and _same_name_lead(scores, names) >= SPRITE_MARGIN:
        return _twin_pick(scores[0][1], narrowed), scores[0][0]
    return 0, scores[0][0] if scores else 0.0


def identify_own(window: np.ndarray, level: int, own: Sequence[Tuple[str, int]],
                 names: Optional[Dict[int, str]] = None, text: str = '') -> int:
    """
    A lit cell of the list: the kibo the squad of the list carries are drawn dimmed under a glow, their sprite
    matches at 0.55-0.6 only. Told among the squad's own kibo (from its slots) of the same level: by the label if it
    names one, the sprites are too close to each other (0.37 for the right one, 0.34 for the next; on 12-25 two of three
    were not told and the squad was given other kibo).

    Returns:
        int: species id, 0 if none of them
    """
    names = names if names is not None else fighters()
    wanted = {n for n, lv in own if n and (not level or not lv or lv == level)}
    candidates = [i for i, n in names.items() if n in {n for n, _ in own if n}]
    labelled = [i for i in label_candidates(text, names) if i in candidates]
    told = {names.get(i) for i in label_candidates(text, names)}
    if labelled and len(told) == 1:
        return labelled[0] if told <= wanted else 0
    scores = sprite_scores(window, candidates, CELL_SPRITE_SCALE, coarse=0)
    if not scores or names.get(scores[0][1]) not in wanted or scores[0][0] < OWN_SURE:
        return 0
    if told and names.get(scores[0][1]) not in told:
        # the label names a kibo no slot was read with
        return 0
    if _same_name_lead(scores, names) < OWN_MARGIN and len({names.get(i) for _, i in scores}) > 1:
        return 0
    return scores[0][1]


def house_line(cells: Dict[Tuple[int, int], Tuple[str, int, bool, float]]) -> str:
    """
    One house for the log, its three rows from left to right: the species and level of each place, `-` for an empty
    one (those at the end of a row are left out), `?` for a kibo that was not told, 家 for one at work in the
    homestead. Level 0: being ridden, or the level was not read. The match of the sprite is added behind every `?`
    (a good one there means two species too close to each other) and behind a species that matched poorly, a wrong one
    would be there.

    Args:
        cells: (row, col) -> name, level, at work in the homestead, match of the sprite (0 if the species does not
            come from it: not looked at, or told by the slots of the squad)

    >>> house_line({(0, 0): ('蓬尾狐', 80, False, 0.83), (0, 2): ('', 31, False, 0.54), (1, 0): ('', 0, True, 0.0)})
    '蓬尾狐80 - ?31~0.54 | 家 | -'
    """
    rows = []
    for row in range(3):
        last = max((c for r, c in cells if r == row), default=0)
        places = []
        for col in range(last + 1):
            if (row, col) not in cells:
                places.append('-')
                continue
            name, level, home, match = cells[(row, col)]
            place = f'家{name}' if home else f'{name or "?"}{level}'
            places.append(f'{place}~{match:.2f}' if match and (not name or match < SPRITE_NOTE) else place)
        rows.append(' '.join(places))
    return ' | '.join(rows)


def cell_occupied(image: np.ndarray, row: int, col: int) -> bool:
    """A kibo stands on the cell: its sprite is drawn, an empty cell shows a bare pedestal (std 4-9 against 25+)"""
    x, y = cell_xy(row, col)
    crop = image[y - 70:y - 25, x - 30:x + 30]
    return crop.size > 0 and float(crop.std()) > CELL_EMPTY_STD


def cell_window(image: np.ndarray, row: int, col: int) -> np.ndarray:
    x, y = cell_xy(row, col)
    return image[y - CELL_SPRITE_TOP:y + CELL_SPRITE_BOTTOM, x - CELL_SPRITE_HALF:x + CELL_SPRITE_HALF]


def slot_window(image: np.ndarray, slot: int) -> np.ndarray:
    x = SLOT_SPRITE_X[slot - 1]
    return image[SLOT_SPRITE_AREA[0]:SLOT_SPRITE_AREA[1], x - SLOT_SPRITE_LEFT:x + SLOT_SPRITE_RIGHT]


def slot_kibo(image: np.ndarray, slot: int, candidates: Optional[Sequence[int]] = None) -> Tuple[int, int]:
    """
    The kibo a slot carries in 快捷编队.

    Returns:
        (species id, level), (0, 0) for an empty slot
    """
    names = fighters()
    scores = sprite_scores(slot_window(image, slot), candidates or names, SLOT_SPRITE_SCALE)
    if not scores or scores[0][0] < SLOT_SURE:
        return 0, 0
    return _twin_pick(scores[0][1], ()), int(OCR_SLOT_LEVELS[slot - 1].ocr_single_line(image) or 0)


def slot_shows(image: np.ndarray, slot: int, name: str) -> bool:
    """
    If a slot shows kibo `name`. The slot being edited glows behind its kibo, its sprite matches at 0.59-0.65 only
    (0.85+ otherwise, 12-21), so the wanted species is checked alone against a lower bar.
    """
    names = fighters()
    wanted = [i for i, n in names.items() if n == name]
    window = slot_window(image, slot)
    best = max((s for scale in (0.6, SLOT_SPRITE_SCALE) for s, _ in sprite_scores(window, wanted, scale, coarse=0)),
               default=0.0)
    return best >= SLOT_EDITED_SURE


def label_busy(text: str) -> str:
    """'home' for 家园中 (JP 農園内), 'ride' for 骑乘中 (騎乗中), '' otherwise"""
    from module.base.words import has_word
    text = text or ''
    if any(w in text for w in HOME_WORDS) or has_word(text, '家园中'):  # cn-only: JP by has_word
        return 'home'
    if any(w in text for w in RIDE_WORDS) or has_word(text, '骑乘中'):
        return 'ride'
    return ''
