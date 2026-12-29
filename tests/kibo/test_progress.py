from types import SimpleNamespace

import pytest
from alasio.testing.screenshot import image

from module.config.config_file import ConfigFile
from module.base.lang import set_game_lang
from tasks.kibo.catch import KiboCatchUI
from tasks.kibo.catch_record import KiboCatchRecord
from tasks.kibo.progress import LINES, is_numbered, lock_progress


class TestLockProgress:
    @image('kibo/lock_1of5.webp')
    def test_one(self, main: KiboCatchUI):
        assert lock_progress(main.device.image) == 1

    @image('kibo/lock_2of5_lifted.webp')
    def test_two_lifted(self, main: KiboCatchUI):
        assert lock_progress(main.device.image) == 2

    @image('kibo/lock_2of5_pink.webp')
    def test_two_pink_sky(self, main: KiboCatchUI):
        assert lock_progress(main.device.image) == 2

    @image('kibo/lock_3of5.webp')
    def test_three(self, main: KiboCatchUI):
        assert lock_progress(main.device.image) == 3

    @image('kibo/lock_4of5.webp')
    def test_four(self, main: KiboCatchUI):
        assert lock_progress(main.device.image) == 4

    @image('kibo/lock_5of5_lifted.webp')
    def test_full_lifted(self, main: KiboCatchUI):
        assert lock_progress(main.device.image) == 5

    @image('kibo/starlink_selected_progress.webp')
    def test_full(self, main: KiboCatchUI):
        assert lock_progress(main.device.image) == 5

    @image('kibo/starlink_locked_held.webp')
    def test_no_banner(self, main: KiboCatchUI):
        # locked, a client without the banner: blue sky right of the crosshair is no banner
        assert lock_progress(main.device.image) is None


class TestNumber:
    @image('kibo/lock_1of5.webp')
    def test_a_line_not_drawn_yet(self, main: KiboCatchUI):
        # Live 12-27 19:28: 1/5 read as none
        assert main.starlink_progress() == 1
        for y, above, _ in LINES:
            main.device.image[y - 1:y + 2] = main.device.image[above]
        assert lock_progress(main.device.image) == 0 and main.starlink_progress() == 0

    @image('kibo/lock_1of5.webp')
    def test_a_banner_not_drawn_yet(self, main: KiboCatchUI):
        # The rows below it stand where they stand
        main.device.image[300:345, 730:900] = 90
        assert lock_progress(main.device.image) is None and main.starlink_progress() == 0

    @image('kibo/jp_lock_plate.webp')
    def test_in_japanese(self, main: KiboCatchUI):
        main.device.image[300:345, 730:900] = 90
        set_game_lang('jp')
        try:
            assert main.starlink_progress() == 0
        finally:
            set_game_lang('cn')

    @image('kibo/jp_lock_rows.webp')
    def test_no_number_in_japanese(self, main: KiboCatchUI):
        # The two rows alone stand 13 px higher than below a number
        set_game_lang('jp')
        try:
            assert main.is_target_aimed() and main.starlink_progress() is None
        finally:
            set_game_lang('cn')

    @image('kibo/jp_lock_5of5_lifted.webp')
    def test_three_rows_in_japanese(self, main: KiboCatchUI):
        # Live 12-28 14:33: a lock at 77.3 % that was none, SPECIAL touches the number and the rows were not known there
        set_game_lang('jp')
        try:
            assert main.is_target_aimed() and is_numbered(main.device.image) and main.starlink_progress() == 5
        finally:
            set_game_lang('cn')

    @image('kibo/starlink_locked_held.webp')
    def test_never_caught(self, main: KiboCatchUI):
        assert main.is_target_aimed() and main.starlink_progress() is None

    @image('kibo/starlink_never_caught.webp')
    def test_never_caught_after_a_try(self, main: KiboCatchUI):
        assert main.is_target_aimed() and main.starlink_progress() is None

    @image('kibo/lock_5of5_lifted.webp')
    def test_three_rows(self, main: KiboCatchUI):
        # A kibo with little HP left, never caught: three rows, all 12 px higher than below the banner
        frame = main.device.image
        assert is_numbered(frame)
        frame[300:336, 700:900] = 90
        assert is_numbered(frame)
        frame[318:398, 700:900] = frame[330:410, 700:900].copy()
        assert not is_numbered(frame)

    @image('kibo/starlink_never_caught.webp')
    def test_one_row(self, main: KiboCatchUI):
        # 12 px lower than the first of two, where that one stands below a banner
        frame = main.device.image
        frame[350:398, 700:900] = frame[338:386, 700:900].copy()
        assert is_numbered(frame)
        frame[374:398, 700:900] = 40
        assert not is_numbered(frame)

    @pytest.mark.parametrize('goal, seen, read, seconds', [
        (1, [None], None, 0), (1, [3], 3, 0), (1, [0, 0, 1], 1, .4), (5, [0, None, 2], 2, .4), (1, [0] * 9, 0, 1.2),
        # The lock went away, a number was there
        (1, [0] + [None] * 9, 0, 1.2),
        # Nobody asks for it
        (None, [0], 0, 0)])
    def test_looked_at_again(self, clock, goal, seen, read, seconds):
        start = clock.now
        ui = SimpleNamespace(starlink_progress=iter(seen).__next__, aim_screenshot=lambda: clock.tick(.2))
        assert KiboCatchUI.aim_progress_read(ui, goal) == read
        assert clock.now - start == pytest.approx(seconds, abs=.21)


class TestCatchRecord:
    @pytest.fixture
    def file(self, tmp_path):
        return ConfigFile('t', 'kibo_catch', folder=str(tmp_path))

    def test_round_trip(self, file):
        record = KiboCatchRecord(file)
        assert record.count(500128) is None and record.time == 0
        assert record.set(500128, 0) and record.set(500044, 5)
        record.finish_read(now=100)
        record.save()
        again = KiboCatchRecord(file)
        assert (again.count(500128), again.count(500044), again.time) == (0, 5, 100)

    def test_a_lock_never_lowers_it(self, file):
        record = KiboCatchRecord(file)
        assert record.set(500044, 3)
        assert not record.set(500044, 1)
        assert record.caught(500044) and record.count(500044) == 4
        # The last one takes a number the game showed, nobody goes back to a species that is done
        assert not record.caught(500044) and record.count(500044) == 4
        assert record.set(500044, 9) and record.count(500044) == 5
        assert not record.caught(500044)

    def test_the_codex_page_counts_more(self, file):
        # Written by 0.4.29 to 0.4.31, without a mark: 磐甲兽 with the 5 of the 普隆 beside it
        file.save({'time': 100, 'counts': {'500137': 5, '500135': 5, '500044': 2}})
        record = KiboCatchRecord(file)
        assert record.unsure() == {500137, 500135}
        assert record.set(500137, 1, sure=True) and not record.set(500135, 5, sure=True)
        record.save()
        record = KiboCatchRecord(file)
        assert record.unsure() == set() and record.count(500137) == 1 and record.sure == {500135}
        # Done since: once more to its page
        record.set(500137, 5)
        assert record.unsure() == {500137}
