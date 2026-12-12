from alasio.assets.template import Asset, Template


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m dev_tools.button_extract ```

_path_ = 'assets/home/labour'

# Hub, the label 奇波管理 of the labour button
HOME_GOTO_LABOUR = Asset(
    path=_path_, name='HOME_GOTO_LABOUR',
    button=(1140, 590, 1206, 660),
    template=lambda: (
        Template(
            area=(1136, 648, 1210, 671), color=(100, 108, 92)
            # source='~hub.webp'
        ),
        Template(
            lang='jp', area=(1133, 647, 1213, 674), color=(93, 101, 86)
            # source='~page_home.webp'
        ),
    )
)
# The minus at the top left of a kibo of the grid that is in the labour pool
LABOUR_ASSIGNED = Asset(
    path=_path_, name='LABOUR_ASSIGNED',
    search=(20, 90, 420, 640),
    template=lambda: (
        Template(
            area=(27, 98, 41, 110), color=(203, 196, 175)
            # source='~labour_f_element.webp'
        ),
    )
)
# 劳作管理, the title
LABOUR_CHECK = Asset(
    path=_path_, name='LABOUR_CHECK',
    template=lambda: (
        Template(
            area=(74, 25, 166, 53), color=(166, 172, 157)
            # source='~labour_open_0.webp'
        ),
        Template(
            lang='jp', area=(71, 23, 167, 54), color=(169, 175, 160)
            # source='~page_home_labour.webp'
        ),
    )
)
# 劳作管理, the filter button under the grid
LABOUR_FILTER = Asset(
    path=_path_, name='LABOUR_FILTER',
    template=lambda: (
        Template(
            area=(420, 659, 447, 687), color=(216, 220, 215)
            # source='~labour_open_0.webp'
        ),
    )
)
# 奇波筛选中 under the grid while a filter is on, its X clears it
LABOUR_FILTERED = Asset(
    path=_path_, name='LABOUR_FILTERED',
    button=(42, 657, 74, 689),
    template=lambda: (
        Template(
            area=(75, 660, 192, 686), color=(130, 142, 116)
            # source='~labour_f_element.webp'
        ),
        Template(
            lang='jp', area=(82, 658, 239, 686), color=(140, 150, 120)
            # source='~jp_labour_filtered.webp'
        ),
    )
)
# 筛选, the title of the filter popup
LABOUR_FILTER_CHECK = Asset(
    path=_path_, name='LABOUR_FILTER_CHECK',
    template=lambda: (
        Template(
            area=(88, 127, 130, 150), color=(178, 178, 177)
            # source='~labour_filter_0.webp'
        ),
        Template(
            lang='jp', area=(90, 128, 188, 152), color=(210, 210, 209)
            # source='~jp_labour_filter.webp'
        ),
    )
)
# The filter popup, 确认
LABOUR_FILTER_CONFIRM = Asset(
    path=_path_, name='LABOUR_FILTER_CONFIRM',
    button=(915, 620, 1158, 657),
    template=lambda: (
        Template(
            area=(1010, 625, 1070, 652), color=(80, 82, 82)
            # source='~labour_filter_0.webp'
        ),
        Template(
            lang='jp', area=(1026, 626, 1071, 650), color=(111, 112, 113)
            # source='~jp_labour_filter.webp'
        ),
    )
)
