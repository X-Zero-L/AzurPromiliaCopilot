"""Where something in the picture stands around her, with the camera behind her, and the turn that shows it"""
import pytest

from tasks.map.resource.resource import view_angle, view_shown, view_spot, view_turn

# Turns of the view on the film of a run (12-26 13:30, a picture each .3 s), with one plate followed by eye through each
# of them: (x of the plate before it, metres from the camera by its size, degrees asked for, x 1.1 s and more after it
# began, when the view stands). The kibo walk on meanwhile
FILMED = [
    (935, 5.28, 27, 867), (857, 8.06, 20, 736), (790, 12., 14, 702), (861, 8.06, 20, 664), (1027, 3.01, 32, 1010),
    (475, 3.47, -15, 345), (231, 4.58, -33, 165), (123, 8.06, -40, 494), (817, 8.06, 120, 180), (239, 6.08, -33, 353),
    (742, 9.29, 19, 588), (1069, 8.06, 35, 770), (606, 6.98, 120, 356), (494, 9.29, -13, 522), (992, 8.06, 29, 773),
    (699, 9.29, -20, 830), (416, 6.08, -20, 427), (810, 9.29, 15, 665), (873, 9.29, 20, 730), (954, 8.06, 27, 769),
    (568, 12., 20, 463), (816, 9.29, 16, 709)]
# Every turn to a kibo less than 5 m from the camera in three days of logs that had one plate in the picture before and
# after it, by the angle on the screen, the middle was meant: (x, metres, degrees turned, x on the next look). Some of
# them are another kibo
LOGGED = [
    (1124, 4.95, 38, 977), (907, 4.95, 23, 824), (963, 4.95, 27, 865), (1104, 4.95, 39, 1121), (1018, 4.52, 31, 317),
    (394, 4.52, -17, 447), (485, 4.52, -14, 421), (830, 4.52, 17, 1053), (460, 4.0, -16, 326), (966, 3.71, 27, 542),
    (911, 3.71, 23, 1013), (475, 3.47, -15, 340), (1192, 3.47, 42, 1170), (1165, 3.47, 40, 1012), (496, 3.25, -13, 691),
    (1026, 2.97, 33, 969), (1296, 2.97, 46, 1165)]


def off(turns):
    return sorted(abs(view_shown(view_spot(x, metres), degree)[0] - after) for x, metres, degree, after in turns)


def test_where_something_is_after_a_turn_on_film():
    px = off(FILMED)
    assert px[len(px) // 2] <= 50 and sum(value <= 100 for value in px) >= 21
    # By the angle on the screen alone, as if it was far off
    far = off([(x, 1e6, degree, after) for x, _, degree, after in FILMED if abs(degree) < 90])
    assert far[len(far) // 2] > 100


def test_the_angle_on_the_screen_is_not_the_turn():
    assert sum(abs(after - 640) <= 100 for *_, after in LOGGED) == 2
    assert sum(value <= 100 for value in off(LOGGED)) >= 10
    # Half a turn and not 20 to 40 degrees
    assert all(75 <= abs(view_turn(x, metres)) <= 160 for x, metres, *_ in LOGGED)


@pytest.mark.parametrize('to', [640, 580, 400])
@pytest.mark.parametrize('x, metres', [(1100, 12.), (180, 6.5), (1192, 3.5), (1259, 7.), (80, 8.), (1043, 100.)])
def test_a_turn_brings_it_there(x, metres, to):
    degree = view_turn(x, metres, to)
    assert -180 <= degree <= 180 and view_shown(view_spot(x, metres), degree)[0] == pytest.approx(to, abs=.1)


def test_the_two_ways_to_measure():
    # Far off it is the angle on the screen
    assert view_turn(900, 1e6) == pytest.approx(view_angle(900), abs=.01)
    # As a marker says it, from her
    right, ahead = view_spot(900, 12.)
    assert view_turn(900, 12.) == pytest.approx(view_angle(900, (right ** 2 + ahead ** 2) ** .5))


def test_behind_the_camera_nothing_is_shown():
    right, ahead = view_spot(1192, 3.5)
    assert right > 2 and ahead < -2
    # One 5 m beside her is where the camera is after a turn the other way
    assert view_shown(view_spot(1285, 7.), -88) is None
    # Beside her: as near to it as it gets
    assert view_shown((.1, 0.), view_turn(655, 5., 100)) is not None
