from alasio.assets.template import Asset, Template


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m dev_tools.button_extract ```

_path_ = 'assets/kibo/catch'

# World HUD after a catch of a kibo caught before (no showcase), the notice 奇波星结进度 under its name
CATCH_NOTICE = Asset(
    path=_path_, name='CATCH_NOTICE',
    search=(35, 380, 180, 520),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(55, 444, 141, 460), color=(113, 116, 110)
            # source='~world_catch_notice.webp'
        ),
        Template(
            lang='jp', area=(53, 441, 160, 457), color=(64, 82, 89)
            # source='~jp_catch_notice.webp'
        ),
    )
)
# The showcase of a kibo just caught, the button 选择小屋 of the bottom row (一键放生 is left of it, never click there)
GET_PET_CHECK = Asset(
    path=_path_, name='GET_PET_CHECK',
    template=lambda: (
        Template(
            area=(589, 624, 674, 648), color=(199, 201, 196)
            # source='~get_pet.webp'
        ),
        Template(
            lang='jp', area=(590, 620, 654, 652), color=(211, 210, 211)
            # source='~jp_showcase.webp'
        ),
    )
)
# The showcase, 点击空白区域关闭 at the bottom
GET_PET_CLOSE = Asset(
    path=_path_, name='GET_PET_CLOSE',
    button=(560, 672, 720, 705),
    template=lambda: (
        Template(
            area=(583, 680, 690, 695), color=(176, 172, 160)
            # source='~get_pet.webp'
        ),
        Template(
            lang='jp', area=(580, 677, 694, 698), color=(194, 188, 194)
            # source='~jp_showcase.webp'
        ),
    )
)
# Star-link mode, 星结卡加成, the first bonus row right of the crosshair. It shows while the crosshair is on a kibo, not while the rate lingers after the crosshair left it
LOCK_BONUS = Asset(
    path=_path_, name='LOCK_BONUS',
    search=(700, 320, 900, 410),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(744, 341, 812, 356), color=(122, 122, 116)
            # source='~starlink_lock_day.webp'
        ),
        Template(
            frame=2, area=(744, 341, 812, 356), color=(112, 114, 111)
            # source='~starlink_lock_night.webp'
        ),
        Template(
            frame=3, area=(744, 353, 812, 368), color=(95, 103, 99)
            # source='~starlink_lock_progress.webp'
        ),
        Template(
            lang='jp', area=(744, 353, 877, 368), color=(93, 100, 96)
            # source='~starlink_lock_jp.webp'
        ),
        Template(
            lang='jp', frame=2, area=(743, 340, 876, 355), color=(89, 108, 123)
            # source='~starlink_lock_jp_rows.webp'
        ),
    )
)
# Star-link mode, the mark on the arc right of the crosshair where the bonus rows begin otherwise: the HP of a boss or elite is above its catch HP, 「0% 血量过高」 beside it (JP HP制限)
LOCK_HP_HIGH = Asset(
    path=_path_, name='LOCK_HP_HIGH',
    search=(710, 334, 756, 390),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(720, 344, 746, 380), color=(121, 78, 83)
            # source='~starlink_hp_high.webp'
        ),
    )
)
# Star-link mode, the white card glyph of the throw button 长按瞄准, matched by its white shape. Hold it to aim, release to throw. Riding a mount it sits 35 px further left
STARLINK_CHECK = Asset(
    path=_path_, name='STARLINK_CHECK',
    search=(985, 489, 1097, 571),
    button=(1040, 510, 1074, 545),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(1038, 509, 1077, 551), color=(136, 133, 121)
            # source='~starlink_day.webp'
        ),
        Template(
            frame=2, area=(1038, 509, 1077, 551), color=(115, 117, 113)
            # source='~starlink_night.webp'
        ),
    )
)
# World HUD, the star-link button right of the skills, the selected 星结卡 with its count. Its picture is the selected card
STARLINK_ENTER = Asset(
    path=_path_, name='STARLINK_ENTER',
    button=(1188, 362, 1212, 395),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(1182, 358, 1232, 406), color=(116, 125, 110)
            # source='~world_day.webp'
        ),
    )
)
# Star-link mode, the red X that leaves it, at (1170, 375) when riding a mount. Hidden while the throw button is held; over a bright background it does not match, it is clicked by its place
STARLINK_EXIT = Asset(
    path=_path_, name='STARLINK_EXIT',
    button=(1170, 366, 1188, 384),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(1168, 364, 1191, 387), color=(154, 106, 82)
            # source='~starlink_day.webp'
        ),
        Template(
            frame=2, area=(1168, 364, 1191, 387), color=(127, 80, 53)
            # source='~starlink_night.webp'
        ),
    )
)
# The StarLink banner of a catch (星结成功！), on the world HUD or in star-link mode. A species caught before has no showcase after it
STARLINK_SUCCESS = Asset(
    path=_path_, name='STARLINK_SUCCESS',
    search=(0, 40, 1280, 620),
    match=Template.match_template_luma,
    similarity=0.8,
    template=lambda: (
        Template(
            area=(78, 382, 300, 424), color=(253, 216, 177)
            # source='~starlink_success.webp'
        ),
        Template(
            frame=2, area=(500, 190, 700, 234), color=(102, 167, 158)
            # source='~kf_starlink_in.webp'
        ),
        Template(
            frame=3, area=(506, 195, 706, 239), color=(137, 184, 215)
            # source='~00489_103936_catch.webp'
        ),
        Template(
            frame=4, area=(488, 98, 718, 148), color=(127, 180, 208)
            # source='~kf_sl3.webp'
        ),
    )
)
