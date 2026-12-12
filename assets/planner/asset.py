from alasio.assets.template import Asset, Template


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m dev_tools.button_extract ```

_path_ = 'assets/planner'

# Bag 道具 sub-tab 1 active, the diamond only (the clock beside it shows while timed items are held)
BAG_SUB_1 = Asset(
    path=_path_, name='BAG_SUB_1',
    button=(260, 94, 354, 126),
    template=lambda: (
        Template(
            area=(292, 97, 312, 119), color=(122, 118, 105)
            # source='~bag_fail.webp'
        ),
    )
)
# Bag 道具 sub-tab 2 (materials, exp, fruit, runes) active
BAG_SUB_2 = Asset(
    path=_path_, name='BAG_SUB_2',
    button=(390, 94, 484, 126),
    template=lambda: (
        Template(
            area=(422, 96, 452, 123), color=(94, 90, 80)
            # source='~bag_sub_2.webp'
        ),
    )
)
# Bag 道具 sub-tab 3 (home, ingredients) active
BAG_SUB_3 = Asset(
    path=_path_, name='BAG_SUB_3',
    button=(522, 94, 616, 126),
    template=lambda: (
        Template(
            area=(556, 96, 584, 123), color=(89, 85, 75)
            # source='~bag_sub_3.webp'
        ),
    )
)
# Bag 道具 sub-tab 4 active
BAG_SUB_4 = Asset(
    path=_path_, name='BAG_SUB_4',
    button=(654, 94, 748, 126),
    template=lambda: (
        Template(
            area=(688, 96, 715, 123), color=(75, 72, 64)
            # source='~bag_sub_4.webp'
        ),
    )
)
# 装备替换 bottom-right 装备 button (not currently equipped)
REPLACE_EQUIP = Asset(
    path=_path_, name='REPLACE_EQUIP',
    search=(950, 648, 1032, 696),
    button=(915, 652, 1065, 692),
    template=lambda: (
        Template(
            area=(968, 659, 1014, 685), color=(111, 112, 113)
            # source='~11_soul_replace_check.webp'
        ),
        Template(
            lang='jp', area=(946, 658, 1036, 687), search=(934, 646, 1048, 699), color=(96, 97, 99)
            # source='~jp_replace_swap.webp'
        ),
    )
)
# 装备替换 left-panel active slot title: 下装
REPLACE_TAB_BOTTOM = Asset(
    path=_path_, name='REPLACE_TAB_BOTTOM',
    search=(92, 66, 160, 112),
    template=lambda: (
        Template(
            area=(103, 75, 148, 102), color=(211, 217, 213)
            # source='~14_gear_slot_1_replace.webp'
        ),
        Template(
            lang='jp', area=(100, 71, 185, 101), search=(88, 59, 197, 113), color=(224, 224, 222)
            # source='~jp_replace_tab_BOTTOM.webp'
        ),
    )
)
# 装备替换 left-panel active slot title: 手饰
REPLACE_TAB_HAND = Asset(
    path=_path_, name='REPLACE_TAB_HAND',
    search=(92, 66, 160, 112),
    template=lambda: (
        Template(
            area=(103, 74, 148, 101), color=(223, 220, 215)
            # source='~gear_replace.webp'
        ),
        Template(
            lang='jp', area=(100, 72, 164, 101), search=(88, 60, 176, 113), color=(214, 215, 212)
            # source='~jp_replace_tab_HAND.webp'
        ),
    )
)
# 装备替换 left-panel active slot title: 头饰
REPLACE_TAB_HEAD = Asset(
    path=_path_, name='REPLACE_TAB_HEAD',
    search=(92, 66, 160, 112),
    template=lambda: (
        Template(
            area=(103, 75, 148, 103), color=(212, 212, 210)
            # source='~14_gear_slot_0_replace.webp'
        ),
        Template(
            lang='jp', area=(104, 74, 236, 100), search=(92, 62, 248, 112), color=(224, 224, 222)
            # source='~jp_replace_tab_HEAD.webp'
        ),
    )
)
# 装备替换 left-panel active slot title: 灵子
REPLACE_TAB_SOUL = Asset(
    path=_path_, name='REPLACE_TAB_SOUL',
    search=(92, 66, 160, 112),
    template=lambda: (
        Template(
            area=(103, 75, 148, 101), color=(223, 220, 215)
            # source='~soul_replace.webp'
        ),
        Template(
            lang='jp', area=(100, 73, 169, 101), search=(88, 61, 181, 113), color=(224, 225, 222)
            # source='~jp_replace_tab_SOUL.webp'
        ),
    )
)
# 装备替换 left-panel active slot title: 上装
REPLACE_TAB_TOP = Asset(
    path=_path_, name='REPLACE_TAB_TOP',
    search=(92, 66, 160, 112),
    template=lambda: (
        Template(
            area=(103, 73, 148, 101), color=(213, 218, 215)
            # source='~14_gear_slot_3_replace.webp'
        ),
        Template(
            lang='jp', area=(103, 72, 185, 101), search=(91, 60, 197, 113), color=(225, 225, 224)
            # source='~jp_replace_tab_TOP.webp'
        ),
    )
)
# 装备替换 left-panel active slot title: 武器
REPLACE_TAB_WEAPON = Asset(
    path=_path_, name='REPLACE_TAB_WEAPON',
    search=(92, 66, 160, 112),
    template=lambda: (
        Template(
            area=(103, 75, 148, 103), color=(205, 210, 207)
            # source='~14_gear_slot_2_replace.webp'
        ),
        Template(
            lang='jp', area=(100, 72, 148, 101), color=(215, 216, 213)
            # source='~jp_replace_tab_WEAPON.webp'
        ),
    )
)
# 装备替换 bottom-right 卸下 button (currently equipped on character)
REPLACE_UNEQUIP = Asset(
    path=_path_, name='REPLACE_UNEQUIP',
    search=(950, 648, 1032, 696),
    button=(915, 652, 1065, 692),
    template=lambda: (
        Template(
            area=(968, 660, 1014, 685), color=(98, 100, 102)
            # source='~soul_replace.webp'
        ),
        Template(
            lang='jp', area=(964, 656, 1016, 688), color=(86, 88, 90)
            # source='~jp_replace_equipped.webp'
        ),
    )
)
