"""
The Japanese client draws its serif titles in a round gothic font on some phones (01-01, a player's log: the tab of
漫遊記 0.649, the receipt of the homestead 0.761). These signs carry no text: they hold with the words painted over,
in both languages.
"""
import pytest
from alasio.base.image.imfile import image_load

from assets.battle_pass.asset import TAB_REWARD_ON, TAB_TASK_ON
from assets.home.hub.asset import HARVEST_CHECK, UPGRADE_CHECK
from module.base.button import get_button
from module.base.lang import set_game_lang

# The asset, a frame of it and where the words are
SIGNS = [
    (TAB_REWARD_ON, 'battle_pass/reward', (494, 676, 543, 708)),
    (TAB_TASK_ON, 'battle_pass/task_daily', (752, 678, 833, 705)),
    (TAB_TASK_ON, 'battle_pass/jp_page', (752, 678, 833, 705)),
    (HARVEST_CHECK, 'home/harvest', (568, 189, 731, 217)),
    (UPGRADE_CHECK, 'home/upgrade', (552, 252, 730, 278)),
    (UPGRADE_CHECK, 'home/jp_upgrade', (552, 252, 730, 278)),
]


@pytest.mark.parametrize('lang', ['cn', 'jp'])
@pytest.mark.parametrize('asset, frame, words', SIGNS, ids=lambda v: getattr(v, 'name', None))
def test_sign_without_words(asset, frame, words, lang):
    frame = image_load(f'collection/{frame}.webp').copy()
    x1, y1, x2, y2 = words
    frame[y1:y2, x1:x2] = frame[y1, x1]
    set_game_lang(lang)
    try:
        assert get_button(asset).match(frame)
        for other in {sign for sign, _, _ in SIGNS} - {asset}:
            assert not get_button(other).match(frame)
    finally:
        set_game_lang('cn')
