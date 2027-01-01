from alasio.assets.template import Asset, Template


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m dev_tools.button_extract ```

_path_ = 'assets/home/hub'

# Receipt 收获物品 after collecting, the ornament left of the medal (no text: its font differs)
HARVEST_CHECK = Asset(
    path=_path_, name='HARVEST_CHECK',
    similarity=0.78,
    template=lambda: (
        Template(
            area=(396, 98, 545, 142), color=(121, 108, 94)
            # source='~home_collect_1.webp'
        ),
    )
)
# Receipt 收获物品: the round X
HARVEST_CLOSE = Asset(
    path=_path_, name='HARVEST_CLOSE',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(1213, 112, 1250, 149), color=(92, 86, 80)
            # source='~home_collect_1.webp'
        ),
    )
)
# Homestead hub: the title 家园中枢 at the top left
HOME_CHECK = Asset(
    path=_path_, name='HOME_CHECK',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(41, 24, 164, 54), color=(120, 121, 121)
            # source='~hub_after_trade.webp'
        ),
        Template(
            lang='jp', area=(72, 23, 167, 54), color=(116, 119, 121)
            # source='~page_home.webp'
        ),
    )
)
# Hub: the collect-all basket right of 建筑管理
HOME_COLLECT = Asset(
    path=_path_, name='HOME_COLLECT',
    match=Template.match_template_luma_glyph,
    template=lambda: (
        Template(
            area=(300, 410, 340, 450), color=(158, 142, 127)
            # source='~hub_after_trade.webp'
        ),
    )
)
# Hub: the collect basket above 奇波牧场
HOME_COLLECT_RANCH = Asset(
    path=_path_, name='HOME_COLLECT_RANCH',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(1047, 528, 1087, 568), color=(156, 140, 125)
            # source='~hub_after_trade.webp'
        ),
    )
)
# Hub: label 建筑管理 of the production buildings entry
HOME_GOTO_BUILDING = Asset(
    path=_path_, name='HOME_GOTO_BUILDING',
    button=(40, 385, 268, 460),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(146, 402, 228, 428), color=(191, 185, 179)
            # source='~hub_after_trade.webp'
        ),
        Template(
            lang='jp', area=(143, 402, 228, 429), color=(192, 186, 180)
            # source='~page_home.webp'
        ),
    )
)
# Hub: label 耕作小屋
HOME_GOTO_FARM = Asset(
    path=_path_, name='HOME_GOTO_FARM',
    button=(718, 588, 792, 670),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(716, 647, 795, 671), color=(90, 97, 81)
            # source='~hub_after_trade.webp'
        ),
        Template(
            lang='jp', area=(722, 647, 785, 674), color=(88, 94, 79)
            # source='~page_home.webp'
        ),
    )
)
# Hub: label 奇波餐桌, colored when food is low so shape only
HOME_GOTO_FOOD = Asset(
    path=_path_, name='HOME_GOTO_FOOD',
    button=(823, 588, 897, 670),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(820, 647, 900, 671), color=(99, 93, 71)
            # source='~hub_after_trade.webp'
        ),
        Template(
            lang='jp', area=(811, 647, 907, 672), color=(84, 92, 76)
            # source='~page_home.webp'
        ),
    )
)
# Hub: label 订单看板
HOME_GOTO_ORDER = Asset(
    path=_path_, name='HOME_GOTO_ORDER',
    button=(927, 588, 1001, 670),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(925, 647, 1004, 671), color=(93, 100, 84)
            # source='~hub_after_trade.webp'
        ),
        Template(
            lang='jp', area=(917, 652, 1011, 670), color=(65, 76, 60), button=(927, 588, 1001, 670)
            # source='~jp_home_hub.webp'
        ),
    )
)
# Hub: label 货品出售 of the sales entry
HOME_GOTO_SALE = Asset(
    path=_path_, name='HOME_GOTO_SALE',
    button=(204, 506, 340, 562),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(216, 509, 302, 537), color=(198, 193, 187)
            # source='~hub_wide_satiety.webp'
        ),
        Template(
            lang='jp', area=(218, 510, 320, 538), color=(197, 192, 186)
            # source='~jp_hub_sale.webp'
        ),
    )
)
# Main menu: the 家园中枢 entry of the bottom bar (icon and label, below the red badge)
MENU_GOTO_HOME = Asset(
    path=_path_, name='MENU_GOTO_HOME',
    match=Template.match_template_luma_glyph,
    template=lambda: (
        Template(
            area=(338, 636, 412, 687), color=(63, 64, 59)
            # source='~menu.webp'
        ),
        Template(
            frame=2, area=(338, 636, 412, 687), color=(40, 37, 34)
            # source='~home_menu_ready.webp'
        ),
        Template(
            lang='jp', area=(319, 660, 426, 688), color=(67, 67, 67)
            # source='~042_menu2.webp'
        ),
    )
)
# Popup 家园等级提升 after a level up, clicked outside the panel to close
UPGRADE_CHECK = Asset(
    path=_path_, name='UPGRADE_CHECK',
    button=(1100, 620, 1160, 670),
    template=lambda: (
        Template(
            area=(296, 204, 352, 254), color=(161, 149, 122)
            # source='~home_upgrade.webp'
        ),
    )
)
