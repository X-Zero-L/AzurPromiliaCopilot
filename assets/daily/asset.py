from alasio.assets.template import Asset, Template


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m dev_tools.button_extract ```

_path_ = 'assets/daily'

# Activity page: the star diamond at the bottom left, on both tabs
ACTIVITY_CHECK = Asset(
    path=_path_, name='ACTIVITY_CHECK',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(150, 620, 200, 670), color=(145, 137, 120)
            # source='~menu_activity.webp'
        ),
    )
)
# Activity page: tab 日常活跃 selected (dark text on the white pill); click to select it
ACTIVITY_DAILY_ON = Asset(
    path=_path_, name='ACTIVITY_DAILY_ON',
    button=(431, 26, 623, 53),
    template=lambda: (
        Template(
            area=(496, 29, 561, 49), color=(179, 184, 187)
            # source='~menu_activity.webp'
        ),
        Template(
            lang='jp', area=(493, 23, 561, 52), color=(212, 215, 217)
            # source='~page_activity.webp'
        ),
    )
)
# Activity page: tab 周常活跃 selected (dark text on the white pill); click to select it
ACTIVITY_WEEKLY_ON = Asset(
    path=_path_, name='ACTIVITY_WEEKLY_ON',
    button=(655, 26, 849, 53),
    template=lambda: (
        Template(
            area=(720, 29, 786, 49), color=(185, 187, 185)
            # source='~activity_weekly.webp'
        ),
        Template(
            lang='jp', area=(702, 23, 800, 51), color=(221, 221, 219)
            # source='~DailyQuest.webp'
        ),
    )
)
# Main menu: the label 活跃 of the activity entry
MENU_GOTO_ACTIVITY = Asset(
    path=_path_, name='MENU_GOTO_ACTIVITY',
    button=(1047, 18, 1091, 76),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(1053, 59, 1084, 75), color=(70, 73, 73)
            # source='~hud_tl_spiral_open.webp'
        ),
        Template(
            lang='jp', area=(1048, 53, 1089, 79), color=(49, 55, 57)
            # source='~042_menu2.webp'
        ),
    )
)
# Activity quest row: white 领取 on the glowing button, the row can be claimed
ROW_CLAIM = Asset(
    path=_path_, name='ROW_CLAIM',
    search=(1140, 120, 1225, 555),
    button=(1130, 160, 1230, 205),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(1164, 174, 1197, 190), color=(155, 189, 239)
            # source='~menu_activity.webp'
        ),
        Template(
            lang='jp', area=(1143, 174, 1215, 199), color=(239, 185, 125)
            # source='~jp_daily_rows.webp'
        ),
    )
)
# Activity quest row: grey 已领取, reward claimed
ROW_CLAIMED = Asset(
    path=_path_, name='ROW_CLAIMED',
    search=(1140, 120, 1225, 555),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(1157, 150, 1204, 166), color=(138, 145, 153)
            # source='~activity_daily_scrolled_3.webp'
        ),
        Template(
            frame=2, area=(1157, 150, 1204, 166), color=(155, 146, 136)
            # source='~activity_weekly_scrolled_2.webp'
        ),
        Template(
            lang='jp', area=(1142, 514, 1216, 540), color=(162, 156, 147)
            # source='~jp_daily_rows.webp'
        ),
    )
)
# Activity quest row: 前往> button, in progress with a shortcut
ROW_GOTO = Asset(
    path=_path_, name='ROW_GOTO',
    search=(1140, 120, 1225, 555),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(1161, 350, 1207, 366), color=(166, 196, 245)
            # source='~activity_daily_scrolled.webp'
        ),
        Template(
            frame=2, area=(1161, 288, 1207, 305), color=(232, 207, 163)
            # source='~activity_weekly.webp'
        ),
        Template(
            lang='jp', area=(1149, 401, 1219, 427), color=(238, 210, 162)
            # source='~jp_daily_rows.webp'
        ),
    )
)
# Activity quest row: 进行中, in progress
ROW_PROGRESS = Asset(
    path=_path_, name='ROW_PROGRESS',
    search=(1140, 120, 1225, 555),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(1157, 288, 1213, 304), color=(196, 206, 220)
            # source='~menu_activity.webp'
        ),
        Template(
            lang='jp', area=(1151, 282, 1210, 309), color=(211, 219, 229)
            # source='~page_activity.webp'
        ),
    )
)
