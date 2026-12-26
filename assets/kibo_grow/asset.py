from alasio.assets.template import Asset, Template


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m dev_tools.button_extract ```

_path_ = 'assets/kibo_grow'

# The dialog 奇波成长 (奇波成长不可逆转，确认要继续吗?) of an evolution
EVOLVE_CHECK = Asset(
    path=_path_, name='EVOLVE_CHECK',
    template=lambda: (
        Template(
            area=(304, 265, 367, 286), color=(186, 190, 191)
            # source='~151407_g23_badge.webp'
        ),
    )
)
# 奇波喂食, the popup 因子详情; it grows upwards with the factors, title y 248 for 8 factors, 551 for 1-2
FACTOR_DETAIL = Asset(
    path=_path_, name='FACTOR_DETAIL',
    search=(383, 220, 482, 580),
    template=lambda: (
        Template(
            area=(403, 341, 462, 360), color=(133, 134, 134)
            # source='~155144_h03_fox_factors.webp'
        ),
    )
)
# 奇波喂食 fruits, the label 因子果实 (it moves down with the other sections)
FACTOR_FRUIT = Asset(
    path=_path_, name='FACTOR_FRUIT',
    search=(32, 100, 131, 700),
    template=lambda: (
        Template(
            area=(52, 363, 111, 380), color=(189, 192, 200)
            # source='~151913_g35_bat_fruits.webp'
        ),
    )
)
# 奇波喂食, 因子数量已满，喂食可替换现有因子 (8 factors)
FACTOR_FULL = Asset(
    path=_path_, name='FACTOR_FULL',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(877, 617, 966, 635), color=(178, 184, 187)
            # source='~155642_h19_fox_factors8b.webp'
        ),
    )
)
# 新增因子 after feeding a 因子果实, closed by a tap on the blank
FACTOR_NEW = Asset(
    path=_path_, name='FACTOR_NEW',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(588, 165, 692, 192), color=(142, 147, 158)
            # source='~155336_h09_confirm_a.webp'
        ),
    )
)
# Item tip, the label 拥有数量 above the owned count
ITEM_TIP = Asset(
    path=_path_, name='ITEM_TIP',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(165, 195, 216, 209), color=(67, 69, 75)
            # source='~152327_g50_coin_tip.webp'
        ),
        Template(
            lang='jp', area=(165, 195, 204, 209), color=(68, 69, 74)
            # source='~jp_train_tip.webp'
        ),
    )
)
# 因子突变 of a full kibo, 突变 (take the new factor)
MUTATION_APPLY = Asset(
    path=_path_, name='MUTATION_APPLY',
    template=lambda: (
        Template(
            area=(876, 438, 915, 486), color=(244, 212, 163)
            # source='~155529_h15_fox_mut3b.webp'
        ),
    )
)
# 奇波小屋, 因子突变 of the selected kibo, with its charges (x2) left of it
MUTATION_BUTTON = Asset(
    path=_path_, name='MUTATION_BUTTON',
    button=(862, 648, 1075, 688),
    template=lambda: (
        Template(
            area=(970, 657, 1043, 678), color=(112, 113, 116)
            # source='~152120_g43_bat_box.webp'
        ),
    )
)
# 因子突变 of a full kibo, 保持 (keep the old factor, the new one is dropped after a 提示)
MUTATION_KEEP = Asset(
    path=_path_, name='MUTATION_KEEP',
    template=lambda: (
        Template(
            area=(876, 258, 915, 302), color=(235, 235, 235)
            # source='~155529_h15_fox_mut3b.webp'
        ),
    )
)
# 因子突变 of a full kibo, 突变不可逆转，请谨慎选择 under the old and the new factor
MUTATION_REPLACE = Asset(
    path=_path_, name='MUTATION_REPLACE',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(525, 514, 718, 532), color=(163, 170, 156)
            # source='~155529_h15_fox_mut3b.webp'
        ),
    )
)
# 因子突变 result, a factor added (NEW), closed by a tap on the blank
MUTATION_RESULT = Asset(
    path=_path_, name='MUTATION_RESULT',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(586, 164, 695, 192), color=(133, 139, 143)
            # source='~152134_g44_mut.webp'
        ),
    )
)
# 选择陪练奇波 (潜能训练): the dark rabbit before the title, white on the page before it and on 奇波喂食
PARTNER_CHECK = Asset(
    path=_path_, name='PARTNER_CHECK',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(43, 24, 68, 54), color=(161, 165, 178)
            # source='~jp_train_partner.webp'
        ),
    )
)
# 潜能训练 and its 选择陪练奇波: the question mark of the rules
TRAIN_HELP = Asset(
    path=_path_, name='TRAIN_HELP',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(1148, 20, 1172, 54), color=(177, 209, 205)
            # source='~jp_train_partner.webp'
        ),
    )
)
# 源脉, 源脉蜕变 (the last node, into the next stage)
VEIN_BREAK = Asset(
    path=_path_, name='VEIN_BREAK',
    button=(834, 608, 1186, 652),
    template=lambda: (
        Template(
            area=(968, 618, 1053, 641), color=(123, 126, 127)
            # source='~152238_g48_infuse_a.webp'
        ),
    )
)
# 源脉, 注能 (the next node of the stage)
VEIN_INFUSE = Asset(
    path=_path_, name='VEIN_INFUSE',
    button=(834, 608, 1186, 652),
    template=lambda: (
        Template(
            area=(989, 618, 1033, 641), color=(118, 120, 122)
            # source='~151834_g34_bat_ym.webp'
        ),
    )
)
# 源脉, 前往升级 (the kibo level is below the next stage)
VEIN_LEVEL = Asset(
    path=_path_, name='VEIN_LEVEL',
    template=lambda: (
        Template(
            area=(972, 618, 1058, 642), color=(116, 116, 118)
            # source='~150943_g06_yuanmai.webp'
        ),
    )
)
# 源脉, the label 蜕变阶段 above the stage
VEIN_STAGE = Asset(
    path=_path_, name='VEIN_STAGE',
    match=Template.match_template_luma,
    template=lambda: (
        Template(
            area=(975, 80, 1023, 95), color=(163, 172, 198)
            # source='~151834_g34_bat_ym.webp'
        ),
    )
)
# 奇波喂食, the tab 源脉 selected
VEIN_TAB_ON = Asset(
    path=_path_, name='VEIN_TAB_ON',
    button=(630, 16, 836, 50),
    template=lambda: (
        Template(
            area=(716, 24, 751, 43), color=(179, 185, 187)
            # source='~151834_g34_bat_ym.webp'
        ),
    )
)
