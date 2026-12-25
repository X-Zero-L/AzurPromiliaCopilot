import time
from collections import Counter

from alasio.logger import logger


class FightPauses:
    """
    The seconds of a fight without a hit, by reason: 12-25 the cage fight of 20398 had 15 attacks in 138 s, and the log
    did not say why. A look that does not hit sets `why`, the time until the next look counts for it.
    """

    def __init__(self):
        self.why = ''
        self.seconds = Counter()
        # The same seconds by the reason of the first look of each pause: a plate seen once may stop her for long
        self.begun = Counter()
        # Seconds the looks for a special kibo took, whether she hit after them or not
        self.search = 0.
        self._first = ''
        self._start = self._at = time.time()

    def look(self):
        """At the start of every look."""
        now = time.time()
        if self.why:
            self._first = self._first or self.why
            self.seconds[self.why] += now - self._at
            self.begun[self._first] += now - self._at
        else:
            self._first = ''
        self._at, self.why = now, ''

    def log(self):
        """At the end of the fight."""
        self.look()
        if self.seconds or self.search >= 1.:
            by, begun = ({why: round(value, 1) for why, value in part.most_common()}
                         for part in (self.seconds, self.begun))
            logger.attr('FightPauses', f'{by}, begun by {begun}, looks for a special kibo {self.search:.1f}, '
                                       f'of {self._at - self._start:.1f} s')
