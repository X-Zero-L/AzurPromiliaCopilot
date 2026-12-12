import pytest
from alasio.testing.screenshot import image

from assets.map.bigmap.asset import (
    BIGMAP_MARK_CHECK, BIGMAP_PLANE_100000, BIGMAP_PLANE_101000, BIGMAP_PLANE_200000)
from module.base.lang import set_game_lang
from tasks.base.ui import UI


@pytest.fixture(autouse=True)
def jp():
    set_game_lang('jp')
    yield
    set_game_lang('cn')


PLANES = (BIGMAP_PLANE_100000, BIGMAP_PLANE_101000, BIGMAP_PLANE_200000)


class TestBigmapJP:
    @image('map/jp_bigmap_100000.webp')
    def test_valley(self, main: UI):
        assert [main.appear(p) for p in PLANES] == [True, False, False]
        assert main.appear(BIGMAP_MARK_CHECK) is False

    @image('map/jp_bigmap_101000.webp')
    def test_city(self, main: UI):
        assert [main.appear(p) for p in PLANES] == [False, True, False]

    @image('map/jp_bigmap_200000.webp')
    def test_village(self, main: UI):
        assert [main.appear(p) for p in PLANES] == [False, False, True]

    @image('map/jp_bigmap_marker.webp')
    def test_marker_panel(self, main: UI):
        assert main.appear(BIGMAP_MARK_CHECK) is True


class TestMountJP:
    @image('map/jp_mount_roulette.webp')
    def test_roulette_and_snack_entry(self, main: UI):
        from assets.map.control.asset import MOUNT_ROULETTE_CHECK, MOUNT_ROULETTE_SNACK
        assert main.appear(MOUNT_ROULETTE_CHECK) is True
        assert main.appear(MOUNT_ROULETTE_SNACK) is True

    @image('map/jp_snack_bag.webp')
    def test_snack_bag(self, main: UI):
        from assets.map.control.asset import SNACK_BAG_CHECK, SNACK_BAG_ONEKEY
        assert main.appear(SNACK_BAG_CHECK) is True
        assert main.appear(SNACK_BAG_ONEKEY) is True
