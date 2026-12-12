from alasio.assets.template import Asset, Template


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m dev_tools.button_extract ```

_path_ = 'assets/home/hatch'

# Hatchery, the title 选择使用的星结卡 of the card chooser
HATCH_CARDS_CHECK = Asset(
    path=_path_, name='HATCH_CARDS_CHECK',
    template=lambda: (
        Template(
            area=(170, 152, 324, 175), color=(174, 174, 172)
            # source='~hatch_cards.webp'
        ),
    )
)
# Hatchery card chooser, 使用 the selected card for this egg (设为默认 is never pressed)
HATCH_CARDS_USE = Asset(
    path=_path_, name='HATCH_CARDS_USE',
    button=(867, 513, 1117, 553),
    template=lambda: (
        Template(
            area=(984, 522, 1025, 545), color=(107, 108, 109)
            # source='~hatch_cards.webp'
        ),
    )
)
# Hatchery egg card, the red 当前选择的星结卡不足, the default star bond card is used up
HATCH_CARD_SHORT = Asset(
    path=_path_, name='HATCH_CARD_SHORT',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(939, 568, 1054, 581), color=(235, 181, 175)
            # source='~hatch_select_idle_0.webp'
        ),
    )
)
# Hatchery panel, the label 孵化效率 under the building tile; the title 孵化桩 of a hatchery without a kibo
# (派驻 +, no 孵化效率)
HATCH_CHECK = Asset(
    path=_path_, name='HATCH_CHECK',
    template=lambda: (
        Template(
            area=(148, 331, 206, 348), color=(180, 174, 161)
            # source='~hatch_panel_0.webp'
        ),
        Template(
            frame=2, area=(120, 127, 188, 152), color=(192, 189, 175)
            # source='~hatch18_open.webp'
        ),
        Template(
            lang='jp', area=(146, 329, 210, 350), color=(188, 182, 170)
            # source='~hatch_panel.webp'
        ),
        Template(
            lang='jp', frame=2, area=(118, 125, 232, 154), color=(169, 177, 152)
            # source='~hatch_nokibo.webp'
        ),
    )
)
# Hatchery egg card, the button 完成孵化 of a hatched egg
HATCH_COLLECT = Asset(
    path=_path_, name='HATCH_COLLECT',
    button=(862, 592, 1146, 626),
    template=lambda: (
        Template(
            area=(972, 600, 1037, 616), color=(130, 132, 133)
            # source='~hatch_close_1.webp'
        ),
        Template(
            lang='jp', area=(958, 594, 1050, 620), color=(94, 95, 98)
            # source='~jp_hatch_ready.webp'
        ),
    )
)
# Hatchery egg grid, the nest under an egg that is in no slot; the selected egg is drawn brighter and does not match
HATCH_EGG = Asset(
    path=_path_, name='HATCH_EGG',
    search=(370, 125, 800, 650),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(384, 282, 420, 300), color=(186, 157, 131)
            # source='~hatch_panel_0.webp'
        ),
    )
)
# Hatchery queue, 空闲中 of a free row
HATCH_IDLE = Asset(
    path=_path_, name='HATCH_IDLE',
    search=(150, 370, 345, 645),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(231, 595, 277, 612), color=(83, 82, 79)
            # source='~hatch_close_1.webp'
        ),
        Template(
            lang='jp', area=(226, 394, 276, 416), color=(75, 75, 71)
            # source='~hatch_panel.webp'
        ),
    )
)
# Hatchery egg grid, the bottom rim of the nest under any egg, whatever its colour; eggs in a slot carry HATCH_SLOTTED
HATCH_NEST = Asset(
    path=_path_, name='HATCH_NEST',
    search=(370, 125, 800, 650),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(461, 293, 513, 302), color=(169, 149, 132)
            # source='~hatch_panel_green.webp'
        ),
    )
)
# Hatchery queue, 孵化完成! of a row whose kibo can be taken
HATCH_READY = Asset(
    path=_path_, name='HATCH_READY',
    search=(150, 370, 345, 645),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(228, 409, 292, 425), color=(104, 84, 42)
            # source='~hatch_close_1.webp'
        ),
        Template(
            lang='jp', area=(224, 402, 315, 428), color=(84, 72, 47)
            # source='~jp_hatch_ready.webp'
        ),
    )
)
# Hatchery egg grid, the green tick at the top left of an egg that is in a slot
HATCH_SLOTTED = Asset(
    path=_path_, name='HATCH_SLOTTED',
    search=(370, 125, 800, 650),
    template=lambda: (
        Template(
            area=(385, 137, 399, 151), color=(204, 241, 226)
            # source='~hatch_panel_ready.webp'
        ),
    )
)
# Hatchery egg card, 开始孵化 of an egg that is in no slot
HATCH_START = Asset(
    path=_path_, name='HATCH_START',
    button=(1020, 592, 1146, 626),
    template=lambda: (
        Template(
            area=(1046, 601, 1109, 617), color=(131, 133, 134)
            # source='~hatch_select_idle_0.webp'
        ),
        Template(
            lang='jp', area=(1074, 597, 1112, 621), color=(112, 115, 116)
            # source='~hatch_panel.webp'
        ),
    )
)
# Building management, the egg on the nest of a hatchery tile; its name is hidden by a bubble when eggs are ready
HATCH_TILE = Asset(
    path=_path_, name='HATCH_TILE',
    search=(60, 85, 1040, 660),
    template=lambda: (
        Template(
            area=(517, 213, 566, 262), color=(162, 161, 91)
            # source='~hatch_building_3.webp'
        ),
    )
)
# Showcase of a hatched kibo, the hint 点击空白区域关闭 on the blank bottom; clicked to close, far from 一键放生
SHOWCASE_CLOSE = Asset(
    path=_path_, name='SHOWCASE_CLOSE',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(585, 681, 690, 696), color=(180, 169, 159)
            # source='~hatch_showcase.webp'
        ),
        Template(
            lang='jp', area=(580, 677, 694, 698), color=(194, 188, 194)
            # source='~jp_showcase.webp'
        ),
    )
)
