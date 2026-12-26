"""快捷编队: whose card is whose, by the names as the OCR reads them, and the squad filled with them"""
from types import SimpleNamespace

import pytest

from module.base.lang import set_game_lang
from module.config.config import Config
from tasks.combat.keywords import CharacterKit
from tasks.planner.model import AVATAR
from tasks.planner.scan import OCR_CHAR_NAME, kit_name, match_non_avatar_kit
from tasks.tool import team
from tasks.tool.team import TeamSet, name_likeness, resolve_card_names

# The nickname of a player, on the card of the protagonist
NICK = 'あおいそら'


@pytest.fixture
def jp():
    set_game_lang('jp')
    yield
    set_game_lang('cn')


@pytest.mark.parametrize('lang', ['cn', 'jp'])
def test_names_stay_different(lang):
    set_game_lang(lang)
    try:
        kits = [kit for kit in CharacterKit.all() if kit.cn != AVATAR]
        assert all(len(kit_name(kit)) >= 2 for kit in kits)
        assert len({kit_name(kit) for kit in kits}) == len(kits)
        for kit in kits:
            assert match_non_avatar_kit(getattr(kit, lang)) == kit
    finally:
        set_game_lang('cn')


@pytest.mark.parametrize('text, name', [
    # As read on JP frames of 12-26
    ('メイブル', '枫糖'), ('リリイ', '莉莉'), ('デララ', '忒拉拉'), ('ベイペイ', '佩佩'), ('ペイベイ', '佩佩'),
    # One letter wrong, of three at least
    ('リリi', '莉莉'), ('キャスペノ', '姬瑟贝露'), ('カタノ', '卡塔露'),
    # A piece of a name, another length, a nickname
    ('ノ', None), ('リン', None), (NICK, None), ('星臨者', None), ('', None),
])
def test_misread_on_jp(jp, text, name):
    kit = match_non_avatar_kit(text)
    assert (kit.cn if kit is not None else None) == name


def test_cn_name_on_cn():
    assert match_non_avatar_kit('涂山小王').cn == '涂山小玉'
    # The names of the other client are no measure for a slip
    assert match_non_avatar_kit('リリイ') is None


def test_like_a_character_on_jp(jp, monkeypatch):
    # The planner does not take a misread for the protagonist
    monkeypatch.setattr(OCR_CHAR_NAME, 'like_kit', False)
    for text, like in (('ノグ', True), ('テンプ', False), (NICK, False)):
        assert OCR_CHAR_NAME.format_result(text) is None and OCR_CHAR_NAME.like_kit is like


class TestProtagonist:
    """The card of no character is the protagonist's. A misread one is of no character either"""

    ROW = ['塗山小玉', 'メーツァ', NICK, 'メイブル', 'リリイ', 'アニス', 'ノ']
    NAMES = ['涂山小玉', '米砂', AVATAR, '枫糖', '莉莉', '艾妮丝', '诺诺']

    def test_live_row(self, jp):
        assert resolve_card_names(self.ROW) == self.NAMES

    def test_misread_with_latin_letters(self, jp):
        # Was the protagonist, for its latin letter
        row = [*self.ROW[:4], 'リy', *self.ROW[5:]]
        assert resolve_card_names(row)[2] == AVATAR
        assert name_likeness('リy') > name_likeness(NICK)

    def test_read_before(self, jp):
        # Nothing of a name is left of it, but it was read a moment ago
        row = [*self.ROW[:4], 'UU', *self.ROW[5:]]
        assert resolve_card_names(row)[4] == AVATAR
        assert resolve_card_names(row, ['', '', '', '', '莉莉', '', '']) == self.NAMES

    def test_piece_of_a_name(self, jp):
        assert resolve_card_names([NICK, 'グ']) == [AVATAR, ''] == resolve_card_names(['グ', NICK])[::-1]

    def test_double_letter(self):
        assert resolve_card_names(['芃', '寒悠', '莉']) == ['芃芃', '寒悠悠', '莉莉']

    @pytest.mark.parametrize('nick', ['莉莉~', '★莉莉★', '莉莉。'])
    def test_nickname_is_a_character_and_a_symbol(self, nick):
        # Both read as 莉莉, in whatever order they lie
        assert resolve_card_names(['末音', nick, '莉莉']) == ['末音', AVATAR, '莉莉']
        assert resolve_card_names(['莉莉', nick, '末音']) == ['莉莉', AVATAR, '末音']

    def test_nickname_of_latin_letters(self):
        assert resolve_card_names(['末音', '木昔', 'Wanderer', '夏儿']) == ['末音', '', AVATAR, '夏儿']


class Editor(TeamSet):
    """
    快捷编队 with a row of cards: (name read on it, name read once it is chosen). A tap on a card puts it into the slot
    tapped before and takes out who was there, one on a card that is chosen for the slot takes it out.
    """

    def __init__(self, monkeypatch, cards, chosen):
        device = SimpleNamespace(screenshot=lambda: None, click=self.tap, image=None)
        super().__init__(Config('template'), device=device)
        self.cards, self.chosen = cards, dict(chosen)
        self.slot, self.taps = 0, []
        monkeypatch.setattr(team, 'OCR_TEAM_CELLS', [
            [SimpleNamespace(ocr_single_line=lambda image, c=c: self.read(c)) for c in range(team.CARD_COLS)]
            for _ in range(team.CARD_ROWS)])
        monkeypatch.setattr(team, 'learn_name', lambda name: None)

    def read(self, col):
        return self.cards[col][col in self.chosen.values()]

    def team_cell_has_card(self, row, col):
        return row == 0 and col < len(self.cards)

    def team_badge_read(self, card):
        return next((slot for slot, col in self.chosen.items() if col == card.col), 0)

    def team_settle(self, seconds=1.):
        pass

    def tap(self, button):
        if str(button).startswith('TEAM_SLOT_'):
            self.slot = int(str(button)[-1])
            return
        x1, _, x2, _ = button.button
        col = round(((x1 + x2) / 2 - team.CARD_X0) / team.CARD_DX)
        self.taps.append(col)
        if self.chosen.get(self.slot) == col:
            del self.chosen[self.slot]
        else:
            self.chosen[self.slot] = col


class TestFill:
    WANT = ['涂山小玉', '米砂', '星临者']

    def cards(self, lily=('リリイ', 'リリィ'), nick=(NICK, NICK)):
        return [('塗山小玉',) * 2, ('メーツァ',) * 2, nick, ('メイブル',) * 2, lily, ('ノノ', '')]

    def test_live(self, jp, monkeypatch):
        main = Editor(monkeypatch, self.cards(), {1: 0, 2: 1})
        assert main.team_fill(self.WANT) and main.chosen == {1: 0, 2: 1, 3: 2} and main.taps == [2]

    def test_complete_already(self, jp, monkeypatch):
        main = Editor(monkeypatch, self.cards(), {1: 0, 2: 1, 3: 2})
        assert main.team_fill(self.WANT) and not main.taps

    def test_misread_that_reads_right_once_chosen(self, jp, monkeypatch):
        # JP live 12-26: 莉莉 was taken for the protagonist, once chosen she read as herself and another card was the
        # protagonist, then she was again, four times. What was read once counts
        main = Editor(monkeypatch, self.cards(lily=('UU', 'リリィ')), {1: 0, 2: 1})
        assert main.team_fill(self.WANT) and main.chosen[3] == 2 and main.taps == [4, 2]

    @pytest.mark.parametrize('dark', ['', 'ノ'])
    def test_name_that_is_not_read_once_chosen(self, jp, monkeypatch, dark):
        # The number on the card tells that it is in the slot: no second tap, it would take the character out
        main = Editor(monkeypatch, self.cards(lily=('リリィ', dark)), {1: 0, 2: 1})
        main._team_named = {}
        assert main.team_fill(['涂山小玉', '米砂', '莉莉']) and main.taps == [4]
        main = Editor(monkeypatch, self.cards(nick=(NICK, dark)), {1: 0, 2: 1})
        assert main.team_fill(self.WANT) and main.taps == [2]

    def test_somebody_else_in_the_slot(self, jp, monkeypatch):
        main = Editor(monkeypatch, self.cards(), {1: 0, 2: 1, 3: 3})
        assert main.team_fill(self.WANT) and main.chosen[3] == 2 and main.taps == [2]

    @pytest.mark.parametrize('dark', ['リリィ', ''])
    def test_nickname_is_a_character_and_a_symbol(self, jp, monkeypatch, dark):
        # Also while the character is chosen and its own card is not read
        main = Editor(monkeypatch, self.cards(lily=('リリィ', dark), nick=('リリィ~',) * 2), {1: 0, 2: 1})
        assert main.team_fill(self.WANT) and main.chosen[3] == 2 and main.taps == [2]
        assert main.team_fill(['涂山小玉', '米砂', '莉莉']) and main.chosen[3] == 4 and main.taps == [2, 4]

    def test_not_on_the_cards(self, jp, monkeypatch):
        main = Editor(monkeypatch, self.cards(), {1: 0, 2: 1})
        assert not main.team_fill(['涂山小玉', '米砂', '源千代']) and not main.taps

    def test_cards_of_another_order(self, jp, monkeypatch):
        # What was read counts for the cards as they lie
        main = Editor(monkeypatch, self.cards(), {})
        main.team_cards_read()
        main.cards = main.cards[::-1]
        assert [card.name for card in main.team_cards_read()] == ['诺诺', '莉莉', '枫糖', '星临者', '米砂', '涂山小玉']
