"""T14 辉印祭坛: the rotary pillars solved by the game's data, a challenge that ends on a long way to its child, and the
board inside an altar. A small altar on a fake clock stands in for the game."""
import math
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from tasks.explore.minigames import altar, monument
from tasks.explore.minigames.altar_pillars import PILLARS, pillar_presses
from tasks.explore.minigames.data import minigame_spec, minigame_specs
from tasks.explore.minigames.runner import OCR_MG_INTERACT
from tasks.explore.minigames.solvers_extra import (
    T14_PILLAR_HAMILTONIAN,
    child_playable_spec,
    parse_t14_child_ids,
)
from tasks.map.world.world import DONE, FAILED
from tests.explore.test_minigame_altar import _row, _ui


def _turned(pillar, rings, button):
    return tuple((a + pillar.turn * (i in pillar.links[button])) % 360 for i, a in enumerate(rings))


def test_the_presses_of_every_pillar_bring_its_rings_to_their_place():
    for child, pillars in PILLARS.items():
        for idx, pillar in pillars.items():
            rings = pillar.start
            for button in pillar_presses(child, idx):
                assert any(a % 360 for a in rings), 'solved before the last press'
                rings = _turned(pillar, rings, button)
            assert not any(a % 360 for a in rings) and len(pillar_presses(child, idx)) <= 7
    assert pillar_presses(10218, 9) == pillar_presses(1, 1) == ()


def test_every_rotary_pillar_of_the_altars_is_in_the_table():
    placed = {(cid, o.idx) for spec in minigame_specs(types=[14]) for cid in parse_t14_child_ids(spec)
              for o in child_playable_spec(spec, cid).objects_by_spawner(*altar.PILLARS)}
    assert placed == {(cid, idx) for cid, pillars in PILLARS.items() for idx in pillars}


def test_the_table_agrees_with_what_was_seen_live():
    """The 27-state path locked a pillar of 10210 after 7 turns (14:40), both of 10218 stayed open (12-16 19:10)"""
    def after(child, idx):
        pillar = PILLARS[child][idx]
        rings = pillar.start
        for count, button in enumerate(T14_PILLAR_HAMILTONIAN, 1):
            rings = _turned(pillar, rings, button)
            if not any(rings):
                return count
        return None

    assert after(10210, 2) == 7
    assert after(10218, 1) is None and after(10218, 2) is None


class Altar:
    """10194 with its first two children repaired; it ends 60 s after 开启 unless a child was started, as seen live"""

    def __init__(self, clock, monkeypatch, flight=8., deaf=()):
        self.clock, self.spec = clock, minigame_spec(10194)
        self.child = child_playable_spec(self.spec, 10218)
        self.deaf = set(deaf)
        self.opened = self.started = None
        self.repaired = self.finished = False
        self.reset()
        self.ring_presses = 0
        ui = self.ui = _ui(self.spec)
        self.flight = flight
        ui.device = SimpleNamespace(click=self.click, image=np.zeros((720, 1280, 3), np.uint8), screenshot=lambda: None)
        ui.loop = self.loop
        ui.appear = lambda button, **_kw: button == altar.MG_SUBMAP_CHALLENGE_CHECK and self.running
        ui.match_white = lambda *_a, **_kw: False
        ui._mg_move_to = self.move
        ui._mg_settle = clock.tick
        ui._has_nav_context = lambda: False
        ui.clicks = []
        ui.minimap.update = lambda *_a, **_kw: SimpleNamespace(
            position=ui.minimap.position, similarity=.93, inlier=.78, plane=100000, local=True)
        monkeypatch.setattr(altar, '_quiet_entrance', lambda *_a, **_kw: True)
        monkeypatch.setattr(altar, 'time', SimpleNamespace(monotonic=clock.perf_counter))
        monkeypatch.setattr(OCR_MG_INTERACT, 'detect_and_ocr', lambda _: self.rows())
        monkeypatch.setattr(altar.OCR_ALTAR_GOALS, 'detect_and_ocr', lambda _: self.goals())
        monkeypatch.setattr('tasks.explore.minigames.rewards.collect_result', lambda *_a, **_kw: DONE)
        monkeypatch.setattr('tasks.explore.minigames.rewards.remember_gold', MagicMock())

    def reset(self):
        self.rings = {idx: pillar.start for idx, pillar in PILLARS[10218].items()}

    @property
    def running(self):
        if self.opened and not self.started and self.clock.now - self.opened > 60.:
            # A child that is stopped starts anew
            self.opened = None
            self.reset()
        return self.opened is not None and not self.finished

    def loop(self, skip_first=False, timeout=None):
        timeout = timeout if hasattr(timeout, 'reached') else altar.Timer(timeout)
        timeout.start()
        while True:
            self.clock.tick(.35)
            yield
            if timeout.reached():
                return

    def move(self, _plane, pos, **_kw):
        here = self.ui.minimap.position
        metres = math.dist(here, pos[:2])
        self.clock.tick(metres / 7. + (self.flight if metres > 22. else 0.))
        self.ui.moves.append(pos)
        # Beside it, not on it
        self.ui.minimap.position = (pos[0] + 1.2, pos[1])
        return True

    def near(self, pos):
        return math.dist(self.ui.minimap.position, pos[:2]) <= 2.8

    def pillar(self):
        return next((o.idx for o in self.child.objects_by_spawner(*altar.PILLARS)
                     if self.near(self.child.object_world_pos(o))), None)

    def rows(self):
        running, idx = self.running, self.pillar()
        if self.near(self.spec.object_world_pos(self.spec.objects_by_tag('main')[0])):
            return [_row('获取')] if running and self.repaired else [] if running else [_row('开启')]
        if not running or self.repaired:
            return []
        if idx is not None and any(a % 360 for a in self.rings[idx]):
            return [_row(ring) for ring in altar.RINGS] if self.started else [_row('调查')]
        sign = self.child.object_world_pos(self.child.objects_by_spawner(30100)[0])
        solved = not any(a % 360 for rings in self.rings.values() for a in rings)
        return [_row('调查')] if solved and self.near(sign) else []

    def goals(self):
        if not self.running:
            return []
        return [_row(text, (100, 260 + 27 * i)) for i, text in enumerate((
            '击败守卫怪物修复石柱1/1', '完成列序石柱修复石柱1/1', f'完成列序石柱修复石柱{int(self.repaired)}/1'))]

    def click(self, word):
        self.ui.clicks.append(word)
        if word == '开启':
            self.opened, self.started = self.clock.now, None
        elif word == '获取':
            self.finished = True
        elif word in altar.RINGS:
            self.ring_presses += 1
            if self.ring_presses not in self.deaf:
                idx = self.pillar()
                self.rings[idx] = _turned(PILLARS[10218][idx], self.rings[idx], altar.RINGS.index(word))
        elif self.started:
            self.repaired = True
        else:
            self.started = self.clock.now


def test_10218_takes_the_twelve_presses_of_the_data(clock, monkeypatch):
    game = Altar(clock, monkeypatch)
    assert altar.altar(game.ui, game.spec) == DONE
    assert game.repaired and game.ring_presses == 12
    assert game.ui.clicks[:2] == ['开启', '调查'] and game.ui.clicks[-2:] == ['调查', '获取']
    # All of it: the flight there and back, both pillars, the sign
    assert clock.now - 1000. < 240.


def test_10194_the_finish_is_taken_from_where_the_altar_was_opened(clock, monkeypatch):
    """
    12-28 13:09: opened from (274.72, -320.02). Back from 10218 the stones held her at (273.43, -318.67), 2.07 m west of
    the pillar. No 获取 there, nor on the three tries around it, and the altar with all its pillars repaired was lost
    """
    game = Altar(clock, monkeypatch)
    pillar = game.spec.object_world_pos(game.spec.objects_by_tag('main')[0])
    west, opened = (273.43, -318.67), (274.72, -320.02)
    game.ui.minimap.position = opened
    move, rows = game.move, game.rows

    def held(plane, pos, **kw):
        here = game.ui.minimap.position
        if math.dist(pos[:2], pillar[:2]) > 5.:
            return move(plane, pos, **kw)
        clock.tick(2.)
        south = here[1] < -320.
        if math.dist(pos[:2], pillar[:2]) >= 2. or south and pos[1] < -319.8:
            game.ui.minimap.position = pos[:2]
            return True
        if math.dist(here, pillar[:2]) > 5.:
            game.ui.minimap.position = west
        return math.dist(game.ui.minimap.position, pos[:2]) <= kw.get('threshold', 2.)

    def near(_image):
        found = rows()
        away = math.dist(game.ui.minimap.position, pillar[:2])
        return found if away > 2.8 or away < 1.6 else []

    game.ui._mg_move_to = held
    monkeypatch.setattr(OCR_MG_INTERACT, 'detect_and_ocr', near)
    assert altar.altar(game.ui, game.spec) == DONE
    assert game.finished and math.dist(game.ui.minimap.position, opened) < .1


def test_10218_the_rings_that_leave_a_second_after_the_last_press_are_no_open_pillar(clock, monkeypatch):
    # 12-27 10:08:59: a reading of 1.2 s ended 1.4 s after the seventh press, on a picture .2 s old, and the solved
    # pillar was called open; the rings of the first one had left 1 s after its last press
    game = Altar(clock, monkeypatch)
    pressed, last = [-9.], [[]]
    click, rows = game.click, game.rows

    def press(word):
        if word in altar.RINGS:
            pressed.append(clock.now)
        click(word)

    def read(_image):
        now = rows()
        if clock.now - pressed[-1] < 1.:
            now = last[0]
        last[0] = now
        clock.tick(1.2)
        return now

    game.ui.device.click = press
    monkeypatch.setattr(OCR_MG_INTERACT, 'detect_and_ocr', read)
    assert altar.altar(game.ui, game.spec) == DONE
    assert game.repaired and game.ring_presses == 12


def test_a_press_that_was_not_taken_is_made_up_by_the_other_combinations(clock, monkeypatch):
    game = Altar(clock, monkeypatch, deaf=(3,))
    assert altar.altar(game.ui, game.spec) == DONE
    assert game.repaired and 12 < game.ring_presses <= 12 + 64


def test_a_pillar_solved_by_a_combination_is_seen_at_the_press_after_it(clock, monkeypatch):
    # Its rings are still there 1.2 s after the press, the next press finds none
    game = Altar(clock, monkeypatch, deaf=(3,))
    pressed, last = [-9.], [[]]
    click, rows = game.click, game.rows

    def press(word):
        if word in altar.RINGS:
            pressed.append(clock.now)
        click(word)

    def read(_image):
        if clock.now - pressed[-1] >= 1.5:
            last[0] = rows()
        return last[0]

    game.ui.device.click = press
    monkeypatch.setattr(OCR_MG_INTERACT, 'detect_and_ocr', read)
    assert altar.altar(game.ui, game.spec) == DONE
    assert game.repaired and 12 < game.ring_presses <= 12 + 64


def test_a_challenge_that_ended_on_the_way_is_opened_once_more(clock, monkeypatch):
    # 12-25 16:53: 59 to 62 s from 开启 to the first pillar
    game = Altar(clock, monkeypatch, flight=35.)
    assert altar.altar(game.ui, game.spec) == FAILED
    # Twice for 10218, once for its twin, which is repaired and offers nothing
    assert game.ui.clicks == ['开启'] * 3
    # Quicker the second time
    game = Altar(clock, monkeypatch, flight=35.)
    move = game.move

    def second(plane, pos, **kw):
        game.flight = 35. if game.ui.clicks.count('开启') < 2 else 8.
        return move(plane, pos, **kw)

    game.ui._mg_move_to = second
    assert altar.altar(game.ui, game.spec) == DONE
    assert game.ring_presses == 12 and game.ui.clicks.count('开启') == 2


def _board(hud, rows, monkeypatch):
    """The board of 10215 with the goals of the altar on the HUD; the rows by look"""
    child = child_playable_spec(minigame_spec(10202), 10215)
    ui = _ui(child)
    ui.appear = lambda button, **_kw: button == altar.MG_SUBMAP_CHALLENGE_CHECK and hud
    ui.device.image = np.zeros((720, 1280, 3), np.uint8)
    rows = iter(rows)
    monkeypatch.setattr(OCR_MG_INTERACT, 'detect_and_ocr', lambda _: next(rows, []))
    return ui, child


def test_the_board_of_an_altar_starts_with_the_goals_up(monkeypatch):
    """12-25 17:00 and 12-22 07:51: 开启玩法 on screen beside the first tablet of 10215, never pressed"""
    seen = {}

    def run(self, plan):
        seen.update(start=self._row(monument.START, click=True), within=self.WITHIN, taken=[
            self._start_taken() for _ in range(2)])
        return DONE

    monkeypatch.setattr(monument.MonumentSquare, 'run', run)
    ui, child = _board(True, [[_row('开启玩法')]] * 3 + [[_row('推动')]], monkeypatch)
    assert altar._child(ui, child, 2) == DONE
    # Pressed on the second look; the row still there is no start, the row gone is one
    assert seen == dict(start=True, within=True, taken=[False, True]) and ui.clicks == ['开启玩法']


def test_a_board_of_its_own_is_not_started_while_a_challenge_runs(monkeypatch):
    ui, child = _board(True, [[_row('开启玩法')]] * 6, monkeypatch)
    assert not monument.MonumentSquare(ui, child)._row(monument.START, click=True) and not ui.clicks


@pytest.mark.parametrize('left, moved', [([], True), ([_row('推动')], False)])
def test_a_slide_within_an_altar_shows_by_its_row(left, moved, monkeypatch):
    """The first line of the HUD is the 1/1 of another goal there"""
    ui, child = _board(True, [left] * 6, monkeypatch)
    board = type('Within', (monument.MonumentSquare,), dict(WITHIN=True))(ui, child)
    monkeypatch.setattr(monument.OCR_MONUMENT_PROGRESS, 'ocr_single_line', MagicMock(side_effect=AssertionError))
    goal = next(o for o in child.objects_by_tag('des'))
    step = {'box_pos': (0., 0., 0.), 'to_pos': child.object_world_pos(goal)}
    assert board._check_slide(step) is moved
