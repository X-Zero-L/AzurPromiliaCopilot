"""
Where a special kibo was seen and not caught: kept over a failed task and a restart of the game, for the next task that
walks. One stays: seen 12-24 23:08 on a farming walk that ended as stuck, still there at 23:42 after the game was
started again, caught with one card.

A place belongs to the kibo that stood there. On 12-26 three stood within 90 m of each other, two of them had no place,
and the third lost its own when another one was caught 51 m from it.

An elite of the open world has its form until the server refreshes it: at 04:00 at the latest it is another one, so its
place counts until then.
"""
import math
import time

from module.base.server_day import next_reset
from module.config.config_file import ConfigFile
from tasks.world.keywords import WorldBoss

# Seconds a place counts. How long one stays is not known: hours are proven (12-20, 12-24), a day is what players tell
PLACE_SECONDS = 86400
# Tries at one kibo, the one that saw it included, and seconds between two of them
PLACE_TRIES = 3
# So many tries at an elite that never read its catch rate count as one, 9 of them until the reset
PLACE_EMPTY = 3
PLACE_WAIT = 600
# Two places this close may be one kibo, metres: it walks, and the marker's distance counts the height too
PLACE_METRES = 60.
# A special kibo so close to the place of an elite may be that one, metres. An elite walks up to 6 m about its place
# (world_obj_property)
ELITE_NEAR = 10.


def elite_at(plane, place):
    """
    Args:
        plane (int):
        place (tuple[float, float] | None):

    Returns:
        WorldBoss | None: The elite or boss that stands there
    """
    if place is None:
        return None
    near = [boss for boss in WorldBoss.instances.values()
            if boss.plane_id == plane and math.dist(boss.position, place) <= ELITE_NEAR]
    return min(near, key=lambda boss: math.dist(boss.position, place), default=None)


def species_told(name):
    """
    Args:
        name (str): Of a plate or a showcase, with the word before it or without, CN or JP

    Returns:
        int: Id of KiboSpecies, 0 if none is in it. The first one of two with the same name
    """
    from tasks.kibo.keywords import KiboSpecies
    known = [(len(n), -species.id) for species in KiboSpecies.instances.values()
             for n in (species.cn, species.jp) if n and n in (name or '')]
    return -max(known)[1] if known else 0


def is_other(row, species=0, kind=''):
    """
    Args:
        row (dict): Of SpecialPlaces
        species (int): Id of KiboSpecies, 0 if not known
        kind (str): Of special_kind(), '' if not known

    Returns:
        bool: If what is known of both tells that it is another kibo
    """
    from tasks.kibo.keywords import KiboSpecies
    if kind and row['kind'] and kind != row['kind']:
        return True
    if not species or not row['species'] or species == row['species']:
        return False
    # Two species can have one name
    names = [getattr(KiboSpecies.instances.get(i), 'cn', i) for i in (species, row['species'])]
    return names[0] != names[1]


def is_elite(row):
    """
    Args:
        row (dict): Of SpecialPlaces

    Returns:
        bool: If it may be the elite that stands there
    """
    elite = elite_at(row['plane'], (row['x'], row['z']))
    return elite is not None and bool(elite.pet) and not is_other(row, elite.pet)


def place_end(row):
    """
    Args:
        row (dict): Of SpecialPlaces

    Returns:
        float: Unix time until which it counts
    """
    return next_reset(row['seen']) if is_elite(row) else row['seen'] + PLACE_SECONDS


class SpecialPlaces:
    """
    config/<config>.kibo_special.json: {'places': [{'plane', 'x', 'z', 'y', 'species', 'kind', 'seen', 'tries',
    'tried'}]}

    y: Height of the ground it stands on, None if that was not told
    species, kind: Id of KiboSpecies and special_kind(), 0 and '' if its plate was not read. Files of before 0.4.48
        have neither
    seen, tried: Unix time it was seen last, and of the last try
    tries: Counted before each one, a try that ends in an error is one too
    empty: Tries of an elite that told nothing about its catch rate, see nothing_told(). Not in files of before 0.4.49
    """

    def __init__(self, file, readonly=False):
        self.file = file
        self.readonly = readonly
        data = file.load() if not readonly and file.exists() else {}
        self.places = [{'species': 0, 'kind': '', 'empty': 0, **row} for row in data.get('places') or []]

    @classmethod
    def for_config(cls, config):
        return cls(ConfigFile(config, 'kibo_special'), readonly=bool(getattr(config, 'is_template_config', False)))

    @staticmethod
    def key(row):
        """
        Returns:
            tuple: What find() knows it by, in the file too, until it is moved
        """
        return row['plane'], row['x'], row['z']

    def find(self, key):
        """
        Returns:
            dict | None: The row of a key()
        """
        return next((row for row in self.places if self.key(row) == key), None)

    def near(self, plane, position, metres=PLACE_METRES, species=0, kind=''):
        """
        Returns:
            list[dict]: The rows that may be the kibo at a place, nearest first. An elite does not walk so far
        """
        rows = [(math.dist((row['x'], row['z']), position), row) for row in self.places
                if row['plane'] == plane and not is_other(row, species, kind)]
        return [row for away, row in sorted(rows, key=lambda r: r[0])
                if away <= (min(metres, ELITE_NEAR * 2) if is_elite(row) else metres)]

    def add(self, plane, position, now=None, y=None, species=0, kind='', apart=()):
        """
        One is seen here, now.

        Args:
            plane (int):
            position (tuple[float, float] | None): World (x, z)
            now (float): Unix time
            y (float | None): Height of the ground there, that of an earlier sighting stays if it is not known now
            species (int): Id of KiboSpecies, 0 if not known
            kind (str): Of special_kind(), '' if not known
            apart (iterable[tuple]): key() of the rows whose kibo stand there at the same time

        Returns:
            dict | None: Its row: the nearest one that may be it, moved here, or a new one without a try
        """
        if not plane or position is None:
            return None
        now = time.time() if now is None else now
        row = next((row for row in self.near(int(plane), position, species=species, kind=kind)
                    if now < place_end(row) and self.key(row) not in apart), None)
        if row is None:
            row = {'plane': int(plane), 'y': None, 'species': 0, 'kind': '', 'tries': 0, 'tried': 0, 'empty': 0}
            self.places.append(row)
        self.move(row, position, y=y, species=species, kind=kind)
        row['seen'] = int(now)
        return row

    @staticmethod
    def move(row, position, y=None, species=0, kind=''):
        """What is told of it now, what is not told stays"""
        row['x'], row['z'] = round(float(position[0]), 1), round(float(position[1]), 1)
        if y is not None:
            row['y'] = round(float(y), 1)
        row.update({name: value for name, value in (('species', species), ('kind', kind)) if value})

    @staticmethod
    def count(row, now=None):
        """A try begins"""
        row['tries'] += 1
        row['tried'] = int(time.time() if now is None else now)

    @staticmethod
    def nothing_told(row):
        """
        The try that was counted ended without a catch rate: no way up to it, or another fight on the way. An elite
        stands there until the reset and tasks pass by all day, PLACE_EMPTY of them are one try.
        """
        if is_elite(row):
            row['empty'] += 1
            if row['empty'] % PLACE_EMPTY:
                row['tries'] = max(row['tries'] - 1, 0)

    @staticmethod
    def last_try(row):
        """Out of reach, one more try is left at most: it may have come down"""
        row['tries'] = max(row['tries'], PLACE_TRIES - 1)

    @staticmethod
    def no_more(row):
        """Nobody goes back to it, and its place is kept for that"""
        row['tries'] = PLACE_TRIES

    def is_elite_over(self, plane, place, now=None):
        """
        Returns:
            bool: If the special kibo here is an elite that was tried enough. It stands there until the next reset, a
                look or a message every hour changes nothing
        """
        now = time.time() if now is None else now
        elite = elite_at(plane, place)
        return elite is not None and any(row['tries'] >= PLACE_TRIES and now < place_end(row)
                                         for row in self.near(plane, elite.position, metres=ELITE_NEAR))

    def is_elite_special(self, elite, now=None):
        """
        Args:
            elite (WorldBoss):

        Returns:
            bool: If it was seen as a special kibo since the last reset and is not caught
        """
        now = time.time() if now is None else now
        return any(is_elite(row) and now < place_end(row)
                   for row in self.near(elite.plane_id, elite.position, metres=ELITE_NEAR))

    @staticmethod
    def no_try(row):
        """What was counted was none: nothing could be caught, or another one was there"""
        row['tries'] = max(row['tries'] - 1, 0)

    def remove(self, row):
        """It is caught or gone, or the player's settings end it"""
        self.places = [other for other in self.places if other is not row]

    def due(self, now=None, plane=0, position=None, kinds=None, done=()):
        """
        Args:
            now (float): Unix time
            plane (int): Where she is
            position (tuple[float, float] | None): And where on it, None if not known
            kinds (Collection[str] | None): Those the player wants caught, None for all
            done (Collection[tuple]): key() of those it went to already

        Returns:
            dict | None: The place to go back to: first one whose plate was read, then the nearest, then the one seen
                last
        """
        now = time.time() if now is None else now
        rows = [row for row in self.places if now < place_end(row) and row['tries'] < PLACE_TRIES
                and now - row['tried'] >= PLACE_WAIT and self.key(row) not in done
                and (kinds is None or (row['kind'] in kinds if row['kind'] else bool(kinds)))]

        def order(row):
            here = row['plane'] == plane and position is not None
            away = math.dist((row['x'], row['z']), position) if here else math.inf
            return not (row['species'] or row['kind']), away, -row['seen']

        return min(rows, key=order, default=None)

    def save(self, now=None):
        if not self.readonly:
            now = time.time() if now is None else now
            self.file.save({'places': [row for row in self.places if now < place_end(row)]})
