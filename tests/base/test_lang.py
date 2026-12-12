from module.base.button import _BUTTONS, asset_lang, get_button
from module.base.lang import game_lang, set_game_lang
from module.device.app_control import AppControl
from types import SimpleNamespace


def test_language_switch_drops_buttons():
    from assets.map.bigmap.asset import BIGMAP_GOTO_WORLD
    try:
        set_game_lang('cn')
        get_button(BIGMAP_GOTO_WORLD)
        assert _BUTTONS
        set_game_lang('jp')
        assert game_lang() == 'jp'
        assert asset_lang() == ('', 'jp')
        assert not _BUTTONS
    finally:
        set_game_lang('cn')


def test_package_decides_language():
    try:
        app = AppControl.__new__(AppControl)
        app.config = SimpleNamespace(Game_PackageName='com.Yostar.AzurpromiliaJP', Game_CustomPackage='')
        assert app.package == 'com.Yostar.AzurpromiliaJP'
        assert app.server.id == 'jp_official'
        assert game_lang() == 'jp'
    finally:
        set_game_lang('cn')


def test_search_area_at_screen_edge_is_clamped():
    import numpy as np
    from module.base.button import TemplateState
    from alasio.assets.template import Asset, Template
    template = Template(area=(33, 18, 167, 59), color=(0, 0, 0))
    asset = Asset(path='assets/base/page', name='MENU_CHECK', template=lambda: (template,))
    state = TemplateState(asset, template)
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    area = state._search_area(image)
    assert area[1] == 0 and area[3] <= 720 and area[3] > area[1]


def test_shop_ready_flag_follows_the_server():
    from dataclasses import replace

    from module.config.server import SERVERS
    # The JP shop is on: its exchanges spend in-game currency and a pack is only claimed on its exact free text
    assert all(spec.shop_ready for spec in SERVERS.values())
    # A server whose payment words are not known keeps the shop tasks off
    assert replace(SERVERS['jp_official'], shop_ready=False).shop_ready is False
    app = AppControl.__new__(AppControl)
    app.config = SimpleNamespace(Game_PackageName='com.Yostar.AzurpromiliaJP', Game_CustomPackage='')
    try:
        assert app.shop_ready is True
    finally:
        set_game_lang('cn')


def test_every_template_fits_its_search_area():
    """
    A JP text is wider than the CN one: a template cut wider than the search area it inherits from the CN
    asset can never match (similarity 0). Give the template its own `search=`.
    """
    import glob
    import importlib

    from alasio.assets.template import Asset

    from module.base.button import get_button

    set_game_lang('jp')
    try:
        bad = []
        for file in sorted(glob.glob('assets/**/asset.py', recursive=True)):
            module = importlib.import_module(file[:-3].replace('/', '.'))
            for name, asset in vars(module).items():
                if not isinstance(asset, Asset):
                    continue
                for template in get_button(asset).templates:
                    sx1, sy1, sx2, sy2 = template.search
                    x1, y1, x2, y2 = template.area
                    if not (sx1 <= x1 and sy1 <= y1 and x2 <= sx2 and y2 <= sy2):
                        bad.append((name, template.lang, tuple(template.area), tuple(template.search)))
        assert not bad, bad
    finally:
        set_game_lang('cn')
