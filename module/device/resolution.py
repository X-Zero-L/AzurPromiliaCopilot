"""
Map a device screen of any resolution to APC's 1280x720 logical space.

All APC templates and click coordinates are made for 1280x720 landscape. A phone or emulator with
another resolution (e.g. 2400x1080) renders the same 16:9 game UI in the center of the display, so
the frame is center-cropped to 16:9 and scaled to 1280x720, and logical touch coordinates are mapped
back with the same transform.
"""
from dataclasses import dataclass

import cv2
import numpy as np

SCREEN_SIZE = (1280, 720)


@dataclass(frozen=True)
class ScreenTransform:
    """
    How a raw landscape screenshot maps to the 1280x720 logical screen.
    """
    source_size: tuple
    crop_box: tuple

    def to_source(self, x, y):
        """
        Convert a logical 1280x720 point to a pixel on the raw screenshot / device display.

        Args:
            x (int, float):
            y (int, float):

        Returns:
            tuple[float, float]:
        """
        cx, cy, cw, ch = self.crop_box
        sx = cx + float(x) * cw / SCREEN_SIZE[0]
        sy = cy + float(y) * ch / SCREEN_SIZE[1]
        sx = min(max(sx, float(cx)), float(cx + cw - 1))
        sy = min(max(sy, float(cy)), float(cy + ch - 1))
        return sx, sy


def fit_to_screen(image):
    """
    Normalize a landscape frame to 1280x720 with a centered 16:9 crop (no stretching).

    Portrait frames are returned unchanged with no transform, they are handled by orientation logic.

    Args:
        image (np.ndarray): RGB image

    Returns:
        tuple[np.ndarray, ScreenTransform | None]: Normalized image and its coordinate transform
    """
    height, width = image.shape[:2]
    if width < height:
        return image, None

    screen_width, screen_height = SCREEN_SIZE
    if (width, height) == SCREEN_SIZE:
        return image, ScreenTransform((width, height), (0, 0, width, height))

    if width * screen_height > height * screen_width:
        # Wider than 16:9 (e.g. 2400x1080 / 2340x1080), keep the full height and crop the sides
        crop_height = height
        crop_width = min(width, max(screen_width, round(height * screen_width / screen_height)))
    else:
        # Taller than 16:9 (e.g. 1920x1200), keep the full width and crop top & bottom
        crop_width = width
        crop_height = min(height, max(screen_height, round(width * screen_height / screen_width)))

    crop_x = (width - crop_width) // 2
    crop_y = (height - crop_height) // 2
    cropped = image[crop_y:crop_y + crop_height, crop_x:crop_x + crop_width]
    if (crop_width, crop_height) != SCREEN_SIZE:
        interp = cv2.INTER_AREA if crop_width > screen_width or crop_height > screen_height else cv2.INTER_LINEAR
        cropped = cv2.resize(cropped, SCREEN_SIZE, interpolation=interp)
    return cropped, ScreenTransform((width, height), (crop_x, crop_y, crop_width, crop_height))
