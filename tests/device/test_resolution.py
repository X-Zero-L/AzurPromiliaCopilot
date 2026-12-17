import cv2
import numpy as np

from module.device.control import TouchBuilder
from module.device.resolution import SCREEN_SIZE, ScreenTransform, fit_to_screen
from module.device.screenshot import Screenshot


def gradient(width, height):
    y, x = np.mgrid[0:height, 0:width]
    return np.stack([x % 256, y % 256, (x // 8 + y // 8) % 256], axis=-1).astype(np.uint8)


class TestFitToScreen:
    def test_exact_screen_is_unchanged(self):
        image = gradient(*SCREEN_SIZE)
        result, transform = fit_to_screen(image)
        assert result is image
        assert transform == ScreenTransform((1280, 720), (0, 0, 1280, 720))
        assert transform.to_source(640, 360) == (640.0, 360.0)

    def test_ultrawide_phone_center_crops_sides(self):
        image = gradient(2400, 1080)
        result, transform = fit_to_screen(image)
        assert result.shape == (720, 1280, 3)
        expected = cv2.resize(image[:, 240:2160], SCREEN_SIZE, interpolation=cv2.INTER_AREA)
        assert np.array_equal(result, expected)
        assert transform.source_size == (2400, 1080)
        assert transform.crop_box == (240, 0, 1920, 1080)
        assert transform.to_source(640, 360) == (1200.0, 540.0)
        assert transform.to_source(0, 0) == (240.0, 0.0)

    def test_16_9_full_resize(self):
        image = gradient(1920, 1080)
        result, transform = fit_to_screen(image)
        assert result.shape == (720, 1280, 3)
        assert transform.crop_box == (0, 0, 1920, 1080)
        assert transform.to_source(0, 0) == (0.0, 0.0)
        assert transform.to_source(640, 360) == (960.0, 540.0)

    def test_taller_than_16_9_crops_top_and_bottom(self):
        image = gradient(1920, 1200)
        result, transform = fit_to_screen(image)
        assert result.shape == (720, 1280, 3)
        assert transform.crop_box == (0, 60, 1920, 1080)
        assert transform.to_source(0, 0) == (0.0, 60.0)
        assert transform.to_source(640, 360) == (960.0, 600.0)

    def test_smaller_16_9_is_upscaled(self):
        image = gradient(960, 540)
        result, transform = fit_to_screen(image)
        assert result.shape == (720, 1280, 3)
        assert transform.crop_box == (0, 0, 960, 540)

    def test_portrait_is_not_normalized(self):
        image = gradient(1080, 2400)
        result, transform = fit_to_screen(image)
        assert result is image
        assert transform is None


class TestScreenshotTransform:
    def test_normalize_and_map_touch(self):
        dev = object.__new__(Screenshot)
        result = dev._normalize_screen(gradient(2400, 1080))
        assert result.shape == (720, 1280, 3)
        assert dev.to_device_point(640, 360) == (1200, 540)
        assert dev.to_device_point(0, 0) == (240, 0)

    def test_no_transform_is_identity(self):
        dev = object.__new__(Screenshot)
        assert dev.to_device_point(123, 456) == (123, 456)


class TouchStub:
    def __init__(self, transform):
        self.transform = transform

    def to_device_point(self, x, y):
        x, y = self.transform.to_source(x, y)
        return int(round(x)), int(round(y))


class TestTouchTransform:
    def test_touch_builder_maps_to_device_pixels(self):
        transform = ScreenTransform((2400, 1080), (240, 0, 1920, 1080))
        builder = TouchBuilder(TouchStub(transform))
        builder.down(640, 360).move(10, 20).up()
        assert builder.commands == [
            'd 0 1200 540 100\n',
            'm 0 255 30 100\n',
            'u 0\n',
        ]

    def test_touch_builder_without_transform_keeps_coordinates(self):
        class PlainDevice:
            pass

        builder = TouchBuilder(PlainDevice())
        builder.down(100, 200).move(300, 400)
        assert builder.commands == [
            'd 0 100 200 100\n',
            'm 0 300 400 100\n',
        ]
