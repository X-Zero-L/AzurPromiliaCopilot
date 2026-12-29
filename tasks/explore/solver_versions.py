"""
Versions of the challenge solvers, and what else can turn a lost challenge into a won one.

A spot whose solver failed SOLVER_TRIES times waits (tasks/map/route/record.py RouteRecord) until the version of its
kind changes: the same solver on the same spot fails a fourth time too. Raise the number of a kind with every change
that can win a spot it lost before; shared code (approach, start row, squad) raises every kind it serves.
"""

# Challenge type -> version, 1 for the types not listed
# 12-22: the start row is found from wherever the game offers it (14, 16, 23, 24, 26), one herder for all Dulu (26)
# 12-24: a seed left behind is flown to again, any seed can be taken first (2). The flight as measured (2)
# 12-24: the height by where the marker is drawn, on to the chests in the air (2)
# 12-24: on the run the whole round, by the open side of the pen; on foot to Guagua from every tent (26)
# 12-24: a seed left behind is ridden to again on ground and water as well (2)
# 12-24: every roll by the barrels on the screen, released at a time (19)
# 12-24: a card whose touch was lost is touched again (35), the release counts from the age of the picture (16)
# 12-25: every roll from where the wall around the launch lets her get to, those after three stars are aimed too (19)
# 12-25: the flight is planned for the whole course and steered by where she is on the way (5)
# 12-25: a pilot that looks while it runs (24)
# 12-25: half as long between two looks, the order before the counter is read (26)
# 12-26: the pillars by the angles of the game, the far child before the challenge ends, the board inside one (14)
# 12-26: the tick on a tent is read on any ground, so an old tower with stars missing is taken down (16, 7)
# 12-26: no standing still beside an enemy whose HP bar was not seen as one (the types with a fight)
# 12-26: guards that attack by themselves are fought to the end (12)
# 12-27: a rotary pillar solved by its last press is seen as solved, a pillar press is looked at and made again (14, 13)
# 12-27: a cage that offers nothing after the fight is fought for once more (28)
# 12-27: the marks of moles far to a side and right before her are read, by both cameras a round can have (24)
# 12-27: the view is where the cone shows it during a turn, not on its way for a second (26)
# 12-27: the gauge is read over bright wheat as well (19)
# 12-27: flowers near the edge of the board are walked to, a run ends metres past them and outside of it (6)
# 12-28: the large mark of a mole right beside her is read (24)
# 12-28: the row of a sealed chest is pressed where it stands, and its lock is picked, until then closed unplayed (17)
# 12-29: the finish of an altar is taken from where it was opened (14)
SOLVER_VERSION = {
    2: 5, 3: 2, 5: 2, 6: 2, 7: 2, 12: 3, 13: 3, 14: 5, 16: 4, 17: 2, 19: 4, 23: 4, 24: 5, 26: 5, 28: 3, 29: 2, 35: 2,
}
# Types with a fight: a higher 星识等级 is worth another try
FIGHT_TYPES = (3, 12, 13, 23, 28, 29)


def solver_version(ptype):
    """
    Args:
        ptype (int): Challenge type, the spawner of a minigame target

    Returns:
        int:
    """
    return SOLVER_VERSION.get(int(ptype), 1)
