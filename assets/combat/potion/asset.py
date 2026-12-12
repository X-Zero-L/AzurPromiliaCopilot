from alasio.assets.template import Asset, Template


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m dev_tools.button_extract ```

_path_ = 'assets/combat/potion'

# Bag: 使用 on the action button of the item panel, the button reads 打开 / 强化 for other items
ITEM_USE = Asset(
    path=_path_, name='ITEM_USE',
    button=(950, 618, 1224, 650),
    template=lambda: (
        Template(
            area=(1069, 623, 1103, 642), color=(122, 123, 125)
            # source='~detail_expiring.webp'
        ),
        Template(
            lang='jp', area=(1065, 619, 1107, 647), color=(95, 97, 99)
            # source='~jp_item_panel.webp'
        ),
    )
)
# Use dialog of an item: the MIN pill of the quantity bar
USE_CHECK = Asset(
    path=_path_, name='USE_CHECK',
    template=lambda: (
        Template(
            area=(521, 469, 555, 494), color=(142, 144, 145)
            # source='~use_dialog.webp'
        ),
    )
)
# Use dialog of an item: the X at its upper right
USE_CLOSE = Asset(
    path=_path_, name='USE_CLOSE',
    button=(1140, 182, 1174, 215),
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(1145, 187, 1168, 210), color=(109, 112, 111)
            # source='~use_dialog.webp'
        ),
    )
)
# Use dialog of an item: 使用
USE_CONFIRM = Asset(
    path=_path_, name='USE_CONFIRM',
    button=(882, 466, 1076, 496),
    template=lambda: (
        Template(
            area=(960, 471, 996, 490), color=(126, 127, 128)
            # source='~use_dialog.webp'
        ),
        Template(
            lang='jp', area=(938, 466, 1017, 494), color=(96, 97, 99)
            # source='~jp_item_use.webp'
        ),
    )
)
