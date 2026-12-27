"""
A template search over a large scene that says the same as cv2.matchTemplate, in half the time.

    result = best_matches(scene, templates, limit=.6)
    # Like np.max([cv2.matchTemplate(scene, t, cv2.TM_CCOEFF_NORMED) for t in templates], axis=0) from the limit on

Nothing is guessed: a template is a sum of products of a row and a column (its singular value decomposition), largest
first. A filter that is such a product is cheap: 2.5 ms on a scene of 1000 x 570, matchTemplate takes 36. What the first
PARTS of them say of a place plus the most that the rest can add is a bound. The places whose bound reaches the limit, a
few hundred of a million, are compared in full.

guard_plates() of a fight takes 219 ms a look instead of 448 with it (median, 12-26, on the loaded host), and less than
half of the CPU: OpenCV shares these filters out to no other thread.
"""
import math
from functools import lru_cache

import cv2
import numpy as np

# Products of a template that are looked at everywhere: with 3 the full comparison has 30 times the places, with 5 the
# filters cost more than it does
PARTS = 4
# Below the limit by so much the full comparison is still made: rounding of the filters. Not less: on a nearly black or
# white place with a contrast of .5 float32 is off by about this much
SLACK = .002
# Grey levels (standard deviation) a place needs. In the noise of a clear sky anything is like a template
CONTRAST = .5
# Places compared at once, a scene of many of them stays small in memory
BATCH = 20000


@lru_cache(maxsize=64)
def _template_parts(data, shape, limit):
    """
    Args:
        data (bytes): Of a template, uint8
        shape (tuple[int, int]):
        limit (float):

    Returns:
        tuple[np.ndarray, list[tuple], float, float]: The template with mean 0 and length 1; row and column of each
            part; what is to be added of the mean of a place; the least sum of the parts for a contrast of 1
    """
    kernel = np.frombuffer(data, np.uint8).reshape(shape).astype(np.float64)
    kernel -= kernel.mean()
    kernel /= np.linalg.norm(kernel) or 1.
    columns, sizes, rows = np.linalg.svd(kernel, full_matrices=False)
    first = (columns[:, :PARTS] * sizes[:PARTS]) @ rows[:PARTS]
    mean = first.mean()
    first -= mean
    rest = kernel - first
    # A place at the angle a to `first` is at most cos(a) * along + sin(a) * aside like the template
    length = np.linalg.norm(first) or 1.
    along = length + (first * rest).sum() / length
    aside = math.sqrt(max((rest * rest).sum() - (along - length) ** 2, 0.))
    angle = math.atan2(aside, along) + math.acos(min(max((limit - SLACK) / math.hypot(along, aside), -1.), 1.))
    least = math.cos(min(angle, math.pi)) * length * math.sqrt(kernel.size)
    parts = [(row.astype(np.float32), (column * size).astype(np.float32))
             for row, column, size in zip(rows[:PARTS], columns.T[:PARTS], sizes[:PARTS])]
    return kernel.ravel().astype(np.float32), parts, float(-mean * kernel.size), float(least)


def best_matches(scene, templates, limit):
    """
    Args:
        scene (np.ndarray): Grey, uint8
        templates (list[np.ndarray]): Grey, uint8, all of one size
        limit (float): Similarity that matters

    Returns:
        np.ndarray: float32, at every place of the scene the similarity to the template that is most like it, as
            cv2.TM_CCOEFF_NORMED. Below the limit, and where there is no contrast: -1, or what it is
    """
    high, wide = templates[0].shape[:2]
    rows, columns = scene.shape[0] - high + 1, scene.shape[1] - wide + 1
    result = np.full((max(rows, 0), max(columns, 0)), -1, np.float32)
    if not result.size:
        return result
    scene = np.ascontiguousarray(scene)
    # The filters look from the upper left corner of a place, what they say of the right and lower edge is not used
    corner = {'anchor': (0, 0), 'borderType': cv2.BORDER_CONSTANT}
    light = scene.astype(np.float32)
    light -= 128
    mean = cv2.boxFilter(light, cv2.CV_32F, (wide, high), **corner)
    contrast = cv2.sqrBoxFilter(light, cv2.CV_32F, (wide, high), **corner)
    contrast -= mean * mean
    np.sqrt(np.maximum(contrast, 0, out=contrast), out=contrast)
    seen = contrast >= CONTRAST
    pixels, best = scene.ravel(), result.ravel()
    around = (np.arange(high)[:, None] * scene.shape[1] + np.arange(wide)).ravel()
    for template in templates:
        kernel, parts, shift, least = _template_parts(np.ascontiguousarray(template).tobytes(), (high, wide), limit)
        total = mean * np.float32(shift)
        for row, column in parts:
            total += cv2.sepFilter2D(light, cv2.CV_32F, row, column, **corner)
        near = (total >= contrast * np.float32(least)) & seen
        y, x = np.divmod(np.flatnonzero(near[:rows, :columns]), columns)
        for k in range(0, len(y), BATCH):
            at_y, at_x = y[k:k + BATCH], x[k:k + BATCH]
            places = pixels[(at_y * scene.shape[1] + at_x)[:, None] + around].astype(np.float32)
            places -= places.mean(axis=1, keepdims=True)
            likeness = places @ kernel / np.sqrt(np.einsum('ij,ij->i', places, places))
            at = at_y * columns + at_x
            best[at] = np.maximum(best[at], likeness)
    return result


@lru_cache(maxsize=64)
def _half(data, shape):
    template = np.frombuffer(data, np.uint8).reshape(shape)
    return cv2.resize(template, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)


# Pixels of the half picture around the best place of a spot that go with it, and so many more of the whole one
HALF_SPOT = 3
HALF_MARGIN = 3


def half_first_matches(scene, templates, limit, half):
    """
    best_matches() for a template that is still itself at half the size: a quarter of the places of a quarter of the
    pixels are looked at first, then what is around the likely ones in full.

    Args:
        scene (np.ndarray): Grey, uint8
        templates (list[np.ndarray]): Grey, uint8, all of one size
        limit (float): Similarity that matters
        half (float): Similarity a place needs at half the size. To be measured for each template: less than any place
            over `limit` has

    Returns:
        np.ndarray: As of best_matches()
    """
    high, wide = templates[0].shape[:2]
    result = np.full((max(scene.shape[0] - high + 1, 0), max(scene.shape[1] - wide + 1, 0)), -1, np.float32)
    small = cv2.resize(scene, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    found = best_matches(small, [_half(t.tobytes(), t.shape) for t in templates], limit=half)
    while found.size:
        _, similarity, _, (x, y) = cv2.minMaxLoc(found)
        if similarity < half:
            break
        found[max(y - HALF_SPOT, 0):y + HALF_SPOT + 1, max(x - HALF_SPOT, 0):x + HALF_SPOT + 1] = -1
        reach = 2 * HALF_SPOT + HALF_MARGIN
        left, top = max(2 * x - reach, 0), max(2 * y - reach, 0)
        window = scene[top:2 * y + reach + high, left:2 * x + reach + wide]
        if window.shape[0] < high or window.shape[1] < wide:
            continue
        near = np.max([cv2.matchTemplate(window, t, cv2.TM_CCOEFF_NORMED) for t in templates], axis=0)
        near[~np.isfinite(near)] = -1
        part = result[top:top + near.shape[0], left:left + near.shape[1]]
        np.maximum(part, near, out=part)
    return result
