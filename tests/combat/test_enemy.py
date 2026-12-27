import cv2
import numpy as np
import pytest
from alasio.testing.screenshot import image

from tasks.combat.enemy import enemy_bars
from tasks.combat.state import CombatState


class TestEnemyBars:
    @image('combat/enemy_mobs.webp')
    def test_mobs(self, main: CombatState):
        # Wave 1 of 银光闪闪 II right after the walk to the arena: three wolves in reach
        bars = enemy_bars(main.device.image)
        assert len(bars) == 3
        assert all(2 <= bar.h <= 6 and bar.w >= 40 for bar in bars)

    @image('combat/enemy_golem.webp')
    def test_elite(self, main: CombatState):
        # The elite 火岩卫 at full HP, close to the camera
        bars = enemy_bars(main.device.image)
        assert len(bars) == 1
        assert bars[0].w > 150

    @image('combat/enemy_cutin.webp')
    def test_skill_cutin(self, main: CombatState):
        # A skill cut-in covers the screen, its red cloth is not a bar
        assert enemy_bars(main.device.image) == []

    @image('combat/stall_28404.webp')
    def test_no_enemy(self, main: CombatState):
        assert enemy_bars(main.device.image) == []

    @image('combat/team_s1_start.webp')
    def test_world_hud(self, main: CombatState):
        assert enemy_bars(main.device.image) == []

    @image('combat/field_elite.webp')
    def test_field_elite(self, main: CombatState):
        # 钻山蜥 (Lv.35) in the field: elites have their bar at the top of the screen
        bars = enemy_bars(main.device.image)
        assert len(bars) == 1
        assert bars[0].y < 60 and bars[0].w > 250
        assert main.is_combo()
        assert main.is_hp_bar() and main.hp_ratio() == 1.

    @image('explore/stronghold/jp_hud_two_objectives.webp')
    def test_half_under_the_minimap(self, main: CombatState):
        bars = enemy_bars(main.device.image, near=True)
        assert len(bars) == len(enemy_bars(main.device.image)) + 1
        assert abs(bars[0].x - 265) < 3 and bars[0].w > 100

    @pytest.mark.parametrize('x, y, w, h, near', [
        (500, 200, 230, 5, False),
        # The bat of 12-25 10:54, 2 m away: thick, and most of it under the objectives
        (500, 200, 230, 11, True), (188, 149, 230, 11, True), (204, 225, 187, 5, True)])
    def test_right_beside_her(self, x, y, w, h, near):
        img = np.full((720, 1280, 3), 40, dtype=np.uint8)
        img[y:y + h, x:x + w] = (225, 90, 90)
        cv2.putText(img, 'Lv.62', (x + 30, y - 2 * h), cv2.FONT_HERSHEY_SIMPLEX, h / 11 + .1, (255, 255, 255), 2)
        assert enemy_bars(img, near=True) == [(x, y, w, h)]
        assert enemy_bars(img) == ([] if near else [(x, y, w, h)])
        # Of one that shows by less than 20 px nothing can be told
        img = img.copy()
        img[:, 340:] = 40
        assert x >= 330 or enemy_bars(img, near=True) == []

    @image('combat/field_aura.webp')
    def test_field_aura(self, main: CombatState):
        # The red aura at a 未知气息 marker: a red streak with sparks above, but no dark frame
        assert enemy_bars(main.device.image) == []

    @image('combat/field_loot.webp')
    def test_field_loot(self, main: CombatState):
        # 钻山蜥 beaten, its drops in toasts at the bottom left: nothing to fight
        assert enemy_bars(main.device.image) == []
        assert not main.is_combo()
