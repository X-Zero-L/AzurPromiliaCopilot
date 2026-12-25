import math
from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pytest
from alasio.testing.screenshot_device import ScreenshotDevice

from module.config.config import Config
from module.config.config_file import ConfigFile
from tasks.kibo import kibo as kibo_module
from tasks.kibo.kibo import KiboCatch
from tasks.kibo.plate import KiboPlate
from tasks.kibo.target import LEVEL_MARGIN, KiboSpotLog, kibo_camps, spot_prior
from tasks.map.keywords import Teleport
from module.base.server_day import SERVER_TZ
from tasks.map.route.planner import RouteStop
from tasks.map.route.record import RouteRecord
from tasks.map.route.target import RouteTarget

WOLF_NODE = '狼嚎平原·星脉节点'


class StubKibo(KiboCatch):
    """
    KiboCatch without the device: teleports arrive, walks give `walks`, catches give `results`, the looks for a
    name plate give `sights` (a bearing, or None for no kibo in sight; then `sight_default`)
    """

    def __init__(self, results=(), walks=(), locked=(), sights=(), sight_default=0.):
        super().__init__(config=Config('template', task='KiboCatch'),
                         device=ScreenshotDevice(np.zeros((720, 1280, 3), dtype=np.uint8)))
        self.results = list(results)
        self.walks = list(walks)
        self.locked = set(locked)
        self.sights = list(sights)
        self.sight_default = sight_default
        self.teleported = []
        self.walked = []
        self.approached = []
        self.catches = 0
        self.teleport_locked = set()

    def teleport(self, teleport):
        self.teleported.append(teleport)
        if teleport in self.locked:
            self.teleport_locked.add(teleport)
            return False
        return True

    def teleport_nearest(self, plane, position):
        return None

    def map_init(self, plane, position=None, radius=None):
        pass

    def route_walk(self, via, stop, threshold=None, height=None):
        self.walked.append((via, stop))
        return self.walks.pop(0) if self.walks else 'arrive'

    def camera_set(self, target, threshold=15, trials=5):
        return True

    def catch(self, card='cheapest', reserve=0, throws=8, skip_first_screenshot=True, **kwargs):
        self.catches += 1
        return self.results.pop(0) if self.results else 'none'

    def _kibo_catch_plateless(self, min_idx: int = 0) -> str:
        bearing = self.sights.pop(0) if self.sights else self.sight_default
        if bearing is None:
            return 'none'
        self.approached.append(bearing)
        return self.catch(card=self.config.KiboCatch.Card, reserve=self.config.KiboCatch.CardReserve)

    def kibo_look(self, **kwargs):
        bearing = self.sights.pop(0) if self.sights else self.sight_default
        self.kibo_sighted = {'plate_y': 300, 'bearing': bearing}
        return bearing

    def kibo_approach(self, bearing, far=True, plate_y=None):
        self.approached.append(bearing)
        return 0

    def kibo_follower_away(self):
        pass


def record_at(tmp_path):
    return RouteRecord(ConfigFile('apc', 'route', folder=str(tmp_path)))


def statuses(file):
    return sorted(entry['status'] for entry in RouteRecord(file).entries.values())


class TestKiboMissing:
    def test_default_targets(self, monkeypatch):
        main = StubKibo()
        # The expiry check of a record needs the server time of a real config
        for group in (main.config.KiboCaughtToday, main.config.KiboCaughtWeek):
            monkeypatch.setattr(type(group), 'update', lambda self: None)
        from tasks.kibo import kibo as module
        # Nothing caught yet, on the last day of the week: the battle pass weekly 星结20只 is what is missing
        monkeypatch.setattr(module, 'week_days_left', lambda now=None: 1)
        assert main.kibo_missing() == 20
        main.config.KiboCaughtWeek.set(19)
        main.config.KiboCaughtToday.set(1)
        assert main.kibo_missing() == 1
        main.config.KiboCaughtWeek.set(20)
        assert main.kibo_missing() == 0
        # A day without a catch still needs the daily one once the week is done
        main.config.KiboCaughtToday.set(0)
        assert main.kibo_missing() == 1

    def test_week_spread(self, monkeypatch):
        from tasks.kibo import kibo as module
        days_left = module.week_days_left
        # 2026-12-21 is a Monday: a new week from 04:00
        assert days_left(datetime(2026, 12, 21, 5, tzinfo=SERVER_TZ).timestamp()) == 7
        assert days_left(datetime(2026, 12, 21, 3, tzinfo=SERVER_TZ).timestamp()) == 1
        main = StubKibo()
        for group in (main.config.KiboCaughtToday, main.config.KiboCaughtWeek):
            monkeypatch.setattr(type(group), 'update', lambda self: None)
        # Monday: 20 over 7 days, 3 today
        monkeypatch.setattr(module, 'week_days_left', lambda now=None: 7)
        assert main.kibo_missing() == 3
        main.config.KiboCaughtToday.set(3)
        main.config.KiboCaughtWeek.set(3)
        assert main.kibo_missing() == 0
        # Thursday with 5 caught before today: 15 over 4 days, 4 today
        monkeypatch.setattr(module, 'week_days_left', lambda now=None: 4)
        main.config.KiboCaughtToday.set(0)
        main.config.KiboCaughtWeek.set(5)
        assert main.kibo_missing() == 4

    def test_species(self):
        main = StubKibo()
        assert main.kibo_species() is None
        main.config.KiboCatch.Species = 'KiboSpecies_500024'
        assert [s.cn for s in main.kibo_species()] == ['菜鸡']


class TestKiboPlans:
    def test_plans(self, tmp_path):
        main = StubKibo()
        plans = list(main.kibo_plans(record_at(tmp_path), need=1))
        # 新芽山谷 first, then 弗利斯城邦; 夏露露村 has no kibo to catch (issue #74). The legs with the most likely kibo
        # per second first (no visit log yet: by the camps of their spots)
        assert [plan.plane for plan in plans] == [100000, 101000]
        for plan in plans:
            values = [sum(spot_prior(t) for t in leg.targets) / (leg.length / 6 + 20 + len(leg.targets) * 60)
                      for leg in plan.legs]
            assert values == sorted(values, reverse=True)
            assert all(leg.teleport.arrival_plane_id == plan.plane for leg in plan.legs)

    def test_locked_teleport_left_out(self, tmp_path):
        main = StubKibo()
        wolf = Teleport.find(WOLF_NODE)
        main.teleport_locked = {wolf}
        plans = list(main.kibo_plans(record_at(tmp_path), need=1))
        assert plans and all(leg.teleport != wolf for plan in plans for leg in plan.legs)


class TestKiboHunt:
    def test_catch_until_need(self, tmp_path):
        file = ConfigFile('apc', 'route', folder=str(tmp_path))
        main = StubKibo(results=['caught', 'caught'])
        main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        assert main.kibo_hunt(need=2, record=RouteRecord(file)) == 2
        assert main.config.KiboCaughtToday.Value == 2
        assert main.config.KiboCaughtWeek.Value == 2
        # Both kibo at the first spot, which is written down and kept out until the refresh
        assert statuses(file) == ['done']
        spot = main.walked[0][1].target
        assert KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path))).caught(spot) == 2
        # Walks end in the middle of the spot
        assert main.STOP_THRESHOLD == 5

    def test_sights(self, tmp_path):
        file = ConfigFile('apc', 'route', folder=str(tmp_path))
        # Spot 1: no kibo in sight, left without star-link; spot 2: one kibo, missed, then none in sight;
        # spot 3: one kibo, caught
        main = StubKibo(results=['missed', 'caught'], sights=[None, 90., None, 180.])
        main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        assert main.kibo_hunt(need=1, record=RouteRecord(file)) == 1
        assert main.catches == 2
        assert main.approached == [90., 180.]
        assert statuses(file) == ['done', 'failed', 'failed']

    def test_spot_tries(self, tmp_path):
        # A kibo that is missed again and again: a few tries, then the next spot
        from tasks.kibo.kibo import SPOT_TRIES
        from tasks.map.route.planner import RouteStop
        main = StubKibo(results=['missed'] * 10)
        main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        main.kibo_need = 1
        main.kibo_record = record_at(tmp_path)
        assert main.kibo_stop(RouteStop(position=(0., 0.), kind='kibo')) == 'failed'
        assert main.catches == SPOT_TRIES

    def test_rerun_skips_visited(self, tmp_path):
        file = ConfigFile('apc', 'route', folder=str(tmp_path))
        main = StubKibo(results=['caught'])
        main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        assert main.kibo_hunt(need=1, record=RouteRecord(file)) == 1
        caught = next(key for key, entry in RouteRecord(file).entries.items() if entry['status'] == 'done')
        plans = list(main.kibo_plans(RouteRecord(file), need=1))
        assert plans
        assert caught not in {t.key for plan in plans for leg in plan.legs for t in leg.targets}

    def test_no_card(self, tmp_path):
        main = StubKibo(results=['no_card', 'caught'])
        main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        assert main.kibo_hunt(need=1, record=record_at(tmp_path)) == 0
        assert main.kibo_no_card
        assert main.results == ['caught']

    def test_empty_spots(self, tmp_path):
        file = ConfigFile('apc', 'route', folder=str(tmp_path))
        # No kibo anywhere: no spot opens star-link, every spot is tried again later
        main = StubKibo(sight_default=None)
        main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        assert main.kibo_hunt(need=1, record=RouteRecord(file)) == 0
        assert set(statuses(file)) == {'failed'}
        assert main.catches == 0

    def test_refused(self, tmp_path):
        # Star-link does not open at a spot (a fight): the next spot
        main = StubKibo(results=['refused', 'caught'])
        main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        assert main.kibo_hunt(need=1, record=record_at(tmp_path)) == 1
        assert main.catches == 2

    def test_box_full_stops_hunt(self, tmp_path):
        main = StubKibo(results=['box_full', 'caught'])
        main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        assert main.kibo_hunt(need=1, record=record_at(tmp_path)) == 0
        assert main.kibo_box_full is True
        assert main.catches == 1

    def test_follower_away_rechecks_after_auto_summon(self):
        main = KiboCatch(
            config=Config('template', task='KiboCatch'),
            device=ScreenshotDevice(np.zeros((720, 1280, 3), dtype=np.uint8)),
        )
        main.device.screenshot = lambda: main.device.image
        states = ['away', 'out', 'out']
        set_calls = []
        shots = []
        main.device.screenshot = lambda: shots.append(1) or main.device.image
        main.follower_state = lambda: states.pop(0)
        main.follower_set = lambda state: set_calls.append(state) or True

        # First call sees 'away' -> records initial preference False, does not toggle
        main.kibo_follower_away()
        assert main.kibo_follower_was_out is False
        assert set_calls == []

        # After revive/teleport auto-summons follower -> re-checks and puts it away, keeping initial preference False
        main.kibo_follower_away()
        assert main.kibo_follower_was_out is False
        assert set_calls == [False]

        main.kibo_follower_away()
        assert set_calls == [False, False]
        assert len(shots) == 3

    def test_unreachable(self, tmp_path):
        file = ConfigFile('apc', 'route', folder=str(tmp_path))
        main = StubKibo(results=['caught'], walks=['stuck'])
        main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        assert main.kibo_hunt(need=1, record=RouteRecord(file)) == 1
        assert statuses(file) == ['done', 'failed']

    def test_locked_map(self, tmp_path):
        # The teleports of the first map are not activated: the hunt goes on with the next map
        main = StubKibo(results=['caught'] * 2)
        main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        first = next(main.kibo_plans(record_at(tmp_path), need=1))
        main.locked = {t for t in Teleport.instances.values() if t.arrival_plane_id == first.plane}
        assert main.kibo_hunt(need=1, record=record_at(tmp_path)) == 1
        assert main.teleported[0] in main.locked
        assert main.teleported[-1].arrival_plane_id != first.plane


class TestKiboCodexOrder:
    def test_missing_species_first(self, tmp_path, monkeypatch):
        import json

        from tasks.codex import record as codex_record
        main = StubKibo()
        # The codex was never read: no species counts as missing, the plans as before
        plans = list(main.kibo_plans(record_at(tmp_path), need=4))
        assert plans
        keep = [t for leg in plans[0].legs for t in leg.targets][-1].ref
        from tasks.kibo.keywords import KiboSpecies
        everything = set(KiboSpecies.instances)
        # A codex with every species but the one of the last spot: its spots lead the first map now
        (tmp_path / 'apc.codex.json').write_text(
            json.dumps({'collected': sorted(everything - {keep}), 'time': 1}), encoding='utf-8')
        file = ConfigFile('apc', 'codex', folder=str(tmp_path))
        monkeypatch.setattr(codex_record.CodexRecord, 'for_config', classmethod(lambda cls, config: cls(file)))
        plans = list(main.kibo_plans(record_at(tmp_path), need=4))
        assert plans[0].legs[0].targets[0].ref == keep
        # The codex has it as well, but it was hatched: never star-linked, its spots still lead
        (tmp_path / 'apc.codex.json').write_text(
            json.dumps({'collected': sorted(everything), 'time': 1}), encoding='utf-8')
        monkeypatch.setattr(codex_record.CodexRecord, 'for_config',
                            classmethod(lambda cls, config: cls(ConfigFile('apc', 'codex', folder=str(tmp_path)))))
        assert main.kibo_codex_missing() == set()
        main.kibo_catch_record().set(keep, 0)
        assert main.kibo_codex_missing() == {keep}
        plans = list(main.kibo_plans(record_at(tmp_path), need=4))
        assert plans[0].legs[0].targets[0].ref == keep

    def test_plateless_and_aggroed_kibo_stop_and_approach_camera_align(self, tmp_path):
        from types import SimpleNamespace
        from tasks.kibo.catch import wild_fly_sweep
        from tasks.map.route.planner import RouteStop
        from tasks.map.route.target import RouteTarget

        # 1. `PLATELESS_SPECIES` (`小音浮 500368`, behaviorType=2) sweeps directly via `wild_fly_sweep` + 180 retry
        main = KiboCatch(
            config=Config('template', task='KiboCatch'),
            device=ScreenshotDevice(np.zeros((720, 1280, 3), dtype=np.uint8)),
        )
        main.device.screenshot = lambda: main.device.image
        main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        main.kibo_record = record_at(tmp_path)
        main.kibo_need = 5
        main.kibo_follower_away = lambda: None
        look_calls = []
        turns = []
        catch_calls = []
        main.kibo_look = lambda **kwargs: (look_calls.append(1) or None)
        main.joystick = SimpleNamespace(camera=0, camera_turn=lambda deg: turns.append(deg),
                                        camera_rest=lambda: None)
        catch_results = ['none', 'caught']

        def _fake_catch(**kw):
            catch_calls.append(kw)
            main.last_card_min_index = 4
            return catch_results.pop(0)

        main.catch = _fake_catch
        main._kibo_card_min = {}
        spot_500368 = RouteTarget(
            position=(-13.4, 1176.7), kind='kibo', object_id=101, spawner=51, plane=101000, ref=500368
        )
        assert main.kibo_stop(RouteStop(position=(-13.4, 1176.7), kind='kibo', target=spot_500368)) == 'done'
        assert look_calls == []
        assert turns == [180]
        assert len(catch_calls) == 2
        assert catch_calls[0]['sweep'] is wild_fly_sweep and catch_calls[0]['use_plates'] is False
        assert catch_calls[1]['card_min_index'] == 4
        assert main._kibo_card_min == {(101000, 500368): 4}

        # 2. `kibo_approach` aligns camera to the UPDATED bearing after multi-step runs (`303 -> 286` deg)
        cam_targets = []
        app = KiboCatch(
            config=Config('template', task='KiboCatch'),
            device=ScreenshotDevice(np.zeros((720, 1280, 3), dtype=np.uint8)),
        )
        app.device.screenshot = lambda: app.device.image
        app.minimap = SimpleNamespace(update=lambda img: SimpleNamespace(camera=303.0))
        app.camera_set = lambda target, threshold=10: (cam_targets.append(round(target)) or True)

        class _FakeJoy:
            camera = 303.0

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def hold(self, brg, sec, run=False):
                pass

            def camera_rest(self):
                pass

        app.joystick = _FakeJoy()
        import tasks.kibo.kibo as kibo_mod
        orig_plates = kibo_mod.guard_plates
        try:
            # Plate shifted left (`x=452 < 640`, `icon_y=360 >= KIBO_FAR_Y=320` so loop exits after 1 run)
            kibo_mod.guard_plates = lambda img: [
                SimpleNamespace(body=(452, 398), icon=(465, 360), level=True, scale=1.)]
            steps = app.kibo_approach(303.0, far=True)
        finally:
            kibo_mod.guard_plates = orig_plates
        assert steps == 1
        assert cam_targets[0] == 303
        assert cam_targets[-1] != 303 and 280 <= cam_targets[-1] <= 290

        # 3. Distance-scaled approach caps prevent 4-run overshoots on mid/near kibos and aggro transitions
        assert app._kibo_approach_cap(306) == 0
        assert app._kibo_approach_cap(292) == 0
        assert app._kibo_approach_cap(241) == 1
        assert app._kibo_approach_cap(208) == 1
        assert app._kibo_approach_cap(180) == 2
        assert app._kibo_approach_cap(96) == 3

        # Aggroed plate -> red HP bar during approach triggers FIGHT_LOCKON + wild_fly_sweep (`use_plates=False`)
        aggro_taps = []
        aggro_catches = []
        aggro = KiboCatch(
            config=Config('template', task='KiboCatch'),
            device=ScreenshotDevice(np.zeros((720, 1280, 3), dtype=np.uint8)),
        )
        aggro.device.screenshot = lambda: aggro.device.image
        aggro.kibo_log = KiboSpotLog(ConfigFile('aggro', 'kibo', folder=str(tmp_path)))
        aggro.kibo_record = record_at(tmp_path)
        aggro.kibo_need = 5
        aggro.kibo_follower_away = lambda: None
        aggro.kibo_sighted = {'plate_y': 260, 'bearing': 120}
        aggro.kibo_look = lambda **kwargs: 120.0
        aggro.kibo_approach = lambda brg, far=True, plate_y=None: 0
        aggro._kibo_spot_has_aggro_bar = lambda: True
        aggro.field_tap = lambda btn: aggro_taps.append(btn.name)
        aggro.catch = lambda **kw: (aggro_catches.append(kw) or 'caught')
        spot_500057 = RouteTarget(
            position=(-327.2, -388.7), kind='kibo', object_id=202, spawner=52, plane=100000, ref=500057
        )
        try:
            aggro.kibo_need = 1
            aggro.kibo_stop(RouteStop(position=(-327.2, -388.7), kind='kibo', target=spot_500057))
        except Exception:
            pass
        assert aggro_taps == ['FIGHT_LOCKON']
        assert aggro_catches[0]['sweep'] is wild_fly_sweep and aggro_catches[0]['use_plates'] is False


class TestKiboOnWay:
    def stub(self, tmp_path, results):
        main = StubKibo(results=results)
        main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        main.kibo_record = record_at(tmp_path)
        main.kibo_need = 5
        main.minimap.plane = 100000
        main.minimap.position = (-212., -592.)
        main.is_mounted = lambda: False
        main.is_flying = lambda: False
        main.field_special_kibo = lambda: None
        image = main.device.image
        main.device.screenshot = lambda: image
        return main

    def test_catch_on_the_way(self, tmp_path, monkeypatch):
        from tasks.kibo import kibo as module
        from tasks.kibo.plate import KiboPlate
        main = self.stub(tmp_path, results=['caught'])
        monkeypatch.setattr(module, 'kibo_plates_fast', lambda image: [KiboPlate(icon=(700, 300), similarity=.8)])
        monkeypatch.setattr(module, 'has_label', lambda image, plate: True)
        main.kibo_on_way = 'catch'
        assert main.is_kibo_on_way()
        assert main.handle_kibo_on_way()
        assert main.kibo_caught == 1
        # Written down where she stood, a visit with a kibo
        log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        entry = log.spots['100000:-212,-592']
        assert entry['caught'] == 1 and entry['visits'] == 1 and entry['sighted'] == 1
        # The same place is left alone for a while after a try
        main._kibo_way_state['last'] = 0
        assert not main.is_kibo_on_way()

    def test_observe_and_air(self, tmp_path, monkeypatch):
        from tasks.kibo import kibo as module
        from tasks.kibo.plate import KiboPlate
        main = self.stub(tmp_path, results=[])
        monkeypatch.setattr(module, 'kibo_plates_fast', lambda image: [KiboPlate(icon=(700, 300), similarity=.8)])
        monkeypatch.setattr(module, 'has_label', lambda image, plate: True)
        main.kibo_on_way = 'observe'
        assert not main.is_kibo_on_way()
        assert main._kibo_way_state['seen'] == 1
        main.kibo_on_way = 'catch'
        main.minimap.position = (100., 100.)
        main._kibo_way_state['last'] = 0
        main.is_flying = lambda: True
        assert not main.is_kibo_on_way()

    def test_only_while_hunting(self, tmp_path):
        main = StubKibo()
        assert main.kibo_on_way == ''
        assert all(check.__name__ != 'is_kibo_on_way' for check, _ in main.world_hud_interrupts())
        main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        main.kibo_hunt(need=0, record=record_at(tmp_path))
        assert main.kibo_on_way == ''


def plate_at(x, y):
    return KiboPlate(icon=(x, y), similarity=1.)


class TestKiboLevels:
    """
    A camp too strong for the team is no target, and the level on the plate has the last word before a throw
    """
    @staticmethod
    def camp(**where):
        # A camp of one level span with nothing of another level around
        for camp in kibo_camps(100000):
            near = [c for c in kibo_camps(100000) if math.dist(c.target.position, camp.target.position) <= 45]
            if len({c.levels for c in near}) == 1 and camp.levels[0] in range(20, 40):
                return camp

    def test_plate_decides(self, monkeypatch):
        main = StubKibo()
        camp = self.camp()
        level = camp.level(1)
        read = []
        monkeypatch.setattr(kibo_module, 'plate_level', lambda image, plate: read.pop(0))
        main.kibo_map_levels = {100000: 1}
        plate = plate_at(640, 300)

        def beatable(team, *levels):
            main.kibo_team = team
            read[:] = levels
            return main.kibo_beatable(camp.target, plate if levels else None)
        # By the tables, no plate in sight
        assert beatable(level) and beatable(level - LEVEL_MARGIN) and not beatable(level - LEVEL_MARGIN - 1)
        # The tables are a little too high: the plate says it can be done
        assert beatable(level - LEVEL_MARGIN - 1, level - 2)
        # Far below the tables: a lost digit, they decide
        assert not beatable(level - LEVEL_MARGIN - 1, 2)
        # Not readable
        assert beatable(level, 0) and not beatable(level - LEVEL_MARGIN - 1, 0)
        # The team was never read: as before, nothing is ruled out
        assert beatable(None, camp.level(3))
        # The level of the map was not read, the tables count with the lowest: the plate says it is a higher one
        main.kibo_map_levels = {}
        assert beatable(level, level) and not beatable(level, camp.level(2))

    def test_too_high_plate_read_again(self, monkeypatch):
        # A level the tables do not know there: a wrong digit costs a second look, a camp that is really stronger than
        # the tables say no defeat
        main = StubKibo()
        camp = self.camp()
        read, seen, views = [], [], []
        plate = plate_at(300, 300)
        main.kibo_sighted = {'bearing': 70, 'plate_y': 300}
        main.device.screenshot = lambda: main.device.image
        # The look round has turned on by a whole step since the frame with the plate
        view = [160.]
        monkeypatch.setattr(main, 'camera_set', lambda target, threshold: views.append(target - 70) or
                            view.__setitem__(0, target + 3))
        monkeypatch.setattr(main.minimap, 'update', lambda image: SimpleNamespace(camera=view[0]))
        monkeypatch.setattr(kibo_module, 'has_label', lambda image, p: True)
        monkeypatch.setattr(kibo_module, 'plate_level', lambda image, p: seen.append(p) or read.pop(0))
        # Another kibo 25 degrees to the right of it
        around = [95, 70]
        monkeypatch.setattr(kibo_module, 'guard_plates', lambda image: [
            plate_at(640 + int(kibo_module.FOCAL_PX * math.tan(math.radians(b - view[0]))), 310) for b in around])
        main.kibo_map_levels, main.kibo_team = {100000: 1}, camp.level(1)
        high = 99

        def beatable(*levels):
            read[:] = levels
            views.clear()
            view[0] = 160.
            return main.kibo_beatable(camp.target, plate)
        # The same number again: too strong. The plate is looked for at the bearing of the kibo, not the next one's
        assert not beatable(high, high) and views == [10] and 300 < seen[-1].icon[0] < 640
        assert not beatable(high, 0, high) and views == [10, -10]
        # Another number each time, nothing readable, no plate any more: the tables decide
        assert beatable(high, 88, 77) and beatable(high, 0, 0)
        # The level the tables have there on the second frame is taken as it is
        assert beatable(high, camp.level(1)) and views == [10]
        # The map is one level higher by now than it was read: the second look at the plate shows it
        assert not beatable(camp.level(2), camp.level(2)) and views == [10]
        around.clear()
        assert beatable(high) and views == [10, -10]
        # Not needed where the tables have it too strong already, or the team can take that level
        main.kibo_team = camp.level(1) - LEVEL_MARGIN - 1
        assert not beatable(high) and views == []
        main.kibo_team = high
        assert beatable(high) and views == []

    def test_too_strong_spot_left_without_star_link(self, tmp_path):
        main = StubKibo(results=['caught'] * 3)
        main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        main.kibo_need, main.kibo_record = 1, record_at(tmp_path)
        camp = self.camp()
        main.kibo_team, main.kibo_map_levels = camp.level(1) - LEVEL_MARGIN - 1, {100000: 1}
        stop = RouteStop(position=camp.target.position, kind='kibo',
                         target=RouteTarget(position=camp.target.position, kind='kibo', object_id=1, spawner=0,
                                            plane=100000, ref=500024))
        assert main.kibo_stop(stop) == 'failed'
        assert main.catches == 0 and main.approached == []
        main.kibo_team = camp.level(1)
        with pytest.raises(kibo_module.KiboHuntOver):
            main.kibo_stop(stop)
        assert main.catches == 1

    def test_map_level_read_only_where_it_decides(self, tmp_path, monkeypatch):
        main = StubKibo()
        read = []
        monkeypatch.setattr(main, 'map_level_get', lambda plane: read.append(plane) or 2)
        team = [None]
        monkeypatch.setattr(kibo_module, 'team_level', lambda config: team[0])
        # Not known, or strong enough for every camp of 新芽山谷 at map level III: not read
        list(main.kibo_plans(record_at(tmp_path), need=1))
        assert read == [] and main.kibo_map_levels == {100000: 0, 101000: 0}
        team[0] = 76
        plans = main.kibo_plans(record_at(tmp_path), need=1)
        assert next(plans).plane == 100000 and read == []
        # A weak one: each map is read when its turn comes, and its camps are within reach
        team[0] = 40
        plans = main.kibo_plans(record_at(tmp_path), need=1)
        first = next(plans)
        assert first.plane == 100000 and read == [100000]
        levels = {c.target.key: c.level(2) for c in kibo_camps(100000)}
        keys = [t.key for leg in first.legs for t in leg.targets]
        assert keys and all(levels[k] <= 40 + LEVEL_MARGIN + 5 for k in keys)

    def test_no_place_said(self, monkeypatch):
        main = StubKibo()
        said = []
        monkeypatch.setattr(kibo_module.logger, 'warning', said.append)
        main.config.KiboCatch.Species = 'KiboSpecies_500069'
        assert [s.cn for s in main.kibo_species()] == ['导电螳']
        assert len(said) == 2 and '导电螳' in said[0] and '奇波种类' in said[0]
        # And where it does come from
        assert '导电螳 hatches from an egg' in said[1]
        # Its boss is the only place of 森彩灵蝶
        main.config.KiboCatch.Species = 'KiboSpecies_500185'
        main.kibo_species()
        assert len(said) == 3 and '定点刷种' in said[2]


class TestKiboComingAtHer:
    def test_no_empty_visit_where_she_could_not_look(self, tmp_path):
        # An enemy next to the camp: star-link does not open. The spot is not written down as one without kibo
        for results, visits in ((['refused'], 0), ([], 1)):
            # Nothing in sight, then the sweep for what comes at her
            main = StubKibo(results=results, sights=[None, 0.], sight_default=None)
            main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
            main.kibo_need, main.kibo_record = 1, record_at(tmp_path)
            main._kibo_spot_has_aggro_bar = lambda: bool(main.results)
            spot = RouteTarget(position=(9999., 50.), kind='kibo', object_id=len(results), spawner=0, plane=100000)
            assert main.kibo_stop(RouteStop(position=spot.position, kind='kibo', target=spot)) == 'failed'
            assert main.kibo_log.spots.get(spot.key, {}).get('visits', 0) == visits

    def test_no_fight_at_the_target_camp(self, monkeypatch):
        # FieldWorldGuard fights what attacks her on a walk; at the camp of the route the attacker is the kibo to catch
        main = StubKibo()
        fought = []
        monkeypatch.setattr(kibo_module.FieldCombat, 'handle_world_combat', lambda self: fought.append(1) or True)
        spot = RouteTarget(position=(100., 50.), kind='kibo', object_id=1, spawner=0, plane=100000)
        stop = RouteStop(position=spot.position, kind='kibo', target=spot)
        main.minimap.plane, main.minimap.position = 100000, (100., 65.)
        main.on_route_stop_begin(stop)
        assert not main.handle_world_combat() and fought == [] and main._farm_boss_engaged
        # Far from it an enemy on the way is fought
        main.minimap.position = (100., 90.)
        assert main.handle_world_combat() and fought == [1]
        # The walk ends there: arrived at the camp, not a stop given up (its kibo is the one to catch). A fight
        # farther off that ended the walk is none
        monkeypatch.setattr(kibo_module.World, 'route_walk',
                            lambda self, *args, **kwargs: 'arrive' if self.handle_world_combat() else 'combat')
        monkeypatch.setattr(kibo_module.FieldCombat, 'handle_world_combat', lambda self: False)
        main.minimap.position = (100., 65.)
        hp = [.9]
        monkeypatch.setattr(main, 'hp_ratio', lambda: hp[0])
        assert KiboCatch.route_walk(main, [], stop) == 'arrive'
        # With little HP left the next walk starts at a landing
        hp[0] = .3
        assert KiboCatch.route_walk(main, [], stop) == 'combat'
        hp[0] = .9
        main.minimap.position = (100., 90.)
        assert KiboCatch.route_walk(main, [], stop) == 'combat'
        # A stop of another kind is none
        main.minimap.position = (100., 65.)
        main.on_route_stop_begin(RouteStop(position=spot.position, kind='kibo'))
        assert main._farm_target_spot is None
