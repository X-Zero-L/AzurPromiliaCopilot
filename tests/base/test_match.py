"""
best_matches() has to say what cv2.matchTemplate says wherever the similarity reaches the limit: nothing that is found
with the one may be missed with the other.
"""
from pathlib import Path

import cv2
import numpy as np
import pytest
from alasio.base.image.color import rgb2luma

from assets.kibo.plate.asset import KIBO_PLATE_ICON, KIBO_PLATE_LEVEL
from module.base import match
from module.base.button import get_button
from module.base.match import best_matches, half_first_matches
from tasks.kibo.plate import LEVEL_COARSE, LEVEL_PRE, LEVEL_SCALES, _half_templates, _zoomed

COLLECTION = Path(__file__).parents[2] / 'collection'


def searched(scene, templates):
    return np.max([cv2.matchTemplate(scene, t, cv2.TM_CCOEFF_NORMED) for t in templates], axis=0)


def contrast(scene, shape):
    places = np.lib.stride_tricks.sliding_window_view(scene, shape)
    return places.std(axis=(2, 3))


def same(scene, templates, limit):
    """
    Returns:
        int: Places from the limit on, all of them the same in both
    """
    expected, result = searched(scene, templates), best_matches(scene, templates, limit)
    assert result.shape == expected.shape and result.dtype == np.float32
    # In the noise of a clear sky anything is like a template, there cv2 and this one may differ
    seen = contrast(scene, templates[0].shape) >= match.CONTRAST + .1
    hot = seen & (expected >= limit)
    assert np.abs(result - expected)[hot].max(initial=0) < .001
    assert not (seen & (result >= limit + .001) & (expected < limit)).any()
    return int(hot.sum())


def level_template():
    return cv2.resize(get_button(KIBO_PLATE_LEVEL).templates[0].image_luma, None, fx=LEVEL_COARSE, fy=LEVEL_COARSE,
                      interpolation=cv2.INTER_AREA)


@pytest.mark.parametrize('file', (
    'kibo/plate_world_day', 'kibo/plate_world_night', 'kibo/plate_never_caught', 'kibo/plate_none', 'base/world_day'))
def test_plates_as_matchtemplate(file):
    picture = cv2.cvtColor(cv2.imread(str(COLLECTION / f'{file}.webp')), cv2.COLOR_BGR2RGB)
    luma = rgb2luma(np.ascontiguousarray(picture[40:640, 100:1180]))
    small = cv2.resize(luma, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    found = same(small, _half_templates(), .6)
    for scale in LEVEL_SCALES[::2]:
        found += same(_zoomed(luma, LEVEL_COARSE / scale), [level_template()], LEVEL_PRE)
    assert found


@pytest.mark.parametrize('limit', (.3, .56, .8))
@pytest.mark.parametrize('shape', ((8, 8), (9, 13), (21, 30), (3, 40)))
def test_any_template(shape, limit):
    # Also one that is no sum of a few products at all: noise. The bound holds, more places are compared
    rng = np.random.default_rng(shape[1])
    scene = cv2.GaussianBlur(rng.integers(0, 256, (150, 200), np.uint8), (0, 0), 2)
    scene = cv2.normalize(scene, None, 0, 255, cv2.NORM_MINMAX)
    noise = rng.integers(0, 256, shape, np.uint8)
    scene[50:50 + shape[0], 60:60 + shape[1]] = noise
    cut = scene[100:100 + shape[0], 20:20 + shape[1]].copy()
    assert same(scene, [noise, cut], limit) >= 2
    result = best_matches(scene, [noise, cut], limit)
    assert result[50, 60] == pytest.approx(1, abs=1e-4) and result[100, 20] == pytest.approx(1, abs=1e-4)


def test_few_parts_miss_nothing(monkeypatch):
    # The number of parts is about speed only
    rng = np.random.default_rng(3)
    scene = cv2.GaussianBlur(rng.integers(0, 256, (120, 160), np.uint8), (0, 0), 1.5)
    template = scene[30:39, 40:53].copy()
    expected = same(scene, [template], .5)
    for parts in (1, 2, 9):
        monkeypatch.setattr(match, 'PARTS', parts)
        match._template_parts.cache_clear()
        assert same(scene, [template], .5) == expected
    match._template_parts.cache_clear()


def test_places_in_batches(monkeypatch):
    scene = np.random.default_rng(4).integers(0, 256, (60, 80), np.uint8)
    whole = best_matches(scene, [scene[5:13, 5:13]], .1)
    monkeypatch.setattr(match, 'BATCH', 7)
    # The sums of a product may be rounded otherwise by its size
    assert np.abs(best_matches(scene, [scene[5:13, 5:13]], .1) - whole).max() < 1e-5


def test_nothing_to_see():
    template = np.random.default_rng(5).integers(0, 256, (8, 8), np.uint8)
    assert (best_matches(np.full((40, 50), 90, np.uint8), [template], .5) == -1).all()
    assert best_matches(np.zeros((7, 50), np.uint8), [template], .5).size == 0
    # A template of one colour is like nothing
    assert (best_matches(np.random.default_rng(6).integers(0, 256, (40, 50), np.uint8),
                         [np.full((8, 8), 9, np.uint8)], .5) < .5).all()


def test_the_icon_has_one_size():
    assert len({t.image_luma.shape for t in get_button(KIBO_PLATE_ICON).templates}) == 1


def rounded(shape, seed):
    """Something with edges and faces, as a drawn sign has: it is still itself at half the size"""
    noise = np.random.default_rng(seed).integers(0, 256, shape, np.uint8)
    drawn = cv2.GaussianBlur(noise, (0, 0), 2)
    return cv2.normalize(drawn, None, 0, 255, cv2.NORM_MINMAX)


def test_half_the_size_first():
    """The same places over the limit with the same likeness, also at the rims, at odd places and side by side"""
    scene = cv2.normalize(rounded((151, 203), 7), None, 60, 160, cv2.NORM_MINMAX)
    sign, other = rounded((24, 24), 8), rounded((24, 24), 9)
    places = [(0, 0), (179, 0), (0, 127), (179, 127), (61, 40), (86, 41), (100, 91)]
    for i, (x, y) in enumerate(places):
        scene[y:y + 24, x:x + 24] = (sign, other)[i % 2]
    expected, result = searched(scene, [sign, other]), half_first_matches(scene, [sign, other], limit=.8, half=.6)
    assert result.shape == expected.shape and result.dtype == np.float32
    hot = expected >= .8
    assert hot.sum() >= len(places) and np.abs(result - expected)[hot].max() < 1e-4
    assert not (result >= .8)[~hot].any()


def test_half_the_size_has_nothing():
    sign = rounded((24, 24), 8)
    assert (half_first_matches(np.full((60, 80), 90, np.uint8), [sign], limit=.8, half=.6) == -1).all()
    assert half_first_matches(np.zeros((10, 80), np.uint8), [sign], limit=.8, half=.6).size == 0
