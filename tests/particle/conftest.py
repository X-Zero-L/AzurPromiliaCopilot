import pytest

from tasks.particle import farm


@pytest.fixture
def tried(monkeypatch):
    """The steps of 2026-12-28 that are switched off (farm.KEEP_WALKS), with the numbers of the two slots"""
    for name, value in (('KEEP_WALKS', 3), ('REACH_SECONDS', 55), ('STEP_SIZE', 1.35), ('UNSURE_STAY_SECONDS', 0.)):
        monkeypatch.setattr(farm, name, value)
