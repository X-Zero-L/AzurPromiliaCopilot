"""PL20401 21:50:23: the first short step reached a dry point but also entered contact."""
from unittest.mock import Mock

import pytest

from tasks.explore.minigames import cage_waterfall as bank
from tests.explore.test_cage_waterfall import shore as shore

START = (-124.18, 144.73)
AFTER = (-124.16, 145.44)


@pytest.mark.parametrize('bad', ['bar', 'health', 'combo', 'field', 'native', 'interrupt'])
def test_contact_aborts_even_on_a_valid_first_move(shore, monkeypatch, bad):
    ui, scene, target, walk = shore
    scene.pos = START
    assert bank._bank_leg(ui, target, walk, START, AFTER) == pytest.approx(242.47, abs=.05)
    logger = Mock()
    monkeypatch.setattr(bank, 'logger', logger)

    def after(i):
        if not scene.pulses:
            return
        scene.pos = AFTER
        if bad == 'bar':
            # A 23x2 red bar with eight white pixels above a dark border.
            frame = ui.device.image = ui.device.image.copy()
            frame[383:413, 698:758] = 45
            frame[404:406, 711:734] = (195, 91, 91)
            frame[391:393, 712:716] = 228
        if bad == 'health':
            scene.hp = .99
        if bad == 'combo':
            ui.is_combo = lambda: True
        if bad == 'field':
            ui.is_field_combat = lambda: True
        if bad == 'interrupt':
            ui.nav_interrupted = lambda: 'combat'
        if bad == 'native':
            ui.is_world_dead = lambda: False
            ui.is_world_combat = lambda: True
            ui.world_interrupts = lambda: [(ui.is_world_combat, ui.handle_world_combat)]

    scene.change = after
    assert bank.walk_bank_steps(ui, target, walk) == 'combat'
    assert scene.pulses == [(START, 640)]
    ui.nav_height_track.assert_called_once_with(START)
    signals = {
        'bar': 'bars=[(711, 404, 23, 2)]',
        'health': '1.000 to 0.990',
        'combo': 'combo=True',
        'field': 'field=True',
        'interrupt': 'navigation interrupted (combat)',
        'native': 'world combat',
    }
    assert any(signals[bad] in call.args[0] for call in logger.info.call_args_list)
    ui.attack.assert_not_called()
    ui.jump.assert_not_called()
    ui.handle_world_combat.assert_not_called()
