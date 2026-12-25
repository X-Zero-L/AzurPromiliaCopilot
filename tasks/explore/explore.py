"""
Explore: activate the teleport nodes (星脉节点 / 简易节点) this account has not reached yet. Every route task gets
more landings: the chests, gather nodes and kibo behind a locked node come within reach.

A node is activated in the world, not on the big map: walk to it from the nearest activated landing
(World.world_goto, fights on the way by FieldCombat), then
- a 星脉节点 (interaction 31 激活星脉节点, 6 m) shows that row: a tap activates it, its region of the map opens;
- a 简易节点 (interaction 180, no text, 15 m) activates as the character comes close [verify live].
The big map tells if it worked: the detail of the node shows 传送 instead of 追踪 (BigMap.teleport_activated).

日渡尘影·日渡塔遗迹 is not a node: its object (1500125) shows after a quest step and its interaction is 开始挑战,
a challenge. It is left out, as is anything that advances story or quests.

No story or quest on purpose: a story dialog on the way is closed by the standard handling and the node is given
up for this run; one attempt per node per run, within a time limit. Random chests met on the way are opened.
"""
import math

from alasio.base.scheduler.task_entry import alasio_task
from alasio.ext.cache import cached_property
from alasio.logger import logger

from module.turns import TurnLimit
from tasks.chest.chest import ChestOpen
from tasks.combat.field import FieldCombat, FieldWorldGuard
from tasks.map.bigmap.bigmap import MAP_TAP_AREA, classify_teleport_icon
from tasks.map.bigmap.track import marker_position, tracked_marker
from tasks.map.control.waypoint import GotoController
from tasks.map.keywords import MapPlane, Teleport, WorldInteraction_31
from tasks.map.route.planner import RouteStop, route_points
from tasks.map.route.roads import OFFROAD, load_roads
from tasks.map.route.walk import load_walk

# Maps with walk grids
EXPLORE_PLANES = (100000, 101000)
# Kinds of teleports activated by going there
EXPLORE_KINDS = ('star_node', 'simple_node')
# Metres of walk (on and off the roads) from an activated landing to a node that is tried; once none is that near,
# the farther ones up to EXPLORE_FAR_WALK: with the walk of the mesh (dash, detours, layers) a node 871 m away is
# walked to (花林幽境·简易节点 from 迷迹森林, never tried at 700)
EXPLORE_WALK = 700.
EXPLORE_FAR_WALK = 1000.
# The same on a map all fog, where the walk homes on the marker of the node: the first 星脉节点 of 弗利斯城邦 is 817 m
# from its landing on the navmesh grid (弗利斯城·星脉节点), every other one farther
EXPLORE_FOG_WALK = 1000.
# Metres from the node object that count as arrived, the row 激活星脉节点 shows within 6 m (WorldInteraction 31
# range 6): a walk planned to the node may stop at the mesh's edge within that range
EXPLORE_THRESHOLD = 3.
EXPLORE_ROW_RANGE = 5.
# Checks in a row the big map cannot be read in before a plane is given up
EXPLORE_UNREAD = 2
# Metres the HUD distance of the tracked node may change between two reads (one every 8 m reckoned)
BEACON_JUMP = 40
# Exploration experience of an activation, explore table: exploreType 1 星脉激活 70, 6 小型星脉激活 15. It raises
# the exploration level of the map (its rewards: 尤尼, crystals, flight at level 2); there is no 星识经验 in it, the
# player level comes from daily activity (600 per tier) and stamina (300 per run of 30)
EXPLORE_EXP = {'star_node': 70, 'simple_node': 15}
# Seconds of the teleport and the activation of a node, besides the walk
EXPLORE_NODE_SECONDS = 30
# Metres per second of a walk, a road metre; an off-road metre counts OFFROAD of them (Gather's leg_value)
WALK_SPEED = 6.

# Results of a node
ACTIVATED = 'activated'
ALREADY = 'already'
STUCK = 'stuck'
STORY = 'story'
FAILED = 'failed'
# Arrived and the row tapped, but the big map could not be read after it
UNVERIFIED = 'unverified'


def explore_nodes(plane):
    """
    Returns:
        list[Teleport]: The nodes on a plane, the ones activated by going there. Some land on another plane: the
            node 弗利斯城邦 of 新芽山谷 (1000101) is the way into 弗利斯城邦, it is walked to on 新芽山谷
    """
    plane = MapPlane.find(plane)
    return [t for t in Teleport.instances.values()
            if t.kind in EXPLORE_KINDS and t.plane_id == plane.id and t.position and t.landing]


def explore_value(node, cost):
    """
    Args:
        node (Teleport):
        cost (float): The way to it in road metres, an off-road metre counts OFFROAD

    Returns:
        float: Exploration experience per minute of going there and activating it
    """
    minutes = (cost / WALK_SPEED + EXPLORE_NODE_SECONDS) / 60
    return EXPLORE_EXP.get(node.kind, 0) / minutes


class ExploreWays:
    """
    Ways from landings to nodes on the walk grid and the roads, each computed once
    """

    def __init__(self, plane):
        self.walk = load_walk(plane)
        self.roads = load_roads(plane) if self.walk is not None else None
        # (landing id, node id) -> (metres, cost)
        self.ways = {}

    def way(self, landing, node):
        """
        Returns:
            tuple[float, float]: Metres on and off the roads, and their cost in road metres (an off-road metre
                counts OFFROAD)
        """
        key = (landing.id, node.id)
        if key not in self.ways:
            route = route_points(self.walk, self.roads, landing.landing, node.position)
            self.ways[key] = (route.road + route.offroad, route.road + OFFROAD * route.offroad)
        return self.ways[key]

    def next_node(self, nodes, landings, limit=EXPLORE_WALK):
        """
        Args:
            nodes (list[Teleport]): Nodes to activate
            landings (list[Teleport]): Activated teleports of the plane
            limit (float): Metres a walk may have

        Returns:
            Teleport | None: The node with the most exploration experience per minute, from the activated landing
                with the cheapest way to it; None if none is within limit. A 星脉节点 (70) also opens the map of its
                region, it goes before a 简易节点 (15) four times nearer
        """
        if not landings:
            return None
        candidates = []
        for node in nodes:
            min_dist = min(math.dist(landing.landing, node.position) for landing in landings)
            if min_dist <= limit:
                candidates.append((explore_value(node, max(min_dist - 10., 0.)), node))
        candidates.sort(key=lambda item: item[0], reverse=True)
        best, best_value = None, 0.
        for bound, node in candidates:
            if bound <= best_value:
                break
            cost = math.inf
            for landing in landings:
                dist = math.dist(landing.landing, node.position)
                if dist > limit or explore_value(node, max(dist - 10., 0.)) <= best_value:
                    continue
                metres, way = self.way(landing, node)
                if metres <= limit:
                    cost = min(cost, way)
            if cost == math.inf:
                continue
            value = explore_value(node, cost)
            if value > best_value:
                best, best_value = node, value
        return best


class Explore(FieldWorldGuard, FieldCombat, ChestOpen):
    # Random chests met on the way are opened (ChestOpen)
    WORLD_CHESTS = True
    # Seconds to wait for the row 激活星脉节点 at the node, the list fills in a moment after arriving
    EXPLORE_ROW_WAIT = 3
    # A row still there this long after a tap is tapped again, EXPLORE_TAPS times at most
    EXPLORE_RETAP = 3
    EXPLORE_TAPS = 3
    # Seconds on the world HUD without the row that count as done
    EXPLORE_SETTLE = 2
    # Set when the standard handling closed a story dialog
    explore_story = False

    def handle_story_skip(self, interval=2):
        if super().handle_story_skip(interval=interval):
            self.explore_story = True
            return True
        return False

    def explore_activate(self, node):
        """
        At a node: tap 激活星脉节点 while it shows, until the world HUD is back without it.

        Returns:
            bool: If the row was tapped and went away, False if there was none (a 简易节点 activates as the
                character comes close, no row) or it stays

        Pages:
            in: page_main, at the node
            out: page_main
        """
        logger.info(f'Explore activate {node.cn}')
        return self.interact_until_gone(WorldInteraction_31, wait=self.EXPLORE_ROW_WAIT, taps=self.EXPLORE_TAPS,
                                        retap=self.EXPLORE_RETAP, settle=self.EXPLORE_SETTLE)

    # The node tracked for the walk in the fog, its marker on the world HUD is the position (nav_beacon_fix)
    explore_beacon = None
    # HUD distance of its last marker read
    explore_beacon_distance = None
    # Heights of the walk to it: the node, the landing it started from, the HUD distance of the first marker
    explore_beacon_heights = None

    def nav_beacon_fix(self):
        """
        Where the player is from the marker of the node tracked: on a map all fog neither the minimap nor the big map
        tells, the walk asks this every 8 m it reckons (MapControl, feat-nav)
        """
        node = self.explore_beacon
        if node is None:
            return None
        marker = tracked_marker(self, kind=node.kind)
        camera = self.minimap.result.camera
        if marker is None or camera is None:
            logger.info(f'Beacon {node.cn}: {marker}, camera {camera}')
            return None
        # The distance changes as fast as she runs: a jump is a misread (live: 690m read as 69046)
        last = self.explore_beacon_distance
        if last is not None and abs(marker.distance - last) > BEACON_JUMP:
            logger.info(f'Beacon {node.cn}: {marker} after {last}m, a misread')
            return None
        self.explore_beacon_distance = marker.distance
        position = marker_position(marker, node.position, camera + GotoController.CONE_OFFSET,
                                   height=self.explore_beacon_height(marker.distance))
        logger.info(f'Beacon {node.cn}: {marker}, camera {camera:.0f} -> {position}')
        return position

    def explore_beacon_height(self, distance):
        """
        Metres the tracked node is above the player, for the 3D distance on the HUD: the player goes from the height
        of the landing to the one of the node as the distance shrinks (no ground height under the fog yet)

        Args:
            distance (int): HUD distance of the marker now

        Returns:
            float:
        """
        heights = self.explore_beacon_heights
        if heights is None:
            return 0.
        node, start, first = heights
        if first is None:
            first = distance
            self.explore_beacon_heights = (node, start, first)
        return (node - start) * min(distance / max(first, 1), 1.)

    def explore_beacon_node(self, node):
        """
        The node to track for the walk to a node: itself, unless the fog hides it (Teleport.fog_hidden, from
        world_filter_mark.mapMaskLock: 融冬湖, 弗利斯城, 迷迹森林, 终战之痕 are not drawn while their area is fog);
        then the nearest node drawn through the fog, its marker gives the position as well

        Returns:
            Teleport | None:
        """
        if not node.fog_hidden:
            return node
        drawn = [t for t in explore_nodes(node.plane) if not t.fog_hidden and t is not node]
        if not drawn:
            return None
        return min(drawn, key=lambda t: math.dist(t.position, node.position))

    def explore_beacon_walk(self, node):
        """
        To a node of a map all fog (never explored): teleport to the nearest landing, track the node, or the nearest
        node drawn through the fog when it is hidden, walk by its marker, then stop tracking.

        Returns:
            bool: If arrived
        """
        plane = node.plane
        teleport = self.teleport_nearest(plane, node.position)
        if teleport is None:
            return False
        # The node itself first: a hidden one shows once a node of its area is activated (live: 融冬湖 after
        # 丰饶谷地), then the nearest one drawn through the fog
        beacon = None
        for candidate in dict.fromkeys([node, self.explore_beacon_node(node)]):
            if candidate is not None and self.teleport_track(candidate, centre=teleport.landing):
                beacon = candidate
                break
        if beacon is None:
            logger.warning(f'Explore {node.cn}: nothing to track')
            return False
        # After the big map: the walk starts from the landing, its reckoning too
        self.map_init(teleport.arrival_plane, teleport.landing)
        self.explore_beacon = beacon
        # Where the player arrives and where the tracked node stands, world y (Teleport.landing_height / height)
        self.explore_beacon_heights = (beacon.height, teleport.landing_height, None) \
            if beacon.height and teleport.landing_height else None
        try:
            walk = self.nav_walk(plane)
            roads = load_roads(plane) if walk is not None else None
            points = route_points(walk, roads, teleport.landing, node.position).points
            # To the node itself, within its row's range: the planner ends at the mesh point nearest a target off
            # the mesh (feat-route-strict), 19 m from 护林员之家·简易节点 (production 12-04: stuck there, nav)
            stop = RouteStop(position=tuple(node.position), kind='goto')
            arrived = self.route_walk(points[:-1], stop, threshold=EXPLORE_ROW_RANGE) == 'arrive'
        finally:
            self.explore_beacon = None
            self.explore_beacon_heights = None
            self.explore_beacon_distance = None
        # Stop tracking where the map opens at a known place: at the node, else back at the landing (live: the
        # reckoned position was off, the node stayed tracked)
        if arrived:
            centre = node.position
        else:
            self.teleport(teleport)
            centre = teleport.landing
        if not self.teleport_track(beacon, track=False, centre=centre):
            logger.warning(f'Explore {beacon.cn}: still tracked')
        return arrived

    def explore_node(self, node, fog=False):
        """
        Walk to a node and activate it, one attempt.

        Args:
            node (Teleport):
            fog (bool): If its map is all fog, the walk by the marker of the node tracked

        Returns:
            str: ACTIVATED, STUCK (the walk did not arrive), STORY (a story dialog on the way), FAILED (arrived,
                still not activated)
        """
        logger.hr(f'Explore {node.cn}', level=2)
        self.explore_story = False
        if fog:
            arrived = self.explore_beacon_walk(node)
            if not arrived and node not in self.teleport_locked:
                # Its detail showed 传送: activated before, e.g. by a walk passing within 15 m of a 简易节点
                return ALREADY
        else:
            # Its height keeps the walk on its mesh layer (nav's layer-aware walks, a node over or under a cliff)
            arrived = self.world_goto(node.plane, node.position, threshold=EXPLORE_THRESHOLD,
                                      height=node.height or None)
        if self.explore_story:
            logger.warning(f'Explore {node.cn}: a story dialog on the way, given up')
            return STORY
        if not arrived:
            return STUCK
        self.explore_activate(node)
        # At the node: the map opens centred on it
        state = self.teleport_activated(node, centre=node.position if fog else None)
        if state:
            self.teleports_activated.add(node)
            return ACTIVATED
        if state is None:
            return UNVERIFIED
        self.teleport_locked.add(node)
        self.teleports_activated.discard(node)
        return STORY if self.explore_story else FAILED

    @cached_property
    def explore_unknown(self):
        # Nodes of a map that could not be read, neither activated nor locked as far as this run knows
        return set()

    @cached_property
    def explore_activated(self):
        # Teleports found activated in this run, of every plane: the landings to plan from
        return set()

    def explore_check_nodes(self, plane, nodes, results, todo):
        """
        Classify uncached teleport nodes on a plane without opening detail panels where the icon can be read
        visually: whenever the big map view is localized, classify all remaining nodes inside MAP_TAP_AREA in one
        pass, only dragging to remaining off-screen nodes, and only falling back to teleport_activated() when
        classify_teleport_icon() returns None.

        Returns:
            list[Teleport]: Nodes that could not be read (big map unavailable or unlocalised)
        """
        remaining = list(nodes)
        unread = []

        def record_state(node, activated):
            if activated:
                results[node] = ALREADY
                self.explore_activated.add(node)
                self.teleports_activated.add(node)
                self.teleport_locked.discard(node)
                self.teleport_missing.pop(node, None)
            else:
                self.teleport_locked.add(node)
                self.teleports_activated.discard(node)
                todo.append(node)
            remaining.remove(node)

        def sweep_view():
            if self.view is None or self.view.method == 'predict':
                return
            x1, y1, x2, y2 = MAP_TAP_AREA
            for node in list(remaining):
                px, py = self.view.screen(*node.position)
                if not (x1 <= px <= x2 and y1 <= py <= y2):
                    continue
                status = classify_teleport_icon(self.device.image, (px, py), node.kind)
                if status == 'activated':
                    logger.info(f'Explore icon {node.cn}: activated')
                    record_state(node, True)
                    unread.clear()
                elif status == 'locked':
                    logger.info(f'Explore icon {node.cn}: locked')
                    record_state(node, False)
                    unread.clear()

        def open_plane():
            plane_set = self.bigmap_plane_set(plane)
            if plane_set is None:
                return None
            if not plane_set:
                return False
            if self.bigmap_zoom_changed():
                self.ui_goto_main()
                self.bigmap_scale = None
                plane_set = self.bigmap_plane_set(plane)
                if not plane_set:
                    return plane_set
            self.bigmap_locate(labels=False)
            return True

        opened = open_plane()
        if opened is None:
            return remaining
        if opened is False:
            for node in list(remaining):
                record_state(node, False)
            return []

        readable_map = self.view is not None and self.view.method != 'predict'
        on_bigmap = True
        if readable_map:
            sweep_view()

        while remaining:
            if len(unread) >= EXPLORE_UNREAD:
                unread.extend(remaining)
                break
            if readable_map and not on_bigmap:
                reopened = open_plane()
                if reopened is None:
                    unread.extend(remaining)
                    break
                if reopened is False:
                    for node in list(remaining):
                        record_state(node, False)
                    break
                on_bigmap = True
                sweep_view()
                if not remaining:
                    break
                if self.view is None or self.view.method == 'predict':
                    readable_map = False

            node = min(remaining, key=lambda n: math.dist(n.position, self.view.centre)) \
                if readable_map and self.view is not None else remaining[0]

            if readable_map:
                x1, y1, x2, y2 = MAP_TAP_AREA
                px, py = self.view.screen(*node.position)
                if not (x1 <= px <= x2 and y1 <= py <= y2):
                    point = self.bigmap_goto(node.position, prior=self.view)
                    if point is None:
                        unread.append(node)
                        remaining.remove(node)
                        self.view = None
                        self.ui_goto_main()
                        on_bigmap = False
                        continue
                    sweep_view()
                    if node not in remaining:
                        unread.clear()
                        continue
                    status = classify_teleport_icon(self.device.image, point, node.kind)
                    if status is not None:
                        logger.info(f'Explore icon {node.cn}: {status}')
                        record_state(node, status == 'activated')
                        unread.clear()
                        continue

            state = self.teleport_activated(node)
            if state is False and node not in self.teleport_locked:
                # Not drawn once: a covered icon or a view gone wrong in the fog (live: 沐风小径, activated), the
                # second miss counts
                state = self.teleport_activated(node)
            on_bigmap = False
            self.view = None
            if state is None:
                unread.append(node)
                remaining.remove(node)
                continue
            unread.clear()
            record_state(node, state)

        if on_bigmap:
            self.ui_goto_main()
        return unread

    def explore_plane(self, plane, limit):
        """
        Activate what is in reach on a plane, the cheapest way first; a node activated is a landing for the next.
        The landings are the activated teleports that land on the plane, also those of other planes (弗利斯城邦 of
        新芽山谷 for 弗利斯城邦): explore that plane first.

        Returns:
            dict[Teleport, str]: Result of each node: ALREADY, or what explore_node() said
        """
        plane = MapPlane.find(plane)
        results = {}
        nodes = explore_nodes(plane)
        todo = []
        uncached = []
        for node in nodes:
            if node in self.teleports_activated:
                results[node] = ALREADY
                self.explore_activated.add(node)
            elif node in self.teleport_locked:
                # Found locked since the daily reset
                todo.append(node)
            else:
                uncached.append(node)
        unread = self.explore_check_nodes(plane, uncached, results, todo) if uncached else []
        fog = len(unread) >= EXPLORE_UNREAD
        if fog and self.bigmap_readable(plane):
            # Two nodes not read, the map is: the drags lost the view (live 12-05: 贡多洛镇 and 融冬湖 on 弗利斯城邦,
            # "lost after a drag" again and again), not fog. Taken for fog, the run walked to nodes long activated
            # by their markers. Those not read are left for the next run
            logger.warning(f'Explore: {len(unread)} nodes of {plane.cn} not read on a map that is: '
                           f'{[t.cn for t in unread]}, left for the next run')
            fog = False
            unread = []
        if not fog and not results and todo:
            # Every node known locked since the daily reset, none read now: is the map read at all? (live: 弗利斯城邦,
            # its nodes in the record, walked as on a map explored)
            fog = not self.bigmap_readable(plane)
            if fog:
                unread, todo = todo, []
        if fog:
            # The big map cannot be read: a map never explored is all fog (live: 弗利斯城邦 at 探索度 lv0), its nodes
            # are not activated. Walking there needs the marker of a tracked node for a position; a node not drawn
            # in the fog cannot be tracked (live: 丰饶谷地 near the landing drawn, 弗利斯城·星脉节点 not)
            logger.warning(f'Explore: the big map of {plane.cn} cannot be read, {len(unread)} nodes unknown, '
                           f'walked to by their marker')
            # Unknown, not locked: a map that cannot be read says nothing of a node; tracking it (追踪 or 传送 in
            # its detail) does. Kept out of the teleports of this run (no teleport to them is tried) and out of
            # the record
            self.explore_unknown |= set(unread)
            self.teleport_locked |= set(unread)
            todo = todo + unread
        ways = ExploreWays(plane)
        while todo:
            if limit.reached():
                logger.info('Explore: time is up')
                break
            landings = [
                t for t in (self.explore_activated | self.teleports_activated)
                if t.arrival_plane_id == plane.id and t not in self.teleport_locked
            ]
            if fog:
                node = ways.next_node(todo, landings, limit=EXPLORE_FOG_WALK)
            else:
                node = ways.next_node(todo, landings, limit=EXPLORE_WALK) \
                    or ways.next_node(todo, landings, limit=EXPLORE_FAR_WALK)
            if node is None:
                logger.info(f'Explore: out of reach: {[t.cn for t in todo]}')
                break
            todo.remove(node)
            result = self.explore_node(node, fog=fog)
            logger.attr('Explore', f'{node.cn}: {result}')
            results[node] = result
            if result in (ACTIVATED, ALREADY, FAILED):
                # Known now: activated, or 追踪 in its detail
                self.explore_unknown.discard(node)
            if result in (ACTIVATED, ALREADY):
                self.explore_activated.add(node)
                self.teleports_activated.add(node)
                self.teleport_locked.discard(node)
                if fog and result == ACTIVATED:
                    # Its region of the map is open now, the next run plans there as on any map
                    logger.info(f'Explore: {node.cn} opened its region of {plane.cn}')
                    break
        return results

    @alasio_task('Explore')
    def run(self):
        record = self.world_teleports_load()
        limit = TurnLimit(self.config, self.config.Explore.TimeLimit * 60).start()
        results = {}
        for name in self.config.Explore.Planes:
            plane = MapPlane.find(name)
            if plane.id not in EXPLORE_PLANES:
                continue
            if limit.reached():
                break
            if not self.bigmap_plane_set(plane):
                logger.warning(f'Explore: {plane.cn} is not reachable yet')
                continue
            results.update(self.explore_plane(plane, limit))
        # What the fog left unknown is not recorded as locked for the other tasks
        self.teleport_locked -= self.explore_unknown
        self.world_teleports_save(record)
        logger.attr('ExploreResults', {t.cn: r for t, r in results.items() if r != ALREADY})
        self.ui_goto_main()
        self.config.task_delay(server_update=True)
