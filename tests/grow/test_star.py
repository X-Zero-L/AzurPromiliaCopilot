"""
星赐 of a character: 一键赐予, 临阶, its reward. The frames are of the first 临阶 on the account (12-22, 兰香子 I to II)
"""
import os

import pytest
from alasio.base.image.imfile import image_load
from alasio.testing.screenshot import image

from assets.grow.gear.asset import (
    STAR_CANCEL, STAR_CONFIRM, STAR_CONFIRM_CHECK, STAR_FILL_CHECK, STAR_ONE_KEY, STAR_RANK_UP, STAR_RANK_UP_CANCEL,
    STAR_RANK_UP_CHECK, STAR_RESULT, STAR_REWARD_READY)
from module.base.words import has_word
from module.config.config import Config
from tasks.combat.keywords import CharacterKit
from tasks.dungeon.keywords import DailyDungeon
from tasks.grow import star
from tasks.grow.gear import OCR_RANK_UP_RANK, OCR_STAR_BUTTON, OCR_STAR_RUNES
from tasks.grow.keywords import TalentRune
from tasks.base.page import page_star_rank_up, page_star_result
from tasks.grow.grow import Grow
from tasks.grow.star import kept_text, rank_blocked, rank_kept, rank_materials, rank_uni
from tasks.planner.farm import source_of
from tasks.planner.model import AVATAR, UNI, CharacterState, Plan, StarState, Targets
from tasks.planner.scan import OCR_CHAR_NAME
from tests.sim import SimDevice

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def frame(name):
    return image_load(os.path.join(ROOT, 'collection', name))


class TestFrames:
    @pytest.mark.parametrize('name, one_key, rank_up, reward', [
        ('grow/star_rank_ready.webp', False, True, False),
        ('grow/star_rank_reward.webp', True, False, True),
        ('grow/star_tab.webp', True, False, False),
        # 前往升级: the five are given, the level is too low
        ('planner/star_tab_full.webp', False, False, False),
    ])
    def test_tab(self, clock, name, one_key, rank_up, reward):
        main = Grow(Config('template'), device=StarSim(clock, [name]))
        main.device.screenshot()
        assert [bool(main.appear(a)) for a in (STAR_ONE_KEY, STAR_RANK_UP, STAR_REWARD_READY)] == [
            one_key, rank_up, reward]

    @image('grow/star_rank_preview.webp')
    def test_preview(self, main: Grow):
        assert main.ui_get_current_page() == page_star_rank_up
        # Read twice the same before it is pressed
        assert main.handle_star_rank_up(100000, 1, 4000) is None
        assert main.handle_star_rank_up(100000, 1, 4000) == 4000
        assert str(main.device.clicks[-1]) == 'STAR_RANK_UP_CONFIRM'

    @image('grow/star_rank_preview.webp')
    def test_preview_reserve(self, main: Grow):
        main.handle_star_rank_up(999000, 1, 4000)
        assert main.handle_star_rank_up(999000, 1, 4000) == 0
        assert str(main.device.clicks[-1]) == 'STAR_RANK_UP_CANCEL'
        assert 'uni' in main.grow_short

    @image('grow/star_rank_result.webp')
    def test_result(self, main: Grow):
        assert main.appear(STAR_RESULT) and not main.appear(STAR_RANK_UP_CHECK)
        assert main.ui_get_current_page() == page_star_result


class StarSim(SimDevice):
    """
    The frames one after the other, each left by the button that leaves it in the game, a (frame, seconds) by itself.
    `rank` is the one the character is at.
    """
    screenshot_cost = 0.5
    LEAVE = {
        'grow/star_rank_ready.webp': 'STAR_RANK_UP',
        'grow/star_rank_preview.webp': 'STAR_RANK_UP_CONFIRM',
        'grow/star_rank_result.webp': 'POPUP_BLANK',
        'grow/star_rank_reward.webp': 'STAR_REWARD_READY',
        'grow/star_rank_claimed.webp': 'GET_REWARD',
        'base/popup_confirm.webp': 'POPUP_CANCEL',
        'grow/star_tab.webp': 'STAR_ONE_KEY',
        'grow/star_confirm.webp': 'STAR_CONFIRM',
        'grow/star_result.webp': 'POPUP_BLANK',
    }

    def __init__(self, clock, names, stuck=False, rank=1):
        self.names = list(names)
        self.frames = {}
        self.stuck = stuck
        self.rank = rank
        self.since = None
        super().__init__(clock)

    def frame(self, name):
        if name not in self.frames:
            self.frames[name] = frame(name)
        return self.frames[name]

    def render(self):
        if isinstance(self.names[0], tuple):
            name, seconds = self.names[0]
            self.since = self.since or self.clock.now
            if self.clock.now - self.since < seconds:
                return self.frame(name)
            self.names.pop(0)
            self.since = None
        return self.frame(self.names[0])

    def on_click(self, button):
        if button.name == 'STAR_RANK_UP_CANCEL':
            self.names = ['grow/star_rank_ready.webp']
        elif button.name == self.LEAVE.get(self.names[0]) and len(self.names) > 1:
            if button.name == 'STAR_RANK_UP_CONFIRM':
                if self.stuck:
                    return
                self.rank += 1
            self.names.pop(0)


LAN, YUAN, MI = '兰香子', '源千代', '米砂'
# 狂潮的回声: the boss material of 兰香子 and 米砂 from VI on, 林间的迷梦 that of 源千代
ECHO, DREAM = (next(iter(rank_materials(n, 6))) for n in (LAN, YUAN))


def planned(stock, *characters, targets=()):
    return Plan(player_level=60, stock=stock, targets=list(targets), characters=[
        CharacterState(name=name, level=80, exp=0, row=row + 1, star=rank and StarState(rank=rank, slotted=(True,) * 5))
        for row, (name, rank) in enumerate(characters)])


def raised(clock, monkeypatch, names, reserve=100000, rank=1, plan=None, on=True, ranks=12, detail=(80, LAN, 8000),
           state=True, boss=True, **kwargs):
    main = Grow(Config('template'), device=StarSim(clock, names, rank=rank, **kwargs))
    main.saved = []
    level, name, hp = detail
    monkeypatch.setattr(main, 'character_detail', lambda row: (level, 0, name, hp, 80))
    monkeypatch.setattr(main, 'star_tab_enter', lambda row: None)
    if state:
        monkeypatch.setattr(main, 'star_state', lambda n: StarState(rank=main.device.rank, slotted=(True,) * 5))
    monkeypatch.setattr(star, 'plan_load', lambda config: plan)
    monkeypatch.setattr(star, 'plan_save', lambda config, p: main.saved.append(p))
    # The frames are those of I -> II, 4,000 尤尼, for every rank
    up = main.star_rank_up
    monkeypatch.setattr(main, 'star_rank_up', lambda row, reserve, r, uni: up(row, reserve, 1, 4000))
    gained = main.star_raise(1, reserve, rank_up=on, boss=boss, ranks=ranks)
    return gained, main, [c.name for c in main.device.clicks]


READY, PREVIEW, RESULT = 'grow/star_rank_ready.webp', 'grow/star_rank_preview.webp', 'grow/star_rank_result.webp'
REWARD, CLAIMED = 'grow/star_rank_reward.webp', 'grow/star_rank_claimed.webp'
# 前往升级: the end, the next rank asks a higher level
FULL = 'planner/star_tab_full.webp'


class TestRaise:
    def test_rank_and_reward(self, clock, monkeypatch):
        ranks, main, clicks = raised(clock, monkeypatch, [READY, PREVIEW, RESULT, REWARD, CLAIMED, FULL])
        assert ranks == 1
        assert main.device.names == [FULL]
        assert list(dict.fromkeys(clicks)) == [
            'STAR_RANK_UP', 'STAR_RANK_UP_CONFIRM', 'POPUP_BLANK', 'STAR_REWARD_READY', 'GET_REWARD']

    def test_off_by_default(self, clock, monkeypatch):
        assert Config('template').Grow.TeamRankUp is False
        ranks, main, clicks = raised(clock, monkeypatch, [READY, PREVIEW, RESULT], on=False)
        assert (ranks, clicks) == (0, [])

    def test_two_ranks(self, clock, monkeypatch):
        frames = [READY, PREVIEW, RESULT] * 2 + [FULL]
        assert raised(clock, monkeypatch, frames)[0] == 2
        ranks, main, _ = raised(clock, monkeypatch, frames, ranks=1)
        assert ranks == 1 and main.device.names[0] == READY

    def test_reserve(self, clock, monkeypatch):
        ranks, main, clicks = raised(clock, monkeypatch, [READY, PREVIEW, RESULT], reserve=999000)
        assert ranks == 0
        assert 'STAR_RANK_UP_CONFIRM' not in clicks and clicks.count('STAR_RANK_UP') == 1
        assert main.device.names == [READY]

    def test_not_accepted(self, clock, monkeypatch):
        # The dialog stays after the press: a few tries, then left, never pressed until the game counts as stuck
        ranks, main, clicks = raised(clock, monkeypatch, [READY, PREVIEW, RESULT], stuck=True)
        assert ranks == 0
        assert 1 <= clicks.count('STAR_RANK_UP_CONFIRM') <= 4
        assert main.device.names == [READY]

    def test_level_too_low(self, clock, monkeypatch):
        ranks, _, clicks = raised(clock, monkeypatch, [FULL])
        assert (ranks, clicks) == (0, [])

    def test_boss_material(self, clock, monkeypatch):
        # VI -> VII takes 1 狂潮的回声: pressed with one owned, and that one is gone from the plan afterwards
        frames = [READY, PREVIEW, RESULT, FULL]
        plan = planned({ECHO: 1}, (LAN, 6))
        ranks, main, _ = raised(clock, monkeypatch, frames, rank=6, plan=plan)
        assert ranks == 1 and main.saved == [plan]
        assert plan.stock[ECHO] == 0 and plan.characters[0].star == StarState(rank=7, slotted=(False,) * 5)
        # Not without its own setting
        assert Config('template').Grow.RankUpBoss is False
        ranks, _, clicks = raised(clock, monkeypatch, frames, rank=6, plan=planned({ECHO: 1}, (LAN, 6)), boss=False)
        assert (ranks, clicks) == (0, [])
        # V takes none
        assert raised(clock, monkeypatch, frames, rank=5, plan=planned({}, (LAN, 5)), boss=False)[0] == 1
        # None owned, or not known: nothing is pressed
        for plan in (planned({}, (LAN, 6)), None):
            ranks, _, clicks = raised(clock, monkeypatch, frames, rank=6, plan=plan)
            assert (ranks, clicks) == (0, [])

    @image('grow/star_rank_preview.webp')
    def test_cost_shown(self, main: Grow):
        # Another cost than that of the rank read, or a cost that is not known: cancelled
        for expected in (20000, 0):
            main.handle_star_rank_up(100000, 1, expected)
            main.interval_clear(STAR_RANK_UP_CANCEL)
            assert main.handle_star_rank_up(100000, 1, expected) == 0
            # Twice where the reads took longer than the interval
            assert {str(c) for c in main.device.clicks} == {'STAR_RANK_UP_CANCEL'}
            main.device.clicks.clear()

    @image('grow/star_rank_preview.webp')
    def test_rank_shown(self, main: Grow):
        # The cost alone does not tell IX, X and XI apart, 50,000 尤尼 each: the rank on the page has to be the one read
        main.handle_star_rank_up(100000, 2, 4000)
        assert main.handle_star_rank_up(100000, 2, 4000) == 0
        assert str(main.device.clicks[-1]) == 'STAR_RANK_UP_CANCEL'

    @pytest.mark.parametrize('text, rank', [
        ('Lv.1 »> Lv.2', 1), ('Lv.9»Lv.10', 9), ('Lv.11 >> Lv.12', 11), ('Lv.1 Lv.3', 0), ('Lv.1', 0), ('', 0)])
    def test_rank_line(self, text, rank):
        assert OCR_RANK_UP_RANK.format_result(text) == rank

    @image('grow/star_rank_preview.webp')
    def test_rank_moved(self, main: Grow):
        """
        A 临阶 that takes a boss material shows it below the stats and centres the page: no frame of that yet, so this
        one with its text 48 px higher and the rule of a second block below
        """
        frame = main.device.image.copy()
        frame[252:352, 320:960] = frame[300:400, 320:960].copy()
        frame[352:400, 320:960] = frame[420:468, 320:960]
        frame[400, 342:938] = 169
        assert OCR_RANK_UP_RANK.ocr_single_line(frame) == 1
        assert OCR_RANK_UP_RANK.ocr_single_line(main.device.image) == 1
        # Neither line nor rule: not read, and so never pressed
        frame[230:460, 320:960] = 235
        assert OCR_RANK_UP_RANK.ocr_single_line(frame) == 0

    def test_not_readable(self, clock, monkeypatch):
        # The preview cannot be read: left, not pressed and not left open
        monkeypatch.setattr(OCR_RANK_UP_RANK, 'ocr_single_line', lambda image: 0)
        ranks, main, clicks = raised(clock, monkeypatch, [READY, PREVIEW, RESULT])
        assert ranks == 0 and 'STAR_RANK_UP_CONFIRM' not in clicks
        assert main.device.names == [READY]

    @pytest.mark.parametrize('gap', [3.4, 9, 13])
    def test_level_up_late(self, clock, monkeypatch, gap):
        # The tab is back in sight before LEVEL UP opens over it (12-22: 3 s): waited for, closed, counted
        plan = planned({}, (LAN, 1))
        frames = [READY, PREVIEW, (REWARD, gap), RESULT, FULL]
        ranks, main, clicks = raised(clock, monkeypatch, frames, plan=plan)
        assert ranks == 1 and plan.characters[0].star.rank == 2
        assert main.device.names == [FULL] and clicks.count('STAR_RANK_UP_CONFIRM') == 1

    def test_level_up_not_seen(self, clock, monkeypatch):
        # It never comes: the rank on the tab decides
        plan = planned({}, (LAN, 1))
        ranks, main, _ = raised(clock, monkeypatch, [READY, PREVIEW, FULL], plan=plan)
        assert ranks == 1 and plan.characters[0].star.rank == 2

    def test_rank_after_not_read(self, clock, monkeypatch):
        # Pressed and then nothing to read: the material counts as gone, the 星赐 as not read, no second press
        plan = planned({ECHO: 5}, (LAN, 7))
        monkeypatch.setattr(Grow, 'star_state', lambda self, name: (
            StarState(rank=7, slotted=(True,) * 5) if self.device.rank == 7 else None))
        ranks, main, clicks = raised(clock, monkeypatch, [READY, PREVIEW, RESULT, READY], rank=7, plan=plan,
                                     state=False)
        assert ranks == 0 and clicks.count('STAR_RANK_UP_CONFIRM') == 1
        assert plan.stock[ECHO] == 3 and plan.characters[0].star is None and main.saved == [plan]

    @pytest.mark.parametrize('detail', [(0, LAN, 8000), (80, '', 8000), (80, LAN, 0), (80, AVATAR, 8000)])
    def test_who_not_read(self, clock, monkeypatch, detail):
        # Level, name or the page not read, or a name of nobody where the plan has 兰香子: the runes only
        for plan in (planned({ECHO: 9}, (LAN, 6)), None):
            if plan is None and detail[1] == LAN and all(detail):
                continue
            ranks, _, clicks = raised(clock, monkeypatch, [READY, PREVIEW, RESULT], plan=plan, detail=detail)
            assert (ranks, clicks) == (0, [])

    def test_avatar(self, clock, monkeypatch):
        plan = planned({}, (AVATAR, 1))
        assert raised(clock, monkeypatch, [READY, PREVIEW, RESULT, FULL], plan=plan, detail=(80, AVATAR, 8000))[0] == 1

    def test_avatar_like_another(self, clock, monkeypatch):
        # 末膏 is nobody: the avatar of a player of that name or 末音 misread
        monkeypatch.setattr(OCR_CHAR_NAME, 'like_kit', False)
        for text, kit, like in (
                ('末音', '末音', False), ('末膏', None, True), ('路人', None, False), ('', None, False)):
            read = OCR_CHAR_NAME.format_result(text)
            assert (read.cn if read is not None else None, OCR_CHAR_NAME.like_kit) == (kit, like)
        OCR_CHAR_NAME.format_result('末膏')
        plan = planned({}, (AVATAR, 1))
        ranks, _, clicks = raised(clock, monkeypatch, [READY, PREVIEW, RESULT], plan=plan, detail=(80, AVATAR, 8000))
        assert (ranks, clicks) == (0, [])

    @pytest.mark.parametrize('characters', [(), ((LAN, None),), ((LAN, 6),), ((MI, 7),)])
    def test_plan_after_rise(self, clock, monkeypatch, characters):
        # Two 临阶, VI -> VIII, take 1 + 2: not planned, planned without its 星赐 read, planned, behind another one
        plan = planned({ECHO: 6}, *characters)
        # Row 1 is whoever stands first in the plan
        for state in plan.characters:
            state.row = 1 if state.name == LAN else 2
        frames = [READY, PREVIEW, RESULT] * 2 + [FULL]
        ranks, _, _ = raised(clock, monkeypatch, frames, rank=6, plan=plan)
        assert ranks == 2 and plan.stock[ECHO] == 3
        assert [c.star.rank for c in plan.characters if c.name == LAN] == [8 for n, _ in characters if n == LAN]

    def test_two_not_planned(self, clock, monkeypatch):
        # 2 kept for 米砂 of 3: the first one takes the one left, the second one stays
        plan = planned({ECHO: 3}, (MI, 7))
        plan.characters[0].row = 3
        frames = [READY, PREVIEW, RESULT, FULL]
        assert raised(clock, monkeypatch, frames, rank=6, plan=plan)[0] == 1
        assert raised(clock, monkeypatch, frames, rank=6, plan=plan, detail=(80, '枫糖', 8000))[0] == 0
        assert plan.stock[ECHO] == 2

    def test_dialog_stays(self, clock, monkeypatch):
        # A dialog that cannot be cancelled after the press: left soon enough to save the plan
        monkeypatch.setitem(StarSim.LEAVE, 'base/popup_confirm.webp', '')
        plan = planned({ECHO: 5}, (LAN, 6))
        monkeypatch.setattr(Grow, 'star_state', lambda self, name: (
            StarState(rank=6, slotted=(True,) * 5) if self.device.rank == 6 else None))
        start = clock.now
        ranks, main, clicks = raised(clock, monkeypatch, [READY, PREVIEW, 'base/popup_confirm.webp', READY], rank=6,
                                     plan=plan, state=False)
        assert ranks == 0 and 'POPUP_CONFIRM' not in clicks and clock.now - start < 30
        assert plan.stock[ECHO] == 4 and plan.characters[0].star is None

    def test_refused_is_final(self, clock, monkeypatch):
        # 提示 cancelled, 临阶预览 below it: closed, not confirmed
        frames = [READY, 'base/popup_confirm.webp', PREVIEW, RESULT]
        ranks, main, clicks = raised(clock, monkeypatch, frames)
        assert ranks == 0 and 'STAR_RANK_UP_CONFIRM' not in clicks and main.device.names == [READY]

    def test_star_not_read(self, clock, monkeypatch):
        monkeypatch.setattr(Grow, 'star_state', lambda self, name: None)
        ranks, _, clicks = raised(clock, monkeypatch, [READY, PREVIEW, RESULT], state=False)
        assert (ranks, clicks) == (0, [])

    @pytest.mark.parametrize('after', [False, True])
    def test_dialog_not_known(self, clock, monkeypatch, after):
        # 提示 with 取消 and 确认, before or after the press: never agreed to
        frames = [READY, *([PREVIEW] if after else []), 'base/popup_confirm.webp', READY]
        ranks, main, clicks = raised(clock, monkeypatch, frames, ranks=1)
        assert 'POPUP_CONFIRM' not in clicks and 'POPUP_CANCEL' in clicks
        assert clicks.count('STAR_RANK_UP') == 1

    def test_whole_way(self, clock, monkeypatch):
        # Nothing of the reads replaced but the name: rank and runes from the tab, I -> II, the reward
        main = Grow(Config('template'), device=StarSim(clock, [
            READY, PREVIEW, (REWARD, 3), RESULT, REWARD, CLAIMED, 'grow/star_tab.webp']))
        plan = planned({UNI: 50000}, (LAN, 1))
        monkeypatch.setattr(main, 'character_detail', lambda row: (80, 0, LAN, 8000, 80))
        monkeypatch.setattr(main, 'star_tab_enter', lambda row: None)
        monkeypatch.setattr(star, 'plan_load', lambda config: plan)
        assert main.star_raise(1, 100000, rank_up=True, ranks=1) == 1
        assert main.device.names == ['grow/star_tab.webp'] and plan.characters[0].star.rank == 2


class TestState:
    @pytest.mark.parametrize('name, frame_name, rank', [
        (LAN, 'grow/star_rank_ready.webp', 1), (LAN, 'grow/star_rank_reward.webp', 2),
        (AVATAR, 'grow/star_tab.webp', 3), ('末音', 'planner/star_tab_partial.webp', 4),
        ('末音', 'planner/star_tab_full.webp', 5),
        # Runes of another character
        (YUAN, 'grow/star_tab.webp', None), ('', 'grow/star_tab.webp', None)])
    def test_runes_prove_rank(self, clock, name, frame_name, rank):
        main = Grow(Config('template'), device=StarSim(clock, [frame_name]))
        main.device.screenshot()
        state = main.star_state(name)
        assert (state.rank if state is not None else None) == rank

    def test_rank_turns(self, clock, monkeypatch):
        # I becomes II while it is read
        main = Grow(Config('template'), device=StarSim(clock, ['grow/star_rank_reward.webp']))
        main.device.screenshot()
        monkeypatch.setattr(main, 'star_peek', lambda: StarState(rank=1, slotted=(False,) * 5))
        assert main.star_state(LAN).rank == 2

    def test_new_runes_old_rank(self, clock, monkeypatch):
        # After the press the runes of II are in while the tab still says I
        main = Grow(Config('template'), device=StarSim(clock, ['grow/star_rank_reward.webp']))
        main.device.screenshot()
        read = main.star_read
        monkeypatch.setattr(main, 'star_read', lambda: (1, read()[1]))
        assert main.star_state(LAN) is None


GIVE, ASK, GIVEN = 'grow/star_tab.webp', 'grow/star_confirm.webp', 'grow/star_result.webp'
DARK = 'the confirm, its button not known'
FILL = 'grow/star_confirm_fill.webp'


def info_lines(monkeypatch):
    lines = []
    monkeypatch.setattr(star.logger, 'info', lines.append)
    return lines


class TestOneKey:
    # 12-23, the three that stayed: the runes open before and after, the 尤尼 on the confirm
    @pytest.mark.parametrize('name, rank, runes, uni', [
        (YUAN, 4, 5, 13000), (YUAN, 5, 5, 15000), (YUAN, 6, 4, 14000), (LAN, 3, 4, 8000), ('星临者', 5, 4, 12000)])
    def test_prices(self, name, rank, runes, uni):
        given = StarState(rank=rank, slotted=(False,) * runes + (True,) * (5 - runes))
        assert sum(rune.uni * n for rune, n in star.runes_open(name, given).items()) == uni

    @pytest.mark.parametrize('names, spent', [
        ([GIVE, ASK, GIVEN, FULL], 2000),
        # Nothing to give: no confirm comes, or no button is there
        ([GIVE], 0), ([FULL], 0),
        # Confirmed, no LEVEL UP: not booked
        ([GIVE, ASK, FULL], 0)])
    def test_booked(self, clock, names, spent):
        main = Grow(Config('template'), device=StarSim(clock, names))
        main.device.screenshot()
        assert main.star_one_key(1, 100000) == spent
        assert main.spending.uni == spent and len(main.spending.changes) == bool(spent)

    def test_refused(self, clock, monkeypatch):
        monkeypatch.setitem(StarSim.LEAVE, ASK, 'STAR_CANCEL')
        main = Grow(Config('template'), device=StarSim(clock, [GIVE, ASK, FULL]))
        main.device.screenshot()
        assert main.star_one_key(1, 879000) is None and main.spending.uni == 0

    @pytest.mark.parametrize('dim, look', [(0.5, 'similarity 1.00, color off by'), (0, 'similarity 0.')])
    def test_button_unknown(self, clock, monkeypatch, dim, look):
        # 12-25: the confirm of 15000 尤尼 stood 40 s without its button, nothing was pressed and no picture kept
        main, kept, lines = self.asked(clock, monkeypatch, [GIVE, DARK, FULL], dim)
        begin = clock.now
        assert main.star_one_key(1, 100000) == 0 and main.spending.uni == 0
        assert [b.name for b in main.device.clicks] == ['STAR_ONE_KEY', 'STAR_CANCEL']
        assert kept == [('bug', 'star_confirm')] and clock.now - begin < 20
        assert len(lines) == 1 and look in lines[0] and 'Cost 2000 尤尼, owned 879618' in lines[0]

    @pytest.mark.parametrize('template', [True, False])
    def test_rune_not_in_the_bag(self, clock, monkeypatch, template):
        # 12-25, 星临者: 补齐材料 where 一键赐予 is. Not pressed, the rune is named. JP has no template: by its text
        main, kept, warned = self.asked(clock, monkeypatch, [GIVE, FILL, FULL], 0)
        monkeypatch.setitem(StarSim.LEAVE, FILL, 'STAR_CANCEL')
        if not template:
            appear = main.appear
            monkeypatch.setattr(main, 'appear', lambda button, *args, **kwargs: (
                button is not STAR_FILL_CHECK and appear(button, *args, **kwargs)))
        lines, begin = info_lines(monkeypatch), clock.now
        assert main.star_one_key(1, 100000) == 0 and main.spending.uni == 0
        assert [b.name for b in main.device.clicks] == ['STAR_ONE_KEY', 'STAR_CANCEL']
        assert '一键赐予 of character 1 asks for 补齐材料, cancel. Not in the bag: 铁鬃统御·辉' in lines
        assert not kept and not warned and clock.now - begin < (8 if template else 20)

    def test_rune_in_the_bag_again(self, clock, monkeypatch):
        # Once it is decided to leave, the button that comes up after 补齐材料 is not pressed
        main, _, _ = self.asked(clock, monkeypatch, [GIVE, (FILL, 3), ASK, FULL], 0)
        monkeypatch.setitem(StarSim.LEAVE, ASK, 'STAR_CANCEL')
        assert main.star_one_key(1, 100000) == 0
        assert {b.name for b in main.device.clicks} == {'STAR_ONE_KEY', 'STAR_CANCEL'}

    @pytest.mark.parametrize('name, confirm, fill', [(ASK, True, False), (FILL, False, True)])
    def test_the_two_buttons(self, clock, name, confirm, fill):
        main = Grow(Config('template'), device=StarSim(clock, [name]))
        main.device.screenshot()
        assert main.appear(STAR_CONFIRM_CHECK) and main.appear(STAR_CANCEL)
        assert (main.appear(STAR_CONFIRM), main.appear(STAR_FILL_CHECK)) == (confirm, fill)

    def test_runes_on_the_page(self):
        # JP, five fit side by side, here are four
        found = OCR_STAR_RUNES.matched_ocr(frame('planner/jp_star_confirm.webp'), TalentRune)
        assert sorted(result.matched_keyword.cn for result in found) == [
            '狼神之影·烁', '花之冠冕·烁', '花之冠冕·烁', '金穂满盈·烁']
        assert has_word('素材補充', '补齐材料')
        assert not has_word(OCR_STAR_BUTTON.ocr_single_line(frame('planner/jp_star_confirm.webp')), '补齐材料')

    def test_button_late(self, clock, monkeypatch):
        main, kept, _ = self.asked(clock, monkeypatch, [GIVE, (DARK, 4), ASK, GIVEN, FULL], 0.5)
        assert main.star_one_key(1, 100000) == 2000 and not kept

    def test_button_after_cancel(self, clock, monkeypatch):
        # Once it is decided to leave, a button that comes up is not pressed
        main, kept, _ = self.asked(clock, monkeypatch, [GIVE, (DARK, 10), ASK, FULL], 0.5)
        monkeypatch.setitem(StarSim.LEAVE, ASK, 'STAR_CANCEL')
        monkeypatch.delitem(StarSim.LEAVE, DARK)
        assert main.star_one_key(1, 100000) == 0 and len(kept) == 1
        assert [b.name for b in main.device.clicks][1:] == ['STAR_CANCEL'] * (len(main.device.clicks) - 1)

    def asked(self, clock, monkeypatch, names, dim):
        main = Grow(Config('template'), device=StarSim(clock, names))
        # The confirm with its button darker, or without a text on it
        dark = frame(ASK).copy()
        dark[598:640, 955:1168] = dark[598:640, 955:1168] * dim
        main.device.frames[DARK] = dark
        monkeypatch.setitem(StarSim.LEAVE, DARK, 'STAR_CANCEL')
        kept, lines = [], []
        monkeypatch.setattr('tasks.grow.gear.save_frame', lambda image, *args: kept.append(args) or 'kept.png')
        monkeypatch.setattr(star.logger, 'warning', lines.append)
        main.device.screenshot()
        return main, kept, lines

    def test_rune_named(self, clock, monkeypatch):
        # 兰香子 at III with 轰鸣雷霆·烁 not owned: the four others are given, one of them twice, then it is named
        lines = info_lines(monkeypatch)
        states = [StarState(rank=3, slotted=(False,) * 5), StarState(rank=3, slotted=(True,) * 4 + (False,))]
        monkeypatch.setattr(Grow, 'star_state', lambda self, name: states.pop(0))
        plan = planned({UNI: 900000}, (LAN, 3))
        _, main, _ = raised(clock, monkeypatch, [GIVE, ASK, GIVEN, FULL], plan=plan, state=False)
        assert lines[-1] == '兰香子 stays at 临阶度 3, short of: 轰鸣雷霆·烁 (not in the bag the Planner read)'
        assert sorted(main.star_given.values()) == [1, 1, 2, 40, 40, 80]
        assert main.star_stock(plan)[UNI] == 898000 and plan.stock[UNI] == 900000
        assert plan.spent == main.star_given

    @pytest.mark.parametrize('on, states', [
        # Without TeamRankUp nobody asks who it is
        (False, []),
        # The runes on the tab not read, before or after
        (True, [None]), (True, [StarState(rank=3, slotted=(False,) * 5), None])])
    def test_runes_by_the_confirm(self, clock, monkeypatch, on, states):
        warned, plan = [], planned({UNI: 900000}, (LAN, 3))
        monkeypatch.setattr(star.logger, 'warning', lambda line: warned.append(line))
        monkeypatch.setattr(Grow, 'star_state', lambda self, name: states.pop(0))
        # With it the plan at hand is the one saved after a 临阶, another copy of it would be lost
        monkeypatch.setattr('tasks.grow.character.plan_load', lambda config: None if on else plan)
        _, main, _ = raised(clock, monkeypatch, [GIVE, ASK, GIVEN, FULL], plan=plan, on=on, state=False)
        rune = TalentRune.find('披荆斩棘·烁')
        assert plan.spent == {('common_item', rune.item): 1, ('currency', 703): 40} == main.star_given
        assert not states and not [line for line in warned if 'on the page' in line]

    def test_particles_given_once(self, clock, monkeypatch):
        # The saved counts are lowered when the rune is given: taken off the stock once, not again by star_given
        main = Grow(Config('template'), device=StarSim(clock, [GIVE]))
        plan, rune = planned({UNI: 900000}), TalentRune.find('披荆斩棘·烁')
        plan.stock.update({('common_item', rune.item): 3, ('currency', 703): 500, ('currency', 704): 7})
        amounts = {703: 90}
        monkeypatch.setattr(star, 'particle_amounts', lambda config: amounts)
        monkeypatch.setattr('tasks.grow.character.particle_take', lambda config, refs: [
            amounts.__setitem__(ident, amounts[ident] - n) for table, ident, n in refs if table == 'currency'])
        main.star_book([rune], plan)
        assert main.star_stock(plan) == {
            UNI: 900000, ('common_item', rune.item): 2, ('currency', 703): 50, ('currency', 704): 7}
        # No read of the last day: those of the plan, without what was given
        monkeypatch.setattr(star, 'particle_amounts', lambda config: None)
        assert main.star_stock(plan)['currency', 703] == 460

    def test_runes_of_another_cost(self, clock, monkeypatch):
        # Names that do not add up to the 尤尼 on the page: said, what was read is booked
        main, _, warned = self.asked(clock, monkeypatch, [GIVE], 0)
        plan = planned({})
        main.star_confirm_runes = [TalentRune.find('披荆斩棘·烁')]
        main.star_confirm_take(5000, plan)
        assert warned == ['The runes read on the confirm cost 2000 尤尼 by the game data, 5000 on the page']
        assert len(plan.spent) == 2
        # Refused for the reserve, nothing to give: no runes of the confirm before
        for cost in (0, None):
            main.star_confirm_take(cost, plan)
        assert sum(plan.spent.values()) == 41

    def test_confirm_gone(self, clock, monkeypatch):
        # A press the game took late: nothing on the page is unknown
        main, kept, warned = self.asked(clock, monkeypatch, [GIVE, DARK, FULL], 0)
        main.device.names.pop(0)
        monkeypatch.setattr(main, 'wait_until_stable', lambda area: (
            main.device.names.pop(0), main.device.screenshot()))
        main.star_confirm_left(1)
        assert not kept and not warned

    def test_uni_named(self, clock, monkeypatch):
        monkeypatch.setitem(StarSim.LEAVE, ASK, 'STAR_CANCEL')
        lines = info_lines(monkeypatch)
        monkeypatch.setattr(Grow, 'star_state', lambda self, name: StarState(rank=2, slotted=(True,) * 5))
        raised(clock, monkeypatch, [GIVE, ASK, FULL], reserve=879000, state=False)
        assert '尤尼 for its runes beside the reserve of 879000' in lines[-1]

    def test_short(self):
        state = StarState(rank=5, slotted=(True,) * 4 + (False,))
        rune = next(iter(star.runes_open(LAN, state)))
        item, earth = ('common_item', rune.item), ('currency', 700)
        assert star.rank_short(LAN, state, 60, {item: 0, earth: 20}) == [
            '铁鬃统御·辉 (0 owned of 1)', '地元素微粒 (20 owned of 40)', 'level 60 of 70']
        # A particle count that was not read is not a short one
        assert star.rank_short(LAN, state, 70, {item: 1}) == ['铁鬃统御·辉 (owned by the last reads, but not given)']
        full = StarState(rank=5, slotted=(True,) * 5)
        assert star.rank_short(LAN, full, 69, {}) == ['level 69 of 70'] and star.rank_short(LAN, full, 70, {}) == []
        assert star.rank_short(LAN, StarState(rank=12, slotted=(True,) * 5), 100, {}) == ['no rank above 12']


class TestMaterial:
    def test_costs(self):
        assert rank_uni(LAN, 1) == 4000 and rank_materials(LAN, 1) == {}
        # What a 临阶 takes is not counted from claims of Dungeon, which nobody read in the bag: no 日常委托 gives it
        taken = {item for kit in CharacterKit.all() for rank in range(1, 13) for item in rank_materials(kit.cn, rank)}
        farmed = {item for stage in DailyDungeon.all() for difficulty in stage.difficulties
                  for item, _ in source_of(stage, difficulty).drops}
        assert len(taken) == 3 and len(farmed) > 30 and not taken & farmed
        assert rank_materials(LAN, 6) == {ECHO: 1} and rank_materials(LAN, 7) == {ECHO: 2}
        assert ECHO != DREAM and rank_materials('nobody', 6) == {}

    def test_kept_for_who_is_planned_before(self):
        # Two characters of one boss: what the first one's next 临阶 takes is not for the second
        plan = planned({ECHO: 3}, (YUAN, 7), (MI, 7), (LAN, 6))
        assert rank_kept(plan, LAN, [ECHO]) == [(MI, ECHO, 2)] and rank_kept(plan, MI, [ECHO]) == []
        assert rank_blocked(plan, LAN, 6) == ''
        plan.stock[ECHO] = 2
        assert rank_blocked(plan, MI, 7) == ''
        assert rank_blocked(plan, LAN, 6) == '狂潮的回声 2 owned, 1 needed, kept for 米砂 狂潮的回声 2'
        # Not planned at all: after everyone planned
        assert rank_kept(plan, '枫糖', [ECHO]) == [(MI, ECHO, 2), (LAN, ECHO, 1)]

    def test_not_kept(self):
        # Its 星赐 is not raised, its target level is below what the 临阶 asks, 星识等级 does not allow that level
        for targets in (Targets(star=False), Targets(level=80)):
            assert rank_blocked(planned({ECHO: 1}, (MI, 7), (LAN, 6), targets=[targets, Targets()]), LAN, 6) == ''
        plan = planned({ECHO: 1}, (MI, 7), (LAN, 6))
        assert rank_blocked(plan, LAN, 6)
        plan.player_level = 1
        assert rank_blocked(plan, LAN, 6) == ''

    def test_star_before_not_read(self):
        plan = planned({ECHO: 99}, (MI, None), (LAN, 6))
        assert '米砂 狂潮的回声 (星赐 not read)' in rank_blocked(plan, LAN, 6)
        # Another boss: nothing of this one is for it
        assert rank_blocked(planned({ECHO: 1}, (YUAN, None), (LAN, 6)), LAN, 6) == ''
        assert kept_text([]) == 'nothing'

    @pytest.mark.parametrize('name, rank', [('', 9), ('nobody', 6), (LAN, 0), (LAN, 12)])
    def test_cost_not_known(self, name, rank):
        assert rank_blocked(planned({ECHO: 99}), name, rank) and rank_blocked(None, name, rank)

    def test_reads_against_each_other(self):
        assert 'misread' in rank_blocked(planned({ECHO: 99}, (LAN, 8)), LAN, 7)
        assert 'not in the bag' in rank_blocked(planned({}, (LAN, 6)), LAN, 6)

    def test_plan_behind(self, monkeypatch):
        # Risen by hand since the Planner's read: VI -> VII -> VIII took 1 + 2
        monkeypatch.setattr(star, 'plan_save', lambda config, p: None)
        plan = planned({ECHO: 5}, (LAN, 6))
        Grow(Config('template'), device=StarSim(None, [READY])).star_plan_sync(plan, LAN, 8)
        assert plan.stock[ECHO] == 2 and plan.characters[0].star.rank == 8

    def test_cost_line(self, clock, monkeypatch):
        lines = {}
        monkeypatch.setattr(star.logger, 'attr', lambda name, text: lines.update({name: text}))
        monkeypatch.setattr(star, 'particle_amounts', lambda config: None)
        main = Grow(Config('template'), device=StarSim(clock, [READY]))
        plan = planned({ECHO: 3, UNI: 900000}, (LAN, 6))
        main.star_rank_cost(LAN, plan.characters[0].star, 80, plan, uni_reserve=100000)
        assert lines['StarRankCost'] == (
            '兰香子 at 6: 尤尼 20000 (owned 900000 or more beside the reserve of 100000, left 880000), '
            '狂潮的回声 1 (owned 3, left 2)')
