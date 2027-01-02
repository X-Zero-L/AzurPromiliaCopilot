from types import SimpleNamespace

import pytest

from alasio.base.timer import Timer
from alasio.testing.screenshot import image

from assets.base.page.asset import MENU_BACK
from assets.base.popup.asset import POPUP_CONFIRM
from assets.kiboduel.asset import (
    DUEL_AUTO_LOCKED, DUEL_CHECK, DUEL_DEFEAT, DUEL_EDIT, DUEL_EDITOR_GIVE_UP, DUEL_EDITOR_SAVE, DUEL_EXIT,
    DUEL_FIRST, DUEL_FORFEIT_CHECK, DUEL_FORFEIT_CONFIRM, DUEL_PAUSE, DUEL_SLOT_EMPTY, DUEL_START, DUEL_TEAM_SHORT)
from module.base.button import ClickButton, get_button
from module.device.control import TouchBuilder
from module.exception import GameStuckError
from tasks.base.page import page_duel_editor, page_duel_prep, page_duel_result, page_main
from tasks.kiboduel.duel import affordable_cards
from tasks.kiboduel.keywords import DuelStage
from tasks.kiboduel.record import DuelDeck
from tasks.kiboduel.kiboduel import KiboDuel
from tasks.map.keywords import WorldInteraction_34
from tests.conftest import MemoryFile


def clicks(main):
    return [str(c) for c in main.device.clicks]


def still(main, monkeypatch, frames):
    """The same frame every half second, the game counts as stuck after `frames` of them"""
    now = [0.]

    def screenshot():
        now[0] += 0.5
        if now[0] > frames / 2:
            raise GameStuckError
        return main.device.image
    monkeypatch.setattr(main.device, 'screenshot', screenshot)
    monkeypatch.setattr(main.device, 'stuck_record_clear', lambda: None, raising=False)
    monkeypatch.setattr(main.device, 'click_record_clear', lambda: None, raising=False)
    monkeypatch.setattr('alasio.base.timer.time.perf_counter', lambda: 1000 + now[0])
    return now


class TestDuelWorld:
    @image('kiboduel/world_duelist.webp')
    def test_interaction(self, main: KiboDuel):
        # Next to 燎焰 after world_goto: the row 奇波对决·燎焰 right of the character, world_interact 34 奇波对决·{0}
        assert main.is_in_main()
        rows = main.interact_rows(WorldInteraction_34)
        assert [r.matched_keyword for r in rows] == [WorldInteraction_34]
        assert main.interact_row(WorldInteraction_34) is not None

    @image('kiboduel/world_duelist.webp')
    def test_rows(self, main: KiboDuel):
        # The row is found by its icon, the name tells whose it is
        for name in (None, DuelStage.find(1001)):
            row, = main.duel_rows(name)
            x1, y1, x2, y2 = row.button
            assert 780 <= x1 < x2 <= 920 and 350 <= y1 < y2 <= 380
        assert main.duel_rows(DuelStage.find(1002)) == []

    @image('kiboduel/prep_ready.webp')
    def test_no_rows(self, main: KiboDuel):
        assert main.duel_rows() == []

    @image('kiboduel/world_duelist.webp')
    def test_row_ends_the_walk(self, main: KiboDuel):
        main.minimap = SimpleNamespace(position=(1., 2.))
        assert main.is_duelist_near not in main.nav_interrupts()
        main.duel_target, main.duel_other = DuelStage.find(1001), Timer(60)
        assert main.nav_interrupted() == 'is_duelist_near'
        assert main.duel_seen and main.duel_seen_at == (1., 2.)
        # The row of another duelist is read once, not on every frame
        main.duel_target, main.duel_seen = DuelStage.find(1002), False
        assert not main.is_duelist_near() and main.duel_other.started()
        main.duel_target = DuelStage.find(1001)
        assert not main.is_duelist_near() and not main.duel_seen

    @pytest.mark.parametrize('gait', ['', 'walk', 'run'])
    @image('kiboduel/world_duelist.webp')
    def test_row_that_does_not_open(self, main: KiboDuel, gait, monkeypatch):
        now = still(main, monkeypatch, frames=100)
        assert not main.duel_talk(DuelStage.find(1001), timeout=1, gait=gait, limit=20)
        assert main.duel_row_seen and len(main.device.clicks) > 3
        assert now[0] < 25

    @pytest.mark.parametrize('gait', ['', 'walk', 'run'])
    @image('kiboduel/map_floris.webp')
    def test_unknown_page_is_stuck(self, main: KiboDuel, gait, monkeypatch):
        # Neither the world nor the prep page: the records that end a stuck game are left alone
        still(main, monkeypatch, frames=100)
        cleared = []
        monkeypatch.setattr(main.device, 'stuck_record_clear', lambda: cleared.append(1), raising=False)
        monkeypatch.setattr(main, 'handle_story_skip', lambda: False)
        with pytest.raises(GameStuckError):
            main.duel_talk(DuelStage.find(1001), timeout=1, gait=gait)
        assert not cleared

    @image('kiboduel/prep_ready.webp')
    def test_talk_done(self, main: KiboDuel):
        # The prep page ends the talk, nothing is tapped
        assert main.duel_talk()
        assert not main.device.clicks


class TestDuelPrep:
    @image('kiboduel/prep_team_short.webp')
    def test_team_short(self, main: KiboDuel):
        # 6 trial kibo and 2 empty slots: the button reads 编成8只奇波开启对决, not 开始对决
        assert main.appear(DUEL_EDIT)
        assert not main.appear(DUEL_START)
        assert main.appear(DUEL_TEAM_SHORT)

    @image('kiboduel/prep_ready.webp')
    def test_ready(self, main: KiboDuel):
        assert main.appear(DUEL_CHECK)
        assert main.appear(DUEL_EDIT)
        assert main.appear(DUEL_START)
        assert not main.appear(DUEL_TEAM_SHORT)
        assert not main.appear(DUEL_EDITOR_SAVE)


class TestDuelEditor:
    @image('kiboduel/editor_two_empty.webp')
    def test_two_empty(self, main: KiboDuel):
        assert main.appear(DUEL_EDITOR_SAVE)
        assert not main.appear(DUEL_EDIT)
        assert len(main.match_multi(DUEL_SLOT_EMPTY, search=None)) == 2
        cards = main.duel_box_candidates()
        # The trial kibo of the first six cards are in the team, the highest own kibo come first: 菜鸡 Lv.50
        # (second row, third card) and 蓬尾狐 Lv.50 (fourth row, last card)
        assert [level for level, _ in cards[:2]] == [50, 50]
        assert sorted(card.name for _, card in cards[:2]) == ['DUEL_BOX_2_1', 'DUEL_BOX_3_3']
        assert all(not card.name.startswith(('DUEL_BOX_0_0', 'DUEL_BOX_1_0')) for _, card in cards)

        # Another card starts with the points it costs, the two in the team are among them on the other picture
        costs = main.duel_box_points(cards)
        assert costs == {
            'DUEL_BOX_2_1': 2, 'DUEL_BOX_3_1': 2, 'DUEL_BOX_0_2': 2, 'DUEL_BOX_1_2': 2, 'DUEL_BOX_2_2': 2,
            'DUEL_BOX_3_2': 4, 'DUEL_BOX_0_3': 3, 'DUEL_BOX_1_3': 3, 'DUEL_BOX_2_3': 3, 'DUEL_BOX_3_3': 4}
        assert main.duel_points_left() == 17

    @image('kiboduel/prep_ready.webp')
    def test_points_elsewhere(self, main: KiboDuel):
        assert main.duel_points_left() is None

    @image('kiboduel/editor_full.webp')
    def test_full(self, main: KiboDuel):
        assert main.duel_points_left() == 11
        assert main.appear(DUEL_EDITOR_SAVE)
        assert main.match_multi(DUEL_SLOT_EMPTY, search=None) == []


@pytest.mark.parametrize('left, slots, names', [
    # A first 4 needs 4 + 2 + 2, a first 3 or 2 needs 3 + 2 + 2
    (8, 3, 'abcde'), (7, 3, 'cde'), (6, 3, ''), (4, 1, 'abcde'), (3, 1, 'cde'), (0, 1, ''), (-2, 1, ''),
    (None, 3, 'abcdef')])
def test_affordable_cards(left, slots, names):
    cards = [(90 - i, ClickButton((0, 0, 9, 9), name=name)) for i, name in enumerate('abcdef')]
    costs = {'a': 4, 'b': 4, 'c': 3, 'd': 2, 'e': 2}
    assert ''.join(card.name for _, card in affordable_cards(cards, costs, left, slots)) == names
    # No card read: as before
    assert affordable_cards(cards, {}, left, slots) == cards


CN_QUESTION, JP_QUESTION = '是否保存和应用当前设置?', '現在の設定を保存して適用しますか?'
CN_OVER, JP_OVER = (
    '阵容点数超过上限,是否不保存阵容就退出', '編成コストが上限を超えています。編成を保存せずに退出しますか?')


class Editor(KiboDuel):
    """
    The prep page and the deck editor, a look every half second: `short` kibo are missing in the saved deck, `changed`
    is an unsaved change, `reads` what is read of the question about it, look by look, the last one stays. 放弃 keeps
    the saved deck, 保存修改 beside it is never tapped (petDuelEditCore; live on JP 12-24, CN by the data).
    The question about a line-up above its points is the other way round: 取消 stays in the editor, 确认 leaves it.
    After the save the editor shows once more with `again`, the hint of the short deck stays `late` seconds, and for
    good with `refused`
    """
    SHOWN = {'prep': {DUEL_EDIT, DUEL_START}, 'editor': {DUEL_EDITOR_SAVE, MENU_BACK},
             'question': {DUEL_EDITOR_GIVE_UP, POPUP_CONFIRM}, 'duel': {DUEL_FIRST}}

    def __init__(self, page, short=0, changed=False, reads=(CN_QUESTION,), box=9, again=False,
                 late=0., refused=False):
        self.page, self.short, self.changed, self.reads, self.box = page, short, changed, list(reads), box
        self.again, self.late, self.refused, self.hint = again, late, refused, 0.
        self.device = SimpleNamespace(image=self)
        self.taps, self.saved, self.now = [], 0, 1000.
        # Looks at whose kibo are in the deck, and if every name is read
        self.looks, self.known, self.trial, self.config = 0, True, 0, None

    def loop(self, timeout=None, **kwargs):
        for _ in range(40):
            self.now += 0.5
            yield

    def appear(self, button, **kwargs):
        if self.page == 'prep' and (self.short or self.now < self.hint):
            return button in (DUEL_EDIT, DUEL_TEAM_SHORT)
        return button in self.SHOWN[self.page]

    def appear_then_click(self, button, **kwargs):
        if not self.appear(button):
            return False
        self.taps.append(button.name)
        if button is MENU_BACK:
            self.page = 'question' if self.changed else 'prep'
        elif button in (DUEL_EDITOR_GIVE_UP, POPUP_CONFIRM):
            if (self.reads[-1] in (CN_OVER, JP_OVER)) == (button is POPUP_CONFIRM):
                self.page, self.changed = 'prep', False
            else:
                self.page = 'editor'
        else:
            self.page = {DUEL_EDIT: 'editor', DUEL_START: 'duel'}[button]
        return True

    def duel_prep_levels(self):
        return []

    def duel_prep_trial(self):
        assert self.page == 'prep' and self.short
        return [True] * self.trial + [False] * (8 - self.trial)

    def duel_deck_look(self):
        assert self.page == 'prep' and not self.short
        self.looks += 1
        return self.known

    def duel_team_fill(self):
        assert self.page == 'editor'
        if self.box < self.short:
            self.changed = True
            return False
        self.page, self.hint = 'editor' if self.again else 'prep', self.now + self.late
        if self.refused:
            self.changed = self.again
            return not self.again
        else:
            self.short, self.saved = 0, self.saved + 1
        return True


class Filling(KiboDuel):
    """
    The deck editor with `empty` places under the real loops, drags and stuck timer, a look every `look` seconds. A
    drag fills one, or none if the game takes no kibo. The box shows 16 cards, tap number `saves` saves the deck,
    `costs` are the points of the cards, the last one is that of all others, `left` those of the line-up
    """
    def __init__(self, empty, look, takes=True, saves=1, costs=(1,), left=None):
        self.costs, self.left, self.taken = [*costs, *[costs[-1]] * 16][:16], left, []
        self.empty, self.look, self.takes, self.saves = empty, look, takes, saves
        self.interval_timer = {}
        # As in Device
        self.stuck = Timer(60, count=60).start()
        self.device = SimpleNamespace(
            image=None, screenshot=self.screenshot, click=self.click, touch_send=self.dropped,
            stuck_record_clear=self.stuck.reset)
        self.device.touch = TouchBuilder(self.device)
        self.now, self.drags, self.taps, self.config = 1000., 0, 0, None

    def screenshot(self):
        self.now += self.look
        if self.stuck.reached():
            raise GameStuckError

    def appear(self, button, interval=0, **kwargs):
        if interval and not self.get_interval_timer(button, interval=interval, renew=True).reached():
            return False
        # An asset or its button, as in ModuleBase
        shown = get_button(button) == get_button(DUEL_EDITOR_SAVE if self.taps < self.saves else DUEL_EDIT)
        if shown and interval:
            self.get_interval_timer(button, interval=interval).reset()
        return shown

    def click(self, button):
        assert get_button(button) == get_button(DUEL_EDITOR_SAVE) and self.taps < self.saves and not self.empty
        self.stuck.reset()
        self.taps += 1

    def match_multi(self, button, **kwargs):
        assert button is DUEL_SLOT_EMPTY
        return [ClickButton((600, 600, 640, 640), name='slot')] * self.empty

    def duel_box_candidates(self):
        return [(80 - i, ClickButton((60, 200, 100, 240), name=f'card {i}')) for i in range(16)
                if i not in self.taken]

    def duel_box_points(self, cards):
        return {card.name: self.costs[int(card.name[5:])] for _, card in cards}

    def duel_points_left(self):
        return self.left

    def duel_drag(self, source, target):
        super().duel_drag(source, target)
        if self.takes:
            self.taken.append(int(source.name[5:]))
            if self.left is not None:
                self.left -= self.costs[self.taken[-1]]

    def dropped(self, builder):
        builder.clear()
        self.drags += 1
        self.empty -= self.takes


class TestEditorLeft:
    @pytest.fixture(autouse=True)
    def patched(self, monkeypatch):
        self.mains = []
        monkeypatch.setattr('tasks.kiboduel.duel.read_dialog',
                            lambda image: image.reads.pop(0) if len(image.reads) > 1 else image.reads[0])
        monkeypatch.setattr('tasks.kiboduel.duel.save_frame', lambda *args, **kwargs: 'frame')
        self.deck = DuelDeck(MemoryFile())
        self.deck.time = 1000
        monkeypatch.setattr(DuelDeck, 'for_config', lambda config: self.deck)
        monkeypatch.setattr('alasio.base.timer.time.perf_counter',
                            lambda: self.mains[-1].now if self.mains else 1000.)

    def editor(self, *args, **kwargs):
        self.mains.append(Editor(*args, **kwargs))
        return self.mains[-1]

    def test_opened_by_a_tap(self):
        # Nobody here opened it: what was changed in it is not saved
        for changed in (False, True):
            main = self.editor('editor', changed=changed)
            assert main.duel_start() and not main.saved
            assert main.taps == ['MENU_BACK', *['DUEL_EDITOR_GIVE_UP'] * changed, 'DUEL_START']

    def test_short(self):
        main = self.editor('prep', short=1)
        assert main.duel_start() and main.saved == 1
        assert main.taps == ['DUEL_EDIT', 'DUEL_START']
        # Open and short: left first, opened again for the place that is empty in the saved deck
        main = self.editor('editor', short=1, changed=True)
        assert main.duel_start() and main.saved == 1
        assert main.taps == ['MENU_BACK', 'DUEL_EDITOR_GIVE_UP', 'DUEL_EDIT', 'DUEL_START']

    @pytest.mark.parametrize('known, looks', [(True, 1), (False, 2)])
    def test_deck_look(self, known, looks):
        # Before the duel, once more if a name was not read, then the duel starts anyway
        main = self.editor('prep')
        main.known = known
        assert main.duel_start() and main.looks == looks and main.taps == ['DUEL_START']

    def test_deck_look_lesson(self):
        # The deck of a lesson is not the player's, nobody is looked for there
        main = self.editor('prep')
        assert main.duel_start(lesson=True) and not main.looks and main.taps == ['DUEL_START']

    @pytest.mark.parametrize('trial, time', [(0, 0), (6, 1000)])
    def test_deck_filled(self, trial, time):
        # Who stands in the player's own deck is not known any more, one filled up for a trial duel is another deck
        main = self.editor('prep', short=2)
        main.trial = trial
        assert main.duel_start() and main.saved == 1 and self.deck.time == time

    def test_shown_again(self):
        # The deck is saved: left once more, the duel goes on
        main = self.editor('prep', short=1, again=True)
        assert main.duel_start() and main.saved == 1
        assert main.taps == ['DUEL_EDIT', 'MENU_BACK', 'DUEL_START']

    @pytest.mark.parametrize('late', [1.5, 4.])
    def test_hint_late(self, late):
        # The hint of the short deck goes a moment after the save: the editor stays closed
        main = self.editor('prep', short=1, late=late)
        assert main.duel_start() and main.saved == 1
        assert main.taps == ['DUEL_EDIT', 'DUEL_START']

    @pytest.mark.parametrize('again, left', [(False, []), (True, ['MENU_BACK', 'DUEL_EDITOR_GIVE_UP'])])
    def test_stays_short(self, again, left):
        # The save did nothing: no duel, the editor is not opened a second time
        main = self.editor('prep', short=1, refused=True, again=again)
        assert not main.duel_start() and not main.saved
        assert main.page == 'prep' and main.taps == ['DUEL_EDIT', *left] and main.now < 1010

    def test_fill_slow(self):
        # The limit is 90 s and 180 looks, both: a slow device fills all eight places
        main = Filling(empty=8, look=15.)
        self.mains.append(main)
        assert main.duel_team_fill() and main.taps == 1
        assert main.drags == 8 and main.now > 1090

    @pytest.mark.parametrize('look', [0.3, 1., 10.])
    def test_fill_ends(self, look):
        # No kibo is taken: every card is tried once, nothing is saved, and the game does not count as stuck
        main = Filling(empty=2, look=look, takes=False)
        self.mains.append(main)
        assert not main.duel_team_fill() and not main.taps
        assert main.drags == 16

    @pytest.mark.parametrize('look', [0.3, 1., 10.])
    @pytest.mark.parametrize('saves, taps', [(1, 1), (4, 4), (99, 4)])
    def test_save_taps(self, look, saves, taps):
        # A save the game refuses is not tapped to the click limit (12), duel_start() leaves the editor
        main = Filling(empty=1, look=look, saves=saves)
        self.mains.append(main)
        assert main.duel_team_fill() == (saves <= taps) and main.taps == taps
        assert main.appear(DUEL_EDITOR_SAVE) == (saves > taps)

    def test_fill_points(self):
        # Issue #105: 2 trial kibo of 5 points, the six highest ones cost 6 each and 25 points are left
        main = Filling(empty=6, look=0.5, costs=(6, 6, 6, 6, 6, 6, 5, 4, 3, 2), left=25)
        self.mains.append(main)
        assert main.duel_team_fill() and main.taps == 1
        assert main.left == 0 and main.taken == [0, 1, 2, 8, 9, 10]

    def test_fill_points_short(self):
        # No way to fill it: nothing is dragged, nothing is saved
        main = Filling(empty=6, look=0.5, costs=(6, 5), left=25)
        self.mains.append(main)
        assert not main.duel_team_fill() and not main.taps and not main.drags and main.now < 1010

    def test_box_empty(self):
        main = self.editor('prep', short=3, box=1)
        assert not main.duel_start() and not main.saved
        assert main.page == 'prep' and main.taps == ['DUEL_EDIT', 'MENU_BACK', 'DUEL_EDITOR_GIVE_UP']

    @pytest.mark.parametrize('reads', [
        (CN_QUESTION,), (JP_QUESTION,), ('', CN_QUESTION), ('', '是否', '是否保存', CN_QUESTION)])
    def test_question(self, reads):
        # The text fades in
        main = self.editor('editor', changed=True, reads=reads)
        assert main.duel_editor_leave() and main.taps == ['MENU_BACK', 'DUEL_EDITOR_GIVE_UP']

    @pytest.mark.parametrize('reads', [(CN_OVER,), (JP_OVER,), ('', '阵容点数', CN_OVER)])
    def test_over_the_points(self, reads):
        # Issue #105: 取消 is where 放弃 was and stays in the editor, its arrow asks again
        main = self.editor('editor', changed=True, reads=reads)
        assert main.duel_editor_leave() and main.taps == ['MENU_BACK', 'POPUP_CONFIRM']
        main = self.editor('prep', short=1, refused=True, again=True, reads=reads)
        assert not main.duel_start() and not main.saved and main.page == 'prep'
        assert main.taps == ['DUEL_EDIT', 'MENU_BACK', 'POPUP_CONFIRM']

    def test_other_question(self):
        # Its left button may do anything
        main = self.editor('editor', changed=True, reads=['是否放弃对决?'])
        assert not main.duel_start() and main.page == 'question' and main.taps == ['MENU_BACK']

    @image('kiboduel/editor_full.webp')
    def test_arrow(self, main: KiboDuel):
        assert main.appear(MENU_BACK) and not main.appear(DUEL_EDITOR_GIVE_UP)

    @image('kiboduel/jp_editor_question.webp')
    def test_give_up(self, main: KiboDuel):
        # 諦める left, 変更を保存 right from x 752 on
        assert not main.appear(DUEL_EDIT) and not main.appear(DUEL_EDITOR_SAVE) and not main.appear(MENU_BACK)
        assert main.appear_then_click(DUEL_EDITOR_GIVE_UP)
        x1, y1, x2, y2 = main.device.clicks[-1].button
        assert 580 < x1 < x2 < 735 and 442 < y1 < y2 < 482

    @image('base/popup_confirm.webp')
    def test_give_up_cn(self, main: KiboDuel):
        # The same dialog on CN with another question: its X is in the same place, so 放弃 of the deck is there by the
        # data (pageCommonTip), not seen live on CN
        assert main.appear(DUEL_EDITOR_GIVE_UP)


class TestDuelBattle:
    @image('kiboduel/battle.webp')
    def test_battle(self, main: KiboDuel):
        # Auto battle is locked below the region level III
        assert main.appear(DUEL_PAUSE)
        assert main.appear(DUEL_AUTO_LOCKED)
        assert not main.is_in_main()
        # A duel left running: any task's popup handling pauses it to give it up
        assert main.ui_additional()
        assert clicks(main) == ['DUEL_PAUSE']

    @image('kiboduel/forfeit_dialog.webp')
    def test_forfeit_dialog(self, main: KiboDuel):
        # 是否放弃对决？ with 取消 / 放弃对决: not the 提示 dialog, the duel leftover handler confirms it
        assert main.appear(DUEL_FORFEIT_CHECK)
        assert main.appear(DUEL_FORFEIT_CONFIRM)
        assert not main.appear(POPUP_CONFIRM)
        assert main.ui_additional()
        assert clicks(main) == ['DUEL_FORFEIT_CONFIRM']

    @image('kiboduel/defeat.webp')
    def test_defeat(self, main: KiboDuel):
        assert main.appear(DUEL_DEFEAT)
        assert main.appear(DUEL_EXIT)


def test_duels_needed():
    from tasks.kiboduel.kiboduel import duels_needed
    # Monday, nothing done: one today, the weekly is reached on the days left
    assert duels_needed(daily=1, weekly=3, days_left=6) == 1
    # Saturday with the week untouched: two today, one on Sunday
    assert duels_needed(daily=1, weekly=3, days_left=1) == 2
    # Sunday: the whole week at once
    assert duels_needed(daily=1, weekly=3, days_left=0) == 3
    # Done today, the weekly will be reached on the next days
    assert duels_needed(daily=0, weekly=2, days_left=3) == 0
    # Weekly done, the daily still wants its one
    assert duels_needed(daily=1, weekly=0, days_left=5) == 1


class TestDuelPages:
    @image('kiboduel/level_up.webp')
    def test_level_up(self, main: KiboDuel):
        clicks = []
        main.device.click = lambda button: clicks.append(str(button))
        assert main.handle_duel_level_up() and clicks == ['CLICK_BLANK_CONTINUE']
        # Not twice at once
        assert not main.handle_duel_level_up() and len(clicks) == 1

    @image('kiboduel/prep_ready.webp')
    def test_no_level_up(self, main: KiboDuel):
        assert not main.handle_duel_level_up()

    @image('kiboduel/prep_ready.webp')
    def test_prep(self, main: KiboDuel):
        assert main.ui_get_current_page() == page_duel_prep
        assert page_main in page_duel_prep.links

    @image('kiboduel/editor_two_empty.webp')
    def test_editor(self, main: KiboDuel):
        assert main.ui_get_current_page() == page_duel_editor
        assert page_duel_prep in page_duel_editor.links

    @image('kiboduel/defeat.webp')
    def test_result(self, main: KiboDuel):
        assert main.ui_get_current_page() == page_duel_result
        assert page_duel_result.links[page_main] == DUEL_EXIT


class TestDuelMapGuide:
    @image('kiboduel/map_guide_deselect.webp')
    def test_deselect_bubble(self, main: KiboDuel):
        # The tutorial of the first visit of the map (another player's error report 12-21): 请取消选择这位对决者 right
        # of 燎焰, the back key and taps on the map are ignored, the duelist of the bubble is tapped
        main.duel_map_deselect()
        assert clicks(main) == ['DUEL_MAP_GUIDE_DUELIST']
        assert 128 <= main.device.clicks[0].area[1] <= 141 <= main.device.clicks[0].area[3]

    @image('kiboduel/map_tier1.webp')
    def test_no_bubble(self, main: KiboDuel):
        assert not main.duel_map_guide_deselect()


class TestDuelDifficultyPicker:
    @staticmethod
    def _picker_frame(selected='normal'):
        import numpy as np
        img = np.full((720, 1280, 3), 40, dtype=np.uint8)
        # Gold confirm button at (460, 620, 820, 668) in RGB (~(240, 200, 90))
        img[620:668, 460:820] = (240, 205, 95)
        # Left card (easy): x=500..605, right card (normal): x=675..780
        img[260:540, 500:605] = (235, 235, 235) if selected == 'easy' else (88, 91, 91)
        img[220:500, 675:780] = (235, 235, 235) if selected == 'normal' else (88, 91, 91)
        return img

    @image('kiboduel/prep_ready.webp')
    def test_match_and_handle_difficulty_select_then_confirm(self, main: KiboDuel, monkeypatch):
        from types import SimpleNamespace
        from tasks.kiboduel.duel import (
            OCR_DUEL_DIFFICULTY, duel_difficulty_card_selected, has_duel_difficulty_confirm,
            match_duel_difficulty_card,
        )
        from tasks.kiboduel.keywords import DuelStage_1001, DuelStage_1079

        boxes = [
            ((522, 355, 582, 375), '简单难度'),
            ((699, 318, 756, 336), '普通难度'),
            ((511, 510, 592, 529), '推荐等级:20'),
            ((685, 474, 766, 494), '推荐等级:70'),
        ]
        # CN and JP difficulty matching
        assert match_duel_difficulty_card(boxes, stage=DuelStage_1001) == ((522, 355, 582, 375), '简单难度')
        assert match_duel_difficulty_card(boxes, stage=DuelStage_1079) == ((699, 318, 756, 336), '普通难度')
        jp_boxes = [
            ((522, 355, 582, 375), '難易度：簡単'),
            ((699, 318, 756, 336), '難易度：普通'),
        ]
        assert match_duel_difficulty_card(jp_boxes, stage=DuelStage_1001)[0] == (522, 355, 582, 375)
        assert match_duel_difficulty_card(jp_boxes, stage=DuelStage_1079)[0] == (699, 318, 756, 336)

        monkeypatch.setattr(
            OCR_DUEL_DIFFICULTY, 'detect_and_ocr',
            lambda img: [SimpleNamespace(box=b, ocr_text=t) for b, t in boxes],
        )

        # Frame 1: 普通难度 is pre-selected, target is 简单难度 (DuelStage_1001) -> clicks left card
        main.device.image = self._picker_frame(selected='normal')
        assert has_duel_difficulty_confirm(main.device.image)
        assert not duel_difficulty_card_selected(main.device.image, (522, 355, 582, 375))
        assert duel_difficulty_card_selected(main.device.image, (699, 318, 756, 336))
        assert main.handle_duel_difficulty(stage=DuelStage_1001) is True
        assert clicks(main) == ['DUEL_DIFFICULTY_CARD']
        assert 500 <= main.device.clicks[0].area[0] <= 550

        # Frame 2: 简单难度 is now selected -> clicks gold confirm button
        main.device.image = self._picker_frame(selected='easy')
        main.device.clicks.clear()
        assert main.handle_duel_difficulty(stage=DuelStage_1001) is True
        assert clicks(main) == ['DUEL_DIFFICULTY_CONFIRM']

    @image('kiboduel/prep_ready.webp')
    def test_no_false_positive_on_prep_page(self, main: KiboDuel):
        assert main.handle_duel_difficulty() is False
