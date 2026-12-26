"""
Minimap localisation on captures of the world HUD (新芽山谷, plane 100000).

Ground truth: the landing point of 狼嚎平原·星脉节点 from the game tables (Teleport.landing); the other
captures are golden values of the tracker. A wrong prior and pages without the minimap must give an unknown
position, never a confident wrong one.
"""
import numpy as np
from alasio.testing.screenshot import image

from tasks.base.ui import UI
from tasks.map.keywords import Teleport
from tasks.map.minimap.minimap import MINIMAP_CENTER, MinimapTracker
from tasks.map.resource.resource import angle_diff, distance, load_map

PLANE = 100000
WOLF_NODE = Teleport.find('狼嚎平原·星脉节点')
# Facing of the landing points, world_borthpos.borthPoint ry in 1/100 degree: after a teleport the character and
# the camera look this way
LANDING_YAW = {1000001: 6.3, 1000002: 125.1, 1000004: 204.3, 1000011: 118.5, 2000001: 105.1}


def track(image, prior, radius=None):
    tracker = MinimapTracker(PLANE)
    tracker.set_plane(PLANE, position=prior, radius=radius)
    return tracker.update(image, now=10.)


def track_global(image):
    """
    Returns:
        tuple[MinimapResult, MinimapResult]: First frame (unknown, a candidate), second frame (confirmed)
    """
    tracker = MinimapTracker(PLANE)
    return tracker.update(image, now=10.), tracker.update(image, now=10.3)


def assert_near(position, expected, metres):
    assert position is not None
    assert distance(position, expected) <= metres, f'{position} is not within {metres}m of {expected}'


class TestMinimapPosition:
    @image('map/minimap/landing_wolf_icons.webp')
    def test_teleport_landing(self, main: UI):
        # Many icons around the node, the blue crystal of the scene shows through the disc
        assert WOLF_NODE.plane_id == PLANE
        result = track(main.device.image, WOLF_NODE.landing)
        assert_near(result.position, WOLF_NODE.landing, 1.0)
        assert result.local
        assert result.similarity > 0.85
        # The view cone looks north after the teleport
        assert result.camera is not None and abs(angle_diff(result.camera, 14)) <= 10

    @image('map/minimap/landing_wolf_icons.webp')
    def test_teleport_landing_global(self, main: UI):
        first, second = track_global(main.device.image)
        assert first.position is None, 'a global fix waits for the next frame'
        assert_near(second.position, WOLF_NODE.landing, 1.0)
        assert not second.local

    @image('map/minimap/day_cone_east.webp')
    def test_day(self, main: UI):
        result = track(main.device.image, (-90., -510.))
        assert_near(result.position, (-92.3, -510.9), 0.5)
        assert result.similarity > 0.95
        assert abs(angle_diff(result.rotation, 143)) <= 8
        assert abs(angle_diff(result.camera, 82)) <= 10

    @image('map/minimap/day_cone_east.webp')
    def test_day_global(self, main: UI):
        _, second = track_global(main.device.image)
        assert_near(second.position, (-92.3, -510.9), 0.5)

    @image('map/minimap/night.webp')
    def test_night(self, main: UI):
        result = track(main.device.image, (-93., -512.))
        assert_near(result.position, (-92.9, -511.5), 0.5)
        assert abs(angle_diff(result.rotation, 235)) <= 8
        assert abs(angle_diff(result.camera, 142)) <= 10

    @image('map/minimap/running.webp')
    def test_running(self, main: UI):
        # The minimap does not zoom while running
        result = track(main.device.image, (-220.3, -611.0), radius=8)
        assert_near(result.position, (-220.3, -611.9), 0.5)
        assert result.similarity > 0.85

    @image('map/minimap/riding.webp')
    def test_riding(self, main: UI):
        result = track(main.device.image, (-224.0, -616.0), radius=8)
        assert_near(result.position, (-223.8, -618.1), 0.5)
        assert abs(angle_diff(result.rotation, 185)) <= 8
        # The left edge of the cone is at 239, its right one on the path
        assert abs(angle_diff(result.camera, 190)) <= 4


class TestLandings:
    """
    Landing points of the tables are the ground truth: position within 0.5 m, the arrow and the camera within
    10 degrees of the facing of the landing
    """

    def check(self, image, teleport_id, metres=0.5, degrees=10, camera=True):
        teleport = Teleport.find(teleport_id)
        result = track(image, teleport.landing) if teleport.arrival_plane_id == PLANE else None
        if result is None:
            tracker = MinimapTracker(teleport.arrival_plane_id)
            tracker.set_plane(teleport.arrival_plane_id, position=teleport.landing)
            result = tracker.update(image, now=10.)
        assert_near(result.position, teleport.landing, metres)
        yaw = LANDING_YAW[teleport_id]
        assert abs(angle_diff(result.rotation, yaw)) <= degrees
        if camera:
            assert abs(angle_diff(result.camera, yaw)) <= degrees
        # The same without a prior
        tracker = MinimapTracker(teleport.arrival_plane_id)
        tracker.update(image, now=10.)
        assert_near(tracker.update(image, now=10.3).position, teleport.landing, metres)

    @image('map/minimap/landing_wolf_icons.webp')
    def test_wolf(self, main: UI):
        self.check(main.device.image, 1000001)

    @image('map/minimap/landing_yifeng.webp')
    def test_yifeng(self, main: UI):
        self.check(main.device.image, 1000002)

    @image('map/minimap/landing_yuanyan.webp')
    def test_yuanyan(self, main: UI):
        self.check(main.device.image, 1000004)

    @image('map/minimap/landing_huishi.webp')
    def test_huishi(self, main: UI):
        self.check(main.device.image, 1000011)

    @image('map/minimap/village_landing.webp')
    def test_village(self, main: UI):
        # 夏露露村 (200000): the minimap draws the texture as it is, the world turned by 180 degrees.
        # The bright village map hides the view cone
        self.check(main.device.image, 2000001, degrees=15, camera=False)


class TestMinimapBright:
    @image('map/minimap/bright_behind.webp')
    def test_white_rock_behind(self, main: UI):
        # A white crystal right behind the minimap: the scene outside the rim is as bright as the rim
        assert MinimapTracker(PLANE).minimap_visible(main.device.image)
        result = track(main.device.image, (-275.6, -532.5))
        assert_near(result.position, (-275.6, -532.5), 2.0)


class TestMinimapFog:
    @image('map/minimap/fog_edge.webp')
    def test_fog_edge(self, main: UI):
        # Swimming at the edge of unexplored ground north of 灰石遗迹: half the disc is black, a yellow line along it.
        # The big map read the player at (-363.6, -175.3)
        result = track(main.device.image, (-363.6, -175.3), radius=15)
        assert_near(result.position, (-363.6, -175.3), 1.5)
        assert result.local

    @image('map/minimap/fog_edge.webp')
    def test_fog_edge_global(self, main: UI):
        # Without a prior: unknown or right, never wrong
        first, second = track_global(main.device.image)
        if second.position is not None:
            assert_near(second.position, (-363.6, -175.3), 1.5)


class TestMinimapFogCone:
    @image('map/minimap/fog_all.webp')
    def test_cone_on_a_map_never_explored(self, main: UI):
        # 弗利斯城邦 at 探索度 0: the disc is black, no position, but the cone is read on the black for the beacon
        tracker = MinimapTracker(101000)
        tracker.set_plane(101000, position=(-96.3, 1078.2), radius=10)
        result = tracker.update(main.device.image, now=10.)
        assert result.position is None
        assert result.camera is not None and abs(angle_diff(result.camera, 120.)) <= 10

    @image('map/minimap/landing_wolf_icons.webp')
    def test_no_fog_cone_on_explored_ground(self, main: UI):
        tracker = MinimapTracker(PLANE)
        assert tracker.update_camera_fog(tracker.get_minimap(main.device.image)) is None


class TestMinimapUnknown:
    @image('map/minimap/landing_mufeng_fading.webp')
    def test_fading_in(self, main: UI):
        # Right after a teleport the disc is still fading in, the tree behind shows instead of the map
        teleport = Teleport.find(1000013)
        assert track(main.device.image, teleport.landing).position is None
        assert track_global(main.device.image)[1].position is None

    @image('map/minimap/landing_wolf_icons.webp')
    def test_wrong_prior(self, main: UI):
        # The true position is outside of every search window: unknown, not the best wrong place
        x, z = WOLF_NODE.landing
        for angle in range(0, 360, 45):
            prior = (x + 60 * np.sin(np.radians(angle)), z + 60 * np.cos(np.radians(angle)))
            for radius in (8, 20, 40):
                result = track(main.device.image, prior, radius=radius)
                assert result.position is None, f'prior {prior} radius {radius}: {result}'

    @image('map/minimap/bigmap_open.webp')
    def test_bigmap(self, main: UI):
        assert track(main.device.image, (-220., -612.)).position is None
        assert track_global(main.device.image)[1].position is None

    @image('base/menu.webp')
    def test_menu(self, main: UI):
        assert track(main.device.image, (-94.7, -512.8)).position is None
        assert track_global(main.device.image)[1].position is None


def test_map_transform():
    plane = load_map(PLANE)
    u, v = plane.world_to_image(*WOLF_NODE.landing)
    assert np.allclose(plane.image_to_world(u, v), WOLF_NODE.landing)
    # The map is drawn at 0.368 minimap px per texture px, 3.901 texture px per metre
    assert abs(plane.px_per_m - 8192 / 2100 * 0.368) < 0.001
    assert plane.is_walkable(*WOLF_NODE.landing)
    assert not plane.is_walkable(1040., 1000.)


def test_map_transform_matches_plane_keyword():
    # The image is the texture of MapPlane scaled to the minimap: the same offsets from the map centre
    from tasks.map.keywords import MapPlane
    keyword = MapPlane.find(PLANE)
    plane = load_map(keyword)
    tw, th = keyword.texture_size
    for x, z in ((-220., -611.9), (300., 400.), (-900., -1000.)):
        u, v = plane.world_to_image(x, z)
        tu, tv = keyword.world_to_map(x, z)
        ratio = plane.px_per_m / keyword.px_per_m
        assert abs((u - plane.centre_px[0]) - (tu - tw / 2) * ratio) < 1e-6
        assert abs((v - plane.centre_px[1]) - (tv - th / 2) * ratio) < 1e-6


class TestDetectPlane:
    @image('map/minimap/landing_wolf_icons.webp')
    def test_detect(self, main: UI):
        tracker = MinimapTracker()
        assert tracker.detect_plane(main.device.image) == PLANE
        result = tracker.update(main.device.image, now=10.)
        assert_near(result.position, WOLF_NODE.landing, 1.0)

    @image('base/menu.webp')
    def test_detect_none(self, main: UI):
        assert MinimapTracker().detect_plane(main.device.image) is None


class TestTurnedMaps:
    @image('map/minimap/home.webp')
    def test_home(self, main: UI):
        # 家园 (701001): the texture is the world turned by 90 degrees, the minimap draws it as it is
        tracker = MinimapTracker()
        assert tracker.detect_plane(main.device.image) == 701001
        result = tracker.update(main.device.image, now=10.)
        assert_near(result.position, (-66.6, 0.0), 0.5)
        # The joystick forward went to 184 degrees from here
        assert abs(angle_diff(result.camera, 189)) <= 10

    @image('map/minimap/village_running.webp')
    def test_village_running(self, main: UI):
        tracker = MinimapTracker(200000)
        tracker.set_plane(200000, position=(-17.0, -57.5), radius=10)
        result = tracker.update(main.device.image, now=10.)
        assert_near(result.position, (-14.9, -57.7), 0.5)
        assert result.similarity > 0.9

    def test_pending_global_candidate_confirms_on_linear_ridge_with_flying_window(self):
        """A globally unique candidate at (-499.8, 470.7) must not ping-pong forever when 3m ridge margin < 0.03."""
        from tasks.map.minimap.minimap import _Fix
        from tasks.map.resource.const import MINIMAP_CENTER

        mp = load_map(PLANE)
        pos = (-499.8, 470.7)
        u0, v0 = mp.world_to_image(*pos)
        iu0, iv0 = int(round(u0)), int(round(v0))
        cx, cy = MINIMAP_CENTER
        hud = np.zeros((720, 1280, 3), dtype=np.uint8)
        rad = 70
        hud[cy - rad:cy + rad + 1, cx - rad:cx + rad + 1] = mp.image[iv0 - rad:iv0 + rad + 1, iu0 - rad:iu0 + rad + 1]
        # Draw bright minimap rim so minimap_visible() passes
        yy, xx = np.mgrid[0:720, 0:1280]
        rim = np.abs(np.hypot(xx - cx, yy - cy) - 76.5) <= 1.2
        hud[rim] = 245

        tracker = MinimapTracker(PLANE)
        tracker.set_speed_max(26.0)
        tracker.pending = pos
        orig_locate = tracker._locate
        tracker._locate = lambda crop, mask, centre, radius: _Fix(
            position=(-499.7, 470.8), similarity=0.85, inlier=0.72, margin=0.018, border=False
        )
        try:
            res = tracker.update(hud, now=20.0, rotation=False)
        finally:
            tracker._locate = orig_locate
        assert res.position == (-499.7, 470.8)
        assert tracker.pending is None


class TestMinimapNear:
    """
    12061, 12-25 06:58: over the tower of the bridge the pilot knew about where she was, the minimap did not for 45 s.
    The map as it is drawn there, with the bright sky on one side and dark trees on the other shining through.
    """
    PLACE = -504.1, 461.2

    def looks(self, monkeypatch, place, scene, **kwargs):
        monkeypatch.setattr(MinimapTracker, 'minimap_visible', lambda *_: True)
        tracker = MinimapTracker(PLANE)
        r, (cx, cy) = tracker.RADIUS + 12, MINIMAP_CENTER
        x, y = (int(round(v)) for v in tracker.map.world_to_image(*place))
        screen = np.full((720, 1280, 3), 90.)
        screen[cy - r:cy + r + 1, cx - r:cx + r + 1] = tracker.map.image[y - r:y + r + 1, x - r:x + r + 1]
        ys, xs = np.mgrid[0:720, 0:1280]
        sky = (xs - cx > ys - cy)[..., None]
        light = np.clip(np.hypot(xs - cx, ys - cy) / r, 0, 1)[..., None] ** 2 * scene * np.where(sky, 1., .3)
        screen = screen * (1 - light) + np.where(sky, (235, 225, 235), (40, 90, 40)) * light
        screen = np.clip(screen + np.random.default_rng(1).normal(0, 4, screen.shape), 0, 255).astype(np.uint8)
        return [tracker.update(screen, now=now, rotation=False, **kwargs) for now in (10., 10.3)]

    def test_the_scene_shines_through(self, monkeypatch):
        x, z = self.PLACE
        assert [r.position for r in self.looks(monkeypatch, self.PLACE, .52)] == [None, None]
        # Up to 25 m off the place she has by her inputs: she was 16 m off it, 12-25 11:02:27, and never found
        for dx, dz, metres in ((0, 0, 4.), (6, 4, 4.), (-7, 3, 4.), (2, -8, 4.), (-14, 12, 25.), (3, 21, 25.)):
            for result in self.looks(monkeypatch, self.PLACE, .52, near=((x + dx, z + dz), metres, 0.)):
                assert_near(result.position, self.PLACE, 1.)
                assert result.local and result.near and result.margin >= MinimapTracker.MARGIN_LOCAL

    def test_a_wrong_idea_of_where_she_is_finds_nothing(self, monkeypatch):
        x, z = self.PLACE
        for angle in range(0, 360, 60):
            there = x + 30 * np.sin(np.radians(angle)), z + 30 * np.cos(np.radians(angle))
            assert self.looks(monkeypatch, self.PLACE, .52, near=(there, 8., 8.))[0].position is None
