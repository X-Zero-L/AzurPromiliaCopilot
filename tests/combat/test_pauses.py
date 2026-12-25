"""What a fight by hand says about the time in which nothing is hit."""
import numpy as np
import pytest

from module.config.config import Config
from tasks.combat import field, pauses
from tasks.combat.enemy import EnemyBar
from tasks.combat.field import FieldCombat
from tasks.combat.pauses import FightPauses
from tasks.kibo.plate import KiboPlate
from tests.sim import SimDevice

PLATE = KiboPlate(icon=(700, 200), similarity=.75, scale=1.5, level=True)


@pytest.fixture
def lines(monkeypatch):
    found = []
    monkeypatch.setattr(pauses.logger, 'attr', lambda name, text: found.append((name, text)))
    return found


def test_seconds_by_reason_and_by_what_began_it(monkeypatch, lines):
    now = [100.]
    monkeypatch.setattr(pauses.time, 'time', lambda: now[0])
    record = FightPauses()
    for why, seconds in [('', 1.), ('plate', .5), ('quiet', 4.), ('quiet', 1.), ('', 2.), ('quiet', 3.), ('', 1.)]:
        record.look()
        record.why = why
        now[0] += seconds
    record.search = 2.25
    record.log()
    assert lines == [('FightPauses', "{'quiet': 8.0, 'plate': 0.5}, begun by {'plate': 5.5, 'quiet': 3.0}, "
                                     "looks for a special kibo 2.2, of 12.5 s")]


def test_a_fight_without_a_pause_says_nothing(lines):
    record = FightPauses()
    record.look()
    record.log()
    assert not lines


class Device(SimDevice):
    def screenshot_interval_set(self, interval=None):
        pass


class Fighter(FieldCombat):
    """A fight that only the COMBO counter shows, with a plate on some of the looks"""

    def __init__(self, clock, plates, bars):
        super().__init__(Config('template'), device=Device(clock))
        self.device.image = np.zeros((720, 1280, 3), np.uint8)
        self.clock, self.plates, self.bars, self.at, self.hits = clock, plates, bars, -1, []

    def loop(self, *args, **kwargs):
        for self.at in range(20):
            self.clock.sleep(.5)
            yield

    def field_kibo_plates(self):
        return [PLATE] if self.at in self.plates else []

    def control_step(self, bars, **kwargs):
        self.hits.append(self.at)
        return 'attack'

    def appear(self, *args, **kwargs):
        return False

    def is_combo(self):
        return self.at < 19

    def is_hp_bar(self):
        return True

    def hp_ratio(self):
        return 1.

    def nothing(self, *args, **kwargs):
        return None

    field_special_kibo = field_timers_reset = control_release = control_reset = control_end = nothing
    is_auto_fighting = is_field_locked_on = field_switch = nothing


@pytest.mark.parametrize('plates, bars, quiet', [((), False, False), ((4,), False, True), ((4,), True, False)])
def test_one_look_at_a_plate_costs_the_time_of_the_quiet(monkeypatch, clock, lines, plates, bars, quiet):
    monkeypatch.setattr(field.time, 'time', clock.perf_counter)
    main = Fighter(clock, plates, bars)
    monkeypatch.setattr(field, 'enemy_bars', lambda image: [EnemyBar(600, 320, 40, 4)] if bars else [])
    main.field_fight()
    text = dict(lines).get('FightPauses', '')
    assert (4 in main.hits) is not bool(plates) and 3 in main.hits and 17 in main.hits
    # Five seconds, as long as no bar says what is fought
    assert ("'quiet'" in text) is quiet and (8 in main.hits) is not quiet
    if quiet:
        assert "begun by {'plate': 5." in text
