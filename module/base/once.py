"""
What was found on a picture is not looked for again on the same one: a round of a fight asks for the word SPECIAL, the
star of lock-on and the bars in several places, and each search takes a slow computer .1 s and more.
"""
import threading
import weakref
from functools import wraps


def once_a_picture(func):
    """
    For a search that depends on its picture and its arguments only: asked again about the last picture it gives the
    same answer without looking. It is no second look: what has to be seen twice needs another screenshot, as before.

    The picture itself tells, not what is on it: every screenshot is a new array, and none is painted on.

    Args:
        func (callable): func(image, ...), other arguments hashable. A list it returns is copied for each caller
    """
    # Each thread has its last picture: the search beside the bars of a fight runs in one of its own (PlateSearch)
    kept = threading.local()

    @wraps(func)
    def wrapper(image, *args, **kwargs):
        picture = getattr(kept, 'picture', None)
        if picture is None or picture() is not image:
            try:
                kept.picture = weakref.ref(image)
            except TypeError:
                # No picture, None
                return func(image, *args, **kwargs)
            kept.found = {}
        key = args, tuple(sorted(kwargs.items()))
        if key not in kept.found:
            kept.found[key] = func(image, *args, **kwargs)
        found = kept.found[key]
        return list(found) if isinstance(found, list) else found

    return wrapper
