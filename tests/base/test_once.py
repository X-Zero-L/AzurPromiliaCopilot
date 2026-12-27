import threading
import weakref

import numpy as np

from module.base.once import once_a_picture


def counted(answer=lambda image: [int(image[0, 0])]):
    looks = []

    @once_a_picture
    def search(image, near=False):
        looks.append(near)
        return answer(image)

    return search, looks


def picture(value=0):
    return np.full((4, 4), value, np.uint8)


def test_one_look_a_picture():
    search, looks = counted()
    first, second = picture(1), picture(2)
    assert search(first) == search(first) == [1] and len(looks) == 1
    assert search(second) == [2] and len(looks) == 2
    # Only the last picture is kept
    assert search(first) == [1] and len(looks) == 3


def test_same_looking_picture_is_another_one():
    """A thing that has to be seen twice needs a second screenshot, and gets a second look"""
    search, looks = counted()
    search(picture(1))
    search(picture(1))
    assert len(looks) == 2


def test_other_arguments_are_another_question():
    search, looks = counted()
    image = picture()
    search(image)
    search(image, near=True)
    search(image, near=True)
    assert looks == [False, True]


def test_nothing_found_is_an_answer():
    search, looks = counted(lambda image: None)
    image = picture()
    assert search(image) is None and search(image) is None and len(looks) == 1


def test_a_caller_cannot_change_the_answer():
    search, _ = counted()
    image = picture(1)
    search(image).clear()
    assert search(image) == [1]


def test_no_picture():
    search, looks = counted(lambda image: image)
    assert search(None) is None and search(None) is None and len(looks) == 2


def test_each_thread_has_its_own():
    """The picture of the search beside the fight does not push out the one of the fight"""
    search, looks = counted()
    image = picture(1)
    search(image)
    beside = threading.Thread(target=search, args=(picture(2),))
    beside.start()
    beside.join()
    search(image)
    assert len(looks) == 2


def test_the_picture_is_not_held():
    search, _ = counted()
    image = picture()
    search(image)
    held = weakref.ref(image)
    del image
    assert held() is None
