"""
What the plates at a particle camp say before its fight
"""
from alasio.logger import logger

from tasks.explore.minigames.challenge_plates import PlateGate
from tasks.kibo.plate import plate_scale
from tasks.kibo.plate_tracks import PlateTracks
from tasks.kibo.shiny import WORD_SECONDS

# What hides a name: a leaf or a lamp before it, the edge of the picture. Not a sign of a special kibo ('special',
# 'colour'), nor what may be the word above its plate ('word') or a tag before its name ('place')
HIDDEN = ('size', 'edge', 'icon', 'no name', 'text')
# What a light spot behind a plate or a letter misread makes of one that is surely plain
FLICKERS = ('word', 'place')


class CampGate(PlateGate):
    """
    Before the fight a plate that was surely read stays read on the looks after it, while it is certainly the same one
    (PlateTracks). On 12-26 one plate in the picture that was not read held 14 of 23 visits back, and most of the time
    it had been read a look before.

    Only an ordinary name stays. What tells a special kibo counts on the look that shows it, and nothing read before
    or after it counts for longer than its own look in this visit. What may be the word above a plate, the only sign of
    a 闪光 kibo, takes away what was read of that plate.

    Not of one that is `clear` (PlateTrack): the word stays above its plate once it is there, so what is light behind
    a plate with nothing above it on CLEAR_LOOKS looks is no word. Nothing is hit on that look (is_flicker()), and none
    after it is held back by it. On 12-29 such looks began 129 of the 275 waits of a player's run, each of 20 s.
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
        # Places of those of it that are clear, with what may be a word on this look
        self.flickers = ()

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
        self.carried = 0
        self.flickers = ()
        for plate, track in zip(plates, tracks):
            species, name, why = super().reading(image, plate)
            if why in ('special', 'colour'):
                self.particle_doubt(f'{why} at {plate}')
            elif species and track.species and track.species != species:
                self.particle_doubt(f'{track.name} is read as {name} now')
            elif species:
                track.species, track.name = species, name
                track.proven |= shown - track.first >= WORD_SECONDS
                track.read_clear(shown)
            elif why in FLICKERS and track.clear and not self.doubt:
                track.flicker = True
                self.flickers += plate.icon,
                logger.info(f'{self.label}: {track.name} at {plate.icon} may have something written on it ({why}), '
                            f'{track.clears} looks before it was plain: no hit on this look')
            elif why == 'word':
                track.proven, track.first = False, shown
            elif track.proven and not track.flicker and why in HIDDEN and not self.doubt:
                self.carried += 1
                logger.info(f'{self.label}: {track.name} at {plate.icon} is not read ({why}), it was a look before')
        if self.doubt:
            self.carried, self.flickers = 0, ()

    def particle_doubt(self, why):
        if not self.doubt:
            logger.info(f'{self.label}: {why}, each look counts for itself here')
        self.doubt = self.doubt or why

    def reading(self, image, plate):
        read = super().reading(image, plate)
        track = self._track(image, plate)
        if read[2] in HIDDEN and track is not None and track.proven and not track.flicker:
            return track.species, track.name, ''
        return read

    def is_flicker(self, image, plate):
        """
        Returns:
            bool: If nothing may be hit on this look for what may be written on a plate, and it is no reason to wait
                longer: it was plain on the looks before
        """
        return self._tracked[0] is image and plate.icon in self.flickers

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
