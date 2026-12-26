import cv2
import numpy as np


def circle_mask(radius, inner=0):
    """
    Args:
        radius (int): Outer radius, the mask is (2 * radius + 1) square
        inner (int): Inner radius, pixels closer than this are excluded

    Returns:
        np.ndarray: uint8, 1 inside the annulus
    """
    yy, xx = np.mgrid[-radius:radius + 1, -radius:radius + 1]
    rr = xx * xx + yy * yy
    return ((rr <= radius * radius) & (rr >= inner * inner)).astype(np.uint8)


def polar_grid(radius, centre=(0., 0.)):
    """
    Args:
        radius (int):
        centre (tuple[float, float]): Measure from here, pixels right of and below the pixel in the middle

    Returns:
        tuple[np.ndarray, np.ndarray]: Distance to the centre and bearing (degrees, 0 is up, clockwise)
            of each pixel of a (2 * radius + 1) square
    """
    yy, xx = np.mgrid[-radius:radius + 1, -radius:radius + 1].astype(np.float32)
    xx, yy = xx - centre[0], yy - centre[1]
    rr = np.sqrt(xx * xx + yy * yy)
    theta = (np.degrees(np.arctan2(xx, -yy)) + 360) % 360
    return rr, theta


def glyph_mask(image, threshold=200, dilate=5):
    """
    White glyphs and outlines of the map icons, the rim of the minimap

    Args:
        image (np.ndarray): RGB
        threshold (int): A pixel is white if all of its channels reach this
        dilate (int): Grow the glyphs by this kernel size, icons have dark outlines around the white

    Returns:
        np.ndarray: uint8, 1 on the glyphs
    """
    mask = (image.min(axis=2) >= threshold).astype(np.uint8)
    if dilate > 1:
        mask = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (dilate, dilate)))
    return mask


def fog_mask(image, level=45, edge=9):
    """
    Unexplored ground of the minimap: drawn black, with a yellow line along its edge

    Args:
        image (np.ndarray): RGB
        level (int): A pixel is black if all of its channels are below this
        edge (int): Grow the black by this kernel size, over the yellow line

    Returns:
        np.ndarray: uint8, 1 on the fog and its edge
    """
    dark = (image.max(axis=2) < level).astype(np.uint8)
    # Dark specks of the map or of icon outlines are not fog
    dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    if not dark.any():
        return dark
    return cv2.dilate(dark, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (edge, edge)))


def match_masked(image, template, mask):
    """
    Masked TM_CCOEFF_NORMED, flat areas give 0 instead of nan / inf

    Args:
        image (np.ndarray): Search image, uint8, 1 or 3 channels
        template (np.ndarray): Same channels as image
        mask (np.ndarray): uint8 0/1, the shape of template without channels

    Returns:
        np.ndarray: float32 result
    """
    if template.ndim == 3:
        mask = cv2.merge([mask] * template.shape[2])
    result = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED, mask=mask)
    result = np.nan_to_num(result, nan=0., posinf=0., neginf=0.)
    np.clip(result, -1, 1, out=result)
    return result


def subpixel_peak(result, loc):
    """
    Quadratic fit of the 3x3 neighbourhood of a peak

    Args:
        result (np.ndarray):
        loc (tuple[int, int]): (x, y) of the peak

    Returns:
        tuple[float, float]: (x, y) of the refined peak
    """
    x, y = loc
    h, w = result.shape[:2]
    dx = dy = 0.
    if 0 < x < w - 1:
        l, c, r = result[y, x - 1], result[y, x], result[y, x + 1]
        denom = l - 2 * c + r
        if denom < 0:
            dx = float(np.clip(0.5 * (l - r) / denom, -0.5, 0.5))
    if 0 < y < h - 1:
        t, c, b = result[y - 1, x], result[y, x], result[y + 1, x]
        denom = t - 2 * c + b
        if denom < 0:
            dy = float(np.clip(0.5 * (t - b) / denom, -0.5, 0.5))
    return x + dx, y + dy


def local_maxima(result, count, exclude):
    """
    The highest peaks of a result, each at least `exclude` pixels away from the others

    Returns:
        list[tuple[float, tuple[int, int]]]: (value, (x, y)), highest first
    """
    result = result.copy()
    h, w = result.shape[:2]
    peaks = []
    for _ in range(count):
        _, value, _, loc = cv2.minMaxLoc(result)
        if value <= -1:
            break
        peaks.append((float(value), loc))
        x, y = loc
        result[max(0, y - exclude):min(h, y + exclude + 1), max(0, x - exclude):min(w, x + exclude + 1)] = -1
    return peaks


def crop_padded(image, x1, y1, x2, y2, value=0):
    """
    Crop that pads with `value` where the area leaves the image

    Returns:
        np.ndarray:
    """
    h, w = image.shape[:2]
    if 0 <= x1 and 0 <= y1 and x2 <= w and y2 <= h:
        return image[y1:y2, x1:x2]
    shape = (y2 - y1, x2 - x1) + image.shape[2:]
    out = np.full(shape, value, dtype=image.dtype)
    sx1, sy1, sx2, sy2 = max(x1, 0), max(y1, 0), min(x2, w), min(y2, h)
    if sx1 < sx2 and sy1 < sy2:
        out[sy1 - y1:sy2 - y1, sx1 - x1:sx2 - x1] = image[sy1:sy2, sx1:sx2]
    return out


def rotate_icon(icon, angle, scale, size):
    """
    Args:
        icon (np.ndarray): RGBA, pointing up
        angle (float): Degrees clockwise
        scale (float):
        size (int): Output size, the icon centre goes to the output centre

    Returns:
        np.ndarray: float32 RGBA
    """
    h, w = icon.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), -angle, scale)
    matrix[0, 2] += size / 2 - w / 2
    matrix[1, 2] += size / 2 - h / 2
    return cv2.warpAffine(icon.astype(np.float32), matrix, (size, size), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))


def circular_window_mean(profile, width):
    """
    Mean over a circular window

    Args:
        profile (np.ndarray): Shape (n,), values per angle bin
        width (int): Window size in bins

    Returns:
        np.ndarray: Shape (n,), mean of the window centred on each bin
    """
    n = len(profile)
    extended = np.concatenate([profile, profile, profile])
    cumsum = np.concatenate([[0.], np.cumsum(extended)])
    half = width // 2
    index = np.arange(n) + n
    return (cumsum[index + width - half] - cumsum[index - half]) / width
