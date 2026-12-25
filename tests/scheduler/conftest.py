from types import SimpleNamespace

import pytest
from alasio.backend.worker.bridge import BackendBridge


@pytest.fixture
def stopping():
    """The stop of the scheduler, set() is the player asking for it"""
    event = BackendBridge().scheduler_stopping
    event.clear()
    yield event
    event.clear()


@pytest.fixture
def logs(monkeypatch):
    """Lines of module/turns.py"""
    lines = []
    monkeypatch.setattr('module.turns.logger', SimpleNamespace(info=lines.append))
    return lines
