"""Nothing is hit near an elite before its name is known (tasks/combat/elite_hold.py)"""
import math
import time
from types import SimpleNamespace

import pytest

from tasks.combat import elite_hold, field as combat_field
from tasks.combat.elite_hold import BAR_SECONDS, OUT_SPARE, OUT_TRIES, ProvenEnemy, elite_field
from tasks.combat.field import FIGHT_LOCKON, FieldCombat, FieldWorldGuard
from tasks.explore.minigames.data import minigame_spec
from tasks.world.keywords import WorldBoss
from tests.combat import test_field
from tests.combat.test_field import field, frame

ELITE = next(boss for boss in WorldBoss.instances.values() if boss.cn == '猎燃狂鲨')
# A camp and a rescue with an elite among those who attack
CAMP, RESCUE = minigame_spec(20286), minigame_spec(20399)
plate = test_field.TestKiboFight.plate
# Pictures that were kept
shots = []


class Guarded(FieldWorldGuard, FieldCombat):
    pass


@pytest.fixture
def world(clock, monkeypatch):
    # Half a second for a look: each one reads a whole picture
    monkeypatch.setattr(time, 'time', lambda: 1_800_000_000. + clock.now * .5)
    shots.clear()
    monkeypatch.setattr(combat_field, 'mask_and_save_boss_screenshot', lambda image, prefix: shots.append(prefix))
    monkeypatch.setattr(FieldCombat, '_notify_shiny_boss', lambda *a, **k: None)

    def make(screen, at=ELITE.position, plane=ELITE.plane_id, name='猎燃狂鲨', out=True):
        monkeypatch.setattr(combat_field, 'boss_name_ocr', lambda image: name(image) if callable(name) else name)
        main = field(clock, screen)
        main.__class__ = Guarded
        main.minimap = SimpleNamespace(plane=plane, position=at)
        main.is_auto_fighting = lambda: False
        main.is_combo = lambda: False
        # Some of the pictures are of a dungeon
        main.is_in_main = lambda: True
        main.follower_elite_out = lambda: None
        main.is_special_here = lambda: False
        main.field_marker_clear = lambda: False
        main.field_marker_sign = lambda since: False
        main.outs = []

        def leave(boss):
            main.outs.append((boss, time.time(), len(main.inputs)))
            if boss is not None and out:
                main.minimap.position = boss.position[0] + boss.battle_radius + OUT_SPARE, boss.position[1]
            return out

        main.field_elite_out = leave
        main.field_go_away = lambda *a, **k: main.inputs.append(('teleport',)) or True
        return main
    return make


def hits(main, first=0, last=None):
    """Whatever is pressed but the lock-on and the stick"""
    return [row for row in main.inputs[first:last]
            if row[0] not in ('hold', 'teleport', 'release-attack') and row != ('tap', str(FIGHT_LOCKON))]


def test_the_bar_of_another_enemy(world):
    # The gap: the red bar over the head of another enemy was a fight, and the first strike came at once
    begun = time.time()
    main = world(frame('combat/manual_wave'))
    assert main.field_fight(timeout=20, boss=ELITE, provoke=True) == 'timeout'
    (boss, at, first), = main.outs
    assert boss is ELITE and BAR_SECONDS <= at - begun < BAR_SECONDS + 3 and not hits(main, last=first)
    # What comes after her is fought out there
    assert hits(main, first)


def test_away_from_every_elite_nothing_changes(world, monkeypatch):
    main = world(frame('combat/manual_wave'), at=(ELITE.position[0] + 60, ELITE.position[1]))
    main.field_fight(timeout=10, provoke=True)
    before = main.inputs
    monkeypatch.setattr(elite_hold.EliteHold, 'look', lambda self, now, hp: '')
    main = world(frame('combat/manual_wave'), at=(ELITE.position[0] + 60, ELITE.position[1]))
    main.field_fight(timeout=10, provoke=True)
    assert main.inputs == before and hits(main)


def test_an_ordinary_elite_is_fought(world, monkeypatch):
    def fight():
        main = world(frame('combat/field_elite'))
        main.is_combo = lambda: True
        assert main.field_fight(timeout=15, boss=ELITE, provoke=True) == 'timeout'
        assert main._field_boss_names == ['猎燃狂鲨'] and not main.outs
        return main
    before = fight()
    monkeypatch.setattr(elite_hold.EliteHold, 'look', lambda self, now, hp: '')
    # Its bar is there from the start: press for press as without the wait
    assert fight().inputs == before.inputs and hits(before)


def test_its_bar_comes_late(world):
    begun, elite, wave = time.time(), frame('combat/field_elite'), frame('combat/manual_wave')
    names = []
    main = world(lambda: wave if time.time() - begun < 4 else elite,
                 name=lambda image: names.append(len(hits(main))) or '猎燃狂鲨')
    main.field_fight(timeout=15, boss=ELITE, provoke=True)
    assert not main.outs and names[:2] == [0, 0] and hits(main)


def test_a_name_where_her_place_is_not_known(world):
    # Any elite of the map may be the one, no name has to be that of the first of them
    main = world(frame('combat/field_elite'), at=None)
    main.is_combo = lambda: True
    assert main.field_fight(timeout=12) == 'timeout' and not main.outs and hits(main)


def test_out_of_a_place_that_is_not_known(world):
    # Found on the way out, far from all of them: nobody asks for the name of the first one of the map any more
    main = world(frame('combat/manual_wave'), at=None)

    def leave(boss):
        main.outs.append((boss, time.time(), len(main.inputs)))
        main.minimap.position = 0., 9999.
        return True

    main.field_elite_out = leave
    assert main.field_fight(timeout=12) == 'timeout' and len(main.outs) == 1 and hits(main, main.outs[0][2])


@pytest.mark.parametrize('name, result', (('星彩猎燃狂鲨', 'shiny'), ('', 'unproven')))
def test_special_or_not_read(world, name, result):
    begun, elite, wave = time.time(), frame('combat/field_elite'), frame('combat/manual_wave')
    main = world(lambda: wave if time.time() - begun < 4 else elite, name=name)
    assert main.field_fight(timeout=40, boss=ELITE, provoke=True) == result and not hits(main)


@pytest.mark.parametrize('off, held', ((0, True), (60, False)))
def test_native_auto_battle(world, off, held):
    # It hits with no finger, a push of the stick takes over from it
    main = world(frame('combat/manual_wave'), at=(ELITE.position[0] + off, ELITE.position[1]))
    main.is_auto_fighting = lambda: True
    main.field_fight(timeout=5)
    assert [row[0] for row in main.inputs] == ['hold'] * len(main.inputs) and bool(main.inputs) == held


def test_native_auto_battle_while_she_leaves(world):
    # Pushed off before she looks for the way, and before the map opens
    main = world(frame('combat/manual_wave'), out=False)
    main.is_auto_fighting = lambda: True
    assert main.field_fight(timeout=40) == 'unproven'
    assert main.inputs[main.outs[0][2] - 1][0] == 'hold'
    assert [row[0] for row in main.inputs[-2:]] == ['hold', 'teleport']


def test_native_auto_battle_while_the_map_looks_for_her(world):
    main = world(frame('combat/manual_wave'))
    fix = SimpleNamespace(local=True, position=(0., 0.), camera=0.)
    main.minimap.update = lambda image, rotation: fix
    pushed = []
    main.joystick_hold = lambda dx, dy, duration: pushed.append(dy)
    main.is_auto_fighting = lambda: len(pushed) < 2
    assert main.field_search_fix(seconds=5., hands=True) is fix and len(pushed) == 2


def test_the_name_of_another_one(world):
    # A wild elite beside the place of this one: its name proves nothing for the other. Out there it is known
    main = world(frame('combat/field_elite'), name='环影猴')
    main.is_combo = lambda: True
    assert main.field_fight(timeout=20) == 'timeout'
    assert main.outs[0][0] is ELITE and not hits(main, last=main.outs[0][2]) and hits(main)


def test_a_known_one_that_follows(world):
    # Over the edge, only its plate shows. However plainly it is read, and the look before was clear: its name counts
    begun, elite = time.time(), plate()
    main = world(frame('combat/manual_wave'), name=PLATE)
    main.device.frame = lambda: elite if main.outs else frame('combat/manual_wave')
    main.is_combo = lambda: bool(main.outs)
    main.field_marker_clear = lambda: True
    main.is_hp_bar, main.hp_ratio = lambda: True, lambda: 1. - .005 * (time.time() - begun)
    assert main.field_fight(timeout=40) == 'unproven' and main.outs[0][0] is ELITE and not hits(main)


def test_a_camp_in_a_battle_field(world):
    # Its enemies stand still, the first strike would be hers
    main = world(frame('combat/field_after'))
    main._field_own = True
    main.field_kibo_plates = lambda: []
    main.field_search_walk = lambda *a: None
    assert main.field_fight(timeout=20, provoke=True) == 'none' and not hits(main)
    # The one she came for has its name on its plate
    main = world(frame('combat/field_after'))
    main._field_own = True
    main.field_kibo_plates = lambda: []
    main.field_search_walk = lambda *a: None
    main.field_fight(timeout=20, provoke=True, boss=ELITE)
    assert hits(main)


def test_she_does_not_take_hits(world):
    # Hit with no bar of an elite there: those are others, and she goes at once
    begun = time.time()
    main = world(frame('combat/manual_wave'))
    main.is_hp_bar, main.hp_ratio = lambda: True, lambda: 1. if time.time() - begun < 2 else .9
    main.field_fight(timeout=10)
    assert main.outs[0][1] - begun < 3 and not hits(main, last=main.outs[0][2]) and hits(main)


def test_no_way_out(world):
    main = world(frame('combat/manual_wave'), out=False)
    assert main.field_fight(timeout=40) == 'unproven'
    assert len(main.outs) == 1 and not hits(main) and main.inputs[-1] == ('teleport',)


def test_back_in_after_an_enemy(world):
    main = world(frame('combat/manual_wave'))
    special = main.field_special_kibo

    def pulled():
        # The fight out there carries her back
        if main.outs and time.time() - main.outs[-1][1] > 1:
            main.minimap.position = ELITE.position
        return special()

    main.field_special_kibo = pulled
    assert main.field_fight(timeout=40) == 'unproven' and len(main.outs) == OUT_TRIES


def test_nothing_comes_after_her(world):
    # No win: the elite is still there, and nothing was beaten
    main = world(frame('combat/manual_wave'))
    main.device.frame = lambda: frame('combat/field_after' if main.outs else 'combat/manual_wave')
    assert main.field_fight(timeout=40) == 'none' and main._field_elite_left and not hits(main)


def test_a_quest_goes_on(world):
    main = world(frame('combat/manual_wave'))
    main.field_name_needed = lambda: False
    assert main.field_fight(timeout=20) == 'timeout' and not main.outs and hits(main)


def test_a_place_that_is_not_known(world):
    main = world(frame('combat/manual_wave'), at=None)
    assert main.field_elite_near() is not None and main.field_elite_near(ELITE) is ELITE
    # Looked for at once
    found = []
    main.minimap.update = lambda image, rotation: found.append(1)
    assert main.field_elite_near() is not None and main.field_elite_near() is not None and len(found) == 1
    # What it found is confirmed on the next picture, not 2 s later
    main.minimap.pending = 0., 9999.
    main.minimap.update = lambda image, rotation: setattr(main.minimap, 'position', (0., 9999.))
    assert main.field_elite_near() is None
    main.minimap.position = None
    main.minimap.plane = 0
    assert main.field_elite_near() is None


PLATE = 'Lv.63ELITE'
GUARD = ProvenEnemy(('蓝',), (62, 63), CAMP.pos[:2], 18.)


class TestPlate:
    """`Lv.63ELITE` over a head, far from the place of every elite"""

    def fight(self, world, spec=CAMP, name=PLATE, proven=None, clear=True, hurts=True, follows=True):
        # Others first, the elite comes close in the middle of the fight (12-27 05:58)
        begun, elite, wave, after = (time.time(), plate(), frame('combat/manual_wave'), frame('combat/field_after'))

        def screen():
            now = time.time() - begun
            if now < 2:
                return wave
            if now > 20 or main is not None and main.outs and not follows:
                return after
            return elite

        main = None
        main = world(screen, at=spec.pos[:2], plane=spec.plane, name=name)
        main.is_combo = lambda: main.device.image is elite
        main.is_hp_bar = lambda: True
        # She loses 1 % a second once she went away
        main.hp_ratio = lambda: 1. - .01 * (time.time() - main.outs[0][1]) if hurts and main.outs else 1.
        main.field_marker_clear = lambda: clear and not main.inputs
        result = main.field_fight(timeout=40, proven=proven)
        return main, result, main.outs[0][2] if main.outs else None

    def test_the_places(self):
        for spec in (CAMP, RESCUE, *map(minigame_spec, (20398, 20400, 20401))):
            assert elite_field(spec.plane, spec.pos[:2]) is None

    def test_a_guard_whose_name_was_read(self, world):
        main, result, _ = self.fight(world, proven=GUARD)
        assert result == 'win' and not main.outs and hits(main)

    @pytest.mark.parametrize('spec, proven', (
        (CAMP, None), (RESCUE, None), (CAMP, ProvenEnemy(('蓝',), (62,), CAMP.pos[:2], 18.)),
        (CAMP, ProvenEnemy(('蓝',), (63,), (CAMP.pos[0] + 30, CAMP.pos[1]), 18.))))
    def test_one_that_comes_after_her(self, world, spec, proven):
        # Not read by the caller, another level, another place. All four hold: read plainly, a complete look before,
        # no bar without a name, and it hurts her after she went away
        main, result, first = self.fight(world, spec, proven=proven)
        assert result == 'win' and [boss for boss, *_ in main.outs] == [None] and hits(main, first)
        assert main._field_elite_left is False

    @pytest.mark.parametrize('case', (
        # Nothing proves a plate that is not read, with a letter of a word beside it, without its level
        dict(name=''), dict(name='3FL'), dict(name='彩Lv.63ELITE'), dict(name='LV.oIELITE.'),
        # No complete look for the marker before the fight, it only did not show. And one that does not hurt her
        dict(clear=False), dict(hurts=False),
        # The same for a guard: another one may stand there
        dict(name='', proven=GUARD), dict(name='彩Lv.63ELITE', proven=GUARD)), ids=str)
    def test_not_proven(self, world, case):
        main, result, first = self.fight(world, **case)
        assert result == 'unproven' and main.inputs[-1] == ('teleport',) and len(main.outs) == 1
        assert shots == ['elite_out', 'elite_leave']
        # From the first look at the plate on, she fought the others before
        assert not hits(main, first)

    def test_not_a_hit_from_the_plate_on(self, world):
        seen = []

        def name(image):
            seen.append(len(main.inputs))
            return PLATE

        main = world(frame('combat/manual_wave'), at=CAMP.pos[:2], plane=CAMP.plane, name=name)
        main.device.frame = plate()
        main.is_combo = lambda: True
        assert main.field_fight(timeout=40) == 'unproven' and seen and not hits(main, seen[0])

    def test_it_does_not_follow(self, world):
        main, result, first = self.fight(world, follows=False)
        assert result == 'none' and not hits(main, first) and main.inputs[-1] != ('teleport',)

    @pytest.mark.parametrize('case, left', (
        ({}, False), (dict(forgotten=True), True), (dict(first=90.), True), (dict(plates=[PLATE]), True),
        (dict(plates=[PLATE, 'Lv.64ELITE']), True), (dict(clear=False), True), (dict(sign=True), True)), ids=str)
    def test_what_has_to_hold(self, case, left):
        # A bar without a name, read once, another one read last, no look before the fight, a sign of one since then
        clear, sign = case.pop('clear', True), case.pop('sign', False)
        names = SimpleNamespace(**{**dict(strict=True, confirmed=False, first=0., forgotten=False, is_plate=False,
                                          names=[], plates=[PLATE, PLATE]), **case})
        hold = elite_hold.EliteHold(SimpleNamespace(
            field_elite_near=lambda boss: None, field_here=lambda: (0., 0.), field_marker_clear=lambda: clear,
            field_marker_sign=lambda since: sign), names)
        assert hold.look(100., 1.) == 'wait' and hold.look(101., .9) == 'out'
        hold.went()
        assert hold.look(102., .9) == 'wait' and hold.look(103., .8) == ('leave' if left else '')
        if not left:
            # A second one, with another level
            names.plates.append('Lv.70ELITE')
            assert hold.look(104., .8) == 'wait' and hold.look(105., .7) == 'leave'

    @pytest.mark.parametrize('text', (
        '异色蓝羽西格尼Lv.63ELITE', '星彩蓝羽西格尼', '異彩のブルーシィグナ', '闪光Lv.63ELITE', '珍迹Lv.63ELITE'))
    def test_a_special_word(self, world, text):
        # Whatever the caller read before
        begun = time.time()
        main = world(plate(), at=CAMP.pos[:2], plane=CAMP.plane, name=text)
        main.is_combo = lambda: True
        assert main.field_fight(timeout=40, proven=GUARD) == 'shiny' and not hits(main) and time.time() - begun < 5

    @pytest.mark.parametrize('scan, metres, sign, once, clear', (
        # No scan, one that is good, too old, too far away, and a sign on a look since then
        (None, 0., False, False, False), (0., 10., False, False, True), (-91., 10., False, False, False),
        (0., 31., False, False, False), (0., 10., True, False, False), (0., 10., False, True, False)))
    def test_a_complete_look(self, monkeypatch, scan, metres, sign, once, clear):
        # Only the scan from the mount is one, not that no marker showed in the fight, which hides it
        from tasks.kibo.special import SpecialWatch
        main = object.__new__(type('Watched', (FieldWorldGuard, SpecialWatch), {}))
        main.minimap = SimpleNamespace(plane=1, position=(metres, 0.))
        now = time.time()
        main._special_clear = None if scan is None else (now + scan, 1, (0., 0.))
        main._special_sign_at = now + 1 if sign else 0.
        main.special_once = SimpleNamespace(plane=1, here=(0., 0.)) if once else None
        main._special_once_at = now
        assert main.field_marker_clear() == clear
        if once:
            # Its time is over: no sign any more, and asking does not forget it
            main._special_once_at = now - 301
            assert main.field_marker_clear() and main.special_once is not None
            assert not main.is_special_once() and main.special_once is None


class TestWayOut:
    @pytest.fixture
    def main(self, monkeypatch):
        main = Guarded.__new__(Guarded)
        main.minimap = SimpleNamespace(plane=ELITE.plane_id, position=None)
        main.legs, main.retreats = [], []

        def hold(heading, seconds, run=False):
            assert run
            main.legs.append((heading, seconds))
            step = combat_field.SEARCH_RUN * seconds
            x, z = main.at
            main.at = x + step * math.sin(math.radians(heading)), z + step * math.cos(math.radians(heading))

        main.joystick = SimpleNamespace(camera=0., hold=hold)
        main.at = ELITE.position[0] + 5, ELITE.position[1]
        main.field_search_fix = lambda seconds=0, hands=False: SimpleNamespace(position=main.at, camera=0.)
        main.nav_height_here = lambda position: 0.
        main.field_retreat = lambda: main.retreats.append(1)
        monkeypatch.setattr(combat_field, 'load_navmesh', lambda plane: SimpleNamespace(vertex_y=1, tags=1))
        return main

    def test_straight_away(self, main, monkeypatch):
        monkeypatch.setattr(combat_field, 'floor_ahead', lambda mesh, at, heading, metres, height=None: metres)
        assert main.field_elite_out(ELITE) and not main.retreats
        assert math.dist(main.at, ELITE.position) >= ELITE.battle_radius + OUT_SPARE
        assert all(heading == pytest.approx(90.) for heading, _ in main.legs) and len(main.legs) == 2

    def test_beside_a_cliff(self, main, monkeypatch):
        monkeypatch.setattr(combat_field, 'floor_ahead', lambda mesh, at, heading, metres, height=None:
                            metres if heading > 100. else 3.)
        assert main.field_elite_out(ELITE)
        assert math.dist(main.at, ELITE.position) >= ELITE.battle_radius + OUT_SPARE

    def test_no_floor(self, main, monkeypatch):
        monkeypatch.setattr(combat_field, 'floor_ahead', lambda mesh, at, heading, metres, height=None: 1.)
        assert not main.field_elite_out(ELITE)
        assert not main.legs and not main.retreats

    def test_not_found_on_the_map(self, main):
        main.field_search_fix = lambda seconds=0, hands=False: None
        assert not main.field_elite_out(ELITE)
        assert not main.legs and not main.retreats

    def test_from_a_plate(self, main):
        assert main.field_elite_out(None) and main.retreats == [1]


def test_a_story_dungeon_is_no_place_of_an_elite(world):
    # Its picture has the door instead of the menu, and the place of the world outside is kept meanwhile
    main = world(frame('combat/manual_wave'))
    assert main.field_elite_near() is ELITE
    main.is_in_main = lambda: False
    assert main.field_elite_near() is None
