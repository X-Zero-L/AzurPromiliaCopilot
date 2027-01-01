"""
Templates that hold a CN text and have no JP one: on the JP client they never match, and nobody is told (12-30: whole
steps are left out there, without an error). The known ones are listed, a new one has to be cut from a JP screenshot as
well (docs/DEVELOPMENT.md, 多服务器 / 多语言素材) or be added here on purpose.
"""
import importlib
import re

import cv2
from alasio.assets.template import Asset

from dev_tools.match_matrix import iter_asset_folders
from module.base.button import TemplateState
from module.ocr.models import OCR_MODEL

# folder/asset, what it says; a text of one character or under an icon is not found by the test.
# 因子突变 and 源脉 are closed on JP on purpose
KNOWN = """
abyss/combat/ABYSS_RESULT_BACK 返回
abyss/combat/ABYSS_RESULT_NEXT 下一关
base/popup/PREMIUM_FURNITURE_CHECK 星愿家私
base/popup/TRADE_ERROR_CHECK 交易站操作错误
battle_pass/SOUL_CONFIRM 确认领取
explore/MG_BOWLING_LEAVE 放弃挑战
explore/MG_BOWLING_LEAVE_CHECK 重新挑战
explore/MG_CHALLENGE_CHECK 挑战目标
explore/MG_MUSIC_END 结束挑战
explore/MG_MUSIC_RESULT_END 结束挑战
explore/MG_MUSIC_RESUME 继续游戏
explore/MG_PHOTO_FOUND 发现乌咪了！
explore/MG_RESCUE_ESCORT 带奇波到安全处
explore/MG_RESCUE_GOAL 解救奇波
explore/MG_RESTART 重新挑战
explore/MG_TILE_RESET_BODY 是否要放弃当前挑战
explore/MG_TILE_RESET_CHECK 放弃挑战
explore/mole/MG_MOLE_GOAL 阻止捣乱的地息灵
explore/pillow/MG_PILLOW_GOLD 掉落抱枕不超过三个
explore/pillow/MG_PILLOW_TITLE 堆叠缤纷抱枕
freebies/EVENT_GOTO_SIGNIN 来自星海的礼赠
freebies/SHOP_DAY_CLAIM 可领取
freebies/SIGNIN_CHECK 的礼赠
freebies/SURVEY_CHECK 奇波侦查队
grow/gear/STAR_FILL_CHECK 补齐材料
grow/level/LEVEL_CAPPED 星识等级30可
home/fruit/CROP_ERADICATE 铲除
home/produce/PRODUCE_LOCKED 前往查看
home/scene/EXPAND_SUBMIT 提交
kibo_grow/EVOLVE_CHECK 奇波成长
kibo_grow/FACTOR_FULL 因子数量已
kibo_grow/MUTATION_APPLY 突变 (under its icon)
kibo_grow/MUTATION_BUTTON 因子突变
kibo_grow/MUTATION_KEEP 保持 (under its icon)
kibo_grow/MUTATION_REPLACE 突变不可逆转，请谨慎选择
kibo_grow/MUTATION_RESULT 因子突变
kibo_grow/VEIN_BREAK 源脉蜕变
kibo_grow/VEIN_LEVEL 前往升级
kiboduel/DUEL_MAP_GUIDE_DESELECT 请取消选择这位对决者
story/STORY_SUMMARY_CHECK 剧情梗概
story/quest/HANDIN_SUBMIT 提交
trial/GUIDE_MAP_LEVEL 点击地图等级按钮
trial/GUIDE_OPEN_MAP 点击打开地图
trial/LEVEL_INTRO 地图等级
"""


def templates_of(asset):
    templates = asset._template_lambda
    return templates if type(templates) is tuple else templates()


def cn_text(asset, template):
    """
    Returns:
        str: The text on the template if it has two characters or more, '' for an icon
    """
    image = TemplateState(asset, template).image
    height, width = image.shape[:2]
    if width < 1.4 * height:
        # No room for two characters
        return ''
    text, score = OCR_MODEL.rec(cv2.copyMakeBorder(image, 6, 6, 8, 8, cv2.BORDER_REPLICATE))
    return text.strip() if score > 0.6 and len(re.findall('[\u4e00-\u9fff]', text)) >= 2 else ''


def test_no_new_template_of_cn_alone():
    found, without = {}, set()
    for folder in iter_asset_folders([], everything=True):
        module = importlib.import_module(folder.replace('/', '.') + '.asset')
        for name, asset in vars(module).items():
            if not isinstance(asset, Asset) or any(template.lang == 'jp' for template in templates_of(asset)):
                continue
            key = f'{folder.removeprefix("assets/")}/{name}'
            without.add(key)
            text = next(filter(None, (cn_text(asset, template) for template in templates_of(asset))), '')
            if text:
                found[key] = text
    known = {line.split()[0] for line in KNOWN.strip().splitlines()}
    new = {key: text for key, text in found.items() if key not in known}
    assert not new, f'These hold a CN text and have no JP template: {new}'
    # Cut for JP by now, or gone
    assert not known - without
