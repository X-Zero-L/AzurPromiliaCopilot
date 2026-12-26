"""
Setting Scenes: the scenes of a quest skipped, or played with the game's AUTO.

AUTO on is one frame of JP, else it is drawn here as the client's own page has it: the same button in the gold of SKIP.
"""
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from alasio.base.exception import GameStuckError
from alasio.base.image.imfile import image_load
from alasio.ext import env
from alasio.testing.screenshot import image

from assets.story.asset import STORY_AUTO, STORY_NEXT, STORY_SKIP
from module.base.button import ClickButton, get_button
from module.base.lang import set_game_lang
from module.config.config import Config
from tasks.base.ui import UI
from tasks.map.keywords import MapPlane
from tasks.story import story
from tasks.story.event_story import EventQuest
from tasks.story.keywords import QuestTarget
from tasks.story.scene import is_auto_on, label_gold
from tasks.story.side_story import SideQuest
from tasks.story.story import StoryQuest, StoryScene, StorySceneStuck
from tasks.story.tracker import QuestState
from tests.sim import SimDevice

AUTO = (slice(20, 60), slice(1029, 1135))
SKIP = (slice(20, 60), slice(1149, 1256))
ARROW = (slice(650, 700), slice(615, 665))
# White lettering times this is that of SKIP: (1, .92, .685) of the client's page
GOLD = np.array([1., .92, .685])


def frame(name):
    return image_load(f'{env.PROJECT_ROOT}/collection/{name}.webp')


@pytest.fixture
def jp():
    set_game_lang('jp')
    yield
    set_game_lang('cn')


def auto_on(picture):
    picture = picture.copy()
    picture[AUTO] = (picture[AUTO] * GOLD).astype(np.uint8)
    return picture


class TestAutoButton:
    @pytest.mark.parametrize('name', ['story/dialogue', 'story/dialogue_choice', 'combat/cutscene'])
    def test_state(self, name):
        picture = frame(name)
        assert is_auto_on(picture) is False
        assert abs(label_gold(picture, STORY_AUTO)) < .05 < .2 < label_gold(picture, STORY_SKIP)
        assert is_auto_on(auto_on(picture)) is True

    def test_fade(self):
        # A scene that comes in or goes: both labels are dim alike
        for part in (.6, .3):
            picture = frame('story/dialogue')
            assert is_auto_on((picture * part).astype(np.uint8)) is False
            assert is_auto_on((auto_on(picture) * part).astype(np.uint8)) is True

    def test_compressed(self):
        # Cloud gaming: the blue of a bright sky gets into the lettering of both
        for sky in ((40, 120, 220), (200, 230, 255), (220, 120, 40)):
            picture = frame('story/dialogue').copy()
            for area in (AUTO, SKIP):
                part = picture[area]
                letters = np.clip((part.min(axis=2, keepdims=True) - 90) / 60., 0, 1)
                picture[area] = part * letters + np.array(sky) * .45 * (1 - letters)
            for view, on in ((picture, False), (auto_on(picture), True)):
                view = cv2.imdecode(cv2.imencode('.jpg', view, [cv2.IMWRITE_JPEG_QUALITY, 75])[1], cv2.IMREAD_COLOR)
                assert is_auto_on(view) is on

    def test_covered(self):
        # The flash of a tap lies over SKIP: the frame does not tell
        picture = frame('story/dialogue').copy()
        picture[SKIP] = (90, 160, 255)
        assert is_auto_on(picture) is None

    @image('story/dialogue.webp')
    def test_same_button(self, main: UI):
        # The template of the button holds for both states
        assert main.appear(STORY_AUTO) and main.appear(STORY_NEXT)
        main.device.set_image(auto_on(main.device.image))
        assert main.appear(STORY_AUTO)

    def test_jp(self, jp):
        # The labels of the JP client, cut from its page
        picture = np.zeros((720, 1280, 3), dtype=np.uint8)
        for asset in ('STORY_AUTO', 'STORY_SKIP'):
            part = image_load(f'{env.PROJECT_ROOT}/assets/story/{asset}.jp.webp')
            x, y = (1046, 30) if asset == 'STORY_AUTO' else (1166, 28)
            picture[y:y + part.shape[0], x:x + part.shape[1]] = part
        assert is_auto_on(picture) is False and is_auto_on(auto_on(picture)) is True

    @image('story/jp_dialogue_auto.webp')
    def test_live(self, main: UI, jp):
        # Switched on by a tap of the script (JP 12-26): gold, and a lit frame round the button
        picture = main.device.image
        assert is_auto_on(picture) is True and main.appear(STORY_AUTO) and main.appear(STORY_NEXT)
        for quality in (75, 50):
            view = cv2.imdecode(cv2.imencode('.jpg', picture, [cv2.IMWRITE_JPEG_QUALITY, quality])[1],
                                cv2.IMREAD_COLOR)
            assert is_auto_on(view) is True


class Scene(SimDevice):
    """
    A dialogue of some lines, then the world. A line is told for a while and then waits with its arrow, for a tap or
    for a moment while AUTO is on.
    """
    screenshot_cost = 0.5
    told = 4.
    waits = 1.
    # What the button does: 'works', 'refuses' (it stays off), 'stalls' (on, but the lines wait for a tap)
    button = 'works'
    # The line that asks for an answer, by the number of lines left
    choice = None
    # AUTO next to SKIP, or the hide-UI eye only
    has_auto = True
    moves = True

    def __init__(self, clock, lines=3, auto=False, **kwargs):
        self.lines, self.auto, self.since = lines, auto, clock.now
        self.cleared, self.intervals = 0, []
        # If the question after a tap on SKIP is open
        self.asked = False
        self.__dict__.update(kwargs)
        self.world, self.page = frame('base/world_day'), frame('story/dialogue')
        self.answers, self.question = frame('story/dialogue_choice'), frame('story/skip_question')
        super().__init__(clock)

    @property
    def is_told(self):
        return self.clock.now - self.since >= self.told

    def next(self):
        self.lines -= 1
        self.since = self.clock.now

    def render(self):
        if self.lines <= 0:
            return self.world
        if self.asked:
            return self.question
        if self.auto and self.button == 'works' and self.lines != self.choice \
                and self.clock.now - self.since >= self.told + self.waits:
            self.next()
            return self.render()
        picture = (self.answers if self.lines == self.choice else self.page).copy()
        if self.moves:
            # The scene behind the text
            picture[200:300, 100:200] = 200 if int(self.clock.now / self.screenshot_cost) % 2 else 0
        if not self.is_told:
            picture[ARROW] = 0
        if not self.has_auto:
            picture[AUTO] = 0
        elif self.auto:
            picture = auto_on(picture)
        return picture

    def on_click(self, button):
        name = str(button)
        if name == 'STORY_AUTO' and self.button != 'refuses':
            self.auto = not self.auto
        elif name == 'STORY_SCENE_LINE' and self.is_told and self.lines != self.choice:
            self.next()
        elif name == 'STORY_CHOICE':
            self.next()
        elif name == 'POPUP_CANCEL':
            self.asked, self.since = False, self.clock.now

    def stuck_record_clear(self):
        self.cleared += 1

    def screenshot_interval_set(self, interval=None):
        self.intervals.append(interval)


def quest(cls, device, scenes='auto'):
    main = cls(Config('template'), device=device)
    main.story_scenes = scenes
    main.captures = []
    main.story_capture = main.captures.append
    device.screenshot()
    return main


def clicks(main):
    return [str(get_button(c)) for c in main.device.clicks]


class TestSetting:
    @pytest.mark.parametrize('cls, task', [(StoryQuest, 'StoryQuest'), (SideQuest, 'SideQuest'),
                                           (EventQuest, 'SideQuest')])
    def test_each_has_its_own(self, cls, task):
        # The main story, and one for side and event quests: it holds in the EventSim task too
        config = Config('template')
        assert cls(config, device=SimDevice()).story_scenes == 'skip', 'the default'
        config.cross_get = lambda *path, default=None: 'auto' if path == (task, task, 'Scenes') else default
        assert cls(config, device=SimDevice()).story_scenes == 'auto'

    @pytest.mark.parametrize('cls', [StoryQuest, SideQuest, EventQuest])
    def test_skip(self, cls, clock):
        main = quest(cls, Scene(clock), scenes='skip')
        assert main.ui_additional() and clicks(main) == ['STORY_SKIP']

    def test_other_tasks_skip(self, clock):
        main = UI(Config('template'), device=Scene(clock))
        main.device.screenshot()
        assert main.ui_additional() and clicks(main) == ['STORY_SKIP']


class TestPlay:
    def test_auto_is_switched_on(self, clock):
        main = quest(StoryQuest, Scene(clock, lines=6))
        start = clock.now
        assert main.ui_additional()
        assert clicks(main) == ['STORY_AUTO'] and main.is_in_main()
        assert main.scenes_played == 1 and main.scenes_seconds == pytest.approx(clock.now - start, abs=1)
        assert main.scenes_seconds >= 6 * 4
        # Looked at as seldom as a fight, then as before
        assert main.device.intervals == ['combat', None]

    def test_auto_is_on(self, clock):
        # Left on by the scene before, or by the player
        main = quest(StoryQuest, Scene(clock, auto=True))
        assert main.ui_additional() and not main.device.clicks and main.is_in_main()

    def test_a_voice_outlasts_its_line(self, clock):
        # The arrow shows, AUTO waits for the voice: the line is not cut off
        main = quest(StoryQuest, Scene(clock, auto=True, waits=20.))
        assert main.ui_additional() and not main.device.clicks

    def test_misread_once(self, clock, monkeypatch):
        # On, and one look says off: no tap, it would switch it off
        main = quest(StoryQuest, Scene(clock, lines=4, auto=True))
        looks = []

        def read(picture):
            looks.append(picture)
            return len(looks) % 5 != 0

        monkeypatch.setattr(story, 'is_auto_on', read)
        assert main.ui_additional() and len(looks) > 20 and not main.device.clicks

    def test_auto_refuses(self, clock):
        main = quest(StoryQuest, Scene(clock, lines=4, button='refuses'))
        assert main.ui_additional() and main.is_in_main()
        assert clicks(main) == ['STORY_AUTO'] * story.PLAY_AUTO_TAPS + ['STORY_SCENE_LINE'] * 4
        assert main.captures == ['auto'], 'kept once, to see what the button looks like'

    def test_auto_stalls(self, clock):
        # On, but the story does not go on by itself
        main = quest(StoryQuest, Scene(clock, lines=2, button='stalls'))
        start = clock.now
        assert main.ui_additional() and clicks(main) == ['STORY_AUTO'] + ['STORY_SCENE_LINE'] * 2
        assert clock.now - start >= 2 * story.PLAY_LINE_AUTO

    def test_no_auto_button(self, clock):
        main = quest(StoryQuest, Scene(clock, lines=2, has_auto=False))
        start = clock.now
        assert main.ui_additional() and clicks(main) == ['STORY_SCENE_LINE'] * 2
        assert clock.now - start >= 2 * (4 + story.PLAY_LINE), 'a line has its time to be read'

    def test_choice(self, clock):
        main = quest(StoryQuest, Scene(clock, lines=4, choice=2))
        assert main.ui_additional() and clicks(main) == ['STORY_AUTO', 'STORY_CHOICE']
        assert main.is_in_main()

    def test_choice_of_the_player(self, clock, monkeypatch):
        main = quest(StoryQuest, Scene(clock, lines=2, choice=2))
        monkeypatch.setattr(story, 'has_any_word', lambda text, *words: words == story.DECISION_WORDS)
        with pytest.raises(StoryScene, match='choice'):
            main.ui_additional()
        assert not main.device.clicks and main.device.intervals == ['combat', None]

    def test_player_wants_to_skip(self, clock):
        # The question after a tap on SKIP is not from here. The player has time to answer it
        main = quest(StoryQuest, Scene(clock, lines=2, auto=True, asked=True))
        start = clock.now
        assert main.ui_additional() and clicks(main) == ['POPUP_CANCEL']
        assert clock.now - start >= story.PLAY_QUESTION and main.is_in_main()

    def test_player_skips(self, clock):
        main = quest(StoryQuest, Scene(clock, lines=2, auto=True, asked=True))
        render = main.device.render

        def answered():
            if clock.now - main.device.since > story.PLAY_QUESTION / 2:
                main.device.lines = 0
            return render()

        main.device.render = answered
        assert main.ui_additional() and not main.device.clicks and main.is_in_main()

    def test_synopsis_left_open(self, clock):
        main = quest(StoryQuest, Scene(clock))
        main.device.set_image(frame('story/summary_card'))
        assert main.is_skip_asked() and main.handle_skip_left()
        x1, y1, x2, y2 = main.device.clicks[-1].button
        assert 179 < x1 and x2 < 537 and 551 < y1 and y2 < 596, '继续观看, not 跳过剧情'

    def test_never_ends(self, clock):
        main = quest(StoryQuest, Scene(clock, lines=2, told=1e9, auto=True, screenshot_cost=10.))
        with pytest.raises(StorySceneStuck):
            main.ui_additional()
        assert not main.device.clicks and main.captures == ['scene']
        assert issubclass(StorySceneStuck, GameStuckError), 'a side quest leaves it to the scheduler'

    @pytest.mark.parametrize('moves', [True, False])
    def test_frozen_game(self, clock, moves):
        # A long scene is not stuck, a picture that stands still is for the stuck check of the device
        main = quest(StoryQuest, Scene(clock, lines=1, told=100., auto=True, moves=moves, screenshot_cost=1.))
        assert main.ui_additional()
        assert main.device.cleared > 50 if moves else main.device.cleared < 5

    def test_world(self, clock):
        main = quest(StoryQuest, Scene(clock, lines=0))
        assert not main.handle_story_skip() and not main.device.clicks and not main.scenes_played


class TestCallers:
    """A scene of minutes is none of their time"""

    def test_timeouts_of_loops(self, clock):
        main = quest(StoryQuest, Scene(clock, lines=50, screenshot_cost=1.))
        looks = 0
        for _ in main.loop(timeout=20):
            looks += 1
            if not main.is_in_main():
                assert main.ui_additional()
            elif looks > 5:
                break
        else:
            pytest.fail('timeout')
        assert main.scenes_seconds > 200

    def test_act(self, clock, monkeypatch):
        main = quest(StoryQuest, Scene(clock, lines=50, screenshot_cost=1.))
        monkeypatch.setattr(main, 'story_row', lambda state: None)
        monkeypatch.setattr(main, 'is_world_combat', lambda: False)
        warnings = []
        monkeypatch.setattr(story.logger, 'warning', warnings.append)
        main.story_act('state', nudge=False)
        assert main.scenes_seconds > story.STORY_ACT_TIMEOUT and main.is_in_main() and not warnings

    def test_talk_that_comes_back(self, clock, monkeypatch):
        # The step does not move on: some talks, not one after the other until the click guard
        main = quest(StoryQuest, Scene(clock, lines=0, screenshot_cost=1.))
        talk = ClickButton((900, 300, 1000, 330), name='TALK')
        monkeypatch.setattr(main, 'story_row', lambda state: talk)
        monkeypatch.setattr(main, 'is_world_combat', lambda: False)
        on_click = main.device.on_click

        def tap(button):
            if str(button) == 'TALK':
                main.device.lines, main.device.since = 3, clock.now
            on_click(button)

        monkeypatch.setattr(main.device, 'on_click', tap)
        assert main.story_act('state')
        assert main.scenes_played == clicks(main).count('TALK') == story.PLAY_SCENES and main.is_in_main()

    def test_scenes_without_end(self, clock):
        # The first ones are none of the time of a try, the others are
        main = quest(StoryQuest, Scene(clock, lines=0, auto=True, screenshot_cost=1.))
        main.scenes_played = main._scenes_before = 5
        for _ in main.loop(timeout=(20, 0)):
            if main.is_in_main():
                assert main.scenes_played < 15
                main.device.lines, main.device.since = 3, clock.now
            else:
                assert main.ui_additional()
        assert story.PLAY_SCENES < main.scenes_played - 5 <= story.PLAY_SCENES + 2

    def test_walk(self, clock):
        # The controller of the walk starts anew, as after a page that was left
        main = quest(StoryQuest, Scene(clock))
        assert main.nav_uncover() and main.is_in_main()
        assert not main.nav_uncover()
        main = quest(StoryQuest, Scene(clock), scenes='skip')
        assert not main.nav_uncover()

    @pytest.mark.parametrize('scenes, played', [('auto', 1), ('skip', 0)])
    def test_scene_without_buttons(self, clock, scenes, played):
        # No SKIP and no AUTO: a finished line is tapped on, in a scene that is skipped every few seconds
        main = quest(StoryQuest, Scene(clock, lines=3), scenes=scenes)
        main.is_dialogue = lambda: False
        main.ui_additional = lambda: False
        main.is_decision = lambda: False
        start = clock.now
        assert main.handle_story_scene() and main.scenes_played == played
        assert set(clicks(main)) == {'STORY_SCENE_LINE'}
        if scenes == 'auto':
            assert len(main.device.clicks) == 3 and clock.now - start >= 3 * (4 + story.PLAY_LINE)

    @pytest.mark.parametrize('scenes', ['skip', 'auto'])
    def test_walk_set_back_by_scenes_without_buttons(self, clock, scenes):
        # As goto() asks: the check stops the walk, which begins with new time. After some times the scene is played
        # without a stop, and its seconds are the walk's
        main = quest(StoryQuest, Scene(clock, lines=0), scenes=scenes)
        main.is_dialogue = lambda: False
        main.ui_additional = lambda: False
        main.is_decision = lambda: False
        (check, handler), = [pair for pair in main.world_interrupts() if pair[0] == main.is_walk_scene]
        stops, scenes_over = 0, 0
        for _ in range(story.PLAY_SCENES + 2):
            main.device.lines, main.device.since = 2, clock.now
            main.device.screenshot()
            while not main.is_in_main():
                if check():
                    stops += 1
                    assert handler()
                else:
                    assert not main.nav_uncover(), 'no new time'
                    main.device.screenshot()
            assert not check(), 'the world is back'
            scenes_over += 1
        assert scenes_over == story.PLAY_SCENES + 2 and stops == story.PLAY_SCENES
        # A new try has its own
        main.story_step_do = lambda st: None
        main.story_step(state(32200801))
        assert not main._walk_scenes

    def test_buttons_come_late(self, clock):
        # Faded in without its buttons, then the scene that is played: one scene, not two (JP live 12-26)
        main = quest(StoryQuest, Scene(clock, lines=2))
        additional, looks = main.ui_additional, []

        def late():
            looks.append(1)
            return len(looks) > 3 and additional()

        main.ui_additional = late
        assert main.handle_story_scene() and main.scenes_played == 1 and clicks(main) == ['STORY_AUTO']


def state(target):
    target = QuestTarget.find(target)
    return QuestState(quest=target.quest_keyword, target=target, text=target.cn)


class TestSceneOnTheWay:
    """Coming near a character is often the step: its talk begins by itself (JP live 12-26, 一期の縁結び・2)"""
    HERE, NEXT = 32200801, 32200802

    def walk(self, clock, reads, cls=SideQuest, scenes='auto', times=1):
        """
        A step whose walk runs into a scene, `times` times. `reads`: what the tracker shows after it, one look after the
        other.
        """
        main = quest(cls, Scene(clock, lines=0), scenes=scenes)
        # Scenes, and walks that were stopped after one
        main.looks, main.walked, main.stops = list(reads), [], 0
        main.story_tracker = lambda: main.looks.pop(0)

        def step(st):
            for _ in range(times):
                main.device.lines, main.device.since = 2, clock.now
                main.device.screenshot()
                assert main.ui_additional()
                # As World.world_goto() does on the world HUD: armed while it walks, the handler comes after
                main._special_armed = True
                passed = main.is_scene_passed()
                main._special_armed = False
                if passed:
                    main.stops += 1
                    dict(main.world_hud_interrupts())[main.is_scene_passed]()
            main.walked.append(st)

        main.story_step_do = step
        main.story_step(state(self.HERE))
        return main

    @pytest.mark.parametrize('cls', [StoryQuest, SideQuest])
    def test_step_is_done(self, clock, cls):
        main = self.walk(clock, [state(self.NEXT)], cls=cls)
        assert not main.walked and not main.looks

    def test_scene_that_is_skipped(self, clock):
        main = quest(SideQuest, Scene(clock, lines=2), scenes='skip')
        main._in_step = main._special_armed = True
        assert not main.is_scene_passed()
        assert main.ui_additional() and main.is_scene_passed()

    def test_line_comes_in_late(self, clock):
        assert not self.walk(clock, [None, None, state(self.NEXT)]).walked

    @pytest.mark.parametrize('reads', [[state(HERE), None], [None] * story.SCENE_LOOKS])
    def test_walk_goes_on(self, clock, reads):
        # The same step, or a tracker that is not read: one look too many is none, the walk is not stopped for it
        main = self.walk(clock, reads)
        assert main.walked and main.stops == 1 and not main._scene_passed

    def test_set_back_by_every_scene(self, clock):
        # The step does not move on: a walk that is stopped begins with new time, so it is stopped some times only
        main = self.walk(clock, [state(self.HERE)] * 6, times=6)
        assert main.walked and main.stops == story.PLAY_SCENES and main._scene_passed
        # The next try has its own
        main.looks[:] = [state(self.NEXT)]
        main.story_step(state(self.HERE))
        assert main.stops == story.PLAY_SCENES + 1 and len(main.walked) == 1

    def test_time_of_a_walk(self, clock):
        # The first played scenes are none of the time of a walk, the others are
        main = quest(StoryQuest, Scene(clock, auto=True))
        anew = []
        for _ in range(story.PLAY_SCENES + 2):
            main.device.lines, main.device.since = 1, clock.now
            main.device.screenshot()
            anew.append(main.nav_uncover())
        assert anew == [True] * story.PLAY_SCENES + [False] * 2

    def test_walk_along_a_path(self, clock):
        # story_follow_path() walks with goto() itself, nobody would handle it: the path was not walked at all
        main = quest(StoryQuest, Scene(clock, lines=0))
        main._in_step = main._scene_passed = True
        main.world_position = lambda: (MapPlane.find(100000), (0., 0.))
        main.goto = lambda *waypoints: ['is_scene_passed' if main.is_scene_passed() else 'arrive']
        assert main.story_follow_path(SimpleNamespace(plane=100000, path_points=[(0., 0., 0.), (9., 0., 0.)]))

    def test_no_step(self, clock):
        # The talk at the end of a step, then a walk of something else
        main = self.walk(clock, [state(self.HERE)])
        main._scene_passed = main._special_armed = True
        assert not main.is_scene_passed()
