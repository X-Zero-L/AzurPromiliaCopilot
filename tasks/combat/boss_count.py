"""
How often a boss or elite can still be fought today, by the game: 「本日剩余挑战次数 5/5」 on its big map panel.

The own count (BossDailyRecord) knows only the kills of this program: not the ones by hand or on another device, and not
a fight whose end it did not see. The number of the game wins over it.

One look costs 12-16 s when it opens the big map for itself (live 12-25), so there is one per boss and run: in the
opening of the big map for the teleport to the boss, or while its respawn is waited for. From the number read the own
kills count down. It is read once more when they say that nothing is left, or when nobody stood there.

The place of the row is told by the round ? at its right end, no words of a client: read on CN and on JP (12-25, six
bosses there, all 5/5). It goes down with a kill at once (CN: 星鳐 4/5, 8 s after its one kill of the day). While a boss
is away until its respawn, a row 「距离刷新还有 00:48」 under its name pushes the rest of the panel down by 28 px, seen
on CN only. A panel that looks different is unreadable, and the own count goes on.
"""
from contextlib import contextmanager
import time

from alasio.logger import logger

from assets.map.bigmap.asset import BIGMAP_BOSS_COUNT, BIGMAP_DETAIL_CHECK, BIGMAP_MARK_CHECK
from module.base.button import ClickButton, get_button
from module.base.frames import save_frame
from module.base.server_day import server_day
from module.ocr.ocr import DigitCounter, Ocr
from tasks.base.page import BIGMAP_PANEL_CLOSE
from tasks.combat.boss_catch import boss_name_fits

# Clears of a WorldBoss a day, each boss and elite on its own, reset at 04:00 UTC+8: BOSS_RESPAWN_LIMIT of
# `tables/game.json`, 「本日剩余挑战次数」 on the big map. The 04:00 spawn is one of them (live 12-20 and 12-21:
# 森彩灵蝶 gone after the fifth)
BOSS_DAILY_LIMIT = 5
# Title of the panel of a boss: 16 px lower than the one of a teleport (OCR_BIGMAP_TITLE cuts it in half)
OCR_BOSS_TITLE = Ocr((945, 44, 1255, 80), name='OCR_BIGMAP_BOSS_TITLE')
# The number from the top left of the ? right of it
COUNT_BOX = (-66, 0, -4, 26)
# Seconds from the tap to the panel with its number (1.5 s live)
PANEL_WAIT = 6
# Seconds a wait has to last for a look in it, about what the look takes (12-16 s live)
BOSS_LOOK_SECONDS = 15
# Drags of the map to a boss, as for a simple node: 8 ended 400 m short of one 1,400 m away (live 12-25), and the
# teleport after the look has to go there anyway
LOOK_DRAGS = 16
# Seconds after 04:00 in which the panel is not asked: with a clock that is a little ahead, the 0 of yesterday would
# take the boss away for the whole new day
RESET_QUIET = 600


class BossUsedUp(Exception):
    """A boss on the way has no fight left today, the way to it ends before the teleport"""


class BossCountMixin:
    """
    Mixin of the open-world tasks that fight bosses and elites, before FieldWorldGuard and World in the bases.
    """
    # WorldBoss ids whose number was read in this run: the own kills count down from it
    _boss_count_known = frozenset()
    # {WorldBoss id: the number as last read in this run}
    _boss_count_last = None
    # Those whose panel could not be read in this run, or cannot be trusted: they are not looked at again
    _boss_count_unread = frozenset()
    # If the panel read last had the seconds until the respawn on it: BIGMAP_DETAIL_CHECK is not where it was then, and
    # page_bigmap_detail not known by it
    _boss_count_away = False
    # (bosses, record, now_fn, enough) of boss_count_on_way(), None once looked, or once the walk began
    _boss_count_way = None

    """
    The panel
    """

    def boss_count_number(self):
        """
        Returns:
            int | None: Fights left today on the panel shown, None if it has no such number

        Pages:
            in: page_bigmap_detail
        """
        if not self.appear(BIGMAP_BOSS_COUNT):
            return None
        x, y = get_button(BIGMAP_BOSS_COUNT).area[:2]
        area = (x + COUNT_BOX[0], y + COUNT_BOX[1], x + COUNT_BOX[2], y + COUNT_BOX[3])
        left, _, total = DigitCounter(area, name='OCR_BIGMAP_BOSS_COUNT').ocr_single_line(self.device.image)
        if total != BOSS_DAILY_LIMIT or not 0 <= left <= total:
            return None
        return left

    def boss_count_panel(self, boss):
        """
        Wait for the panel of a boss, until two pictures in a row show the same number: it slides in.

        Args:
            boss (WorldBoss):

        Returns:
            int | None: Fights left today, None if no panel comes, if it is not the one of `boss`, or not readable

        Pages:
            in: page_bigmap, the icon of the boss tapped
            out: page_bigmap_detail if read
        """
        last = None
        panel = False
        for _ in self.loop(timeout=PANEL_WAIT):
            if self.appear(BIGMAP_MARK_CHECK):
                logger.info(f'{boss.cn} is not drawn on the map')
                return None
            if not self.appear(BIGMAP_DETAIL_CHECK) and not self.appear(BIGMAP_BOSS_COUNT):
                # The first one is not where it was while the panel shows the seconds until the respawn
                continue
            panel = True
            left = self.boss_count_number()
            if left is None or left != last:
                last = left
                continue
            title = OCR_BOSS_TITLE.ocr_single_line(self.device.image)
            if boss_name_fits(title, boss):
                self._boss_count_away = not self.appear(BIGMAP_DETAIL_CHECK)
                return left
            logger.info(f'The panel says {title!r}, not {boss.cn}')
            break
        if panel:
            logger.warning(f'No count of today on the panel at {boss.cn}, '
                           f'kept as {save_frame(self.device.image, "boss_count", boss.id)}')
        return None

    def boss_count_look(self, boss, prior=None):
        """
        Tap a boss on the open map and read its panel. Nothing on the panel is tapped, no 传送 and no 追踪.

        Args:
            boss (WorldBoss): On the map shown
            prior (BigmapView): Where the map is known to look

        Returns:
            int | None: Fights left today, None if it cannot be told: the map cannot be brought there, the boss is not
                known yet (未知气息·头目), the number is not readable

        Pages:
            in: page_bigmap
            out: page_bigmap_detail if read
        """
        # At a smaller zoom the icons go, and the teleport after this look would have to set it back
        point = self.bigmap_goto(boss.position, drags=LOOK_DRAGS, prior=prior, allow_zoom_out=False)
        if point is None:
            return None
        x, y = (int(round(v)) for v in point)
        self.device.click(ClickButton((x - 2, y - 2, x + 3, y + 3), name='BIGMAP_BOSS'))
        left = self.boss_count_panel(boss)
        # One tap each: a few looks in a row are no stuck screen
        self._map_clicks_forget('BIGMAP_BOSS', BIGMAP_PANEL_CLOSE)
        return left

    def boss_count_read(self, boss):
        """
        A look that opens the big map for itself.

        Returns:
            int | None: Fights left today, None if it cannot be told

        Pages:
            in: Any
            out: page_main
        """
        left = self.boss_count_look(boss) if self.bigmap_plane_set(boss.plane_id) else None
        self.ui_goto_main()
        return left

    """
    When to look
    """

    def _boss_count_due(self, boss, now):
        if boss.id in self._boss_count_known or boss.id in self._boss_count_unread:
            return False
        return server_day(now) == server_day(now - RESET_QUIET)

    def _boss_count_take(self, boss, read, record, now):
        """
        Args:
            read (int | None): What the look at the panel gave
            record (BossDailyRecord): The own count, it takes the number over
            now (float): When the look began: its day counts, also if 04:00 comes in the middle of it

        Returns:
            int: Fights left today
        """
        left = record.remaining(boss.id, now=now)
        if read is None:
            logger.info(f'{boss.cn}: fights left today not readable, {left} by our own count')
            self._boss_count_unread = self._boss_count_unread | {boss.id}
            return left
        logger.attr('BossLeftToday', f'{boss.cn} {read}/{BOSS_DAILY_LIMIT}')
        seen = self._boss_count_last or {}
        last = seen.get(boss.id, BOSS_DAILY_LIMIT)
        if left < last <= read:
            # Taken over, it would undo the own count, and with it the end after the last fight. The game counts at
            # once (live 12-25: 8 s after the kill), so what was counted here was no kill, or the read is wrong
            logger.warning(f'{boss.cn}: beaten since the panel said {last}, now it says {read}: it does not count our '
                           f'kills, {left} left by our own count')
            self._boss_count_unread = self._boss_count_unread | {boss.id}
            return left
        self._boss_count_last = {**seen, boss.id: read}
        self._boss_count_known = self._boss_count_known | {boss.id}
        if read != left:
            logger.info(f'{boss.cn}: {left} left by our own count, the number of the game is taken')
            record.set_left(boss.id, read, now=now)
            record.save()
        if not read:
            logger.info(f'{boss.cn}: no fight left today, it is skipped until 04:00')
        return read

    def boss_count_forget(self, boss):
        """
        What is known of a boss may be wrong, nobody stood there or our own kills say it is used up: the next chance
        to look is taken. One that could not be read stays that way.
        """
        self._boss_count_known = self._boss_count_known - {boss.id}

    def boss_left_today(self, boss, record, now=None):
        """
        How often a boss can still be fought today. If the game was not asked yet, the big map is opened for it.

        Args:
            boss (WorldBoss):
            record (BossDailyRecord): The own count
            now (float): time.time() if None

        Returns:
            int: Fights left today, by the own count where the game cannot be asked

        Pages:
            in: Any
            out: page_main if the game was asked
        """
        now = time.time() if now is None else now
        if not self._boss_count_due(boss, now):
            return record.remaining(boss.id, now=now)
        return self._boss_count_take(boss, self.boss_count_read(boss), record, now)

    @contextmanager
    def boss_count_on_way(self, bosses, record, now_fn=time.time, enough=BOSS_DAILY_LIMIT):
        """
        The way to bosses. Its teleport opens the big map: those not looked at yet are looked at in the same opening,
        for a tap and a read each. A way that begins on foot has no look.

        Args:
            bosses (list[WorldBoss]):
            record (callable): record() -> BossDailyRecord, the own count
            now_fn (callable):
            enough (int): Fights of today the caller wants of each, those by hand among them

        Raises:
            BossUsedUp: If one of them had `enough` fights today, on page_main, before the teleport
        """
        self._boss_count_way = (tuple(bosses), record, now_fn, enough)
        try:
            yield
        finally:
            self._boss_count_way = None

    def route_walk(self, via, stop, threshold=None, height=None):
        # The teleport of the way is over. One out of a fight or to a special kibo is not for looking around
        self._boss_count_way = None
        return super().route_walk(via, stop, threshold=threshold, height=height)

    def bigmap_on_teleport(self, teleport):
        way, self._boss_count_way = self._boss_count_way, None
        view = super().bigmap_on_teleport(teleport)
        if way is None:
            return view
        bosses, record, now_fn, enough = way
        used_up = False
        opened = True
        for boss in bosses:
            now = now_fn()
            if boss.plane_id != teleport.plane.id or not self._boss_count_due(boss, now):
                continue
            read = self.boss_count_look(boss, prior=view)
            if read is None or self._boss_count_away:
                # The map may look anywhere, or at a list of markers, or the panel is one that no page is known by:
                # opened anew for the teleport
                opened = self.bigmap_reopen(teleport.plane)
                view = None
            else:
                self.bigmap_detail_close()
                self._map_clicks_forget(BIGMAP_PANEL_CLOSE)
                # The map centres what is selected and stays there
                view = self.bigmap_view_at(teleport.plane, boss.position)
            used_up |= self._boss_count_take(boss, read, record(), now) <= BOSS_DAILY_LIMIT - enough
            if not opened:
                break
        if used_up:
            self.ui_goto_main()
            raise BossUsedUp
        return view if opened else False
