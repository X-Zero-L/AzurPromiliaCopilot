"""
The view cone next to a bright HUD icon on the minimap (嘟噜回巢, 弗利斯城邦, plane 101000).

Ground truth: the camera implied by the distance marker of a Dulu still standing on its spawn, 56 m and 67 m away.
"""
from alasio.testing.screenshot import image

from tasks.base.ui import UI
from tasks.map.minimap.minimap import MinimapTracker
from tasks.map.resource.resource import angle_diff

PLANE = 101000


def track(image, prior):
    tracker = MinimapTracker(PLANE)
    tracker.set_plane(PLANE, position=prior, radius=20.)
    return tracker.update(image, now=10.)


@image('map/minimap/cone_crystal_icon.webp')
def test_cone_beside_a_crystal_icon(main: UI):
    # PL20115 at rest: the old read gave 327 on five frames, the 67 m marker 259.8
    result = track(main.device.image, (763.9, -111.6))
    assert result.camera is not None and abs(angle_diff(result.camera, 259.8)) <= 8


@image('map/minimap/cone_glow_icon.webp')
def test_cone_beside_a_glowing_icon(main: UI):
    # PL20111 at rest: the old read gave 241-248, the 56 m marker 282.7
    result = track(main.device.image, (880.8, 1295.))
    assert result.camera is not None and abs(angle_diff(result.camera, 282.7)) <= 8


@image('map/minimap/cone_icons_by_arrow.webp')
def test_cone_with_icons_by_the_arrow_still_reads(main: UI):
    # PL10104 15:04:55 (新芽山谷): with the 「?」 and lantern icons left out, the rest of the cone fell
    # under the contrast floor and the reader gave nothing; the whole ring reads 144
    tracker = MinimapTracker(100000)
    tracker.set_plane(100000, position=(551.24, -274.13), radius=20.)
    result = tracker.update(main.device.image, now=10.)
    assert result.camera is not None and abs(angle_diff(result.camera, 144.2)) <= 8


@image('map/minimap/cone_flip_12054_before.webp')
def test_cone_at_rest(main: UI):
    # 嘟噜回巢 12054 12-19 09:24:12: the player stands still, the Dulu marker is 4-5 m ahead
    tracker = MinimapTracker(100000)
    tracker.set_plane(100000, position=(-4.7, -515.11), radius=20.)
    result = tracker.update(main.device.image, now=10.)
    assert result.camera is not None and abs(angle_diff(result.camera, 20.2)) <= 5


@image('map/minimap/cone_flip_12054_after.webp')
def test_cone_is_not_read_backwards(main: UI):
    # Half a second later, the view the same: a reader that takes the brightest side had 186 here
    tracker = MinimapTracker(100000)
    tracker.set_plane(100000, position=(-4.47, -513.6), radius=20.)
    result = tracker.update(main.device.image, now=10.)
    assert result.camera is not None and abs(angle_diff(result.camera, 20.2)) <= 5


@image('map/minimap/cone_flip_20115.webp')
def test_the_glow_of_an_icon_is_not_the_cone(main: UI):
    # 嘟噜回巢 20115 12-19 09:29:52: the crystal glows at 25, the view was at 211 the frame before
    result = track(main.device.image, (726.45, -84.22))
    assert result.camera is not None and abs(angle_diff(result.camera, 210.)) <= 8


@image('map/minimap/cone_golden_field.webp')
def test_cone_on_the_golden_field(main: UI):
    # 20015, the view along the lane to the north-west with the house at its left edge: white shows least in luma on
    # gold, a reader that takes the brightest side had 265 here for as long as she stood there
    result = track(main.device.image, (479.3, 633.8))
    assert result.camera is not None and abs(angle_diff(result.camera, 298.)) <= 4
