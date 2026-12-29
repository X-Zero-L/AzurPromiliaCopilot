"""
What the plates at a particle camp say before its fight
"""
import numpy as np
from alasio.logger import logger

from module.base.lang import game_lang
from tasks.explore.minigames.challenge_plates import PlateGate
from tasks.kibo.plate import plate_scale
from tasks.kibo.plate_tracks import PlateTracks
from tasks.kibo.shiny import WORD_COLOUR, WORD_COLOURS_PROVEN, WORD_SECONDS, word_colours

# What hides a name: a leaf or a lamp before it, the edge of the picture. Not a sign of a special kibo ('special',
# 'colour'), nor what may be the word above its plate ('word') or a tag before its name ('place')
HIDDEN = ('size', 'edge', 'icon', 'no name', 'text')
# Looks, each at another picture, that have to find nothing of the word above a plate before it counts as proven, and
# WORD_SECONDS from the first to the last of them
EMPTY_LOOKS = 3


class CampGate(PlateGate):
    """
    Before the fight a plate that was surely read stays read on the looks after it, while it is certainly the same one
    (PlateTracks). On 12-26 one plate in the picture that was not read held 14 of 23 visits back, and most of the time
    it had been read a look before.

    Only an ordinary name stays. What tells a special kibo counts on the look that shows it, and nothing read before
    or after it counts for longer than its own look in this visit. What may be the word above a plate, the only sign of
    a 闪光 kibo, takes away what was read of that plate. If only the background looks like it, with nothing to read
    there and none of the colours behind that word (word_colours()), the name counts, and the plate is proven after
    EMPTY_LOOKS. A look that shows them ends that for this plate.
    """

    def __init__(self, species, label):
        super().__init__(None, species=species, label=label)
        # The planned camp is the confirmation, there is no objective HUD
        self.confirmed = True
        self.tracks = PlateTracks()
        # (screenshot, {icon of a plate: PlateTrack}) of the last look()
        self._tracked = (None, {})
        # Why no reading stays with its plate any more in this visit
        self.doubt = ''
        # Plates of the last look() that count as read by a look before
        self.carried = 0
        # (screenshot, {icon of a plate: (species, name)}) whose word was taken back on the last look()
        self._empty = (None, {})
        self._pixels = None

    def look(self, image, shown, plates):
        """
        A look before the fight, once for each, before anything asks what a plate is.

        Args:
            image (np.ndarray): Screenshot
            shown (float): time.time() of it
            plates (list[KiboPlate]):
        """
        tracks = self.tracks.look(
            shown, [(plate.icon, plate_scale(image, plate) or plate.scale) for plate in plates])
        self._tracked = image, {plate.icon: track for plate, track in zip(plates, tracks)}
        self._empty = image, {}
        pixels = image[::8, ::8].copy()
        fresh, self._pixels = self._pixels is None or not np.array_equal(pixels, self._pixels), pixels
        self.carried = 0
        for plate, track in zip(plates, tracks):
            species, name, why = super().reading(image, plate)
            if why == 'word' and self._is_word_empty(image, plate, plates, track, name):
                species, why = self.known[name], ''
                self._empty[1][plate.icon] = species, name
                if not track.empty_at:
                    track.empty_at, track.proven = shown, False
            elif track.empty_at and why != 'word':
                self._word_seen(image, plate, plates, track)
                if track.coloured:
                    track.proven, track.first, track.empty, track.empty_at = False, shown, 0, 0.
            if species and track.empty_at:
                track.empty += fresh
            if why in ('special', 'colour'):
                self.particle_doubt(f'{why} at {plate}')
            elif species and track.species and track.species != species:
                self.particle_doubt(f'{track.name} is read as {name} now')
            elif species:
                track.species, track.name = species, name
                track.proven |= shown - track.first >= WORD_SECONDS and self._is_empty_long(track, shown)
            elif why == 'word':
                track.proven, track.first, track.empty, track.empty_at = False, shown, 0, 0.
            elif track.proven and why in HIDDEN and not self.doubt:
                self.carried += 1
                logger.info(f'{self.label}: {track.name} at {plate.icon} is not read ({why}), it was a look before')
        if self.doubt:
            self.carried = 0

    def _is_word_empty(self, image, plate, plates, track, name):
        """
        Args:
            track (PlateTrack): Of the plate. Remembers if the colours of the word were seen once
            name (str): Read on it

        Returns:
            bool: If what may be the word SPECIAL above a plate is surely something else on this picture
        """
        colours = self._word_seen(image, plate, plates, track)
        empty = (colours is not None and not track.coloured and not self.doubt and name in self.known
                 and game_lang() in WORD_COLOURS_PROVEN)
        shares = 'not in the open' if colours is None else 'teal {:.2f}, purple {:.2f}'.format(*colours)
        logger.info(f'{self.label}: above {name} at {plate.icon}: {shares}, '
                    f'{"nothing" if empty else "may be the word"}')
        return empty

    @staticmethod
    def _word_seen(image, plate, plates, track):
        """
        Returns:
            tuple[float, float] | None: word_colours(), its track remembers if they were enough for the word
        """
        colours = word_colours(image, plate, plates)
        track.coloured |= colours is not None and max(colours) >= WORD_COLOUR
        return colours

    @staticmethod
    def _is_empty_long(track, shown):
        return not track.empty_at or track.empty >= EMPTY_LOOKS and shown - track.empty_at >= WORD_SECONDS

    def is_empty_early(self, image, plates):
        """
        Returns:
            bool: If the word above one of them was taken back on this look or before, on too few looks for a hit
        """
        return any((track := self._track(image, plate)) is not None and track.empty_at and not track.proven
                   for plate in plates)

    def is_word_taken(self, image, icon):
        """
        Returns:
            bool: If the plate there counts as read on this look because the word above it was taken back
        """
        return self._empty[0] is image and icon in self._empty[1]

    def is_word_coloured(self, image, plate):
        """
        Returns:
            bool: If this look or one before showed the colours of the word above the plate
        """
        return self._tracked[0] is image and (track := self._tracked[1].get(plate.icon)) is not None and track.coloured

    def is_word_empty(self, image, plate, plates):
        """
        For a screenshot that was no look()

        Args:
            plates (list[KiboPlate]): Every plate on it

        Returns:
            bool: If the plate is one of the last looks whose word was taken back, and nothing is there on this one
                either. Every plate it can be was proven
        """
        near = self.tracks.near(plate.icon, plate_scale(image, plate) or plate.scale)
        if self.doubt or not any(track.empty_at for track in near) or not all(track.proven for track in near):
            return False
        colours = word_colours(image, plate, plates)
        return colours is not None and max(colours) < WORD_COLOUR

    def particle_doubt(self, why):
        if not self.doubt:
            logger.info(f'{self.label}: {why}, each look counts for itself here')
        self.doubt = self.doubt or why

    def reading(self, image, plate):
        read = super().reading(image, plate)
        if read[2] == 'word' and not self.doubt and self.is_word_taken(image, plate.icon):
            return *self._empty[1][plate.icon], ''
        track = self._track(image, plate)
        if read[2] in HIDDEN and track is not None and track.proven:
            return track.species, track.name, ''
        return read

    def is_proven(self, image, plates):
        """
        Args:
            image (np.ndarray): Screenshot
            plates (list[KiboPlate]): Every plate on it

        Returns:
            bool: If each of them is certainly one that was surely read a while after it first showed. False for a
                screenshot that was no look()
        """
        return bool(plates) and all((track := self._track(image, plate)) is not None and track.proven
                                    for plate in plates)

    def _track(self, image, plate):
        return None if self.doubt or self._tracked[0] is not image else self._tracked[1].get(plate.icon)
