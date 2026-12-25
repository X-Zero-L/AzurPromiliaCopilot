from alasio.testing.screenshot import image

from assets.affinity.asset import (
    AFFINITY_CHECK, AFFINITY_REWARD, BOND_CHECK, GIFT_CONFIRM, GIFT_OPTION, GIFT_PANEL_CHECK)
from assets.base.page.asset import MENU_BACK, MENU_CLOSE
from assets.grow.character.asset import CHARACTER_CHECK
from tasks.base.page import page_character
from tasks.affinity.affinity import OCR_AFFINITY_EXP, OCR_GIFTS_LEFT, Affinity, card_quantity
from tasks.affinity.plan import badge_exp


def exp_of(main):
    return badge_exp(*OCR_AFFINITY_EXP.ocr_single_line(main.device.image)[::2])


def cards_of(main):
    return [(c.gift.cn, c.count, c.liked) for c in main.gift_cards_read()]


def left_of(main):
    return OCR_GIFTS_LEFT.ocr_single_line(main.device.image)


class TestAffinityPage:
    @image('affinity/page_reward_dot.webp')
    def test_reward_dot(self, main: Affinity):
        # 兰香子 with the rewards of levels 2 and 4 waiting
        assert main.match_white(AFFINITY_CHECK)
        assert main.appear(AFFINITY_REWARD)
        assert main.appear(GIFT_OPTION)
        assert main.appear(MENU_BACK)
        assert not main.appear(GIFT_PANEL_CHECK)
        assert exp_of(main) == 12862

    @image('affinity/page_plain.webp')
    def test_plain(self, main: Affinity):
        # 源千代, another background
        assert main.match_white(AFFINITY_CHECK)
        assert not main.appear(AFFINITY_REWARD)
        assert main.appear(GIFT_OPTION)
        assert exp_of(main) == 1050

    @image('affinity/bond_panel.webp')
    def test_bond_panel(self, main: Affinity):
        assert main.appear(BOND_CHECK)
        assert main.appear(MENU_CLOSE)
        assert not main.match_white(AFFINITY_CHECK)

    @image('affinity/bond_panel_warm.webp')
    def test_bond_panel_over_a_bright_scene(self, main: Affinity):
        # 12-20 03:25: the panel is translucent, over a warm scene its colour is off while the shape is the same; the
        # panel stayed open until GameStuckError
        assert not main.appear(BOND_CHECK)
        assert main.match_template(BOND_CHECK)
        assert main.appear(MENU_CLOSE)

    @image('affinity/gift_line.webp')
    def test_voice_line(self, main: Affinity):
        # After ✓: the panel is hidden while she speaks, the badge shows the new affinity
        assert main.match_white(AFFINITY_CHECK)
        assert not main.appear(GIFT_PANEL_CHECK)
        assert not main.appear(GIFT_OPTION)
        assert exp_of(main) == 12982


class TestGiftPanel:
    @image('affinity/gift_one.webp')
    def test_one_card(self, main: Affinity):
        assert main.appear(GIFT_PANEL_CHECK)
        assert not main.appear(GIFT_CONFIRM)
        assert left_of(main) == (10, 0, 10)
        assert cards_of(main) == [('苗鸡玩偶', 15, True)]

    @image('affinity/gift_three.webp')
    def test_three_cards(self, main: Affinity):
        assert left_of(main) == (10, 0, 10)
        assert cards_of(main) == [('手捧花束', 1, True), ('苗鸡玩偶', 14, False), ('红宝虫手帕', 1, False)]

    @image('affinity/gift_liked.webp')
    def test_liked(self, main: Affinity):
        assert left_of(main) == (9, 1, 10)
        assert cards_of(main) == [('苗鸡玩偶', 14, True), ('红宝虫手帕', 1, False)]

    @image('affinity/gift_none_liked.webp')
    def test_none_liked(self, main: Affinity):
        assert left_of(main) == (9, 1, 10)
        assert cards_of(main) == [('苗鸡玩偶', 14, False), ('红宝虫手帕', 1, False)]

    @image('affinity/gift_zero.webp')
    def test_zero_left(self, main: Affinity):
        # the 0 of 0/10 is red
        assert left_of(main) == (0, 10, 10)
        assert cards_of(main) == [('苗鸡玩偶', 5, True), ('红宝虫手帕', 1, False)]


class TestQuantityBar:
    @image('affinity/gift_counter.webp')
    def test_centre(self, main: Affinity):
        assert main.appear(GIFT_CONFIRM)
        card = main.gift_cards_read()[0]
        letter, _, _ = card_quantity(card.x)
        assert letter.ocr_single_line(main.device.image) == 1

    @image('affinity/gift_counter_left.webp')
    def test_left_card(self, main: Affinity):
        assert main.appear(GIFT_CONFIRM)
        card = main.gift_cards_read()[0]
        assert card.gift.cn == '手捧花束'
        letter, plus, _ = card_quantity(card.x)
        assert letter.ocr_single_line(main.device.image) == 1
        # + of the bar above the card, measured at x 548-596
        assert plus.area[0] <= 572 <= plus.area[2]

    @image('affinity/gift_max.webp')
    def test_max(self, main: Affinity):
        assert main.appear(GIFT_CONFIRM)
        card = main.gift_cards_read()[0]
        letter, _, _ = card_quantity(card.x)
        assert letter.ocr_single_line(main.device.image) == 7

    @image('affinity/gift_counter_skirt.webp')
    def test_tick_over_bright_background(self, main: Affinity):
        # 源千代 with four gifts: the tick of the bar is over her belt, its translucent rim changes colour
        # (12-18 live: the bar was not seen and the card tapped again, the gift not given)
        assert main.appear(GIFT_CONFIRM)
        cards = main.gift_cards_read()
        assert [(c.gift.cn, c.count, c.liked) for c in cards] == [
            ('手捧花束', 19, True), ('苗鸡玩偶', 15, False), ('满盛果篮', 20, False), ('红宝虫手帕', 19, False)]
        letter, _, _ = card_quantity(cards[0].x)
        assert letter.ocr_single_line(main.device.image) == 1
        assert OCR_GIFTS_LEFT.ocr_single_line(main.device.image) == (9, 1, 10)


class TestBrightScene:
    @image('affinity/gift_panel_bright.webp')
    def test_panel(self, main: Affinity):
        # 米蒂: the label over a bright scene (12-18 live: the panel was not seen, the gift not given)
        assert main.match_white(AFFINITY_CHECK)
        assert main.is_gift_panel()
        assert left_of(main) == (10, 0, 10)
        assert cards_of(main) == [('苗鸡玩偶', 5, True), ('满盛果篮', 10, False), ('红宝虫手帕', 10, False)]
        assert exp_of(main) == 0

    @image('affinity/page_reward_dot.webp')
    def test_not_panel(self, main: Affinity):
        assert not main.is_gift_panel()

    @image('affinity/gift_line.webp')
    def test_not_panel_line(self, main: Affinity):
        assert not main.is_gift_panel()


class TestRoster:
    @image('affinity/character_pengpeng.webp')
    def test_pengpeng(self, main: Affinity):
        # The name font of 芃芃 reads '梵凡' / '梵芃': she was taken for the avatar and skipped (12-18 live)
        assert main.character_name() == '芃芃'


class TestJapanese:
    """JP client (Yostar 1.0.0): 贈りもの, 贈りものだよ！, 今日プレゼントできる回数: 10/10, the same layout"""

    @staticmethod
    def jp():
        from module.base.lang import set_game_lang
        set_game_lang('jp')

    @staticmethod
    def cn():
        from module.base.lang import set_game_lang
        set_game_lang('cn')

    @image('affinity/page_jp.webp')
    def test_page(self, main: Affinity):
        try:
            self.jp()
            assert main.match_white(AFFINITY_CHECK)
            assert main.appear(GIFT_OPTION)
            assert not main.is_gift_panel()
            # メーツァ Lv7
            assert exp_of(main) == 33003
        finally:
            self.cn()

    @image('affinity/page_jp.webp')
    def test_page_not_in_cn_mode(self, main: Affinity):
        self.cn()
        assert not main.match_white(AFFINITY_CHECK)
        assert not main.appear(GIFT_OPTION)

    @image('affinity/gift_panel_jp.webp')
    def test_panel(self, main: Affinity):
        try:
            self.jp()
            assert main.appear(GIFT_PANEL_CHECK)
            assert main.is_gift_panel()
            assert left_of(main) == (10, 0, 10)
            assert cards_of(main) == [('皮革手帐本', 4, True), ('满盛果篮', 23, False), ('红宝虫手帕', 20, False)]
        finally:
            self.cn()

    @image('affinity/jp_run_0005.webp')
    def test_character_page(self, main: Affinity):
        # 角色 over bright leaves: its title text, not the icon 赠礼 shares
        try:
            self.jp()
            assert main.ui_get_current_page() == page_character
            assert not main.match_white(AFFINITY_CHECK)
        finally:
            self.cn()

    @image('affinity/jp_run_0018.webp')
    def test_gift_page_is_not_character_page(self, main: Affinity):
        # 12-18 JP live: after the reward claim the page was taken for 角色, the roster tapped on 贈りもの
        try:
            self.jp()
            assert not main.appear(CHARACTER_CHECK)
            assert main.match_white(AFFINITY_CHECK)
            assert main.appear(GIFT_OPTION)
        finally:
            self.cn()

    @image('affinity/page_reward_dot.webp')
    def test_gift_page_is_not_character_page_cn(self, main: Affinity):
        assert not main.appear(CHARACTER_CHECK)

    @image('affinity/gift_counter_jp.webp')
    def test_quantity_bar(self, main: Affinity):
        try:
            self.jp()
            assert main.appear(GIFT_CONFIRM)
            card = main.gift_cards_read()[0]
            letter, _, _ = card_quantity(card.x)
            assert letter.ocr_single_line(main.device.image) == 1
        finally:
            self.cn()


class TestCombatToast:
    """12-18 JP live: the team fought in the field behind the menu, the badge was refused with a toast"""

    @image('affinity/jp_combat_toast.webp')
    def test_toast_read(self, main: Affinity):
        from module.base.words import has_word
        from tasks.affinity.affinity import OCR_COMBAT_TOAST
        assert has_word(OCR_COMBAT_TOAST.ocr_single_line(main.device.image), '无法赠送礼物')

    @image('affinity/page_reward_dot.webp')
    def test_no_toast(self, main: Affinity):
        from module.base.words import has_word
        from tasks.affinity.affinity import OCR_COMBAT_TOAST
        assert not has_word(OCR_COMBAT_TOAST.ocr_single_line(main.device.image), '无法赠送礼物')

    @image('affinity/jp_combat_toast.webp')
    def test_enter_raises(self, main: Affinity, monkeypatch):
        import pytest
        from tasks.affinity.affinity import AffinityInCombat
        image = main.device.image
        monkeypatch.setattr(main.device, 'screenshot', lambda: image)
        try:
            TestJapanese.jp()
            with pytest.raises(AffinityInCombat):
                main.affinity_enter()
            # one tap on the badge, then the toast: no loop on it
            assert [str(c) for c in main.device.clicks] == ['AFFINITY_BADGE']
        finally:
            TestJapanese.cn()

    def test_pass_leaves_combat_once(self, monkeypatch):
        from tasks.affinity import affinity as mod
        from tasks.affinity.plan import HeroState

        main = mod.Affinity.__new__(mod.Affinity)
        calls = {'leave': 0, 'visit': 0}

        class Record:
            day = full = '2026-12-18'
            stock = {}
            given = 0
            heroes = {}

            def full_due(self):
                return False

            def states(self):
                return {}

            def day_left(self):
                return None

        def visit(state, plan, record):
            calls['visit'] += 1
            raise mod.AffinityInCombat

        def leave(refused=False):
            assert refused
            calls['leave'] += 1

        monkeypatch.setattr(main, 'character_enter', lambda: None, raising=False)
        monkeypatch.setattr(mod.ROSTER_LIST, 'drag_to_start', lambda m: None)
        monkeypatch.setattr(mod.ROSTER_LIST, 'drag', lambda m: False)
        monkeypatch.setattr(main, 'roster_team_rows', lambda: [0], raising=False)
        monkeypatch.setattr(mod, 'find_roster_ys', lambda image: [138])
        monkeypatch.setattr(main, 'character_detail_at', lambda y: (70, 0, '源千代', 1, 1), raising=False)
        monkeypatch.setattr(main, 'affinity_visit', visit, raising=False)
        monkeypatch.setattr(main, 'affinity_leave_combat', leave, raising=False)
        main.device = type('D', (), {'image': None})()
        main.config = type('C', (), {'turn': None})()
        assert main.affinity_pass(Record()) == {}
        # out of the fight once, tried again once, then the pass gives up
        assert calls == {'leave': 1, 'visit': 2}
        assert HeroState(104001).slots == 10


def test_unreadable_gift_count_is_not_saved(monkeypatch):
    """Saved as 0 it would end her gifts for the day"""
    from types import SimpleNamespace

    from tasks.affinity import affinity as mod
    from tasks.affinity.plan import HeroState

    main = mod.Affinity.__new__(mod.Affinity)
    calls = []
    for name in ('affinity_claim', 'gift_panel_open', 'gift_panel_close', 'affinity_exit'):
        monkeypatch.setattr(main, name, lambda name=name: calls.append(name), raising=False)
    monkeypatch.setattr(main, 'affinity_enter', lambda: True, raising=False)
    monkeypatch.setattr(main, 'affinity_exp_read', lambda: 100, raising=False)
    monkeypatch.setattr(main, 'gift_slots_read', lambda: -1, raising=False)
    state = HeroState(104001)
    record = SimpleNamespace(heroes={}, stock={}, day='2026-12-22', given=0)
    assert main.affinity_visit(state, lambda: {104001: [('gift', 1)]}, record) == {}
    assert record.heroes == {}
    # Not tried again in this run
    assert state.slots == 0
    assert calls[-2:] == ['gift_panel_close', 'affinity_exit']
