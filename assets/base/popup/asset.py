from alasio.assets.template import Asset, Template


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m dev_tools.button_extract ```

_path_ = 'assets/base/popup'

# 冒险地图 top-left header & exit badge on the exploration detail overlay
ADVENTURE_MAP_CHECK = Asset(
    path=_path_, name='ADVENTURE_MAP_CHECK',
    search=(60, 14, 180, 64),
    button=(48, 22, 165, 58),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(74, 24, 166, 54), color=(89, 87, 86)
            # source='~c1_explore.webp'
        ),
        Template(
            lang='jp', area=(73, 23, 188, 54), search=(61, 11, 200, 66), color=(107, 134, 107)
            # source='~page_bigmap.webp'
        ),
    )
)
# Reward popup: the hint text, click the blank area below to close
GET_REWARD = Asset(
    path=_path_, name='GET_REWARD',
    button=(480, 620, 800, 690),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(569, 577, 710, 591), color=(127, 126, 123)
            # source='~7e4427c730e2c285a7bbd6a0c51edb39010d32d72b80d5bf20b1d4a156fc5ef8.webp'
        ),
        Template(
            lang='jp', area=(516, 572, 762, 595), color=(81, 89, 91)
            # source='~jp_reward.webp'
        ),
    )
)
# 请点击左右箭头翻页，阅读完成后即可关闭, the hint under a guide card (a mini-game's rules, shown on the way by an area)
GUIDE_CARD_CHECK = Asset(
    path=_path_, name='GUIDE_CARD_CHECK',
    search=(480, 660, 800, 705),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(502, 673, 783, 692), color=(105, 121, 133)
            # source='~l4_03_card_last.webp'
        ),
    )
)
# 关闭 of a guide card, shown on its last page
GUIDE_CARD_CLOSE = Asset(
    path=_path_, name='GUIDE_CARD_CLOSE',
    search=(600, 600, 680, 660),
    button=(502, 608, 772, 652),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(622, 619, 659, 641), color=(96, 102, 102)
            # source='~l4_03_card_last.webp'
        ),
    )
)
# 确定 of the input box of Android over the game (the number keyboard): a box left open is closed with BACK
IME_CHECK = Asset(
    path=_path_, name='IME_CHECK',
    template=lambda: (
        Template(
            area=(1148, 258, 1205, 287), color=(189, 189, 189)
            # source='~ime_number.webp'
        ),
    )
)
# Kibo puzzle grid editor (EXCHANGE): right-pane header 从左侧列表内选择奇波替换
KIBO_EXCHANGE_CHECK = Asset(
    path=_path_, name='KIBO_EXCHANGE_CHECK',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(721, 106, 920, 127), color=(149, 172, 190)
            # source='~kibo_exchange.webp'
        ),
    )
)
# Kibo puzzle grid editor (EXCHANGE): top-right circular X close button
KIBO_EXCHANGE_CLOSE = Asset(
    path=_path_, name='KIBO_EXCHANGE_CLOSE',
    search=(1205, 0, 1278, 64),
    button=(1224, 6, 1264, 46),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(1227, 8, 1261, 42), color=(69, 111, 134)
            # source='~kibo_exchange.webp'
        ),
    )
)
# 取消 of the confirm dialog 提示, the left one of its two buttons
POPUP_CANCEL = Asset(
    path=_path_, name='POPUP_CANCEL',
    search=(520, 380, 760, 560),
    button=(545, 447, 725, 477),
    template=lambda: (
        Template(
            area=(621, 450, 660, 473), color=(110, 110, 112)
            # source='~after_camera_back.webp'
        ),
        Template(
            lang='jp', area=(592, 448, 689, 474), color=(86, 86, 88)
            # source='~jp_popup.webp'
        ),
    )
)
# 确认 of the confirm dialog 提示, the right one of its two buttons
POPUP_CONFIRM = Asset(
    path=_path_, name='POPUP_CONFIRM',
    search=(740, 380, 1020, 560),
    button=(765, 447, 990, 477),
    template=lambda: (
        Template(
            area=(869, 450, 909, 473), color=(101, 102, 103)
            # source='~after_camera_back.webp'
        ),
        Template(
            lang='jp', area=(866, 447, 911, 474), color=(104, 105, 106)
            # source='~jp_popup.webp'
        ),
    )
)
# 星愿家私, the furniture shop of the homestead that sells for premium currency: never stay on it
PREMIUM_FURNITURE_CHECK = Asset(
    path=_path_, name='PREMIUM_FURNITURE_CHECK',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(78, 28, 162, 52), color=(193, 183, 181)
            # source='~home_edit_btn2_0.webp'
        ),
    )
)
