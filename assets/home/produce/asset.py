from alasio.assets.template import Asset, Template


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m dev_tools.button_extract ```

_path_ = 'assets/home/produce'

# Building management: label 一键收取 above the chest, shown when goods are ready in any building
BUILDING_COLLECT = Asset(
    path=_path_, name='BUILDING_COLLECT',
    search=(16, 476, 126, 538),
    button=(25, 540, 110, 640),
    template=lambda: (
        Template(
            area=(36, 496, 106, 518), color=(233, 209, 180)
            # source='~building_list_top_bubble.webp'
        ),
        Template(
            lang='jp', area=(13, 494, 125, 522), search=(1, 482, 137, 534), color=(230, 211, 187)
            # source='~page_home_building.webp'
        ),
    )
)
# 锻造铺: the title 装备制作 of the forging panel
FORGE_CHECK = Asset(
    path=_path_, name='FORGE_CHECK',
    template=lambda: (
        Template(
            area=(650, 66, 724, 86), color=(170, 161, 147)
            # source='~s5_forge_panel.webp'
        ),
        Template(
            lang='jp', area=(646, 62, 730, 88), color=(182, 174, 161)
            # source='~jp_forge.webp'
        ),
    )
)
# 锻造铺: 空闲中 of an idle row of the forging queue
FORGE_IDLE = Asset(
    path=_path_, name='FORGE_IDLE',
    search=(40, 430, 250, 710),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(125, 460, 171, 479), color=(77, 76, 72)
            # source='~s5_forge_panel.webp'
        ),
        Template(
            lang='jp', area=(122, 458, 176, 482), color=(73, 72, 68)
            # source='~jp_forge.webp'
        ),
    )
)
# 锻造铺: 开始生产 of the forging panel
FORGE_START = Asset(
    path=_path_, name='FORGE_START',
    button=(1060, 632, 1230, 668),
    template=lambda: (
        Template(
            area=(1102, 641, 1166, 660), color=(112, 113, 115)
            # source='~s5_forge_panel.webp'
        ),
        Template(
            lang='jp', area=(1092, 638, 1178, 664), color=(104, 106, 108)
            # source='~jp_forge.webp'
        ),
    )
)
# A star of the quality on the picture of an ingredient. On a dark picture (红茄酱) it scores 0.59, what is no star 0.45
PANEL_MATERIAL_STAR = Asset(
    path=_path_, name='PANEL_MATERIAL_STAR',
    match=Template.match_template_luma,
    similarity=0.52,
    template=lambda: (
        Template(
            area=(887, 258, 894, 265), color=(173, 182, 184)
            # source='~mill_card_corn.webp'
        ),
    )
)
# MIN of the quantity row of a production card; the card of a dish (烹饪锅) has it 12 px higher, the match tells where the row is
PANEL_MIN = Asset(
    path=_path_, name='PANEL_MIN',
    search=(850, 530, 910, 590),
    button=(860, 549, 904, 573),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(868, 554, 892, 568), color=(122, 123, 126)
            # source='~produce_quantity_29.webp'
        ),
    )
)
# The switch beside 优先低品质食材 / 优先高品质食材 on the card of a dish or flour
PANEL_QUALITY_SWITCH = Asset(
    path=_path_, name='PANEL_QUALITY_SWITCH',
    search=(940, 356, 1040, 390),
    template=lambda: (
        Template(
            area=(966, 364, 984, 382), color=(212, 205, 195)
            # source='~cook_idle.webp'
        ),
    )
)
# Panel of a production building: 制造中 instead of 开始生产 while a 1/1 recipe (a saddle) is being made
PRODUCE_BUSY = Asset(
    path=_path_, name='PRODUCE_BUSY',
    template=lambda: (
        Template(
            area=(981, 600, 1028, 619), color=(204, 193, 180)
            # source='~produce_saddle_busy.webp'
        ),
        Template(
            lang='jp', area=(978, 598, 1031, 622), color=(209, 198, 185)
            # source='~jp_produce_saddle_busy.webp'
        ),
    )
)
# Panel of a production building (熔炉, 工作台 ...), 开始生产 of the start bar; the label 生产效率 is missing when no kibo is stationed
PRODUCE_CHECK = Asset(
    path=_path_, name='PRODUCE_CHECK',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(1044, 600, 1111, 620), color=(107, 109, 111)
            # source='~produce_furnace.webp'
        ),
        Template(
            lang='jp', area=(1033, 596, 1120, 621), color=(107, 109, 110)
            # source='~HomeProduce.webp'
        ),
    )
)
# Panel of a production building: 前往查看 on a locked recipe
PRODUCE_LOCKED = Asset(
    path=_path_, name='PRODUCE_LOCKED',
    button=(862, 592, 1146, 626),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(965, 596, 1041, 622), color=(96, 97, 99)
            # source='~produce_card_locked.webp'
        ),
    )
)
