"""How far the kibo of a plate stands, the turn that shows it, and what is in front of a plate"""
import pytest

from tasks.kibo.plate_view import OPEN_X, is_plate_covered, plate_after, plate_turn


@pytest.mark.parametrize('x, size, least, most', [
    # Far off about the angle on the screen (36), nearer more than that, and what is behind her is half a turn away
    (1100, 1., 50, 60), (1100, 1.6, 75, 90), (1100, 3., 130, 145), (180, 3., -145, -130),
])
def test_how_far_to_turn(x, size, least, most):
    assert least <= plate_turn(x, size) <= most


def test_where_it_is_after_the_turn():
    # Lower in the picture: it was beside the camera and is in front of her then
    x, y = plate_after(1192, 100, 3., 136)
    assert x == pytest.approx(640, abs=5) and 220 < y < 360
    # What is not known stays so
    assert plate_after(1192, None, 3., 136) == (x, None)
    # One 5 m beside her is where the camera is after a turn the other way
    assert plate_after(1285, 300, 1.5, -88) is None
    assert plate_after(300, 40, 1., plate_turn(300, 1., OPEN_X))[0] == OPEN_X


@pytest.mark.parametrize('icon, size, covered', [
    # Menu buttons, also right below them where the word SPECIAL would be; portraits, 编队, card, fight buttons, map
    ((827, 46), 1.3, True), ((892, 101), 1.3, True), ((1163, 309), 1.3, True), ((1204, 149), 1.3, True),
    ((1192, 363), 3., True), ((890, 495), 1.3, True), ((256, 103), 1.3, True),
    # The lines of the quests, over its name (木兜兜, 12-26 13:38)
    ((177, 214), 1., True), ((153, 369), 1.3, True),
    # The edges of the picture
    ((41, 342), 1.3, True), ((1285, 114), 0., True), ((640, 5), 1., True),
    ((640, 200), 1.3, False), ((OPEN_X, 40), 2., False), ((497, 60), 1.3, False), ((900, 200), 1.3, False),
    ((335, 393), 1.3, False), ((960, 300), 1.3, False),
])
def test_what_is_behind_something(icon, size, covered):
    assert is_plate_covered(icon, size) == covered
