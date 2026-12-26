"""The view cone of the minimap read in two rings, where another icon covers one of them."""
import math
from copy import copy

import numpy as np
from alasio.logger import logger

from tasks.map.resource.resource import angle_diff

# Frames in a row the inner rings may give no view while she stands: on 842 frames 2 to 4 in 100 had none in a ring, or
# one more than 10 degrees off (12-26), and a step ended on the first of them. No view is also one that was read and not
# believed: rings that do not agree, an arrow or a place that does not fit, a view far from the one expected
UNREAD = 8


class Blinks:
    """The frames in a row on which the inner rings gave no view"""

    def __init__(self, pl, most=UNREAD):
        self.pl = pl
        self.most = most
        self.count = 0

    def passes(self, view):
        """
        Returns:
            bool: If this frame has no view and the next one is to be read. False with a view and after too many without
        """
        if view is not None:
            if self.count:
                logger.info(f'Minigame pl={self.pl}: a view again after {self.count} frames without one')
            self.count = 0
            return False
        self.count += 1
        if self.count == 1:
            logger.info(f'Minigame pl={self.pl}: no view in the inner rings, the next frame is read')
        if self.count > self.most:
            logger.info(f'Minigame pl={self.pl}: no view on {self.count} frames in a row')
        return self.count <= self.most


def cones(tracker, image, fix):
    # Refit the patch within the existing local fix. Never advance the
    # minimap a second time or change the shared navigation controller.
    crop = np.ascontiguousarray(tracker.get_minimap(image))
    match = tracker._locate(crop, tracker.get_mask(crop), fix.position, 0.)
    if (not match or match.border or match.similarity < .86 or match.inlier < .6
            or math.dist(match.position, fix.position) > .15):
        return None, None
    local = copy(tracker)
    local.CONE_RADIUS = (14, 30)
    inner = local.update_camera(match)
    if inner is None:
        return None, None
    inner = local.map.screen_to_bearing(inner)
    if abs(angle_diff(inner, fix.camera)) < 70.:
        return inner, None
    # At 09:11:01 the larger annulus gave 356°, the outer band
    # 352°, the inner one 197°. The following 6.4 m implied 197°
    # including the controller's -3° cone offset.
    local.CONE_RADIUS = (31, 56)
    outer = local.update_camera(match)
    return inner, local.map.screen_to_bearing(outer) if outer is not None else None
