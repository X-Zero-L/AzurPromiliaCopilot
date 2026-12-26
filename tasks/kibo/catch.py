"""
星结: catch the wild kibo near the player.

How it goes on the Android client (CN 1.0.1, 1280x720, found live on 2026-12-02):

- The star-link button of the world HUD, the selected 星结卡 with its count, enters star-link mode at once,
  with or without a kibo near. The world HUD hides (no spiral menu, no minimap), so it is not page_main.
- Star-link mode: the cards in a column on the left, weakest first, the selected one drawn bigger with its
  count under each card; the throw button 长按瞄准 at the bottom right; a red X leaves the mode. The crosshair
  is the centre of the screen.
- Aim: hold the throw button. The camera turns with the offset of the finger from where it went down, about
  AIM_GAIN px of scene per px of finger, settled within 0.4 s, and turns back when the finger does.
- With the crosshair on a kibo its success rate shows above the crosshair in white (「100%」) with a coloured
  arc around it. The rate lingers a moment after the crosshair left the kibo, a lock is confirmed on a still
  camera before throwing.
- Releasing throws. A miss costs nothing, the card comes back and the mode stays. A hit plays the star-link
  for ~6 s and leaves the mode by itself. A new species then shows its showcase (name, level, NEW,
  一键放生 / 选择小屋 / 查看详情), closed by tapping the blank area; a species caught before shows a StarLink
  banner (星结成功！) on the world HUD that turns into a notice: Lv.9 嘟噜, 奇波星结进度 3/5, +50.
- Riding a mount works the same, the throw button sits 35 px further left.
"""
import re
import time
from dataclasses import dataclass
from functools import wraps

import cv2
import numpy as np
from alasio.base.timer import Timer
from alasio.logger import logger

from assets.base.page.asset import MAIN_GOTO_MENU
from assets.kibo.card.asset import CARD_BIG, CARD_SMALL
from assets.kibo.catch.asset import (
    CATCH_NOTICE, GET_PET_CHECK, GET_PET_CLOSE, LOCK_BONUS, STARLINK_CHECK, STARLINK_ENTER, STARLINK_EXIT,
    STARLINK_SUCCESS)
from module.base.button import ClickButton, get_button
from module.base.frames import save_frame
from module.base.words import has_any_word
from module.device.control import TouchBuilder
from module.ocr.ocr import Digit, DigitCounter, Ocr
from tasks.base.ui import UI
from tasks.combat.enemy import enemy_bars
from tasks.kibo.box_full import LAST_ROOM_TEXT, KiboBoxFull, kibo_room_kept, kibo_room_special
from tasks.kibo.card import CARDS, FAMILIES, family_cards
from tasks.kibo.card_picture import card_kind, card_similarities, is_card_above, is_ordinary_card
from tasks.kibo.keywords import KiboSpecies, StarlinkCardKind
from tasks.kibo.name_votes import read_name
from tasks.kibo.plate import guard_plates
from tasks.kibo.progress import LIMIT, lock_progress
from tasks.kibo.shut import KEEP_FRAMES, RIDING, StarlinkShut
from tasks.map.control.state import is_riding

# Where the throw button is held, the centre of its glyph; riding a mount it is at (1023, 526). The attack button of the
# world HUD lies under all of it: knocked out of the mode between the frame and the press she attacked the kibo (12-23
# 12:47, 木兜兜 Lv.61, 12 hits), and a press at the edge, (1085, 543), attacks as well (12-23 13:42, nobody near). The
# page of the browser client looks once more right before the touch, see AimHold.down()
THROW_POINT = (1057, 527)
# Seconds the finger stays down without a throw or a change of the rate. Every frame of the aim is checked for the mode,
# so this only ends a sweep that finds nothing: of 192 throws in the logs up to 12-23, 46 came later than 8 s after the
# press (nearly all by the sweep), 19 later than 25 s
AIM_DOWN_SECONDS = 25
# Knocked out of star-link mode this many times in a row by one kibo: it is left alone, the next try ends the same way
KNOCK_OUTS = 3
# Screenshots a press is tried from while the page of the browser client does not see the throw button in the video, or
# gets no new frame (1.5 s each)
AIM_PRESSES = 3
# px of scene the camera turns per px the finger moves while the throw button is held, across and up / down
AIM_GAIN = 4.1
AIM_GAIN_Y = 4.0
# The crosshair, the centre of the screen
CROSSHAIR = (640, 360)
# The success rate of the target under the crosshair, white text above it
RATE_AREA = (580, 300, 660, 345)
# White pixels of the rate, ~310-340 with a target locked, < 150 without or while it fades out;
# bright sky/clouds flood RATE_AREA (3600 px) with >1400 white pixels and must not register as a lock
RATE_WHITE = 200
RATE_WHITE_MAX = 1400
# Frames for a rate that does not show while a kibo is locked
RATE_LOOKS = 4
# Frames looked at before a lock without a rate and without its bonus rows is taken for none, a bright sky: both fade in
# and out, and a lock that has just begun or ended says 0.0. One frame dropped 15 of 114 aims on 12-25, 环影猴's among
# them, and two of those at camps read 39.7 and 30.7 % at the same place right after
RATE_UNSURE = 4
# Frames kept of a star-link at a boss or at a kibo whose plate was seen, by what they show: the first one, locks that
# begin and end, the looks for the plate, those at a lock without a rate, the end
AIM_FRAMES = {'open': 1, 'plate': 5, 'lock': 2, 'lost': 2, 'unsure': 4, 'end': 1}
# Their folders below log/ and the files in them, about 0.3 MB each: ten star-links or more
AIM_FRAMES_FOLDER = {True: 'boss_starlink', False: 'camp_starlink'}
AIM_FRAMES_KEEP = 100


class OcrRate(Ocr):
    def pre_process(self, image):
        # White digits over the scene, a fading rate is grey and reads as nothing
        _, mask = cv2.threshold(image.min(axis=2), 215, 255, cv2.THRESH_BINARY_INV)
        return cv2.cvtColor(mask, cv2.COLOR_GRAY2RGB)

    def format_result(self, result):
        """
        Returns:
            float | None: Success rate in percent, None if unreadable. 「100%」, 「48.3%」, also 「0.0%」
        """
        res = re.search(r'(\d{1,3}(?:\.\d)?)', result.replace(',', '.'))
        if res is None:
            return None
        rate = float(res.group(1))
        return rate if rate <= 100 else None


OCR_RATE = OcrRate((560, 296, 670, 348), name='OCR_STARLINK_RATE')
# Name of the kibo on its showcase, e.g. 嘟噜
# Nothing stands behind it: 异色蓝羽西格尼 ends at 297, with a box up to 265 it lost its last letter (live 12-25)
OCR_GET_PET_NAME = Ocr((125, 64, 480, 98), name='OCR_GET_PET_NAME')
# Level and name on the notice of a catch, e.g. Lv.9 嘟噜
OCR_CATCH_NOTICE_NAME = Ocr((110, 382, 350, 410), name='OCR_CATCH_NOTICE_NAME')
# Star-link catches of that species, on the line 奇波星结进度 4/5 under it. The line is there for the catches that pay
CATCH_NOTICE_COUNT = (140, 440, 205, 464)
# The white bar the name stands on, above and below it, and how bright both are at least (live 12-25: 205 and more with
# a name to read, 184 while it slides in)
NOTICE_BAR = ((120, 375, 320, 381), (120, 410, 320, 416))
NOTICE_BAR_WHITE = 200
# Seconds before the star-link button is clicked once more. The mode took up to 1.9 s to open, and of three times with
# two clicks 1.5 to 1.9 s apart it was closed twice (12-22 to 12-24)
ENTER_SECONDS = 3.
# A tap that counts opens the mode after 0.9 s, 2 of 382 took longer than this (logs of December). One without an answer
# by then was ignored
IGNORED_SECONDS = 2.2
# Top-center system flyTip / toast band (covers standard flyTip y=100..145 and stacked notices down to y=260)
OCR_STARLINK_TOAST_AREA = (320, 95, 960, 260)
BOX_FULL_KEYWORDS = ('奇波小屋已满', '整理奇波小屋', '小屋已满', '奇波小屋容量已满')
# The same toast for a kibo that is kept by mail, 所有奇波小屋已满，该奇波将通过邮件暂存: that one was got
BOX_MAIL_KEYWORDS = ('邮件', 'メール')
# The dark bar of a toast at its usual place, columns beside the middle and the rows of the bar, above and below it.
# Live 12-25 the bar had 0.59 of the brightness around it, 24 frames without one 0.93 and more. Around less than
# TOAST_DARK the text is read without it. The toast was gone 3 s after the release
TOAST_COLUMNS = ((420, 500), (500, 580), (700, 780), (780, 860))
TOAST_ROWS = ((110, 134), (94, 102), (143, 151))
TOAST_BAR = 0.8
TOAST_DARK = 40
TOAST_SECONDS = 4.


# ms of still camera before the selection is read: the rate shows a few hundred ms after the crosshair came near
AIM_SETTLE = 500
# Small finger moves for the aim assist, px from where the finger is, and ms after each: a few px each way, the
# camera turns ~4 px of scene per px
AIM_NUDGE = ((4, 0), (8, 0), (4, 0), (0, 0), (-4, 0), (-8, 0), (-4, 0), (0, 0), (0, 4), (0, 8), (0, 4), (0, 0))
AIM_NUDGE_WAIT = 120
# The release while the finger moves (AimHold.release_moving, wild throws after AimHold.jitter(); bosses are released
# still): 16 moves of 4 px back and forth, a quarter of a second
AIM_RELEASE_STEPS = 16
AIM_RELEASE_STEP = 4
# Moves of AimHold.jitter() before a wild throw, ~1 s: live 12-17 the selected kibo hung 80-150 px off a still
# crosshair, the card flew past and the kibo woke and fought (card used up)
AIM_ADSORB_STEPS = 60
# Finger px between two probes of the selection, and how far from where it was found its edge is looked for
AIM_STEP = 6
AIM_REACH = 72
# Finger offsets tried for a release that throws at nothing, and the red X that shows while the button is held
AIM_CANCEL = ((0, 0), (-110, 0), (110, 0), (0, -110))
AIM_CANCEL_X = (151, 274)
# The crosshair is on the body of a kibo when the body point under its plate is this close, px
AIM_ON = 10
# A plate farther than this from where the last one was is another kibo, px
AIM_SAME = 120
# Where the throws at one kibo go, screen px from the body point under its plate: a miss costs nothing (the card
# comes back) and the kibo stays, so each throw tries the next point: lower first (the plate floats above the
# body, a throw at the plate passes over it), then left / right, then wider
AIM_PATTERN = [(0, 0), (0, 14), (0, 28), (-14, 14), (14, 14), (0, -14), (-24, 28), (24, 28)]
# Retry offsets for hovering/flying plate-less kibos (`use_plates=False`): probe up & sideways, not strictly down
AIM_PATTERN_FLY = [(0, 0), (0, -12), (-12, -8), (12, -8), (0, 12)]
# Minimum catch rate (%) before `card='cheapest'` steps up to a stronger non-boss card (white/green/blue only).
# A throw that fails wakes the kibo: it fights or runs and is rarely in reach for a second card (live 12-17: a Lv.22
# kibo asleep, white 7.8 %, green 52.2 % missed, then it fought and left; production 12-10..16: 10 kibo escaped at
# 40-87 %). Finding a kibo costs minutes, a blue card a little home production: step up below 60 %
WILD_MIN_RATE = 60.0
# Non-boss card colour tiers eligible for automatic cheapest-mode step-up (NEVER purple/gold/chromatic).
# Up to 5 slots exist (`white` + 2 `green` + 2 `blue`), requiring up to 4 upgrades from slot 0 to slot 4.
NON_BOSS_FAMILIES = ('white', 'green', 'blue')
MAX_WILD_CARD_UPGRADES = 4
# The first card of `card='cheapest'` by the level of the kibo: (level from, colour, the stronger one of the two).
# Every card too weak costs one aim more, about 25 s (live 12-25: 1 min 50 s from green to the stronger blue, twice).
# Rates on the lock panel at full HP, CN 12-20 to 12-25, the four cards from the weaker green (奇特) to the stronger
# blue (出众):
#   Lv.26-32: 小浮蝶 29 / - / 97 / -, 晶晶萤 0.5 / 31 / 57 / 66, 夜蝠 - / - / 56 / -, 小夜蝠 - / - / 78 / -
#   Lv.43-45: 普隆 0.6 / 0.7 / 40-46 / 54-62
# Below that greens read 100 % as well as 20 %, there the climb from the cheapest one stays
START_CARDS = ((43, 'blue', True), (26, 'blue', False))

# A kibo that broke free locks at a better rate with the same card, 1.03 to 1.2 of it (37 pairs of throws of 12-07 to
# 12-25); the same rate or less is the next kibo
RATE_RISE = 1.02
# Below this rate, percent, one that did not rise is no proof of a catch: 3.3 % twice in a row of throws that all broke
# free (12-09), 0.7 % twice (12-15)
RATE_TELLS = 30.


class AimHold:
    """
    The finger on the throw button while aiming: the camera turns with its offset from where it went down.

        hold = AimHold(self.device, THROW_POINT)
        hold.down()
        hold.move((40, -12), wait=500)
        hold.release()  # throws
        hold.cancel()   # throws nothing
    """

    def __init__(self, device, origin):
        self.device = device
        self.origin = origin
        self.point = origin
        self.builder = TouchBuilder(device, contact=3)

    @property
    def offset(self):
        return self.point[0] - self.origin[0], self.point[1] - self.origin[1]

    def _send(self):
        self.builder.send()
        self.device.stuck_record_clear()

    def down(self, on=None, off=None):
        """
        Args:
            on: The throw button. In the browser client the page looks for it in the video once more right before the
                touch; over ADB and in the native Bilibili client the last screenshot has to do
            off: Of the world HUD: the page takes the finger up when it shows

        Returns:
            bool: False if nothing was pressed
        """
        self.point = self.origin
        if on is not None and hasattr(self.device, 'touch_down_on'):
            down = self.device.touch_down_on(*self.origin, on, off=off, contact=self.builder.contact)
            self.device.stuck_record_clear()
            return down
        self.builder.down(*self.origin).commit().wait(30)
        self._send()
        return True

    def settle(self):
        # A finger that moves right after it went down
        self.builder.wait(250)
        self._send()

    def _move_to(self, target, wait=0):
        # Small steps, a jump of the finger turns the camera in a jerk
        target = (int(np.clip(target[0], 0, 1279)), int(np.clip(target[1], 0, 719)))
        x0, y0 = self.point
        distance = np.hypot(target[0] - x0, target[1] - y0)
        steps = max(int(distance // 12), 1)
        for i in range(1, steps + 1):
            t = i / steps
            self.builder.move(x0 + (target[0] - x0) * t, y0 + (target[1] - y0) * t).commit().wait(15)
        if wait:
            self.builder.wait(wait)
        self._send()
        self.point = target

    def move(self, offset, wait=0):
        """
        Args:
            offset (tuple): Finger px from where it went down, the finger stays right of the card column
            wait (int): ms to wait after the move
        """
        x = int(np.clip(self.origin[0] + offset[0], 700, 1272))
        y = int(np.clip(self.origin[1] + offset[1], 200, 712))
        self._move_to((x, y), wait=wait)

    def release(self):
        self.builder.up().commit()
        self._send()

    def release_moving(self, direction=(1, 0), steps=AIM_RELEASE_STEPS, step=AIM_RELEASE_STEP):
        """
        Release while the finger still moves: the aim assist of the game (准心吸附, mobile strength 3: capture within
        190 UI px, minInput 0.02) only pulls the crosshair onto a target while there is input, a finger held still
        releases the plain crosshair ray. The finger shakes along `direction` around where it is, one move per
        frame of the game (16 ms), so it gives input without turning the camera away, and lifts at the start point.

        Args:
            direction (tuple): Way to shake, e.g. towards the aimed point
            steps (int): Moves before the release, even
            step (float): px of each move
        """
        dx, dy = direction
        norm = float(np.hypot(dx, dy)) or 1.
        dx, dy = dx / norm * step, dy / norm * step
        x, y = self.point
        for i in range(steps):
            sign = 1 if i % 2 == 0 else 0
            self.builder.move(x + dx * sign, y + dy * sign).commit().wait(16)
        self.builder.up().commit()
        self._send()

    def jitter(self, steps=AIM_ADSORB_STEPS, step=AIM_RELEASE_STEP):
        """
        Small moves back and forth where the finger is, one per frame of the game: input for the aim assist
        (准心吸附 pulls the crosshair onto a kibo within ~127 px only while the finger moves), the camera stays.
        """
        x, y = self.point
        for i in range(steps):
            dx = step if i % 4 == 0 else (-step if i % 4 == 2 else 0)
            dy = step if i % 4 == 1 else (-step if i % 4 == 3 else 0)
            self.builder.move(x + dx, y + dy).commit().wait(16)
        self.builder.move(x, y).commit()
        self._send()

    def cancel(self):
        # Back to where the finger went down and up there: the camera turns back to where it was and the card flies
        # at nothing, it comes back to the column (「奇特的星结卡 x1」), a throw at nothing costs no card.
        # Releasing on the red X instead leaves the camera turned far up and left, the drag there turns it.
        # With a kibo under the crosshair there it is a real throw: KiboCatchUI.aim_cancel() looks first
        self._move_to(self.origin, wait=300)
        self.release()

    def cancel_x(self):
        self._move_to(AIM_CANCEL_X, wait=300)
        self.release()


def aim_sweep(left=300, right=210, step=15, rows=(0, 24, -24)):
    """
    Finger offsets of the aim, one continuous stroke: from straight ahead to the right on the horizon row,
    back across to the left on the lower row (for ground kibo close to the feet), back to the middle along
    the left horizon, then across the upper row (for tall or uphill kibo above the horizon) and back to `(0, 0)`.
    The finger stays on the screen: from the throw button it reaches ~210 px to the right and ~300 px to the
    left, the camera turns ~4 px of scene per px, which with the width of the screen covers ~200 degrees.

    Yields:
        tuple[int, int]: (dx, dy) px from where the finger went down
    """
    if len(rows) == 2:
        top, low = rows
        for dx in range(0, right + 1, step):
            yield dx, top
        for dx in range(right, -left - 1, -step):
            yield dx, low
        for dx in range(-left, 1, step):
            yield dx, top
        return
    mid, low, high = rows[0], rows[1], rows[2]
    back_step = min(step * 2, 30)
    for dx in range(0, right + 1, step):
        yield dx, mid
    for dx in range(right, -left - 1, -step):
        yield dx, low
    for dx in range(-left, 1, step):
        yield dx, mid
    for dx in range(0, right + 1, step):
        yield dx, high
    for dx in range(right - back_step, 0, -back_step):
        yield dx, high
    for dx in range(0, -left - 1, -step):
        yield dx, high
    for dx in range(-left, 0, back_step):
        yield dx, mid
    yield 0, mid


def boss_aim_sweep(left=160, right=160, step=20):
    """
    Fast, dense crosshair aim sweep for plate-less WorldBoss / elite catches (~10 s max): starts with a tight
    ring around straight ahead (after FIGHT_LOCKON centers the boss), then sweeps horizontally across mid
    and elevated rows at 20 px steps so flying bosses (`森彩灵蝶`, `怯影之翼`) are never stepped over.

    Yields:
        tuple[int, int]: (dx, dy) finger px from throw button origin
    """
    near = [
        (0, -18), (0, 24), (20, 0), (-20, 0),
        (20, -18), (-20, -18), (20, 24), (-20, 24),
    ]
    for pt in near:
        yield pt
    for dy in (0, -18):
        for dx in range(40, right + 1, step):
            yield dx, dy
        for dx in range(-40, -left - 1, -step):
            yield dx, dy
    yield 0, 0


def wild_fly_sweep(left=192, right=192, step=24):
    """
    Fast, dense serpentine 4-elevation crosshair sweep for plate-less (`behaviorType=2`) and aggroed
    wild kibos (covers both ground critters like `苗鸡`/`菜鸡`/`木灵仔` at `dy=+22` and hovering species
    like `小浮蝶`/`浮蝶`/`幻蝶` hovering 3-7 m up at `dy=-35`/`-60`):
    probes center across all 4 elevations first (`-35`, `+22`, `-60`, `0`), then sweeps `0` (horizon),
    `+22` (ground), `-35` (primary hover / uphill), and `-60` (high hover) at 24 px steps (~96 screen px,
    within mobile `准心吸附` 127 px capture radius).

    Yields:
        tuple[int, int]: (dx, dy) finger px from throw button origin
    """
    yield 0, -35
    yield 0, 22
    yield 0, -60
    yield 0, 0
    for dx in range(0, right + 1, step):
        yield dx, 0
    for dx in range(right, -left - 1, -step):
        yield dx, 22
    for dx in range(-left, right + 1, step):
        yield dx, -35
    for dx in range(right, -left - 1, -step):
        yield dx, -60
    for dx in range(-left + step, 0, step):
        yield dx, 0
    yield 0, 0


@dataclass
class CardSlot:
    # Position in the column, 0 is the weakest card
    index: int
    # One of FAMILIES, '' if the colour is not known
    family: str
    count: int
    selected: bool
    button: ClickButton
    # By its picture, None if that is not known: the colour is only by its hue then
    kind: StarlinkCardKind = None

    def __str__(self):
        mark = '*' if self.selected else ''
        return f'CardSlot({self.index}{mark}, {self.family}, {self.count})'

    __repr__ = __str__


def card_family(image, area):
    """
    Colour of a card of the column by the median hue of its coloured pixels,
    filtering out `1000091 幻彩的星结卡` (chromatic/iridescent rainbow card).

    Args:
        image: Screenshot
        area (tuple): The card, (x1, y1, x2, y2)

    Returns:
        str: One of FAMILIES, 'chromatic' for 1000091, '' if none fits
    """
    x1, y1, x2, y2 = area
    card = image[y1:y2, x1:x2]
    if card.size == 0:
        return ''
    hsv = cv2.cvtColor(card, cv2.COLOR_RGB2HSV)
    # 1000091 幻彩的星结卡 has bright pastel iridescent sheen combined with pink & gold highlights
    if card.shape[0] > 18 and card.shape[1] > 14:
        inner = card[8:-8, 6:-6]
        ihsv = cv2.cvtColor(inner, cv2.COLOR_RGB2HSV)
        pastel = float(((card.mean(axis=2) > 155) & (hsv[..., 1] > 30) & (hsv[..., 1] < 140)).mean())
        pink = float(((ihsv[..., 0] >= 125) & (ihsv[..., 1] > 40)).mean())
        gold = float(((ihsv[..., 0] >= 10) & (ihsv[..., 0] <= 35) & (ihsv[..., 1] > 60)).mean())
        if pastel > 0.18 and pink > 0.01 and gold > 0.02:
            return 'chromatic'
    coloured = (hsv[..., 1] > 80) & (card.max(axis=2) > 60)
    if coloured.mean() < 0.1:
        return 'white'
    hue = float(np.median(hsv[..., 0][coloured]))
    if 5 <= hue < 40:
        return 'gold'
    if 45 <= hue < 86:
        return 'green'
    if 86 <= hue < 121:
        return 'blue'
    if 121 <= hue < 165:
        return 'purple'
    return ''


def _is_strongest_first(card):
    """True when `card` is a descending preference sequence (strongest family first, e.g. SpecialKibo)."""
    return (
        isinstance(card, (tuple, list))
        and len(card) >= 2
        and all(f in FAMILIES for f in card)
        and FAMILIES.index(card[0]) > FAMILIES.index(card[-1])
    )


# Maximum slots any single colour family can occupy in the star-link column (white=1, green/blue/purple/gold=2)
_FAMILY_SLOT_CAP = {'white': 1, 'green': 2, 'blue': 2, 'purple': 2, 'gold': 2}


class AimStopped(Exception):
    """
    The aim ends without a throw. `hud`, what the last frame shows: 'world' if star-link mode is closed (she was hit),
    'starlink' if the finger was down too long, '' if neither is recognised
    """

    def __init__(self, reason, hud):
        super().__init__(reason)
        self.hud = hud


class _CardSelectionUnconfirmed(Exception):
    """The column disappeared or the selected card could not be verified."""


def while_catching(catch):
    """
    Star-link mode is meant to be open while this method of KiboCatchUI runs, see KiboCatchUI.ui_additional()
    """
    @wraps(catch)
    def wrapper(self, *args, **kwargs):
        self._catching = True
        try:
            return catch(self, *args, **kwargs)
        finally:
            self._catching = False

    return wrapper


class KiboCatchUI(UI):
    # If the kibo locked after a hit may be the next one, the one that was hit caught. False where only one is thrown at
    CATCH_PACK = True
    # Species of the last kibo caught, None if unknown
    caught_kibo: 'KiboSpecies | None' = None
    # The name the showcase or the notice of the last catch read, '' if none (a special kibo: 异色.../星彩...)
    caught_name = ''
    # If it was the notice: that has the species only, 黑白无安 for a 星彩 one (live 12-25)
    caught_notice = False
    # Star-link catches of the species with that one, as the notice showed them, None if it did not
    caught_count = None
    # Kibo the last catch() that ended 'caught' got: in a pack the next one stands under the crosshair at once
    caught_times = 1
    # If the last catch() locked on a kibo, caught or not
    kibo_seen = False
    # If catch() runs: only then star-link mode is meant to be open
    _catching = False
    # Frames of the star-link going on as (what, time, image), see AIM_FRAMES; None if it is not at a boss
    aim_frames = None
    # The plate icon and the offset of the last plate aim, None if the throw was not aimed by a plate
    aim_last = None
    # px from the crosshair to the aimed point at the last look, the way the finger moves at the release
    aim_error = None
    # How the last throw was aimed ('ahead', 'assist', 'plate', 'sweep+plate', 'sweep') and the rate it showed
    aim_how = ''
    aim_rate = 0.
    # True when starlink_aim() cancelled a throw because catch rate was below `min_rate` (triggering card step-up)
    aim_low_rate = False
    # Star-link catches of the locked species so far as the lock panel showed them last, None if not shown
    aim_progress = None
    # True when starlink_aim() kept the card because the species already has `goal` catches
    aim_full = False
    # Since when the finger is down without a change of the rate, and if the rate showed
    _aim_down_timer = None
    _aim_locked = False
    # If the last aim ended on the world HUD, she was hit; and how many catch() in a row ended that way, set to 0 by
    # whoever goes to another kibo
    aim_knocked = False
    knocked_out = 0
    # Finger offset of the last throw released by starlink_aim()
    aim_offset = (0, 0)
    # What the hunt knew of the kibo before star-link (plate y on the world HUD, approach steps), for the throw log
    kibo_sighted = None
    # The throws of the last catch(): dict(how, plate, offset, rate, panel: catches of the species before it, result
    # 'caught' / 'likely': used its card up and nothing told more / 'hit_failed' / 'miss_refunded' / 'unknown')
    throws_log = []
    # What the screen showed when star-link mode did not open the last time, None if it always did; frames kept of it
    starlink_shut: 'StarlinkShut | None' = None
    _shut_frames = 0
    _ignored_frames = 0
    _card_stock = None
    _catch_record = None
    _last_slot_cards = None
    # (family, count, read twice the same) of each card of the column, see starlink_cards()
    _card_counts = None
    # list[CardSlot] of the last card selected
    _card_slots = None
    # If the last card of the column was no known picture at the last look: it may be 幻彩的星结卡
    _card_unread = False
    # If this catch() looked for cheaper cards further up in the column
    _card_top_seen = False
    # Minimum slot index reached by automatic cheapest-mode card step-up on the last catch()
    last_card_min_index = 0

    def kibo_card_stock(self):
        if self._card_stock is None:
            from tasks.kibo.stock import CardStockRecord
            self._card_stock = CardStockRecord.for_config(self.config)
        return self._card_stock

    def kibo_catch_record(self):
        """
        Returns:
            KiboCatchRecord: Star-link catches of every species of this account
        """
        if self._catch_record is None:
            from tasks.kibo.catch_record import KiboCatchRecord
            self._catch_record = KiboCatchRecord.for_config(self.config)
        return self._catch_record

    def kibo_codex_add(self, species):
        """
        A species caught is in the codex from now on: it does not stay 'missing' until the next read of the codex.
        """
        from tasks.codex.record import CodexRecord
        record = CodexRecord.for_config(self.config)
        if record.known and record.add(species):
            logger.info(f'New in the codex: {species}')
            record.save()

    """
    Star-link mode
    """

    def ui_additional(self):
        # On pictures that come late star-link mode opens after catch() has given up on it, and no walk goes on in it.
        # Live 12-25 she stood in it for two minutes among four enemies, down to 4 % HP, and the task ended as stuck
        if not self._catching and self.is_starlink_open() and self.handle_starlink_exit(interval=4):
            logger.info('Star-link mode is open late, closed')
            return True
        return super().ui_additional()

    def is_in_starlink(self, interval=0):
        """
        Returns:
            bool: In star-link mode: the throw button not held, or the selected card of the column
                (the throw button is translucent and may not match over a bright scene)
        """
        return self.appear(STARLINK_CHECK, interval=interval) or self.appear(CARD_BIG, interval=interval)

    def is_target_locked(self):
        """
        Returns:
            bool: If the success rate of a kibo shows above the crosshair
        """
        x1, y1, x2, y2 = RATE_AREA
        white = int((self.device.image[y1:y2, x1:x2].min(axis=2) >= 230).sum())
        return RATE_WHITE <= white <= RATE_WHITE_MAX

    def is_target_aimed(self):
        """
        Returns:
            bool: If the crosshair is on a kibo right now: its rate shows and the bonus rows beside it.
                The rate lingers a moment after the crosshair left the kibo, the bonus rows do not
        """
        return self.is_target_locked() and self.appear(LOCK_BONUS)

    def starlink_rate(self):
        """
        Returns:
            float: Success rate of the target under the crosshair in percent, 0 if none
        """
        return self.starlink_rate_shown() or 0.

    def starlink_rate_shown(self):
        """
        Returns:
            float | None: The same, None if no rate shows or it could not be read. A weak card on a strong kibo has a
                rate of 0.0
        """
        if not self.is_target_locked():
            return None
        return OCR_RATE.ocr_single_line(self.device.image)

    def starlink_progress(self):
        """
        Returns:
            int | None: Star-link catches of the locked species so far, None if the panel does not show it
        """
        return lock_progress(self.device.image)

    def starlink_shut_signs(self):
        """
        Returns:
            list[str]: What on this frame may keep star-link mode shut, see StarlinkShut
        """
        signs = ['HP bars'] if enemy_bars(self.device.image, near=True) else []
        return signs + [RIDING] if is_riding(self.device.image) else signs

    def starlink_shut_hp(self):
        """
        Returns:
            float | None: HP of the member on the field, None if it is not told here
        """

    def starlink_shut_look(self, shut):
        if self.device.image is not None:
            shut.look(self.device.image, self.starlink_shut_signs(), self.starlink_shut_hp())

    def starlink_shut_keep(self, shut):
        self.starlink_shut = shut
        if self._shut_frames < KEEP_FRAMES and shut.keep():
            self._shut_frames += 1

    def starlink_tap_ignored(self, shut):
        """
        A tap on the star-link button without an answer: how she stands then is kept, whatever the next one does
        """
        logger.info(f'Star-link tap ignored: {shut}')
        if self._ignored_frames < KEEP_FRAMES and shut.keep_tap(self.device.image):
            self._ignored_frames += 1

    def starlink_shut_step(self):
        """
        The button was tapped and nothing opened: a few steps, for a tap at once after them

        Returns:
            bool: If she moved, False for a task that cannot walk
        """
        return False

    def handle_starlink_enter(self, interval=ENTER_SECONDS):
        """
        Click the star-link button of the world HUD. It is the picture of the selected card,
        clicked by its place. A second click while the mode opens closes it again.

        Returns:
            bool: If clicked
        """
        if not self.is_in_main():
            return False
        timer = self.get_interval_timer(STARLINK_ENTER, interval=interval)
        if not timer.reached():
            return False
        self.device.click(STARLINK_ENTER)
        timer.reset()
        return True

    def starlink_enter(self, skip_first_screenshot=True):
        """
        Pages:
            in: page_main
            out: star-link mode
        """
        logger.info('Star-link enter')
        for _ in self.loop(skip_first=skip_first_screenshot):
            if self.is_in_starlink():
                break
            if self.handle_starlink_enter():
                continue
            if self.ui_additional():
                continue

    def handle_starlink_exit(self, interval=1.5):
        """
        Click the red X of star-link mode. Over a bright background the X does not match, it is clicked by
        its place, the same for riding a mount.

        Returns:
            bool: If clicked
        """
        if not self.is_in_starlink():
            return False
        timer = self.get_interval_timer(STARLINK_EXIT, interval=interval)
        if not timer.reached():
            return False
        self.device.click(STARLINK_EXIT)
        timer.reset()
        return True

    def starlink_leave(self, skip_first_screenshot=True):
        """
        Pages:
            in: star-link mode
            out: page_main
        """
        logger.info('Star-link leave')
        for _ in self.loop(skip_first=skip_first_screenshot):
            if self.is_in_main():
                break
            if self.handle_starlink_exit():
                continue
            if self.handle_get_pet():
                continue

    """
    Cards
    """

    def starlink_cards(self):
        """
        The cards of the column, weakest first. A count costs an OCR of 0.1 to 0.6 s, five of them for each look took
        110 s of a 15 min hunt (live 12-25). Those of the cards that are not selected do not change: as long as the
        column shows the same colours as `_card_counts`, one that two looks read the same is not read again.

        幻彩的星结卡 is always the last card of the column. So the last one is only taken for an ordinary card if its
        picture says so: a colour alone does not tell, see tasks/kibo/card_picture.py.

        Returns:
            list[CardSlot]:

        Pages:
            in: star-link mode
        """
        image = self.device.image
        small_btns = self.match_multi(CARD_SMALL, search=None)
        big_btns = self.match_multi(CARD_BIG, search=None)
        if not big_btns and small_btns:
            # On CloudWeb WebRTC streams over bright foliage, the translucent ring around CARD_BIG can dip
            # to ~0.62..0.74 luma similarity while CARD_SMALL matches cleanly; probe down to 0.62 in non-overlapping y.
            small_ys = [0.5 * (b.area[1] + b.area[3]) for b in small_btns]
            relaxed = [
                b for b in self.match_multi(CARD_BIG, similarity=0.62, search=None)
                if all(abs(0.5 * (b.area[1] + b.area[3]) - sy) >= 36.0 for sy in small_ys)
            ]
            if len(relaxed) == 1:
                big_btns = relaxed
        marks = [(button, False) for button in small_btns]
        marks += [(button, True) for button in big_btns]
        marks.sort(key=lambda m: m[0].area[1])
        cards = []
        self._card_unread = False
        max_fam_idx = -1
        fam_counts = {}
        for button, selected in marks:
            x1, y1, x2, y2 = button.area
            if selected:
                card = (x1 - 11, y1 - 27, x2 + 10, y2 + 22)
            else:
                card = (x1 - 9, y1 - 17, x2 + 8, y2 + 12)
            similarities = card_similarities(image, (x1, y1), selected)
            kind = card_kind(similarities)
            if kind is not None and kind.fixed:
                fam = 'chromatic'
            elif button is marks[-1][0] and not is_ordinary_card(similarities):
                fam, kind = 'chromatic', None
                self._card_unread = True
            else:
                fam = card_family(image, card) if kind is None else kind.colour
            if fam in FAMILIES:
                idx = FAMILIES.index(fam)
                if kind is None and (
                        idx < max_fam_idx or fam_counts.get(fam, 0) >= _FAMILY_SLOT_CAP.get(fam, 2)):
                    # Normal cards are strictly ordered weakest-first and capped at 1-2 per colour;
                    # an out-of-order / overflow slot at the bottom is 1000091 幻彩的星结卡
                    fam = 'chromatic'
                else:
                    max_fam_idx = max(max_fam_idx, idx)
                    fam_counts[fam] = fam_counts.get(fam, 0) + 1
            cards.append((card, fam, kind))
        known = self._card_counts or []
        if [row[0] for row in known] != [fam for _, fam, _ in cards]:
            known = []
        slots = []
        for index, ((button, selected), (card, fam, kind)) in enumerate(zip(marks, cards)):
            if known and known[index][2] and not selected:
                number = known[index][1]
            else:
                number = self._starlink_card_number(image, index, button.area, selected)
            slots.append(CardSlot(index=index, family=fam, count=number, selected=selected,
                                  button=ClickButton(card, name=f'CARD_SLOT_{index}'), kind=kind))
        logger.attr('StarlinkCards', slots)
        return slots

    def _is_card_above(self, slot):
        """
        Args:
            slot (CardSlot): The first one of the column

        Returns:
            bool: If there is a card above it all the same, its marker was not matched
        """
        # From the edge of the card to its marker, see starlink_cards()
        dx, dy = (11, 27) if slot.selected else (9, 17)
        return is_card_above(self.device.image, (slot.button.area[0] + dx, slot.button.area[1] + dy))

    def _card_counts_keep(self, slots):
        """
        Args:
            slots (list[CardSlot]): A readable column, each count above 0
        """
        known = self._card_counts or []
        same = [row[0] for row in known] == [slot.family for slot in slots]
        self._card_counts = [(slot.family, slot.count, same and known[i][1] == slot.count)
                             for i, slot in enumerate(slots)]

    @staticmethod
    def _starlink_card_number(image, index, area, selected):
        """
        Args:
            image: Screenshot, RGB
            index (int): Of the slot
            area (tuple): Of CARD_SMALL or CARD_BIG on it
            selected (bool): If it is the big one

        Returns:
            int: The count below the card, 0 or less if not readable
        """
        x1, y1, x2, y2 = area
        if selected:
            count = (x1 + 1, y2 + 5, x2 - 1, y2 + 20)
        else:
            count = (x1 - 4, y2 + 3, x2 + 6, y2 + 19)
        number = Digit(count, name=f'OCR_CARD_{index}').ocr_single_line(image)
        if (number <= 0 and not selected) or (selected and number in (0, 1)):
            # Single digits (e.g. '2' on slot 4) can touch the bright card border at y2+3 and read as '二',
            # and '11' on a selected card can clip one '1' inside `x1+1..x2-1`; retry with 3x white-text isolation.
            x1c, y1c = max(x1 - (3 if selected else 4), 0), max(y2 + 5, 0)
            x2c, y2c = min(x2 + (4 if selected else 6), image.shape[1]), min(y2 + 21, image.shape[0])
            crop = image[y1c:y2c, x1c:x2c]
            if crop.size:
                up = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
                _, mask = cv2.threshold(up.min(axis=2), 185, 255, cv2.THRESH_BINARY_INV)
                up_num = Digit((0, 0, up.shape[1], up.shape[0]), name=f'OCR_CARD_{index}_UP').ocr_single_line(
                    cv2.cvtColor(mask, cv2.COLOR_GRAY2RGB)
                )
                if number <= 0 or up_num >= 10:
                    number = up_num
        return number

    @staticmethod
    def card_choose(slots, card='cheapest', reserve=0, min_index=0, level=0):
        """
        Args:
            slots (list[CardSlot]): The column
            card (str | tuple[str, ...]): 'cheapest' for the weakest card with more than the reserve,
                'boss' for purple then gold (bossStartNum==1 pity cards),
                a family of FAMILIES, or a sequence of families in preference order.
                Never selects chromatic (`1000091`) or unknown cards.
            reserve (int): Cards of a kind to keep
            min_index (int): For `card='cheapest'` stepping up: the first slot to use. It stays in white / green / blue;
                with none of them from there on, the strongest one below, and never the cheapest again
            level (int): Of the kibo, for the first card of `card='cheapest'`, see START_CARDS. 0 if not known

        Returns:
            CardSlot | None: None if no card may be thrown
        """
        if isinstance(card, (tuple, list)):
            families = tuple(card)
            if not families or any(f not in FAMILIES for f in families):
                raise ValueError(f'Unknown card choice: {card}')
            # Strongest-first sequences (e.g. gold -> purple -> blue) also prefer the stronger card inside a colour
            ordered = tuple(reversed(slots)) if _is_strongest_first(families) else slots
            for fam in families:
                for slot in ordered:
                    if slot.family == fam and slot.count > reserve:
                        return slot
            return None
        if card == 'boss':
            for fam in ('purple', 'gold'):
                for slot in slots:
                    if slot.family == fam and slot.count > reserve:
                        return slot
            return None
        if card != 'cheapest' and card not in FAMILIES:
            raise ValueError(f'Unknown card choice: {card}')
        if card == 'cheapest' and (min_index > 0 or level > 0):
            usable = [slot for slot in slots if slot.family in NON_BOSS_FAMILIES and slot.count > reserve]
            if usable:
                min_index = min_index or KiboCatchUI.card_start(usable, level)
                return next((slot for slot in usable if slot.index >= min_index), usable[-1])
        for slot in slots:
            if slot.family not in FAMILIES or (card != 'cheapest' and slot.family != card):
                continue
            if slot.count > reserve:
                return slot
        return None

    @staticmethod
    def card_start(slots, level):
        """
        Args:
            slots (list[CardSlot]): The cards that may be used, weakest first, at least one
            level (int): Of the kibo

        Returns:
            int: Index of the first card to try, see START_CARDS. The strongest one if there is none of that colour
        """
        for start, family, stronger in START_CARDS:
            if level >= start:
                same = [slot.index for slot in slots if slot.family == family] or [slots[-1].index]
                return same[-1 if stronger else 0]
        return 0

    def card_is_strongest(self, slot, reserve):
        """
        Args:
            slot (CardSlot): The card selected
            reserve (int): Cards of a kind to keep

        Returns:
            bool: If `card='cheapest'` has no card to step up to from here
        """
        return self._card_slots is not None and not any(
            s.index > slot.index and s.family in NON_BOSS_FAMILIES and s.count > reserve for s in self._card_slots)

    def starlink_card_set(self, card='cheapest', reserve=0, skip_first_screenshot=True, min_index=0, level=0):
        """
        Select the card to throw, see card_choose().

        Returns:
            CardSlot | None: The card selected, None for a confirmed shortage

        Raises:
            _CardSelectionUnconfirmed: Selection timed out or the column could not be read

        Pages:
            in: star-link mode
        """
        logger.info(f'Star-link card: {card}, reserve {reserve}')
        timeout = Timer(9, count=16).start()
        scrolls = 0
        scroll_ups = 0
        reached_bottom = False
        still = 0
        used_up = False
        fallback_seen = False
        last_sig = None
        stable_sig = None
        stable_count = 0
        empty_confirm = Timer(1., count=1)
        unread_timer = Timer(2, count=3)
        clicked_want = None
        read_again = False
        best_first = _is_strongest_first(card)
        want_high = card == 'boss' or card in ('purple', 'gold') or (
            isinstance(card, (tuple, list)) and any(f in ('purple', 'gold') for f in card)
        )
        stock = self.kibo_card_stock()
        had_stock = stock.known

        def _stock_count(cur_stock, kind):
            count_fn = getattr(cur_stock, 'count', None)
            if callable(count_fn):
                return count_fn(kind)
            return (getattr(cur_stock, 'counts', None) or {}).get(kind.item, 0)

        def _has_cheaper_in_stock(cur_slots, more_than=0):
            # Re-entering star-link mode can open pre-scrolled at a previously selected high card (e.g. 3 slots
            # starting at purple/gold): cheaper cards the record counts may be above the first one that shows
            first = cur_slots[0]
            if first.kind is not None:
                cheaper = [c for c in CARDS if c.rarity_order < first.kind.rarity_order]
            else:
                top_fam_idx = FAMILIES.index(first.family) if first.family in FAMILIES else 0
                cheaper = [c for fam in FAMILIES[:top_fam_idx] for c in family_cards(fam)]
            return any(_stock_count(self.kibo_card_stock(), c) > more_than for c in cheaper)

        def _sync_stock(cur_slots, cur_sig):
            nonlocal stock
            stock = self.kibo_card_stock()
            if self._card_unread:
                # Which card the last one is was not told: nothing that does not show is 0 for sure
                self._last_slot_cards = stock.update_slots(cur_slots[:-1], known_zero_before=False)
            elif used_up:
                self._last_slot_cards = stock.update_slots(
                    cur_slots, known_zero_before=True, known_zero_after=len(cur_slots) < 5)
            elif len(cur_slots) < 5 and scrolls == 0 and not _has_cheaper_in_stock(cur_slots):
                # Entire column fits in the 5-slot viewport without scrolling: safe to zero unseen tiers
                self._last_slot_cards = stock.update_slots(cur_slots, known_zero_before=True)
            elif scrolls > 0 and cur_sig == last_sig and scroll_ups == 0:
                # Confirmed at the bottom of the column by an unchanged downward scroll: preserve above, zero below
                self._last_slot_cards = stock.update_slots(cur_slots, known_zero_before=False, known_zero_after=True)
            else:
                # Viewport may be truncated or pre-scrolled: do NOT zero unseen tiers above/below
                self._last_slot_cards = stock.update_slots(cur_slots, known_zero_before=False)

        def _scroll_column(cur_slots, down=True):
            cx = int(round(0.5 * (cur_slots[0].button.area[0] + cur_slots[0].button.area[2])))
            cx = max(48, min(cx, 84))
            y_start, y_end = (520, 180) if down else (180, 520)
            builder = TouchBuilder(self.device, contact=0)
            builder.down(cx, y_start).commit().wait(45)
            for step_i in range(1, 11):
                y_pos = int(round(y_start + (y_end - y_start) * step_i / 10.0))
                builder.move(cx, y_pos).commit().wait(20)
            builder.wait(80).up().commit().wait(240)
            builder.send()

        def _may_have_stronger_below(cur_slots, cur_want):
            if not best_first or reached_bottom or len(cur_slots) < 5 or scrolls >= 3:
                return False
            # Do not trust cached 0/<=reserve counts (newly acquired high cards may sit below the viewport),
            # and do not stop early on a bottom 'chromatic' label without a downward scroll confirming the bottom.
            bottom_fam = cur_slots[-1].family
            bottom_idx = FAMILIES.index(bottom_fam) if bottom_fam in FAMILIES else -1
            want_pos = card.index(cur_want.family)
            for fam in card[:want_pos]:
                fam_idx = FAMILIES.index(fam)
                if bottom_idx >= 0 and fam_idx < bottom_idx:
                    continue
                if fam_idx == bottom_idx and sum(s.family == fam for s in cur_slots) >= _FAMILY_SLOT_CAP.get(fam, 2):
                    continue
                return True
            if cur_want.index == len(cur_slots) - 1:
                fam_cards = family_cards(cur_want.family)
                if len(fam_cards) > 1 and sum(s.family == cur_want.family for s in cur_slots) < len(fam_cards):
                    return True
            return False

        for _ in self.loop(skip_first=skip_first_screenshot):
            self.starlink_look()
            if timeout.reached():
                logger.warning('Star-link card cannot be selected')
                raise _CardSelectionUnconfirmed
            slots = self.starlink_cards()
            # A hidden column or a missing selected ring is not a stock reading.
            # After scrolling, the previously selected card can be off the top or the bottom (0 selected visible);
            # allow 0 selected once scrolled so we can click another card, and ignore chromatic's count OCR noise
            # since chromatic (1000091) is never thrown.
            selected_n = sum(s.selected for s in slots)
            selected_ok = selected_n == 1 or (scrolls + scroll_ups > 0 and selected_n == 0 and len(slots) >= 2)
            if (not selected_ok
                    or any((s.family not in FAMILIES and s.family != 'chromatic')
                           or (s.family != 'chromatic' and s.count <= 0) for s in slots)):
                if self.is_in_main():
                    logger.warning('Star-link mode closed while the cards were read')
                    raise _CardSelectionUnconfirmed
                stable_sig = None
                stable_count = 0
                empty_confirm.clear()
                continue
            sig = tuple((s.family, 1 if s.family == 'chromatic' else s.count) for s in slots)
            full_sig = tuple((s.family, 1 if s.family == 'chromatic' else s.count, s.selected) for s in slots)
            if full_sig == stable_sig:
                stable_count += 1
            else:
                stable_sig = full_sig
                stable_count = 1
                empty_confirm.clear()
            # During Star-link fade-in or click/throw animations, 1-2 slots can briefly vanish (len < 5) or flash
            # a spurious colour. Require 2 identical frames before trusting a partial/anomalous or scrolled-off column.
            if (len(slots) < 5 or selected_n == 0 or any(s.family == 'chromatic' for s in slots)) and stable_count < 2:
                continue
            if card == 'cheapest' and clicked_want is None and not self._card_top_seen \
                    and _has_cheaper_in_stock(slots, more_than=reserve):
                # Opened scrolled down at the card selected last: the cheapest one that shows is not the cheapest.
                # Or a count that is out of date: 0 once two scrolls moved nothing and no card is above
                if scroll_ups and stable_count < 2:
                    continue
                still = still + 1 if scroll_ups and sig == last_sig else 0
                if still < 2 and scroll_ups < 4:
                    self._card_counts = None
                    last_sig, stable_sig, stable_count = sig, None, 0
                    scroll_ups += 1
                    timeout.reset()
                    _scroll_column(slots, down=False)
                    continue
                self._card_top_seen = True
                used_up = still >= 2 and not self._is_card_above(slots[0])
            known = self._card_counts
            self._card_counts_keep(slots)
            want = self.card_choose(slots, card=card, reserve=reserve, min_index=min_index, level=level)
            if card == 'cheapest' and want is not None and want.family not in NON_BOSS_FAMILIES \
                    and not all(row[2] for row in self._card_counts):
                # The cheap ones are used up by one reading only: a lost digit (24 read as 2) costs no purple card
                continue
            if clicked_want is not None and (
                want is None
                or (
                    (want.index, want.family) != clicked_want
                    and not (want.selected and want.family == clicked_want[1])
                )
            ):
                continue
            if scrolls > 0 and sig == last_sig and scroll_ups == 0:
                reached_bottom = True
            if best_first and self._card_unread and want is not None and clicked_want is None \
                    and not unread_timer.start().reached():
                # The last card is the best one, unless it is 幻彩的星结卡: a moment for its picture
                continue
            if want is not None and clicked_want is None and _may_have_stronger_below(slots, want):
                # Stronger cards (e.g. gold/purple or the ornate stronger card of the same colour) can sit below the
                # 5-slot viewport; do not settle for a weaker fallback before checking below
                fallback_seen = True
                self._card_counts = None
                _sync_stock(slots, sig)
                last_sig = sig
                scrolls += 1
                empty_confirm.clear()
                _scroll_column(slots, down=True)
                continue
            if want is None:
                # No shortage by one reading, and another part of the column after a scroll
                self._card_counts = None
                if want_high and not reached_bottom and len(slots) >= 5 and scrolls < 3 and sig != last_sig:
                    # Cheaper cards can push purple/gold below the 5-slot viewport; do not let the truncated
                    # viewport we just read suppress scrolling down to check higher tiers
                    from tasks.combat.boss_catch import boss_card_families
                    should_scroll = (
                        not had_stock
                        or bool(boss_card_families(card=card, stock_record=stock, reserve=reserve))
                        or all(s.family not in ('purple', 'gold') for s in slots)
                        or slots[-1].family in ('purple', 'gold')
                    )
                    if should_scroll:
                        _sync_stock(slots, sig)
                        last_sig = sig
                        scrolls += 1
                        empty_confirm.clear()
                        _scroll_column(slots, down=True)
                        continue
                if fallback_seen and scroll_ups < scrolls:
                    # Probed down and found only cards at/below reserve; scroll back up to the weaker fallback above
                    reached_bottom = True
                    _sync_stock(slots, sig)
                    last_sig = sig
                    scroll_ups += 1
                    empty_confirm.clear()
                    _scroll_column(slots, down=False)
                    continue
                if self._card_unread or not empty_confirm.start().reached():
                    # A last card without a known picture is no shortage
                    continue
                _sync_stock(slots, sig)
                stock.save()
                logger.warning(f'No {card} card with more than {reserve} left')
                return None
            empty_confirm.clear()
            if want.selected:
                if known and len(known) == len(slots) and not self._card_counts[want.index][2] and not read_again:
                    # Two numbers for one card, a digit is lost while the card grows or shrinks. The throws are
                    # counted from this one
                    read_again = True
                    continue
                self._card_slots = slots
                _sync_stock(slots, sig)
                stock.save()
                logger.info(f'Card selected: {want}')
                return want
            if self.get_interval_timer(want.button, interval=2).reached():
                self.device.click(want.button)
                self.interval_reset(want.button, interval=2)
                # The slot, not its count: a count misread in the frame of the click (7 read as 17 on the white
                # card, live 12-17) waited for that count until the selection timed out and ended the hunt
                clicked_want = (want.index, want.family)
        raise _CardSelectionUnconfirmed

    def starlink_card_count(self):
        """
        Returns:
            int | None: Cards left of the selected card, None if the column is not readable for a moment. That ends
                the catch, one bad look is not enough for it

        Pages:
            in: star-link mode
        """
        for _ in self.loop(skip_first=False, timeout=2):
            slots = self.starlink_cards()
            selected = [slot for slot in slots if slot.selected]
            if len(selected) != 1:
                continue
            if selected[0].family not in FAMILIES:
                if selected[0].kind is not None:
                    # The last card was used up, it is 幻彩的星结卡 now
                    return None
                continue
            if all(slot.count > 0 for slot in slots):
                self._card_counts_keep(slots)
            return selected[0].count
        return None

    """
    Aim and throw
    """

    def starlink_look(self):
        """
        For every frame while a kibo is caught. Nothing to do for a small one, see BossCatchMixin
        """

    def is_starlink_open(self):
        """
        Returns:
            bool: If this frame shows star-link mode, by the throw button or the selected card, and not the world HUD.
                Any press on the throw button needs it: the world HUD has the attack button there
        """
        return self.is_in_starlink() and not self.is_in_main()

    def aim_hud(self):
        """
        The HUD on this screenshot, on the next ones if this shows neither (an effect over the button and the cards):
        one unsure frame says nothing, and lifting the finger in star-link mode throws a card.

        Returns:
            str: 'starlink', 'world', '' if neither shows for a while
        """
        for _ in self.loop(timeout=(0.8, 1)):
            if self.is_starlink_open():
                return 'starlink'
            if self.is_in_main():
                return 'world'
        return ''

    def aim_hold(self):
        """
        Put the finger on the throw button, the camera then turns with the finger. Looks again right before: what was
        read before (the cards, 2 s) says nothing about now, and right after: she may be knocked out in between. The
        press attacks then, so the finger does not stay down for the wait of the first aim.

        Returns:
            AimHold | None: Down already, None if star-link mode is closed: without a press, or up again

        Pages:
            in: star-link mode, the throw button not held
        """
        self._aim_down_timer = None
        self.aim_knocked = False
        for _ in range(AIM_PRESSES):
            # Before the screenshot: without a time of its own the picture is at most this old
            shot = time.time()
            self.device.screenshot()
            if not self.is_starlink_open():
                shot = time.time()
                hud = self.aim_hud()
                if hud != 'starlink':
                    self.aim_knocked = hud == 'world'
                    logger.warning('Star-link mode is closed, no press')
                    return None
            # The throw button of the last match, it moves when riding a mount
            origin = THROW_POINT
            if self.appear(STARLINK_CHECK):
                x1, y1, x2, y2 = get_button(STARLINK_CHECK).button
                origin = ((x1 + x2) // 2, (y1 + y2) // 2)
            hold = AimHold(self.device, origin)
            shot = self.device.frame_time or shot
            logger.info(f'Star-link aim from {origin}, at most {(time.time() - shot) * 1000:.0f} ms after the frame')
            if hold.down(on=STARLINK_CHECK, off=MAIN_GOTO_MENU):
                break
            logger.warning('The video does not show the throw button, no press')
        else:
            self.device.screenshot()
            self.aim_knocked = self.aim_hud() == 'world'
            return None
        self._aim_down_timer = Timer(AIM_DOWN_SECONDS).start()
        self._aim_locked = False
        self.aim_frame('open')
        try:
            self.aim_screenshot()
        except AimStopped as e:
            self.aim_stop(hold, e)
            return None
        hold.settle()
        return hold

    def aim_frame(self, what):
        """
        Keep the frame of now, if frames are kept and there is room for one more of `what`, see AIM_FRAMES
        """
        frames = self.aim_frames
        if frames is not None and sum(row[0] == what for row in frames) < AIM_FRAMES[what]:
            frames.append((what, time.time(), self.device.image.copy()))

    def aim_frames_save(self, result, boss=False):
        """
        Write the frames of a star-link that ended without a card, for the question why: on 12-25 four in a row at a
        boss left nothing but their log lines, and so did 焰灵偶 on 12-26, its plate read from 4 m and gone or never
        under the crosshair in star-link mode. None of one that threw, or where no card was to be thrown (enough of the
        species, the house full, no card left).

        Args:
            result (str): Of catch()
            boss (bool): As for catch()
        """
        frames, self.aim_frames = self.aim_frames, None
        if frames is None or self.throws_log or result not in ('none', 'refused', 'card_unreadable'):
            return
        if not frames:
            # The mode did not open or closed before the aim
            frames = [('end', time.time(), self.device.image)]
        start = frames[0][1]
        folder = AIM_FRAMES_FOLDER[boss]
        files = [
            save_frame(image, folder, f'{number}_{what}_{(shot - start) * 1000:.0f}ms',
                       keep=AIM_FRAMES_KEEP, quick=True)
            for number, (what, shot, image) in enumerate(frames)
        ]
        logger.info(f'No card thrown, {sum(map(bool, files))} frames of the star-link in log/{folder}')

    def aim_check(self):
        """
        For every frame while the finger is down.

        Raises:
            AimStopped: If star-link mode is gone, or the finger was down for AIM_DOWN_SECONDS without a change of
                the rate
        """
        hud = self.aim_hud()
        if hud == 'world':
            raise AimStopped('star-link mode is closed', hud=hud)
        if not hud:
            raise AimStopped('neither star-link mode nor the world HUD shows', hud=hud)
        timer = self._aim_down_timer
        if timer is None:
            return
        locked = self.is_target_locked()
        if locked != self._aim_locked:
            self._aim_locked = locked
            self.aim_frame('lock' if locked else 'lost')
            timer.reset()
        elif timer.reached():
            raise AimStopped(f'nothing within {AIM_DOWN_SECONDS} s', hud=hud)

    def aim_screenshot(self):
        """
        Raises:
            AimStopped: See aim_check()
        """
        self.device.screenshot()
        self.starlink_look()
        self.aim_check()

    def aim_stop(self, hold, stopped):
        """
        End an aim without a throw.

        Args:
            hold (AimHold):
            stopped (AimStopped):
        """
        logger.info(f'Star-link aim stopped: {stopped}')
        if stopped.hud == 'world':
            self.aim_knocked = True
            hold.release()
        elif stopped.hud == 'starlink':
            self.aim_cancel(hold)
        else:
            # It may still be open with a kibo locked: up on the red X throws nothing
            hold.cancel_x()

    def aim_probe(self, hold, offset, settle=AIM_SETTLE):
        """
        Move the camera to a finger offset and look if a kibo is selected there, on a still camera: the rate
        shows a few hundred ms after the crosshair came near a kibo and fades a moment after it left.

        Returns:
            bool: If the rate of a kibo shows
        """
        hold.move(offset, wait=settle)
        self.aim_screenshot()
        return self.is_target_locked()

    def aim_find(self, hold, sweep=None, settle=AIM_SETTLE, move_wait=0):
        """
        Sweep the camera until a kibo is selected. The rate shows one or two screenshots after the crosshair passed
        the kibo, so the sweep stops there and steps back on a still camera until the selection holds.

        Returns:
            bool: If a kibo is selected, the finger where it is

        Pages:
            in: star-link mode, the throw button held
        """
        if sweep is None:
            sweep = aim_sweep()
        trail = []
        for offset in sweep:
            hold.move(offset, wait=move_wait)
            trail.append(offset)
            if len(trail) % 10 == 0 and hasattr(self.device, 'stuck_record_clear'):
                self.device.stuck_record_clear()
            self.aim_screenshot()
            if not self.is_target_locked():
                continue
            for back in [trail[-1]] + trail[-2:-4:-1]:
                if self.aim_probe(hold, back, settle=settle):
                    logger.info(f'Star-link selection at {back[0]:+d},{back[1]:+d}')
                    return True
        logger.info('No kibo selected')
        return False

    def aim_cancel(self, hold):
        """
        Lift the finger without throwing at a kibo: where none is selected, else on the red X.

        Pages:
            in: star-link mode, the throw button held
            out: star-link mode, the throw button not held
        """
        # It ends within four looks
        self._aim_down_timer = None
        try:
            for offset in AIM_CANCEL:
                if self.aim_probe(hold, offset):
                    continue
                if offset == (0, 0):
                    hold.cancel()
                else:
                    hold.release()
                return
        except AimStopped as e:
            self.aim_stop(hold, e)
            return
        logger.info('Star-link aim cancelled on the red X')
        hold.cancel_x()

    def aim_edge(self, hold, start, direction, step=AIM_STEP, reach=AIM_REACH, settle=AIM_SETTLE):
        """
        Go from a selected finger offset in one direction until the selection is lost.

        Args:
            hold (AimHold):
            start (tuple): Finger offset where the kibo is selected
            direction (tuple): (1, 0), (-1, 0), (0, 1) or (0, -1)

        Returns:
            tuple | None: The last offset still selected, None if the selection did not end within `reach`
        """
        last = start
        for k in range(1, reach // step + 1):
            offset = (start[0] + direction[0] * step * k, start[1] + direction[1] * step * k)
            if not self.aim_probe(hold, offset, settle=settle):
                return last
            last = offset
        return None

    def aim_centre(self, hold, step=AIM_STEP, reach=AIM_REACH, settle=AIM_SETTLE):
        """
        Put the crosshair in the middle of the selection: the camera directions in which a kibo stays selected
        are a disc around the direction of the kibo, its middle is found edge to edge, across then up and down.
        Each edge is approached from inside, so the delay of the rate shifts both edges alike.

        Returns:
            bool: If the kibo is selected in the middle

        Pages:
            in: star-link mode, the throw button held, a kibo selected
            out: star-link mode, the throw button held, the crosshair in the middle of the selection
        """
        x, y = hold.offset
        middle = []
        for axis in (0, 1):
            ends = []
            for sign in (1, -1):
                start = (x, y)
                if not self.aim_probe(hold, start, settle=settle):
                    logger.info(f'Star-link selection lost at {x:+d},{y:+d}')
                    return False
                direction = (sign, 0) if axis == 0 else (0, sign)
                ends.append(self.aim_edge(hold, start, direction, step=step, reach=reach, settle=settle))
            if ends[0] is not None and ends[1] is not None:
                value = int(round((ends[0][axis] + ends[1][axis]) / 2))
                if axis == 0:
                    x = value
                else:
                    y = value
            middle.append(ends)
        logger.info(f'Star-link selection edges {middle}, middle {x:+d},{y:+d}')
        return self.aim_probe(hold, (x, y), settle=settle)

    def aim_plate(self, hold, steps=8, start=None, offset=(0, 0)):
        """
        Put the crosshair on the body of a kibo by its name plate: find the plate nearest to the crosshair (or to
        `start`), turn the camera by the distance from the crosshair to the body under the plate, look again,
        until it is on the body. The plate follows a walking kibo, so each look aims anew.

        Args:
            hold (AimHold):
            steps (int): Looks at most
            start (tuple): Screen point to take the nearest plate to, the crosshair if None
            offset (tuple): Screen px from the body point to aim at, see AIM_PATTERN

        Returns:
            bool: If the crosshair is on the body

        Pages:
            in: star-link mode, the throw button held
        """
        # Where the plate of the kibo is expected on the next look: after a turn of the camera the scene moves by
        # the turn, so the same kibo is looked for where it was minus that shift, not where it was
        expect = start if start is not None else CROSSHAIR
        tracking = False
        on = 0
        # How far off the crosshair each look had it, and the finger
        looks = []
        for _ in range(steps):
            self.aim_screenshot()
            self.aim_frame('plate')
            # With the icon or, of a species never caught, without. No enemy with an HP bar
            plates = guard_plates(self.device.image)
            if not plates:
                logger.info(f'No kibo plate, looks before: {looks}, finger {hold.offset}')
                return False
            plate = min(plates, key=lambda p: p.distance(expect))
            if tracking and plate.distance(expect) > AIM_SAME:
                logger.info(f'Kibo plate lost, nearest {plate} to {expect}, looks before: {looks}')
                return False
            tracking = True
            body = plate.body
            ex, ey = body[0] + offset[0] - CROSSHAIR[0], body[1] + offset[1] - CROSSHAIR[1]
            looks.append(((ex, ey), hold.offset))
            if abs(ex) <= AIM_ON and abs(ey) <= AIM_ON:
                # Two fresh looks in a row on the kibo, the second one after the camera settled
                on += 1
                self.aim_error = (ex, ey) if (ex, ey) != (0, 0) else (1, 0)
                if on >= 2:
                    self.aim_last = (plate.icon, offset)
                    logger.info(f'Crosshair on the kibo of {plate}, offset {offset}')
                    return True
                expect = body
                continue
            on = 0
            # A little less than the error, the camera settles within 0.4 s and a walking kibo moves meanwhile
            x, y = hold.offset
            move = (int(round(ex / AIM_GAIN * 0.9)), int(round(ey / AIM_GAIN_Y * 0.9)))
            hold.move((x + move[0], y + move[1]), wait=400)
            expect = (body[0] - move[0] * AIM_GAIN, body[1] - move[1] * AIM_GAIN_Y)
        logger.info(f'Crosshair not on the kibo within the looks: {looks}')
        return False

    def aim_nudge(self, hold):
        """
        Small finger moves around where the crosshair is: the aim assist of the game (准心吸附, mobile strength 3,
        capture within ~127 px on 1280x720, minInput 0.02) pulls the crosshair onto a kibo only while there is input.
        Stops at the first frame that shows the rate of a kibo.

        Returns:
            bool: If a kibo is locked (its rate shows)

        Pages:
            in: star-link mode, the throw button held
        """
        x, y = hold.offset
        for dx, dy in AIM_NUDGE:
            hold.move((x + dx, y + dy), wait=AIM_NUDGE_WAIT)
            self.aim_screenshot()
            if self.is_target_locked():
                logger.info(f'Star-link lock by the assist at {x + dx:+d},{y + dy:+d}')
                return True
        return False

    def aim_lock_still(self, hold):
        """
        Hold the finger still until the camera settles, the throw goes on a lock that holds: on 12-02 three releases
        on held 100 % locks were three catches, the misses since were releases on a sweep or at 15-20 m.

        Returns:
            bool: If the rate still shows after the settle
        """
        hold.move(hold.offset, wait=AIM_SETTLE)
        self.aim_screenshot()
        return self.is_target_locked()

    def starlink_aim(
        self,
        sweep=None,
        centre=False,
        offset=(0, 0),
        use_plates=True,
        move_wait=0,
        min_rate=0.,
        adsorb=False,
        goal=None,
        quick=False,
        go_on=False,
    ):
        """
        Hold the throw button and release on a held lock (the rate of a kibo showing on a still camera), in this
        order: a kibo locked at once (the approach put it ahead), a lock the aim assist pulls on with small finger
        moves, the crosshair onto the body under a plate in sight (when `use_plates=True`), a sweep of the camera.
        Without a lock the finger is released where it went down, a throw at nothing is refunded.

        Args:
            sweep: Finger offsets to go through, see aim_sweep() / boss_aim_sweep() / wild_fly_sweep()
            centre (bool): Search the middle of the selection when the sweep found one (the search lost walking
                kibo, off by default)
            offset (tuple): Screen px from the body point under a plate, see AIM_PATTERN
            use_plates (bool): False for plate-less targets (WorldBoss / elites / behaviorType=2 kibos)
            move_wait (int): ms pause per sweep step (e.g. 40 for aerial sweeps)
            adsorb (bool): Give the aim assist ~1 s of small finger moves on the lock and release moving
            min_rate (float): If > 0 and the rate is lower, cancel without throwing and set `self.aim_low_rate = True`
                so the caller can step up to a stronger non-boss card. A rate that could not be read is no low one,
                the card in hand is thrown
            goal (int): If the lock panel shows this many star-link catches of the species or more, cancel without
                throwing and set `self.aim_full = True`; None to throw at any species
            quick (bool): No sweep, unless an HP bar is in sight. After a hit: a kibo that broke free fights her, and
                star-link mode does not open again in a fight. Without one the sweep ended with nothing in 31 of 54
                cases, 36 s after the hit; the look round of the world HUD finds the next kibo by its plate
            go_on (bool): A lock that turns out to be none does not end the aim, the rest of the sweep follows, unless
                AIM_DOWN_SECONDS are over by then: locks that come and go at a bright sky start aim_check() anew each.
                For a boss: out of star-link mode and in again takes 6 to 10 s, and it hits her meanwhile

        Returns:
            bool: If thrown at a kibo

        Pages:
            in: star-link mode, the throw button not held
            out: star-link mode, the card thrown or the aim cancelled
        """
        thrown = False
        stopped = None
        self.aim_last = None
        self.aim_error = None
        self.aim_rate = 0.
        self.aim_how = ''
        self.aim_low_rate = False
        self.aim_progress = None
        self.aim_full = False
        self.aim_offset = (0, 0)
        if go_on:
            # Gone through once, over all locks of this aim
            sweep = iter(aim_sweep() if sweep is None else sweep)
        go_on_timer = Timer(AIM_DOWN_SECONDS).start()
        hold = self.aim_hold()
        if hold is None:
            return False
        try:
            retry_offset = (offset[0] // 2, offset[1] // 2) if offset != (0, 0) else None
            if retry_offset and self.aim_probe(hold, retry_offset):
                self.aim_how = 'ahead+offset'
            elif self.aim_lock_still(hold):
                self.aim_how = 'ahead'
            elif self.aim_nudge(hold) and self.aim_lock_still(hold):
                self.aim_how = 'assist'
            elif use_plates and self.aim_plate(hold, offset=offset) and self.aim_lock_still(hold):
                self.aim_how = 'plate'
            elif quick and not enemy_bars(self.device.image):
                logger.info('Nothing under the crosshair and no HP bar in sight after the hit, no sweep')
            elif self.aim_find(hold, sweep, **({'move_wait': move_wait} if move_wait else {})):
                found_offset = hold.offset
                if not use_plates or offset == (0, 0):
                    # aim_find() already confirmed a settled lock via aim_probe(AIM_SETTLE); release at once
                    # before a hovering or walking kibo drifts out of the crosshair during a redundant 2nd settle
                    self.aim_how = 'sweep'
                elif use_plates and self.aim_plate(hold, offset=offset) and self.aim_lock_still(hold):
                    self.aim_how = 'sweep+plate'
                elif centre and self.aim_centre(hold):
                    self.aim_how = 'sweep+centre'
                else:
                    if hold.offset != found_offset:
                        hold.move(found_offset, wait=AIM_SETTLE)
                    if self.aim_lock_still(hold):
                        self.aim_how = 'sweep'
            if self.aim_how and adsorb:
                hold.jitter()
                self.aim_screenshot()
            while self.aim_how:
                # Where any rate will do it is for the log, and a kibo in the air drifts out of the crosshair
                rate = self.aim_rate_read(RATE_LOOKS if min_rate > 0 else 2)
                self.aim_rate = rate or 0.
                has_bonus = bool(hasattr(self, 'device') and self.appear(LOCK_BONUS))
                # Reject bright-sky / glare false positives where neither OCR rate nor LOCK_BONUS confirms a target
                if self.aim_rate > 0 or has_bonus:
                    self.aim_progress = self.starlink_progress()
                    if goal is not None and self.aim_progress is not None and self.aim_progress >= goal:
                        logger.info(f'Star-link catches {self.aim_progress}/{LIMIT}, goal {goal} reached, card kept')
                        self.aim_full = True
                    elif rate is not None and rate < min_rate:
                        logger.info(
                            f'Star-link rate {self.aim_rate:.1f}% < {min_rate:.0f}% on current card, '
                            f'cancelling to step up card tier'
                        )
                        self.aim_low_rate = True
                    else:
                        self.aim_offset = hold.offset
                        thrown = True
                    break
                logger.info(
                    f'Star-link lock without a rate and its bonus rows ({self.aim_how}) '
                    f'at {hold.offset[0]:+d},{hold.offset[1]:+d}, no throw'
                )
                go_on = go_on and not go_on_timer.reached()
                self.aim_how = 'sweep' if go_on and self.aim_find(hold, sweep) else ''
        except AimStopped as e:
            stopped = e
            self.aim_how = ''
        finally:
            if thrown and adsorb:
                hold.release_moving()
            elif thrown:
                hold.release()
            elif stopped is not None:
                self.aim_stop(hold, stopped)
            else:
                self.aim_cancel(hold)
        self.aim_frame('end')
        if thrown:
            logger.info(f'Star-link throw ({self.aim_how}) at {hold.offset[0]:+d},{hold.offset[1]:+d}, '
                        f'rate {self.aim_rate}%')
        return thrown

    def aim_rate_read(self, looks=RATE_LOOKS):
        """
        The rate of the kibo that is locked, read again while its number does not show: it fades and comes back within
        the lock (live 12-25 07:38, noted as 0.0 for a kibo at 61.5 %). A 0.0 is one if two frames say so with the bonus
        rows beside it: a weak card on a strong kibo.

        Args:
            looks (int): Frames at most while the bonus rows show, without them it is RATE_UNSURE

        Returns:
            float | None: In percent, None if it was not read or the lock is gone

        Pages:
            in: star-link mode, the throw button held
        """
        zero, sure, unsure = False, 0, 0
        while True:
            rate = self.starlink_rate_shown()
            if rate:
                return rate
            if self.appear(LOCK_BONUS):
                sure += 1
                if rate is None:
                    zero = False
                elif zero:
                    return rate
                else:
                    zero = True
                if sure >= max(looks, 2):
                    logger.info(f'Star-link rate not read on {sure} frames')
                    return None
            else:
                zero = False
                unsure += 1
                self.aim_frame('unsure')
                if unsure >= RATE_UNSURE:
                    return None
            self.aim_screenshot()

    def _level_camera_pitch(self):
        """
        Gently pitch camera downward toward the horizon after high-elevation aerial throws (`dy <= -25`),
        so bright blue sky behind top-left `MAIN_GOTO_MENU` never hides `page_main`.
        """
        if not hasattr(self, 'device') or not hasattr(self.device, 'touch'):
            return
        builder = TouchBuilder(self.device, contact=2)
        builder.down(640, 260).commit().wait(30)
        for y in (300, 340, 380, 420):
            builder.move(640, y).commit().wait(20)
        builder.wait(60).up().commit()
        builder.send()

    """
    Result
    """

    def is_get_pet(self):
        return self.appear(GET_PET_CHECK)

    def handle_get_pet(self, interval=3):
        """
        The showcase of a kibo just caught: remember which kibo, close it.

        Returns:
            bool: If handled
        """
        if not self.is_get_pet():
            return False
        if self.caught_kibo is None:
            self.caught_kibo, self.caught_name, new = read_name(OCR_GET_PET_NAME, self.device.image)
            if self.caught_kibo is None:
                logger.warning(f'Unknown kibo caught: {self.caught_name!r}')
            elif new:
                # Never had one before, 异色 or not: its first catch, whatever was written down
                self.caught_count = 1
            logger.attr('KiboCaught', self.caught_kibo)
        # Tap the blank area at the bottom, 一键放生 of the button row above must never be hit.
        # Do not gate on template matching GET_PET_CLOSE: translucent "点击空白区域关闭" can be washed
        # out by bright new-species showcase backgrounds, causing an infinite wait until GameStuckError.
        timer = self.get_interval_timer(GET_PET_CLOSE, interval=interval)
        if timer.reached():
            self.device.click(GET_PET_CLOSE)
            timer.reset()
        return True

    def handle_catch_notice(self):
        """
        The notice of a catch on the world HUD, for a kibo whose species was caught before.

        Returns:
            bool: If the notice shows
        """
        if not self.appear(CATCH_NOTICE):
            return False
        if self.caught_kibo is None:
            from module.base.base import get_button
            btn = get_button(CATCH_NOTICE)
            bx1, by1, _, _ = btn.button
            dx, dy = bx1 - 55, by1 - 444

            def moved(x1, y1, x2, y2):
                return max(0, x1 + dx), max(0, y1 + dy), min(1280, x2 + dx), min(720, y2 + dy)
            kibo, name, _ = read_name(Ocr(moved(110, 382, 350, 410), name='OCR_CATCH_NOTICE_NAME'), self.device.image)
            if kibo is None:
                # The name is drawn a moment after the notice, and that glows at first: 'e' for 水岩灵, twice within
                # 0.3 s (live 12-25 10:55). Only the name of a kibo is one
                if name:
                    logger.info(f'Not the name of a kibo: {name!r}')
                return True
            self.caught_name, self.caught_notice, self.caught_kibo = name, True, kibo
            count, _, total = DigitCounter(moved(*CATCH_NOTICE_COUNT),
                                           name='OCR_CATCH_NOTICE_COUNT').ocr_single_line(self.device.image)
            self.caught_count = count if total == LIMIT and 0 < count <= LIMIT else None
            logger.attr('KiboCaught', kibo)
        return True

    def catch_notice_name(self):
        """
        The name on a notice without the line 奇波星结进度, for a catch that is known. That line is missing for a
        species with all catches done (live 12-25 07:34, 普隆), and after the showcase of a special kibo (12-25 01:20,
        黑白无安: caught, and not written down).

        Returns:
            bool: If it names a kibo

        Pages:
            in: page_main
        """
        image = self.device.image
        if any(image[y1:y2, x1:x2].min(axis=2).mean() < NOTICE_BAR_WHITE for x1, y1, x2, y2 in NOTICE_BAR):
            return False
        kibo, name, _ = read_name(OCR_CATCH_NOTICE_NAME, image)
        if kibo is None:
            return False
        # The name of a showcase before it stays: a special kibo has it there only
        self.caught_name, self.caught_notice = self.caught_name or name, not self.caught_name
        self.caught_kibo = kibo
        logger.attr('KiboCaught', kibo)
        return True

    @staticmethod
    def is_hit_caught(row, panel, rate, same_card):
        """
        If a card that was used up caught its kibo, told by the next lock. The game tells it only after star-link mode
        is closed, and in a pack the next kibo is thrown at before that: 94 cards used up from 12-07 to 12-25 were 24
        catches in the books, their rates add up to 60.

        Args:
            row (dict): The throw, of throws_log
            panel (int | None): Star-link catches of the species locked now. None if not shown: a species never caught
                has no number at all (live 12-25 07:39, 磐甲兽 beside 普隆 with 5/5)
            rate (float): Of this lock, 0 if not read
            same_card (bool): If the same kind of card is selected

        Returns:
            bool | None: None if this lock does not tell: another species, or a rate too low to go by
        """
        before = row['panel']
        if (before is None) != (panel is None):
            # Another species
            return None
        if before is not None and min(before, panel) < LIMIT:
            return {before: False, before + 1: True}.get(panel)
        if same_card and row['rate'] > 0 and rate > 0:
            if rate > row['rate'] * RATE_RISE:
                return False
            # Without a number on both sides it may be two species: caught, the first one would have a number now
            return True if before is not None and row['rate'] >= RATE_TELLS else None
        return None

    @staticmethod
    def _hit_close(row, caught):
        """
        Args:
            row (dict): A throw that used its card up
            caught (bool | None): None if nothing told it: 'likely' if it was thrown at 50 % or more
        """
        if caught is None:
            row['result'] = 'likely' if row['rate'] >= 50 else 'hit_failed'
        else:
            row['result'] = 'caught' if caught else 'hit_failed'
        logger.info(f'Star-link hit at {row["rate"]}%, {row["panel"]}/{LIMIT} before: {row["result"]}')

    def _throws_with(self, *results):
        return [row for row in self.throws_log if row['result'] in results]

    def _catches_close(self, open_hit):
        """
        Star-link mode is closed and something was caught. The notice in sight is the one of the first catch, the others
        follow seconds later.

        Args:
            open_hit (dict | None): The last throw, if nothing told what became of the kibo
        """
        if not self._throws_with('caught'):
            used = self._throws_with('hit_failed', 'unknown') or self.throws_log
            (self._throws_with('likely') or used[-1:])[0]['result'] = 'caught'
        if open_hit is not None and open_hit['result'] != 'caught':
            self._hit_close(open_hit, None)
        self.caught_times = max(len(self._throws_with('caught', 'likely')), 1)

    def _is_one_species(self):
        """
        Returns:
            bool: If the numbers of all cards that hit fit one species: each shown, and the same as before or one more
        """
        panels = [row['panel'] for row in self.throws_log if row['result'] != 'miss_refunded']
        return None not in panels and all(b - a in (0, 1) for a, b in zip(panels, panels[1:]))

    def _catch_record_add(self, panel=True):
        """
        Write the sure catches of the last catch() down for the species of the first one, the only name that is read.
        One too few is set right by the lock panel of the next one, for one too many nobody goes there again.

        The number of a lock counts for that name only if all cards that hit were thrown at one species. Else it is one
        more than before, and never the last one: that needs a number that was read. Live 12-25 07:41, a first 磐甲兽
        was written down as 5 of 5, the number of the 普隆 beside it. The notice has the name and the number after the
        first catch in one place: where it was read, it is the number to go by.

        Args:
            panel (bool): False if no name was read and `caught_kibo` is only the most likely one: the number of a lock
                may be the one of another kibo
        """
        record = self.kibo_catch_record()
        rows = self._throws_with('caught', 'likely')
        noted = self.caught_count
        count = noted
        if count is None and panel and rows and rows[0]['result'] == 'caught' and self._is_one_species():
            count = rows[0]['panel']
        if count is None:
            record.caught(self.caught_kibo)
        else:
            # The number on the notice is the one after the first catch of this species. What was caught before that is
            # another one
            first = next((i + 1 for i, row in enumerate(rows) if noted and (row['panel'] or 0) == noted - 1), 0)
            for row in rows[first:]:
                # Another number is another species, its own is set right at its next lock
                count += int(row['result'] == 'caught' and row['panel'] == count)
            # A 5 stays open for its codex page: that was one look at a notice
            if noted:
                record.set(self.caught_kibo, noted, sure=noted < LIMIT)
            record.set(self.caught_kibo, count)
        record.save()
        self.kibo_codex_add(self.caught_kibo)
        logger.attr('KiboProgress', f'{self.caught_kibo} {record.count(self.caught_kibo)}/{LIMIT}')

    def is_toast_bar(self):
        """
        Returns:
            bool: If the bar of a toast may be there, a look at the text costs 0.1 to 1 s
        """
        bar, *around = (np.array([self.device.image[y1:y2, x1:x2].mean() for x1, x2 in TOAST_COLUMNS])
                        for y1, y2 in TOAST_ROWS)
        around = np.mean(around, axis=0)
        return float(np.median(around)) < TOAST_DARK or float(np.median(bar / np.maximum(around, 1))) < TOAST_BAR

    def kibo_box_full_record(self):
        """
        Returns:
            KiboBoxFull: If the house is full, as far as is known
        """
        return KiboBoxFull.for_config(self.config)

    def is_kibo_box_full_toast(self):
        """
        Check the top-center toast band for "奇波小屋已满" / "整理奇波小屋": star-link does not open, or a card was
        let go.

        Returns:
            bool: True if a kibo box full toast is visible
        """
        image = getattr(getattr(self, 'device', None), 'image', None)
        if image is None:
            return False
        results = Ocr(OCR_STARLINK_TOAST_AREA, name='OCR_STARLINK_TOAST').detect_and_ocr(image)
        text = ''.join(r.ocr_text.replace(' ', '') for r in results)
        if has_any_word(text, *BOX_FULL_KEYWORDS) and not has_any_word(text, *BOX_MAIL_KEYWORDS):
            logger.warning(f'奇波小屋已满，停止星结（不会自动放生）: {text}')
            return True
        return False

    @while_catching
    def catch(
        self,
        card='cheapest',
        reserve=0,
        throws=8,
        skip_first_screenshot=True,
        boss=False,
        stop_on_escape=False,
        sweep=None,
        use_plates=None,
        card_min_index=0,
        step_up=True,
        goal=None,
        min_rate=0.,
        level=0,
        throws_more=0,
        keep_room=True,
    ):
        """
        Catch the kibo in front of the player.

        Args:
            card (str | tuple[str, ...]): 'cheapest', 'boss', or card family, see card_choose()
            reserve (int): Cards of a kind to keep
            throws (int): Throws at a kibo before giving up
            throws_more (int): So many on top while the rate is RATE_TELLS or more. Each card that breaks free raises
                it, 1.14 to 1.2 times with the stronger blue one, the next kibo starts from the bottom again
            boss (bool): True for plate-less open-world boss/elite catching (`boss_aim_sweep`, `use_plates=False`)
            step_up (bool): False to keep the card that `card` selects even when its rate is low. With
                'cheapest' a rate under WILD_MIN_RATE otherwise moves up to a stronger white / green / blue card, the
                strongest of them is thrown at any rate
            card_min_index (int): Slot of the first card with 'cheapest', `last_card_min_index` of a catch before
            level (int): Of the kibo, 0 if not known: with 'cheapest' and `step_up` the first card is by START_CARDS
            min_rate (float): >0 to throw only at this rate or more, percent, else end with 'low_rate'
            stop_on_escape (bool): True to exit star-link back to `page_main` with `'escaped'` immediately when a
                card hits and breaks free (`hit_failed`), so the caller can re-check boss HP and shiny guard
            goal (int): Star-link catches of the species wanted: no card goes on a kibo whose lock panel shows that
                many already. None for a farm target or a special kibo, any number is wanted
            keep_room (bool): If the last places of the house are kept from this one, see kibo_room_kept(): then a card
                only goes on a kibo whose lock panel shows no star-link catch, and none on any while only the last
                place is left. False for a special kibo

        Returns:
            str: 'caught', also if a throw after it was not: `caught_times` tells how many;
                'escaped' if `stop_on_escape=True` and a hit card broke free;
                'none' if no kibo came under the crosshair;
                'low_rate' if the rate is below `min_rate`, nothing was thrown;
                'missed' if every throw missed;
                'full' if the species already has `goal` catches, no card thrown at it;
                'no_card' if no card is left above the reserve;
                'card_unreadable' if the selected card could not be verified;
                'box_full' if the 奇波小屋 is full. Told by the toast 奇波小屋已满 after a release or instead of
                    star-link mode, no card is used and that throw is not in `throws_log`; at once and without
                    star-link mode while the house is known to be full, see KiboBoxFull, or while its last place is
                    kept from this kibo. Without a `goal` also if the last places are kept for others than it;
                'refused' if star-link mode does not open, e.g. in a fight

        Pages:
            in: page_main, a wild kibo or weakened boss in front of the player within ~25 m
            out: page_main
        """
        logger.hr('Kibo catch', level=2)
        self.caught_kibo = None
        self.caught_name = ''
        self.caught_notice = False
        self.caught_count = None
        self.kibo_seen = False
        self.throws_log = []
        self.aim_frames = [] if boss or self.kibo_sighted else None
        self.caught_times = 1
        box = self.kibo_box_full_record()
        if box.full and box.is_recent():
            logger.warning('奇波小屋满了，不星结 / The kibo house is full, no star-link')
            return 'box_full'
        kept = keep_room and kibo_room_kept(self.config)
        if kept and kibo_room_special(self.config):
            logger.info(LAST_ROOM_TEXT)
            return 'box_full'
        if kept:
            logger.info('奇波小屋剩下的空位留给特殊奇波，只抓没星结过的种类 / '
                        'The last places are kept for special kibo, only a first catch gets a card')
        result = None
        knocked = False
        thrown = 0
        card_checked = False
        # Cards may have been picked up since the last catch
        self._card_counts = self._card_slots = None
        self._card_top_seen = False
        card_count = None
        thrown_card = None
        # The last throw, while it used its card up and nothing told what became of the kibo; and its card
        open_hit = hit_slot = None
        card_min_index = max(0, int(card_min_index or 0))
        card_slot_index = card_min_index
        card_can_upgrade = (not boss and card == 'cheapest' and step_up)
        card_upgrades = 0
        high_pitch = False
        pitch_leveled = False
        sidesteps = 0
        consec_refund = 0
        wait_settle = False
        stock_synced = False
        # The star-link button tapped this long without star-link mode opening: refused, e.g. in a fight. The
        # button is tapped every 3 s, so three times at a boss, and once more where she steps back in between
        refuse_timer = Timer(8, count=3) if boss else Timer(11, count=4)
        ignored_timer = Timer(IGNORED_SECONDS, count=2)
        shut = StarlinkShut()
        toast_timer = Timer(1, count=1)
        toast_read = False
        # After a hit the star-link plays 6 s or more with the rate gone for a while, a kibo caught before
        # ends on the StarLink banner without a showcase; after a miss the plain crosshair stays
        miss_timer = Timer(8, count=16)
        # A kibo still selected this long after the throw was missed: the star-link of a hit hides the rate
        # at once, the kibo of a miss stays in the crosshair
        throw_timer = Timer(3, count=6)
        # Minimum wall-clock time after a throw before a reduced card count is trusted as consumed rather than
        # an in-flight miss waiting to refund (long-arc misses take ~4-5 s to return; captures take ~6 s).
        # count=0 because miss_timer / throw_timer already enforce frame counts while this timer elapses.
        settle_timer = Timer(7, count=0)
        release_timer = Timer(TOAST_SECONDS, count=0)
        # Back on the world HUD after a throw, the notice of the catch follows the StarLink banner
        notice_timer = Timer(6, count=12)
        # Bound waiting on an interrupted transition when exiting with a known result (e.g. boss knockback)
        exit_timer = Timer(8, count=16)
        # A last throw that hit can end on the StarLink banner and the catch notice after the card column read
        # "not caught" (live 12-20: 浮蝶 counted missed, its notice on the HUD 3 s later)
        late_timer = Timer(4, count=8)
        # The notice is drawn line by line, its name last, up to 3 s after the HUD is back (live 12-25). 6 of 12 catches
        # of 12-22 to 12-24 ended without a name and were not counted for their species
        name_timer = Timer(5, count=8)
        opened = False
        for _ in self.loop(skip_first=skip_first_screenshot):
            self.starlink_look()
            if result not in (None, 'caught') and self._throws_with('caught'):
                # One of the throws before was a catch, whatever ended it. A lack of cards shows again at the next one
                result = 'caught'
            if result is not None and self.is_in_main():
                if result == 'caught' and self.caught_kibo is None:
                    if not self.handle_catch_notice():
                        self.catch_notice_name()
                    if self.caught_kibo is None:
                        # Looked at while the notice is up: a kibo APC does not know costs these seconds
                        name_timer.start()
                        if not name_timer.reached():
                            continue
                        logger.warning(f'Caught, and no name was read: {self.caught_name!r}')
                if result == 'missed' and thrown:
                    if self.handle_catch_notice() or self.appear(STARLINK_SUCCESS):
                        # The StarLink banner of the world HUD too (live 12-21: 14 of 18 catches read as missed)
                        logger.info('Star-link catch notice after the throws ended')
                        result = 'caught'
                        if self.caught_kibo is None:
                            continue
                        break
                    late_timer.start()
                    if not late_timer.reached():
                        continue
                break
            if self.handle_get_pet():
                result = 'caught'
                continue
            if thrown and result in (None, 'missed') and self.appear(STARLINK_SUCCESS):
                logger.info('Star-link success')
                result = 'caught'
                continue
            if thrown and result in (None, 'missed') and self.handle_catch_notice():
                result = 'caught'
                continue
            if self.is_in_main():
                if result is not None:
                    break
                if thrown:
                    # Star-link mode closes by itself after a catch
                    if self.handle_catch_notice():
                        result = 'caught'
                        break
                    notice_timer.start()
                    if notice_timer.reached():
                        logger.warning('Star-link mode closed without a catch')
                        result = 'missed'
                        knocked = True
                        break
                    continue
                if refuse_timer.started():
                    self.starlink_shut_look(shut)
                    if not toast_read and (not toast_timer.started() or toast_timer.reached()):
                        if self.is_kibo_box_full_toast():
                            result = 'box_full'
                            break
                        toast_timer.reset()
                        if not refuse_timer.reached():
                            # That took up to a second: the mode may be open, a click needs a new picture
                            toast_read = True
                            continue
                    toast_read = False
                    if refuse_timer.reached():
                        if self.is_kibo_box_full_toast():
                            result = 'box_full'
                            break
                        logger.warning(f'Star-link mode does not open: {shut}')
                        self.starlink_shut_keep(shut)
                        result = 'refused'
                        break
                    if not boss and ignored_timer.started() and ignored_timer.reached():
                        ignored_timer.clear()
                        self.starlink_tap_ignored(shut)
                        # On a mount no step helps, and a weakened boss is not left
                        if RIDING not in shut.signs and self.starlink_shut_step():
                            # The next tap comes before anything hits her again
                            toast_timer.reset()
                            continue
                if self.handle_starlink_enter():
                    refuse_timer.start()
                    ignored_timer.reset()
                    toast_timer.clear()
                continue
            notice_timer.clear()
            if not self.is_in_starlink():
                # The star-link playing over the HUD, a popup, or knocked out of star-link mode
                if self.ui_additional():
                    continue
                if result is not None:
                    if high_pitch and not pitch_leveled:
                        # Bright blue sky after a high-elevation throw can mask top-left MAIN_GOTO_MENU
                        self._level_camera_pitch()
                        pitch_leveled = True
                        continue
                    exit_timer.start()
                    if exit_timer.reached():
                        logger.warning(f'Star-link exit timed out with result={result}, returning')
                        break
                continue
            exit_timer.clear()
            # In star-link mode
            opened = True
            refuse_timer.clear()
            if result is not None:
                self.handle_starlink_exit()
                continue
            if thrown:
                if not release_timer.reached() and self.is_toast_bar() and self.is_kibo_box_full_toast():
                    # The card never left her hand
                    self.throws_log.pop()
                    thrown -= 1
                    result = 'box_full'
                    continue
                locked = self.is_target_locked()
                if wait_settle and not settle_timer.reached():
                    continue
                if not wait_settle:
                    if locked and not throw_timer.reached():
                        # The kibo is still under the crosshair, or the star-link begins
                        miss_timer.clear()
                        continue
                    if not locked:
                        # The star-link of a hit plays with the rate gone, a miss leaves the plain crosshair
                        miss_timer.start()
                        if not miss_timer.reached():
                            continue
                # A card that missed comes back to the column once its flight ends; a card that hit stays used up
                count = self.starlink_card_count()
                if count is None or count <= 0:
                    logger.warning('Star-link: cannot verify the selected card after a throw')
                    result = 'card_unreadable'
                    continue
                if count is not None and card_count is not None and count < card_count and not settle_timer.reached():
                    # Long-arc misses can stay in flight past throw_timer (3 s) before refunding; wait for settle
                    wait_settle = True
                    continue
                wait_settle = False
                last_rate = float(self.throws_log[-1].get('rate') or 0.0) if self.throws_log else 0.0
                if (
                    count is not None
                    and card_count is not None
                    and count == card_count - 1
                    and last_rate >= 99.0
                ):
                    # Owned-species catches can keep Star-link open with CATCH_NOTICE covered by the card column;
                    # once settled, a consumed card at >=99% rate is a guaranteed catch
                    prev_count = card_count
                    card_count = count
                    if self.throws_log:
                        self.throws_log[-1]['result'] = 'caught'
                    if thrown_card is not None:
                        self.kibo_card_stock().set_card(thrown_card, count)
                        stock_synced = True
                    logger.info(f'Star-link caught ({last_rate:.1f}% card consumed: {prev_count} -> {count})')
                    miss_timer.clear()
                    result = 'caught'
                    continue
                logger.info('Star-link not caught, or not yet told')
                if self.throws_log and count is not None and card_count is not None:
                    self.throws_log[-1]['result'] = {card_count: 'miss_refunded', card_count - 1: 'hit_failed'}.get(
                        count, 'unknown')
                    if self.CATCH_PACK and not boss and self.throws_log[-1]['result'] == 'hit_failed':
                        open_hit, hit_slot = self.throws_log[-1], card_slot_index
                if count is not None:
                    card_count = count
                    if thrown_card is not None:
                        self.kibo_card_stock().set_card(thrown_card, count)
                        stock_synced = True
                    if count <= reserve:
                        # Do not throw into the reserve on the next attempt; re-select (e.g. purple -> gold) or stop
                        card_checked = False
                miss_timer.clear()
                if stop_on_escape and self.throws_log and self.throws_log[-1].get('result') == 'hit_failed':
                    logger.info('Boss escaped Star-link hit, exiting Star-link to re-check HP')
                    result = 'escaped'
                    continue
                if thrown >= throws + (throws_more if last_rate >= RATE_TELLS else 0):
                    logger.warning(f'Kibo not caught after {thrown} throws')
                    result = 'missed'
                    continue
                last_res = self.throws_log[-1].get('result') if self.throws_log else None
                if last_res == 'miss_refunded':
                    consec_refund += 1
                else:
                    consec_refund = 0
                if (
                    not boss
                    and use_plates is False
                    and consec_refund >= 2
                    and sidesteps < 2
                    and hasattr(self, 'joystick')
                ):
                    # Repeated refunded throws on a locked target usually mean a solid bush/rock/hill is
                    # blocking the card trajectory: sidestep ~2 m laterally inside Star-link to clear line of sight
                    # without running past the hovering target.
                    sidesteps += 1
                    consec_refund = 0
                    turn = 85 if sidesteps == 1 else -85
                    bearing = (self.joystick.camera + turn) % 360
                    logger.info(f'Star-link obstructed ({sidesteps}/2), sidestepping {turn:+d} deg inside Star-link')
                    self.joystick.hold(bearing, 0.7, run=False)
            if not card_checked:
                try:
                    start = {}
                    if card_min_index > 0:
                        start['min_index'] = card_min_index
                    elif level > 0 and card_can_upgrade:
                        start['level'] = level
                    slot = self.starlink_card_set(card=card, reserve=reserve, **start)
                except _CardSelectionUnconfirmed:
                    if self.is_in_main():
                        # She was hit, the cards are fine: this kibo is over, not the hunt
                        result = 'missed' if thrown else 'none'
                        knocked = True
                        continue
                    logger.warning('Star-link selection unconfirmed, stopping without another throw')
                    result = 'card_unreadable'
                    continue
                if slot is None:
                    result = 'no_card'
                    continue
                card_count = slot.count
                card_slot_index = slot.index
                if start and card == 'cheapest':
                    # Where the next catch of this kind begins
                    card_min_index = slot.index
                if card_can_upgrade and self.card_is_strongest(slot, reserve):
                    # Letting go of the lock for a better card costs an aim, and there is none
                    logger.info(f'No stronger card than the {slot.family} one may be used, thrown at any rate')
                    card_can_upgrade = False
                thrown_card = (self._last_slot_cards or {}).get(slot.index)
                card_checked = True
            aim_use_plates = (not boss) if use_plates is None else bool(use_plates)
            pattern = AIM_PATTERN if (aim_use_plates or boss) else AIM_PATTERN_FLY
            offset = pattern[thrown % len(pattern)]
            aim_sweep_iter = sweep() if callable(sweep) else (boss_aim_sweep() if boss else None)
            aim_kwargs = {
                'sweep': aim_sweep_iter,
                'offset': offset,
                'use_plates': aim_use_plates,
                'adsorb': not boss,
                'goal': 1 if kept else goal,
            }
            if sweep is not None and not boss:
                aim_kwargs['move_wait'] = 40
            if card_can_upgrade and card_upgrades < MAX_WILD_CARD_UPGRADES:
                aim_kwargs['min_rate'] = WILD_MIN_RATE
            if min_rate > 0:
                aim_kwargs['min_rate'] = min_rate
            if open_hit is not None:
                aim_kwargs['quick'] = True
            if boss:
                aim_kwargs['go_on'] = True
            aimed = self.starlink_aim(**aim_kwargs)
            # Of this throw only: the next lock may be another species
            progress = self.aim_progress
            if open_hit is not None and (aimed or self.aim_full or self.aim_low_rate):
                self._hit_close(open_hit, self.is_hit_caught(
                    open_hit, progress, self.aim_rate, same_card=card_slot_index == hit_slot))
                open_hit = None
            if not aimed:
                if self.aim_full:
                    self.kibo_seen = True
                    result = 'full'
                    continue
                if getattr(self, 'aim_low_rate', False) and card_can_upgrade and card_upgrades < MAX_WILD_CARD_UPGRADES:
                    card_upgrades += 1
                    card_min_index = card_slot_index + 1
                    card_checked = False
                    continue
                if min_rate > 0 and self.aim_low_rate:
                    result = 'low_rate'
                    continue
                result = 'missed' if thrown else 'none'
                knocked = self.aim_knocked
                continue
            if getattr(self, 'aim_offset', (0, 0))[1] <= -25:
                high_pitch = True
            thrown += 1
            self.kibo_seen = True
            throw_timer.reset()
            settle_timer.reset()
            release_timer.reset()
            wait_settle = stock_synced = False
            plate = self.aim_last[0] if self.aim_last else None
            self.throws_log.append({'how': self.aim_how, 'rate': self.aim_rate, 'plate': plate,
                                    'offset': offset if plate else None, 'sighted': self.kibo_sighted,
                                    'count': card_count, 'panel': progress, 'result': 'unknown'})
            logger.info(f'Star-link throw {thrown}: plate {plate}, offset {offset if plate else "-"}')

        self.knocked_out = self.knocked_out + 1 if knocked and result != 'caught' else 0
        if self.knocked_out:
            logger.warning(f'Knocked out of star-link mode, {self.knocked_out} in a row')
        if opened and result != 'refused':
            # Its next catch is no click repeated on a stuck screen. One that does not open stays in the record
            self.device.click_record_remove(STARLINK_ENTER)
            self.device.click_record_remove(STARLINK_EXIT)
        self.last_card_min_index = card_min_index
        if high_pitch and not pitch_leveled and self.is_in_main():
            self._level_camera_pitch()
        if self._throws_with('caught'):
            result = 'caught'
        if result == 'box_full':
            box.add()
        elif result == 'caught':
            box.room(caught=True)
        elif result == 'full' and goal is None:
            result = 'box_full'
        if came := max(len(self._throws_with('caught', 'likely')), int(result == 'caught')):
            box.came_in(came)
        if result == 'caught' and self.throws_log:
            if self.throws_log[-1]['result'] == 'unknown' and not knocked:
                # Star-link mode closed by itself
                open_hit = self.throws_log[-1]
            self._catches_close(open_hit)
        if thrown_card is not None:
            stock = self.kibo_card_stock()
            if result == 'caught' and not stock_synced:
                stock.consume(thrown_card, 1)
            stock.save()
        if result == 'caught' and self.caught_kibo is not None:
            self._catch_record_add()
        self.aim_frames_save(result, boss=bool(boss))
        logger.attr('KiboThrows', self.throws_log)
        logger.attr('KiboCatch', f'{result}, {self.caught_kibo}')
        return result
