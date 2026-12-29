import pytest


@pytest.fixture(autouse=True)
def kibo_box_of_a_catch(monkeypatch, kibo_box_file):
    """The catches of these tests have no config, see kibo_box_file"""
    from tasks.kibo.box_full import KiboBoxFull
    from tasks.kibo.catch import KiboCatchUI
    monkeypatch.setattr(KiboCatchUI, 'kibo_box_full_record', lambda self: KiboBoxFull(kibo_box_file))


@pytest.fixture(autouse=True)
def nothing_special_ahead(monkeypatch):
    """The look before each card, see test_special_seen_first.py. These tests have no pictures for it"""
    from tasks.kibo.farm import KiboFarmMixin
    monkeypatch.setattr(KiboFarmMixin, 'farm_special_ahead', lambda self: '')


@pytest.fixture(autouse=True)
def own_kibo_never_read():
    from tasks.kibo.kibo import FOLLOWER_READ
    FOLLOWER_READ.clear()
