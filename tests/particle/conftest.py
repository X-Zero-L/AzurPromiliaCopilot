import pytest

from tasks.particle import farm


@pytest.fixture
def tried(monkeypatch):
    """The steps of 2026-12-28 that are switched off (farm.KEEP_WALKS), with the numbers of the two slots"""
    for name, value in (('KEEP_WALKS', 3), ('REACH_SECONDS', 55), ('STEP_SIZE', 1.35)):
        monkeypatch.setattr(farm, name, value)


@pytest.fixture(autouse=True)
def no_round(monkeypatch):
    """Without the look behind her, tests/particle/test_look_round.py is about that"""
    monkeypatch.setattr(farm, 'LOOK_ROUNDS', 0)
