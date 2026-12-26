"""
Live-calibrated 1280x720 UI inspector for 奇波小屋 (`page_kibo`), bridging visual OCR/badge
detection straight into `tasks.kibo.box_rules` (`KiboRecord`, `evaluate_kibo`). The task is tasks/kibo/box.py.

Safety invariant:
    - NEVER unlocks a locked kibo. `box_lock_current()` only transitions unlocked -> locked on precious specimens
      (shiny/starlight/rare, gold or rainbow crown, gold gene, 6SSS, or policy-protected).
    - Releases nothing as long as `release_open()` is False: `box_safe_release()` takes the kibo tasks/kibo/release.py
      chose, reads each one again, keeps every one that differs or that the game marks or asks about, and goes as far
      as the page 放生确认. It compares that page with the plan and leaves by 取消. The way behind 确认 was proven by
      hand on CN (12-25, 26 kibo); if APC may tap it is the owner's decision.
"""
import re
from collections import Counter
from difflib import SequenceMatcher

import cv2
import numpy as np
from alasio.base.timer import Timer
from alasio.logger import logger

from assets.base.popup.asset import GET_REWARD, POPUP_CONFIRM
from assets.grow.kibo_grade.asset import (
    KIBO_GRADE_A,
    KIBO_GRADE_B,
    KIBO_GRADE_C,
    KIBO_GRADE_D,
    KIBO_GRADE_E,
    KIBO_GRADE_F,
    KIBO_GRADE_S,
    KIBO_GRADE_SS,
)
from assets.kibo.box.asset import (
    BOX_DIALOG_CHECK,
    KIBO_BOX_FILTERED,
    KIBO_SIGN_DOT,
    KIBO_SIGN_NEW,
    RELEASE_MODE_CHECK,
    RELEASE_PAGE_CANCEL,
    RELEASE_PAGE_CHECK,
    RELEASE_PAGE_REWARD,
)
from module.base.button import ClickButton, get_button
from module.base.frames import save_frame
from module.base.lang import game_lang
from module.base.words import has_any_word, has_word, new_kanji, variants
from module.config.config_file import ConfigFile
from module.ocr.ocr import Digit, Ocr
from tasks.base.page import page_kibo
from tasks.base.ui import UI
from tasks.kibo.box_rules import (
    SIGN_OUTFIT,
    SIGN_UNKNOWN,
    BoxReleasePolicy,
    KiboRecord,
    evaluate_kibo,
    parse_kibo_genes,
)
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.name_votes import split_tag
from tasks.kibo.shiny import is_shiny_name

# 6x5 grid (30 slots per box) calibrated on live 1280x720 page_kibo capture
KIBO_GRID_COLS = 6
KIBO_GRID_ROWS = 5
KIBO_GRID_ORIGIN = (125, 115)
KIBO_GRID_STRIDE = (104, 110)
KIBO_GRID_HALF = 32
# The corners of a slot, where the client puts its signs beside crown and pill (petConst.TagPosEnum): upper right the
# red "!", NEW and who carries it, lower right the padlock, lower left an outfit, upper left the minus of a selected
# one. They are looked for in a strip beyond the platform, against the free gap between two slots: side, first and last
# row from the centre (measured, KIBO_GRID_STRIDE is rounded), and pixels that may differ. 685 slots without a sign, a
# pill or a lock, CN and JP, have 8, 0, 10 and 0 at most, the outfit 41, a "!" 16 and more. A sign nearly as pale as the
# page is not seen
KIBO_SIGN_ORIGIN = (126, 114)
KIBO_SIGN_STRIDE = (104, 111)
KIBO_SIGN_CORNERS = {
    'upper left': (-1, -58, -26, 10), 'upper right': (1, -58, -26, 5),
    'lower left': (-1, -8, 20, 12), 'lower right': (1, -8, 20, 5)}
KIBO_SIGN_STRIP = (41, 49)
KIBO_SIGN_GAP = (50, 55)
# Where the pill of the slot above ends
KIBO_SIGN_BELOW_PILL = -40
# The red "!" and NEW say nothing against a release: where the picture of the inside begins, from the centre, first and
# last row of the sign with its glow. How well it matches, and by how much it is red, at least: 128 of them on CN and JP
# 0.73 and 54, other signs drawn there (disc, heart, face, cross) 0.44, a "!" in another colour below 0
KIBO_SIGN_KNOWN = ((KIBO_SIGN_DOT, (33, -48), (-52, -33)), (KIBO_SIGN_NEW, (24, -43), (-48, -28)))
KIBO_SIGN_SAME = 0.6
KIBO_SIGN_RED = 40

# Box navigation and bottom controls
KIBO_BOX_PREV = ClickButton((25, 346, 56, 376), name='KIBO_BOX_PREV')
KIBO_BOX_NEXT = ClickButton((710, 346, 740, 376), name='KIBO_BOX_NEXT')
OCR_KIBO_BOX_TITLE = (55, 650, 215, 688)


class BoxNumber(Digit):
    """
    The two digits before the name of a box. The player may call it what he likes, 「01 7Home」 (JP, 12-26), and in the
    放生 mode the name starts within the area: the first stroke of an H is read as a third digit, 02 as 021.
    """

    def format_result(self, result) -> int:
        found = re.match(r'\W*([\dOo][\dOolI])', result)
        return super().format_result(found.group(1)) if found else 0


OCR_KIBO_BOX_INDEX = BoxNumber((60, 652, 96, 686), name='OCR_KIBO_BOX_INDEX')
KIBO_BOX_TITLE_AREA = (60, 652, 200, 686)
# Slots of a box, game table `game`: PET_BOX_LIMIT 30. How many boxes there are is seen by turning them (PET_BOX_NUM is
# 20 in 1.0, 80 are announced for 1.1); their number has two digits
PET_BOX_MAX = 99
PET_BOX_LIMIT = KIBO_GRID_ROWS * KIBO_GRID_COLS
# Seconds an arrow gets to turn the box before it is tapped again. A slow device took 3 s (12-23, JP on a loaded
# host): a second tap after 1.5 s turned two boxes, 9 and 18 were never counted and box 16 was taken for 17
BOX_TURN_WAIT = 6
KIBO_FILTER_BUTTON = ClickButton((280, 652, 322, 686), name='KIBO_FILTER_BUTTON')
KIBO_SORT_BUTTON = ClickButton((332, 652, 475, 686), name='KIBO_SORT_BUTTON')
# The left end of 放生 only: the rest of it is 快速选择 (520-690) once the 放生 mode is open
KIBO_RELEASE_BUTTON = ClickButton((505, 658, 517, 682), name='KIBO_RELEASE_BUTTON')

# Seconds a tap of the 放生 mode gets before anything else is done, the JP client on a loaded host took 3-8
RELEASE_WAIT = 15
# (the JP client puts 選択済み：N further right, in the button of お別れする)
OCR_KIBO_RELEASE_COUNT = (860, 650, 1160, 685)
# 放生 of the bar, its lower part: 确认 of the page it opens ends at y 659
KIBO_RELEASE_CONFIRM = ClickButton((960, 664, 1160, 684), name='KIBO_RELEASE_CONFIRM')
# Game languages whose 确认 of 放生确认 is tapped. None: it is the owner who opens 自动放生. The way behind it was seen
# on CN only, so then ('cn',) first
RELEASE_LANGS = ()
RELEASE_PAGE_OK = ClickButton((960, 628, 1120, 650), name='RELEASE_PAGE_OK')
# The kibo on the left of 放生确认 stand in rows of four, each with a dark bar under it, its score in the bar. These are
# the middles of the bars. A page has PAGE_MOST at most, the last row is empty
RELEASE_PAGE_X = (154, 274, 395, 515)
RELEASE_PAGE_Y = (256, 376, 497, 617)
# The question when the day's rewards are used up, from the tables, never seen live, and the part that tells it
RELEASE_REWARD_QUESTION = '今日奇波放生额外奖励已达上限，确认要放生吗？'
RELEASE_REWARD_USED = ('额外奖励已达上限', 'お別れ追加報酬が上限に達し')
# Below 获得, where 奇波小屋 has nothing: 放生 and 整理 start at y 653, a tap may come when the page is gone already
RELEASE_REWARD_CLOSE = ClickButton((560, 622, 720, 640), name='RELEASE_REWARD_CLOSE')
PROTECTED_STATUS_PILLS = ('特殊', '家园中', '出战中', '编队中', '骑乘中')
# A pill is there, its words are none of the above
UNKNOWN_PILL = '?'

# Right-hand inspector panel ROIs (calibrated on live 1280x720 page_kibo capture)
OCR_KIBO_RATING = (825, 72, 945, 102)
OCR_KIBO_NAME_LVL = (830, 100, 1035, 134)
# Left end of the name, without and with a crown before it
KIBO_NAME_X = (843, 861)
KIBO_CROWN_ICON_AREA = (832, 104, 860, 128)
KIBO_LOCK_BUTTON = ClickButton((1034, 103, 1060, 130), name='KIBO_LOCK_BUTTON')
# Right of the total score: the badge of a special kibo (star of 闪光, palette of 星彩, rabbit of 异色; 闪光 comes first
# and the other one stands right of it). Bare ground on any other kibo
KIBO_SPECIAL_AREA = (1006, 76, 1027, 96)
KIBO_TAB_COMBAT = ClickButton((816, 434, 1020, 470), name='KIBO_TAB_COMBAT')
KIBO_TAB_BASIC = ClickButton((1020, 434, 1226, 470), name='KIBO_TAB_BASIC')
# The chips of the factors, two a row. The panel shows two rows and the upper edge of a third one; a kibo holds up to 8
KIBO_FACTOR_X = ((832, 1014), (1034, 1216))
KIBO_FACTOR_ROWS = ((560, 574), (590, 604), (616, 628))
# The panel does not scroll: a tap on a chip opens 因子详情 with all of them, the last row at the bottom and the others
# above it. It is a white card over the grid; a tap on the empty top of the page closes it
KIBO_FACTOR_OPEN = ClickButton((840, 590, 1010, 604), name='KIBO_FACTOR_OPEN')
KIBO_FACTOR_CLOSE = ClickButton((560, 24, 700, 48), name='KIBO_FACTOR_CLOSE')
KIBO_LIST_X = ((256, 474), (492, 709))
KIBO_LIST_ROWS = (300, 401, 502, 603)
KIBO_LIST_EDGE = (238, 249)

# Six-stat radar grade ROIs around the hexagonal chart
OCR_KIBO_RADAR_AREAS = {
    'hp': (885, 195, 960, 226),
    'atk': (962, 256, 1025, 286),
    'def': (950, 348, 1015, 378),
    'mdef': (855, 384, 922, 414),
    'crit': (765, 322, 838, 354),
    'spd': (788, 244, 850, 274),
}

# The letter of a grade stands at the same place whatever the number after it (upper left corner of the letter)
KIBO_GRADE_POS = {
    'hp': (893, 202),
    'atk': (972, 263),
    'def': (955, 355),
    'mdef': (861, 391),
    'crit': (773, 330),
    'spd': (798, 250),
}
KIBO_GRADES = {
    'SS': KIBO_GRADE_SS,
    'S': KIBO_GRADE_S,
    'A': KIBO_GRADE_A,
    'B': KIBO_GRADE_B,
    'C': KIBO_GRADE_C,
    'D': KIBO_GRADE_D,
    'E': KIBO_GRADE_E,
    'F': KIBO_GRADE_F,
}

_GRADE_RE = re.compile(r'^(SSS|SS|S|A|B|C|D|E|F)\b|^(SSS|SS|S|A|B|C|D|E|F)(?=\d)', re.IGNORECASE)
_LEVEL_RE = re.compile(r'(\d+)\s*/\s*(\d+)')
_RELEASE_COUNT_RE = re.compile(r'(?:已选|選択済み)\s*[:：]?\s*(\d+)')
_SCORE_RE = re.compile(r'(\d[\d,.]*)\s*$')
_NAME_LEVEL_RE = re.compile(r'^(.*\D)(\d{1,2})$')


def kibo_slot_center(row: int, col: int) -> tuple[int, int]:
    """Center (x, y) of grid cell (row, col) on 1280x720 page_kibo."""
    return (
        KIBO_GRID_ORIGIN[0] + col * KIBO_GRID_STRIDE[0],
        KIBO_GRID_ORIGIN[1] + row * KIBO_GRID_STRIDE[1],
    )


def kibo_slot_button(row: int, col: int) -> ClickButton:
    """Clickable button area for grid cell (row, col)."""
    cx, cy = kibo_slot_center(row, col)
    return ClickButton(
        (cx - KIBO_GRID_HALF, cy - KIBO_GRID_HALF, cx + KIBO_GRID_HALF, cy + KIBO_GRID_HALF),
        name=f'KIBO_SLOT_R{row}C{col}',
    )


def kibo_gold_pixels(patch: np.ndarray) -> int:
    if patch is None or patch.size == 0:
        return 0
    hsv = cv2.cvtColor(patch, cv2.COLOR_RGB2HSV)
    mask = (hsv[:, :, 0] >= 12) & (hsv[:, :, 0] <= 32) & (hsv[:, :, 1] >= 100) & (hsv[:, :, 2] >= 150)
    return int(mask.sum())


def kibo_slot_is_locked(image: np.ndarray, row: int, col: int, threshold: int = 25) -> bool:
    """
    The golden padlock at the lower right of grid cell (row, col): 33 gold px and more in each of the five rows, 18 at
    most on the other slots (109 locks and 1660 slots without one, CN and JP).
    """
    cx, cy = kibo_slot_center(row, col)
    return kibo_gold_pixels(image[cy - 4:cy + 24, cx + 26:cx + 52]) >= threshold


def kibo_slot_has_crown(image: np.ndarray, row: int, col: int, threshold: int = 80) -> bool:
    """
    Detect the golden crown above grid cell (row, col): 125-233 gold px on the 13 gold crowns of the CN and JP boxes
    looked at, 39 at most on the other slots (yellow kibo under a silver crown or none).
    """
    cx, cy = kibo_slot_center(row, col)
    return kibo_gold_pixels(image[max(0, cy - 48):cy - 32, cx - 14:cx + 14]) >= threshold


def kibo_inspector_has_crown(image: np.ndarray) -> bool:
    """
    The crown before the name of the selected kibo, gold (sum of the six grades 9-12, table pet_talent) or rainbow
    (13 and more). Bronze and silver are ordinary kibo.
    """
    x1, y1, x2, y2 = KIBO_CROWN_ICON_AREA
    hsv = cv2.cvtColor(image[y1:y2, x1:x2], cv2.COLOR_RGB2HSV)
    hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    gold = (hue >= 12) & (hue <= 32) & (sat >= 60) & (val >= 150)
    rainbow = (hue >= 90) & (hue <= 118) & (sat >= 60) & (val >= 150)
    return int(gold.sum()) >= 150 or int(rainbow.sum()) >= 30


def kibo_panel_crown(image: np.ndarray) -> bool:
    """
    A crown of any colour before the name of the selected kibo: it lights up the left end of the dark bar, 161 and more
    on bronze, silver, gold and rainbow, 76 at most without one (52 panels of 12-25). Over the slots a crown may be
    hidden behind a tall kibo.
    """
    return float(image[110:123, 834:842].max(axis=2).mean()) >= 115


def kibo_panel_special(image: np.ndarray) -> bool:
    """
    The badge of a 闪光, 星彩 or 异色 kibo beside the score of the selected one. A 闪光 kibo has the plain name of its
    species, and a lock only as long as the player leaves it on. std 31 and more on 55 special kibo of the JP box, 1.1
    at most on 111 others.
    """
    x1, y1, x2, y2 = KIBO_SPECIAL_AREA
    return float(cv2.cvtColor(image[y1:y2, x1:x2], cv2.COLOR_RGB2GRAY).std()) >= 10


def kibo_factor_chip(patch: np.ndarray) -> str:
    """'gold' or 'other', '' if there is no chip"""
    # the panel without a chip is flat: std 0.2-2.7, a chip 16 and more
    if float(patch.std(axis=(0, 1)).mean()) < 8:
        return ''
    hue, sat, _ = np.median(cv2.cvtColor(patch, cv2.COLOR_RGB2HSV).reshape(-1, 3), axis=0)
    return 'gold' if 10 <= hue <= 30 and sat >= 100 else 'other'


def kibo_factor_chips(image: np.ndarray) -> list[list[str]]:
    """
    Returns:
        list[list[str]]: 'gold' or 'other' for each factor chip of the panel, one list for each of the three rows
    """
    return [[chip for x1, x2 in KIBO_FACTOR_X if (chip := kibo_factor_chip(image[y1:y2, x1:x2]))]
            for y1, y2 in KIBO_FACTOR_ROWS]


def kibo_factor_list(image: np.ndarray) -> list[tuple[tuple[int, int, int, int], str]]:
    """
    Returns:
        list[tuple[tuple, str]]: (area of the name, 'gold' or 'other') of every factor in the open 因子详情, [] if it is
            not open. Only a list of three rows and more is looked for, less fit in the panel
    """
    def card(y1, y2):
        # the edge of the card is plain white: std 3 and min 233, over the grid 48 and more
        edge = image[y1:y2, KIBO_LIST_EDGE[0]:KIBO_LIST_EDGE[1]]
        return float(edge.std(axis=(0, 1)).mean()) < 6 and int(edge.min()) > 200

    if not card(400, 676):
        return []
    out = []
    for y in KIBO_LIST_ROWS if card(300, 400) else KIBO_LIST_ROWS[1:]:
        for x1, x2 in KIBO_LIST_X:
            chip = kibo_factor_chip(image[y - 9:y + 9, x1 + 100:x2 - 4])
            if chip:
                out.append(((x1 + 90, y - 13, x2, y + 13), chip))
    return out


def kibo_stat_grade(image: np.ndarray, stat: str, places: dict = None, scale: float = 1, least: float = 0.82) -> str:
    """
    The grade letter before a stat of the panel by its shape: 0.88 and more on the right one, the next 0.13 lower.

    Args:
        places: Upper left corner of each letter on another page, None for KIBO_GRADE_POS
        scale: Size of the letters there
        least: How well the right one matches there at least

    Returns:
        str: '' if no letter is clear, a panel that is still fading in or a grade without a template (SSS)
    """
    x, y = (places or KIBO_GRADE_POS)[stat]
    up, down, left, right = (round(n * scale) for n in (4, 20, 5, 25))
    luma = cv2.cvtColor(image[y - up:y + down, x - left:x + right], cv2.COLOR_RGB2GRAY)

    def match(letter):
        if scale != 1:
            letter = cv2.resize(letter, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        return float(cv2.matchTemplate(luma, letter, cv2.TM_CCOEFF_NORMED).max())

    scores = sorted(((max(match(t.image_luma) for t in get_button(asset).templates), grade)
                     for grade, asset in KIBO_GRADES.items()), reverse=True)
    (best, grade), (second, _) = scores[:2]
    return grade if best >= least and best - second >= 0.08 else ''


def kibo_slot_is_selected(image: np.ndarray, row: int, col: int) -> bool:
    """The light blue glow at the foot of the selected slot: blue over red by 29-37, the other slots 2 at most"""
    cx, cy = kibo_slot_center(row, col)
    sides = np.concatenate([image[cy + 20:cy + 30, cx - 46:cx - 42].reshape(-1, 3),
                            image[cy + 20:cy + 30, cx + 42:cx + 46].reshape(-1, 3)]).astype(int)
    return float(np.median(sides[:, 2] - sides[:, 0])) >= 15


def kibo_slot_score(image: np.ndarray, row: int, col: int) -> int:
    """The score under grid cell (row, col), 0 if unread. The panel shows the same number (`kibo_panel_score`)"""
    cx, cy = kibo_slot_center(row, col)
    return Digit((cx - 24, cy + 30, cx + 38, cy + 50), name='KiboSlotScore').ocr_single_line(image)


def kibo_panel_score(image: np.ndarray) -> int:
    """The score of the selected kibo, 23027 of 「SSS 23027」, 0 if unread"""
    text = ''.join(r.ocr_text for r in Ocr(OCR_KIBO_RATING, name='KiboPanelScore').detect_and_ocr(image))
    m = _SCORE_RE.search(text)
    return int(re.sub(r'\D', '', m.group(1))) if m else 0


def kibo_slot_is_occupied(image: np.ndarray, row: int, col: int, std_threshold: float = 38.0) -> bool:
    """
    Heuristic check for whether grid cell (row, col) contains a kibo portrait vs empty parchment slot.
    Live-calibrated on 60 slots across page_kibo Box 01-02: empty slots std 10.8-26.1; occupied slots std 50.4-69.2.
    """
    cx, cy = kibo_slot_center(row, col)
    y1, y2 = max(0, cy - 26), min(image.shape[0], cy + 26)
    x1, x2 = max(0, cx - 26), min(image.shape[1], cx + 26)
    patch = image[y1:y2, x1:x2]
    if patch is None or patch.size == 0:
        return False
    return float(patch.std()) >= std_threshold


def box_occupied_slots(image: np.ndarray) -> list[tuple[int, int]]:
    """(row, col) of the slots of the box on screen that hold a kibo, row by row."""
    return [
        (r, c)
        for r in range(KIBO_GRID_ROWS)
        for c in range(KIBO_GRID_COLS)
        if kibo_slot_is_occupied(image, r, c)
    ]


def kibo_slot_has_pill(image: np.ndarray, row: int, col: int) -> bool:
    """
    The light blue status pill under a slot of the 放生 mode: blue over red by 23-30 on the pills, 3 at most without
    """
    cx, cy = kibo_slot_center(row, col)
    patch = image[cy + 48:cy + 60, cx - 36:cx + 36].astype(int)
    return patch.size > 0 and float((patch[:, :, 2] - patch[:, :, 0]).mean()) >= 13


def _sign_rows(image: np.ndarray, x: int, y: int) -> tuple[int, int]:
    """
    Returns:
        tuple[int, int]: First and last row, from the centre (x, y) of a slot, of the red "!" or NEW at its upper right,
            (0, 0) without
    """
    for asset, (left, up), rows in KIBO_SIGN_KNOWN:
        sign = get_button(asset).templates[0].image
        height, width = sign.shape[:2]
        # 1 px to each side, it is always at the same place
        around = image[y + up - 1:y + up + height + 1, x + left - 1:x + left + width + 1]
        inside = around[1:-1, 1:-1].astype(np.int16)
        if cv2.matchTemplate(around, sign, cv2.TM_CCOEFF_NORMED).max() >= KIBO_SIGN_SAME \
                and (inside[..., 0] - inside[..., 1:].max(axis=2)).mean() >= KIBO_SIGN_RED:
            return rows
    return 0, 0


def kibo_slot_sign(image: np.ndarray, row: int, col: int, pill_above: bool = False) -> str:
    """
    A sign at a corner of grid cell (row, col) that says more of the kibo than the red "!" and NEW. None for a locked
    one: it stays anyway. Who carries it is a sign as well, and so is a very wide kibo: those have a pill.

    Args:
        pill_above: If the slot above has a pill, it reaches down to the upper corners

    Returns:
        str: SIGN_OUTFIT, SIGN_UNKNOWN or ''
    """
    x = KIBO_SIGN_ORIGIN[0] + col * KIBO_SIGN_STRIDE[0]
    y = KIBO_SIGN_ORIGIN[1] + row * KIBO_SIGN_STRIDE[1]
    found = ''
    if kibo_slot_is_locked(image, row, col):
        return found
    for corner, (side, y1, y2, most) in KIBO_SIGN_CORNERS.items():
        if corner.startswith('upper') and pill_above:
            y1 = KIBO_SIGN_BELOW_PILL
        rows = image[y + y1:y + y2].astype(np.int16)
        strip = [x + side * i for i in range(*KIBO_SIGN_STRIP)]
        gap = np.median(rows[:, [x + side * i for i in range(*KIBO_SIGN_GAP)]], axis=1, keepdims=True)
        there = np.abs(rows[:, strip] - gap).max(axis=2) > 30
        if corner == 'upper right' and there.sum() > most:
            first, last = _sign_rows(image, x, y)
            there[max(first - y1, 0):max(last - y1, 0)] = False
        if there.sum() > most:
            if corner != 'lower left':
                return SIGN_UNKNOWN
            found = SIGN_OUTFIT
    return found


def kibo_slot_release_status(image: np.ndarray, row: int, col: int, ocr_fn=None) -> str:
    """
    Read the live status pill directly beneath grid cell (row, col) in `放生` mode.

    Returns:
        str: One of PROTECTED_STATUS_PILLS whatever the language of the screen, UNKNOWN_PILL for a pill that says
            something else or is not read, '' for a slot without a pill
    """
    cx, cy = kibo_slot_center(row, col)
    area = (
        max(0, cx - 44),
        max(0, cy + 42),
        min(image.shape[1], cx + 44),
        min(image.shape[0], cy + 68),
    )
    if ocr_fn is not None:
        lines = list(ocr_fn(area, f'KiboSlotPill_R{row}C{col}'))
    else:
        lines = [r.ocr_text for r in Ocr(area, name=f'KiboSlotPill_R{row}C{col}').detect_and_ocr(image)]
    joined = ''.join(str(t or '').strip() for t in lines)
    for pill in PROTECTED_STATUS_PILLS:
        if has_word(joined, pill):
            return pill
    # Five words only, one misread character of three leaves no doubt which one it is
    ratio, pill = max((SequenceMatcher(None, new_kanji(joined), word).ratio(), pill)
                      for pill in PROTECTED_STATUS_PILLS for word in variants(pill))
    if ratio > 0.6:
        return pill
    if kibo_slot_has_pill(image, row, col) or re.search(r'[\u3040-\u30ff\u4e00-\u9fff]', joined):
        return UNKNOWN_PILL
    return ''


def kibo_parse_release_count(text: str) -> int | None:
    """Parse `'已选:3'` / `'已选：0'` from `OCR_KIBO_RELEASE_COUNT`."""
    m = _RELEASE_COUNT_RE.search(str(text or '').replace(' ', ''))
    return int(m.group(1)) if m else None


def release_open_alone(config) -> bool:
    """
    If 自动放生 is open for this config alone: config/<config name>.release_open.json, made by hand, holds
    {"config": "<config name>"}. CN only, as the way behind 确认. APC reads that file and never writes one, and it is
    in no export and no feedback pack. A copy under the name of another config opens nothing.
    """
    file = ConfigFile(config, 'release_open')
    return game_lang() == 'cn' and file.exists() and file.load().get('config') == file.config_name


def release_open(config) -> bool:
    """If 自动放生 lets kibo go, else a run stops at the page 放生确认"""
    return game_lang() in RELEASE_LANGS or release_open_alone(config)


def kibo_read_release_count(image: np.ndarray, ocr_fn=None) -> int | None:
    """Read the selected count in `放生` selection mode from `OCR_KIBO_RELEASE_COUNT`."""
    if ocr_fn is not None:
        lines = list(ocr_fn(OCR_KIBO_RELEASE_COUNT, 'KiboReleaseCount'))
    else:
        lines = [r.ocr_text for r in Ocr(OCR_KIBO_RELEASE_COUNT, name='KiboReleaseCount').detect_and_ocr(image)]
    return kibo_parse_release_count(''.join(str(t or '') for t in lines))


def kibo_inspector_is_locked(image: np.ndarray, threshold: int = 20) -> bool:
    """
    Detect whether the inspector padlock toggle `(1034, 103, 1060, 130)` shows the locked gold state.
    Unlocked padlock is neutral grey (0 gold px, max R-B <= 16).
    """
    x1, y1, x2, y2 = KIBO_LOCK_BUTTON.area
    patch = image[y1:y2, x1:x2]
    return kibo_gold_pixels(patch) >= threshold


def kibo_parse_stat_grade(text: str) -> str:
    """Extract canonical aptitude grade ('SSS'..'F') from radar OCR like 'C7,936', 'A38.5%', 'SSS12000'."""
    cleaned = str(text or '').strip().replace(' ', '')
    m = _GRADE_RE.match(cleaned)
    if not m:
        return ''
    return (m.group(1) or m.group(2) or '').upper()


def kibo_parse_name_level(texts: list[str]) -> tuple[str, int]:
    """Parse (species_name, level) from OCR lines in `OCR_KIBO_NAME_LVL` (e.g. ['菜鸡', '50/60'])."""
    name = ''
    level = 1
    for raw in texts:
        s = str(raw or '').strip()
        if not s:
            continue
        m = _LEVEL_RE.search(s)
        if m:
            level = int(m.group(1))
            prefix = s[:m.start()].strip()
            if prefix and not name:
                name = prefix
            continue
        if not name:
            name = s
            # the JP client: 「異彩のモルフォーレ70」 with a small /80 that is not read
            m = _NAME_LEVEL_RE.match(s)
            if m:
                name, level = m.group(1).strip(), int(m.group(2))
    return name, level


def kibo_species_named(name: str) -> KiboSpecies | None:
    """
    The species of a kibo name: the name itself, a special one that holds it (异色幻蝶), or a name of three characters
    and more with one of them misread (莲尾狐 for 蓬尾狐). Names given by the player are none.
    """
    if not name:
        return None
    if is_shiny_name(name):
        # Two species have the name 苗鸡, and two 菜鸡: found without the word before it, as for a plain one
        return KiboSpecies.find_ocr(name) or KiboSpecies.find_ocr(split_tag(name)[1])
    species = KiboSpecies.find_or_none(name)
    if species is not None or len(name) < 3:
        return species
    near = {s for s in KiboSpecies.instances.values() for text in (s.cn, s.jp)
            if len(text) == len(name) and sum(a != b for a, b in zip(text, name)) == 1}
    return near.pop() if len(near) == 1 else None


def kibo_name_again(image: np.ndarray, name: str) -> str:
    """
    Read a name that is no species once more, with nothing but its characters in the picture: 加杜 is read as 加社 with
    the crown and the pencil beside it.

    Returns:
        str: The name of a species that differs from `name` in a part of its characters only, '' if there is none: a
            name the player gave
    """
    for x in KIBO_NAME_X:
        again = Ocr((x, 102, x + 15 * len(name) + 5, 128), name='KiboName').ocr_single_line(image)
        if len(again) == len(name) and any(a == b for a, b in zip(again, name)) \
                and KiboSpecies.find_or_none(again) is not None:
            return again
    return ''


def kibo_factor_names(image: np.ndarray, areas, ocr_fn=None) -> list[str]:
    """The names of the factors the game knows, one line of text for each area"""
    if ocr_fn is not None:
        lines = [text for area in areas for text in ocr_fn(area, 'KiboFactor')]
    else:
        lines = [Ocr(area, name='KiboFactor').ocr_single_line(image) for area in areas]
    return [g.name for g in parse_kibo_genes(lines) if g.matched]


def kibo_read_inspector(
    image: np.ndarray,
    *,
    slot_index: int = 0,
    row: int | None = None,
    col: int | None = None,
    ocr_fn=None,
) -> KiboRecord:
    """
    Read the currently selected kibo's metadata, six-stat radar grades, DNA genes, and lock status
    from a 1280x720 `page_kibo` screenshot into a `KiboRecord`.
    """
    def _ocr_lines(area, name):
        if ocr_fn is not None:
            return list(ocr_fn(area, name))
        return [r.ocr_text for r in Ocr(area, name=name).detect_and_ocr(image)]

    unread = []
    name_lines = _ocr_lines(OCR_KIBO_NAME_LVL, 'KiboNameLvl')
    species_name, level = kibo_parse_name_level(name_lines)
    is_shiny = is_shiny_name(species_name)
    # A name that is no species: a misread, or one the player gave to a kibo of value
    species = kibo_species_named(species_name)
    if species is None and species_name and not is_shiny and ocr_fn is None:
        species_name = kibo_name_again(image, species_name) or species_name
        species = kibo_species_named(species_name)
    if species is None:
        unread.append('name')
    if not any(re.search(r'\d', str(t or '')) for t in name_lines):
        unread.append('level')

    stats = {}
    for stat_key, area in OCR_KIBO_RADAR_AREAS.items():
        grade = kibo_stat_grade(image, stat_key)
        if not grade:
            # SSS has no template yet
            lines = _ocr_lines(area, f'KiboStat_{stat_key}')
            grade = kibo_parse_stat_grade(lines[0]) if lines else ''
        if grade:
            stats[stat_key] = grade
    if len(stats) < len(OCR_KIBO_RADAR_AREAS):
        unread.append('grades')

    chips = kibo_factor_chips(image)
    # A tier is read off the right end of the chip, 先天 lies over the left one
    areas = [(x1 + 66, y1 - 5, x2 + 3, y2 + 5) for row_chips, (y1, y2) in zip(chips[:2], KIBO_FACTOR_ROWS)
             for _, (x1, x2) in zip(row_chips, KIBO_FACTOR_X)]
    gene_names = kibo_factor_names(image, areas, ocr_fn=ocr_fn)
    # Every chip has its name, and there is no third row that the panel cuts off
    if not areas or chips[2] or len(gene_names) != len(areas):
        unread.append('factors')

    pill = ''
    is_locked = kibo_inspector_is_locked(image)
    has_crown = kibo_inspector_has_crown(image)
    if row is not None and col is not None:
        if kibo_slot_is_locked(image, row, col):
            is_locked = True
        if kibo_slot_has_crown(image, row, col):
            has_crown = True
        # Only the 放生 mode shows them
        pill = kibo_slot_release_status(image, row, col, ocr_fn=ocr_fn) if kibo_slot_has_pill(image, row, col) else ''

    return KiboRecord(
        species_id=species.id if species is not None else 0,
        species_name=species_name,
        is_shiny=(is_shiny or kibo_panel_special(image)) and not has_any_word(species_name, '星彩', '珍迹'),
        is_starlight=has_word(species_name, '星彩'),
        is_rare=has_word(species_name, '珍迹') or pill == '特殊',
        has_crown=has_crown,
        any_crown=has_crown or kibo_panel_crown(image),
        is_locked=is_locked,
        is_in_team=pill in ('出战中', '编队中', '骑乘中'),
        is_working=pill in ('家园中', UNKNOWN_PILL),
        stats=stats,
        genes=gene_names,
        level=level,
        slot_index=slot_index,
        has_gold_factor=sum(row_chips.count('gold') for row_chips in chips),
        unread=tuple(unread),
    )


def same_kibo(a: KiboRecord, b: KiboRecord) -> bool:
    """If two reads of a slot say the same"""
    return (a.species_name, a.level, a.stats, a.genes) == (b.species_name, b.level, b.stats, b.genes)


def kibo_score_bars(image: np.ndarray, columns, rows: tuple[int, int], end: int) -> list[tuple[int, int]]:
    """
    Where kibo stand on a page that shows them in columns, by the middle of the dark bar with the score under each

    Args:
        columns: x of the middle of a bar
        rows: From y to y
        end: The right end of a bar from its middle, behind the number. Dark and grey there, the kibo and its slab
            are not
    """
    out = []
    y1, y2 = rows
    for x in columns:
        strip = image[y1:y2, x + end:x + end + 3].astype(int)
        dark = ((strip.max(axis=2) < 105) & (strip.max(axis=2) - strip.min(axis=2) < 25)).all(axis=1)
        edges = np.flatnonzero(np.diff(np.concatenate([[0], dark.astype(int), [0]])))
        out += [(x, y1 + (top + end_) // 2) for top, end_ in zip(edges[::2], edges[1::2]) if 8 <= end_ - top <= 24]
    return sorted((int(x), int(y)) for x, y in out)


def release_page_kibo(image: np.ndarray) -> list[tuple[int, int]]:
    """
    Where the kibo on the page 放生确认 are, by the bar with the score under each: every place that is not bare paper,
    whatever lies on it. 78 to 86 % of a bar is darker than the paper, none of an empty place (15 pages, one of JP).

    A dark strip anywhere in the column was taken for a bar before. The back of a 迅狼 is one: on 12-26 ten kibo were
    eleven, and the page was cancelled.
    """
    return sorted(
        (x, y) for x in RELEASE_PAGE_X for y in RELEASE_PAGE_Y
        if (image[y - 5:y + 6, x - 12:x + 35].max(axis=2) < 200).mean() > 0.05)


def release_page_scores(image: np.ndarray) -> list[int]:
    """
    The scores of the kibo on the page 放生确认, it shows neither names nor levels. One for each kibo, 0 if it is not
    read. Each is read alone: the text detector misses numbers under a wide kibo (12-25, one of three found)
    """
    return sorted(
        Digit((x - 10, y - 10, x + 30, y + 10), name='ReleasePageScore').ocr_single_line(image)
        for x, y in release_page_kibo(image))


def release_page_rewards(image: np.ndarray) -> int:
    """How many of the day's rewards the kibo on the page 放生确认 give, 0 if none is on it"""
    icon = get_button(RELEASE_PAGE_REWARD).templates[0].image_luma
    luma = cv2.cvtColor(image[300:420, 650:1240], cv2.COLOR_RGB2GRAY)
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(luma, icon, cv2.TM_CCOEFF_NORMED))
    if score < 0.85:
        return 0
    x, y = 650 + x, 300 + y
    return Digit((x - 8, y + 80, x + 74, y + 101), name='ReleasePageRewards').ocr_single_line(image)


def release_only_rewards(text: str) -> bool:
    """If a question says that the day's rewards of 放生 are used up and not a word more"""
    def plain(words):
        return re.sub(r'[\W_]', '', new_kanji(words))

    return plain(text) in {plain(words) for words in variants(RELEASE_REWARD_QUESTION)}


class KiboBoxInspector(UI):
    """
    Read-only inspection and protective auto-locking mixin for 奇波小屋 (`page_kibo`).
    """
    # How the last box_safe_release() ended, and if 确认 of 放生确认 was tapped in it
    release_state = ''
    release_tapped = False
    # If the last box_slots_still() saw all of them stand still, and the boxes of the last box_fill_scan() where not
    slots_steady = True
    box_unsteady = frozenset()
    # If the last box_turn() ended without a number of a box to be read. An arrow that does not turn is the last box,
    # this is not
    box_lost = False
    # If box_fill_scan() ended so: more boxes may come, and nobody knows how many
    box_cut = False
    # Boxes of the game once a count went round from the last one to the first, 0 before: box_goto() takes the short way
    boxes = 0
    # The question of the game about a kibo box_release_select() tapped, '' if there was none
    release_question = ''

    def box_inspect_slot(self, row: int, col: int, slot_index: int = 0) -> KiboRecord:
        """
        Select grid cell (row, col) and read its panel, once the panel shows the kibo of the cell: the cell is the
        selected one and both show the same score. A read that misses a part is repeated, what stays missing is in
        `unread`; a panel that never shows the kibo is unread as a whole ('panel').
        """
        score = kibo_slot_score(self.device.image, row, col)
        button = kibo_slot_button(row, col)
        self.interval_clear(button)
        record = None
        reads = 0
        shows = False
        # The panel fades in: its letters are looked at before the slow reading, for a while
        fade = Timer(1.2, count=3)
        for _ in self.loop(timeout=(5, 8)):
            image = self.device.image
            if not kibo_slot_is_selected(image, row, col):
                self.click_interval(button, interval=1.5)
                shows = False
                continue
            if not shows:
                if not score or kibo_panel_score(image) != score:
                    continue
                shows = True
                fade.reset()
            if not all(kibo_stat_grade(image, stat) for stat in KIBO_GRADE_POS) and not fade.reached():
                continue
            record = kibo_read_inspector(image, slot_index=slot_index, row=row, col=col)
            reads += 1
            if 'factors' in record.unread and kibo_factor_chips(image)[2]:
                self.box_factor_list(record)
            if not record.unread or reads >= 3:
                break
        # Thirty slots are thirty clicks of their own
        self.device.click_record_remove(button)
        if record is None:
            logger.warning(f'KiboBox: the panel of slot ({row},{col}) did not show, score {score}')
            return KiboRecord(species_id=0, slot_index=slot_index, unread=('panel',))
        if record.unread:
            logger.info(f'KiboBox: slot ({row},{col}) {record.species_name}: {record.unread} not read, it stays')
        return record

    def box_factor_list(self, record: KiboRecord):
        """
        Read the factors of the kibo on the panel from 因子详情, for one with more of them than the panel shows, or
        with one that was not read there. `record` gets them, its 'factors' stay unread if one is still missing.

        Pages:
            in: page_kibo, a slot selected
            out: page_kibo
        """
        chips = [chip for row_chips in kibo_factor_chips(self.device.image) for chip in row_chips]
        if len(chips) <= 4:
            # a list of two rows is not looked for
            return
        self.interval_clear(KIBO_FACTOR_OPEN)
        found = []
        for _ in self.loop(timeout=(4, 6)):
            now = kibo_factor_list(self.device.image)
            # twice the same number, the list opens with a movement
            if now and len(now) == len(found) and len(now) >= len(chips):
                break
            found = now
            if not now:
                self.click_interval(KIBO_FACTOR_OPEN, interval=2)
        if len(found) >= len(chips):
            names = kibo_factor_names(self.device.image, [area for area, _ in found])
            if len(names) == len(found):
                record.genes = names
                record.has_gold_factor = sum(chip == 'gold' for _, chip in found)
                record.unread = tuple(u for u in record.unread if u != 'factors')
        else:
            logger.warning(f'KiboBox: the list of {len(chips)} factors did not open')
        self.interval_clear(KIBO_FACTOR_CLOSE)
        for _ in self.loop(timeout=(4, 6)):
            if not kibo_factor_list(self.device.image):
                break
            self.click_interval(KIBO_FACTOR_CLOSE, interval=1.5)
        self.device.click_record_remove(KIBO_FACTOR_OPEN)
        self.device.click_record_remove(KIBO_FACTOR_CLOSE)

    def box_lock_current(self) -> bool:
        """
        Protectively lock the currently inspected kibo if it is unlocked.
        NEVER unlocks an already-locked kibo.

        Returns:
            bool: True if now locked
        """
        if kibo_inspector_is_locked(self.device.image):
            return True
        lock_wait = Timer(2.0, count=3).start()
        for _ in self.loop(timeout=5):
            if kibo_inspector_is_locked(self.device.image):
                logger.info('KiboBox: locked precious kibo')
                # The first look at a full box may lock dozens
                self.device.click_record_remove(KIBO_LOCK_BUTTON)
                return True
            if self.click_interval(KIBO_LOCK_BUTTON, interval=1.2):
                continue
            if lock_wait.reached():
                break
        return kibo_inspector_is_locked(self.device.image)

    def box_verify_release(self, candidates, policy: BoxReleasePolicy) -> list[tuple[int, int, KiboRecord, int]]:
        """
        Read every candidate again: only one with the same score, the same whole panel and the same verdict stays.

        Pages:
            in: page_kibo
        """
        verified = []
        for row, col, rec, score in candidates:
            decision = evaluate_kibo(rec, policy=policy)
            if not decision.keep:
                shown = kibo_slot_score(self.device.image, row, col)
                again = self.box_inspect_slot(row, col, slot_index=rec.slot_index)
                if not same_kibo(rec, again) or shown != score:
                    logger.warning(f'KiboBox: slot ({row},{col}) reads {again.species_name} {shown} {again.genes}, '
                                   f'{rec.species_name} {score} {rec.genes} before, it stays')
                    continue
                decision = evaluate_kibo(again, policy=policy)
            if decision.keep or decision.lock:
                logger.warning(f'KiboBox safe-release rejected protected kibo {rec.species_name}: {decision.reasons}')
                continue
            verified.append((row, col, rec, score))
        return verified

    def box_release_open(self) -> bool:
        """
        Returns:
            bool: If the 放生 mode is open and shows how many kibo are selected

        Pages:
            in: page_kibo
            out: page_kibo, 放生 mode
        """
        self.interval_clear(KIBO_RELEASE_BUTTON, interval=RELEASE_WAIT)
        for _ in self.loop(timeout=(2 * RELEASE_WAIT, 10)):
            if self.appear(RELEASE_MODE_CHECK):
                if kibo_read_release_count(self.device.image) is not None:
                    return True
                continue
            if self.ui_page_appear(page_kibo):
                self.click_interval(KIBO_RELEASE_BUTTON, interval=RELEASE_WAIT)
        logger.warning('KiboBox: 放生 selection bar did not open, aborting release')
        return False

    def box_release_close(self):
        """
        One tap for what is on screen, then it has its time to go: 喂食 comes up where the X of the 放生 mode was
        (12-23: a second tap opened it). What stays is left through the main screen.

        Pages:
            in: page_kibo, any state of the 放生 mode
            out: page_kibo
        """
        tapped = set()
        wait = Timer(RELEASE_WAIT, count=5)
        # Out of the mode for a moment: between two pages neither shows
        done = Timer(1, count=3)
        for _ in self.loop(timeout=(5 * RELEASE_WAIT, 25)):
            if self.appear(POPUP_CONFIRM):
                button, state = None, 'question'
            elif self.appear(RELEASE_PAGE_CHECK):
                button, state = RELEASE_PAGE_CANCEL, 'page'
            elif self.appear(BOX_DIALOG_CHECK):
                button, state = BOX_DIALOG_CHECK, 'card'
            elif self.appear(RELEASE_MODE_CHECK):
                button, state = RELEASE_MODE_CHECK, 'mode'
            elif self.ui_page_appear(page_kibo):
                if done.reached():
                    return
                continue
            else:
                if tapped and wait.reached():
                    break
                done.reset()
                continue
            done.reset()
            if state in tapped:
                if wait.reached():
                    break
                continue
            if button is None:
                self.handle_popup_cancel()
            else:
                self.device.click(button)
            tapped.add(state)
            wait.reset()
        logger.warning('KiboBox: the 放生 mode does not close, leave it through the main screen')
        self.ui_goto_main()
        self.ui_ensure(page_kibo)

    def box_release_select(self, row: int, col: int, count: int) -> bool:
        """
        Select a kibo in the 放生 mode.

        Args:
            count: Kibo selected before

        Returns:
            bool: If the counter went up by one. The game asks about a special, starlight or locked kibo: cancelled
        """
        button = kibo_slot_button(row, col)
        self.release_question = ''
        asked = tapped = False
        for _ in self.loop(timeout=(RELEASE_WAIT, 10)):
            if self.appear(POPUP_CONFIRM):
                self.release_question = self.release_question or self.dialog_text() or '?'
                asked = True
                self.handle_popup_cancel()
                continue
            if asked:
                logger.warning(f'KiboBox: the game asks about the kibo of slot ({row},{col}), it stays: '
                               f'{self.release_question}')
                return False
            now = kibo_read_release_count(self.device.image)
            if tapped and now == count + 1:
                return True
            # One tap, whatever comes of it. A second one does not take a kibo out again, only the minus on its slot
            # does (JP, live 12-25): what is selected by mistake goes by leaving the mode, see box_release_close()
            if not tapped and now == count:
                self.device.click(button)
                tapped = True
        logger.warning(f'KiboBox: slot ({row},{col}) was not selected')
        return False

    def box_release_shows(self, row: int, col: int, record: KiboRecord, score: int) -> bool:
        """
        Args:
            row, col: Slot selected last
            record: The kibo it has to be
            score: Its score

        Returns:
            bool: If the panel shows this kibo: name, level, grades, score and factors (those that fit in it, if it has
                more), and two screenshots show no lock, no badge of a special one, no crown and no gold factor. The
                page 放生确认 shows no name and no level, here is the place to compare them

        Pages:
            in: page_kibo, 放生 mode
        """
        shown = again = None
        looks = 0
        for _ in self.loop(timeout=(8, 8)):
            image = self.device.image
            shown = kibo_panel_score(image)
            if not kibo_slot_is_selected(image, row, col) or shown != score:
                continue
            again = kibo_read_inspector(image, row=row, col=col)
            if again.is_locked or again.is_shiny or again.is_starlight or again.is_rare:
                break
            if (again.species_name, again.level, again.stats) == (record.species_name, record.level, record.stats) \
                    and (again.genes == record.genes
                         or 'factors' in again.unread and set(again.genes) <= set(record.genes)) \
                    and not again.any_crown and not again.has_gold_factor:
                # The panel fades in, the badge may be the last of it
                looks += 1
                if looks >= 2:
                    return True
        logger.warning(f'KiboBox: slot ({row},{col}) shows {shown} {again}, planned {score} {record}')
        return False

    def box_release_confirm(self, scores: list[int], respect: bool = True) -> str:
        """
        放生 of the bar, tapped once, and the page 放生确认 it opens (the kibo, what they give). The page is compared
        with the plan, its 确认 lets the kibo go without another question: one tap, only on a page that shows exactly
        them, and only where release_open() says so. box_release_close() leaves by 取消 what is still open.

        Args:
            scores: The scores of the kibo selected
            respect: Stop at a page that gives less than one reward a kibo

        Returns:
            str: 'released' if 确认 was tapped and nothing is open any more, 'unclear' if it was tapped and the way back
                was not seen, 'rewards' if the day's rewards are used up, 'asked' if the game asks something else
                instead, 'differs' if the page shows others or another number, '' otherwise. `release_tapped` tells if
                kibo may be gone.

        Pages:
            in: page_kibo, 放生 mode
            out: page_kibo if released, or 放生确认, or a question of the game
        """
        shown = None
        same = 0
        # The kibo of the page are drawn one after another
        read = Timer(5, count=4)
        self.device.click(KIBO_RELEASE_CONFIRM)
        for _ in self.loop(timeout=(2 * RELEASE_WAIT, 12)):
            if self.appear(POPUP_CONFIRM):
                text = self.dialog_text()
                logger.warning(f'放生：游戏另有提示，取消：{text}')
                # Never confirmed here: it may let the kibo go without the page
                if respect and has_any_word(text, *RELEASE_REWARD_USED) or release_only_rewards(text):
                    return 'rewards'
                self.release_question = text or '?'
                return 'asked'
            if not self.appear(RELEASE_PAGE_CHECK):
                continue
            if shown is None:
                read.reset()
            shown = release_page_scores(self.device.image)
            same = same + 1 if shown == sorted(scores) else 0
            if same >= 2 or read.reached():
                break
        if shown is None:
            logger.warning('放生：确认页没有出现，取消')
            return ''
        if same < 2:
            logger.warning(f'放生：确认页与名单不符，取消。多出 {list((Counter(shown) - Counter(scores)).elements())}，'
                           f'缺少 {list((Counter(scores) - Counter(shown)).elements())}')
            return 'differs'
        rewards = release_page_rewards(self.device.image)
        logger.info(f'放生：确认页上的 {len(shown)} 只与名单一致 {shown}，返还奖励 {rewards}')
        if respect and rewards < len(scores):
            logger.warning(f'放生：{len(scores)} 只奇波只给 {rewards} 份返还奖励，今天的奖励快拿满了，取消')
            return 'rewards'
        if not release_open(self.config):
            logger.warning('放生功能还没有开放，取消，一只也没有放生')
            return ''
        return self._box_release_ok(respect)

    def _box_release_ok(self, respect: bool) -> str:
        """
        确认 of the page 放生确认, tapped once, then 获得 with what came back.

        Returns:
            str: 'released' if 奇波小屋 is there again without a question of the game, else as box_release_confirm()

        Pages:
            in: 放生确认
            out: page_kibo, or a question of the game
        """
        self.release_tapped = True
        self.device.click(RELEASE_PAGE_OK)
        # 奇波小屋 shows for a moment between the page and 获得
        done = Timer(3, count=5)
        close = Timer(RELEASE_WAIT)
        asked = closed = False
        for _ in self.loop(timeout=(3 * RELEASE_WAIT, 15)):
            if self.appear(POPUP_CONFIRM):
                if not asked:
                    text = self.dialog_text()
                    if respect or not release_only_rewards(text):
                        logger.warning(f'放生：游戏另有提示，取消：{text}')
                        return 'rewards' if has_any_word(text, *RELEASE_REWARD_USED) else 'unclear'
                    asked = self.handle_popup_confirm()
            elif self.appear(GET_REWARD):
                if not closed or close.reached():
                    self.device.click(RELEASE_REWARD_CLOSE)
                    closed = True
                    close.reset()
            elif self.ui_page_appear(page_kibo) and not self.appear(RELEASE_PAGE_CHECK):
                if done.reached():
                    return 'released'
                continue
            done.reset()
        logger.warning('放生：点了确认之后没有回到奇波小屋')
        return 'unclear'

    def box_safe_release(
        self,
        candidates: dict[int, list[tuple[int, int, KiboRecord, int]]],
        *,
        policy: BoxReleasePolicy | None = None,
        dry_run: bool = True,
        respect: bool = True,
        again: bool = True,
    ) -> dict[int, set[tuple[int, int]]]:
        """
        Release kibo of one or more boxes with one page 放生确认, as far as box_release_confirm() goes:
        1. Every candidate is read again, any difference or protection keeps it.
        2. In the 放生 mode any status pill, lock or crown under or on its slot keeps it. A question of the game about
           it ends all: they were all taken for ordinary ones, and the game knows better. The selection holds while the
           boxes are turned, the counter is compared after every turn.
        3. The kibo selected has to be the planned one on the panel, the game's own counter has to match, and so do
           the scores of the page 放生确认. Any difference cancels all of it, and leaving the mode drops the selection.
           With `dry_run` (default) the page is not opened.
        4. Every box has to lack exactly its own afterwards.

        Args:
            candidates: Box -> (row, col, record, score) of each kibo, ten in all at most
            respect: Not without a reward for each, see box_release_confirm()
            again: False if every candidate was read in this very run already: step 1 only looks at what was read then.
                Each one is still compared on the panel right after it is selected, see box_release_shows()

        Returns:
            dict[int, set[tuple[int, int]]]: Box -> slots that are empty now, without a box that was not reached after
                the tap. `release_state` tells how it ended:
                'released', 'rewards', 'wrong' if a box lacks others than the planned ones or the way back was not
                seen, 'asked' if the game asks about one of them, 'differs' if others than the planned ones were
                selected or shown, '' if nothing was released

        Pages:
            in: page_kibo
            out: page_kibo
        """
        self.release_state, self.release_tapped = '', False
        policy = policy or BoxReleasePolicy()
        verified = {}
        for house in self.box_tour(candidates) if again else candidates:
            rows = candidates[house]
            if again:
                rows = self.box_goto(house) and self.box_verify_release(rows, policy)
            else:
                rows = [row for row in rows if not evaluate_kibo(row[2], policy=policy).keep]
            if rows:
                verified[house] = rows
        if not verified:
            return {}
        before, picked, scores = {}, {}, []
        state = ''
        try:
            if not self.box_release_open():
                return {}
            for house in self.box_tour(verified):
                rows = verified[house]
                if not self.box_goto(house) or not self.appear(RELEASE_MODE_CHECK):
                    logger.warning(f'KiboBox: box {house} not reached in the 放生 mode, cancelling')
                    return {}
                count = kibo_read_release_count(self.device.image)
                if count != len(scores):
                    logger.warning(f'KiboBox: release count {count} on box {house}, selected {len(scores)}, cancelling')
                    self.release_state = 'differs'
                    return {}
                before[house], picked[house] = set(self.box_slots_still()), set()
                pills = self.box_pills_read()
                for row, col, rec, score in rows:
                    image = self.device.image
                    pill = pills.get((row, col), '')
                    if pill or kibo_slot_is_locked(image, row, col) or kibo_slot_has_crown(image, row, col):
                        logger.warning(
                            f'KiboBox: slot ({row},{col}) {rec.species_name} stays: pill {pill!r}, or a badge')
                        continue
                    if self.box_release_select(row, col, len(scores)):
                        scores.append(score)
                        picked[house].add((row, col))
                        if not self.box_release_shows(row, col, rec, score):
                            self._box_release_keep('selected')
                            self.release_state = 'differs'
                            return {}
                    elif self.release_question:
                        self.release_state = 'asked'
                        return {}
            count = kibo_read_release_count(self.device.image)
            if not scores or count != len(scores):
                logger.warning(f'KiboBox: release count {count}, selected {len(scores)}, cancelling')
                self._box_release_keep('count')
                self.release_state = '' if count == len(scores) else 'differs'
                return {}
            if dry_run:
                logger.info(f'KiboBox: dry run, {len(scores)} kibo could go')
                return {}
            state = self.box_release_confirm(scores, respect=respect)
            if state != 'released':
                self._box_release_keep(state)
        finally:
            self.box_release_close()
        self.release_state = state
        return self._box_release_gone(before, picked) if self.release_tapped else {}

    def _box_release_keep(self, why: str):
        """The picture a release was given up on, masked: after 取消 nobody can tell what was on it"""
        file = save_frame(self.device.image, 'bug', f'release_{why or "none"}')
        logger.warning(f'放生：没有照计划放生，当时的画面存到 {file}')

    def _box_release_gone(self, before: dict, picked: dict) -> dict[int, set[tuple[int, int]]]:
        """
        Look at every box of the page 放生确认 once more after its 确认, the one on screen first, and settle
        `release_state`: 'wrong' if they do not lack exactly what was selected, or nothing after a question that was
        answered with 取消.

        Pages:
            in: page_kibo
            out: page_kibo
        """
        gone, right = {}, self.release_state != 'unclear'
        for house in self.box_tour(before):
            if not self.box_goto(house):
                logger.error(f'KiboBox: box {house} not reached after a release')
                right = False
                continue
            left = set(self.box_slots_still())
            gone[house] = before[house] - left
            if left - before[house]:
                right = False
        if gone != picked and not (self.release_state == 'rewards' and not any(gone.values())):
            right = False
        if not right:
            logger.error(f'KiboBox: the boxes lack {gone}, selected {picked}')
            self.release_state = 'wrong'
        logger.info(f'KiboBox: released {sum(map(len, gone.values()))} kibo')
        return gone

    def box_pills_read(self) -> dict[tuple[int, int], str]:
        """
        Returns:
            dict[tuple[int, int], str]: (row, col) -> status pill for the slots with one, UNKNOWN_PILL for one that is
                not read, and one of KIBO_SIGNS for a slot without a pill that has such a sign, see
                kibo_slot_sign(). Read once no more pills come: one that is drawn late would be none

        Pages:
            in: page_kibo, 放生 mode
        """
        slots = None
        still = Timer(1.5, count=4)
        for _ in self.loop(timeout=(8, 8)):
            image = self.device.image
            now = [slot for slot in box_occupied_slots(image) if kibo_slot_has_pill(image, *slot)]
            if now != slots:
                slots = now
                still.reset()
            elif still.reached():
                break
        image = self.device.image
        marks = {slot: kibo_slot_release_status(image, *slot) or UNKNOWN_PILL for slot in slots or []}
        signs = {(row, col): kibo_slot_sign(image, row, col, pill_above=(row - 1, col) in marks)
                 for row, col in box_occupied_slots(image) if (row, col) not in marks}
        return marks | {slot: sign for slot, sign in signs.items() if sign}

    def box_index(self) -> int | None:
        """
        Returns:
            int | None: Number of the box on screen, 1 to PET_BOX_MAX, None if unreadable or not on page_kibo: the
                main menu and the loading screen have digits of their own
        """
        if not self.ui_page_appear(page_kibo):
            return None
        index = OCR_KIBO_BOX_INDEX.ocr_single_line(self.device.image)
        return index if 1 <= index <= PET_BOX_MAX else None

    def box_index_still(self) -> int | None:
        """
        The number of the box once two screenshots in a row show the same on a title that stands still. The page fades
        in after it is recognised, 01 was read as 2 meanwhile and the arrow turned box 1 away.
        奇波筛选中, a filter the player left on, has no number and only some of the kibo: its X takes it off.

        Returns:
            int | None: None if it is not to be read
        """
        x1, y1, x2, y2 = KIBO_BOX_TITLE_AREA
        before, seen = None, None
        for _ in self.loop(timeout=(6, 10)):
            if self.appear(KIBO_BOX_FILTERED) and not self.appear(RELEASE_MODE_CHECK):
                self.click_interval(KIBO_BOX_FILTERED, interval=2)
                before, seen = None, None
                continue
            title = self.device.image[y1:y2, x1:x2].astype(int)
            index = self.box_index()
            # a title at rest: 0.8 at most, another box 9 and more
            if index is not None and index == seen and float(np.abs(title - before).mean()) < 2:
                return index
            before, seen = title, index
        return None

    def box_turn(self, button, index: int | None) -> int | None:
        """
        Turn to the next or previous box.

        Args:
            button: KIBO_BOX_NEXT or KIBO_BOX_PREV
            index: Number of the box on screen

        Returns:
            int | None: Number of the box turned to, None if the arrow did not turn (first / last box), or if no number
                is to be read any more, `box_lost`

        Pages:
            in: page_kibo
            out: page_kibo
        """
        tap = Timer(BOX_TURN_WAIT, count=4)
        first = Timer(0)
        late = None
        taps = 0
        self.box_lost = False
        for _ in self.loop(timeout=(6 * BOX_TURN_WAIT, 8)):
            now = self.box_index()
            if now is None:
                continue
            if now != index:
                if taps > 1:
                    # The turn of the second tap may come after this one, as long as the first one took
                    late = late or Timer(first.current_time() + 1, count=3).start()
                    if not late.reached():
                        continue
                now = self.box_index_still()
                if now is not None and now != index:
                    # A look through all boxes is that many clicks of one arrow, each one turned a box
                    self.device.click_record_remove(button)
                    return now
                continue
            # The tap is on its way until the number changes
            if tap.reached():
                if taps >= 2:
                    break
                self.device.click(button)
                first.start()
                tap.reset()
                taps += 1
        else:
            self.box_lost = True
            logger.warning(f'KiboBox: no number of a box to be read after box {index}')
            return None
        logger.info(f'KiboBox: {button} stays on box {index}')
        return None

    def box_slots_still(self) -> list[tuple[int, int]]:
        """
        The slots with a kibo, once no more of them come: the kibo of a box are drawn one after another, later than its
        number (12-23: boxes of 30 counted as 17, 18 and 25).

        Returns:
            list[tuple[int, int]]: As of box_occupied_slots()

        Pages:
            in: page_kibo
        """
        slots = None
        self.slots_steady = True
        still = Timer(2, count=4)
        for _ in self.loop(timeout=(12, 12)):
            now = box_occupied_slots(self.device.image)
            if now != slots:
                slots = now
                still.reset()
            elif len(now) >= PET_BOX_LIMIT or still.reached():
                return now
        self.slots_steady = False
        logger.warning(f'KiboBox: the kibo of the box do not stand still, {len(slots or ())} seen')
        return slots or []

    def box_goto_first(self):
        """
        Pages:
            in: page_kibo
            out: page_kibo, box 01 (or the first box the arrows reach)
        """
        index = self.box_index_still()
        for _ in range(PET_BOX_MAX):
            if index == 1:
                return
            turned = self.box_turn(KIBO_BOX_PREV, index)
            if turned is None:
                return
            index = turned

    def box_goto(self, index: int) -> bool:
        """
        Pages:
            in: page_kibo
            out: page_kibo, box `index` if it returns True: its number was read once its kibo stood there
        """
        now = self.box_index_still()
        for _ in range(PET_BOX_MAX):
            if now is None:
                break
            if now == index:
                self.box_slots_still()
                now = self.box_index_still()
                if now == index:
                    return True
                continue
            # Over the last box to the first one or back, if that is shorter
            short = max(now, index) <= self.boxes < 2 * abs(index - now)
            now = self.box_turn(KIBO_BOX_NEXT if (now < index) != short else KIBO_BOX_PREV, now)
            if now is None and short:
                self.boxes = 0
                now = self.box_index_still()
        logger.warning(f'KiboBox: box {index} not reached, box {now} is on screen')
        return False

    def box_steps(self, start: int, end: int) -> int:
        """Turns from one box to another, see box_goto()"""
        steps = abs(end - start)
        return min(steps, self.boxes - steps) if max(start, end) <= self.boxes else steps

    def box_tour(self, boxes) -> list[int]:
        """
        Args:
            boxes (Iterable[int]):

        Returns:
            list[int]: The order with the fewest turns from the box on screen: up or down through all of them, from
                whichever is near

        Pages:
            in: page_kibo
        """
        up = sorted(boxes)
        if len(up) < 2:
            return up
        now = self.box_index_still() or up[0]
        tours = [row[at:] + row[:at] for row in (up, up[::-1]) for at in range(len(up))]
        return min(tours, key=lambda tour: sum(map(self.box_steps, [now, *tour], tour)))

    def box_free_look(self) -> bool | None:
        """
        If any box has a free slot: from the one on screen backwards, the boxes go round and the last one fills last.

        Returns:
            bool | None: None if the boxes could not be looked through

        Pages:
            in: page_kibo
            out: page_kibo, any box
        """
        index = self.box_index_still()
        button = KIBO_BOX_PREV
        seen, lost = set(), False
        for _ in range(PET_BOX_MAX):
            if index is None:
                return None
            if index not in seen:
                seen.add(index)
                if len(self.box_slots_still()) < PET_BOX_LIMIT:
                    logger.info(f'KiboBox: room in box {index}')
                    return True
            turned = self.box_turn(button, index)
            lost |= self.box_lost
            if turned is None and button is KIBO_BOX_PREV:
                # It stops at the first one: on from there the other way
                button = KIBO_BOX_NEXT
                continue
            if turned is None or (button is KIBO_BOX_PREV and turned in seen):
                break
            index = turned
        # One that was turned over, or has no number to be read, may be the one with room
        full = not lost and seen == set(range(1, max(seen) + 1))
        logger.info(f'KiboBox: boxes {sorted(seen)} are full')
        return False if full else None

    def box_fill_scan(self) -> dict[int, int]:
        """
        Count the kibo of every box: one look at a box, the arrow to the next one, until the boxes go round to
        the first one again or the arrow stops.

        Returns:
            dict[int, int]: Box number -> kibo in it

        Pages:
            in: page_kibo
            out: page_kibo, any box
        """
        self.box_goto_first()
        index = self.box_index_still()
        fill, unsteady = {}, set()
        self.box_unsteady, self.box_cut = unsteady, False
        if index is None:
            logger.warning('KiboBox: no number of a box to be read, nothing is counted')
            return fill
        around = 0
        for _ in range(PET_BOX_MAX):
            if index in fill:
                around = max(fill) if index == min(fill) == 1 else 0
                break
            fill[index] = len(self.box_slots_still())
            if not self.slots_steady:
                unsteady.add(index)
            turned = self.box_turn(KIBO_BOX_NEXT, index)
            if turned is None:
                self.box_cut = self.box_lost
                break
            index = turned
        # A box that was turned over is looked at on its own
        for index in range(1, max(fill)):
            if index not in fill and self.box_goto(index):
                fill[index] = len(self.box_slots_still())
                if not self.slots_steady:
                    unsteady.add(index)
        fill = dict(sorted(fill.items()))
        self.boxes = around if around == len(fill) else 0
        logger.attr('KiboBoxFill', fill)
        return fill
