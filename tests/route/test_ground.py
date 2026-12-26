"""How far the floor goes for a run that no route planned."""
import pytest

from tasks.map.route.ground import floor_ahead
from tasks.map.route.navmesh import WATER_TAG, load_navmesh


class Strip:
    """Floors along +x: (from, to, height, tag) each"""

    def __init__(self, *floors):
        self.floors = floors
        self.tags = [floor[3] if len(floor) > 3 else 0 for floor in floors]

    def candidates(self, point):
        return range(len(self.floors))

    def contains(self, t, point):
        return self.floors[t][0] <= point[0] <= self.floors[t][1]

    def height(self, t, point):
        return self.floors[t][2]


@pytest.mark.parametrize('floors, free', [
    ([(-2., 30., 10.)], 16.),
    # An edge with a floor far below, with nothing below, and water after the shore
    ([(-2., 6., 10.), (-2., 30., -20.)], 6.),
    ([(-2., 6., 10.)], 6.),
    ([(-2., 6., 10.), (6., 30., 9.9, WATER_TAG)], 6.),
    # A step of a stair, a hole under a chest, and a drop hidden behind one
    ([(-2., 6., 10.), (6., 30., 10.4)], 16.),
    ([(-2., 6., 10.), (8., 30., 10.5)], 16.),
    ([(-2., 6., 10.), (8., 30., 8.)], 6.),
    # A bridge over a valley: hers is known
    ([(-2., 30., 10.), (-2., 30., -20.)], 16.),
])
def test_a_run_ends_with_the_floor(floors, free):
    assert floor_ahead(Strip(*floors), (0., 0.), 90., 16., height=10.) == pytest.approx(free, abs=.5)
    assert floor_ahead(Strip(*floors), (0., 0.), 270., 16., height=10.) == pytest.approx(2., abs=.5)


def test_her_height_may_be_from_some_metres_before():
    # A slope of 20 degrees, 3.5 m on
    assert floor_ahead(Strip((-2., 30., 8.7)), (0., 0.), 90., 16., height=10.) == 16.
    assert floor_ahead(Strip((-2., 30., 7.)), (0., 0.), 90., 16., height=10.) == 0.


def test_one_of_two_floors_without_her_height_is_no_run():
    mesh = Strip((-2., 30., 10.), (-2., 30., -20.))
    assert floor_ahead(mesh, (0., 0.), 90., 16.) == 0.
    assert floor_ahead(Strip((-2., 30., 10.)), (0., 0.), 90., 16.) == 16.


def test_the_cliff_beside_the_camp_10307():
    # JP 12-26 18:25: run at 223 degrees over the meadow, then at 313 down the cliff, 3 m of it and 29 m deep behind
    mesh, here = load_navmesh(100000), (158.5, -484.6)
    assert floor_ahead(mesh, here, 223., 16.5, height=189.6) == 16.5
    assert floor_ahead(mesh, here, 313., 16.5, height=189.6) <= 3.
