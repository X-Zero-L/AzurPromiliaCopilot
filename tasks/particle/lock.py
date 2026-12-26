"""
Lock-on at a particle camp before every plate is read
"""
import time

from alasio.logger import logger

from module.config.config_file import ConfigFile
from tasks.kibo.plate_view import plate_after
from tasks.map.control.lockon import lock_star
from tasks.map.resource.resource import angle_diff
from tasks.particle.plan import is_elite, target_camp

# What tells a special kibo, or may be the word above its plate
SPECIAL_SIGNS = ('special', 'colour', 'word')
# The view stands still at a lock-on as long as the star is between these x, and turns until it is there: on the looks
# at a locked kibo (JP 12-26) it stood within 1.5 degrees on 125 of 127 with the star inside, the other two were in a
# fight. Of 267 lock-ons 117 ended with the star at one of the edges, x 480 and 800
STAR_INSIDE = 495, 785
# Degrees the bearing of the view, read from the minimap, may be off while it stands. By more than that the places of
# the plates move with it
VIEW_STILL = 3
# A fight that begins so many seconds after a lock-on, with nothing hit yet, may be the lock-on's doing. If something
# that stood here is not known she leaves it
LOCK_NEW_SECONDS = 3
# So many seconds after one, with nothing pressed, it counts. After so many of them lock-on waits for every plate again
LOCK_FIGHT_SECONDS = 10
LOCK_FIGHTS = 3


class ParticleLock:
    """
    Mixin of ParticleFarm, before FieldCombat in the bases.

    With one lock-on held for 8 times 30 s nobody at a camp began a fight (JP 12-26, nothing hit, the own kibo away),
    where no kibo does so by its behaviour in the game (ParticleCamp.wary): 雾粘蛙, that walk away from her, and
    小黑小白, that do nothing. There lock-on does not wait for the plate that is not read yet nor for a turn to a kibo
    aside, so the look that reads them all is the one that attacks. Nothing is hit before that, by her or by the own
    kibo.

    The 71 visits to such camps of 12-25 and 12-26, their looks given to both orders: a hit on 26 instead of 19.
    """

    # If nobody here begins a fight by itself, if lock-on may come first, and if it did from here, or a look right
    # before it was not clear
    _particle_lock_calm = False
    _particle_lock_first = False
    _particle_lock_used = False
    # Lock-ons of this visit that came before every plate was read
    _particle_locks = 0
    # time.time() of the last lock-on of this visit, and if she stands as she did then
    _particle_lock_at = 0.
    _particle_lock_still = False
    # Screenshot from before a lock-on, until the next look
    _particle_lock_before = None
    # If a lock-on is tapped now, and looks in a row at its star since
    _particle_locking = False
    _particle_lock_stars = 0
    # (time of the picture, if every plate on it and before it was read) of the looks before the fight
    _particle_known = ()
    # The fights that began after a lock-on, of every run
    _particle_lock_fights = None

    def particle_lock_reset(self, target):
        """
        Args:
            target (RouteTarget | None): The camp of this visit
        """
        camp = target_camp(target) if target is not None else None
        self._particle_lock_calm = (camp is not None and not is_elite(target) and not camp.wary
                                    and len(self.particle_lock_fights()) < LOCK_FIGHTS)
        self._particle_lock_first = self._particle_lock_calm
        self._particle_lock_used = self._particle_lock_still = False
        self._particle_locks, self._particle_lock_at = 0, 0.
        self._particle_lock_before = None
        self._particle_known = ()

    def particle_lock_fights(self):
        """
        Returns:
            list[list]: [time, camp, seconds after the lock-on] of the fights that began right after one with nothing
                pressed
        """
        if self._particle_lock_fights is None:
            self._particle_lock_fights = list(ConfigFile(self.config, 'lock_fights').load().get('fights') or [])
            if len(self._particle_lock_fights) >= LOCK_FIGHTS:
                logger.info(f'Lock-on waits for every plate, {len(self._particle_lock_fights)} fights began after one')
        return self._particle_lock_fights

    def particle_lock_look(self, star):
        """
        The first look after a lock-on: where the plates that were not read are now

        Args:
            star (tuple[int, int] | None): lock_star()
        """
        before, self._particle_lock_before = self._particle_lock_before, None
        if before is None:
            return
        # Read by the same map, with her at the same place
        old, new = (self.minimap.update(image, rotation=False).camera for image in (before, self.device.image))
        degree = None if None in (old, new) else angle_diff(new, old)
        if (star is not None and STAR_INSIDE[0] <= star[0] <= STAR_INSIDE[1]
                and (degree is None or abs(degree) <= VIEW_STILL)):
            return
        logger.info(f'Camp: the lock-on turned the view, {"not known how far" if degree is None else f"{degree:.0f}°"}')
        places = self.particle_places(degree)
        self.particle_tracks_lost()
        self.particle_places_set(places)

    def particle_places(self, degree):
        """
        Args:
            degree (float | None): The view turns by, None if that is not known

        Returns:
            list[tuple]: (plate, where it is then or None, reads) of the plates that were not read
        """
        return [(plate, degree is not None and plate.size and plate_after(plate.x, plate.y, plate.size, degree) or None,
                 plate.reads) for plate in self._particle_unsure if plate.x is not None]

    @staticmethod
    def particle_places_set(places):
        for plate, place, reads in places:
            (plate.x, plate.y), plate.reads = place or (None, None), reads if place else 0

    def is_particle_lock_ready(self):
        """
        Returns:
            bool: If the last look showed a kibo of the camp, or one that was not read, and nothing that may be special
        """
        gate, image = self._particle_gate, self.device.image
        if gate is None or gate.doubt or self._particle_covered is not None \
                or any(plate.word for plate in self._particle_unsure):
            return False
        readings = [gate.reading(image, plate) for plate in self._particle_shown]
        return (not any(why in SPECIAL_SIGNS for _, _, why in readings)
                and any(not species or species in gate.names.values() for species, _, _ in readings))

    def is_field_lock_early(self):
        return (self._particle_lock_first and not self._particle_lock_used and self.is_particle_lock_ready()
                and not self.particle_time_over() and not self.is_particle_elsewhere())

    def is_field_lock_clear(self):
        # A whole look: names, the word SPECIAL and its marks on the picture right before the tap
        near = self.field_kibo_plates()
        if near:
            self._field_kibo_at = time.time()
        clear = self.minimap.minimap_visible(self.device.image) and self.is_particle_lock_ready()
        # Not a second time from here
        self._particle_lock_used = True
        self._particle_locks += clear
        return clear

    def field_lock_on(self):
        before = self.device.image
        self._particle_lock_stars = 0
        self._particle_lock_used = True
        self._particle_lock_at, self._particle_lock_still = time.time(), True
        self._particle_locking = True
        try:
            super().field_lock_on()
        finally:
            self._particle_locking = False
        if not self._field_lock_kept:
            self._particle_lock_before = before

    def is_field_lock_seen(self):
        star = lock_star(self.device.image)
        inside = star is not None and STAR_INSIDE[0] <= star[0] <= STAR_INSIDE[1]
        self._particle_lock_stars = self._particle_lock_stars + 1 if inside else 0
        return self._particle_lock_stars >= 2

    def field_start(self, plates, locked):
        gate = self._particle_gate
        if (locked and self._particle_lock_first and gate is not None
                and gate.locked and gate.locked not in gate.names.values()):
            logger.info(f'Camp: {gate.nearest[0]} of no camp here is locked on, let go')
            self._particle_lock_first = self._field_lock_new = False
            self.particle_let_go()
            self._field_idle = True
            return False
        return super().field_start(plates, locked)

    def is_field_lock_fight(self):
        if self._particle_gate is None or not self._particle_lock_calm or not self._particle_lock_at \
                or self._particle_hit_at >= self._particle_lock_at:
            return False
        # It began after the last picture without a sign of it
        seconds = max(self._field_calm_at - self._particle_lock_at, 0.)
        if seconds > LOCK_FIGHT_SECONDS:
            return False
        known = next((known for at, known in reversed(self._particle_known) if at <= self._field_calm_at), False)
        leave = seconds <= LOCK_NEW_SECONDS and not known
        if self._particle_lock_still:
            fights = self.particle_lock_fights()
            fights.append([time.strftime('%Y-%m-%d %H:%M:%S'), self._particle_gate.label, round(seconds, 1)])
            ConfigFile(self.config, 'lock_fights').save({'fights': fights})
        logger.attr('ParticleLockFight', f'{self._particle_gate.label}, a fight {seconds:.1f}s after the lock-on, '
                                         f'nothing hit, {"stood still" if self._particle_lock_still else "moved"}, '
                                         f'{"all plates read" if known else "not every plate read"}, '
                                         f'{"left" if leave else "fought"}, '
                                         f'{len(self.particle_lock_fights())} of {LOCK_FIGHTS} until lock-on waits '
                                         f'for every plate again')
        return leave
