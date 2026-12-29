import pytest

from tasks.particle import farm, gate


@pytest.fixture
def tried(monkeypatch):
    """The steps of 2026-12-28 that are switched off (farm.KEEP_WALKS), with the numbers of the two slots"""
    for name, value in (('KEEP_WALKS', 3), ('REACH_SECONDS', 55), ('STEP_SIZE', 1.35), ('UNSURE_STAY_SECONDS', 0.)):
        monkeypatch.setattr(farm, name, value)


@pytest.fixture(autouse=True)
def _the_word_shows_its_colours(monkeypatch):
    """The pictures here are black: a plate with the reading 'word' is to have something above it"""
    monkeypatch.setattr(gate, 'word_colours', lambda image, plate, plates=(): (1., 1.))
