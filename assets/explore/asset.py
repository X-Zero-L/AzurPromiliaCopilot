from alasio.assets.template import Asset, Template


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m dev_tools.button_extract ```

_path_ = 'assets/explore'

# 探索度 sub-region panel fixed category header (奇波解谜 / 探索挑战)
EXPLORE_PANEL_CHECK = Asset(
    path=_path_, name='EXPLORE_PANEL_CHECK',
    search=(795, 200, 1000, 245),
    template=lambda: (
        Template(
            area=(808, 212, 986, 233), color=(222, 219, 210)
            # source='~c1_explore.webp'
        ),
        Template(
            lang='jp', area=(797, 211, 880, 231), color=(217, 213, 204)
            # source='~jp_explore.webp'
        ),
    )
)
# 挑战目标 top-left HUD header during an active open-world challenge
MG_CHALLENGE_CHECK = Asset(
    path=_path_, name='MG_CHALLENGE_CHECK',
    search=(16, 86, 120, 128),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(26, 96, 102, 118), color=(125, 155, 173)
            # source='~T19_pl12036_2_ui.webp'
        ),
    )
)
# Top-left exit button inside an active open-world minigame HUD
MG_EXIT = Asset(
    path=_path_, name='MG_EXIT',
    search=(16, 16, 68, 68),
    button=(20, 22, 64, 66),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(26, 26, 58, 58), color=(133, 171, 199)
            # source='~T19_pl12036_2_ui.webp'
        ),
    )
)
# 寻觅潜影 target framed, 发现乌咪了！
MG_PHOTO_FOUND = Asset(
    path=_path_, name='MG_PHOTO_FOUND',
    search=(605, 137, 734, 179),
    match=Template.match_template_color,
    similarity=0.8,
    template=lambda: (
        Template(
            area=(615, 144, 723, 171), color=(228, 242, 234)
            # source='~photo_found_masked.webp'
        ),
    )
)
# 重新挑战 top-left HUD button during an active open-world challenge
MG_RESTART = Asset(
    path=_path_, name='MG_RESTART',
    search=(16, 182, 130, 224),
    button=(20, 186, 126, 218),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(27, 192, 117, 214), color=(103, 164, 182)
            # source='~T19_pl12036_2_ui.webp'
        ),
    )
)
# 挑战目标 left HUD header below minimap during an active open-world challenge
MG_SUBMAP_CHALLENGE_CHECK = Asset(
    path=_path_, name='MG_SUBMAP_CHALLENGE_CHECK',
    search=(16, 210, 120, 256),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(26, 221, 102, 244), color=(100, 118, 112)
            # source='~T31_pl20242_f47.webp'
        ),
    )
)
# 重新挑战 left HUD button below minimap during an active open-world challenge
MG_SUBMAP_RESTART = Asset(
    path=_path_, name='MG_SUBMAP_RESTART',
    search=(16, 282, 130, 324),
    button=(20, 286, 126, 318),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(27, 292, 117, 314), color=(63, 106, 108)
            # source='~T31_pl20242_f47.webp'
        ),
    )
)
