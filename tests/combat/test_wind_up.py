"""
The wind-up of an enemy's attack by its shape (tasks/combat/wind_up.py), on frames of lessons, 日渡尘影, 危机讨伐 and
the field; outside of WIND_UP_AREA they are black.
"""
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from tasks.combat import controller, technique
from tasks.combat.field import FIGHT_COUNTER, FIGHT_EVADE
from tasks.combat.technique import PARRY_AFTER_MS, CombatTechnique
from tasks.combat.wind_up import RING_SMALL, WindUp, wind_up


def frame(name):
    return cv2.cvtColor(cv2.imread(f'collection/combat/{name}.webp'), cv2.COLOR_BGR2RGB)


class TestWindUp:
    @pytest.mark.parametrize('name, stage', [
        # 闪避反制's wolf (12-17): its ring, its cross, the cross fading 0.24 s after the ring
        ('windup_ring', 'ring'), ('windup_cross', 'cross'), ('windup_cross_faded', 'cross'),
        # 日渡尘影 (12-18), a purer red: a kibo of a wave, 炎鬃霸主 with a large ring, then its cross
        ('windup_ring_abyss', 'ring'), ('windup_ring_abyss_boss', 'far'), ('windup_cross_abyss', 'cross'),
        # 危机讨伐 10402 (12-24), the hit came; a boss of the field above red tiles (12-21)
        ('windup_cross_10402', 'cross'), ('windup_ring_field', 'ring'),
    ])
    def test_red(self, name, stage):
        found = wind_up(frame(name))
        assert found.stage == stage
        assert (found.radius > RING_SMALL) == (stage == 'far') and (found.radius == 0) == (stage == 'cross')
        assert not wind_up(frame(name), color='gold').stage

    @pytest.mark.parametrize('name, stage', [
        # The parry step of 闪避反制 (12-18): a large ring, a small one and the cross in their glow
        ('windup_gold_far', 'far'), ('windup_gold_ring', 'ring'), ('windup_gold_cross', 'cross'),
    ])
    def test_gold(self, name, stage):
        assert wind_up(frame(name), color='gold').stage == stage
        assert not wind_up(frame(name)).stage

    @pytest.mark.parametrize('name', [
        # 炎鬃霸主's orange fur, fire skills, a golden circle of 星结合击 in fire, the mark 闹脾气 over a boss
        'windup_fire_fur', 'windup_fire_fur2', 'windup_fire_burst', 'windup_none_fire', 'windup_none_mark',
        'lunge_before', 'lunge', 'boss_bars', 'enemy_mobs', 'field_elite', 'field_aura', 'manual_wave',
    ])
    def test_none(self, name):
        assert wind_up(frame(name)) == WindUp()

    def test_half_of_a_ring_is_enough(self):
        # The lower half of a ring is behind the ground; a line alone, a bar or a red disc is none
        def draw(paint):
            image = np.full((720, 1280, 3), (70, 120, 60), np.uint8)
            paint(image)
            return wind_up(image)

        red = (255, 80, 60)
        assert draw(lambda x: cv2.ellipse(x, (600, 350), (130, 130), 0, 160, 380, red, 4)).stage == 'ring'
        assert draw(lambda x: cv2.ellipse(x, (600, 380), (260, 260), 0, 160, 380, red, 4)).stage == 'far'
        assert not draw(lambda x: cv2.circle(x, (600, 350), 130, red, -1)).stage
        assert not draw(lambda x: cv2.line(x, (200, 300), (900, 300), red, 4)).stage
        assert not draw(lambda x: cv2.rectangle(x, (400, 140), (800, 150), red, -1)).stage
        lines = ((200, 300), (900, 310)), ((500, 100), (500, 600))
        cross = draw(lambda x: [cv2.line(x, *line, red, 4) for line in lines])
        assert cross == ('cross', 0) and cross.lead_ms == 0

    def test_lead(self):
        assert WindUp('ring', RING_SMALL).lead_ms == WindUp('cross').lead_ms == WindUp().lead_ms == 0
        assert WindUp('far', RING_SMALL + 80).lead_ms == 100


class Touches:
    """Taps a builder sent: (milliseconds before the finger goes down, point)"""
    def __init__(self, monkeypatch, *modules):
        self.sent = sent = []

        class Builder:
            def __init__(self, device, contact=0):
                self.ms = 0

            def wait(self, ms):
                self.ms += ms
                return self

            def down(self, x, y):
                sent.append((self.ms, (x, y)))
                return self

            def commit(self):
                return self

            up = send = commit

        for module in modules:
            monkeypatch.setattr(module, 'TouchBuilder', Builder)


def middle(button):
    x1, y1, x2, y2 = button.button
    return (x1 + x2) // 2, (y1 + y2) // 2


class TestDodge:
    @pytest.mark.parametrize('name, mode, wait, button', [
        ('windup_ring', 'dodge', 0, FIGHT_EVADE),
        ('windup_cross', 'dodge', 0, FIGHT_EVADE),
        ('windup_ring_abyss_boss', 'dodge', 90, FIGHT_EVADE),
        ('windup_gold_cross', 'parry', 0, FIGHT_COUNTER),
        ('windup_gold_ring', 'parry', PARRY_AFTER_MS, FIGHT_COUNTER),
        ('windup_gold_far', 'parry', PARRY_AFTER_MS + 110, FIGHT_COUNTER),
    ])
    def test_technique(self, monkeypatch, name, mode, wait, button):
        touches = Touches(monkeypatch, technique)
        tech = CombatTechnique()
        tech.device, tech.control_release = SimpleNamespace(image=frame(name)), lambda: None
        assert tech.tech_ring_due(mode) == ('evade' if button is FIGHT_EVADE else 'counter')
        # one wind-up, one move
        assert tech.tech_ring_due(mode) == ''
        (ms, point), = touches.sent
        assert point == middle(button) and abs(ms - wait) <= 15
        # the other colour asks for the other move
        tech._tech_ring_at = None
        assert tech.tech_ring_due('parry' if mode == 'dodge' else 'dodge') == ''

    def test_fight_by_hand(self, monkeypatch):
        touches = Touches(monkeypatch, controller)
        fight = controller.CombatController.__new__(controller.CombatController)
        fight.device = SimpleNamespace(image=frame('windup_cross_10402'))
        assert fight._control_wind_up(100.) and not fight._control_wind_up(101.)
        fight.device.image = frame('windup_ring_abyss_boss')
        assert fight._control_wind_up(110.)
        fight.device.image = frame('windup_none_mark')
        assert not fight._control_wind_up(120.)
        assert [point for _, point in touches.sent] == [middle(FIGHT_EVADE)] * 2
        assert touches.sent[0][0] == 0 and 75 <= touches.sent[1][0] <= 105
