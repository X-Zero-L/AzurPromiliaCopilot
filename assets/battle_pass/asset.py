from alasio.assets.template import Asset, Template


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m dev_tools.button_extract ```

_path_ = 'assets/battle_pass'

# 打开 of the item panel of the bag (a box)
BAG_OPEN = Asset(
    path=_path_, name='BAG_OPEN',
    button=(941, 614, 1232, 653),
    template=lambda: (
        Template(
            area=(1060, 620, 1114, 646), color=(76, 77, 80)
            # source='~bag_soul_box.webp'
        ),
        Template(
            lang='jp', area=(1064, 620, 1107, 646), color=(86, 87, 89)
            # source='~page_bag.webp'
        ),
    )
)
# The 特别记忆礼盒 in the 道具 grid of the bag
BAG_SOUL_BOX = Asset(
    path=_path_, name='BAG_SOUL_BOX',
    search=(100, 130, 900, 680),
    template=lambda: (
        Template(
            area=(128, 150, 184, 212), color=(162, 154, 151)
            # source='~bag_soul_box.webp'
        ),
    )
)
# Battle pass: the title 普罗米利亚游记 at the top left, on both tabs
BATTLE_PASS_CHECK = Asset(
    path=_path_, name='BATTLE_PASS_CHECK',
    match=Template.match_template_luma_glyph,
    template=lambda: (
        Template(
            area=(78, 29, 226, 51), color=(128, 138, 161)
            # source='~R2_pass_open.webp'
        ),
        Template(
            lang='jp', area=(41, 24, 74, 52), color=(123, 129, 148)
            # source='~jp_bp_dark.webp'
        ),
    )
)
# The pale green tick of a claimed task card, here the second of the row. The tick of a claimable one is on gold
CARD_CLAIMED = Asset(
    path=_path_, name='CARD_CLAIMED',
    match=Template.match_template_color,
    template=lambda: (
        Template(
            area=(514, 492, 546, 520), color=(238, 240, 234)
            # source='~battle_pass_tasks.webp'
        ),
    )
)
# Battle pass: the button 一键领取, shown only when something can be claimed
CLAIM_ALL = Asset(
    path=_path_, name='CLAIM_ALL',
    button=(1014, 552, 1244, 598),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(1087, 565, 1166, 584), color=(144, 152, 165)
            # source='~R2_pass_open.webp'
        ),
        Template(
            lang='jp', area=(1066, 562, 1190, 590), color=(131, 143, 160)
            # source='~jp_bp_page.webp'
        ),
    )
)
# Battle pass level up popup 游记等级提升, closed by clicking anywhere
LEVEL_UP = Asset(
    path=_path_, name='LEVEL_UP',
    button=(540, 580, 740, 640),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(580, 428, 702, 448), color=(156, 175, 207)
            # source='~R2_pass_claimed_tasks.webp'
        ),
        Template(
            lang='jp', area=(578, 423, 704, 452), color=(125, 150, 193)
            # source='~jp_bp_levelup.webp'
        ),
    )
)
# Main menu: the label 游记 of the battle pass entry
MENU_GOTO_BATTLE_PASS = Asset(
    path=_path_, name='MENU_GOTO_BATTLE_PASS',
    button=(940, 18, 984, 76),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(946, 59, 976, 75), color=(73, 76, 77)
            # source='~hud_tl_spiral_open.webp'
        ),
        Template(
            lang='jp', area=(940, 58, 992, 77), color=(68, 70, 69)
            # source='~jp_menu_labels.webp'
        ),
    )
)
# 编队 of the main menu
MENU_GOTO_TEAM = Asset(
    path=_path_, name='MENU_GOTO_TEAM',
    template=lambda: (
        Template(
            area=(782, 22, 824, 76), color=(80, 85, 88)
            # source='~menu.webp'
        ),
        Template(
            lang='jp', area=(780, 48, 831, 72), color=(36, 69, 101)
            # source='~jp_ac_a957ebca.webp'
        ),
    )
)
# Battle pass season cover, shown on the first visit of a season: the left end of the button 开启本期游记 (no text)
SEASON_START = Asset(
    path=_path_, name='SEASON_START',
    button=(960, 570, 1150, 615),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(850, 566, 970, 620), color=(137, 161, 187)
            # source='~R2_pass_ready.webp'
        ),
    )
)
# Title 游记灵子领取 of the page of the 特别记忆礼盒, five 五星灵子 to choose one from (the icon and 游记灵)
SOUL_CHOICE_CHECK = Asset(
    path=_path_, name='SOUL_CHOICE_CHECK',
    template=lambda: (
        Template(
            area=(37, 22, 116, 50), color=(137, 138, 137)
            # source='~soul_choice.webp'
        ),
        Template(
            lang='jp', area=(37, 22, 67, 50), color=(119, 120, 120)
            # source='~soul_choice.webp'
        ),
    )
)
# The X of 游记灵子领取, leaves the choice for later, the box waits in the bag
SOUL_CHOICE_CLOSE = Asset(
    path=_path_, name='SOUL_CHOICE_CLOSE',
    button=(1222, 22, 1252, 52),
    template=lambda: (
        Template(
            area=(37, 22, 116, 50), color=(137, 138, 137)
            # source='~soul_choice.webp'
        ),
        Template(
            lang='jp', area=(37, 22, 67, 50), color=(119, 120, 120)
            # source='~soul_choice.webp'
        ),
    )
)
# 确认领取 under the cards of 游记灵子领取, shown once a card is selected
SOUL_CONFIRM = Asset(
    path=_path_, name='SOUL_CONFIRM',
    button=(490, 648, 792, 686),
    template=lambda: (
        Template(
            area=(560, 650, 722, 680), color=(205, 175, 122)
            # source='~soul_selected.webp'
        ),
    )
)
# 获得灵子, the showcase of a 灵子 just taken (its art, name, profession, stars), left by the skip button at the top right; the share button above the label is never touched
SOUL_GET = Asset(
    path=_path_, name='SOUL_GET',
    button=(1224, 24, 1256, 56),
    template=lambda: (
        Template(
            area=(1172, 630, 1228, 652), color=(218, 205, 170)
            # source='~soul_get.webp'
        ),
        Template(
            lang='jp', area=(1163, 633, 1222, 654), color=(226, 213, 175)
            # source='~jp_soulget.webp'
        ),
    )
)
# Battle pass: bottom tab 奖励 selected (gold star on the blue pill, no text: its font differs); click to select it
TAB_REWARD_ON = Asset(
    path=_path_, name='TAB_REWARD_ON',
    button=(440, 676, 590, 712),
    template=lambda: (
        Template(
            area=(461, 677, 491, 707), color=(133, 158, 181)
            # source='~menu_battle_pass.webp'
        ),
    )
)
# Battle pass: bottom tab 任务 selected (gold list icon on the blue pill, no text: its font differs); click to select it
TAB_TASK_ON = Asset(
    path=_path_, name='TAB_TASK_ON',
    button=(720, 676, 870, 712),
    template=lambda: (
        Template(
            area=(720, 678, 747, 707), color=(120, 149, 178)
            # source='~R2_pass_open.webp'
        ),
    )
)
# Battle pass tasks: side tab 日常任务 selected (white text on dark blue); click to select it
TASK_DAILY_ON = Asset(
    path=_path_, name='TASK_DAILY_ON',
    button=(64, 345, 192, 420),
    template=lambda: (
        Template(
            area=(89, 371, 168, 392), color=(157, 177, 204)
            # source='~battle_pass_tasks.webp'
        ),
        Template(
            lang='jp', area=(60, 367, 194, 392), color=(124, 151, 187)
            # source='~bp_daily.webp'
        ),
    )
)
# Battle pass tasks: side tab 本期任务 selected; click to select it
TASK_SEASON_ON = Asset(
    path=_path_, name='TASK_SEASON_ON',
    button=(64, 520, 192, 595),
    template=lambda: (
        Template(
            area=(88, 537, 168, 557), color=(160, 179, 204)
            # source='~battle_pass_tasks_season.webp'
        ),
        Template(
            lang='jp', area=(68, 534, 187, 558), color=(127, 152, 187)
            # source='~bp_season.webp'
        ),
    )
)
# Battle pass tasks: side tab 周常任务 selected; click to select it
TASK_WEEKLY_ON = Asset(
    path=_path_, name='TASK_WEEKLY_ON',
    button=(64, 432, 192, 505),
    template=lambda: (
        Template(
            area=(88, 449, 168, 469), color=(160, 179, 204)
            # source='~R2_pass_open.webp'
        ),
        Template(
            lang='jp', area=(59, 447, 196, 469), color=(118, 145, 182)
            # source='~bp_weekly.webp'
        ),
    )
)
