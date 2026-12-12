from alasio.testing.screenshot import image

from assets.combat.potion.asset import ITEM_USE, USE_CONFIRM
from tasks.combat.potion import POTION, POTION_EXPIRING, StaminaPotion


class TestStaminaPotion:
    @image('item/bag.webp')
    def test_scan(self, main: StaminaPotion):
        assert main.potion_scan() == {POTION: 10, POTION_EXPIRING: 2}

    @image('item/seed_warehouse.webp')
    def test_scan_nothing(self, main: StaminaPotion):
        assert main.potion_scan() == {}


def plan(stamina=9, need=30, expiring=2, expiring_soon=0, normal=10,
         use_expiring='before_expire', use_normal='do_not_use', normal_reserve=5, daily_limit=0, used_today=0):
    from tasks.combat.potion import potion_plan
    return potion_plan(stamina, need, expiring, expiring_soon, normal,
                       use_expiring, use_normal, normal_reserve, daily_limit, used_today)


class TestPotionPlan:
    def test_default_keeps_everything(self):
        # nothing expires soon, 原初水滴 are not used by default
        assert plan() == (0, 0)

    def test_expiring_soon_is_used_whatever_the_stamina(self):
        assert plan(stamina=280, expiring_soon=2) == (2, 0)
        assert plan(stamina=None, expiring_soon=1) == (1, 0)
        # ... and whatever the daily limit
        assert plan(expiring_soon=2, daily_limit=1, used_today=1) == (2, 0)

    def test_do_not_use(self):
        assert plan(use_expiring='do_not_use', expiring_soon=2) == (0, 0)

    def test_when_short_fills_to_the_cap(self):
        # 9 + 4 * 60 = 249, a fifth would go over 300
        assert plan(use_expiring='when_short', use_normal='when_short', normal_reserve=0) == (2, 2)
        # enough for a run: nothing
        assert plan(stamina=45, use_expiring='when_short', use_normal='when_short') == (0, 0)

    def test_reserve_and_daily_limit(self):
        assert plan(use_normal='when_short', normal=7, normal_reserve=5) == (0, 2)
        assert plan(use_normal='when_short', normal=5, normal_reserve=5) == (0, 0)
        assert plan(use_expiring='when_short', use_normal='when_short', normal_reserve=0, daily_limit=3) == (2, 1)
        assert plan(use_expiring='when_short', use_normal='when_short', daily_limit=3, used_today=3) == (0, 0)

    def test_expiring_soon_counts_for_the_shortage(self):
        # the two expiring ones give 120, enough for a run: no 原初水滴 on top
        assert plan(expiring_soon=2, use_normal='when_short', normal_reserve=0) == (2, 0)


class TestPotionUse:
    @image('combat/potion_detail.webp')
    def test_panel(self, main: StaminaPotion):
        from assets.combat.potion.asset import ITEM_USE, USE_CHECK
        assert main.is_potion_selected(POTION_EXPIRING)
        assert not main.is_potion_selected(POTION)
        assert main.appear(ITEM_USE)
        assert not main.appear(USE_CHECK)

    @image('combat/potion_use.webp')
    def test_dialog(self, main: StaminaPotion):
        from assets.combat.potion.asset import USE_CHECK, USE_CONFIRM
        from tasks.combat.potion import OCR_USE_NAME, OCR_USE_QUANTITY
        assert main.appear(USE_CHECK)
        assert main.appear(USE_CONFIRM)
        assert OCR_USE_NAME.ocr_single_line(main.device.image) == '凝萃原初水滴'
        assert OCR_USE_QUANTITY.ocr_single_line(main.device.image) == 1
        # 21/300, 12天3小时
        assert main.potion_use_read() == (21, 12 * 24 + 3)

    @image('combat/potion_use_max.webp')
    def test_dialog_quantity(self, main: StaminaPotion):
        from tasks.combat.potion import OCR_USE_QUANTITY
        assert OCR_USE_QUANTITY.ocr_single_line(main.device.image) == 2

    @image('combat/potion_reward.webp')
    def test_reward(self, main: StaminaPotion):
        assert main.handle_reward()

    @image('combat/potion_bag_after.webp')
    def test_bag_after(self, main: StaminaPotion):
        assert main.potion_scan() == {POTION: 10, POTION_EXPIRING: 1}

    def test_parse_expire(self):
        from tasks.combat.potion import parse_expire
        assert parse_expire('12天3小时') == 291
        assert parse_expire('5小时30分') == 5.5
        assert parse_expire('45分钟') == 0.75
        assert parse_expire('') is None


class TestPotionJP:
    @image('combat/jp_item_panel.webp')
    def test_item_panel_names_the_potion_in_japanese(self, main: StaminaPotion):
        from module.base.lang import set_game_lang
        from tasks.combat.potion import POTION, POTION_EXPIRING
        set_game_lang('jp')
        try:
            assert main.is_potion_selected(POTION_EXPIRING) is True
            assert main.is_potion_selected(POTION) is False
            assert main.appear(ITEM_USE) is True
        finally:
            set_game_lang('cn')

    @image('combat/jp_item_use.webp')
    def test_use_dialog(self, main: StaminaPotion):
        from module.base.lang import set_game_lang
        set_game_lang('jp')
        try:
            assert main.appear(USE_CONFIRM) is True
        finally:
            set_game_lang('cn')


def test_expiry_in_japanese():
    from tasks.combat.potion import parse_expire
    assert parse_expire('8日4時間') == 8 * 24 + 4
    assert parse_expire('12天3小时') == 12 * 24 + 3
    assert parse_expire('5時間20分') == 5 + 20 / 60
