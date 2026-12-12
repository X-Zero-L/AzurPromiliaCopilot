from alasio.testing.screenshot import image

from assets.battle_pass.asset import LEVEL_UP
from tasks.base.page import page_battle_pass
from tasks.battle_pass.battle_pass import BATTLE_PASS_TAB, BATTLE_PASS_TASK_TAB, BattlePass


class TestBattlePass:
    @image('battle_pass/task_weekly_claimable.webp')
    def test_task_claimable(self, main: BattlePass):
        assert main.ui_get_current_page() == page_battle_pass
        assert BATTLE_PASS_TAB.get(main) == 'task'
        assert BATTLE_PASS_TASK_TAB.get(main) == 'weekly'
        assert main.is_claim_all_available()
        assert main.battle_pass_level() == 20

    @image('battle_pass/task_daily.webp')
    def test_task_nothing(self, main: BattlePass):
        assert main.ui_get_current_page() == page_battle_pass
        assert BATTLE_PASS_TAB.get(main) == 'task'
        assert BATTLE_PASS_TASK_TAB.get(main) == 'daily'
        # The gold 已解锁游记拾遗 sits in the place of 一键领取, never click it
        assert not main.is_claim_all_available()
        assert main.battle_pass_level() == 23

    @image('battle_pass/reward_claimable.webp')
    def test_reward_claimable(self, main: BattlePass):
        assert main.ui_get_current_page() == page_battle_pass
        assert BATTLE_PASS_TAB.get(main) == 'reward'
        assert main.is_claim_all_available()
        assert main.battle_pass_level() == 21

    @image('battle_pass/reward.webp')
    def test_reward_nothing(self, main: BattlePass):
        assert BATTLE_PASS_TAB.get(main) == 'reward'
        assert not main.is_claim_all_available()
        assert main.battle_pass_level() == 23

    @image('battle_pass/level_up.webp')
    def test_level_up(self, main: BattlePass):
        assert main.appear(LEVEL_UP)
        assert not main.ui_page_appear(page_battle_pass)
        assert main.ui_additional()
        assert str(main.device.clicks[-1]) == 'LEVEL_UP'

    @image('base/menu.webp')
    def test_menu_entry(self, main: BattlePass):
        from assets.battle_pass.asset import MENU_GOTO_BATTLE_PASS
        assert main.appear(MENU_GOTO_BATTLE_PASS)
        assert not main.ui_page_appear(page_battle_pass)

    @image('battle_pass/weekly_cap_dialog.webp')
    def test_weekly_cap_dialog(self, main: BattlePass):
        assert not main.ui_page_appear(page_battle_pass)
        assert main.handle_weekly_cap()
        assert str(main.device.clicks[-1]) == 'POPUP_CONFIRM'


class TestBattlePassJP:
    @image('battle_pass/jp_page.webp')
    def test_claim_all(self, main: BattlePass):
        from assets.battle_pass.asset import CLAIM_ALL
        from module.base.lang import set_game_lang
        set_game_lang('jp')
        try:
            assert main.appear(CLAIM_ALL) is True
        finally:
            set_game_lang('cn')
