from alasio.testing.screenshot import image

from assets.daily.asset import ACTIVITY_DAILY_ON, ACTIVITY_WEEKLY_ON
from tasks.base.page import page_activity
from tasks.daily.activity import ACTIVITY_SCROLL, ACTIVITY_TAB
from tasks.daily.daily_quest import DailyQuest


class TestActivityPage:
    @image('daily/daily_claimable.webp')
    def test_daily(self, main: DailyQuest):
        assert main.ui_get_current_page() == page_activity
        assert ACTIVITY_TAB.get(main) == 'daily'
        assert main.appear(ACTIVITY_DAILY_ON)
        assert not main.appear(ACTIVITY_WEEKLY_ON)

    @image('daily/weekly_chest_claimable.webp')
    def test_weekly(self, main: DailyQuest):
        assert main.ui_get_current_page() == page_activity
        assert ACTIVITY_TAB.get(main) == 'weekly'

    @image('base/menu.webp')
    def test_menu_is_not_activity(self, main: DailyQuest):
        assert not main.ui_page_appear(page_activity)


class TestActivityRows:
    @image('daily/daily_claimable.webp')
    def test_claimable_row(self, main: DailyQuest):
        assert main.activity_points() == 100
        rows = main.activity_rows()
        assert [row.state for row in rows] == ['claimable', 'in_progress', 'in_progress', 'in_progress']
        assert rows[0].title == '提升1次角色等级'
        assert (rows[0].current, rows[0].total) == (1, 1)
        assert rows[3].title == '星结1只奇波'
        assert rows[0].quest.cn == '提升1次角色等级'
        assert rows[0].quest.target == rows[0].total
        # The claim button of the first row
        x1, y1, x2, y2 = rows[0].button.button
        assert y1 < 182 < y2
        assert main.is_list_top()
        assert not main.is_list_bottom()

    @image('daily/daily_bottom.webp')
    def test_claimed_rows(self, main: DailyQuest):
        rows = main.activity_rows()
        assert [row.title for row in rows] == [
            '消耗200点原初之流', '累计击败30个敌人', '进行1次家园制造/烹饪', '击败或星结1只头目或特异体奇波']
        assert all(row.state == 'claimed' for row in rows)
        assert (rows[0].current, rows[0].total) == (200, 200)
        assert main.is_list_bottom()
        assert not main.is_list_top()

    @image('daily/weekly_end.webp')
    def test_weekly_progress(self, main: DailyQuest):
        assert main.activity_points() == 40
        rows = main.activity_rows()
        assert [row.state for row in rows] == ['goto', 'goto', 'claimed', 'claimed']
        # "2/3" was read as "213" in a wider crop
        assert (rows[1].title, rows[1].current, rows[1].total) == ('完成3次危机讨伐', 2, 3)
        assert rows[1].quest.tab == 'weekly'
        rows = main.activity_rows(tab='weekly')
        assert all(row.quest is not None and row.quest.tab == 'weekly' for row in rows)
        assert main.is_list_bottom()


class TestActivityScroll:
    @image('daily/daily_claimable.webp')
    def test_top(self, main: DailyQuest):
        assert ACTIVITY_SCROLL.cal_position(main) == 0
        # Already at the top: no drag, no wait
        assert main.activity_list_top()
        assert main.device.drags == []

    @image('daily/daily_bottom.webp')
    def test_bottom(self, main: DailyQuest):
        assert ACTIVITY_SCROLL.cal_position(main) > 0.99
        # Nothing below: no drag
        assert not main.activity_list_scroll('down')
        assert main.device.drags == []


class TestActivityChest:
    @image('daily/weekly_chest_claimable.webp')
    def test_claimable_chest(self, main: DailyQuest):
        assert main.activity_points() == 60
        chest = main.activity_claimable_chest(60)
        assert chest is not None
        assert chest.name == 'ACTIVITY_CHEST_60'
        # Chests above the points are never clicked
        assert main.activity_claimable_chest(40) is None

    @image('daily/daily_claimable.webp')
    def test_all_chests_opened(self, main: DailyQuest):
        assert main.activity_claimable_chest(100) is None


def test_parse_progress():
    from tasks.daily.activity import parse_progress
    assert parse_progress('440/1000', 1000) == (440, 1000)
    # The slash read as "1"
    assert parse_progress('213', 3) == (2, 3)
    assert parse_progress('10110', 10) == (10, 10)
    # Unknown quest, no repair
    assert parse_progress('213', 0) == (0, 0)


class TestRowsJP:
    @image('daily/jp_rows.webp')
    def test_row_buttons(self, main: DailyQuest):
        from assets.daily.asset import ROW_CLAIM, ROW_CLAIMED, ROW_GOTO
        from module.base.lang import set_game_lang
        set_game_lang('jp')
        try:
            assert len(main.match_multi(ROW_CLAIM, search=None)) == 1
            assert len(main.match_multi(ROW_GOTO, search=None)) == 1
            assert len(main.match_multi(ROW_CLAIMED, search=None)) == 1
        finally:
            set_game_lang('cn')
