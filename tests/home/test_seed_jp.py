import pytest
from alasio.testing.screenshot import image

from assets.home.farm.asset import SEED_DEPOSIT, SEED_SLOT_EMPTY
from assets.home.scene.asset import SEED_SHOP_CHECK, SHOP_BUY, SHOP_COIN
from module.base.button import get_button
from module.base.lang import set_game_lang
from tasks.home.home import Home
from tasks.home.keywords import HomeShopGoods
from tasks.home.seed_shop import pack_named
from module.ocr.keyword import normalize


@pytest.fixture(autouse=True)
def jp():
    set_game_lang('jp')
    yield
    set_game_lang('cn')


class TestSeedJP:
    @image('home/jp_seed_queue.webp')
    def test_empty_queue(self, main: Home):
        assert len(main.match_multi(SEED_SLOT_EMPTY, search=(260, 200, 1040, 460))) == 12

    @image('home/jp_seed_card.webp')
    def test_deposit_card_moves_the_button_with_it(self, main: Home):
        # the card of the first stack: the click area stays where the CN one is
        assert main.appear(SEED_DEPOSIT) is True
        assert get_button(SEED_DEPOSIT).button == (60, 496, 270, 534)

    @image('home/jp_seed_pack.webp')
    def test_shop_panel(self, main: Home):
        assert main.appear(SEED_SHOP_CHECK) is True
        assert main.appear(SHOP_BUY) is True
        assert main.appear(SHOP_COIN) is True


def test_pack_names_in_both_languages():
    goods = next(g for g in HomeShopGoods.instances.values() if g.cn == '云棉种子*10')
    assert pack_named(normalize(goods.cn), goods)
    assert pack_named(normalize(goods.jp), goods)
    # the last glyph misread, a cut name; never the pack of another count
    assert pack_named(normalize(goods.jp)[:-1] + '1', goods)
    assert pack_named(normalize(goods.jp)[:7], goods)
    assert not pack_named(normalize('云棉种子*1'), goods)


class TestSeedStarsJP:
    @image('home/jp_seed_card.webp')
    def test_stack_of_a_quality_by_its_stars(self, main: Home):
        # the JP stars overlap: one of four is not matched alone, the count is read off their span
        from tasks.home.keywords import HomeSeed
        for seed_id, x in ((1, 123), (4, 253), (5, 383)):
            button = main.seed_stack(HomeSeed.find(seed_id))
            assert button is not None and abs((button.area[0] + button.area[2]) // 2 - x) < 20, seed_id
        assert main.seed_stack(HomeSeed.find(3)) is None


class TestSeedShopSoldOutJP:
    @image('home/jp_seed_soldout.webp')
    def test_limit_badge_is_read_in_full(self, main: Home):
        # 本日の購入制限：0 is wider than the CN badge: read in full, nothing is left to buy today
        from tasks.home.seed_shop import OCR_PACK_LIMIT_TEXT
        text = OCR_PACK_LIMIT_TEXT.ocr_single_line(main.device.image)
        assert text.replace('：', ':').split(':')[-1].strip() == '0', text
