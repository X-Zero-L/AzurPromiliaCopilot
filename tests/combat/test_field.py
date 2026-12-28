import os
import time
from types import SimpleNamespace

import numpy as np
import pytest

from alasio.base.image.imfile import image_load
from alasio.testing.screenshot import image

from module.config.config import Config

from assets.combat.state.asset import COMBAT_EXIT
from tasks.combat.boss_catch import BossBar
from tasks.combat.field import (
    FIELD_NAME_HURT, KIBO_AWAY_TRIES, KIBO_QUIET, KIBO_QUIET_FIGHT, KIBO_RING_CENTER, KIBO_RING_RADIUS, FieldCombat,
    ring_fill)
from tasks.combat.state import JOYSTICK_RADIUS
from tests.sim import SimDevice


class TestFieldHud:
    @image('combat/team_s1_start.webp')
    def test_kibo_ready(self, main: FieldCombat):
        # World HUD, both rings full: the kibo skill above the character skill, the ultimate left of the attack
        assert main.is_kibo_ready()
        assert main.is_ultimate_ready()

    @image('combat/team_t00.webp')
    def test_ultimate_charging(self, main: FieldCombat):
        # The ultimate (the protagonist's compass glyph) a quarter lit, still charging; the kibo (its leaf mask) full
        assert 0.1 < main.control_ultimate_fill() < 0.5
        assert not main.is_ultimate_ready()
        assert ring_fill(main.device.image, KIBO_RING_CENTER, KIBO_RING_RADIUS) > 0.9
        assert main.is_kibo_ready()

    @image('combat/joint_button.webp')
    def test_kibo_charging(self, main: FieldCombat):
        # 星结合击 lesson: the kibo ring three quarters lit, the ultimate full
        assert 0.5 < main.control_kibo_fill() < 0.9
        assert not main.is_kibo_ready()
        assert main.is_ultimate_ready()

    @image('combat/lunge.webp')
    def test_no_kibo(self, main: FieldCombat):
        # A 训练 lesson fights without kibo: nothing above the skill, the ultimate ring (left of the attack) full
        assert main.control_kibo_fill() < 0.1
        assert main.is_ultimate_ready()

    @image('abyss/jp_fight_hud.webp')
    def test_jp_layout(self, main: FieldCombat):
        # JP: the same cluster, 涂山小玉's fan ultimate left of the attack, the butterfly kibo above the skill
        assert main.is_ultimate_ready()
        assert main.is_kibo_ready()

    @image('combat/team_s1_start.webp')
    def test_world_idle(self, main: FieldCombat):
        # Native auto battle on, nothing in reach: not a fight for the walk
        assert main.is_auto_standby()
        assert not main.is_world_combat()


class TestCombo:
    @image('combat/field_combo.webp')
    def test_field_fight(self, main: FieldCombat):
        # 倚风林地, a Lv.14 creature provoked by the field fight: the COMBO counter is the sign,
        # its bar is too small at this distance
        assert main.is_combo()

    @image('combat/field_after.webp')
    def test_field_after(self, main: FieldCombat):
        # The creature is gone, loot toasts, the counter faded
        assert not main.is_combo()

    @image('combat/combo_dungeon.webp')
    def test_dungeon(self, main: FieldCombat):
        assert main.is_combo()

    @image('combat/team_s1_start.webp')
    def test_world_idle(self, main: FieldCombat):
        assert not main.is_combo()

    @image('combat/stall_28404.webp')
    def test_no_hits(self, main: FieldCombat):
        assert not main.is_combo()


class SwitchClock:
    """Seconds since the last switch, for field_switch()"""

    def __init__(self, since):
        self.since = since
        self.resets = 0

    def current_time(self):
        return self.since

    def reset(self):
        self.resets += 1


class TestSwitch:
    @image('combat/team_s1_start.webp')
    def test_switch(self, main: FieldCombat):
        from tasks.combat.field import SWITCH_INTERVAL
        # The offline device keeps no record of repeated clicks
        main.device.click_record_remove = lambda button: None
        # Just switched: wait, whatever the HP
        main._field_switch = SwitchClock(1)
        assert not main.field_switch(0.1)
        # HP fine, or not on screen: the next member at its time only
        main._field_switch = SwitchClock(10)
        assert not main.field_switch(0.9)
        assert not main.field_switch(None)
        main._field_switch = SwitchClock(SWITCH_INTERVAL + 1)
        assert main.field_switch(None)
        # Low: at once
        main._field_switch = SwitchClock(10)
        assert main.field_switch(0.3)
        assert str(main.device.clicks[-1]) == 'TEAM_SIDE_TOP'
        assert main._field_switch.resets == 1


class TestRotation:
    @image('combat/team_s1_start.webp')
    def test_rotation(self, main: FieldCombat):
        # Side portraits are the other two in team order: top and bottom by turns, so the third member comes in
        from tasks.combat.field import SWITCH_INTERVAL
        main.device.click_record_remove = lambda button: None
        taps = []
        for _ in range(3):
            main._field_switch = SwitchClock(SWITCH_INTERVAL + 1)
            assert main.field_switch(0.9)
            taps.append(str(main.device.clicks[-1]))
        assert taps == ['TEAM_SIDE_TOP', 'TEAM_SIDE_BOTTOM', 'TEAM_SIDE_TOP']

    @image('combat/team_t00.webp')
    def test_low_takes_healthiest(self, main: FieldCombat):
        # The top member was swapped out a moment ago (no reading), the bottom one is at full HP
        main.device.click_record_remove = lambda button: None
        main._field_switch = SwitchClock(10)
        assert main.field_switch(0.2)
        assert str(main.device.clicks[-1]) == 'TEAM_SIDE_BOTTOM'


class TestFarBar:
    @image('combat/field_elite.webp')
    def test_top_bar_is_no_distance(self, main: FieldCombat):
        # An elite nearly beaten: its bar at the top is short, the elite is not far
        from tasks.combat.enemy import EnemyBar
        held = []
        main.joystick_hold = lambda dx, dy, duration=2.0: held.append((dx, dy))
        main.control_release = lambda: None
        assert not main.field_far_walk([EnemyBar(566, 47, 40, 8)])
        assert held == []
        # A thin floating bar high on the screen: a mob far away, walk toward it
        assert main.field_far_walk([EnemyBar(900, 200, 30, 2)])
        assert len(held) == 1 and held[0][0] > 0
        # A far mob in the background while an elite or a close enemy is already on screen: stay and fight
        held.clear()
        assert not main.field_far_walk([EnemyBar(566, 47, 40, 8), EnemyBar(900, 200, 30, 2)])
        assert not main.field_far_walk([EnemyBar(600, 350, 80, 6), EnemyBar(900, 200, 30, 2)])
        assert held == []


class TestKiboGuard:
    """
    The owner's rule: a special kibo (异色 / 星彩 / 珍迹 / 特殊奇波) is never attacked. Field fights attack only what
    fights, run away from a kibo name plate next to a fight, and press nothing near a special kibo.
    """

    @image('kibo/plate_world_night.webp')
    def test_plate(self, main: FieldCombat):
        # A 嘟噜 Lv.9 at night on the world HUD: its plate is next to the character
        plates = main.field_kibo_plates()
        assert len(plates) == 1 and abs(plates[0].icon[0] - 517) <= 4

    @image('combat/abyss_hud_icon.webp')
    def test_hud_icon(self, main: FieldCombat):
        # A skill button of the HUD looks like the icon of a plate (0.71), it is no kibo
        assert main.field_kibo_plates() == []

    @image('combat/field_elite.webp')
    def test_elite(self, main: FieldCombat):
        # An elite in its fight: its bar at the top, no plate
        assert main.field_kibo_plates() == []

    @image('combat/abyss_kibo_enemies.webp')
    def test_kibo_enemies(self, main: FieldCombat):
        # 日渡尘影 IV before its fight: kibo enemies carry plates until they fight (dungeon fights have no guard). Two
        # of the seven with the icon of a species caught before
        assert len(main.field_kibo_plates()) == 7


class Screens(SimDevice):
    """Frames for field_fight(): one screenshot or a callable returning one per look"""
    screenshot_cost = 1.

    def __init__(self, clock, frame):
        self.frame = frame
        super().__init__(clock)

    def render(self):
        return self.frame() if callable(self.frame) else self.frame

    def screenshot_interval_set(self, interval=None):
        pass

    def stuck_record_clear(self):
        pass


@pytest.fixture
def clock(clock, monkeypatch):
    """
    field_fight() and the controller also read time.time(). The real one made these tests depend on the machine: here
    every look takes 0.2 s of it, as on a fast one, while the Timers see the second of Screens.screenshot_cost.
    """
    monkeypatch.setattr(time, 'time', lambda: 1_800_000_000. + clock.now * 0.2)
    return clock


def field(clock, frame, special=None):
    main = FieldCombat(config=Config('template', task='WorldFight'), device=Screens(clock, frame))
    main.device.click_record_remove = lambda button: None
    main.inputs = []
    main.joystick_hold = lambda dx, dy, duration=2.0: main.inputs.append(('hold', round(dx), round(dy)))
    main.field_attack = lambda taps=3: main.inputs.append(('attack', taps))
    main.field_tap = lambda button: main.inputs.append(('tap', str(button)))
    main.field_special_kibo = special if callable(special) else (lambda: special)
    # The controller of the fight by hand: its taps and holds recorded, no frame thread, no record file
    main.control_tap = lambda button, wait_ms=0: main.inputs.append(
        ('attack', 1) if isinstance(button, tuple) else ('tap', str(button)))

    def _hold():
        if not main._control_held:
            main._control_held = True
            main.inputs.append(('hold-attack',))

    def _release():
        if main._control_held:
            main._control_held = False
            main.inputs.append(('release-attack',))

    main.control_hold = _hold
    main.control_release = _release
    main._control_grab = lambda: None
    main._control_ungrab = lambda: None
    main._control_open_log = lambda: None
    return main


def frame(name):
    return image_load(os.path.join(os.path.dirname(__file__), '..', '..', 'collection', f'{name}.webp'))


class TestKiboFight:
    def test_kibo_only(self, clock):
        # A kibo grazing next to the character and nothing fighting: nothing is attacked, the look around walks
        main = field(clock, frame('kibo/plate_world_night'))
        assert main.field_fight(timeout=120) == 'none'
        assert main.inputs and all(kind == 'hold' for kind, *_ in main.inputs)

    def test_fight_next_to_kibo(self, clock):
        # The elite fights with a kibo plate next to the character (the plate of the night frame laid over the
        # elite frame): away from it, never a lock or an attack, then the fight is left
        screen = frame('combat/field_elite').copy()
        screen[300:400, 440:600] = frame('kibo/plate_world_night')[300:400, 440:600]
        main = field(clock, screen)
        assert main.field_kibo_plates()
        assert main.field_fight(timeout=120) == 'avoid'
        assert [kind for kind, *_ in main.inputs] == ['hold'] * KIBO_AWAY_TRIES
        # Away from a plate left of the middle: to the right and back
        assert all(dx > 0 and dy > 0 for _, dx, dy in main.inputs)

    @pytest.mark.parametrize('first', [True, False])
    def test_the_card_of_a_boss(self, clock, first):
        # Before the first look at it and in the middle: closed, the attack lifted, nothing else pressed under it, then
        # the fight goes on
        card, elite, looks = frame('base/guide_card_last'), frame('combat/field_elite'), []
        main = field(clock, None)

        def screen():
            looks.append(len(main.inputs))
            closed = any(str(button) == 'GUIDE_CARD_CLOSE' for button in main.device.clicks)
            return card if not closed and len(looks) > (0 if first else 12) else elite

        main.device.frame = screen
        shown = []
        guide = main.handle_fight_guide
        main.handle_fight_guide = lambda: guide() and (shown.append((len(main.inputs), main._control_held)) or True)
        assert main.field_fight(timeout=8) == 'timeout'
        assert [str(button) for button in main.device.clicks] == ['GUIDE_CARD_CLOSE']
        assert shown and not any(held for _, held in shown)
        assert any(kind in ('attack', 'hold-attack') for kind, *_ in main.inputs[shown[-1][0]:])

    def test_special_kibo(self, clock):
        # A special kibo known near: no input of the fight at all, straight back, then left
        main = field(clock, frame('combat/field_elite'), special=(310., -140.))
        assert main.field_fight(timeout=120) == 'avoid'
        assert [kind for kind, *_ in main.inputs] == ['hold'] * KIBO_AWAY_TRIES
        assert all(dx == 0 and dy > 0 for _, dx, dy in main.inputs)

    @pytest.mark.parametrize('names', [
        # As read at the first look, an effect over the name, one letter of the word lost, the JP client
        ['星彩蓝羽西格尼'], ['异色蓝羽西格尼'], ['', '', '星彩蓝羽西格尼'], ['彩蓝羽西格尼'], ['異彩のブルーシィグナ'],
        # A level for the name, one look that says special and then a plain one, and then nothing more
        ['Lv.58ELITE', '星彩蓝羽西格尼'], ['彩蓝羽西格尼', '蓝羽西格尼', '彩蓝羽西格尼'], ['彩蓝羽西格尼', ''],
        # The word misread, or a letter too many that stays: whoever is expected
        ['是彩蓝羽西格尼'], ['异也蓝羽西格尼', ''], ['興彩のブルーシィグナ'], ['也蓝羽西格尼'], ['是彩落星猫']])
    @pytest.mark.parametrize('known', [True, False])
    @pytest.mark.parametrize('provoke', [True, False])
    def test_elite_in_its_special_form(self, clock, tmp_path, monkeypatch, names, known, provoke):
        # 12-26: 星彩蓝羽西格尼 at the place of the elite. Its bar tells it, before the first hit, the lock and the own
        # kibo, whoever fights there: the farm of elites knows the boss, a fight on the way does not
        from tasks.combat import boss_catch, field as combat_field
        from tasks.world.keywords import WorldBoss
        left = list(names)
        monkeypatch.setattr(boss_catch, 'env', SimpleNamespace(PROJECT_ROOT=tmp_path))
        monkeypatch.setattr(combat_field, 'boss_name_ocr', lambda image: left.pop(0) if len(left) > 1 else left[0])
        main = field(clock, frame('combat/field_elite'))
        boss = WorldBoss.find('WorldBoss_1011005') if known else None
        assert main.field_fight(timeout=60, provoke=provoke, boss=boss) == 'shiny'
        # Away from it
        assert [kind for kind, *_ in main.inputs] == ['hold'] and main.inputs[0][2] > 0

    @pytest.mark.parametrize('names, catch_hp, told', [
        # Its ordinary name, and one that is never read: fought from then on in a quest only
        (['蓝羽西格尼'], 0., True), (['', 'quest'], 0., True), ([''], 0., False),
        # One that may be special, and one that is weakened for star-link: the own kibo stays away
        (['星彩蓝羽西格尼'], 0., False), (['彩蓝羽西格尼', ''], 0., False), (['蓝羽西格尼'], 0.3, False)])
    def test_when_the_own_kibo_may_come(self, clock, tmp_path, monkeypatch, names, catch_hp, told):
        from tasks.combat import boss_catch, field as combat_field
        from tasks.combat.boss_name import BOSS_NAME_SECONDS
        from tasks.world.keywords import WorldBoss
        reads, before = [name for name in names if name != 'quest'], []
        monkeypatch.setattr(boss_catch, 'env', SimpleNamespace(PROJECT_ROOT=tmp_path))
        monkeypatch.setattr(combat_field, 'boss_name_ocr', lambda image: reads.pop(0) if len(reads) > 1 else reads[0])
        main = field(clock, frame('combat/field_elite'))
        main.field_boss_named = lambda: before.append((time.time(), len(main.inputs)))
        main.field_name_needed = lambda: 'quest' not in names
        start = time.time()
        main.field_fight(timeout=10, provoke=True, boss=WorldBoss.find('WorldBoss_1011005'), catch_hp=catch_hp)
        assert bool(before) == told
        if told:
            # Before the first strike, at once with a name, after BOSS_NAME_SECONDS without
            seconds, strikes = before[0]
            assert strikes == 0
            assert seconds - start < 1. if names[0] else seconds - start >= BOSS_NAME_SECONDS

    @staticmethod
    def elites(clock, monkeypatch, tmp_path, names, shown=lambda look: True, seconds=.2, quest=False):
        """
        An elite whose name reads as `names`, one after the other, the last one from then on. The 「Lv.」 left of its
        bar, that looks like the plate of a kibo, is painted over: nothing else holds a hit back here.

        Returns:
            tuple[FieldCombat, list]: And (time, inputs so far) at each reading
        """
        from tasks.combat import boss_catch, field as combat_field
        elite, calm = frame('combat/field_elite').copy(), frame('combat/field_fight_off_screen')
        elite[36:62, 360:424] = 90
        looks, reads, left = [], [], list(names)

        def next_frame():
            looks.append(1)
            if seconds > .2:
                # time.time() takes a fifth of it, see clock()
                clock.tick((seconds - .2) * 5)
            return elite if shown(len(looks) - 1) else calm

        def read(image):
            reads.append((time.time(), list(main.inputs)))
            return left.pop(0) if len(left) > 1 else left[0]

        monkeypatch.setattr(boss_catch, 'env', SimpleNamespace(PROJECT_ROOT=tmp_path))
        monkeypatch.setattr(combat_field, 'boss_name_ocr', read)
        main = field(clock, next_frame)
        main.field_name_needed = lambda: not quest
        main.device.image = elite
        assert main.field_plates_shown() == []
        return main, reads

    @pytest.mark.parametrize('shown, seconds, provoke', [
        (lambda look: True, .2, True), (lambda look: True, 1.5, False), (lambda look: look % 2 == 0, .2, False),
        (lambda look: look % 2 == 0, 1.5, True), (lambda look: look % 20 == 0, .2, True)],
        ids=['shown', 'slow host', 'every second look', 'the same on a slow host', 'gone for 4 s each time'])
    def test_a_name_that_is_not_read(self, clock, tmp_path, monkeypatch, provoke, shown, seconds):
        # No hit, no skill, no own kibo, no lock: away from it, on a slow host too
        main, reads = self.elites(clock, monkeypatch, tmp_path, ['', 'Lv.63ELITE'], shown, seconds)
        assert main.field_fight(timeout=200, provoke=provoke) == 'unproven'
        assert [kind for kind, *_ in main.inputs] == ['hold'] and main.inputs[0][2] > 0
        assert len(reads) <= 5

    @pytest.mark.parametrize('names, end', [([''], 'none'), (['钻山蜥'], 'unproven')])
    def test_a_bar_on_one_look_only(self, clock, tmp_path, monkeypatch, names, end):
        # Without a name it was no bar (12-24 02:45), and it is forgotten after some seconds in which nothing is
        # pressed. With one it was
        main, reads = self.elites(clock, monkeypatch, tmp_path, names, lambda look: look == 0)
        assert main.field_fight(timeout=200) == end
        assert len(reads) == 1 and all(kind == 'hold' for kind, *_ in main.inputs)

    def test_a_bar_on_one_look_again_and_again(self, clock, tmp_path, monkeypatch):
        # Every 6 s: forgotten once, then she is not left standing next to it
        main, reads = self.elites(clock, monkeypatch, tmp_path, [''], lambda look: look % 30 == 0)
        start = time.time()
        assert main.field_fight(timeout=200) == 'unproven'
        assert time.time() - start < 15 and len(reads) == 2
        assert all(kind == 'hold' for kind, *_ in main.inputs)

    @pytest.mark.parametrize('hp, names, away', [
        # Its bar is there, its name is not, and she loses HP: away before it is too late
        ([.9, .5, .15], [''], True),
        # Low for one look, no HP bar to be read
        ([.9] * 10 + [.15, .9], ['', '', '', '蓝羽西格尼'], False), ([None], ['', '', '', '蓝羽西格尼'], False),
        # Low as she comes there: the name has its two readings, then a healthy one is changed in as ever
        ([.15], ['蓝羽西格尼'], False)])
    def test_hit_before_the_name_is_read(self, clock, tmp_path, monkeypatch, hp, names, away):
        main, reads = self.elites(clock, monkeypatch, tmp_path, names)
        left, start = list(hp), time.time()
        main.is_hp_bar = lambda: left[0] is not None
        main.hp_ratio = lambda: left.pop(0) if len(left) > 1 else left[0]
        main.field_switch = lambda hp, **_kw: hp is not None and hp < .2 and not main.inputs.append(('switch',))
        result = main.field_fight(timeout=8, provoke=True)
        if away:
            assert result == 'unproven' and len(reads) < 5
            assert FIELD_NAME_HURT <= time.time() - start < FIELD_NAME_HURT + 1
            assert [kind for kind, *_ in main.inputs] == ['hold'] and main.inputs[0][2] > 0
        else:
            assert result != 'unproven' and len(reads) >= len(names)
            assert (('switch',) if hp == [.15] else ('attack', 1)) in main.inputs

    @pytest.mark.parametrize('shown', [lambda look: True, lambda look: look % 2 == 0], ids=['shown', 'every second'])
    @pytest.mark.parametrize('names', [['蓝羽西格尼'], ['', '', '蓝羽西格尼'], ['蓝羽西格尼', '', '蓝羽西格尼']])
    def test_nothing_before_the_second_plain_reading(self, clock, tmp_path, monkeypatch, shown, names):
        main, reads = self.elites(clock, monkeypatch, tmp_path, names, shown)
        main.field_fight(timeout=12, provoke=True)
        needed = len(names) + (names[-1:] == names) if len(names) == 1 else len(names) + (names[0] == '')
        assert len(reads) >= needed and reads[needed - 1][1] == []
        assert any(kind == 'attack' for kind, *_ in main.inputs)

    @pytest.mark.parametrize('combo, lost', [(False, .2), (True, .8)])
    def test_an_elite_read_at_once(self, clock, tmp_path, monkeypatch, combo, lost):
        # The two readings fit into the time its bar has to be there anyway, one look more at most. Only where others
        # are fought already, and it joins, they are waited for
        seconds = {}
        # The Timers and time.time() see the same seconds here, 0.2 of them a look
        monkeypatch.setattr(time, 'time', lambda: 1_800_000_000. + clock.now)
        for quest in (True, False):
            main, reads = self.elites(clock, monkeypatch, tmp_path, ['蓝羽西格尼'], quest=quest)
            main.is_combo = lambda: combo
            main.device.screenshot_cost = .2
            start, tap = time.time(), main.control_tap
            main.control_tap = lambda button, wait_ms=0: (
                seconds.setdefault(quest, time.time() - start), tap(button, wait_ms))
            main.field_fight(timeout=5)
        assert -.01 <= seconds[False] - seconds[True] <= lost + .01, seconds

    def test_the_bar_is_hidden_for_a_look(self, clock, monkeypatch):
        # Nor is it locked on to between two looks at the bar
        from tasks.combat import field as combat_field
        elite, calm, looks = frame('combat/field_elite'), frame('combat/field_fight_off_screen'), []
        reads = ['', '', '蓝羽西格尼']

        def next_frame():
            looks.append(1)
            return elite if len(looks) % 2 else calm

        def name(image):
            if reads[0]:
                assert main.inputs == []
            return reads.pop(0) if len(reads) > 1 else reads[0]

        monkeypatch.setattr(combat_field, 'boss_name_ocr', name)
        main = field(clock, next_frame)
        main.field_fight(timeout=10, provoke=True)
        assert len(reads) == 1 and ('tap', 'FIGHT_LOCKON') in main.inputs

    def test_a_doubt_that_stays(self, clock, tmp_path, monkeypatch):
        # It may be a plain one: no card for it, and the message says that it is not sure
        from tasks.combat import boss_catch, field as combat_field
        reads, told = ['彩蓝羽西格尼', ''], []
        monkeypatch.setattr(boss_catch, 'env', SimpleNamespace(PROJECT_ROOT=tmp_path))
        monkeypatch.setattr(combat_field, 'boss_name_ocr', lambda image: reads.pop(0) if len(reads) > 1 else reads[0])
        monkeypatch.setattr('module.notify.notify_shiny', lambda config, **kwargs: told.append(kwargs))
        main = field(clock, frame('combat/field_elite'))
        assert main.field_fight(timeout=60, shiny_action='starlink_only') == 'shiny'
        assert told[0]['label'].startswith('可能是') and '看不清' in told[0]['action'][0]

    @staticmethod
    def plate():
        """
        Returns:
            np.ndarray: The plate over the head of an elite, 「Lv.35 ELITE」, where the boss bar stands
        """
        return np.roll(frame('combat/enemy_golem'), 5, 0)

    @pytest.mark.parametrize('names, seconds', [(['Lv.35ELITE'], .2), (['Lv.35ELITE'], 1.5), ([''], .2)])
    def test_the_plate_of_an_elite_is_no_bar(self, clock, tmp_path, monkeypatch, names, seconds):
        # Live 12-24 20:22, a camp: read as `Lv.63ELITE` for a name. It has none, and nobody proved it an ordinary one:
        # not a hit (test_elite_hold.py has those that may be hit)
        main, reads = self.elites(clock, monkeypatch, tmp_path, names, seconds=seconds)
        main.device.frame = main.device.image = self.plate()
        main.is_combo = lambda: True
        # The game's own auto battle is on in this picture, and would fight it without an input
        main.is_auto_fighting = lambda: False
        assert main.field_fight(timeout=8) == 'timeout'
        assert not any(kind == 'attack' for kind, *_ in main.inputs)
        assert reads and not main._field_boss_shown

    @pytest.mark.parametrize('icons', [True, False])
    def test_the_plate_below_the_icons(self, clock, tmp_path, monkeypatch, icons):
        # A camp: with the icons at the top right over it, the plate looked like a bar with both ends, and `ELITE` was
        # not read. With a real bar the game takes them away. A plate or a bar, not read it is not hit
        main, reads = self.elites(clock, monkeypatch, tmp_path, ['3FL'])
        plate = np.roll(frame('combat/enemy_golem'), (5, -130), (0, 1))
        plate[36:64, 780:850] = frame('combat/field_elite')[36:64, 780:850]
        if icons:
            plate[37:69, 1013:1044] = frame('../assets/base/page/MAIN_GOTO_ACTIVITY')
        main.device.frame = main.device.image = plate
        main.is_combo = lambda: True
        main.is_auto_fighting = lambda: False
        assert main.field_fight(timeout=30) == 'unproven' and reads
        assert not any(kind == 'attack' for kind, *_ in main.inputs)
        assert main._field_boss_shown == (not icons)

    def test_only_the_level_on_a_real_bar(self, clock, tmp_path, monkeypatch):
        # Whatever that is, it may be a special one: no strike
        main, reads = self.elites(clock, monkeypatch, tmp_path, ['Lv.63ELITE'])
        main.is_combo = lambda: True
        assert main.field_fight(timeout=60) == 'unproven' and len(reads) == 5
        assert [kind for kind, *_ in main.inputs] == ['hold']

    @pytest.mark.parametrize('first, second', [
        ('钻山蜥', '星彩菜鸡'), ('Lv.35ELITE', '星彩菜鸡'), ('钻山蜥', '是彩菜鸡'), ('钻山蜥', '出菜鸡')])
    def test_a_special_one_joins(self, clock, tmp_path, monkeypatch, first, second):
        # The bar of a second boss, long after the name of the first one was read: not a hit from its first look on
        from tasks.combat import boss_catch, field as combat_field
        elite, other, began, hits = frame('combat/field_elite'), frame('combat/hp_blue'), time.time(), []
        if 'ELITE' in first:
            elite = self.plate()

        def name(image):
            if (image[14:44] == other[14:44]).all():
                hits.append(len(main.inputs))
                return second
            return first

        monkeypatch.setattr(boss_catch, 'env', SimpleNamespace(PROJECT_ROOT=tmp_path))
        monkeypatch.setattr(combat_field, 'boss_name_ocr', name)
        main = field(clock, lambda: elite if time.time() - began < 8 else other)
        main.is_auto_fighting = lambda: False
        assert main.field_fight(timeout=30) == 'shiny'
        # It was fought before, then only away from it
        assert set(hits) == {len(main.inputs) - 1} and hits[0] > 1
        assert main.inputs[-1][0] == 'hold' and main.inputs[-1][2] > 0

    def test_two_plain_names_after_a_doubt(self, clock, monkeypatch):
        from tasks.combat import field as combat_field
        reads, before = ['彩蓝羽西格尼', '蓝羽西格尼'], []

        def name(image):
            before.append(len(main.inputs))
            return reads.pop(0) if len(reads) > 1 else reads[0]

        monkeypatch.setattr(combat_field, 'boss_name_ocr', name)
        main = field(clock, frame('combat/field_elite'))
        assert main.field_fight(timeout=10) != 'shiny'
        assert before == [0, 0, 0] and len(main.inputs) > 1

    def test_a_name_that_is_never_read(self, clock, monkeypatch):
        # In a quest it is fought after a moment, not left standing
        from tasks.combat.boss_name import BOSS_NAME_SECONDS
        from tasks.combat import field as combat_field
        # Every look of these takes 0.2 s
        first = []
        monkeypatch.setattr(combat_field, 'boss_name_ocr', lambda image: '')
        main = field(clock, frame('combat/field_elite'))
        main.field_name_needed = lambda: False
        tap = main.control_tap
        main.control_tap = lambda button, wait_ms=0: first.append(time.time()) or tap(button, wait_ms)
        began = time.time()
        main.field_fight(timeout=10)
        assert BOSS_NAME_SECONDS <= first[0] - began <= BOSS_NAME_SECONDS + 2

    def test_elite(self, clock):
        # The elite alone: locked and attacked as before
        main = field(clock, frame('combat/field_elite'))
        main.field_fight(timeout=4)
        kinds = [kind for kind, *_ in main.inputs]
        assert ('tap', 'FIGHT_LOCKON') in main.inputs and 'attack' in kinds

    @staticmethod
    def round_look(clock, behind=None, back_after=None):
        """
        Six pictures of a fight, then nothing of it: its enemies are in the view after turn `behind` only, or come
        back by themselves after `back_after` seconds
        """
        elite, calm = frame('combat/field_elite'), frame('combat/field_fight_off_screen')
        left, turns, calm_since = [6], [], []

        def next_frame():
            left[0] -= 1
            if left[0] >= 0:
                return elite
            calm_since[:] = calm_since or [clock.now]
            if back_after is not None and len(calm_since) == 1 and clock.now - calm_since[0] >= back_after:
                calm_since.append(clock.now)
                left[0] = 6
                return elite
            return calm

        def turn():
            turns.append(len(main.inputs))
            if len(turns) == behind:
                left[0] = 1000

        main = field(clock, next_frame)
        main.FIELD_LOOK_ROUND, main.field_look_behind = True, turn
        return main, turns

    @pytest.mark.parametrize('behind', [None, 1, 2])
    def test_the_view_is_turned_before_a_fight_is_won(self, clock, behind):
        # 12-24 12:58 and 18:24: a camp was won and the game still in the fight, its enemies out of the picture. One
        # that only the turn shows has no more than its HP bar and is not hit
        main, turns = self.round_look(clock, behind)
        assert main.config.cross_get('SpecialKibo', 'SpecialKibo', 'Unproven') != 'strict'
        assert main.field_fight(timeout=120) == ('left' if behind else 'win')
        assert len(turns) == (behind or 2)
        # Nothing is pressed from the first turn on
        assert turns[0] == len(main.inputs) and not main._control_held

    @pytest.mark.parametrize('taken, looks', [([False, True, True], 3), ([False] * 9, 4)])
    def test_a_turn_that_was_not_taken_is_no_look(self, clock, taken, looks):
        main, turns = self.round_look(clock, None)
        turn, taken = main.field_look_behind, iter(taken)
        main.field_look_behind = lambda: (turn(), next(taken))[1]
        assert main.field_fight(timeout=120) == 'win' and len(turns) == looks

    def test_auto_battle_is_taken_over(self, clock):
        # Native auto battle would go on hitting it: a short push of the joystick and nothing else
        main, turns = self.round_look(clock, 1)
        main.is_auto_fighting = lambda: bool(turns)
        assert main.field_fight(timeout=120) == 'left'
        assert [kind for kind, *_ in main.inputs[turns[0]:]] == ['hold']

    @pytest.mark.parametrize('behind', [None, 1])
    def test_the_menu_after_it(self, clock, behind):
        # A menu is refused right after a camp that was won or left, and an enemy is in the picture now
        main, turns = self.round_look(clock, behind)
        assert main.field_fight(timeout=120) == ('left' if behind else 'win')
        pressed, away = len(main.inputs), []
        main.device.frame = frame('combat/field_elite')
        main.FIELD_CAN_LEAVE, main.field_place_known = True, lambda: True
        main.field_go_away = lambda: away.append(1) or True
        main.field_fight = lambda **kwargs: pytest.fail('fought')
        assert main.field_leave_combat(check_challenge=True, fight=True) is True
        assert away == [1] and len(main.inputs) == pressed

    def test_what_comes_back_by_itself_is_fought(self, clock):
        main, turns = self.round_look(clock, back_after=3.)
        assert main.field_fight(timeout=120) == 'win'
        assert len(turns) == 2

    @pytest.mark.parametrize('own', [False, True])
    def test_a_turn_before_the_fight(self, clock, own):
        # Nothing in sight at the camp, a turn, and an enemy with an HP bar and no plate. It is fought only if the
        # plate of a kibo of the camp was read after the turn and attacked
        elite, calm = frame('combat/field_elite'), frame('combat/field_after')
        # Its name is read twice before the first strike
        looks, fight = [], [elite] * 10 + [calm] * 3
        main = field(clock, lambda: fight.pop() if looks and fight else calm)

        def look_on():
            looks.append(1)
            main._field_turned = True
            return True

        main.FIELD_LOOKS, main.field_look_on = 1000, look_on
        main.field_start = lambda plates, locked: setattr(main, '_field_turned', main._field_turned and not own)
        assert main.field_fight(timeout=60, provoke=True) == ('win' if own else 'left')
        assert looks
        assert any(kind in ('attack', 'hold-attack') for kind, *_ in main.inputs) is own

    def test_a_late_picture_does_not_hold_up_a_fight(self, clock):
        """She is hit meanwhile. The connection is made anew by the screenshot, between two taps"""
        runs = []
        for late in (False, True):
            frames = iter([frame('combat/field_elite')] * 12)
            main = field(clock, lambda frames=frames: next(frames, frame('combat/field_after')))
            main.is_picture_late = lambda late=late: late
            assert main.field_fight(timeout=120) == 'win'
            runs.append([kind for kind, *_ in main.inputs])
        # One more or less: the second one starts at another part of a second
        hits = [run.count('attack') for run in runs]
        assert hits[0] > 3 and abs(hits[0] - hits[1]) <= 1, runs

    def test_no_turn_where_the_task_does_not_ask_for_it(self, clock):
        frames = iter([frame('combat/field_elite')] * 6)
        main = field(clock, lambda: next(frames, frame('combat/field_after')))
        main.field_look_behind = lambda: pytest.fail('turned')
        assert main.field_fight(timeout=120) == 'win'

    def test_hold_released_on_kibo_plate(self, clock):
        # A held attack is lifted immediately on the first frame a kibo plate appears, before any run away
        elite = frame('combat/field_elite')
        elite_kibo = elite.copy()
        elite_kibo[300:400, 440:600] = frame('kibo/plate_world_night')[300:400, 440:600]
        # Its name is read twice before the first strike
        seq = [elite] * 10 + [elite_kibo] * 10
        idx = [0]

        def next_frame():
            im = seq[min(idx[0], len(seq) - 1)]
            idx[0] += 1
            return im

        main = field(clock, next_frame)
        main.control_attack = 'hold'
        assert main.field_fight(timeout=30) == 'avoid'
        assert ('hold-attack',) in main.inputs
        hold_idx = main.inputs.index(('hold-attack',))
        rel_idx = main.inputs.index(('release-attack',))
        away_idx = next(i for i, item in enumerate(main.inputs) if item[0] == 'hold')
        # Released before running away, and no attacks/skills after the release
        assert hold_idx < rel_idx < away_idx
        assert not main._control_held
        assert all(item[0] == 'hold' for item in main.inputs[rel_idx + 1:])

    def test_hold_released_on_special_kibo_and_end(self, clock):
        # Held attack is also lifted immediately when a special kibo nears or when the fight goes idle
        elite = frame('combat/field_elite')
        clean = frame('combat/team_s1_start')
        # Its name is read twice before the first strike
        frames = [elite] * 10 + [clean] * 10
        idx = [0]

        def next_frame():
            im = frames[min(idx[0], len(frames) - 1)]
            idx[0] += 1
            return im

        main = field(clock, next_frame)
        main.control_attack = 'hold'
        assert main.field_fight(timeout=30) == 'win'
        assert ('hold-attack',) in main.inputs and ('release-attack',) in main.inputs
        assert not main._control_held

        # Special kibo appears mid-hold: released before the first kibo_away run
        idx[0] = 0
        near = [None] * 10 + [('special_kibo', 310., -140., 1)] * 10
        s_idx = [0]

        def next_special():
            v = near[min(s_idx[0], len(near) - 1)]
            s_idx[0] += 1
            return v

        main2 = field(clock, lambda: elite, special=next_special)
        main2.control_attack = 'hold'
        assert main2.field_fight(timeout=30) == 'avoid'
        rel_idx = main2.inputs.index(('release-attack',))
        away_idx = next(i for i, item in enumerate(main2.inputs) if item[0] == 'hold')
        assert rel_idx < away_idx
        assert not main2._control_held

    def test_reengage_after_kibo_away_preserves_team_and_relocks(self, clock):
        # Running away from a kibo and re-engaging preserves the learned team, avoids attacking on the kibo frames,
        # and re-locks onto the enemy once safe
        elite = frame('combat/field_elite')
        elite_kibo = elite.copy()
        elite_kibo[300:400, 440:600] = frame('kibo/plate_world_night')[300:400, 440:600]
        seq = [elite] * 6 + [elite_kibo] * 3 + [elite] * 6
        idx = [0]

        def next_frame():
            im = seq[min(idx[0], len(seq) - 1)]
            idx[0] += 1
            return im

        main = field(clock, next_frame)
        main.field_fight(timeout=14)
        team_obj = main._control_team
        away_idx = next(i for i, item in enumerate(main.inputs) if item[0] == 'hold')
        lock_indices = [i for i, item in enumerate(main.inputs) if item == ('tap', 'FIGHT_LOCKON')]
        assert any(i < away_idx for i in lock_indices)
        assert any(i > away_idx for i in lock_indices)
        assert main._control_team is team_obj

    def test_field_fight_runs_zero_hud_ocr(self, clock, monkeypatch):
        # Open-world field fights have no stage clock or wave counter: zero OCR calls to CombatClock / CombatWave /
        # CombatDamage even if control_record_ocr was enabled on the instance
        import tasks.combat.controller as controller_module
        elite = frame('combat/field_elite')
        clean = frame('combat/team_s1_start')
        frames = [elite] * 8 + [clean] * 10
        idx = [0]

        def next_frame():
            im = frames[min(idx[0], len(frames) - 1)]
            idx[0] += 1
            return im

        ocr_calls = []

        class _NoOcr:
            def __init__(self, *args, name='', **kwargs):
                self.name = name

            def ocr_single_line(self, image):
                ocr_calls.append(self.name)
                return ''

        monkeypatch.setattr(controller_module, 'Ocr', _NoOcr)
        monkeypatch.setattr(controller_module, 'Digit', _NoOcr)

        main = field(clock, next_frame)
        main.control_record_ocr = True
        reader_calls = []
        main.control_clock = lambda: reader_calls.append('clock')
        main.control_wave = lambda: reader_calls.append('wave')
        main.control_damage = lambda: reader_calls.append('damage')

        assert main.field_fight(timeout=30) == 'win'
        assert ocr_calls == []
        assert reader_calls == []


class TestWorldGuard:
    def test_census(self, monkeypatch):
        # WorldFight asks the census of the big map for a special kibo within 40 m of its minimap fix, of the last day
        import time
        import tasks.combat.field as field_module
        from tasks.combat.field import FieldWorldGuard

        calls = []

        def near(config, plane, position, metres=40., since=0):
            calls.append((plane, position, metres, since))
            return ('special_kibo', 310., -140., 1_800_000_000) if position == (305., -141.) else None

        monkeypatch.setattr(field_module, 'special_kibo_near', near)
        guard = FieldWorldGuard()
        guard.special_look_now = guard.rare_near = lambda: None
        guard.config = 'template'
        guard.minimap = type('Minimap', (), {'plane': 100000, 'position': (305., -141.)})()
        assert guard.field_special_kibo()[0] == 'special_kibo'
        plane, position, metres, since = calls[-1]
        assert (plane, metres) == (100000, 40.)
        assert abs(since - (time.time() - 86400)) < 5
        # Far from it: nothing near
        guard.minimap.position = (100., 100.)
        assert guard.field_special_kibo() is None
        # No fix of the minimap: the census cannot tell
        guard.minimap.position = None
        assert guard.field_special_kibo() is None

    def test_minimap_refreshes_when_stale(self, monkeypatch):
        # During a field fight/walk, minimap.update keeps position current so walking into 40 m of a special kibo
        # cannot hide behind a stale pre-fight position
        import time
        import tasks.combat.field as field_module
        from tasks.combat.field import FieldWorldGuard
        from tasks.story.story import StoryQuest
        from tasks.stroll.stroll import Stroll

        assert issubclass(StoryQuest, FieldWorldGuard)
        assert issubclass(Stroll, FieldWorldGuard)

        updated = []

        class Mini:
            plane = 100000
            map = object()
            position = (100., 100.)
            position_time = time.time() - 2.0

            def update(self, image, rotation=True):
                updated.append(rotation)
                self.position = (305., -141.)
                self.position_time = time.time()

        def near(cfg, pl, pos, metres=40., since=0):
            return ('special_kibo', 310., -140., 1) if pos == (305., -141.) else None

        monkeypatch.setattr(field_module, 'special_kibo_near', near)
        guard = FieldWorldGuard()
        guard.special_look_now = guard.rare_near = lambda: None
        guard.config = 'template'
        guard.minimap = Mini()
        guard.device = type('Dev', (), {'image': frame('combat/field_elite')})()
        assert guard.field_special_kibo()[0] == 'special_kibo'
        assert updated == [False]
        # Fresh position skips redundant minimap.update() on back-to-back looks
        assert guard.field_special_kibo()[0] == 'special_kibo'
        assert updated == [False]


    @pytest.mark.parametrize('camera, looks, seconds', [
        # Over the meadow, down the cliff beside the camp (JP 12-26 18:25), found on the third picture, not found
        (223., 1, 2.5), (313., 1, None), (223., 3, 2.5), (223., 99, None)])
    def test_no_run_where_the_floor_ends_or_the_map_lost_her(self, monkeypatch, camera, looks, seconds):
        from types import SimpleNamespace

        from tasks.combat.field import FieldCombat, FieldWorldGuard

        class World(FieldWorldGuard, FieldCombat):
            def __init__(self):
                self.runs, self.seen = [], 0
                self.device = SimpleNamespace(image=None)
                self.joystick = SimpleNamespace(camera=0.)
                self.minimap = SimpleNamespace(plane=100000, update=self.update)
                self.inside = False

            def update(self, image, rotation=True):
                self.seen += 1
                lost = self.seen < looks
                return SimpleNamespace(local=not lost, position=(158.5, -484.6), camera=None if lost else camera)

            def loop(self, skip_first=True, timeout=None):
                yield from range(8)

            def nav_height_here(self, position):
                return 189.6

            def appear(self, button):
                assert button is COMBAT_EXIT
                return self.inside

            def is_in_main(self):
                return not self.inside

            def joystick_hold(self, dx, dy, duration=2.):
                self.runs.append((self.joystick.camera, dx, dy, duration))

        world = World()
        world.field_search_walk(0, -1, 2.5)
        assert world.runs == ([(camera, 0, -JOYSTICK_RADIUS, seconds)] if seconds else [])
        # In a story dungeon the plane is still that of the world outside, and no minimap shows (code-b, 12-26)
        world.inside, world.runs, looked = True, [], world.seen
        world.field_search_walk(0, -1, 2.5)
        assert [run[1:] for run in world.runs] == [(0, -JOYSTICK_RADIUS, 2.5)] and world.seen == looked
        world.inside = False
        # Where there is no map of the ground it is as before
        world.minimap.plane, world.runs = None, []
        world.field_search_walk(1, 0, 2.5)
        assert [run[1:] for run in world.runs] == [(JOYSTICK_RADIUS, 0, 2.5)]


def no_kibo():
    """The world HUD without the 嘟噜 Lv.9 that stands there"""
    screen = frame('combat/team_s1_start').copy()
    screen[312:356, 600:690] = screen[312:313, 600:690]
    return screen


class TestProvoke:
    def test_enemies_without_a_sign(self, clock):
        # A quest fight: enemies stand here, no kibo plate and no HP bar. Locked on to, nothing says they are enemies
        main = field(clock, no_kibo())
        main.field_fight(timeout=1, provoke=True)
        assert ('tap', 'FIGHT_LOCKON') in main.inputs
        assert all(kind != 'attack' for kind, *_ in main.inputs)

    @pytest.mark.parametrize('late', [0, 20, 10 ** 6])
    def test_no_first_hit_by_a_late_picture(self, clock, late):
        """Somebody else may stand there by now. Nor is the place given up as empty by it"""
        main, looks, starts = field(clock, no_kibo()), [], []

        def look():
            looks.append(1)
            return no_kibo()
        main.device.frame = look
        main.is_picture_late = lambda: 0 < late >= len(looks)
        main.field_start = lambda plates, locked: starts.append(len(looks)) or True
        result = main.field_fight(timeout=20, provoke=True)
        assert min(starts, default=None) == (None if late > 1000 else late and late + 1)
        assert result == ('timeout' if late > 1000 else 'none')

    @pytest.mark.parametrize('late', [False, True])
    def test_late_on_the_last_looks_before_the_hit(self, clock, late):
        main, now = field(clock, no_kibo()), []
        main.is_picture_late = lambda: bool(now) and late
        main.field_start_held = lambda: now.append(1) or ''
        main._field_own, main._field_lock_new = True, False
        assert main.field_start([], True)
        assert now and main.inputs == ([] if late else [('attack', 3)])

    @pytest.mark.parametrize('gone', [1, 2, 3])
    def test_kibo_out_of_the_picture(self, clock, gone):
        # Live 12-23: 木兜兜 on five looks, none on the sixth, three attack presses
        looks = iter([frame('combat/team_s1_start')] * 5 + [no_kibo()] * gone)
        main = field(clock, lambda: next(looks, frame('combat/team_s1_start')))
        main.field_fight(timeout=2, provoke=True)
        assert all(kind == 'hold' for kind, *_ in main.inputs)

    @pytest.mark.parametrize('limit, more, looks', [(5, 2, 3), (2, 9, 2)])
    def test_the_task_looks_on(self, clock, limit, more, looks):
        # Nothing is locked on: the task turns and walks at once, until it has nothing more to look for
        main = field(clock, no_kibo())
        main.FIELD_LOOKS, seen = limit, []
        main.field_look_on = lambda: seen.append(time.time()) or len(seen) <= more
        start = time.time()
        assert main.field_fight(timeout=60, provoke=True) == 'none'
        assert len(seen) == looks and time.time() - start < 5 * (looks + 1)
        assert all(kind == 'tap' for kind, *_ in main.inputs)

    @pytest.mark.parametrize('stays', [False, True])
    def test_a_lock_on_that_still_counts(self, clock, stays):
        # Without that the next look locks on anew, and only the one after it may attack
        main, seen = field(clock, no_kibo()), []

        def look_on():
            main._field_stays = stays
            seen.append('look on')
            return True

        def start(plates, locked):
            seen.append(locked)
            main._field_idle = locked
            return True

        main.FIELD_LOOKS, main.field_look_on, main.field_start = 1, look_on, start
        assert main.field_fight(timeout=60, provoke=True) == 'none'
        assert seen[:4] == [False, True, 'look on', stays] and not main._field_stays

    def test_a_bar_on_its_first_look(self, clock, monkeypatch):
        # A fight starts on the look that would have ended the visit
        import tasks.combat.field as field_module
        main, looks, real = field(clock, no_kibo()), [], field_module.enemy_bars
        bar = real(frame('combat/field_elite'))[:1]
        assert bar

        def bars(image):
            looks.append(1)
            main._field_idle = True
            return bar if len(looks) >= 3 else []

        monkeypatch.setattr(field_module, 'enemy_bars', bars)
        main.FIELD_LOOKS = 100
        main.field_look_on = lambda: len(looks) < 3
        assert main.field_fight(timeout=5, provoke=True) != 'none'

    def test_kibo_seen_by_the_fight_before(self, clock):
        main = field(clock, frame('combat/team_s1_start'))
        main.field_fight(timeout=1, provoke=True)
        main.device.frame = no_kibo()
        main.field_fight(timeout=1, provoke=True)
        assert all(kind == 'hold' for kind, *_ in main.inputs)
        # Long gone
        clock.tick(KIBO_QUIET * 5)
        main.field_fight(timeout=1, provoke=True)
        assert ('tap', 'FIGHT_LOCKON') in main.inputs

    def test_special_kibo_on_one_look(self, clock):
        looks = iter([(310., -140.)])
        main = field(clock, no_kibo(), special=lambda: next(looks, None))
        main.field_fight(timeout=2, provoke=True)
        assert all(kind == 'hold' for kind, *_ in main.inputs)

    @pytest.mark.parametrize('locked', [True, False])
    def test_kibo_locked_on_to(self, clock, locked):
        # The lock took one from outside of the picture: it is let go, nothing is pressed
        looks = iter([no_kibo()])
        main = field(clock, lambda: next(looks, frame('combat/team_s1_start')))
        main.is_field_locked_on = lambda image=None: locked and bool(main.inputs)
        main.field_fight(timeout=2, provoke=True)
        assert main.inputs.count(('tap', 'FIGHT_LOCKON')) == 1 + locked
        assert all(kind != 'attack' for kind, *_ in main.inputs)

    def test_ground_that_looks_like_a_lock(self, clock):
        # Gold before the tap too: a tap to let go could lock on to the kibo
        looks = iter([no_kibo()])
        main = field(clock, lambda: next(looks, frame('combat/team_s1_start')))
        main.is_field_locked_on = lambda image=None: True
        main.field_fight(timeout=2, provoke=True)
        assert main.inputs.count(('tap', 'FIGHT_LOCKON')) == 1

    @pytest.mark.parametrize('sign', ['is_combo', 'is_auto_fighting'])
    def test_no_bar_after_a_kibo(self, clock, sign):
        # COMBO or native auto battle shows a fight, no bar, and the kibo of a look ago is out of the picture
        looks = iter([frame('combat/team_s1_start')] * 3)
        main = field(clock, lambda: next(looks, no_kibo()))
        setattr(main, sign, lambda: True)
        steps = []
        main.control_step = lambda bars, **kw: steps.append(time.time() - main._field_kibo_at) or 'attack'
        main.field_switch = lambda *a, **kw: steps.append(time.time() - main._field_kibo_at)
        main.field_fight(timeout=9)
        assert steps and min(steps) >= KIBO_QUIET_FIGHT
        assert all(kind == 'hold' for kind, *_ in main.inputs)

    @pytest.mark.parametrize('x, y', [(60, 420), (1010, 340), (1130, 440)])
    def test_kibo_at_the_edge_and_between_the_buttons(self, clock, x, y):
        screen = no_kibo()
        screen[y - 22:y + 22, x - 45:x + 45] = frame('combat/team_s1_start')[312:356, 600:690]
        main = field(clock, screen)
        assert main.field_kibo_plates() == []
        main.field_fight(timeout=1, provoke=True)
        assert all(kind == 'hold' for kind, *_ in main.inputs)

    @pytest.mark.parametrize('own', [True, False])
    def test_enemy_of_the_task(self, clock, own):
        # The gate of a camp left out every plate, one of them surely of the camp
        main = field(clock, no_kibo())

        def plates():
            main._field_own = own
            return []

        main.field_kibo_plates = plates
        main.field_fight(timeout=2, provoke=True)
        kinds = [kind for kind, *_ in main.inputs]
        # Lock-on alone on the first look
        assert kinds[0] == 'tap' and ('attack' in kinds) == own

    @pytest.mark.parametrize('comes_at', [0, 1])
    def test_a_special_kibo_on_the_last_look(self, clock, comes_at):
        # It was not there while the names were read: before lock-on, and before the first attack
        main = field(clock, no_kibo())
        looks = []

        def plates():
            main._field_own = True
            return []

        main.field_kibo_plates = plates
        main.field_special_now = lambda: looks.append(1) or len(looks) > comes_at
        main.field_fight(timeout=3, provoke=True)
        kinds = [kind for kind, *_ in main.inputs]
        # Then nothing for KIBO_QUIET, but the lock is taken off
        assert looks and 'attack' not in kinds and (comes_at or 'tap' not in kinds)

    def test_every_look_before_a_boss_is_met(self, clock, monkeypatch):
        # The guard of a boss fight is off, not that of its start
        import tasks.combat.field as field_module
        from tasks.world.keywords import WorldBoss
        monkeypatch.setattr(field_module, 'boss_bar', lambda image: None)
        main = field(clock, frame('combat/team_s1_start'))
        main.field_fight(timeout=1, provoke=True, boss=WorldBoss.find('WorldBoss_1001004'))
        assert all(kind == 'hold' for kind, *_ in main.inputs)

    def test_provoke_not_next_to_kibo_without_icon(self, clock):
        # Its plate shows the level and no icon: a species never caught
        main = field(clock, frame('combat/team_s1_start'))
        main.field_fight(timeout=2, provoke=True)
        assert all(kind == 'hold' for kind, *_ in main.inputs)

    def test_no_provoke_by_default(self, clock):
        main = field(clock, frame('combat/team_s1_start'))
        main.field_fight(timeout=6)
        assert all(kind == 'hold' for kind, *_ in main.inputs)

    def test_provoke_not_next_to_kibo(self, clock):
        # A quest fight, but a kibo plate in sight: it may be a wild kibo, nothing is provoked
        main = field(clock, frame('kibo/plate_world_night'))
        main.field_fight(timeout=2, provoke=True)
        assert all(kind == 'hold' for kind, *_ in main.inputs)

    def test_provoke_not_near_special(self, clock):
        # A special kibo near: nothing at all
        main = field(clock, frame('combat/team_s1_start'), special=(310., -140.))
        assert main.field_fight(timeout=12, provoke=True) == 'avoid'
        assert all(kind == 'hold' for kind, *_ in main.inputs)


class TestMultiBarBossCatch:
    @pytest.fixture
    def fight(self, clock, monkeypatch):
        """
        Returns:
            callable: fight(bars, catch_hp, boss, **attrs) plays BossBar after BossBar, the last one stays. Gives back
                the result, the steps of the controller as (throttle, no_burst) per bar they came from, and the inputs
        """
        import tasks.combat.field as field_module
        from tasks.world.keywords import WorldBoss

        def run(bars, catch_hp=0.21, boss='WorldBoss_1011004', timeout=30, name=None, **attrs):
            boss = WorldBoss.find(boss)
            looks = iter(bars)
            state = {'bar': bars[0], 'look': -1}
            steps = []

            def next_frame():
                state['bar'] = next(looks, state['bar'])
                state['look'] += 1
                return frame('combat/field_elite')

            monkeypatch.setattr(field_module, 'boss_bar', lambda _: state['bar'])
            monkeypatch.setattr(field_module, 'boss_name_ocr', lambda _: boss.cn if name is None else name)
            main = field(clock, next_frame)
            main.is_hp_bar = lambda: True
            main.hp_ratio = lambda: 0.15
            main.field_switch = lambda *_a, **_kw: False
            main.field_retreat = lambda: pytest.fail('ran away')
            main.control_step = lambda _, throttle=False, no_burst=False: (
                steps.append((state['bar'], throttle, no_burst)) or 'attack')
            for attr, value in attrs.items():
                setattr(main, attr, value)
            return main.field_fight(timeout=timeout, boss=boss, catch_hp=catch_hp), steps, main.inputs
        return run

    # Looks after which the name was read twice, 0.6 s apart, and a strike is allowed
    NAMED = 8

    def test_first_bar_of_two(self, fight):
        # 炎鬃霸主, 「4|7」: its first bar may go down to nothing, the catch HP is on the last one
        first = [BossBar(0.9, 2), BossBar(0.45, 2), BossBar(0.12, 2), BossBar(0., 2)]
        result, steps, _ = fight([*first, BossBar(0.99), BossBar(0.42), BossBar(0.19)])
        assert result == 'catch_ready'
        # Not throttled on the first bar, no burst at any time of a catch fight (live 12-21: ultimates finished
        # 森彩灵蝶 twice), throttled near the catch HP
        assert all(no_burst for *_, no_burst in steps)
        assert not any(throttle for bar, throttle, _ in steps if bar.lives == 2)
        assert steps[-1] == (BossBar(0.42), True, True)

    def test_boss_hp_never_rises_in_a_catch_fight(self, fight):
        # Live 12-21: after 15.5 % a frame read as an upper bar let ultimates go, the boss died
        result, steps, _ = fight([BossBar(0.4)] * self.NAMED + [BossBar(0.2), BossBar(0.9, 2), BossBar(0.12)],
                                 catch_hp=0.15, boss='WorldBoss_1001004')
        assert result == 'catch_ready'
        assert steps and all(throttle and no_burst for _, throttle, no_burst in steps)
        assert BossBar(0.9, 2) in [bar for bar, *_ in steps]

    def test_one_low_look_is_not_enough(self, fight):
        # An effect over the dots of the first bar: one look says 12 % of the last one
        result, steps, _ = fight([BossBar(0.12, 2)] * 3 + [BossBar(0.12)] + [BossBar(0.1, 2)] * 3
                                 + [BossBar(0.9)] * 2 + [BossBar(0.2)])
        assert result == 'catch_ready'
        assert BossBar(0.9) in [bar for bar, *_ in steps] and BossBar(0.12) not in [bar for bar, *_ in steps]

    @pytest.mark.parametrize('gone', [BossBar(None), BossBar(0.5, 0), None])
    def test_unread_is_not_hit(self, fight, gone):
        # A brush stroke over the bar for some looks: nothing is pressed until it is read again
        result, steps, _ = fight([BossBar(0.9)] * self.NAMED + [gone] * 4 + [BossBar(0.5)] * 2 + [BossBar(0.2)],
                                 is_combo=lambda: True)
        assert result == 'catch_ready'
        assert {bar for bar, *_ in steps} == {BossBar(0.9), BossBar(0.5)}

    @pytest.mark.parametrize('gone', [BossBar(None), None])
    def test_unread_for_good(self, fight, gone):
        # Live 12-22: the last value read, 85.8 %, was taken for the HP while the bar fell to 2 %
        result, steps, inputs = fight([BossBar(0.858)] * self.NAMED + [gone], is_combo=lambda: True, timeout=300)
        assert result == 'timeout'
        assert {bar for bar, *_ in steps} == {BossBar(0.858)}
        assert not [i for i in inputs if i[0] == 'attack']

    def test_no_name_no_catch(self, fight):
        # A boss to catch that shows no name is left without a strike, whatever its HP are
        ran = []
        result, steps, inputs = fight([BossBar(0.9)] * 20 + [BossBar(0.2)], name='',
                                      field_retreat=lambda: ran.append(1))
        assert result == 'unproven' and ran and not steps and not inputs

    def test_unread_from_the_start(self, fight):
        result, steps, _ = fight([BossBar(None)])
        assert result == 'timeout' and not steps

    def test_unread_boss_to_beat(self, fight):
        # Nothing to catch: the fight goes on whatever its bar says
        _, steps, _ = fight([BossBar(None)], catch_hp=0., timeout=5)
        assert len(steps) > 3

    @pytest.mark.parametrize('bars, names, met, quest, end', [
        ([BossBar(0.9)] * 8 + [None], '森彩灵蝶', True, False, 'win'),
        # The name is hidden, but no other boss stands there: fought in a quest, left in the open world
        ([BossBar(0.9)] * 20 + [None], '', True, True, 'win'),
        ([BossBar(0.9)] * 20 + [None], '', True, False, 'unproven'),
        # Another elite came along
        ([BossBar(0.9)] * 8 + [None], '钻山蜥', False, False, 'win'),
        # Small enemies only
        ([None], '森彩灵蝶', False, False, 'win'),
        # What looks like a bar on one look, the fight goes on after a while
        ([BossBar(0.9), None], '', False, False, 'win'),
    ])
    def test_which_boss_was_fought(self, clock, monkeypatch, bars, names, met, quest, end):
        import tasks.combat.field as field_module
        from tasks.world.keywords import WorldBoss
        boss = WorldBoss.find('森彩灵蝶')
        looks = iter(bars)
        state = {'bar': bars[0]}
        shown = iter([True] * 30)

        def next_frame():
            state['bar'] = next(looks, state['bar'])
            return frame('combat/field_elite')

        monkeypatch.setattr(field_module, 'boss_bar', lambda _: state['bar'])
        monkeypatch.setattr(field_module, 'boss_name_ocr', lambda _: names)
        # An enemy fights for some looks, then nothing is left
        monkeypatch.setattr(field_module, 'enemy_bars', lambda _: [object()] if next(shown, False) else [])
        main = field(clock, next_frame)
        main.is_combo = lambda: False
        main.is_auto_fighting = lambda: False
        main.is_field_locked_on = lambda: False
        main.control_step = lambda *_, **__: 'attack'
        main.field_name_needed = lambda: not quest
        assert not main.field_boss_met(boss)
        assert main.field_fight(timeout=60, boss=boss) == end
        assert main.field_boss_met(boss) is met
        # The next fight starts anew
        state['bar'] = None
        looks = iter(())
        shown = iter([True] * 10)
        assert main.field_fight(timeout=60, boss=boss) == 'win'
        assert not main.field_boss_met(boss)

    def test_field_fight_disables_hp_lock_burst_holding(self, clock, monkeypatch):
        """
        Open-world WorldBosses (`炎鬃霸主`) have no invulnerability HP-lock phases; `field_fight`
        must keep `_control_disable_hp_lock = True` while active so flat HP readings never suppress
        Ultimate / Kibo burst i-frames, and restore the flag on exit.
        """
        import tasks.combat.field as field_module

        monkeypatch.setattr(field_module, 'boss_bar', lambda _img: None)

        main = field(clock, lambda: frame('kibo/plate_world_night'))
        observed = []

        orig_loop = main.loop

        def spy_loop(**kw):
            for item in orig_loop(**kw):
                observed.append(main._control_update_hp_lock(0.422, True, 100.0))
                yield item

        main.loop = spy_loop
        res = main.field_fight(timeout=10, provoke=True)
        assert res == 'none'
        assert observed and all(v is False for v in observed)
        assert main._control_disable_hp_lock is False


class TestBossGapClose:
    @pytest.fixture
    def fight(self, clock, monkeypatch):
        from tasks.combat import field as combat_field
        from tasks.world.keywords import WorldBoss

        # Timers and the controller see the same quarter-second per look.
        monkeypatch.setattr(time, 'time', clock.perf_counter)
        start = clock.now
        boss = WorldBoss.find('WorldBoss_1011004')
        main = field(clock, frame('combat/field_elite'))
        main.device.screenshot_cost = 0.25
        main.seconds = lambda: clock.now - start
        main.bar = lambda: BossBar(0.6)
        monkeypatch.setattr(combat_field, 'boss_bar', lambda _: main.bar())
        monkeypatch.setattr(combat_field, 'boss_name_ocr', lambda _: boss.cn)
        main.is_auto_fighting = lambda: False
        main.is_combo = lambda: main.seconds() <= 1
        main.is_hp_bar = lambda: True
        main.hp_ratio = lambda: 0.9
        main.is_field_locked_on = lambda: True
        main.sprints = []
        main.steps = []

        def walk(dx, dy, duration):
            assert (dx, dy, duration) == (0, -JOYSTICK_RADIUS, 0.85)
            main.sprints.append(main.seconds())

        def step(bars, throttle=False, no_burst=False):
            main.steps.append((main.seconds(), throttle, no_burst))
            return 'attack'

        main.joystick_hold = walk
        main.control_step = step
        main.run = lambda timeout=12, catch_hp=0.: main.field_fight(timeout=timeout, boss=boss, catch_hp=catch_hp)
        return main

    def test_combo_missing_but_boss_hp_dropping(self, fight):
        # Small hits add up even if no single hit takes half a percentage point.
        fight.bar = lambda: BossBar(0.8 - fight.seconds() * 0.008)
        assert fight.run() == 'timeout'
        assert fight.steps and not fight.sprints

    def test_flat_boss_hp_gap_close_is_bounded(self, fight):
        jitter = (0.165, 0.168, 0.170, 0.168)
        fight.bar = lambda: BossBar(jitter[int(fight.seconds()) % len(jitter)])
        assert fight.run(22) == 'timeout'
        first, second = fight.sprints
        assert 2.4 <= first - 1 < 3
        assert second - first >= 5
        assert fight.steps[-1][0] == 22

    @pytest.mark.parametrize('hit', ['damage', 'combo', 'layer'])
    def test_gap_close_rearms_after_real_damage(self, fight, hit):
        if hit == 'combo':
            fight.is_combo = lambda: fight.seconds() <= 1 or fight.seconds() == 11
        elif hit == 'layer':
            fight.bar = lambda: BossBar(0.1, 2) if fight.seconds() < 11 else BossBar(0.99)
        else:
            fight.bar = lambda: BossBar(0.6 if fight.seconds() < 11 else 0.595)
        fight.run(22)
        first, second, third, fourth = fight.sprints
        assert first < second < 11
        assert 2.4 <= third - 11 < 3
        assert fourth - third >= 5

    @pytest.mark.parametrize('bar', [BossBar(0.6, shield=True), None])
    def test_shielded_boss_does_not_trigger_blind_sprint(self, fight, bar):
        # Without its bar for a while. One that never showed has no name, and is not fought (test_elite_hold.py)
        fight.bar = lambda: bar if fight.seconds() > 2 else BossBar(0.6, shield=True)
        fight.run()
        assert fight.steps and not fight.sprints

    def test_multibar_progress_uses_active_layer(self, fight):
        fight.bar = lambda: BossBar(0.9 - fight.seconds() * 0.04, 2)
        fight.run()
        assert fight.steps and not fight.sprints

    def test_urgent_swap_preempts_gap_close(self, fight):
        # Gap-close becomes eligible at 3.75s (same tick the second critical-HP frame triggers urgent swap).
        fight.hp_ratio = lambda: 0.05 if 3.5 <= fight.seconds() < 4.5 else 0.9
        fight.team_side_hp = lambda: [None, 0.8]
        fight.run(6)
        assert fight.inputs == [('tap', 'TEAM_SIDE_BOTTOM')]
        assert fight.sprints and fight.sprints[0] >= 5.5

    def test_unreadable_sides_start_fresh_each_fight(self, fight):
        fight.hp_ratio = lambda: 0.05
        fight.team_side_hp = lambda: [None, None]
        fight._urgent_side_tries = {0: 2, 1: 2}
        fight._urgent_null_tries = 2
        fight.run()
        assert fight.inputs == [('tap', 'TEAM_SIDE_TOP'), ('tap', 'TEAM_SIDE_BOTTOM')]

    def test_gap_close_waits_for_switch(self, fight):
        def step(bars, throttle=False):
            if fight.seconds() == 3.25:
                return 'switch'
            if 4.75 <= fight.seconds() < 7:
                fight._control_pending['switch'] = object()
            else:
                fight._control_pending.clear()
            return 'attack'

        fight.control_step = step
        fight.run(9)
        assert len(fight.sprints) == 1 and fight.sprints[0] >= 7

    def test_urgent_swap_requires_ack(self, fight):
        fight.control_reset()
        fight._field_switch = SwitchClock(5)
        fight._control_slot = 1
        fight._control_sides = [2, 3]
        fight.team_side_hp = lambda: [0.3, 0.8]
        assert fight.field_switch(0.05, urgent=True)
        assert fight._control_pending['switch'].slot == 3
        assert not fight.field_switch(0.05, urgent=True)
        assert fight.inputs == [('tap', 'TEAM_SIDE_BOTTOM')]
        assert not fight._control_record.acks
        fight.team_side_slots = lambda: [1, 2]
        fight.control_who(time.time())
        assert 'switch' in fight._control_pending
        fight.control_who(time.time())
        assert fight._control_slot == 3 and 'switch' not in fight._control_pending
        assert fight._control_record.acks == {'switch': 1}

    def test_dropped_urgent_swap_while_throttled(self, fight):
        # The controller skips its normal switch plan while weakening a boss.
        fight.bar = lambda: BossBar(0.24)
        fight.hp_ratio = lambda: 0.9 if fight.seconds() < 2 else 0.05
        fight.team_side_slots = lambda: [2, 3]
        fight.team_side_hp = lambda: [None, 0.13]
        del fight.control_step
        fight.run(6, catch_hp=0.21)
        assert fight.inputs.count(('tap', 'TEAM_SIDE_BOTTOM')) == 2
        assert fight._control_record.fails == {'switch': 1}
        assert 'switch' not in fight._control_pending

    def test_dodge_preempts_gap_close(self, fight):
        from tasks.combat.wind_up import WindUp
        fight.control_kits = False
        fight._control_wind_up = lambda now: WindUp('cross')
        del fight.control_step
        fight.run(6)
        assert ('tap', 'FIGHT_EVADE') in fight.inputs
        assert not fight.sprints

    @pytest.mark.parametrize('confirmed', [False, True])
    def test_lockon_requires_confirmation_before_sprint(self, fight, confirmed):
        taps = []
        fight.is_field_locked_on = lambda: confirmed and bool(taps)
        fight.field_tap = lambda button: taps.append((str(button), fight.seconds()))
        fight.run(22)
        assert 1 <= len(taps) <= 2 and all(button == 'FIGHT_LOCKON' for button, _ in taps)
        if confirmed:
            assert len(fight.sprints) == 2 and fight.sprints[0] > taps[0][1]
        else:
            assert not fight.sprints

    def test_dropped_lockon_tap_retries_and_closes_gap(self, fight):
        taps = []
        fight.is_field_locked_on = lambda: len(taps) >= 2
        fight.field_tap = lambda button: taps.append((str(button), fight.seconds()))
        fight.run(12)
        assert len(taps) == 2 and all(button == 'FIGHT_LOCKON' for button, _ in taps)
        assert taps[1][1] - taps[0][1] >= 1.5
        assert len(fight.sprints) == 1 and fight.sprints[0] > taps[1][1]

    def test_add_present_skips_gap_close(self, fight, monkeypatch):
        from tasks.combat import field as combat_field
        from tasks.combat.enemy import EnemyBar

        monkeypatch.setattr(
            combat_field,
            'enemy_bars',
            lambda _: [EnemyBar(566, 47, 279, 8), EnemyBar(600, 300, 60, 5)],
        )
        fight.run(12)
        assert fight.steps and not fight.sprints

    def test_add_spawn_relocks_when_hp_locked(self, fight, monkeypatch):
        from tasks.combat import field as combat_field
        from tasks.combat.enemy import EnemyBar

        taps = []
        fight.field_tap = lambda button: taps.append((str(button), fight.seconds()))
        boss_only = [EnemyBar(566, 47, 279, 8)]
        with_add = [EnemyBar(566, 47, 279, 8), EnemyBar(600, 300, 60, 5)]
        monkeypatch.setattr(
            combat_field,
            'enemy_bars',
            lambda _: boss_only if fight.seconds() < 1. else with_add,
        )

        def step(bars, throttle=False, no_burst=False):
            # Enter HP-lock on the solo boss, then clear it once adds appear (like real control_step).
            fight._control_hp_locked = len(bars) < 2
            fight.steps.append((fight.seconds(), throttle, no_burst))
            return 'attack'

        fight.control_step = step
        fight.run(3)
        assert [(b, t) for b, t in taps if b == 'FIGHT_LOCKON'] == [('FIGHT_LOCKON', 1.)]

    def test_gap_close_preserves_catch_safety(self, fight):
        fight.bar = lambda: BossBar(0.6 if fight.seconds() < 5 else 0.24 if fight.seconds() < 12 else 0.2)
        assert fight.run(15, catch_hp=0.21) == 'catch_ready'
        assert len(fight.sprints) == 1 and fight.sprints[0] < 5
        assert all(no_burst and throttle == (t >= 5) for t, throttle, no_burst in fight.steps)
        assert 11 <= fight.steps[-1][0] < 12

    @pytest.mark.parametrize('locked', [True, False])
    def test_gap_close_starts_after_the_name(self, fight, monkeypatch, locked):
        # Another bar with other letters: nobody hits for 4 s, so the boss is not out of reach after them
        from tasks.combat.boss_name import BossNames
        wait, taps = BossNames.wait, []
        monkeypatch.setattr(BossNames, 'wait', lambda self, now: 4 <= fight.seconds() < 8 or wait(self, now))
        fight.is_combo = lambda: fight.seconds() <= (3 if locked else 1)
        fight.is_field_locked_on = lambda: locked
        fight.field_tap = lambda button: taps.append(fight.seconds())
        fight.run(16)
        assert not [t for t, *_ in fight.steps if 4 <= t < 8]
        if locked:
            assert 10.4 <= fight.sprints[0] < 11
        else:
            # A tap of before the wait is no lost one
            assert not fight.sprints and taps[0] < 4 and 10.4 <= taps[1] < 11 and len(taps) == 3


def test_buttons_on_their_rings():
    # Each tap lands in the middle of the ring that is read for it
    from tasks.combat.controller import ULTIMATE_RING
    from tasks.combat.field import FIGHT_KIBO, FIGHT_ULTIMATE

    def middle(button):
        x1, y1, x2, y2 = button.button
        return (x1 + x2) // 2, (y1 + y2) // 2

    assert middle(FIGHT_ULTIMATE) == (902, 583) and ULTIMATE_RING[0] == (901, 583)
    assert middle(FIGHT_KIBO) == (970, 401) and KIBO_RING_CENTER == (970, 401)
