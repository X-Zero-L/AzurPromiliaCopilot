"""
The plates around her from one look to the next, while she stands still. A plate is read on 6 looks of 10 only (802
plates of 12-25 and 12-26): a leaf before it, a lamp behind it. So what was surely read on one look counts on the
next ones, as long as it is certainly the same plate.

Whether it is the same one is told by its place alone. On two looks up to LINK_SECONDS apart 252 of 404 plates were
at most LINK_PX from where one was, with no other one of its size near enough to be mixed up with it. 167 of them
had a name on both looks, and none had another one. Plates that cross or come near each other start again as unread,
and so does every one after a walk, a turn of the view or a tap on lock-on, which turns it too.
"""
import math
from dataclasses import dataclass

LINK_PX = 100
LINK_SECONDS = 2.
# The next plate, before and now, is this many times as far off, and so many px for every second between the two looks:
# with twice as far 1 of 187 links was wrong
ALONE_TIMES = 3
ALONE_SPEED = 133.
# How much larger or smaller the same plate may be a look later
LINK_SCALE = 1.4


@dataclass
class PlateTrack:
    # Where it was last
    icon: tuple
    scale: float
    # time.time() of the pictures of the first and of the last look that showed it
    first: float
    last: float
    # KiboSpecies id and name, once a look surely read it as an ordinary kibo with nothing written above it
    species: int = 0
    name: str = ''
    # If such a look came late enough, the word SPECIAL shows a moment after its plate (shiny.WORD_SECONDS): it counts
    # as read on looks that do not read it then
    proven: bool = False
    # Looks at another picture than before since the first one that found nothing of the word SPECIAL where it was
    # doubtful (gate.CampGate), when that one was, 0 if none did, and if one look showed its colours
    empty: int = 0
    empty_at: float = 0.
    coloured: bool = False


class PlateTracks:
    def __init__(self):
        self.tracks = []
        # The most plates on one look since she stands here
        self.most = 0

    def look(self, now, plates):
        """
        Args:
            now (float): When the picture was taken
            plates (list[tuple[tuple, float]]): Place of the icon and scale of every plate on it

        Returns:
            list[PlateTrack]: One for each of them, a new one where it is not certain which one it was
        """
        live = [track for track in self.tracks if now - track.last <= LINK_SECONDS]
        seen = []
        for icon, scale in plates:
            like = [track for track in live if _is_like(track.scale, scale)]
            track = min(like, key=lambda t: math.dist(t.icon, icon), default=None)
            if track is not None:
                off = math.dist(track.icon, icon)
                others = [math.dist(icon, other.icon) for other in like if other is not track]
                others += [math.dist(track.icon, place) for place, size in plates
                           if place is not icon and _is_like(track.scale, size)]
                if off > LINK_PX or min(others, default=math.inf) < max(ALONE_TIMES * off,
                                                                        ALONE_SPEED * (now - track.last)):
                    track = None
            seen.append(track or PlateTrack(icon, scale, now, now))
        for track, (icon, scale) in zip(seen, plates):
            track.icon, track.scale, track.last = icon, scale, now
        self.tracks = [track for track in live if not any(track is other for other in seen)] + seen
        self.most = max(self.most, len(plates))
        return seen

    def near(self, icon, scale):
        """
        Returns:
            list[PlateTrack]: Those of the last looks that may be a plate there
        """
        return [track for track in self.tracks if _is_like(track.scale, scale)
                and math.dist(track.icon, icon) <= LINK_PX]

    def moved(self):
        """She walked, or the view turned: what is seen next may be any of them"""
        self.tracks, self.most = [], 0


def _is_like(scale, other):
    return max(scale, other) <= LINK_SCALE * min(scale, other)
