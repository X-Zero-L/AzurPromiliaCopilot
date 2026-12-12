from types import SimpleNamespace

import numpy as np
import pytest

from tasks.explore.minigames import runner
from tasks.explore.minigames.data import minigame_specs
from tasks.explore.minigames.wumi_shuffle import OCR_WUMI_COUNT, WumiShuffle, crate_approach, ordered_crates


def test_t31_slot_order_on_all_boards():
    for spec in minigame_specs(types=[31]):
        slots = ordered_crates(spec)
        raw = spec.objects_by_spawner(30050)
        assert slots == [spec.object_world_pos(raw[i]) for i in [4, 3, 2, 0, 1]]
        for index, slot in enumerate(slots):
            stand = np.array(crate_approach(spec, slots, index))
            assert np.linalg.norm(stand - slot) == pytest.approx(0.75)
            assert index == np.argmin(np.linalg.norm(np.array(slots) - stand, axis=1))


def test_t31_slot_replay_pl20242():
    """Recreate the visible changes at f16..37 without private frames."""
    idle = np.random.default_rng(42).integers(20, 85, (720, 1280, 1), dtype=np.uint8).repeat(3, axis=2)
    tracker = WumiShuffle()
    tracker.observe(idle, 0)
    tracker.observe(idle, 3)
    for moved in ((4,), (4,), (), (2, 3), (2, 3), (0, 4), (0, 4), (0, 1), (0, 4), ()):
        image = idle.copy()
        for index in moved:
            x = [287, 462, 647, 824, 950][index]
            image[450:560, x - 42:x + 42] = 100 - image[450:560, x - 42:x + 42]
        if moved == (0, 1):
            # The outgoing pair's trail passes in front of the centre box on f31.
            image[470:530, 625:660] = (230, 190, 130)
        tracker.observe(image, 10)
    assert tracker.jump == 4
    assert tracker.swaps == [(2, 3), (0, 4), (0, 1), (0, 4)]
    assert tracker.slot() == 1


def test_t31_sparse_frames_recover_the_jump_from_entry_stars(monkeypatch):
    """pl=20242 at 21:50. Just one airborne frame, one star frame and one partially obscured pair."""
    from tasks.explore.minigames import wumi_shuffle

    idle = np.zeros((720, 1280, 3), dtype=np.uint8)
    landing = idle.copy()
    landing[435:463, 464:492] = (255, 222, 113)
    landing[505:531, 432:458] = (255, 222, 113)
    scores = iter([
        1, -0.42, 1, 1, 0.91,  # jumping second slot
        0.99, 0.84, 1, 1, 0.85,  # landing
        1, 0.99, 0.39, 0.66, 0.83,  # third and fourth, one partly covered by a skill
        1, 0.99, 0.99, 0.88, 0.49,  # unrelated partial movement
        0.99, 0.99, 0.99, 0.99, 0.86,
    ])
    monkeypatch.setattr(wumi_shuffle, '_similarity', lambda old, cur: next(scores))
    tracker = WumiShuffle()
    for frame, elapsed in ((idle, 0), (idle, 2.57), (idle, 3.85), (landing, 4.86),
                           (idle, 6.92), (idle, 7.79), (idle, 10.25)):
        tracker.observe(frame, elapsed)
    assert tracker.jump == 1 and tracker.swaps == [(2, 3)]
    assert tracker.slot() == 1


@pytest.mark.parametrize('moves', [[], [(2,), (1, 2), ()], [(3,), (3,), ()], [(2,), (2,), (1, 2)]])
def test_t31_incomplete_tracks_not_guessed(moves):
    tracker = WumiShuffle()
    for moved in moves:
        tracker.update(moved)
    assert tracker.slot() is None


@pytest.mark.parametrize('found', [False, True])
def test_t31_only_interacts_at_the_verified_slot_and_requires_reward_evidence(monkeypatch, found):
    spec = minigame_specs(types=[31])[0]
    pos = ordered_crates(spec)[2]
    wm = runner.WorldMinigames.__new__(runner.WorldMinigames)
    wm.device = SimpleNamespace(image=object())
    wm.minimap = SimpleNamespace(position=pos[:2])
    wm._mg_move_to = lambda *a, **kw: True
    wm._t31_is_active = lambda: True
    wm.is_in_main = lambda: True
    wm.loop = lambda **kw: range(3)
    wm.appear = lambda *args: False
    requested = []
    wm._mg_trigger_prompt = lambda sp, keywords, wait_s: requested.append(keywords) or '藏在这里?'
    monkeypatch.setattr(OCR_WUMI_COUNT, 'ocr_single_line', lambda _: '1/1' if found else '0/1')
    assert wm._t31_try_crate(spec, pos) is found
    assert requested == [('藏在这里',)]
    wm.minimap.position = ordered_crates(spec)[1][:2]
    assert not wm._t31_try_crate(spec, pos)
    assert len(requested) == 1


def test_t31_never_clicks_after_drifting_to_another_crate():
    spec = minigame_specs(types=[31])[0]
    crates = ordered_crates(spec)
    wm = runner.WorldMinigames.__new__(runner.WorldMinigames)
    wm._mg_move_to = lambda *a, **kw: True
    wm._t31_is_active = wm.is_in_main = lambda: True
    wm.minimap = SimpleNamespace(position=crates[4][:2])
    wm._mg_face_nearby = lambda _: setattr(wm.minimap, 'position', crates[3][:2])
    wm._mg_trigger_prompt = lambda *a, **k: pytest.fail('wrong crate')
    assert not wm._t31_try_crate(spec, crates[4])
