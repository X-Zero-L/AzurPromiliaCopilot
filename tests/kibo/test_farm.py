from datetime import datetime
import math
from types import SimpleNamespace

import numpy as np
import pytest
from alasio.testing.screenshot_device import ScreenshotDevice

from module.config.config import Config
from module.config.config_file import ConfigFile
from tasks.combat.boss_catch import BossCatchOutcome
from tasks.combat.enemy import EnemyBar
from tasks.kibo import farm as farm_module
from tasks.kibo.catch import KIBO_OVER
from tasks.combat.field import SpecialNamed
from tasks.combat.look_round import LookRound, SidePlate
from tasks.kibo.farm import (
    BOSS_ABSENT_RETRY,
    BOSS_DAILY_LIMIT,
    BOSS_METRES,
    BOSS_WAYS,
    BossDailyRecord,
    FarmSpot,
    farm_species_options,
    is_farmable,
    load_planner_catch_queue,
    parse_reborn_seconds,
    resolve_farm_spots,
    resolve_species,
    select_next_farm_spot,
    species_family,
)
from tasks.kibo.kibo import FARM_MAX_WAIT, KiboCatch
from tasks.kibo.keywords import KiboSource, KiboSpecies
from tasks.kibo.plate import KiboPlate
from tasks.kibo.special import LEFT_SECONDS
from tasks.kibo.stock import CardStockRecord
from tasks.kibo.target import BOSS_EXCLUSION_METRES
from tasks.map.keywords import Teleport
from tasks.map.route.planner import RouteStop
from module.base.server_day import SERVER_TZ, server_day
from tasks.world.keywords import WorldBoss


class TestSpeciesResolution:
    def test_parse_reborn_seconds(self):
        assert parse_reborn_seconds('6|60') == 60
        assert parse_reborn_seconds('6|600') == 600
        assert parse_reborn_seconds('60') == 0
        assert parse_reborn_seconds('') == 0
        assert parse_reborn_seconds(0) == 0

    def test_resolve_butterfly_family(self):
        for spec in ('森彩灵蝶', 500185, 'KiboSpecies_500185', '小浮蝶'):
            assert resolve_species(spec) is not None
        fam = species_family('森彩灵蝶', include_family=True)
        assert [s.id for s in fam] == [500043, 500044, 500045, 500185]
        # Resolving from the base stage yields the exact same 4-stage butterfly evolution chain
        assert [s.id for s in species_family('小浮蝶', include_family=True)] == [500043, 500044, 500045, 500185]
        # Exact single species mode excludes sibling evolution stages
        single = species_family('森彩灵蝶', include_family=False)
        assert [s.id for s in single] == [500185]
        # String ID and sentinel values
        assert resolve_species('500185') == KiboSpecies.find(500185)
        assert resolve_species('KiboSpecies_500185') == KiboSpecies.find(500185)
        assert resolve_species('_none') is None
        assert resolve_species('any') is None

    def test_farm_species_options_and_default(self):
        options = farm_species_options()
        assert len(options) >= 100
        assert all(s.catchable and s.cn for s in options)
        butterfly = KiboSpecies.find('KiboSpecies_500185')
        assert butterfly in options
        # Catchable WorldBosses appear near the top
        assert options.index(butterfly) < 10
        # The figures of a species are no place to farm it, but the options of before stay (issue #74)
        assert KiboSpecies.find('河狸仔') in options and not is_farmable('河狸仔')
        assert is_farmable('森彩灵蝶', include_family=False) and is_farmable('菜鸡')
        # In random camps only
        assert is_farmable('汐灵偶', include_family=False)
        # Generated config default is the keyword name and resolves to 500185
        cfg = Config('template', task='KiboCatch')
        assert cfg.KiboCatch.FarmSpecies == 'KiboSpecies_500185'
        assert resolve_species(cfg.KiboCatch.FarmSpecies) == butterfly


class TestResolveFarmSpots:
    def test_butterfly_boss_only_wild_only_auto(self):
        boss_spots = resolve_farm_spots('森彩灵蝶', include_family=True, method='boss_only')
        assert len(boss_spots) == 1
        b = boss_spots[0]
        assert b.kind == 'boss'
        assert b.boss == WorldBoss.find('WorldBoss_1001004')
        assert b.reborn_seconds == 60

        wild_spots = resolve_farm_spots('森彩灵蝶', include_family=True, method='wild_only')
        # Camps only: the figures of a species in the scenes are no kibo to catch (issue #74)
        assert wild_spots and all(s.kind == 'fight' for s in wild_spots)
        assert any(s.species.id == 500043 for s in wild_spots)

        auto_spots = resolve_farm_spots('森彩灵蝶', include_family=True, method='auto')
        assert auto_spots[0].kind == 'boss'
        assert len(auto_spots) == len(boss_spots) + len(wild_spots)

    def test_butterfly_filters_boss_duplicate_story_and_near_boss_fight_spots(self):
        auto_spots = resolve_farm_spots('森彩灵蝶', include_family=True, method='auto')
        fight_spots = [s for s in auto_spots if s.kind == 'fight']
        # No boss-duplicate or uncatchable story fight spots (group 103/476/523) for 500185 森彩灵蝶
        assert all(s.species.id != 500185 for s in fight_spots)
        # No fight spot within BOSS_EXCLUSION_METRES (25m) of any WorldBoss on the same plane
        all_bosses = WorldBoss.all()
        for spot in fight_spots:
            for boss in all_bosses:
                if boss.plane_id == spot.plane:
                    dist = math.hypot(spot.position[0] - boss.position[0], spot.position[1] - boss.position[1])
                    assert dist > BOSS_EXCLUSION_METRES
        # The data keeps the reason: the fights of a quest are not in it, the ones of the bosses are left out here
        assert {f[3] for f in KiboSource.instances[500185].fights} == {'boss'}
        # Legitimate sibling fight spots (小浮蝶/浮蝶/幻蝶) are preserved
        assert {s.species.id for s in fight_spots} >= {500043, 500044, 500045}

        # 500360 怯影之翼 story fight (group 523) is also filtered out
        wing_wild = resolve_farm_spots('怯影之翼', include_family=False, method='wild_only')
        assert wing_wild == []

    def test_uncatchable_world_boss_excluded(self):
        bird = WorldBoss.find('WorldBoss_1001001')  # 巨刺凶鸟
        assert resolve_farm_spots(bird.cn, include_family=False, method='boss_only', boss_id=bird.id) == []

    def test_select_next_farm_spot_prefers_ready_then_shortest_wait(self):
        sp = KiboSpecies.find(500185)
        s1 = FarmSpot(key='a', kind='boss', species=sp, plane=100000, position=(0, 0), reborn_seconds=60, metres=90)
        s2 = FarmSpot(key='b', kind='boss', species=sp, plane=100000, position=(10, 0), reborn_seconds=60, metres=180)
        spot, wait = select_next_farm_spot([s1, s2], cooldowns={'a': 140.0, 'b': 110.0}, now=100.0)
        assert spot is s2 and wait == pytest.approx(10.0)

        # Unready spot 'a' waits 40s, 'b' ready now
        spot, wait = select_next_farm_spot([s1, s2], cooldowns={'a': 140.0, 'b': 95.0}, now=100.0)
        assert spot is s2 and wait == 0.0

        # Blocked spot ignored
        spot, wait = select_next_farm_spot([s1, s2], cooldowns={'a': 140.0, 'b': 95.0}, now=100.0, blocked={'b'})
        assert spot is s1 and wait == pytest.approx(40.0)

        spot, wait = select_next_farm_spot([s1, s2], cooldowns={}, now=100.0, blocked={'a', 'b'})
        assert spot is None

    def test_select_next_farm_spot_plane_locality_and_boss_wait(self):
        sp_boss = KiboSpecies.find(500185)
        sp_wild = KiboSpecies.find(500044)
        boss = FarmSpot(key='boss:1001004', kind='boss', species=sp_boss, plane=100000,
                        position=(-301.5, 167.3), reborn_seconds=60, metres=276.0)
        w_other_plane = FarmSpot(key='w:200000', kind='fight', species=sp_wild, plane=200000,
                                 position=(-3.6, 52.0), reborn_seconds=300, metres=129.0)
        w_same_far = FarmSpot(key='w:100000:far', kind='fight', species=sp_wild, plane=100000,
                              position=(-199.8, -345.1), reborn_seconds=300, metres=155.0)
        w_same_near = FarmSpot(key='w:100000:near', kind='fight', species=sp_wild, plane=100000,
                               position=(-113.3, -747.5), reborn_seconds=300, metres=175.0)

        # Unblocked boss with wait <= 65s finishes cleanly instead of thrashing away to camps
        spot, wait = select_next_farm_spot(
            [boss, w_other_plane, w_same_near],
            cooldowns={'boss:1001004': 160.0},
            now=100.0,
            current_plane=100000,
            current_pos=(-301.5, 167.3),
        )
        assert spot is boss and wait == pytest.approx(60.0)

        # Boss with wait > 65s yields to ready camps on the current plane
        spot, wait = select_next_farm_spot(
            [boss, w_other_plane, w_same_far, w_same_near],
            cooldowns={'boss:1001004': 200.0},
            now=100.0,
            current_plane=100000,
            current_pos=(-122.5, -689.6),
        )
        # Nearby spot on plane=100000 (~59m away) beats farther spot on 100000 AND smaller-metres spot on plane=200000
        assert spot is w_same_near and wait == 0.0

        # Next ready spot on plane=100000 STILL precedes plane=200000 (no map ping-pong)
        spot2, _ = select_next_farm_spot(
            [boss, w_other_plane, w_same_far, w_same_near],
            cooldowns={'boss:1001004': 200.0, 'w:100000:near': 400.0},
            now=100.0,
            current_plane=100000,
            current_pos=(-113.3, -747.5),
        )
        assert spot2 is w_same_far


class _FakeDev:
    def __init__(self):
        self.image = np.zeros((720, 1280, 3), dtype=np.uint8)

    def sleep(self, t):
        pass

    def screenshot(self):
        return self.image

    def stuck_record_clear(self):
        pass


class StubFarmKibo(KiboCatch):
    # No screen to look at, the tests of the marker give what is seen
    SPECIAL_WATCH = False

    def __init__(self, tmp_path, clock_now=None, outcomes=(), wild_results=()):
        super().__init__(
            config=Config('template', task='KiboCatch'),
            device=_FakeDev(),
        )
        self.now = [clock_now or 1000.0]
        self.stock = CardStockRecord(ConfigFile('apc', 'cards', folder=str(tmp_path)))
        self.stock.set_card(1000004, 20)  # 闪耀紫
        self.stock.set_card(1000002, 30)  # 奇特绿
        self.boss_daily = BossDailyRecord(ConfigFile('apc', 'boss_daily', folder=str(tmp_path)), now=self.now[0])
        self.teleport_locked = set()
        self.slept = []
        self.outcomes = list(outcomes)
        self.wild_results = list(wild_results)
        self.boss_calls = []
        self.wild_calls = []
        self.gotos = []
        self.reloads = []
        self.follower_states = []
        self.caught_log = []
        # What the panel of a boss says at each look, None for the rest: not readable
        self.panels = []
        self.looks = []

    def boss_count_read(self, boss):
        self.looks.append((boss.id, len(self.boss_calls), self.now[0]))
        return self.panels.pop(0) if self.panels else None

    def kibo_card_stock(self):
        return self.stock

    def kibo_boss_daily(self, now=None):
        return self.boss_daily

    def kibo_follower_away(self):
        pass

    def ui_goto_main(self):
        pass

    def follower_set(self, state):
        self.follower_states.append(state)

    def farm_reload_spot(self, spot):
        self.reloads.append(spot.key)
        self.minimap.position = (0.0, 0.0)
        return True

    def farm_goto_spot(self, spot):
        self.gotos.append(spot.key)
        self.minimap.plane = spot.plane
        self.minimap.position = spot.position
        return True

    def boss_weaken_and_catch(self, boss, card='boss', reserve=5, max_throws=5, shiny_action='abort', on_shiny=None):
        self.boss_calls.append((boss.id, card, reserve, shiny_action))
        out = self.outcomes.pop(0)
        if out.status == 'caught':
            # Simulate spending one purple card
            self.stock.consume(1000004, 1)
        return out

    def farm_wild_spot(self, spot, card='cheapest', reserve=5, max_throws=5):
        self.wild_calls.append(spot.key)
        return self.wild_results.pop(0) if self.wild_results else 'none'

    def kibo_caught_add(self, spot, times=1):
        self.kibo_caught += times
        self.caught_log.append(spot.key)


class TestKiboFarmLoop:
    def test_a_special_one_at_the_place_of_the_boss(self, tmp_path):
        """12-26: 星彩蓝羽西格尼. No way leads there: the visit is over without a try, and is no failure"""
        main = StubFarmKibo(tmp_path, outcomes=[BossCatchOutcome(status='caught', throws=1, cards_spent=1)])
        walks, special = [], [False]
        main.special_elite_at = lambda plane, position: special[0]

        def walk(spot):
            # The first way sees it
            special[0] = not walks
            walks.append(main.now[0])
            return not special[0]

        def run():
            caught = main.kibo_farm('森彩灵蝶', count=1, method='boss_only', boss_reserve=5, now_fn=lambda: main.now[0],
                                    sleep_fn=lambda sec: main.now.__setitem__(0, main.now[0] + sec))
            return caught, len(walks), main.kibo_farm_next - main.now[0] if main.kibo_farm_next else None

        main.farm_goto_spot = walk
        for _ in range(main.BOSS_FAILURES_IN_ROW + 1):
            # One way only, the next runs ask first
            assert run() == (0, 1, LEFT_SECONDS)
            main.now[0] += LEFT_SECONDS
        # Caught in between
        special[0] = False
        assert run()[:2] == (1, 2)

    def test_camps_that_no_place_shows(self, tmp_path):
        """High above the ground: each one is asked for once, and none counts as empty or as not reached"""
        from tasks.kibo.farm import FarmState
        main, state, walks = StubFarmKibo(tmp_path), FarmState(), []
        main.kibo_farm_state = lambda: state

        def walk(spot):
            walks.append(spot.key)
            main.kibo_no_stand = True
            return False
        main.farm_goto_spot = walk
        main.kibo_farm('柔风鹰', count=1, method='wild_only', now_fn=lambda: main.now[0],
                       sleep_fn=lambda sec: main.now.__setitem__(0, main.now[0] + sec))
        assert len(walks) == len(set(walks)) > 1 and not state.learned and not state.ready and not state.given_up

    @pytest.mark.parametrize('late', [True, False])
    def test_a_late_picture_is_no_empty_camp(self, tmp_path, late):
        from tasks.kibo.farm import MISSED_RETRY_SECONDS, FarmState
        main, state, visits = StubFarmKibo(tmp_path), FarmState(), []
        main.kibo_farm_state = lambda: state

        def visit(spot, **kwargs):
            visits.append((spot.key, main.now[0]))
            main.aim_late = late and len(visits) == 1
            return 'none' if len(visits) == 1 else 'caught'
        main.farm_wild_spot = visit
        main.kibo_farm('柔风鹰', count=1, method='wild_only', now_fn=lambda: main.now[0],
                       sleep_fn=lambda sec: main.now.__setitem__(0, main.now[0] + sec))
        first, at = visits[0]
        assert (first in state.learned) == (not late)
        assert (state.ready[first] == at + MISSED_RETRY_SECONDS) == late

    def test_single_boss_shadie_loop_waits_respawn_and_hits_count(self, tmp_path):
        main = StubFarmKibo(
            tmp_path,
            outcomes=[
                BossCatchOutcome(status='caught', throws=1, cards_spent=1),
                BossCatchOutcome(status='caught', throws=1, cards_spent=1),
                BossCatchOutcome(status='caught', throws=1, cards_spent=1),
            ],
        )

        def fake_sleep(sec):
            main.slept.append(sec)
            main.now[0] += sec

        caught = main.kibo_farm(
            '森彩灵蝶',
            count=3,
            method='boss_only',
            boss_reserve=5,
            now_fn=lambda: main.now[0],
            sleep_fn=fake_sleep,
        )
        assert caught == 3
        assert len(main.boss_calls) == 3
        assert all(call[0] == 1001004 for call in main.boss_calls)
        # Waited 60s reborn twice between the 3 kills of 森彩灵蝶
        assert sum(main.slept) == pytest.approx(120.0)
        assert main.stock.count(1000004) == 17
        assert not main.kibo_no_card

    @pytest.mark.parametrize('reaction, fights', [(True, 2), (False, 1)])
    def test_special_kibo_after_a_boss(self, tmp_path, monkeypatch, reaction, fights):
        # Seen after the first kill: caught or gone, the farm goes on; left, no second fight next to it
        main = StubFarmKibo(tmp_path, outcomes=[BossCatchOutcome(status='died')] * fights
                            + [BossCatchOutcome(status='caught', throws=1, cards_spent=1)])
        sights = ['sight', None, None]
        reacted = []
        monkeypatch.setattr(main, 'special_after_fight', lambda: sights.pop(0))
        monkeypatch.setattr(main, 'control_release', lambda: None)
        monkeypatch.setattr(main, 'handle_special_marker', lambda: reacted.append(1) or reaction)
        main.kibo_farm('森彩灵蝶', count=1, method='boss_only', boss_reserve=5, max_wait=600,
                       now_fn=lambda: main.now[0], sleep_fn=lambda s: main.now.__setitem__(0, main.now[0] + s))
        assert reacted == [1]
        assert len(main.boss_calls) == (3 if reaction else 1)

    @pytest.mark.parametrize('status, order', [('refused', ['away', 'look']), ('missed', ['look', 'away'])])
    def test_away_from_a_boss_that_hits_her(self, tmp_path, monkeypatch, status, order):
        # Live 12-28 09:53: 20 s of looking for a special kibo under the blows, then the retreat
        main, did = StubFarmKibo(tmp_path, outcomes=[BossCatchOutcome(status=status)]), []
        monkeypatch.setattr(main, 'special_after_fight', lambda: did.append('look'))
        monkeypatch.setattr(main, 'field_retreat', lambda: did.append('away'), raising=False)
        main.kibo_farm('羊面悍狼', count=1, method='boss_only', boss_reserve=5, max_wait=10,
                       now_fn=lambda: main.now[0], sleep_fn=lambda s: main.now.__setitem__(0, main.now[0] + s))
        assert did == order

    def test_boss_card_reserve_stops_farm_and_triggers_no_card(self, tmp_path):
        main = StubFarmKibo(
            tmp_path,
            outcomes=[
                BossCatchOutcome(status='caught', throws=1, cards_spent=1),
                BossCatchOutcome(status='caught', throws=1, cards_spent=1),
            ],
        )
        main.stock.set_card(1000004, 6)  # Reserve=5 -> allows 1 catch then hits reserve=5!

        caught = main.kibo_farm(
            '森彩灵蝶',
            count=5,
            method='boss_only',
            boss_reserve=5,
            now_fn=lambda: main.now[0],
            sleep_fn=lambda s: main.now.__setitem__(0, main.now[0] + s),
        )
        assert caught == 1
        assert main.kibo_no_card
        assert main.stock.count(1000004) == 5

    @pytest.mark.parametrize('outcome', [
        BossCatchOutcome(status='shiny', shiny_name='异色森彩灵蝶'), BossCatchOutcome(status='unproven')])
    def test_shiny_boss_blocks_spot_and_does_not_retry(self, tmp_path, outcome):
        main = StubFarmKibo(
            tmp_path,
            outcomes=[outcome],
        )
        caught = main.kibo_farm(
            '森彩灵蝶',
            count=3,
            method='boss_only',
            now_fn=lambda: main.now[0],
            sleep_fn=lambda s: main.now.__setitem__(0, main.now[0] + s),
        )
        assert caught == 0
        assert len(main.boss_calls) == 1

    def test_boss_daily_record_0400_reset_and_persistence(self, tmp_path):
        before_reset = datetime(2026, 12, 5, 3, 59, 59, tzinfo=SERVER_TZ).timestamp()
        at_reset = datetime(2026, 12, 5, 4, 0, 0, tzinfo=SERVER_TZ).timestamp()
        assert server_day(before_reset) == '2026-12-04'
        assert server_day(at_reset) == '2026-12-05'

        rec = BossDailyRecord.for_config('daily_test', folder=str(tmp_path), now=before_reset)
        for _ in range(BOSS_DAILY_LIMIT):
            rec.add(1001004, now=before_reset)
        rec.save()

        reloaded = BossDailyRecord.for_config('daily_test', folder=str(tmp_path), now=before_reset)
        assert reloaded.count(1001004, now=before_reset) == BOSS_DAILY_LIMIT
        assert reloaded.is_exhausted(1001004, now=before_reset)
        assert reloaded.remaining(1001004, now=before_reset) == 0

        # Across 04:00 CN reset, counter resets to 0
        assert reloaded.count(1001004, now=at_reset) == 0
        assert not reloaded.is_exhausted(1001004, now=at_reset)
        assert reloaded.remaining(1001004, now=at_reset) == BOSS_DAILY_LIMIT

    def test_boss_record_of_the_old_limit(self, tmp_path):
        # 0.4.20 and before counted up to 6
        now = datetime(2026, 12, 25, 12, tzinfo=SERVER_TZ).timestamp()
        ConfigFile('old', 'boss_daily', folder=str(tmp_path)).save(
            {'date': '2026-12-25', 'counts': {'1001004': 6, '1001005': 2}})
        record = BossDailyRecord.for_config('old', folder=str(tmp_path), now=now)
        assert BOSS_DAILY_LIMIT == 5
        assert record.count(1001004, now=now) == 5 and record.is_exhausted(1001004, now=now)
        assert record.remaining(1001005, now=now) == 3

    @staticmethod
    def farm(main, **kwargs):
        return main.kibo_farm(
            '森彩灵蝶', count=9, method='boss_only', boss_reserve=5, now_fn=lambda: main.now[0],
            sleep_fn=lambda s: main.now.__setitem__(0, main.now[0] + s), **kwargs)

    @pytest.mark.parametrize('panels, fights, looks', [
        # The first look falls into the wait after the first kill: two fought by hand, two are left. The own kills
        # count down, at 0 the game is asked once more
        ([2, 0], 3, [1, 3]),
        # One more by hand in between: the farm finds out at its 0
        ([4, 1, 0], 6, [1, 5, 6]),
        # Not readable: the own count, no second look
        ([None], BOSS_DAILY_LIMIT, [1]),
    ])
    def test_one_look_and_the_own_kills(self, tmp_path, panels, fights, looks):
        main = StubFarmKibo(tmp_path, clock_now=1_800_000_000.,
                            outcomes=[BossCatchOutcome(status='caught', throws=1, cards_spent=1)] * 9)
        main.panels = list(panels)
        assert self.farm(main) == fights
        assert [fought for _, fought, _ in main.looks] == looks
        assert main.boss_daily.is_exhausted(1001004, now=main.now[0])

    def test_nobody_there_asks_the_game(self, tmp_path):
        # Beaten by hand five times: found out in the wait after the first empty visit, not after one more
        main = StubFarmKibo(tmp_path, clock_now=1_800_000_000., outcomes=[BossCatchOutcome(status='none')] * 9)
        main.panels = [0]
        assert self.farm(main) == 0
        assert len(main.boss_calls) == 1 and len(main.looks) == 1

    def test_the_teleport_finds_nothing_left(self, tmp_path):
        main = StubFarmKibo(tmp_path, clock_now=1_800_000_000.)
        node = next(t for t in Teleport.instances.values() if t.plane_id == WorldBoss.instances[1001004].plane_id)
        main.boss_count_look = lambda boss, prior=None: 0
        main.bigmap_detail_close = lambda: None
        main.farm_goto_spot = lambda spot: main.bigmap_on_teleport(node) or pytest.fail('the way goes on')
        assert self.farm(main) == 0
        assert not main.boss_calls and main.boss_daily.is_exhausted(1001004, now=main.now[0])

    def test_the_look_goes_into_the_wait(self, tmp_path):
        main = StubFarmKibo(tmp_path, clock_now=1_800_000_000.,
                            outcomes=[BossCatchOutcome(status='caught', throws=1, cards_spent=1)] * 2)
        fights = []
        catch = main.boss_weaken_and_catch
        main.boss_weaken_and_catch = lambda *args, **kwargs: fights.append(main.now[0]) or catch(*args, **kwargs)

        def look(boss):
            main.now[0] += 14.
            main.looks.append(boss.id)
            return 1 if len(fights) == 1 else 0

        main.boss_count_read = look
        assert self.farm(main) == 2
        assert fights[1] - fights[0] == pytest.approx(60.) and len(main.looks) == 2

    def test_boss_daily_limit_switches_seamlessly_to_wild_spots(self, tmp_path):
        main = StubFarmKibo(
            tmp_path,
            outcomes=[BossCatchOutcome(status='caught', throws=1, cards_spent=1)] * (BOSS_DAILY_LIMIT + 1),
            wild_results=['caught', 'caught', 'caught'],
        )
        caught = main.kibo_farm(
            '森彩灵蝶',
            count=BOSS_DAILY_LIMIT + 3,
            method='auto',
            family=True,
            boss_reserve=5,
            now_fn=lambda: main.now[0],
            sleep_fn=lambda s: main.now.__setitem__(0, main.now[0] + s),
        )
        assert caught == BOSS_DAILY_LIMIT + 3
        # The boss up to its daily clears, the camps while it respawns and after
        assert len(main.boss_calls) == BOSS_DAILY_LIMIT
        assert len(main.wild_calls) >= 3
        assert main.boss_daily.is_exhausted(1001004, now=main.now[0])

        # Second session same day skips boss completely and farms wild spots directly
        main.boss_calls.clear()
        main.wild_calls.clear()
        main.wild_results = ['caught']
        caught2 = main.kibo_farm(
            '森彩灵蝶',
            count=1,
            method='auto',
            family=True,
            boss_reserve=5,
            max_wait=1200.,
            now_fn=lambda: main.now[0],
            sleep_fn=lambda s: main.now.__setitem__(0, main.now[0] + s),
        )
        assert caught2 == 1
        assert main.boss_calls == []
        assert len(main.wild_calls) == 1

    def test_boss_reload_after_clear_and_absent(self, tmp_path):
        # Caught -> out and back -> none -> 180 s later, out and back -> caught
        main = StubFarmKibo(
            tmp_path,
            outcomes=[
                BossCatchOutcome(status='caught', throws=1, cards_spent=1),
                BossCatchOutcome(status='none'),
                BossCatchOutcome(status='caught', throws=1, cards_spent=1),
            ],
        )
        caught = main.kibo_farm(
            '森彩灵蝶',
            count=2,
            method='boss_only',
            max_wait=600.,
            now_fn=lambda: main.now[0],
            sleep_fn=lambda s: main.now.__setitem__(0, main.now[0] + s),
        )
        assert caught == 2
        assert main.reloads == ['boss:1001004', 'boss:1001004']
        assert len(main.boss_calls) == 3

    def test_a_missed_look_does_not_stop_a_farm_of_one_boss(self, tmp_path):
        # Two looks in a row miss it: the same run goes on, minutes later. A boss that was seen starts the pauses anew
        main = StubFarmKibo(tmp_path, outcomes=[
            BossCatchOutcome(status='none'), BossCatchOutcome(status='none'), BossCatchOutcome(status='escaped'),
            BossCatchOutcome(status='none'), BossCatchOutcome(status='caught', throws=1, cards_spent=1)])
        main.field_retreat = lambda: None
        start = main.now[0]
        caught = main.kibo_farm(
            '森彩灵蝶',
            count=1,
            method='boss_only',
            max_wait=FARM_MAX_WAIT,
            now_fn=lambda: main.now[0],
            sleep_fn=lambda s: main.now.__setitem__(0, main.now[0] + s),
        )
        assert caught == 1 and main.kibo_farm_next is None
        assert max(BOSS_ABSENT_RETRY[:2]) <= FARM_MAX_WAIT and main.now[0] - start < 300

    def test_boss_not_seen_is_looked_for_again(self, tmp_path):
        # Not there many times in a row: longer and longer pauses, but its clears are not used up. Then it is there
        start = datetime(2026, 12, 25, 5, tzinfo=SERVER_TZ).timestamp()
        looks = len(BOSS_ABSENT_RETRY) + 1
        main = StubFarmKibo(
            tmp_path, clock_now=start,
            outcomes=[BossCatchOutcome(status='none')] * looks
            + [BossCatchOutcome(status='caught', throws=1, cards_spent=1)],
        )
        times = []
        catch = main.boss_weaken_and_catch
        main.boss_weaken_and_catch = lambda *args, **kwargs: times.append(main.now[0]) or catch(*args, **kwargs)
        caught = main.kibo_farm(
            '森彩灵蝶',
            count=1,
            method='boss_only',
            max_wait=86400.,
            now_fn=lambda: main.now[0],
            sleep_fn=lambda s: main.now.__setitem__(0, main.now[0] + s),
        )
        assert caught == 1
        pauses = [b - a for a, b in zip(times, times[1:])]
        assert pauses == pytest.approx(list(BOSS_ABSENT_RETRY) + [BOSS_ABSENT_RETRY[-1]], abs=60)
        assert main.boss_daily.count(1001004, now=main.now[0]) == 1
        # Each of these looks comes after a teleport, a respawn does not show without one
        assert len(main.reloads) == looks

    def test_separate_boss_and_wild_failure_counters(self, tmp_path):
        # Boss fails BOSS_FAILURES_IN_ROW (4) times -> only boss is blocked; wild farming continues and succeeds
        main = StubFarmKibo(
            tmp_path,
            outcomes=[BossCatchOutcome(status='missed')] * 4,
            wild_results=['caught', 'caught'],
        )
        main.field_retreat = lambda: None
        caught = main.kibo_farm(
            '森彩灵蝶',
            count=2,
            method='auto',
            family=True,
            now_fn=lambda: main.now[0],
            sleep_fn=lambda s: main.now.__setitem__(0, main.now[0] + s),
        )
        # The camps are farmed while the boss cools down after a failed catch; boss failures never block them
        assert caught == 2
        assert len(main.boss_calls) >= 1
        assert len(main.wild_calls) >= 2

    def test_auto_mode_boss_card_exhaustion_continues_wild_and_schedules_produce(self, tmp_path, monkeypatch):
        main = StubFarmKibo(
            tmp_path,
            outcomes=[BossCatchOutcome(status='caught', throws=1, cards_spent=1)],
            wild_results=['caught', 'caught'],
        )
        main.stock.set_card(1000004, 6)  # Reserve=5: hits reserve after 1 boss catch
        caught = main.kibo_farm(
            '森彩灵蝶',
            count=3,
            method='auto',
            family=True,
            boss_reserve=5,
            now_fn=lambda: main.now[0],
            sleep_fn=lambda s: main.now.__setitem__(0, main.now[0] + s),
        )
        # Seamlessly continued to wild spots instead of aborting at 1/3!
        assert caught == 3
        assert len(main.boss_calls) == 1
        assert len(main.wild_calls) == 2
        assert main.kibo_boss_no_card is True
        assert main.kibo_no_card is False

        # _kibo_post_run still calls HomeProduce when kibo_boss_no_card is True
        called = []
        monkeypatch.setattr(main.config, 'task_call', lambda name, force_call=False: called.append(name))
        monkeypatch.setattr(main.config, 'task_delay', lambda **kw: None)
        monkeypatch.setattr(main.config, 'cross_get', lambda *a, **kw: True)
        monkeypatch.setattr('tasks.kibo.kibo.CardStockRecord.for_config', lambda cfg: main.stock)
        monkeypatch.setattr('tasks.kibo.kibo.needs_card_crafting', lambda cfg, stock_record=None: False)
        main._kibo_post_run(caught, 3)
        assert 'HomeProduce' in called

    def test_box_full_aborts_farm_cleanly_on_boss_and_wild(self, tmp_path):
        main_boss = StubFarmKibo(tmp_path / 'boss', outcomes=[BossCatchOutcome(status='box_full')])
        caught_boss = main_boss.kibo_farm(
            '森彩灵蝶',
            count=5,
            method='auto',
            family=True,
            now_fn=lambda: main_boss.now[0],
            sleep_fn=lambda s: main_boss.now.__setitem__(0, main_boss.now[0] + s),
        )
        assert caught_boss == 0
        assert main_boss.kibo_box_full is True
        assert len(main_boss.boss_calls) == 1 and main_boss.wild_calls == []

        main_wild = StubFarmKibo(tmp_path / 'wild', wild_results=['box_full'])
        caught_wild = main_wild.kibo_farm(
            '森彩灵蝶',
            count=5,
            method='wild_only',
            family=True,
            now_fn=lambda: main_wild.now[0],
            sleep_fn=lambda s: main_wild.now.__setitem__(0, main_wild.now[0] + s),
        )
        assert caught_wild == 0
        assert main_wild.kibo_box_full is True
        assert len(main_wild.wild_calls) == 1

    @pytest.mark.parametrize('result', KIBO_OVER)
    def test_no_card_for_the_one_there(self, tmp_path, result):
        # 0 %, or every card came back: each camp once, not again and again until the cards are gone
        main = StubFarmKibo(tmp_path, wild_results=[result] * 60)
        main.kibo_farm('森彩灵蝶', count=5, method='wild_only', family=True, max_wait=1,
                       now_fn=lambda: main.now[0],
                       sleep_fn=lambda s: main.now.__setitem__(0, main.now[0] + s))
        assert main.wild_calls and len(main.wild_calls) == len(set(main.wild_calls))

    def test_farm_goto_spot_exits_immediately_when_target_boss_aggros(self, tmp_path):
        main = KiboCatch(config=Config('template', task='KiboCatch'), device=_FakeDev())
        butterfly = WorldBoss.find('WorldBoss_1001004')
        spot = FarmSpot(
            key='boss:1001004',
            kind='boss',
            species=KiboSpecies.find(500185),
            plane=butterfly.plane_id,
            position=tuple(butterfly.position[:2]),
            reborn_seconds=60,
            boss=butterfly,
            detail='WorldBoss 森彩灵蝶 (1001004)',
        )
        main.minimap.plane = butterfly.plane_id
        main.minimap.position = (butterfly.position[0] + 30.0, butterfly.position[1])
        goto_calls = []
        main.world_position = lambda toward=None: (butterfly.plane, main.minimap.position)
        main.world_start = lambda *a, **kw: None
        main.WALK_LIMIT = 100.0
        main.nav_walk = lambda plane: None

        def fake_goto(*waypoints):
            goto_calls.append(len(waypoints))
            assert waypoints[-1].blocked_threshold == BOSS_METRES
            return ['is_world_combat']

        main.goto = fake_goto
        main.is_in_main, main.kibo_follower_away = lambda: True, lambda: goto_calls.append('away')
        assert main.farm_goto_spot(spot) is True
        # Must NOT loop back into goto() after handle_world_combat() returns False!
        assert goto_calls[0] == 'away' and len(goto_calls) == 2

    @pytest.mark.parametrize('ends, special, held, near, arrived', [
        # Live 12-28 01:48: the walk ended at 11.2 m
        (11.2, False, '', True, True), (13., False, '', False, False), (11.2, True, '', False, False),
        (11.2, False, 'fight', False, False), (9.5, False, '', False, True)])
    def test_blocked_short_of_the_boss(self, monkeypatch, ends, special, held, near, arrived):
        main = KiboCatch(config=Config('template', task='KiboCatch'), device=_FakeDev())
        boss = WorldBoss.find('WorldBoss_1001016')
        place = tuple(boss.position[:2])
        spot = FarmSpot(key='boss:1001016', kind='boss', species=KiboSpecies.find(500140), plane=boss.plane_id,
                        position=place, reborn_seconds=60, boss=boss, detail=boss.cn)
        main.minimap.plane = boss.plane_id
        main.special_elite_at = lambda plane, position: special
        main.is_in_main = lambda: False
        stop, camp = RouteStop(position=place, kind='goto'), RouteStop(position=(1., 2.), kind='goto')
        walks = []

        def walk(plane, position, threshold=None, height=None):
            # On the way to it only: blocked at 11.2 m is no arrival, she goes round or over what is there
            assert main.route_blocked(stop, 12.) == threshold == BOSS_METRES and main.route_blocked(camp, 12.) == 12.
            walks.append(position)
            main.minimap.position, main.world_held = (place[0] - ends, place[1]), held
            return ends <= threshold

        main.kibo_goto = walk
        assert main.farm_goto_spot(spot) is arrived and main.farm_near_only is near
        assert main.route_blocked(stop, 12.) == 12.
        # She stands within AT_SPOT_METRES. The next visit goes on to it, but for one that arrived
        main.farm_goto_spot(spot)
        assert len(walks) == (1 if ends == 9.5 else 2)

    @pytest.mark.parametrize('near, unreached, absent', [(True, 1, 0), (False, 0, 1)])
    def test_nothing_seen_from_afar(self, tmp_path, near, unreached, absent):
        from tasks.kibo.farm import FarmState
        main, state = StubFarmKibo(tmp_path, outcomes=[BossCatchOutcome(status='none')]), FarmState()
        main.kibo_farm_state = lambda: state
        goto = main.farm_goto_spot
        main.farm_goto_spot = lambda spot: (goto(spot), setattr(main, 'farm_near_only', near))[0]
        main.kibo_farm('森彩灵蝶', count=1, method='boss_only', max_wait=0, now_fn=lambda: main.now[0])
        stats = main._farm_stats
        assert (stats.visits, stats.unreached, sum(state.absent.values())) == (1, unreached, absent)

    @pytest.mark.parametrize('looks', [True, False])
    def test_a_boss_never_reached(self, tmp_path, looks):
        """The waits grow over the runs, then it is left out for the day. One that is reached starts anew"""
        from tasks.kibo.farm import FarmState
        main, state = StubFarmKibo(tmp_path, outcomes=[BossCatchOutcome(status='none')] * 9), FarmState(now=1000.)
        main.kibo_farm_state = lambda: state
        ways, reached = [], []

        def walk(spot):
            ways.append(main.now[0])
            main.farm_near_only = looks and not reached
            return looks or bool(reached)

        def run():
            main.kibo_farm('森彩灵蝶', count=1, method='boss_only', max_wait=0, now_fn=lambda: main.now[0])
        main.farm_goto_spot = walk
        for _ in range(100):
            run()
            main.now[0] += 300.
        assert [b - a for a, b in zip(ways, ways[1:])] == [300., 1200., 4800.] and len(ways) == BOSS_WAYS
        assert state.unreachable == {'boss:1001004'} and not state.absent
        # The third way of another day arrives
        state.given_up['boss:1001004'] = 2
        reached.append(1)
        run()
        assert not state.given_up and state.absent

    def test_caught_from_afar(self, tmp_path):
        main = StubFarmKibo(tmp_path, outcomes=[BossCatchOutcome(status='caught', throws=1, cards_spent=1)])
        goto = main.farm_goto_spot
        main.farm_goto_spot = lambda spot: (goto(spot), setattr(main, 'farm_near_only', True))[0]
        assert main.kibo_farm('森彩灵蝶', count=1, method='boss_only', max_wait=0, now_fn=lambda: main.now[0]) == 1
        assert main._farm_stats.unreached == 0


class TestPlannerQueueAndModeDispatch:
    def test_load_planner_catch_queue(self, tmp_path, monkeypatch):
        from tasks.kibo import farm as kf
        monkeypatch.setattr(kf, 'ConfigFile', lambda name, kind: ConfigFile(name, kind, folder=str(tmp_path)))

        cfg = type('Cfg', (), {'config_name': 'apc', 'is_template_config': False})()
        assert load_planner_catch_queue(cfg) == []

        f = ConfigFile('apc', 'kibo_planner', folder=str(tmp_path))
        f.save({
            'catch_queue': [
                {'species': '森彩灵蝶', 'method': 'boss', 'count': 4, 'boss_id': 1001004},
                {'species': '小浮蝶', 'route_source': 'wild', 'count': 6, 'goal_type': 'factor_farm'},
            ]
        })
        q = load_planner_catch_queue(cfg)
        assert len(q) == 2
        assert q[0] == {'species': '森彩灵蝶', 'method': 'boss_only', 'count': 4, 'family': False, 'boss_id': 1001004,
                        'goal_id': None}
        assert q[1] == {'species': '小浮蝶', 'method': 'wild_only', 'count': 6, 'family': True, 'boss_id': 0,
                        'goal_id': None}

    def test_what_was_caught_leaves_the_queue(self, tmp_path, monkeypatch):
        from tasks.kibo import farm as kf
        monkeypatch.setattr(kf, 'ConfigFile', lambda name, kind: ConfigFile(name, kind, folder=str(tmp_path)))
        cfg = type('Cfg', (), {'config_name': 'apc', 'is_template_config': False})()
        ConfigFile('apc', 'kibo_planner', folder=str(tmp_path)).save({'slots': [1], 'catch_queue': [
            {'goal_id': 'a', 'species': '森彩灵蝶', 'route_source': 'boss', 'count': 4},
            {'goal_id': 'b', 'species': '小浮蝶', 'route_source': 'wild', 'count': 2},
            # Hatched only, from a plan of an older version
            {'goal_id': 'c', 'species': '小浮蝶', 'route_source': 'egg_only', 'count': 2},
        ]})
        assert [(e['goal_id'], e['count']) for e in load_planner_catch_queue(cfg)] == [('a', 4), ('b', 2)]
        kf.planner_queue_caught(cfg, 'a', 3)
        kf.planner_queue_caught(cfg, 'b', 2)
        assert [(e['goal_id'], e['count']) for e in load_planner_catch_queue(cfg)] == [('a', 1)]
        assert ConfigFile('apc', 'kibo_planner', folder=str(tmp_path)).load()['slots'] == [1]

    def test_one_time_limit_for_the_queue(self, monkeypatch):
        kibo = KiboCatch(
            config=Config('template', task='KiboCatch'),
            device=type('Dev', (), {'image': np.zeros((720, 1280, 3), dtype=np.uint8)})(),
        )
        limits, post = [], []
        monkeypatch.setattr(kibo, 'ui_goto_main', lambda: None)
        monkeypatch.setattr(kibo, 'map_level_restore', lambda: None)

        def farm(species, **kwargs):
            limits.append(kibo.kibo_farm_deadline)
            limits[-1].limit = 0
            return kwargs['count']

        monkeypatch.setattr(kibo, 'kibo_farm', farm)
        monkeypatch.setattr(kibo, '_kibo_post_run', lambda caught, need, **kw: post.append((caught, need)))
        entry = {'species': '小浮蝶', 'method': 'wild_only', 'count': 3, 'family': True, 'boss_id': 0}
        monkeypatch.setattr('tasks.kibo.kibo.load_planner_catch_queue', lambda config: [entry, entry])
        kibo.config.KiboCatch.Mode = 'planner'
        kibo.run()
        # Time was up after the first: the second is still to do
        assert len(limits) == 1 and post == [(3, 6)] and kibo.farm_cards_only

    def test_run_mode_planner_fallback_and_farm(self, monkeypatch):
        kibo = KiboCatch(
            config=Config('template', task='KiboCatch'),
            device=type('Dev', (), {'image': np.zeros((720, 1280, 3), dtype=np.uint8)})(),
        )
        called = []
        monkeypatch.setattr(kibo, 'ui_goto_main', lambda: None)
        monkeypatch.setattr(kibo, 'kibo_missing', lambda: 2)
        monkeypatch.setattr(kibo, 'kibo_hunt', lambda need: called.append(('hunt', need)) or 2)
        monkeypatch.setattr(
            kibo,
            'kibo_farm',
            lambda sp, **kw: called.append(('farm', sp, kw['count'], kw['method'])) or kw['count'],
        )
        monkeypatch.setattr(kibo, '_kibo_post_run', lambda caught, need, **kw: called.append(('post', caught, need)))

        # Mode='planner' with no queue falls back gracefully to codex hunt
        kibo.config.KiboCatch.Mode = 'planner'
        kibo.run()
        assert called == [('hunt', 2), ('post', 2, 2)]

        # Mode='planner' with catch_queue runs kibo_farm per queue item
        called.clear()
        monkeypatch.setattr(
            'tasks.kibo.kibo.load_planner_catch_queue',
            lambda cfg: [
                {'species': '森彩灵蝶', 'method': 'boss_only', 'count': 3, 'family': True, 'boss_id': 1001004},
            ],
        )
        kibo.run()
        assert called == [('farm', '森彩灵蝶', 3, 'boss_only'), ('post', 3, 3)]

        # Mode='farm' runs targeted farm with keyword name, numeric ID string, and legacy CN name
        delays = []
        monkeypatch.setattr(kibo.config, 'task_delay', lambda **kw: delays.append(kw))
        monkeypatch.setattr(kibo.config, 'task_call', lambda *a, **kw: None)
        for raw_species in ('KiboSpecies_500185', '500185', '森彩灵蝶'):
            called.clear()
            delays.clear()
            kibo.config.KiboCatch.Mode = 'farm'
            kibo.config.KiboCatch.FarmSpecies = raw_species
            kibo.config.KiboCatch.FarmMethod = 'boss_only'
            kibo.config.KiboCatch.FarmCount = 5
            kibo.run()
            from tasks.kibo.farm import farm_rotation
            assert called == [('farm', farm_rotation(raw_species), 5, 'boss_only')]
            # FarmCount caught in the run: done for the day
            assert delays == [{'server_update': True}]

    def test_farm_wild_spot_never_provokes_fight_when_no_kibo_seen(self, monkeypatch):
        from tasks.kibo.farm import FarmSpot

        kibo = KiboCatch(
            config=Config('template', task='KiboCatch'),
            device=type('Dev', (), {'image': np.zeros((720, 1280, 3), dtype=np.uint8)})(),
        )
        fight_called = []
        monkeypatch.setattr(kibo, 'kibo_follower_away', lambda: None)
        monkeypatch.setattr(kibo, 'kibo_look', lambda: None)
        monkeypatch.setattr(kibo, 'field_fight', lambda **kw: fight_called.append(kw) or 'clear')

        spot = FarmSpot(
            key='fight:500138:100000:503,-140',
            kind='fight',
            species=None,
            plane=100000,
            position=(503.2, -140.3),
            reborn_seconds=600,
            detail='Fight 红宝虫 (1)',
        )
        assert kibo.farm_wild_spot(spot) == 'none'
        assert fight_called == []

    def test_farm_wild_spot_box_full_and_refused_never_fights(self, monkeypatch):
        kibo = KiboCatch(
            config=Config('template', task='KiboCatch'),
            device=type('Dev', (), {'image': np.zeros((720, 1280, 3), dtype=np.uint8)})(),
        )
        fight_called = []
        monkeypatch.setattr(kibo, 'kibo_follower_away', lambda: None)
        monkeypatch.setattr(kibo, 'kibo_look', lambda: 90.0)
        monkeypatch.setattr(kibo, 'kibo_approach', lambda bearing, far=True, plate_y=None: 1)
        monkeypatch.setattr(kibo, 'field_fight', lambda **kw: fight_called.append(kw) or 'win')
        kibo.kibo_sighted = {'plate_y': 350, 'bearing': 90}
        kibo.kibo_sighted_plate = None

        spot = FarmSpot(
            key='fight:500043:100000:-301,24',
            kind='fight',
            species=None,
            plane=100000,
            position=(-300.6, 23.9),
            reborn_seconds=600,
            detail='Fight 小浮蝶 (1)',
        )

        # 'box_full' must propagate cleanly with zero attacks
        monkeypatch.setattr(kibo, 'catch', lambda **kw: 'box_full')
        assert kibo.farm_wild_spot(spot) == 'box_full'
        assert fight_called == []

        # 'refused' never starts a fight, even under attack: a special kibo may be among the attackers
        monkeypatch.setattr(kibo, 'catch', lambda **kw: 'refused')
        monkeypatch.setattr(kibo, 'is_in_fight', lambda: True)
        assert kibo.farm_wild_spot(spot) == 'refused'
        assert fight_called == []

    def test_colocated_camps_merged(self):
        auto_spots = resolve_farm_spots('森彩灵蝶', include_family=True, method='auto')
        fight_spots = [s for s in auto_spots if s.kind == 'fight']
        # Co-located multi-species butterfly camps (e.g. (-352.6, 58.4), (-652.7, -44.1)) are merged
        for i, a in enumerate(fight_spots):
            for b in fight_spots[i + 1:]:
                if a.plane == b.plane:
                    assert math.hypot(a.position[0] - b.position[0], a.position[1] - b.position[1]) > 12.0
        # Multi-spawn triple camp (-652.7, -44.1) has merged item_id >= 3
        triple = [s for s in fight_spots if abs(s.position[0] - (-652.7)) < 5 and abs(s.position[1] - (-44.1)) < 5]
        assert len(triple) == 1 and triple[0].target.item_id >= 3

    def test_butterflies_by_plate_plateless_by_sweep_and_tight_at_spot(self, monkeypatch):
        from tasks.kibo.farm import PLATELESS_SPECIES

        # The camp butterflies carry the plate icon (live 12-20)
        assert not {500043, 500044, 500045} & PLATELESS_SPECIES
        kibo = KiboCatch(
            config=Config('template', task='KiboCatch'),
            device=_FakeDev(),
        )
        catch_calls = []
        monkeypatch.setattr(kibo, 'kibo_follower_away', lambda: None)
        monkeypatch.setattr(kibo, '_kibo_spot_has_aggro_bar', lambda: False)
        monkeypatch.setattr(kibo, 'kibo_approach', lambda bearing, far=True, plate_y=None: 0)
        monkeypatch.setattr(kibo, 'catch', lambda **kw: catch_calls.append(kw) or 'caught')
        butterfly = FarmSpot(
            key='fight:500043:100000:-353,58',
            kind='fight',
            species=KiboSpecies.find(500043),
            plane=100000,
            position=(-352.6, 58.4),
            reborn_seconds=600,
            detail='Fight 小浮蝶/幻蝶 (2)',
        )
        # Tight 6m tolerance for camps (14m is NOT at-spot, unlike 18m for boss)
        kibo.minimap.plane = 100000
        kibo.minimap.position = (-352.6, 72.4)  # 14.0m away
        assert kibo.farm_is_at_spot(butterfly) is False
        kibo.minimap.position = (-352.6, 62.0)  # 3.6m away
        assert kibo.farm_is_at_spot(butterfly) is True

        # Butterfly with a plate in sight: aimed by its plate
        kibo.kibo_sighted = {'plate_y': 300, 'bearing': 10}
        kibo.kibo_sighted_plate = None
        monkeypatch.setattr(kibo, 'kibo_look', lambda: 10.0)
        assert kibo.farm_wild_spot(butterfly) == 'caught'
        assert 'use_plates' not in catch_calls[-1]

        # No plate in sight at a butterfly camp: empty, left at once without a blind sweep
        catch_calls.clear()
        monkeypatch.setattr(kibo, 'kibo_look', lambda: None)
        assert kibo.farm_wild_spot(butterfly) == 'none'
        assert catch_calls == []

        # A species without plate icons: one sweep
        plateless = FarmSpot(
            key='fight:500368:x', kind='fight', species=KiboSpecies.find(500368), plane=100000,
            position=(0., 0.), reborn_seconds=600, detail='Fight 小音浮',
        )
        assert kibo.farm_wild_spot(plateless) == 'caught'
        assert len(catch_calls) == 1 and catch_calls[0]['use_plates'] is False


class TestFarmClocksAndShiny:
    def test_first_sweep_before_second_looks(self, tmp_path):
        main = StubFarmKibo(tmp_path, wild_results=['caught', 'none', 'caught'])
        caught = main.kibo_farm(
            '小浮蝶', count=2, method='wild_only', family=False, max_wait=1200.,
            now_fn=lambda: main.now[0], sleep_fn=lambda s: main.now.__setitem__(0, main.now[0] + s),
        )
        assert caught == 2
        # Every camp not looked at since 04:00 comes before a second look at one (single-kibo camps here)
        assert len(set(main.wild_calls)) == len(main.wild_calls)

    def test_farm_state_reload_and_daily_reset(self, tmp_path):
        from tasks.kibo.farm import FarmState
        spot = FarmSpot(key='boss:1', kind='boss', species=None, plane=100000, position=(0., 0.), reborn_seconds=60)
        camp = FarmSpot(key='fight:1', kind='fight', species=None, plane=100000, position=(9., 0.),
                        reborn_seconds=600)
        now = datetime(2026, 12, 5, 12, 0, 0, tzinfo=SERVER_TZ).timestamp()
        file = ConfigFile('apc', 'kibo_farm', folder=str(tmp_path))
        state = FarmState(file, now=now)
        # Never visited today: no teleport needed
        assert not state.needs_reload(spot) and not state.needs_reload(camp)
        state.boss_cleared(spot, now)
        assert state.ready['boss:1'] == now + 60
        # Its respawn comes after the last teleport: out and back first
        assert state.needs_reload(spot)
        state.synced = now + 61
        assert not state.needs_reload(spot)
        # A kibo still there (missed) waits for no teleport
        state.wait_kibo(camp, now + 45)
        assert not state.needs_reload(camp)
        state.wait_respawn(camp, now + 600)
        assert state.needs_reload(camp)
        state.caught_today = 7
        state.save()
        again = FarmState(file, now=now + 60)
        assert again.caught_today == 7
        # The teleports of an earlier run are not known
        assert again.synced == 0. and again.needs_reload(spot)
        # 04:00 the next day clears every clock
        tomorrow = datetime(2026, 12, 6, 4, 0, 1, tzinfo=SERVER_TZ).timestamp()
        fresh = FarmState(file, now=tomorrow)
        assert fresh.ready == {} and fresh.caught_today == 0

    def test_random_camps(self):
        # 炎灼角羊 is in random camps only, once 群星的试炼·一 is done
        def spots(species, trial=None):
            return resolve_farm_spots(species, include_family=False, method='wild_only', trial=trial,
                                      walker=lambda plane, a, b: math.dist(a, b))
        assert spots('炎灼角羊', False) == []
        assert [s.key for s in spots('炎灼角羊', True)] == [s.key for s in spots('炎灼角羊')] != []
        # A camp is on the lists of both states: one place
        sheep = [s for s in spots('尾火羊') if s.position == (37.8, -393.8)]
        assert [s.target.item_id for s in sheep] == [1]

    def test_species_without_a_place(self, monkeypatch):
        from tasks.kibo.farm import farm_nowhere
        from tasks.kibo_planner.catalog import origin_log, species_origin
        wolf, fast = KiboSpecies.find('小雪狼'), KiboSpecies.find('冰速狼')
        assert farm_nowhere(wolf) and farm_nowhere([wolf, fast])
        # 汐灵偶 is in random camps only
        assert not farm_nowhere(KiboSpecies.find('汐灵偶'), include_family=False)
        assert not farm_nowhere([wolf, '小浮蝶'])
        # What the player is told
        assert species_origin(wolf) == ('egg', None, ('特殊兑换',))
        assert species_origin(fast) == ('evolve', wolf, ())
        assert species_origin(KiboSpecies.find('土灵仔')) == ('', None, ())
        assert '小雪狼' in origin_log(fast) and '特殊兑换' in origin_log(wolf)
        # Not tried again every ten minutes: the next day
        task = KiboCatch(config=Config('template', task='KiboCatch'),
                         device=ScreenshotDevice(np.zeros((720, 1280, 3), dtype=np.uint8)))
        delays = []
        monkeypatch.setattr(task.config, 'task_delay', lambda **kwargs: delays.append(kwargs))
        monkeypatch.setattr(task, 'ui_goto_main', lambda: pytest.fail('nothing to go for'))
        monkeypatch.setattr(task.config.KiboCatch, 'FarmSpecies', wolf.name)
        monkeypatch.setattr(task.config.KiboCatch, 'FarmRotation', False)
        task.kibo_farm_run()
        assert delays == [{'server_update': True}]

    def test_camp_that_is_back_at_four(self, tmp_path):
        from tasks.kibo.farm import FarmState
        from tasks.kibo.target import REBORN_DAY
        rare, plain = (FarmSpot(key=k, kind='fight', species=None, plane=100000, position=(0., 0.), reborn_seconds=s)
                       for k, s in (('fight:rare', REBORN_DAY), ('fight:plain', 600)))
        now = datetime(2026, 12, 5, 12, 0, 0, tzinfo=SERVER_TZ).timestamp()
        four = datetime(2026, 12, 6, 4, 0, 0, tzinfo=SERVER_TZ).timestamp()
        assert rare.back(now) == four and plain.back(now) == now + 600
        # Caught at 3:55, it is back five minutes later
        assert rare.back(four - 300) == four
        state = FarmState(ConfigFile('apc', 'kibo_farm', folder=str(tmp_path)), now=now)
        # Empty: looked at once more before 04:00, not every ten minutes
        state.camp_absent(rare, now)
        assert state.ready[rare.key] == now + 600
        state.camp_absent(rare, now + 700)
        assert state.ready[rare.key] == four
        for t in (now, now + 700):
            state.camp_absent(plain, t)
            assert state.ready[plain.key] == t + 600

    def test_reborn_of_the_spots(self):
        from tasks.kibo.target import REBORN_DAY
        spots = {name: resolve_farm_spots(KiboSpecies.find(name)) for name in ('星云伊欧', '绒心布里尼', '加杜')}
        # 珍迹: 5|1|4, back at 04:00
        for name in ('星云伊欧', '绒心布里尼'):
            assert [s.reborn_seconds for s in spots[name]] == [REBORN_DAY]
            assert spots[name][0].target.reborn == '5|1|4'
        # One of its camps has no rule, the others 6|600
        assert sorted({s.reborn_seconds for s in spots['加杜']}) == [600, REBORN_DAY]
        assert sum(s.reborn_seconds == REBORN_DAY for s in spots['加杜']) == 1

    def test_shiny_names_cn_jp(self):
        from tasks.kibo.shiny import is_shiny_name
        assert is_shiny_name('异色小浮蝶')
        assert is_shiny_name('星彩森彩灵蝶')
        assert is_shiny_name('異彩のハルウ')
        assert is_shiny_name('星彩のモルフォーレ')
        assert not is_shiny_name('小浮蝶')
        assert not is_shiny_name('Lv.28 浮蝶')
        assert not is_shiny_name('')

    def test_farm_stats_rate(self):
        from tasks.kibo.farm import FarmStats
        stats = FarmStats(start=0.)
        stats.caught = 12
        assert stats.per_hour(1800.) == 24.0

    def test_name_is_plain_strict(self):
        from tasks.kibo.shiny import name_is_plain
        names = ('小浮蝶', '浮蝶', '幻蝶', '森彩灵蝶', 'ハルウ')
        assert name_is_plain('小浮蝶', 22, names)
        # one glyph misread, same length and width: still the plain name
        assert name_is_plain('小浮碟', 18, names)
        # a special name: longer text, or wider glyphs, or the word itself
        assert not name_is_plain('异色小浮蝶', 40, names)
        assert not name_is_plain('色小浮蝶', 34, names)
        assert not name_is_plain('小浮蝶', 40, names)
        assert not name_is_plain('異彩のハルウ', 48, names)
        # not sure: a part read, no glyphs measured
        assert not name_is_plain('幻', 8, names)
        assert not name_is_plain('小浮蝶', 1, names)
        assert not name_is_plain('', 20, names)

    def test_reload_batch_waits_for_spots_coming_due(self, tmp_path):
        from tasks.kibo.farm import RELOAD_PATIENCE, FarmState
        a = FarmSpot(key='fight:a', kind='fight', species=None, plane=100000, position=(0., 0.), reborn_seconds=600)
        b = FarmSpot(key='fight:b', kind='fight', species=None, plane=100000, position=(9., 0.), reborn_seconds=600)
        state = FarmState(now=1000.)
        state.wait_respawn(a, 1000.)
        state.wait_respawn(b, 1030.)
        # a is due, b comes due within the patience: one teleport for both, later
        assert state.reload_batch([a, b], 1000.) == []
        assert {s.key for s in state.reload_batch([a, b], 1030.)} == {'fight:a', 'fight:b'}
        # nothing else coming: at once
        state.wait_respawn(b, 1000. + RELOAD_PATIENCE + 60)
        assert [s.key for s in state.reload_batch([a, b], 1000.)] == ['fight:a']
        # the first waited long enough
        state.wait_respawn(b, 1000. + RELOAD_PATIENCE + 1)
        assert [s.key for s in state.reload_batch([a, b], 1000. + RELOAD_PATIENCE)] == ['fight:a']

    def test_farm_rotation_butterflies_and_bats(self):
        from tasks.kibo.farm import farm_rotation
        assert farm_rotation('森彩灵蝶') == ['森彩灵蝶', 500360]
        assert farm_rotation(500043) == [500043, 500360]
        assert farm_rotation('怯影之翼') == ['怯影之翼', 500185]
        assert farm_rotation('菜鸡') == ['菜鸡']
        spots = resolve_farm_spots(farm_rotation('森彩灵蝶'), method='wild_only')
        names = {s.species.id for s in spots if s.species is not None}
        assert {500043, 500573} <= names

    def test_value_order_first_sweep_and_learned(self):
        from tasks.kibo.farm import FarmState
        a = FarmSpot(key='fight:a', kind='fight', species=None, plane=100000, position=(0., 0.), reborn_seconds=600)
        b = FarmSpot(key='fight:b', kind='fight', species=None, plane=100000, position=(50., 0.), reborn_seconds=600)
        state = FarmState(now=1000.)
        # a looked at today and empty on most visits, b not looked at since 04:00: b first, farther as it is
        state.wait_respawn(a, 900.)
        state.learned['fight:a'] = [10, 1]
        state.synced = 1000.

        def value(spot, travel):
            return state.chance(spot) / (travel + 25.)
        spot, wait = select_next_farm_spot([a, b], state.ready, 1000., current_plane=100000, current_pos=(0., 0.),
                                           value=value)
        assert spot.key == 'fight:b' and wait == 0.
        assert state.chance(b) > state.chance(a)

    def test_kill_guard_never_attacks_unsure(self, monkeypatch):
        kibo = KiboCatch(config=Config('template', task='KiboCatch'), device=_FakeDev())
        attacks = []
        monkeypatch.setattr(kibo, 'field_attack', lambda taps=3: attacks.append(taps))
        monkeypatch.setattr(kibo, 'field_tap', lambda button: attacks.append(button))
        spot = FarmSpot(key='fight:x', kind='fight', species=KiboSpecies.find(500043), plane=100000,
                        position=(0., 0.), reborn_seconds=600)
        # Not surely plain on the first frame: nothing pressed
        monkeypatch.setattr(kibo, 'farm_plates_plain', lambda names: None)
        assert kibo.farm_kill_plain(spot) == 'unsure'
        # Plain on one frame only: nothing pressed
        monkeypatch.setattr(kibo, 'special_clear_scan', lambda: True)
        monkeypatch.setattr(kibo, 'farm_kill_round', lambda: '')
        frames = [['p'], ['p'], None]
        monkeypatch.setattr(kibo, 'farm_plates_plain', lambda names: frames.pop(0))
        assert kibo.farm_kill_plain(spot) == 'unsure'
        assert attacks == []
        assert {'小浮蝶', '浮蝶', '幻蝶', '森彩灵蝶'} <= set(kibo.farm_plain_names(spot))

    def test_no_attack_by_a_late_picture(self, monkeypatch):
        """Who stands there now is not on it"""
        kibo, looks, attacks = KiboCatch(config=Config('template', task='KiboCatch'), device=_FakeDev()), [], []

        def late():
            looks.append(1)
            return len(looks) <= 5
        monkeypatch.setattr(kibo, 'is_picture_late', late)
        monkeypatch.setattr(kibo, 'field_attack', lambda taps=3: attacks.append(len(looks)))
        monkeypatch.setattr(kibo, 'field_tap', lambda button: None)
        plain = KiboPlate(icon=(620, 290), similarity=.8, level=True)
        monkeypatch.setattr(kibo, 'farm_plates_plain', lambda names: [plain])
        # The first attack ends it
        monkeypatch.setattr(kibo, 'farm_special_near', lambda: bool(attacks))
        monkeypatch.setattr('tasks.combat.enemy.enemy_bars', lambda image, near: [EnemyBar(600, 300, 60, 6)])
        monkeypatch.setattr(kibo, 'farm_kill_plates', lambda: [])
        monkeypatch.setattr(kibo, 'special_clear_scan', lambda: True)
        monkeypatch.setattr(kibo, 'farm_kill_round', lambda: '')
        spot = FarmSpot(key='fight:x', kind='fight', species=KiboSpecies.find(500043), plane=100000,
                        position=(0., 0.), reborn_seconds=600)
        assert kibo.farm_kill_plain(spot) == 'unsure'
        assert attacks == [6]

    def test_kill_only_species_whose_flash_variant_has_a_name(self, monkeypatch):
        kibo = KiboCatch(config=Config('template', task='KiboCatch'), device=_FakeDev())
        attacks = []
        monkeypatch.setattr(kibo, 'field_attack', lambda taps=3: attacks.append(taps))
        monkeypatch.setattr(kibo, 'field_tap', lambda button: attacks.append(button))
        monkeypatch.setattr(kibo, 'farm_plates_plain', lambda names: ['p'])
        monkeypatch.setattr(kibo, 'field_special_kibo', lambda: None)
        # 小岩蹄: its 闪光 variant has no name of its own, two plain reads mean nothing
        spot = FarmSpot(key='fight:x', kind='fight', species=KiboSpecies.find(500467), plane=101000,
                        position=(0., 0.), reborn_seconds=600)
        assert kibo.farm_kill_plain(spot) == 'unsure'
        assert attacks == []

    def test_stay_at_a_camp_of_several_kibo(self, tmp_path):
        main = StubFarmKibo(tmp_path, wild_results=['caught', 'caught', 'none'])
        caught = main.kibo_farm(
            '森彩灵蝶', count=2, method='wild_only', family=True, max_wait=1200.,
            now_fn=lambda: main.now[0], sleep_fn=lambda s: main.now.__setitem__(0, main.now[0] + s),
        )
        assert caught == 2
        assert main.wild_calls[0] == main.wild_calls[1]

    def test_kill_vetoed_by_special_of_the_big_map(self, monkeypatch):
        kibo = KiboCatch(config=Config('template', task='KiboCatch'), device=_FakeDev())
        attacks = []
        monkeypatch.setattr(kibo, 'field_attack', lambda taps=3: attacks.append(taps))
        monkeypatch.setattr(kibo, 'field_tap', lambda button: attacks.append(button))
        spot = FarmSpot(key='fight:x', kind='fight', species=KiboSpecies.find(500043), plane=100000,
                        position=(0., 0.), reborn_seconds=600)
        # Every plate reads plain, but a special kibo of the census is near: nothing pressed
        monkeypatch.setattr(kibo, 'farm_plates_plain', lambda names: ['p'])
        monkeypatch.setattr(kibo, 'field_special_kibo', lambda: ('special_kibo', 1., 2., 0))
        assert kibo.farm_kill_plain(spot) == 'unsure'
        assert attacks == []


class Hunt:
    """A plain 小浮蝶 before her, a second between two looks. `looks`: (plates, bars) of each in turn, the last stays"""
    PLATE = KiboPlate(icon=(640, 300), similarity=.8, level=True)
    # Its icon 11 px below the edge, a 小黑小白 beside her (live 12-28 19:17:15)
    BESIDE = KiboPlate(icon=(760, 300), similarity=.8, level=True)
    TOP = KiboPlate(icon=(479, 11), similarity=.8, scale=2.8, level=True)
    BAR = EnemyBar(600, 280, 60, 6)
    SPOT = FarmSpot(key='fight:x', kind='fight', species=KiboSpecies.find(500043), plane=100000, position=(0., 0.),
                    reborn_seconds=600)

    def __init__(self, monkeypatch, looks, scan=True, lang='cn'):
        self.now, self.done, self.looks, self.scan = 1000., [], list(looks), scan
        self.kibo = kibo = KiboCatch(config=Config('template', task='KiboCatch'), device=_FakeDev())
        self.plates, self.bars = looks[0]
        monkeypatch.setattr(kibo.device, 'screenshot', self.look)
        monkeypatch.setattr(farm_module.time, 'time', lambda: self.now)
        monkeypatch.setattr(farm_module, 'game_lang', lambda: lang)
        # Every look strikes
        monkeypatch.setattr(farm_module, 'KILL_ATTACK_INTERVAL', 0.)
        monkeypatch.setattr('tasks.kibo.plate.guard_plates', lambda image: [])
        monkeypatch.setattr('tasks.kibo.plate.guard_levels', self.levels)
        # What the looks overlook: from which second on
        self.missed, self.missed_from = [], 0.
        monkeypatch.setattr('tasks.combat.field.guard_missed', self.overlooked)
        monkeypatch.setattr('tasks.combat.field.save_frame', lambda *args, **kwargs: '')
        monkeypatch.setattr('tasks.combat.field.plate_scale', lambda image, plate: plate.scale)
        monkeypatch.setattr('tasks.combat.enemy.enemy_bars', lambda image, near: self.bars)
        # The one at the top is read as nothing, its name is cut off
        monkeypatch.setattr('tasks.kibo.shiny.plate_name', lambda image, plate: '' if plate is self.TOP else '小浮蝶')
        monkeypatch.setattr('tasks.kibo.shiny.plate_name_width', lambda image, plate: 36)
        monkeypatch.setattr('tasks.kibo.shiny.name_is_plain', lambda name, width, names: name == '小浮蝶')
        monkeypatch.setattr('tasks.kibo.shiny.plate_word', lambda image, plate: '')
        monkeypatch.setattr(kibo, 'field_special_kibo', lambda: None)
        monkeypatch.setattr(kibo, 'is_picture_late', lambda: False)
        monkeypatch.setattr(kibo, 'special_clear_scan', self.scanned)
        monkeypatch.setattr(kibo, 'look_round', self.look_round)
        self.round = LookRound(back=True)
        monkeypatch.setattr(kibo, 'field_attack', lambda taps=3: self.done.append('strike'))
        monkeypatch.setattr(kibo, 'field_tap', lambda button: self.done.append('lock'))

    def look(self):
        self.now += 1.
        if self.looks:
            self.plates, self.bars = self.looks.pop(0)
        return self.kibo.device.image

    def levels(self, image, area=(100, 40, 1180, 640), known=(), fine=False):
        return [plate for plate in self.plates if area[1] <= plate.icon[1] <= area[3]]

    def overlooked(self, image, area, known):
        assert area[1] == 0 and list(known) == self.plates
        return self.missed if self.now >= self.missed_from else []

    def look_round(self):
        self.done.append('round')
        return self.round

    def scanned(self):
        assert self.kibo._special_clear is None
        self.done.append('scan')
        return self.scan

    def kill(self):
        return self.kibo.farm_kill_plain(self.SPOT)


PLAIN, BARE, GONE = ([Hunt.PLATE], []), ([], [Hunt.BAR]), ([], [])


def test_a_plain_kibo_is_struck_until_it_is_gone(monkeypatch):
    hunt = Hunt(monkeypatch, [PLAIN] * 4 + [BARE] * 3 + [GONE] * 6)
    hunt.kibo._special_clear = before = (900., 100000, (0., 0.))
    assert hunt.kill() == 'killed' and hunt.done[:3] == ['scan', 'round', 'lock'] and hunt.done.count('strike') == 5
    # The scan was for this one alone
    assert hunt.kibo._special_clear is before


def test_a_plate_at_the_very_top_bars_the_strike_and_the_next_visit(monkeypatch):
    hunt = Hunt(monkeypatch, [([Hunt.PLATE, Hunt.TOP], [])])
    assert hunt.kill() == 'unsure' and hunt.done == []
    # Out of the picture now, and she does not wait for it: a card is right there
    hunt.plates, at = [Hunt.PLATE], hunt.now
    hunt.now += 10.
    assert hunt.kill() == 'unsure' and hunt.done == [] and hunt.now <= at + 12.
    hunt.now += 10.
    hunt.looks = [PLAIN] * 4 + [BARE] + [GONE] * 6
    assert hunt.kill() == 'killed'


def test_a_plate_not_read_on_the_look_round_bars_the_strike(monkeypatch):
    hunt = Hunt(monkeypatch, [PLAIN])
    monkeypatch.setattr('tasks.kibo.kibo.catch_plates', lambda image, unread: unread.append(Hunt.TOP) or [Hunt.PLATE])
    monkeypatch.setattr('tasks.kibo.kibo.time.time', lambda: hunt.now)
    assert hunt.kibo._kibo_plates_wanted() == [Hunt.PLATE]
    assert hunt.kill() == 'unsure' and hunt.done == []


# As the 小黑小白 of 12-29, size 3.5, right beside the camera; one of ordinary size that has another name
@pytest.mark.parametrize('plate, text, held', [
    (KiboPlate(icon=(1145, 191), similarity=.8, scale=3.5, level=True), '小浮蝶', True),
    (KiboPlate(icon=(400, 194), similarity=.8, scale=1.2, level=True), '', True),
    (KiboPlate(icon=(400, 194), similarity=.8, scale=1.2, level=True), '小浮蝶', False),
])
def test_a_plate_that_was_overlooked_only_bars_the_strike(monkeypatch, plate, text, held):
    hunt = Hunt(monkeypatch, [PLAIN] * 4 + [BARE] * 3 + [GONE] * 6)
    hunt.missed = [plate]
    monkeypatch.setattr('tasks.kibo.shiny.plate_name', lambda image, plate: text if plate in hunt.missed else '小浮蝶')
    assert hunt.kill() == ('unsure' if held else 'killed')
    assert hunt.done == ['scan', 'round'] if held else hunt.done.count('strike') == 5
    assert (hunt.kibo.kibo_unread_at == hunt.now) is held


def test_a_plate_that_was_overlooked_stops_the_bout(monkeypatch):
    hunt = Hunt(monkeypatch, [PLAIN] * 4 + [BARE] * 9)
    hunt.missed, hunt.missed_from = [Hunt.TOP], 1007.
    assert hunt.kill() == 'unsure' and hunt.done.count('strike') == 4
    assert hunt.kibo.kibo_unread_at == hunt.now == 1007.


def test_the_bar_of_a_plain_one_that_was_overlooked_is_not_struck(monkeypatch):
    # The blow hit the one beside it that only the last look found, though it reads plain
    hunt = Hunt(monkeypatch, [PLAIN, ([Hunt.PLATE], []), ([], [EnemyBar(200, 280, 60, 6)])])
    hunt.missed = [KiboPlate(icon=(240, 300), similarity=.8, level=True)]
    assert hunt.kill() == 'unsure' and hunt.done.count('strike') <= 2


@pytest.mark.parametrize('scan, lang, done', [(False, 'cn', ['scan']), (True, 'jp', [])])
def test_no_strike_without_a_scan_that_saw_nothing(monkeypatch, scan, lang, done):
    hunt = Hunt(monkeypatch, [PLAIN], scan=scan, lang=lang)
    assert hunt.kill() == 'unsure' and hunt.done == done


def test_one_of_two_plain_ones_is_struck_beside_the_other(monkeypatch):
    two, one = ([Hunt.PLATE, Hunt.BESIDE], []), ([Hunt.BESIDE], [Hunt.BAR])
    # Its bar came where its plate went. Once it is gone the other one is as good
    hunt = Hunt(monkeypatch, [two] * 4 + [one] * 3 + [([], [])] * 6)
    assert hunt.kill() == 'killed' and hunt.done.count('strike') == 5


@pytest.mark.parametrize('looks, strikes', [
    # A bar elsewhere, one that comes back after two looks without any, and one that was not there with its plate
    ([PLAIN, BARE, ([], [EnemyBar(200, 280, 60, 6)])], 3),
    ([PLAIN, BARE, GONE, BARE], 3),
    ([PLAIN, GONE, BARE], 2),
    # One that comes after another one was seen near the top, and a second bar
    ([PLAIN, BARE, ([Hunt.TOP], [Hunt.BAR])], 3),
    ([PLAIN, BARE, ([], [Hunt.BAR, EnemyBar(700, 280, 60, 6)])], 3),
    # The one that was read still has its plate: the blow hit one beside it that no look showed
    ([PLAIN, ([Hunt.PLATE], [Hunt.BAR])], 2),
    ([PLAIN, ([Hunt.PLATE], [EnemyBar(200, 280, 60, 6)])], 2),
    # The first bar is not where its plate was
    ([PLAIN, ([], [EnemyBar(200, 280, 60, 6)])], 2),
])
def test_only_the_bar_of_the_one_that_was_read(monkeypatch, looks, strikes):
    # Three looks before the lock-on, the last of them is the first of the bout
    hunt = Hunt(monkeypatch, [PLAIN] * 3 + looks)
    assert hunt.kill() == 'unsure' and hunt.done.count('strike') == strikes


OVERLOOKED = KiboPlate(icon=(400, 194), similarity=.8, scale=1.2, level=True)


@pytest.mark.parametrize('look, result, handed', [
    # Nothing to see, a plate that is not read there is only logged, and it does not hold the next visits either
    (LookRound(back=True), 'killed', []),
    (LookRound(back=True, unread=[SidePlate(180, (640, 300), 2., 'text', '')]), 'killed', []),
    # What may be a special one is a card, not a strike
    (LookRound(back=True, unread=[SidePlate(180, (640, 300), .8, 'word', '')]), 'unsure', []),
    # The word, a name, only a marker
    (LookRound(end='sign', sign=('name', SpecialNamed('SPECIAL', True, 200.))), 'missed', [('SPECIAL', 200., True)]),
    (LookRound(end='sign', sign=('name', SpecialNamed('星云伊欧', False, 20.))), 'missed', [('星云伊欧', 20., False)]),
    (LookRound(end='sign', sign=('marker', None)), 'special', ['marker']),
    # One that was left near here or is gone: no hand-over, no search from nothing
    (LookRound(end='near', back=True), 'unsure', []),
    # A slow computer: as without the look, but for a sign
    (LookRound(end='time', back=True), 'killed', []), (LookRound(end='time'), 'unsure', []),
    (LookRound(end='time', back=True, unread=[SidePlate(90, (640, 300), .8, 'word', '')]), 'unsure', []),
    # Cut short, something fights, the view is not known to look to the front again
    (LookRound(end='turn', back=True), 'unsure', []),
    (LookRound(end='fight'), 'unsure', []), (LookRound(), 'unsure', [])])
def test_the_look_behind_her(monkeypatch, look, result, handed):
    hunt, calls = Hunt(monkeypatch, [PLAIN] * 4 + [BARE] * 3 + [GONE] * 6), []
    hunt.round, kibo = look, hunt.kibo
    kibo.is_special_hidden = lambda: False
    kibo.farm_special_spot = lambda name, bearing, word: calls.append((name, bearing, word)) or 'missed'
    kibo.handle_special_marker, kibo.kibo_lock_off = lambda: calls.append('marker'), lambda: True
    assert hunt.kill() == result and calls == handed
    if result != 'killed':
        assert hunt.done == ['scan', 'round']
    assert not kibo.kibo_unread_at and kibo._farm_round is (None if result == 'killed' else look)


def test_no_card_beside_a_name_that_was_read_as_special_once(monkeypatch):
    hunt = Hunt(monkeypatch, [PLAIN])
    hunt.missed = [OVERLOOKED]
    monkeypatch.setattr('tasks.kibo.shiny.plate_name',
                        lambda image, plate: '异色小浮蝶' if plate in hunt.missed else '小浮蝶')
    monkeypatch.setattr('tasks.combat.field.plate_word', lambda image, plate: '')
    monkeypatch.setattr('tasks.combat.field.plate_ordinary', lambda image, plate: ('小浮蝶', ''))
    hunt.kibo.minimap.update = lambda image, rotation: SimpleNamespace(camera=90.)
    assert hunt.kill() == 'special' and hunt.done == ['scan', 'round']


@pytest.mark.parametrize('since, strikes', [(0., 0), (1005., 2)])
@pytest.mark.parametrize('text, word, handed', [
    ('小浮蝶', 'special', ('SPECIAL', True)), ('星云伊欧', 'special', ('SPECIAL', True)),
    ('星云伊欧', '', ('星云伊欧', False)), ('异色小浮蝶', '', ('异色小浮蝶', False)),
    ('', 'special', ('SPECIAL', True)),
    # Something is written there that is not read, or a name of no kibo here: a hold, and nobody is called
    ('小浮蝶', 'word', None), ('小浮', '', None)])
def test_an_overlooked_special_one_is_what_the_visit_is_about(monkeypatch, text, word, handed, since, strikes):
    hunt, calls = Hunt(monkeypatch, [PLAIN]), []
    hunt.missed, hunt.missed_from = [OVERLOOKED], since
    monkeypatch.setattr('tasks.kibo.shiny.plate_name', lambda image, plate: text if plate in hunt.missed else '小浮蝶')
    for module in ('tasks.kibo.shiny', 'tasks.combat.field'):
        monkeypatch.setattr(f'{module}.plate_word', lambda image, plate: word if plate in hunt.missed else '')
    monkeypatch.setattr('tasks.combat.field.plate_ordinary', lambda image, plate: (text, 'special'))
    kibo = hunt.kibo
    kibo.minimap.update = lambda image, rotation: SimpleNamespace(camera=90.)
    kibo.is_special_hidden = lambda: False
    kibo.farm_special_spot = lambda name, bearing, word: calls.append((name, word)) or 'missed'
    # The view is free by then
    kibo.kibo_lock_off = lambda: calls.append('lock off')
    kibo.minimap.plane, kibo.minimap.position, gone = 100000, (0., 0.), []
    kibo.special_plate_gone = lambda plane, place: gone.append((plane, place))
    # No card at the plain one beside it
    kibo.farm_special_look, kibo.kibo_follower_away = lambda plane: None, lambda: None
    kibo.kibo_look, kibo.kibo_approach = lambda above: 10., lambda bearing, **kw: 0
    kibo.farm_wild_spot = lambda spot, **kw: 'card'
    assert kibo.farm_hunt_spot(hunt.SPOT) == ('missed' if handed else 'card')
    assert calls == (['lock off', handed] if handed else []) and hunt.done.count('strike') == strikes
    assert (kibo._field_special_at > 0) is bool(handed)
    # Gone, not caught: its plate starts no other search. A 珍迹 one has a list of its own
    assert gone == ([(100000, (0., 0.))] if handed and handed[0] != '星云伊欧' else [])


@pytest.mark.parametrize('name, missing, done', [
    # Never caught: a card, its respawn as a special one is worth less than the codex
    ('小浮蝶', {500043}, 'caught'),
    ('小浮蝶', set(), 'killed'),
    # With the icon, no name read
    (None, {500043}, 'killed')])
def test_hunt_catches_what_the_codex_lacks(monkeypatch, name, missing, done):
    task = KiboCatch(config=Config('template', task='KiboCatch'),
                     device=ScreenshotDevice(np.zeros((720, 1280, 3), dtype=np.uint8)))
    spot = FarmSpot(key='fight:1', kind='fight', species=KiboSpecies.find('小浮蝶'), plane=100000, position=(0., 0.))

    def look(above):
        # A fight does not reach what flies above her
        assert not above
        task.kibo_sighted = {'plate_y': 300, 'bearing': 10}
        task.kibo_sighted_plate = KiboPlate(icon=(640, 300), similarity=.8, level=name is not None, name=name)
        return 10.

    for attr, value in (('farm_special_look', lambda plane: None), ('kibo_follower_away', lambda: None),
                        ('kibo_look', look), ('kibo_approach', lambda bearing, **kw: 0),
                        ('kibo_codex_missing', lambda: missing), ('farm_kill_plain', lambda spot: 'killed'),
                        ('farm_wild_spot', lambda spot, **kw: 'caught')):
        monkeypatch.setattr(task, attr, value)
    assert task.farm_hunt_spot(spot) == done
