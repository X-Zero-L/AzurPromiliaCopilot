"""She looks from one place until the plates are read, and what was plain twice stays plain (a player's run, 12-29)"""
from types import SimpleNamespace

import numpy as np
import pytest

from tasks.explore.minigames import challenge_plates
from tasks.kibo.plate import KiboPlate
from tasks.particle import farm, gate, story
from tasks.particle.gate import CampGate
from tests.particle.test_gate import CAMP
from tests.particle.test_lock import BESIDE, COLOUR, OVER, OWN, SPECIAL, UNREAD, WORD, Camp

PLACE = 0, '火花雀', 'place'
PLAIN = [OWN] * 7


@pytest.fixture
def read(monkeypatch):
    """The looks of one plate through the gate, .3 s apart: (gate, picture, plate) of the last"""
    def looks(*readings):
        ui, plate, at = CampGate({500156}, 'camp'), KiboPlate(OVER, 1., 1.5, level=True), 100.
        monkeypatch.setattr(gate, 'plate_scale', lambda image, plate: 1.5)
        monkeypatch.setattr(challenge_plates, 'special_plates', lambda image: [])
        for reading in readings:
            image = np.zeros((720, 1280, 3), np.uint8)
            monkeypatch.setattr(challenge_plates, 'plate_reading', lambda image, plate, names, r=reading: r)
            at += .3
            ui.look(image, at, [plate])
        return ui, image, plate
    return looks


@pytest.mark.parametrize('before, now, flicker', [
    (PLAIN + [OWN] * 3, WORD, True),
    (PLAIN + [OWN] * 3, PLACE, True),
    (PLAIN + [OWN] * 3 + [WORD] * 3, WORD, True),
    # Plain, but not for as long as the word may take to come, or on one such look only
    ([OWN] * 4, WORD, False), ([OWN] * 6, WORD, False),
    # The word was there before
    ([WORD] + [OWN] * 4, WORD, False),
    # Never what tells a special kibo
    (PLAIN + [OWN] * 3, COLOUR, False), (PLAIN + [OWN] * 3, SPECIAL, False),
    (PLAIN + [OWN] * 3 + [SPECIAL], WORD, False), (PLAIN + [OWN] * 3 + [COLOUR], WORD, False)])
def test_what_may_be_a_word_on_a_plate_that_was_plain(read, before, now, flicker):
    ui, image, plate = read(*before, now)
    assert ui.is_flicker(image, plate) is flicker
    # It is not read on this look, whatever it was before
    assert not ui.species(image, plate)


def test_after_such_a_look_it_has_to_be_read_again(read):
    plain = PLAIN + [OWN] * 3
    # A leaf before a plate that was read stands for nothing, but not after a look that may have shown the word
    for before, species in ((plain, 500156), (plain + [WORD], 0), (plain + [WORD, OWN], 500156)):
        ui, image, plate = read(*before, UNREAD)
        assert ui.species(image, plate) == species and not ui.is_flicker(image, plate)


def test_no_plate_is_plain_after_a_walk(read):
    ui, image, plate = read(*PLAIN, OWN, OWN)
    ui.tracks.moved()
    ui.look(image, 200., [plate])
    assert not ui.tracks.tracks[0].clear


def _camp(monkeypatch):
    camp = Camp(monkeypatch, cameras=[90.] * 200)
    monkeypatch.setattr(farm, 'plate_scale', lambda image, plate: 1.5)
    return camp


def test_nothing_is_hit_on_the_look_that_may_show_a_word_and_the_next_may(monkeypatch):
    camp = _camp(monkeypatch)
    plain = {OVER: OWN, BESIDE: OWN}
    # The lock is on, the plates are plain, one look shows something, then they are plain again
    camp.ui.particle_closer = lambda: False
    monkeypatch.setattr(farm.ParticleFarm, 'field_attack', lambda ui, taps=3: camp.done.append('attack'))
    done = camp.looks(*[plain] * 6, {OVER: OWN, BESIDE: WORD}, plain)
    looks = ' '.join(done).split('|')
    assert 'attack' in looks[5] and 'attack' not in looks[6] and 'attack' in looks[7]


def test_a_word_from_the_first_look_on_is_waited_for(monkeypatch):
    camp = _camp(monkeypatch)
    done = camp.looks(*[{OVER: OWN, BESIDE: WORD}] * 12)
    assert 'attack' not in done and not camp.ui._particle_gate


@pytest.mark.parametrize('seconds, shown, covered, stays', [
    (1., True, False, True), (3.9, True, False, True), (4.1, True, False, False),
    # Not in the picture, or behind a button: no look from here reads it
    (1., False, False, False), (1., True, True, False)])
def test_how_long_she_looks_from_one_place(monkeypatch, seconds, shown, covered, stays):
    ui = farm.ParticleFarm.__new__(farm.ParticleFarm)
    now = [100.]
    monkeypatch.setattr(farm, 'time', SimpleNamespace(time=lambda: now[0]))
    monkeypatch.setattr(farm, 'plate_scale', lambda image, plate: 1.5)
    monkeypatch.setattr(farm, 'is_plate_covered', lambda icon, size, shape: covered)
    ui.device = SimpleNamespace(image=np.zeros((720, 1280, 3), np.uint8))
    ui._particle_unsure = farm.UnsurePlate(*OVER, 1, 100., size=1.5),
    ui._particle_shown = [KiboPlate(OVER, 1.)] if shown else []
    # Two looks in any case, as before
    assert ui.is_particle_stay() and ui.is_particle_stay()
    now[0] += seconds
    assert ui.is_particle_stay() is stays


def test_she_waits_where_every_plate_is_read(monkeypatch):
    camp = _camp(monkeypatch)
    ui, plain = camp.ui, {OVER: OWN}
    monkeypatch.setattr(farm.ParticleFarm, 'field_attack', lambda ui, taps=3: camp.done.append('attack'))
    # A plate that was not read is out of the picture, its place lost: it holds for KIBO_QUIET
    ui._field_kibo_at = camp.now + 5.
    done = camp.visit(*[plain] * 40)
    assert 'turn' not in done and 'walk' not in done
    assert done[0] == 'lock' and 'attack' in done
    first = [step for step in camp.done if step in ('|', 'attack')].index('attack')
    assert first * 1.3 >= farm.KIBO_QUIET + 5. - 2 * 1.3


def test_she_goes_on_where_one_is_not_read(monkeypatch):
    camp = _camp(monkeypatch)
    camp.ui._field_kibo_at = camp.now
    done = camp.visit(*[{OVER: OWN, BESIDE: UNREAD}] * 12)
    assert 'attack' not in done and ('walk' in done or 'turn' in done)


@pytest.mark.parametrize('result, why, more, end', [
    ('win', {}, {}, 'win'), ('none', {}, {'fell': True}, 'one'), ('special', {'a plate not read': 3}, {}, 'special'),
    ('left', {'a plate not read': 3}, {}, 'left'), ('retreat', {}, {}, 'lost'), ('timeout', {}, {}, 'lost'),
    ('none', {'its own': 2}, {'attacks': 1}, 'missed'), ('none', {'not its own': 2}, {'elsewhere': True}, 'other'),
    ('none', {'a plate not read': 2, 'no plate': 9}, {}, 'unread'),
    ('none', {'quiet after a plate not read': 2}, {'own': True}, 'late'), ('none', {'its own': 1}, {}, 'late'),
    ('none', {'no plate': 2, 'locked on, no plate': 4}, {}, 'hidden'), ('none', {'no plate': 6}, {}, 'empty'),
    ('none', None, {}, 'empty')])
def test_what_a_camp_came_to(result, why, more, end):
    assert story.camp_end(result, why, **more) == end
    line = story.camp_line('菇噜噜', end, 31.6)
    assert story.ENDS[end][0] in line and '32 秒' in line


def test_the_line_at_the_end_of_a_run():
    assert story.run_line({}) == ''
    line = story.run_line({'empty': 3, 'win': 7, 'unread': 2})
    assert line.startswith('去了 12 个营地：7 个打赢，2 个名牌没认准')
    assert '12 camps: 7 won, ' in line and '3 nobody' in line


def test_the_camp_and_the_run_are_told(monkeypatch):
    ui, lines = farm.ParticleFarm.__new__(farm.ParticleFarm), []
    monkeypatch.setattr(farm.logger, 'attr', lambda name, text: lines.append((name, text)))
    ui._particle_why, ui._particle_others = {'a plate not read': 4}, ()
    ui.particle_told(CAMP, 'none', 30.)
    ui.particle_told(CAMP, 'win', 20.)
    assert ui.particle_ends == {'unread': 1, 'win': 1}
    assert [name for name, _ in lines] == ['ParticleCampEnd'] * 2
