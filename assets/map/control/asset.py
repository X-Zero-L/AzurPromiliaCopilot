from alasio.assets.template import Asset, Template


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m dev_tools.button_extract ```

_path_ = 'assets/map/control'

# Flying mount HUD: descend button (white winged down arrow, exclusive to active flight)
FLY_DOWN = Asset(
    path=_path_, name='FLY_DOWN',
    search=(1108, 457, 1190, 510),
    match=Template.match_template_luma,
    similarity=0.75,
    template=lambda: (
        Template(
            area=(1116, 465, 1182, 502), color=(157, 154, 144)
            # source='~04_triple_jump_air1.webp'
        ),
    )
)
# Flying mount HUD: ascend button (white winged up arrow)
FLY_UP = Asset(
    path=_path_, name='FLY_UP',
    search=(1030, 385, 1112, 437),
    match=Template.match_template_luma,
    similarity=0.75,
    template=lambda: (
        Template(
            area=(1038, 393, 1104, 429), color=(153, 150, 142)
            # source='~04_triple_jump_air1.webp'
        ),
    )
)
# Mount HUD: sprint/dash button ready (horse icon visible, not on numeric cooldown)
MOUNT_DASH = Asset(
    path=_path_, name='MOUNT_DASH',
    search=(989, 626, 1066, 692),
    match=Template.match_template_luma,
    similarity=0.68,
    template=lambda: (
        Template(
            area=(995, 632, 1060, 686), color=(79, 122, 145)
            # source='~cal_03_climb2.webp'
        ),
    )
)
# Mount roulette overlay center badge (点击编辑轮盘)
MOUNT_ROULETTE_CHECK = Asset(
    path=_path_, name='MOUNT_ROULETTE_CHECK',
    search=(575, 310, 705, 400),
    match=Template.match_template_luma,
    similarity=0.8,
    template=lambda: (
        Template(
            area=(595, 330, 685, 380), color=(38, 58, 70)
            # source='~mount_roulette.webp'
        ),
        Template(
            lang='jp', area=(574, 341, 704, 359), search=(562, 329, 716, 371), color=(54, 82, 94)
            # source='~jp_mount_roulette.webp'
        ),
    )
)
# Mount roulette 零食袋 entry button
MOUNT_ROULETTE_SNACK = Asset(
    path=_path_, name='MOUNT_ROULETTE_SNACK',
    search=(330, 445, 416, 495),
    button=(340, 460, 452, 496),
    match=Template.match_template_luma,
    similarity=0.82,
    template=lambda: (
        Template(
            area=(350, 460, 396, 480), color=(67, 74, 66)
            # source='~mount_roulette.webp'
        ),
        Template(
            lang='jp', area=(349, 462, 404, 482), color=(72, 68, 65)
            # source='~jp_mount_roulette.webp'
        ),
    )
)
# PageMountSnackBag header bar (坐骑饱腹值自动回复设置)
SNACK_BAG_CHECK = Asset(
    path=_path_, name='SNACK_BAG_CHECK',
    search=(460, 435, 660, 488),
    match=Template.match_template_luma,
    similarity=0.82,
    template=lambda: (
        Template(
            area=(478, 449, 643, 474), color=(91, 92, 94)
            # source='~mount_snack_bag.webp'
        ),
        Template(
            lang='jp', area=(432, 451, 643, 472), search=(420, 439, 655, 484), color=(89, 89, 87)
            # source='~jp_snack_bag.webp'
        ),
    )
)
# PageMountSnackBag top-right close X button
SNACK_BAG_CLOSE = Asset(
    path=_path_, name='SNACK_BAG_CLOSE',
    search=(1204, 20, 1266, 82),
    button=(1220, 36, 1250, 66),
    match=Template.match_template_luma,
    similarity=0.8,
    template=lambda: (
        Template(
            area=(1218, 34, 1252, 68), color=(60, 67, 66)
            # source='~mount_snack_bag.webp'
        ),
    )
)
# PageMountSnackBag 一键添加 button
SNACK_BAG_ONEKEY = Asset(
    path=_path_, name='SNACK_BAG_ONEKEY',
    search=(1115, 590, 1205, 678),
    button=(1134, 608, 1186, 660),
    match=Template.match_template_color,
    similarity=0.8,
    template=lambda: (
        Template(
            area=(1132, 605, 1188, 661), color=(222, 194, 108)
            # source='~mount_snack_bag.webp'
        ),
        Template(
            lang='jp', area=(1132, 605, 1188, 661), color=(215, 187, 101)
            # source='~jp_snack_bag.webp'
        ),
    )
)
# World HUD: the joystick at rest, a standing figure in its middle. Pushed it is a walking one off the middle
STICK_IDLE = Asset(
    path=_path_, name='STICK_IDLE',
    search=(170, 503, 230, 563),
    match=Template.match_template_luma,
    similarity=0.6,
    template=lambda: (
        Template(
            area=(188, 519, 212, 547), color=(206, 196, 196)
            # source='~tracker_bright.webp'
        ),
    )
)
