"""「本日剩余挑战次数」 on the panel of a boss: how it is read, and how the own count takes it over"""
from datetime import datetime

import cv2
import pytest
from alasio.base.image.imfile import image_load
from alasio.ext import env

from assets.map.bigmap.asset import BIGMAP_DETAIL_CHECK
from module.base.server_day import SERVER_TZ
from module.config.config import Config
from module.config.config_file import ConfigFile
from tasks.combat import boss_count
from tasks.combat.boss_count import BOSS_DAILY_LIMIT, BossCountMixin, BossUsedUp
from tasks.kibo.farm import BossDailyRecord
from tasks.map.bigmap.bigmap import BigMap
from tasks.map.keywords import Teleport
from tasks.world.keywords import WorldBoss
from tests.sim import SimDevice

# 巨刺凶鸟, the panel in the frame, 森彩灵蝶 and 铁鬃霸主
BIRD, BUTTERFLY, BOAR = (WorldBoss.instances[i] for i in (1001001, 1001004, 1001002))
NOON = datetime(2026, 12, 25, 12, tzinfo=SERVER_TZ).timestamp()
RESET = datetime(2026, 12, 26, 4, tzinfo=SERVER_TZ).timestamp()
# The number on the frame, and a piece of the paper next to it
NUMBER = (1168, 390, 1206, 414)
PAPER = (1108, 390, 1146, 414)


def frame(name):
    return image_load(env.PROJECT_ROOT / f'collection/map/bigmap/{name}.webp')


def counted(text):
    """The panel with another number"""
    image = frame('boss_panel')
    image[NUMBER[1]:NUMBER[3], NUMBER[0]:NUMBER[2]] = image[PAPER[1]:PAPER[3], PAPER[0]:PAPER[2]]
    cv2.putText(image, text, (1171, 410), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (92, 88, 84), 2, cv2.LINE_AA)
    return image


def one_row():
    """A boss with one row of first clear rewards: what stands below the rewards moves up by a row"""
    image = frame('boss_panel')
    image[274:530, 892:1256] = image[368:624, 892:1256].copy()
    return image


def away(image):
    """A boss until its respawn: the seconds have a row under its name, the rest stands 28 px lower"""
    image = image.copy()
    image[108:658, 870:1280] = image[80:630, 870:1280].copy()
    image[80:108, 870:1280] = image[79, 870:1280]
    return image


class MapDevice(SimDevice):
    """The big map, `panel` opens with the tap on the icon"""

    def __init__(self, panel, clock=None):
        self.map, self.panel, self.opened = frame('open'), panel, False
        super().__init__(clock)

    def render(self):
        return self.panel if self.opened else self.map

    def on_click(self, button):
        self.opened = True


class Travel(BigMap):
    walks = 0

    def route_walk(self, via, stop, threshold=None, height=None):
        self.walks += 1
        return 'arrive'


class Map(BossCountMixin, Travel):
    plane_set = True
    point = (640., 360.)

    def __init__(self, panel):
        super().__init__(config=Config('template', task='KiboCatch'), device=MapDevice(panel))
        self.calls = []

    def bigmap_plane_set(self, plane):
        self.calls.append(('plane', getattr(plane, 'id', plane)))
        return self.plane_set.pop(0) if isinstance(self.plane_set, list) else self.plane_set

    def bigmap_goto(self, position, prior=None, allow_zoom_out=True, **kwargs):
        # As far as the teleport to a simple node goes
        assert not allow_zoom_out and kwargs == {'drags': 16}
        self.calls.append(('goto', position, prior and prior.centre))
        return self.point

    def bigmap_detail_close(self):
        self.calls.append(('close',))
        self.device.opened = False

    def ui_goto_main(self):
        self.calls.append(('main',))
        self.device.opened = False


@pytest.fixture(autouse=True)
def kept(monkeypatch):
    frames = []
    monkeypatch.setattr(boss_count, 'save_frame', lambda image, folder, name: frames.append(name) or 'frame.png')
    # Seconds and pictures: on a busy computer one read alone takes longer
    monkeypatch.setattr(boss_count, 'PANEL_WAIT', (1., 12))
    return frames


@pytest.fixture
def record(tmp_path):
    return BossDailyRecord(ConfigFile('apc', 'boss_daily', folder=str(tmp_path)), now=NOON)


def asked(*reads):
    """The panels say `reads`, one after the other; `looks` are the bosses looked at"""
    main = Map(frame('boss_panel'))
    main.looks = []
    reads = list(reads)

    def look(boss, prior=None):
        main.looks.append((boss.id, prior and prior.centre))
        return reads.pop(0)

    main.boss_count_look = look
    return main


class TestPanel:
    @pytest.mark.parametrize('image, left', [
        (frame('boss_panel'), 5), (one_row(), 5), (counted('0/5'), 0), (counted('3/5'), 3),
        (away(frame('boss_panel')), 5), (away(counted('4/5')), 4),
        # Not a number of this counter: another limit, more left than there are
        (counted('4/8'), None), (counted('7/5'), None), (counted(''), None),
    ])
    def test_number(self, image, left):
        main = Map(image)
        main.device.set_image(image)
        assert main.boss_count_number() == left

    @pytest.mark.parametrize('name', ['detail', 'detail_cross', 'detail_locked', 'detail_emulator', 'mark', 'open'])
    def test_other_panels(self, name):
        main = Map(frame(name))
        main.device.set_image(main.device.panel)
        assert main.boss_count_number() is None

    @pytest.mark.parametrize('boss, left', [(BIRD, 5), (BUTTERFLY, None), (BOAR, None)])
    def test_panel_of_another_boss(self, boss, left):
        # A marker over the icon, or the map moved
        main = Map(frame('boss_panel'))
        main.device.opened = True
        assert main.boss_count_panel(boss) == left


class TestLook:
    def test_one_tap_on_the_icon(self, kept):
        main = Map(frame('boss_panel'))
        assert main.boss_count_read(BIRD) == 5
        assert main.calls == [('plane', BIRD.plane_id), ('goto', BIRD.position, None), ('main',)]
        # The icon and nothing else: no 传送, no 追踪
        assert [str(b) for b in main.device.clicks] == ['BIGMAP_BOSS']
        assert 'BIGMAP_BOSS' in main.device.records_removed
        assert not kept

    def test_a_boss_that_is_away(self, kept):
        # The first look after a kill, live 12-25: the panel was open, and not taken for one
        main = Map(away(counted('4/5')))
        main.device.set_image(main.device.panel)
        assert not main.appear(BIGMAP_DETAIL_CHECK)
        assert main.boss_count_read(BIRD) == 4
        assert main.calls[-1] == ('main',) and not kept

    @pytest.mark.parametrize('name, frames', [('mark', 0), ('open', 0), ('detail', 1)])
    def test_no_panel_of_the_boss(self, kept, name, frames):
        # Not drawn on the map, a tap without a panel, the panel of a teleport: only the last one is worth a picture
        main = Map(frame(name))
        assert main.boss_count_read(BIRD) is None
        assert main.calls[-1] == ('main',) and len(main.device.clicks) == 1
        assert len(kept) == frames

    @pytest.mark.parametrize('plane_set, point', [(False, (640., 360.)), (None, (640., 360.)), (True, None)])
    def test_no_way_to_the_boss_on_the_map(self, plane_set, point):
        main = Map(frame('boss_panel'))
        main.plane_set, main.point = plane_set, point
        assert main.boss_count_read(BIRD) is None
        assert not main.device.clicks and main.calls[-1] == ('main',)

    def test_a_number_seen_once_does_not_count(self, monkeypatch):
        main = Map(frame('boss_panel'))
        reads = [None, 0, 5, None, 5, 5]
        monkeypatch.setattr(main, 'boss_count_number', lambda: reads.pop(0))
        assert main.boss_count_read(BIRD) == 5
        assert not reads


class TestOwnCount:
    @pytest.mark.parametrize('own, read', [(0, 0), (0, 3), (0, 5), (2, 4), (2, 3), (4, 0), (5, 1)])
    def test_the_game_wins(self, tmp_path, record, own, read):
        record.add(BIRD.id, own, now=NOON)
        assert asked(read).boss_left_today(BIRD, record, now=NOON) == read
        assert record.remaining(BIRD.id, now=NOON) == read
        if own != BOSS_DAILY_LIMIT - read:
            saved = BossDailyRecord(ConfigFile('apc', 'boss_daily', folder=str(tmp_path)), now=NOON)
            assert saved.remaining(BIRD.id, now=NOON) == read

    def test_one_look_in_a_run(self, record):
        main = asked(4, 0)
        assert main.boss_left_today(BIRD, record, now=NOON) == 4
        for left in (3, 2, 1, 0):
            record.add(BIRD.id, now=NOON)
            assert main.boss_left_today(BIRD, record, now=NOON) == left
        assert len(main.looks) == 1
        # Our own kills say it is used up: the game has the last word
        main.boss_count_forget(BIRD)
        assert main.boss_left_today(BIRD, record, now=NOON) == 0
        assert len(main.looks) == 2
        assert not BossCountMixin._boss_count_known

    @pytest.mark.parametrize('first, kills, second', [(None, 1, 5), (5, 5, 5), (3, 3, 3), (3, 1, 4)])
    def test_a_number_that_does_not_go_down(self, record, first, kills, second):
        # Beaten since, and the panel says the same: our own count stays, the farm still ends after its fights
        main = asked(*[n for n in (first, second) if n is not None])
        if first is not None:
            assert main.boss_left_today(BIRD, record, now=NOON) == first
        own = (first or BOSS_DAILY_LIMIT) - kills
        record.add(BIRD.id, kills, now=NOON)
        main.boss_count_forget(BIRD)
        assert main.boss_left_today(BIRD, record, now=NOON) == own
        assert record.remaining(BIRD.id, now=NOON) == own
        # Not asked again in this run
        main.boss_count_forget(BIRD)
        assert main.boss_left_today(BIRD, record, now=NOON) == own

    def test_not_readable(self, record):
        record.add(BIRD.id, 2, now=NOON)
        main = asked(None, 1)
        assert main.boss_left_today(BIRD, record, now=NOON) == 3
        # Not once more in this run, another boss is still looked at
        main.boss_count_forget(BIRD)
        assert main.boss_left_today(BIRD, record, now=NOON) == 3
        assert main.boss_left_today(BUTTERFLY, record, now=NOON) == 1
        assert [boss for boss, _ in main.looks] == [BIRD.id, BUTTERFLY.id]
        assert record.counts == {BIRD.id: 2, BUTTERFLY.id: 4}

    def test_the_day_of_the_look(self, record):
        # Read at 03:59, saved after 04:00: the 0 of yesterday says nothing about today
        assert asked(0).boss_left_today(BIRD, record, now=RESET - 60) == 0
        assert record.remaining(BIRD.id, now=RESET + 1) == BOSS_DAILY_LIMIT

    def test_a_clock_that_is_ahead(self, record):
        # 04:00 on this computer, the game may still show the count of yesterday
        main = asked(0)
        assert main.boss_left_today(BIRD, record, now=RESET + 60) == BOSS_DAILY_LIMIT
        assert not main.looks
        assert main.boss_left_today(BIRD, record, now=RESET + 660) == 0


class TestOnTheWay:
    """In the opening of the big map for the teleport"""
    NODE = next(t for t in Teleport.instances.values() if t.plane_id == BIRD.plane_id and t.landing)
    ELSEWHERE = next(t for t in Teleport.instances.values() if t.plane_id not in (BIRD.plane_id, 0) and t.landing)

    def way(self, main, record, *bosses):
        return main.boss_count_on_way(bosses, lambda: record, now_fn=lambda: NOON)

    def test_no_opening_of_its_own(self, record, monkeypatch):
        # Through the real teleport: one opening, the panel is closed, the node is looked for from the boss on
        main = Map(frame('boss_panel'))
        monkeypatch.setattr(main, 'bigmap_zoom_changed', lambda: False)
        nodes = []
        monkeypatch.setattr(main, '_teleport_select', lambda teleport, prior=None: nodes.append(prior))
        with self.way(main, record, BIRD):
            main._teleport_state(self.NODE)
        assert main.calls == [('plane', BIRD.plane_id), ('goto', BIRD.position, None), ('close',)]
        assert nodes[0].centre == pytest.approx(BIRD.position, abs=1.)
        # Known now, the next teleport is one as always
        with self.way(main, record, BIRD):
            main._teleport_state(self.NODE)
        assert main.calls[3:] == [('plane', BIRD.plane_id)] and nodes[1] is None

    def test_a_boss_that_is_away(self, record):
        # Its panel is no page the way back to the map knows: opened anew, with the number kept
        main = Map(away(counted('4/5')))
        with self.way(main, record, BIRD):
            assert main.bigmap_on_teleport(self.NODE) is None
        assert main.calls == [('goto', BIRD.position, None), ('main',), ('plane', BIRD.plane_id)]
        assert record.remaining(BIRD.id, now=NOON) == 4
        # None left
        main = Map(away(counted('0/5')))
        with pytest.raises(BossUsedUp), self.way(main, record, BIRD):
            main.bigmap_on_teleport(self.NODE)
        assert main.calls[-1] == ('main',) and record.remaining(BIRD.id, now=NOON) == 0

    def test_nothing_left_ends_the_way(self, record):
        main = asked(0)
        with pytest.raises(BossUsedUp), self.way(main, record, BIRD):
            main.bigmap_on_teleport(self.NODE)
        assert main.calls[-1] == ('main',) and record.remaining(BIRD.id, now=NOON) == 0
        # The way is over, no teleport after it is one to look on
        assert main.bigmap_on_teleport(self.NODE) is None and len(main.looks) == 1

    def test_not_readable(self, record):
        # The map may look anywhere: opened anew, and the teleport goes on as without a look
        main = asked(None)
        with self.way(main, record, BIRD):
            assert main.bigmap_on_teleport(self.NODE) is None
        assert main.calls == [('main',), ('plane', BIRD.plane_id)]

    @pytest.mark.parametrize('zoomed', [False, True])
    @pytest.mark.parametrize('again, found', [([True], True), ([None, True], True), ([None, None], None),
                                              ([False, False], None)])
    def test_the_map_does_not_open_again(self, record, monkeypatch, zoomed, again, found):
        # After an unreadable look, or at a changed zoom: tried twice, and never held against the teleport, two misses
        # would lock it
        main = asked(None)
        main.teleport_missing, main.teleport_locked = {}, set()
        monkeypatch.setattr(main, 'bigmap_zoom_changed', lambda: zoomed)
        monkeypatch.setattr(main, '_teleport_select', lambda teleport, prior=None: True)
        monkeypatch.setattr(main, 'teleport_unlocked', lambda: True)
        for _ in range(2):
            main.plane_set = [True, *again]
            with self.way(main, record, *([] if zoomed else [BIRD])):
                assert main._teleport_state(self.NODE) is found
            assert not main.plane_set
            assert not main.teleport_missing and not main.teleport_locked
            main._boss_count_unread, main.boss_count_look = frozenset(), lambda boss, prior=None: None

    def test_two_on_one_leg(self, record):
        main = asked(3, 0)
        with pytest.raises(BossUsedUp), self.way(main, record, BIRD, BUTTERFLY):
            main.bigmap_on_teleport(self.NODE)
        (first, start), (second, onward) = main.looks
        assert (first, start, second) == (BIRD.id, None, BUTTERFLY.id)
        assert onward == pytest.approx(BIRD.position, abs=1.)
        assert [record.remaining(b.id, now=NOON) for b in (BIRD, BUTTERFLY)] == [3, 0]

    def test_only_the_teleport_of_the_way(self, record):
        main = asked()
        # Another map
        with self.way(main, record, BIRD):
            assert main.bigmap_on_teleport(self.ELSEWHERE) is None
        # On foot, then a teleport out of a fight or to a special kibo
        with self.way(main, record, BIRD):
            assert main.route_walk([], None) == 'arrive'
            assert main.bigmap_on_teleport(self.NODE) is None
        # No way at all
        assert main.bigmap_on_teleport(self.NODE) is None
        assert not main.looks and main.walks == 1


def test_every_task_looks_on_its_way():
    from tasks.combat.field import FieldWorldGuard
    from tasks.combat.world_fight import WorldFight
    from tasks.kibo.kibo import KiboCatch
    from tasks.map.world.world import World
    from tasks.particle.farm import ParticleFarm
    for task in (KiboCatch, WorldFight, ParticleFarm):
        order = task.__mro__
        assert order.index(BossCountMixin) < order.index(FieldWorldGuard) < order.index(World)
        assert task.bigmap_on_teleport is BossCountMixin.bigmap_on_teleport
