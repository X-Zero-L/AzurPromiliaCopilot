"""The settings for opening an emulator are only shown where APC can open one"""
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from alasio.config.entry.loader import MOD_LOADER
from alasio.config.table.key import AlasioKeyTable
from alasio.db.conn import SQLITE_POOL
from alasio.ext import env

from module.config.config import Config
from module.gui import api
from module.gui.settings_view import CARD, GROUPS, settings_view


@pytest.fixture
def config():
    name = f'ut_view_{uuid.uuid4().hex[:8]}'
    AlasioKeyTable(name).mod_set('apc')
    yield Config(name)
    SQLITE_POOL.release_all()
    for file in Path(env.PROJECT_ROOT, 'config').glob(f'{name}.*'):
        file.unlink()


@pytest.fixture
def hooked(monkeypatch):
    """As the backend does it, deploy/patches/0033"""
    monkeypatch.setitem(MOD_LOADER.dict_view_filter, 'apc', api.settings_view)


@pytest.mark.parametrize('windows, platform, shown', [
    (True, 'android', True), (True, 'cloud_web', False), (False, 'android', False), (False, 'cloud_web', False)])
@pytest.mark.parametrize('lang', ['zh-CN', 'en-US', 'ja-JP'])
def test_page(config, hooked, monkeypatch, windows, platform, shown, lang):
    monkeypatch.setattr(env, 'WINDOWS', windows)
    config.Game.Platform = platform
    view = MOD_LOADER.get_gui_config('apc', config.config_name, 'alas', lang)
    card = view[CARD]
    assert set(card) == {'_info', 'Emulator'} | (set(GROUPS) if shown else set())
    if shown:
        for group in GROUPS:
            for arg, row in card[group].items():
                assert row['name'] and row['help'] and not row['name'].startswith(group), (group, arg)
    assert len(view) > 5


def test_what_decides_it(hooked):
    assert MOD_LOADER.gui_view_depends('apc', 'Alas', 'Game', 'Platform')
    assert not MOD_LOADER.gui_view_depends('apc', 'Alas', 'Game', 'PackageName')
    assert not MOD_LOADER.gui_view_depends('other', 'Alas', 'Game', 'Platform')


def test_other_pages_are_not_touched():
    view = {CARD: {group: {} for group in GROUPS}}
    assert settings_view('apc', 'tool', view) is view
    assert settings_view('apc', 'alas', {}) == {}


def test_a_filter_that_fails_changes_nothing(config, monkeypatch):
    monkeypatch.setitem(MOD_LOADER.dict_view_filter, 'apc', lambda *args: 1 / 0)
    assert CARD in MOD_LOADER.get_gui_config('apc', config.config_name, 'alas', 'zh-CN')


def test_the_backend_takes_all_of_the_mod(monkeypatch):
    """0.4.42 to 0.4.45: a missing import ended it after the routes, nothing but a warning in the log told"""
    from alasio.backend.app import app as backend

    warnings, routes, hooks = [], [], []
    monkeypatch.setattr(backend.logger, 'warning', warnings.append)
    monkeypatch.setattr(backend, '_MOD_API_SHUTDOWN_HOOKS', hooks)
    monkeypatch.setattr(MOD_LOADER, 'dict_view_filter', {})
    mod = SimpleNamespace(name='apc', entry=SimpleNamespace(root=env.PROJECT_ROOT))
    backend._mount_mod_api(SimpleNamespace(add_router=lambda path, router: routes.append(path)), mod)
    assert not warnings
    assert routes and set(routes) == {'/api/mod/apc'}
    assert MOD_LOADER.dict_view_filter['apc'].depends == settings_view.depends
    assert [hook.__name__ for hook in hooks] == ['shutdown']
