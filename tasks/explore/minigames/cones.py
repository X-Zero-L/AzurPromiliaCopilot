"""The view cone of the minimap read in two rings, where another icon covers one of them."""
import math
from copy import copy

import numpy as np

from tasks.map.resource.resource import angle_diff

# Frames in a row the inner rings may give no answer while she stands: on 842 frames 2 to 4 in 100 had none in a ring,
# or one more than 10 degrees off (12-26), and a step ended on the first of them
UNREAD = 8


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
