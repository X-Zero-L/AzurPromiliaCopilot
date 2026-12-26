from dataclasses import replace

import cv2
import numpy as np
import pytest
from alasio.base.image.imfile import image_load
from alasio.testing.screenshot import image

from assets.base.popup.asset import GET_REWARD, POPUP_CONFIRM
from assets.kibo.box.asset import BOX_DIALOG_CHECK, RELEASE_MODE_CHECK, RELEASE_PAGE_CANCEL, RELEASE_PAGE_CHECK
from module.base.button import get_button
from module.base.lang import set_game_lang
from module.config.config import Config
from tasks.base.ui import UI
from tasks.kibo.box_inspector import (
    KIBO_GRADE_POS,
    KIBO_GRID_COLS,
    KIBO_GRID_ROWS,
    KIBO_LOCK_BUTTON,
    KIBO_RELEASE_BUTTON,
    KIBO_RELEASE_CONFIRM,
    RELEASE_PAGE_X,
    UNKNOWN_PILL,
    KiboBoxInspector,
    box_occupied_slots,
    kibo_factor_chips,
    kibo_factor_list,
    kibo_factor_names,
    kibo_inspector_is_locked,
    kibo_name_again,
    kibo_panel_crown,
    kibo_panel_score,
    kibo_panel_special,
    kibo_parse_name_level,
    kibo_parse_release_count,
    kibo_parse_stat_grade,
    kibo_read_inspector,
    kibo_read_release_count,
    kibo_score_bars,
    kibo_slot_button,
    kibo_slot_center,
    kibo_slot_has_crown,
    kibo_slot_has_pill,
    kibo_slot_is_locked,
    kibo_slot_is_occupied,
    kibo_slot_is_selected,
    kibo_slot_release_status,
    kibo_slot_score,
    kibo_slot_sign,
    kibo_species_named,
    kibo_stat_grade,
    release_only_rewards,
    release_page_kibo,
    release_page_rewards,
    release_page_scores,
)
from tasks.kibo.box_rules import SIGN_OUTFIT, SIGN_UNKNOWN, BoxReleasePolicy, KiboRecord, evaluate_kibo
from tasks.kibo.shiny import is_shiny_name
from tests.home.test_sale import collection
from tests.sim import SimDevice

# The question of the game when the day's rewards are used up, as OCR reads it
REWARDS = '今日奇波放生额外奖励已达上限,确认要放生吗?'
REWARDS_JP = '本日のキボのお別れ追加報酬が上限に達しました。本当にお別れしますか?'


def test_grid_geometry_6x5():
    assert KIBO_GRID_COLS == 6 and KIBO_GRID_ROWS == 5
    assert kibo_slot_center(0, 0) == (125, 115)
    assert kibo_slot_center(1, 4) == (541, 225)
    btn = kibo_slot_button(2, 0)
    assert btn.area == (93, 303, 157, 367)


def test_parse_stat_grade_and_name_level():
    assert kibo_parse_stat_grade('C7,936') == 'C'
    assert kibo_parse_stat_grade('A441') == 'A'
    assert kibo_parse_stat_grade('A38.5%') == 'A'
    assert kibo_parse_stat_grade('SSS12,340') == 'SSS'
    assert kibo_parse_stat_grade('SS 900') == 'SS'
    assert kibo_parse_stat_grade('1234') == ''
    assert kibo_parse_name_level(['菜鸡', '50/60']) == ('菜鸡', 50)
    assert kibo_parse_name_level(['异色幻蝶 40/60']) == ('异色幻蝶', 40)


def test_lock_pixel_detectors():
    blank = np.full((720, 1280, 3), 175, dtype=np.uint8)
    assert not kibo_inspector_is_locked(blank)
    assert not kibo_slot_is_locked(blank, 1, 4)

    # Paint a golden padlock inside inspector lock ROI and grid cell (1, 4) bottom-right
    locked = blank.copy()
    x1, y1, x2, y2 = KIBO_LOCK_BUTTON.area
    locked[y1 + 5:y1 + 15, x1 + 5:x1 + 15] = (240, 195, 50)
    cx, cy = kibo_slot_center(1, 4)
    locked[cy + 12:cy + 24, cx + 30:cx + 42] = (240, 195, 50)
    assert kibo_inspector_is_locked(locked)
    assert kibo_slot_is_locked(locked, 1, 4)
    assert not kibo_slot_is_locked(locked, 0, 1)


def test_read_inspector_integrates_with_box_rules():
    img = np.full((720, 1280, 3), 175, dtype=np.uint8)
    fake_ocr = {
        'KiboNameLvl': ['菜鸡', '50/60'],
        'KiboStat_hp': ['C7,936'],
        'KiboStat_atk': ['A441'],
        'KiboStat_def': ['C230'],
        'KiboStat_mdef': ['C179'],
        'KiboStat_crit': ['A38.5%'],
        'KiboStat_spd': ['C139'],
    }
    factors = {(898, 555): '愉快·优良', (1100, 555): '坚毅·普通', (898, 585): '斗士·普通'}
    for x, y in factors:
        # a chip is no flat ground
        img[y + 5:y + 19, x - 66:x + 30] = (90, 120, 250)

    def ocr(area, name):
        return [factors[area[:2]]] if name == 'KiboFactor' else fake_ocr.get(name, [])

    rec = kibo_read_inspector(
        img,
        slot_index=0,
        row=0,
        col=0,
        ocr_fn=ocr,
    )
    assert rec.species_name == '菜鸡'
    assert rec.level == 50
    assert rec.stats == {'hp': 'C', 'atk': 'A', 'def': 'C', 'mdef': 'C', 'crit': 'A', 'spd': 'C'}
    assert rec.genes == ['愉快·优良', '坚毅·普通', '斗士·普通']
    assert rec.is_locked is False

    # Shiny species name auto-triggers hard lock in evaluate_kibo
    fake_ocr['KiboNameLvl'] = ['异色幻蝶', '30/60']
    shiny_rec = kibo_read_inspector(
        img,
        slot_index=1,
        ocr_fn=ocr,
    )
    dec = evaluate_kibo(shiny_rec, policy=BoxReleasePolicy())
    assert dec.keep is True and dec.lock is True


def test_occupied_release_count_and_status_pills():
    assert kibo_parse_release_count('已选:0') == 0
    assert kibo_parse_release_count('已选：3') == 3
    assert kibo_parse_release_count('普通文本') is None

    # Uniform parchment slot -> empty; colorful kibo portrait -> occupied
    parchment = np.full((720, 1280, 3), 210, dtype=np.uint8)
    assert not kibo_slot_is_occupied(parchment, 0, 0)
    assert not kibo_slot_has_crown(parchment, 1, 2)
    img = parchment.copy()
    cx, cy = kibo_slot_center(1, 2)
    img[cy - 20:cy, cx - 20:cx] = (30, 120, 220)
    img[cy:cy + 20, cx:cx + 20] = (240, 220, 190)
    assert kibo_slot_is_occupied(img, 1, 2)

    def pill(text):
        return kibo_slot_release_status(parchment, 0, 0, ocr_fn=lambda a, n: [text])

    assert [pill(t) for t in ('特殊', '家园中', '出战中', '420', '')] == ['特殊', '家园中', '出战中', '', '']
    assert [pill(t) for t in ('農園内', '出撃中', '騎乗中', '編成中')] == [
        '家园中', '出战中', '骑乘中', '编队中']
    # any other word under a slot protects it as well, and so does a pill that is not read
    assert pill('展示中') == UNKNOWN_PILL
    img[cy + 45:cy + 63, cx - 40:cx + 40] = (190, 205, 220)
    assert kibo_slot_release_status(img, 1, 2, ocr_fn=lambda a, n: []) == UNKNOWN_PILL


def test_a_player_name_is_no_species():
    img = np.full((720, 1280, 3), 175, dtype=np.uint8)
    names = {}
    for name in ('菜鸡', '我的菜鸡', '大宝贝', '異彩のモルフォーレ70', '莲尾狐'):
        rec = kibo_read_inspector(img, ocr_fn=lambda area, n: [name] if n == 'KiboNameLvl' else [])
        names[name] = ('name' not in rec.unread, rec.is_shiny)
    assert names == {'菜鸡': (True, False), '我的菜鸡': (False, False), '大宝贝': (False, False),
                     '異彩のモルフォーレ70': (True, True), '莲尾狐': (True, False)}


class BoxSim(SimDevice):
    """
    One box: `kibo` {slot: panels}, a panel is what one read of the slot gives, the last one stays. The panel follows
    a tap after `lag` screenshots, the pages of the 放生 mode after `slow` seconds.
    """

    def __init__(self, clock, kibo, lag=0, asks=(), slow=0., monkeypatch=None):
        self.kibo = {slot: list(panels) for slot, panels in kibo.items()}
        self.lag = lag
        self.asks = asks
        self.monkeypatch = monkeypatch
        self.slow, self.queue = slow, []
        self.selected, self.shown, self.wait = None, None, 0
        self.release, self.picked, self.dialog, self.pills = False, [], None, {}
        # The page 放生确认 never opens, or shows other scores
        self.silent, self.page_scores, self.confirm_taps = False, None, 0
        # 返还 of the page (one a kibo if None), what the game asks instead of the page and after its 确认
        self.rewards, self.asks_first, self.asks_after, self.question, self.ok_taps = None, '', '', '', 0
        # The question after 确认 comes with the kibo gone already; an exception right behind the tap
        self.gone_first, self.breaks = False, None
        # Seconds after 确认 with a screen nobody knows
        self.stuck = 0
        # Goes as well although it was not selected
        self.also = []
        # Taps that hit what lies at the same place on another state: 快速选择, 喂食
        self.stray = []
        # The letters of the panel are not to be seen
        self.faded = False
        self.reads = []
        # Names of the pictures of releases that were given up
        self.kept = []
        self._img = np.full((720, 1280, 3), 180, dtype=np.uint8)
        super().__init__(clock)
        base = 'tasks.kibo.box_inspector.'
        monkeypatch.setattr(base + 'save_frame', lambda img, folder, name: self.kept.append(name) or name)
        monkeypatch.setattr(base + 'kibo_read_release_count',
                            lambda img, ocr_fn=None: len(self.picked) if self.release and not self.dialog else None)
        monkeypatch.setattr(base + 'kibo_slot_release_status', lambda img, r, c: self.pills.get((r, c), ''))
        monkeypatch.setattr(base + 'kibo_slot_is_selected', lambda img, r, c: self.selected == (r, c))
        monkeypatch.setattr(base + 'kibo_slot_score', lambda img, r, c: 1000 + 10 * r + c)
        monkeypatch.setattr(base + 'kibo_panel_score',
                            lambda img: 1000 + 10 * self.shown[0] + self.shown[1] if self.shown else 0)
        monkeypatch.setattr(base + 'kibo_stat_grade', lambda img, stat: '' if self.faded else 'C')
        monkeypatch.setattr(base + 'kibo_read_inspector', self.read)
        monkeypatch.setattr(base + 'box_occupied_slots', lambda img: sorted(self.kibo))
        monkeypatch.setattr(base + 'kibo_slot_is_locked', lambda img, r, c: False)
        monkeypatch.setattr(base + 'kibo_slot_has_pill', lambda img, r, c: (r, c) in self.pills)
        monkeypatch.setattr(base + 'release_page_scores', lambda img: sorted(
            1000 + 10 * r + c for r, c in self.picked) if self.page_scores is None else self.page_scores)
        monkeypatch.setattr(base + 'release_page_rewards',
                            lambda img: len(self.picked) if self.rewards is None else self.rewards)

    def key(self, slot):
        """How a selected slot is remembered"""
        return slot

    def let_go(self):
        for slot in [*self.picked, *self.also]:
            self.kibo.pop(slot)
        self.picked, self.release, self.dialog = [], False, 'reward'

    def after(self, **state):
        self.queue.append((self.clock.now + self.slow, state))

    def read(self, image, slot_index=0, row=None, col=None):
        assert self.shown == (row, col), 'the panel of another kibo was read'
        self.reads.append((row, col))
        panels = self.kibo[(row, col)]
        rec = panels.pop(0) if len(panels) > 1 else panels[0]
        return replace(rec, slot_index=slot_index)

    def render(self):
        while self.queue and self.queue[0][0] <= self.clock.now:
            for key, value in self.queue.pop(0)[1].items():
                setattr(self, key, value)
        if self.wait:
            self.wait -= 1
        else:
            self.shown = self.selected
        return self._img

    def on_click(self, button):
        name = getattr(button, 'name', '')
        slot = next((s for s in self.kibo if kibo_slot_button(*s).name == name), None)
        if name == KIBO_RELEASE_BUTTON.name:
            if self.release:
                self.stray.append('quick')
            self.after(release=True)
        elif name == 'RELEASE_MODE_CHECK':
            if not self.release:
                self.stray.append('feed')
            self.after(release=False, picked=[])
        elif name == 'RELEASE_PAGE_CANCEL':
            assert self.dialog == 'release'
            self.after(dialog=None)
        elif name == KIBO_RELEASE_CONFIRM.name:
            self.confirm_taps += 1
            if self.asks_first:
                self.dialog, self.question = 'ask', self.asks_first
            elif not self.silent:
                self.after(dialog='release')
        elif name == 'RELEASE_PAGE_OK':
            assert self.dialog == 'release'
            self.ok_taps += 1
            if not self.asks_after or self.gone_first:
                self.let_go()
            if self.asks_after:
                self.dialog, self.question = 'ask', self.asks_after
            if self.breaks:
                self.dialog, breaks, self.breaks = None, self.breaks, None
                raise breaks
            if self.stuck:
                self.dialog = 'stuck'
                self.queue.append((self.clock.now + self.stuck, {'dialog': None}))
        elif name == 'RELEASE_REWARD_CLOSE':
            if self.dialog != 'reward':
                self.stray.append('late')
            self.after(dialog=None)
        elif slot and self.release:
            if slot in self.asks:
                self.dialog = 'ask'
            else:
                self.after(picked=[*self.picked, self.key(slot)])
                self.selected, self.wait = slot, self.lag
        elif slot:
            self.selected, self.wait = slot, self.lag
        else:
            raise AssertionError(f'{button} tapped')


class SimBox(KiboBoxInspector):
    """The dialogs of the simulated box"""

    # If 确认 of the page may be tapped
    releases = property(None, lambda self, value: self.device.monkeypatch.setattr(
        'tasks.kibo.box_inspector.RELEASE_LANGS', ('cn',) if value else ()))

    def box_index(self):
        return 1

    def appear(self, button, *args, **kwargs):
        device = self.device
        return {'POPUP_CONFIRM': device.dialog == 'ask', 'RELEASE_PAGE_CHECK': device.dialog == 'release',
                'BOX_DIALOG_CHECK': device.dialog == 'release',
                'RELEASE_MODE_CHECK': device.release and not device.dialog,
                'GET_REWARD': device.dialog == 'reward', 'KIBO_BOX_FILTERED': False}[button.name]

    def ui_page_appear(self, page, interval=0):
        return not self.device.dialog

    def dialog_text(self):
        return self.device.question or '该奇波为特殊个体，是否要选择放生？'

    def handle_popup_confirm(self, interval=2):
        assert self.device.question in (REWARDS, REWARDS_JP), 'an unknown question confirmed'
        self.device.let_go()
        return True

    def handle_popup_cancel(self, interval=2):
        self.device.dialog = None
        return True


def plain(**changes):
    base = dict(species_id=500001, species_name='迅狼', genes=['勇敢·普通'], level=2,
                stats={k: 'C' for k in ('hp', 'atk', 'def', 'mdef', 'crit', 'spd')})
    return KiboRecord(**{**base, **changes})


@pytest.fixture
def box(clock, monkeypatch):
    def make(kibo, **kwargs):
        device = BoxSim(clock, kibo, monkeypatch=monkeypatch, **kwargs)
        main = SimBox(Config('template'), device=device)
        main.device.screenshot()
        return main
    return make


class TestInspect:
    def test_waits_for_the_panel_of_the_tapped_kibo(self, box):
        main = box({(0, 0): [plain()], (0, 1): [plain(level=9)]}, lag=6)
        assert main.box_inspect_slot(0, 0).level == 2
        assert main.box_inspect_slot(0, 1).level == 9

    def test_a_part_not_read_is_read_again(self, box):
        main = box({(0, 0): [plain(unread=('grades',)), plain()]})
        assert not main.box_inspect_slot(0, 0).unread
        main = box({(0, 0): [plain(unread=('factors',))]})
        assert main.box_inspect_slot(0, 0).unread == ('factors',)
        assert len(main.device.reads) == 3

    def test_a_panel_that_never_shows_the_kibo(self, box):
        main = box({(0, 0): [plain()]}, lag=10 ** 6)
        assert main.box_inspect_slot(0, 0).unread == ('panel',)


class TestRelease:
    ROW = {(0, 0): [plain()], (0, 1): [plain()], (0, 2): [plain()]}

    def release(self, main, slots, **kwargs):
        cands = [(r, c, main.box_inspect_slot(r, c), 1000 + 10 * r + c) for r, c in slots]
        gone = main.box_safe_release({1: cands}, **{'dry_run': False, **kwargs})
        assert not main.device.release and not main.device.picked and not main.device.dialog
        assert not main.device.stray and main.device.ok_taps <= 1
        return len(gone.get(1, ()))

    @pytest.mark.parametrize('slow', [0., 1.5, 6.])
    def test_the_page_is_compared_and_cancelled(self, box, slow):
        main = box(self.ROW, slow=slow)
        assert self.release(main, [(0, 0), (0, 1)], dry_run=True) == 0
        assert main.device.confirm_taps == 0
        assert self.release(main, [(0, 0), (0, 1)]) == 0
        assert main.device.confirm_taps == 1 and len(main.device.kibo) == 3 and not main.device.ok_taps

    def test_another_game_language_is_not_opened(self, box, monkeypatch):
        main = box(self.ROW)
        monkeypatch.setattr('tasks.kibo.box_inspector.RELEASE_LANGS', ('jp',))
        assert self.release(main, [(0, 0)]) == 0 and not main.device.ok_taps

    def test_the_rewards_of_the_day(self, box):
        """12-25: the page of ten kibo gave 4"""
        main = box(self.ROW)
        main.releases, main.device.rewards = True, 1
        assert self.release(main, [(0, 0), (0, 1)]) == 0
        assert main.release_state == 'rewards' and not main.device.ok_taps
        assert self.release(main, [(0, 0), (0, 1)], respect=False) == 2 and main.release_state == 'released'

    def test_a_question_after_the_page(self, box):
        for text, respect, gone, state in (
                (REWARDS, False, 2, 'released'), (REWARDS, True, 0, 'rewards'),
                ('其中包括高等级奇波', False, 0, 'wrong')):
            main = box(self.ROW)
            main.releases, main.device.asks_after = True, text
            assert self.release(main, [(0, 0), (0, 1)], respect=respect) == gone, text
            assert len(main.device.kibo) == 3 - gone and main.release_state == state

    def test_only_the_question_about_the_rewards_is_confirmed(self):
        assert release_only_rewards(REWARDS) and release_only_rewards(REWARDS_JP)
        for text in ('', '确认要放生吗?', REWARDS + '其中包括高等级奇波', '其中包括特殊奇波,' + REWARDS):
            assert not release_only_rewards(text), text

    def test_a_question_with_the_kibo_gone(self, box):
        """Answered with 取消, the boxes are looked at all the same"""
        for text, state in ((REWARDS, 'rewards'), ('其中包括高等级奇波', 'wrong')):
            main = box(self.ROW)
            main.releases, main.device.asks_after, main.device.gone_first = True, text, True
            assert self.release(main, [(0, 0), (0, 1)]) == 2 and main.release_state == state

    @pytest.mark.parametrize('slow', [1.5, 6., 14.])
    def test_what_came_back_is_closed_with_one_tap(self, box, slow):
        main = box(self.ROW)
        main.releases = True
        ok = main._box_release_ok

        def closes_late(respect):
            main.device.slow = slow
            return ok(respect)
        main._box_release_ok = closes_late
        assert self.release(main, [(0, 0)]) == 1 and main.release_state == 'released'

    def test_a_question_instead_of_the_page_is_never_confirmed(self, box):
        for text, respect, state in (
                (REWARDS, True, 'rewards'), (REWARDS, False, 'rewards'),
                ('高等级奇波', True, 'asked'), (REWARDS + '高等级奇波', False, 'asked')):
            main = box(self.ROW)
            main.releases, main.device.asks_first = True, text
            assert self.release(main, [(0, 0), (0, 1)], respect=respect) == 0, text
            assert len(main.device.kibo) == 3 and main.release_state == state
            assert main.release_question == (text if state == 'asked' else '')

    def test_what_is_gone_is_counted_when_the_way_back_was_not_seen(self, box):
        main = box(self.ROW)
        main.releases, main.device.stuck = True, 45
        assert self.release(main, [(0, 0), (0, 1)]) == 2 and main.release_state == 'wrong'

    def test_another_kibo_is_gone(self, box):
        main = box(self.ROW)
        main.releases, main.device.also = True, [(0, 2)]
        assert self.release(main, [(0, 0)]) == 2 and main.release_state == 'wrong'

    @pytest.mark.parametrize('mark', ['is_shiny', 'is_starlight', 'is_rare', 'is_locked'])
    def test_a_special_or_locked_one_on_the_panel(self, box, mark):
        # The letters are there before the badge: the first look at the panel does not see it
        main = box({(0, 0): [plain(), plain(), plain(**{mark: True})], (0, 1): [plain()]})
        main.releases = True
        assert self.release(main, [(0, 0), (0, 1)]) == 0 and not main.device.confirm_taps

    def test_a_crown_of_any_colour_on_the_panel(self, box):
        main = box({(0, 0): [plain(), plain(), plain(any_crown=True)], (0, 1): [plain()]})
        main.releases = True
        assert self.release(main, [(0, 0), (0, 1)]) == 0 and not main.device.confirm_taps

    @pytest.mark.parametrize('slow', [0., 6.])
    def test_what_is_gone_is_counted(self, box, slow):
        main = box(self.ROW, slow=slow)
        main.releases = True
        assert self.release(main, [(0, 0), (0, 1)]) == 2
        assert list(main.device.kibo) == [(0, 2)] and not main.device.kept

    @pytest.mark.parametrize('scores', [[], [1000], [1000, 1002], [1000, 1000, 1001]])
    def test_a_page_that_differs(self, box, scores, monkeypatch):
        main = box(self.ROW)
        main.device.page_scores = scores
        lines = []
        monkeypatch.setattr('tasks.kibo.box_inspector.logger.warning', lines.append)
        assert self.release(main, [(0, 0), (0, 1)]) == 0 and main.release_state == 'differs'
        assert '不符' in lines[-2] and 'release_differs' in lines[-1] and main.device.kept == ['release_differs']

    @pytest.mark.parametrize('before', [0, 1, 2])
    def test_one_more_is_selected(self, box, before):
        """Left from another time, or by a tap that went elsewhere: nothing goes, and nothing stays selected"""
        main = box(self.ROW)
        main.releases = True
        slots = [(0, 0), (0, 1)]
        cands = [(r, c, main.box_inspect_slot(r, c), 1000 + 10 * r + c) for r, c in slots]
        tap, taps = main.device.on_click, []

        def one_more(button):
            tap(button)
            taps.append((main.device.release, button.name))
            queued = [state['picked'] for _, state in main.device.queue if 'picked' in state]
            if len((queued or [main.device.picked])[-1]) >= before and (0, 2) not in main.device.picked \
                    and button.name != 'RELEASE_MODE_CHECK':
                main.device.after(picked=[*(queued or [main.device.picked])[-1], (0, 2)])
        main.device.on_click = one_more
        assert not main.box_safe_release({1: cands}, dry_run=False)
        assert main.release_state == 'differs' and not main.device.ok_taps and len(main.device.kibo) == 3
        assert not main.device.release and not main.device.picked and not main.device.dialog
        # Nor is a slot tapped again to take its kibo out
        names = [name for release, name in taps if release and name.startswith('KIBO_SLOT')]
        assert len(names) == len(set(names))

    def test_a_second_read_that_differs_keeps_the_kibo(self, box):
        main = box({(0, 0): [plain(), plain(genes=['勇敢·普通', '全能'])], (0, 1): [plain()]})
        main.releases = True
        assert self.release(main, [(0, 0), (0, 1)]) == 1
        assert list(main.device.kibo) == [(0, 0)]

    def test_another_score_keeps_the_kibo(self, box):
        main = box(self.ROW)
        cands = [(0, 0, main.box_inspect_slot(0, 0), 999)]
        assert not main.box_safe_release({1: cands}, dry_run=False) and not main.device.confirm_taps

    @pytest.mark.parametrize('change', [
        {'level': 3}, {'species_name': '菜鸡'}, {'genes': ['全能']}, {'stats': {'hp': 'S'}}])
    def test_another_kibo_on_the_panel_cancels_all(self, box, change):
        # read twice as planned, another one once it is selected
        main = box({(0, 0): [plain()], (0, 1): [plain(), plain(), plain(**change)]})
        main.releases = True
        assert self.release(main, [(0, 0), (0, 1)]) == 0
        assert len(main.device.kibo) == 2 and not main.device.confirm_taps

    def test_a_pill_keeps_the_kibo(self, box):
        main = box(self.ROW)
        main.device.pills = {(0, 0): UNKNOWN_PILL}
        main.releases = True
        assert self.release(main, [(0, 0), (0, 1), (0, 2)]) == 2 and main.release_state == 'released'
        assert sorted(main.device.kibo) == [(0, 0)]

    def test_a_question_about_a_kibo_ends_the_release(self, box):
        """It was taken for an ordinary one, and so were the others"""
        for asks in ([(0, 0)], [(0, 1)], [(0, 2)]):
            main = box(self.ROW, asks=asks)
            main.releases = True
            assert self.release(main, [(0, 0), (0, 1), (0, 2)]) == 0
            assert main.release_state == 'asked' and '特殊个体' in main.release_question
            assert len(main.device.kibo) == 3 and not main.device.confirm_taps

    def test_read_moments_ago(self, box):
        """No second round through the panels, each one is still compared after it was selected"""
        reads = {}
        for again in (True, False):
            main = box(self.ROW)
            main.releases = True
            assert self.release(main, [(0, 0)], again=again) == 1
            reads[again] = len(main.device.reads)
        assert reads[True] == reads[False] + 1
        for change in (dict(is_shiny=True), dict(level=9), dict(is_locked=True), dict(any_crown=True),
                       dict(has_gold_factor=True), dict(genes=['敏锐·优良'], unread=('factors',))):
            main = box({(0, 0): [plain(), plain(**change)]})
            main.releases = True
            assert self.release(main, [(0, 0)], again=False) == 0 and not main.device.confirm_taps
        # What was read then counts as well
        main = box({(0, 0): [plain(is_working=True)]})
        main.releases = True
        assert self.release(main, [(0, 0)], again=False) == 0 and not main.device.confirm_taps

    def test_a_panel_whose_letters_never_show_is_read_all_the_same(self, box):
        main = box({(0, 0): [plain()]})
        main.device.faded = True
        assert main.box_inspect_slot(0, 0).species_name == '迅狼'

    def test_the_bar_is_tapped_once_when_no_page_shows(self, box):
        main = box({(0, 0): [plain()]})
        main.device.silent = True
        assert self.release(main, [(0, 0)]) == 0
        assert main.device.confirm_taps == 1 and main.device.kibo

    def test_a_mode_that_stays_is_left_through_the_main_screen(self, box):
        main = box({(0, 0): [plain()]})
        main.device.release = True
        main.device.on_click = lambda button: None
        way = []
        main.ui_goto_main = lambda: way.append('main')
        main.ui_ensure = way.append
        main.box_release_close()
        assert len(main.device.clicks) == 1 and way[0] == 'main' and len(way) == 2


class TestFrames:
    @image('kibo_grow/box_mutation.webp')
    def test_whole_panel(self, main: UI):
        frame = main.device.image
        assert kibo_slot_is_selected(frame, 0, 4) and not kibo_slot_is_selected(frame, 1, 0)
        assert kibo_slot_score(frame, 0, 4) == kibo_panel_score(frame) == 6367
        rec = kibo_read_inspector(frame, row=0, col=4)
        assert rec.species_name == '小夜蝠' and rec.unread == () and len(rec.genes) == 3
        assert rec.has_gold_factor and not rec.has_crown

    @image('kibo/box_grade_ss.webp')
    def test_grades_by_their_letters(self, main: UI):
        # 「SS 132」 is read as $132 by the OCR
        grades = {stat: kibo_stat_grade(main.device.image, stat) for stat in KIBO_GRADE_POS}
        assert grades == {'hp': 'D', 'atk': 'C', 'def': 'SS', 'mdef': 'A', 'crit': 'F', 'spd': 'B'}
        assert not kibo_stat_grade(np.full((720, 1280, 3), 200, np.uint8), 'hp')

    @image('kibo/box_factor_list.webp')
    def test_name_read_again_without_crown_and_pencil(self, main: UI):
        assert kibo_name_again(main.device.image, '莲尾狐') == '蓬尾狐'
        assert kibo_name_again(main.device.image, '大宝贝') == ''

    @image('kibo/box_last_row.webp')
    def test_slot_at_the_corner_is_selected(self, main: UI):
        frame = main.device.image
        assert [(r, c) for r in range(5) for c in range(6) if kibo_slot_is_selected(frame, r, c)] == [(4, 0)]
        assert not kibo_factor_list(frame)

    @image('kibo/box_factor_new.webp')
    def test_factor_the_tables_do_not_have(self, main: UI):
        rec = kibo_read_inspector(main.device.image, row=3, col=1)
        assert rec.genes == ['顽强斗志', '机敏·优良', '莽撞', '认真·卓越'] and not rec.unread

    @image('kibo/box_factor_list.webp')
    def test_factors_of_the_open_list(self, main: UI):
        frame = main.device.image
        found = kibo_factor_list(frame)
        assert [chip for _, chip in found] == ['other'] * 8
        assert kibo_factor_names(frame, [area for area, _ in found]) == [
            '开朗·优良', '斗士·普通', '敏锐·普通', '顽强·普通', '茁壮·优良', '执著·优良', '洞察力·优良', '灵巧·优良']

    @image('kibo/box_factor_list.webp')
    def test_the_list_completes_a_kibo(self, main: UI, clock):
        class Panel(SimDevice):
            opened, taps = False, []

            def render(self):
                return frame if self.opened else closed

            def on_click(self, button):
                self.taps.append(button.name)
                self.opened = button.name == 'KIBO_FACTOR_OPEN'

        frame = main.device.image
        closed = frame.copy()
        closed[280:700, 226:740] = 90
        box = KiboBoxInspector(config=main.config, device=Panel(clock))
        box.device.screenshot()
        rec = plain(genes=['开朗·优良'], unread=('factors',))
        box.box_factor_list(rec)
        assert len(rec.genes) == 8 and rec.unread == () and box.device.taps == ['KIBO_FACTOR_OPEN', 'KIBO_FACTOR_CLOSE']

    @image('kibo/jp_box.webp')
    def test_jp_special_with_more_factors_than_shown(self, main: UI):
        set_game_lang('jp')
        try:
            frame = main.device.image
            rec = kibo_read_inspector(frame, row=0, col=0)
            # 異彩のモルフォーレ, a rainbow crown, 鋭敏・卓越 in gold in the row the panel cuts off
            assert rec.is_shiny and rec.has_crown and 'factors' in rec.unread
            assert kibo_factor_chips(frame)[2] == ['other', 'gold']
            assert evaluate_kibo(rec).lock
        finally:
            set_game_lang('cn')

    @image('kibo/jp_box.webp')
    def test_gold_crowns_of_the_slots(self, main: UI):
        crowns = [(r, c) for r in range(5) for c in range(6) if kibo_slot_has_crown(main.device.image, r, c)]
        assert crowns == [(0, 3), (0, 4), (0, 5), *((1, c) for c in range(6))]


class TestReleasePage:
    @pytest.mark.parametrize('frame, scores, rewards', [
        # The text detector found one of these three
        ('release_page', [3711, 4155, 5543], 3),
        ('release_page_limit', [3099, 3507, 3683, 3862, 4021, 4099, 4764, 4814, 4935, 5414], 4),
        ('jp_release_confirm', [3915], 1)])
    def test_scores_and_rewards(self, frame, scores, rewards):
        page = image_load(collection(f'kibo/{frame}.webp'))
        assert release_page_scores(page) == scores and release_page_rewards(page) == rewards

    def test_a_dark_kibo_is_no_second_bar(self):
        """12-26 19:11, a 迅狼 among ten kibo was two of them. Here the hat of a 秋日守望者, from a box, same size"""
        page = image_load(collection('kibo/release_page_limit.webp')).copy()
        ten = release_page_kibo(page)
        assert len(ten) == 10 and kibo_score_bars(page, RELEASE_PAGE_X, (165, 612), end=28)
        page[281:390, 350:443] = image_load(collection('kibo/jp_release_selected.webp'))[60:169, 289:382]
        assert len(kibo_score_bars(page, RELEASE_PAGE_X, (165, 612), end=28)) == 11
        assert release_page_kibo(page) == ten
        assert release_page_scores(page) == [3099, 3507, 3862, 4021, 4099, 4764, 4814, 4935, 5414, 6620]

    def test_a_place_that_is_not_read_counts(self):
        page = image_load(collection('kibo/release_page_limit.webp')).copy()
        scores = release_page_scores(page)
        # A bar without its number: a kibo all the same
        page[368:385, 383:430] = 70
        read = release_page_scores(page)
        assert len(read) == 10 and [s for s in read if s not in scores] == read[:1] and read[0] < 100
        # Something on a place of the last row
        page[610:624, 150:180] = 120
        assert len(release_page_scores(page)) == 11

    @image('kibo/release_reward.webp')
    def test_what_came_back_is_closed(self, main: UI):
        assert main.appear(GET_REWARD) and not main.appear(RELEASE_PAGE_CHECK)
        assert release_page_rewards(main.device.image) == 0

    def test_released_kibo_leave_their_slots_empty(self):
        page = image_load(collection('kibo/release_empty_slots.webp'))
        slots = {(r, c) for r in range(5) for c in range(6)}
        assert slots - set(box_occupied_slots(page)) == {(1, 2), (2, 2)}

    def test_a_bronze_crown(self):
        page = image_load(collection('kibo/box_bronze_crown.webp'))
        record = kibo_read_inspector(page, row=2, col=0)
        assert (record.species_name, record.level, record.unread) == ('萤萤', 12, ())
        assert record.any_crown and not record.has_crown
        assert not kibo_panel_crown(image_load(collection('kibo/release_empty_slots.webp')))
        for frame in ('box_factor_list', 'jp_box'):
            assert kibo_panel_crown(image_load(collection(f'kibo/{frame}.webp')))


class TestSpecial:
    def test_a_shining_kibo_without_lock_and_with_a_plain_name(self):
        set_game_lang('jp')
        try:
            page = image_load(collection('kibo/jp_box_special_unlocked.webp'))
            record = kibo_read_inspector(page)
            assert not record.is_locked and not is_shiny_name(record.species_name)
            assert kibo_panel_special(page) and record.is_shiny and evaluate_kibo(record).keep
        finally:
            set_game_lang('cn')

    @pytest.mark.parametrize('frame', ['release_empty_slots', 'box_bronze_crown', 'box_locks', 'box_factor_list'])
    def test_any_other_kibo_has_no_badge(self, frame):
        assert not kibo_panel_special(image_load(collection(f'kibo/{frame}.webp')))

    @image('kibo/jp_release_special_question.webp')
    def test_the_game_asks_about_it(self, main: UI):
        set_game_lang('jp')
        try:
            assert main.appear(POPUP_CONFIRM) and not main.appear(RELEASE_PAGE_CHECK)
        finally:
            set_game_lang('cn')

    def test_locks_in_every_row(self):
        def locks(frame):
            page = image_load(collection(f'kibo/{frame}.webp'))
            return [(r, c) for r in range(5) for c in range(6) if kibo_slot_is_locked(page, r, c)]

        # The top row had 23 gold px of the 22 asked for
        assert locks('box_locks') == [(0, 4), (0, 5), (1, 1), (2, 4), (3, 4)]
        assert locks('box_bronze_crown') == []


def test_a_special_name_two_species_have():
    """There are two 苗鸡 and two 菜鸡: a 星彩 one of them was read as no species at all"""
    for name in ('苗鸡', '菜鸡', '椒鸡'):
        species = kibo_species_named(name)
        assert species is not None and all(kibo_species_named(word + name) == species for word in ('星彩', '异色'))


class TestSigns:
    @staticmethod
    def signs(img):
        return {(r, c): sign for r, c in box_occupied_slots(img) if (
            sign := kibo_slot_sign(img, r, c, pill_above=r > 0 and kibo_slot_has_pill(img, r - 1, c)))}

    def test_new_and_red_marks_say_nothing(self):
        """30 NEW and red "!" each, and in the last one the frame of the slot selected"""
        assert self.signs(image_load(collection('kibo/box_locks.webp'))) == {}
        assert self.signs(image_load(collection('kibo/jp_release_selected.webp'))) == {(3, 3): SIGN_UNKNOWN}

    def test_only_kibo_with_a_pill_reach_so_far(self):
        img = image_load(collection('kibo/jp_release_mode.webp'))
        assert all(kibo_slot_has_pill(img, *slot) for slot in self.signs(img))

    def test_an_outfit(self):
        """菜鸡 3-2-1 wears one (12-26), the other 20 of the house without a pill have no sign"""
        img = image_load(collection('kibo/release_outfit.webp'))
        assert self.signs(img) == {(1, 0): SIGN_OUTFIT}
        assert sum(kibo_slot_has_pill(img, *slot) for slot in box_occupied_slots(img)) == 9

    @pytest.mark.parametrize('shape', ['disc', 'diamond', 'heart', 'cross', 'blue', 'green', 'beside'])
    def test_another_red_sign(self, shape):
        """Of the size of the "!" and at its place, the "!" in another colour, and the "!" with something below it"""
        img = image_load(collection('kibo/box_locks.webp')).copy()
        row, col = 4, 2
        assert kibo_slot_sign(img, row, col) == '' and not kibo_slot_is_locked(img, row, col)
        x, y, red, white = 126 + 104 * col + 37, 114 + 111 * row - 43, (222, 92, 92), (245, 235, 235)
        mark = img[y - 9:y + 10, x - 9:x + 10]
        if shape in ('blue', 'green'):
            mark[:] = mark[..., [2, 1, 0] if shape == 'blue' else [1, 0, 2]]
        elif shape == 'beside':
            img[y + 10:y + 18, x - 2:x + 14] = (90, 120, 200)
        else:
            mark[:] = mark[0, 0]
            if shape == 'diamond':
                cv2.fillPoly(img, [np.array([(x, y - 8), (x + 8, y), (x, y + 8), (x - 8, y)])], red)
            elif shape == 'heart':
                for side in (-3, 3):
                    cv2.circle(img, (x + side, y - 2), 4, red, -1)
                cv2.fillPoly(img, [np.array([(x - 7, y), (x + 7, y), (x, y + 7)])], red)
            else:
                cv2.circle(img, (x, y), 7, red, -1)
            if shape == 'cross':
                cv2.line(img, (x - 3, y - 3), (x + 3, y + 3), white, 2)
                cv2.line(img, (x + 3, y - 3), (x - 3, y + 3), white, 2)
        assert self.signs(img) == {(row, col): SIGN_UNKNOWN}

    @pytest.mark.parametrize('x, y, sign', [
        (-46, -8, SIGN_OUTFIT), (-46, -46, SIGN_UNKNOWN), (34, -46, SIGN_UNKNOWN), (34, -8, SIGN_UNKNOWN)])
    @pytest.mark.parametrize('colour', [(150, 120, 200), (90, 200, 120), (40, 40, 40)])
    def test_any_other_sign(self, x, y, sign, colour):
        """12 by 14 px at each of the corners, on slots with NEW, a red "!", at the edges and in the middle"""
        was = image_load(collection('kibo/box_locks.webp'))
        for row, col in ((0, 0), (2, 2), (4, 2), (4, 5)):
            img = was.copy()
            left, top = 126 + 104 * col + x, 114 + 111 * row + y
            img[top:top + 14, left:left + 12] = colour
            assert self.signs(img) == {(row, col): sign}


class TestReleaseModeJP:
    @image('kibo/jp_release_mode.webp')
    def test_selected_count_in_the_release_button(self, main: UI):
        set_game_lang('jp')
        try:
            assert kibo_read_release_count(main.device.image) == 0
            pills = {(r, c): kibo_slot_release_status(main.device.image, r, c) for r in range(5) for c in range(6)}
            assert [pills[(0, c)] for c in range(6)] == ['骑乘中', '特殊', '家园中', '', '', '']
            assert [pills[(1, c)] for c in range(6)] == ['家园中', '', '', '出战中', '', '特殊']
            assert sum(1 for pill in pills.values() if pill) == 16
        finally:
            set_game_lang('cn')

    def test_misread_pill(self):
        image = np.zeros((720, 1280, 3), np.uint8)
        for text, pill in (('農圓内', '家园中'), ('騎乗申', '骑乘中'), ('出击中', '出战中'), ('冒険', '?'), ('', '')):
            assert kibo_slot_release_status(image, 0, 0, ocr_fn=lambda area, name: [text]) == pill

    @image('kibo/jp_box.webp')
    def test_no_count_outside_release_mode(self, main: UI):
        assert kibo_read_release_count(main.device.image) is None

    @image('kibo/jp_release_mode.webp')
    def test_the_states_are_told_apart(self, main: UI):
        states = {
            'kibo/jp_box.webp': (), 'kibo_grow/box_mutation.webp': (),
            'kibo/jp_release_mode.webp': ('mode',), 'kibo/jp_release_selected.webp': ('mode',),
            'kibo/jp_release_quick.webp': ('card',), 'kibo/jp_release_confirm.webp': ('card', 'page')}
        buttons = {'mode': RELEASE_MODE_CHECK, 'card': BOX_DIALOG_CHECK, 'page': RELEASE_PAGE_CHECK}
        for file, state in states.items():
            main.device.image = image_load(collection(file))
            assert tuple(k for k in ('mode', 'card', 'page') if main.appear(buttons[k])) == state, file
        assert main.appear(RELEASE_PAGE_CANCEL)

    @image('kibo/jp_release_selected.webp')
    def test_the_kibo_selected_is_on_the_panel(self, main: UI):
        set_game_lang('jp')
        try:
            image = main.device.image
            assert kibo_read_release_count(image) == 1 and kibo_slot_is_selected(image, 3, 3)
            assert kibo_panel_score(image) == kibo_slot_score(image, 3, 3) == 3915
            record = kibo_read_inspector(image, row=3, col=3)
            assert record.level == 1 and record.species_id and not record.unread
        finally:
            set_game_lang('cn')

    def test_a_tap_that_comes_too_late_hits_nothing(self):
        def apart(a, b):
            return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]

        quick, confirm, reset = (520, 650, 708, 688), (912, 618, 1161, 659), (781, 650, 827, 690)
        bar = (847, 640, 1175, 688)
        assert apart(KIBO_RELEASE_BUTTON.area, quick)
        assert apart(KIBO_RELEASE_CONFIRM.area, confirm)
        cancel = get_button(RELEASE_PAGE_CANCEL).button
        assert all(apart(cancel, other) for other in (confirm, reset, bar))
