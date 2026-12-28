"""
Star-link mode that does not open. collection/kibo/shut_*.webp: two of these, recorded by the special-kibo tool on 12-25
at 10:43 (`bat`) and 05:24 (`elite`), before the button was tapped and 9 s later; `calm` 80 s and a teleport after the
first one, where the mode opened.
"""
import cv2
import pytest

from module.config.config import Config
from tasks.combat.field import SHUT_STEP_RUN, SHUT_STEP_TURNS
from tasks.kibo.catch import KiboCatchUI
from tasks.kibo.kibo import KiboCatch
from tasks.kibo.shut import FIGHT, KEEP_FRAMES, RIDING, UNSEEN, StarlinkShut
from tasks.kibo.stand import is_step_free
from tasks.map.minimap.minimap import MinimapResult


def frame(name):
    return cv2.cvtColor(cv2.imread(f'collection/kibo/shut_{name}.webp'), cv2.COLOR_BGR2RGB)


class Device:
    image = None

    def stuck_record_add(self, button):
        pass

    def screenshot(self):
        return self.image


@pytest.fixture
def main():
    return KiboCatch(config=Config('template', task='KiboCatch'), device=Device())


@pytest.fixture
def kept(monkeypatch):
    kept = []
    monkeypatch.setattr('tasks.kibo.shut.save_frame',
                        lambda image, folder, name, **kwargs: kept.append((image, folder, name)) or name)
    return kept


@pytest.mark.parametrize('names, reason, signs', [
    # The bats are hardly in sight 9 s later, and her HP went from 44 % to 38 %
    (['bat_before'] + ['bat_after'] * 5, FIGHT, {'HP bars': 1}),
    (['elite_before'] + ['elite_after'] * 5, FIGHT, {'HP bars': 6}),
    (['calm'] * 6, UNSEEN, {}),
])
def test_what_holds_her(main, names, reason, signs):
    shut, frames = StarlinkShut(), {name: frame(name) for name in names}
    for name in names * 2:
        main.device.image = frames[name].copy()
        main.starlink_shut_look(shut)
    assert shut.reason == reason
    assert shut.signs == {sign: count * 2 for sign, count in signs.items()}
    # An effect over the bar on the one frame of the elite before
    assert len(shut.hp) >= 10 and shut.frames == 12


def test_hp_that_goes_down():
    shut = StarlinkShut()
    # An effect over the bar on one frame, and a member that heals
    for hp in (0.8, 0.1, 0.8, 0.8, 0.8, 0.2, 0.8):
        shut.look('image', hp=hp)
    assert shut.hp_lost == 0. and shut.reason == UNSEEN
    shut = StarlinkShut()
    for hp in (0.44, 0.44, 0.44, 0.42, 0.39, 0.38, 0.38):
        shut.look('image', hp=hp)
    assert shut.reason == FIGHT and str(shut) == 'fight, HP 44% to 38%'
    assert StarlinkShut().reason == UNSEEN and StarlinkShut().keep() == ''


def test_a_sign_on_one_frame_is_none():
    shut = StarlinkShut()
    shut.look('first')
    shut.look('bar', ['HP bars'])
    shut.look('last')
    assert shut.reason == UNSEEN and shut.image == 'bar'
    for _ in range(2):
        shut.look('ride', [RIDING])
    assert shut.reason == RIDING
    shut.look('bar', ['HP bars'])
    assert shut.reason == FIGHT
    assert str(shut) == 'fight, HP bars on 2 of 6 frames, riding on 2 of 6 frames'


def test_a_frame_of_each_is_kept(main, kept):
    main.device.image = image = frame('elite_after')
    for _ in range(KEEP_FRAMES + 3):
        shut = StarlinkShut()
        for _ in range(2):
            main.starlink_shut_look(shut)
        main.starlink_shut_keep(shut)
        assert main.starlink_shut is shut
    assert len(kept) == KEEP_FRAMES
    assert kept[0][0] is image and kept[0][1:] == ('bug', 'starlink_shut_fight')


def test_a_task_without_a_fight_of_its_own():
    # A minigame that catches: bars and the mount are told, HP is not
    ui = KiboCatchUI(config=Config('template', task='KiboCatch'), device=Device())
    ui.device.image = frame('elite_after')
    shut = StarlinkShut()
    ui.starlink_shut_look(shut)
    assert shut.signs == {'HP bars': 1} and shut.hp == []


@pytest.mark.parametrize('result, names, held', [
    ('refused', ['elite_after'] * 2, FIGHT),
    ('refused', ['calm'] * 2, UNSEEN),
    ('refused', [], UNSEEN),
    ('none', ['elite_after'] * 2, ''),
    ('caught', [], ''),
])
def test_held_until_a_teleport(main, monkeypatch, result, names, held):
    main.world_held = 'an older one'
    main.device.image = frame(names[0] if names else 'calm')
    if names:
        main.starlink_shut = StarlinkShut()
        for _ in names:
            main.starlink_shut_look(main.starlink_shut)
    main.kibo_held(result)
    assert main.world_held == held
    arrived = iter([False, True])
    monkeypatch.setattr('tasks.map.bigmap.bigmap.BigMap.teleport', lambda self, teleport: next(arrived))
    # One that failed leaves her where she is
    assert not main.teleport('landing') and main.world_held == held
    assert main.teleport('landing') and main.world_held == ''


def test_not_away_from_a_special_kibo(main):
    # The farm and the collection as well, they do not fight back
    main.world_held, main.is_special_here = 'an older one', lambda: True
    main.kibo_held('refused')
    assert main.world_held == ''


def test_on_a_mount_she_gets_off(main):
    main.starlink_shut = StarlinkShut()
    for _ in range(2):
        main.starlink_shut.look('image', [RIDING])
    calls = []
    main.ensure_on_foot = lambda: calls.append('off')
    main.kibo_held('refused')
    assert calls == ['off'] and main.world_held == ''


class Tapped(KiboCatchUI):
    """The world HUD with a clock: the star-link button counts only in the `heard` try, from 0"""

    def __init__(self, now, heard):
        super().__init__(config=Config('template', task='KiboCatch'), device=Device())
        self.device.image = frame('calm')
        self.device.click = lambda button: None
        self.now = now
        self.heard = heard
        self.did = []

    def loop(self, skip_first=True, timeout=None):
        for _ in range(300):
            self.now[0] += .3
            yield self.device.image
        raise AssertionError('No end')

    def is_in_main(self):
        return self.did.count('tap') <= self.heard

    def is_in_starlink(self, interval=0):
        return not self.is_in_main()

    def handle_starlink_enter(self, **kwargs):
        tapped = super().handle_starlink_enter(**kwargs)
        if tapped:
            self.did.append('tap')
        return tapped

    def starlink_shut_step(self, sure=False):
        self.did.append('sure step' if sure else 'step')
        self.now[0] += .8
        return True

    def is_kibo_box_full_toast(self):
        return False

    def starlink_card_set(self, *args, **kwargs):
        # Open: that is all these tests are about
        raise EOFError


def tapped(monkeypatch, heard, **kwargs):
    now = [1000.]
    monkeypatch.setattr('time.perf_counter', lambda: now[0])
    main = Tapped(now, heard)
    try:
        result = main.catch(card='blue', **kwargs)
    except EOFError:
        result = 'open'
    return result, main.did


def test_a_step_before_the_next_tap(monkeypatch, kept):
    assert tapped(monkeypatch, 0) == ('open', ['tap']) and not kept
    assert tapped(monkeypatch, 1) == ('open', ['tap', 'step', 'tap'])
    assert [name for _, _, name in kept] == ['starlink_ignored']


def test_refused_after_four_taps(monkeypatch, kept):
    result, did = tapped(monkeypatch, 9)
    assert result == 'refused' and did[:7] == ['tap', 'step'] * 3 + ['tap'] and did.count('tap') == 4
    assert kept[-1][2] == 'starlink_shut_unseen'


def test_a_step_at_a_weakened_boss(monkeypatch, kept):
    # Live 12-28 09:53: 羊面悍狼 at 27 % hit her, three taps went unheard and it was given up
    assert tapped(monkeypatch, 1, boss=True) == ('open', ['tap', 'sure step', 'tap'])
    result, did = tapped(monkeypatch, 9, boss=True)
    assert result == 'refused' and did[:7] == ['tap', 'sure step'] * 3 + ['tap'] and did.count('tap') == 4


@pytest.mark.parametrize('kwargs', [{'keep_room': False}, {'shut_step': False}])
def test_no_step_at_a_special_boss(monkeypatch, kept, kwargs):
    result, did = tapped(monkeypatch, 9, boss=True, **kwargs)
    assert result == 'refused' and did == ['tap'] * 3


def test_no_step_on_a_mount(monkeypatch, kept):
    monkeypatch.setattr(Tapped, 'starlink_shut_signs', lambda self: [RIDING])
    result, did = tapped(monkeypatch, 9)
    assert result == 'refused' and set(did) == {'tap'}


def test_the_step_is_back_from_the_kibo(main):
    holds = []
    main.joystick_hold = lambda dx, dy, duration: holds.append((round(dx), dy > 0, duration))
    # Where she stands is not known: straight back
    assert main.starlink_shut_step() and holds == [(0, True, SHUT_STEP_RUN)]
    # At a boss she stays then
    assert not main.starlink_shut_step(sure=True) and len(holds) == 1


def test_the_step_on_the_real_ground(main, monkeypatch):
    # The tracker, the joystick and the walk grid as they are. The view is the one on the minimap, 20 degrees, not that
    # of the walk there, and all ways that are tried go by it
    holds, asked = [], []
    main.joystick_hold = lambda dx, dy, duration: holds.append(duration)
    monkeypatch.setattr('tasks.kibo.stand.is_step_free', lambda walk, here, bearing: asked.append(
        (bearing - 20.2) % 360) or is_step_free(walk, here, bearing))
    picture = cv2.cvtColor(cv2.imread('collection/map/minimap/cone_flip_12054_before.webp'), cv2.COLOR_BGR2RGB)
    main.device.image = picture
    main.minimap.set_plane(100000, position=(-4.7, -515.11), radius=20.)
    main.joystick.camera = 173.
    assert main.starlink_shut_step(sure=True) and holds == [SHUT_STEP_RUN]
    assert abs(main.joystick.camera - 20.2) <= 5
    assert all(min(abs(way - turn) for turn in SHUT_STEP_TURNS) <= 5 for way in asked) and asked


def test_no_step_at_a_boss_without_the_view(main, monkeypatch):
    # The place is read and the view is not: back may be anywhere. The log tells it from ground that is not free
    holds, lines = [], []
    monkeypatch.setattr('tasks.combat.field.logger.info', lines.append)
    main.joystick_hold = lambda dx, dy, duration: holds.append(duration)
    main.minimap.set_plane(101000)
    main.minimap.position, main.joystick.camera = (656.1, 871.8), 173.
    monkeypatch.setattr(main.minimap, 'update', lambda image, rotation=True: MinimapResult(position=(656.1, 871.8)))
    assert not main.starlink_shut_step(sure=True) and not holds
    assert lines[-1:] == ['No step back, the place or the view is not read']
    # The same place with its view
    monkeypatch.setattr(main.minimap, 'update',
                        lambda image, rotation=True: MinimapResult(position=(656.1, 871.8), camera=173.))
    assert main.starlink_shut_step(sure=True) and holds == [SHUT_STEP_RUN]
