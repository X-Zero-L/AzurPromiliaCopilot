"""The view cone drawn over pieces of the real map, as the game draws it: white, 98 degrees, less of it further out."""
import numpy as np
import pytest

from tasks.map.minimap.cone import SHARE, cone_angle, cone_gain
from tasks.map.minimap.minimap import MinimapTracker
from tasks.map.minimap.utils import polar_grid
from tasks.map.resource.const import CONE_WIDTH, MINIMAP_CENTER_OFFSET
from tasks.map.resource.resource import angle_diff, load_map

RR, THETA = polar_grid(MinimapTracker.RADIUS, MINIMAP_CENTER_OFFSET)
RING = MinimapTracker.CONE_RADIUS
# The golden field, the blue boss area, dark forest
GROUNDS = [(101000, (478., 630.)), (100000, (-303., 150.)), (100000, (114., -472.))]


def _wedge(angle):
    return np.abs((THETA - angle + 180) % 360 - 180) < CONE_WIDTH / 2


def _minimap(plane, position, white):
    """
    Args:
        white (np.ndarray): Share of white over each pixel

    Returns:
        tuple[np.ndarray, np.ndarray]: The minimap there and the map under it
    """
    chart = load_map(plane)
    x, y = (round(v) for v in chart.world_to_image(*position))
    r = MinimapTracker.RADIUS
    patch = chart.image[y - r:y + r + 1, x - r:x + r + 1]
    # The minimap has its own brightness, and a grain
    ground = patch * .8 + 30 + np.random.default_rng(1).normal(0, 5, patch.shape)
    return np.clip(ground + (255 - ground) * white[..., None], 0, 255).astype(np.uint8), patch


def _cone(angle):
    return np.interp(RR, np.arange(len(SHARE)) * 6 + 17, SHARE) * _wedge(angle)


@pytest.mark.parametrize('plane, position', GROUNDS)
def test_every_direction_on_any_ground(plane, position):
    for angle in range(3, 360, 24):
        crop, patch = _minimap(plane, position, _cone(angle))
        assert abs(angle_diff(cone_angle(cone_gain(crop, patch, RING)), angle)) < 2


def test_each_ring_alone():
    crop, patch = _minimap(*GROUNDS[0], _cone(200))
    for ring in ((14, 24), (25, 33), (31, 45)):
        assert abs(angle_diff(cone_angle(cone_gain(crop, patch, ring)), 200)) < 5


def test_an_icon_on_the_cone_and_a_bright_patch_elsewhere():
    # A gold icon over half of the cone, and a patch at the rim as bright as the cone is by the arrow
    crop, patch = _minimap(*GROUNDS[2], np.maximum(_cone(90), .2 * _wedge(270) * (RR > 38)))
    y, x = np.mgrid[:len(RR), :len(RR)] - MinimapTracker.RADIUS
    crop[np.hypot(x - 25, y - 14) < 13] = (250, 190, 60)
    assert abs(angle_diff(cone_angle(cone_gain(crop, patch, RING)), 90)) < 4


def test_no_answer_without_a_cone_or_between_two():
    crop, patch = _minimap(*GROUNDS[1], np.zeros_like(RR))
    assert cone_angle(cone_gain(crop, patch, RING)) is None
    crop, patch = _minimap(*GROUNDS[1], _cone(40) + _cone(200))
    assert cone_angle(cone_gain(crop, patch, RING)) is None
    # All of the ring white: nothing to read
    assert cone_gain(np.full_like(patch, 255), patch, RING) is None
