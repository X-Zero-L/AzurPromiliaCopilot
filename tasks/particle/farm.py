"""
全图锄大地 for 元素微粒 (ParticleFarm, GitHub issue #43): defeat the wild kibo camps of the maps whose kibo drop the
particles the account needs most, on a route from the landings, within a time budget.

One run:
1. The amounts and caps of the nine particles are read from the game (tasks/particle/ui.py) and shown on the
   dashboard; the weights and the camps follow from them (tasks/particle/plan.py).
2. With CombatSquad on, the strongest trio becomes the active squad (TeamSet.team_combat), and goes back at the end.
3. The route planner orders each map's camps into legs, and the legs of both maps go by weighted particles per
   second. Before a leg the big map around its way is looked at for special and rare kibo (异色 / 珍迹, the
   census), again after KIBO_RESCAN seconds (across runs); legs near them are skipped. The time budget starts with
   the first leg.
4. At each camp the field fight provokes the camp (its kibo stand still until attacked) and fights it out; camps
   beaten on the way count for their stop. A cleared camp is back in 600 s (RouteRecord, spawnerReborn 6|600).
   Elites (头目) come first where they are worth more a second: a leg each, up again 60 s after a kill until the kills
   of the day are used (BossDailyRecord, shared with the kibo farm). The game shows a respawn only after a teleport,
   the legs in between bring it.
5. The run ends on the time budget, when the expected amounts reach the targets, when no camp is left, or when the
   team is low. The amounts are read again: the gain of the run goes to the dashboard.

The owner's rule (never attack a 异色 / 星彩 / 珍迹 / special kibo) holds as in every open-world fight: camps within
PROTECTED_CAMP_M of a census sighting are not planned, and a special kibo near a camp ends its fight at once. The
camp's kibo show name plates before they engage: at a planned camp the plate gate of the challenges
(gate.CampGate) lets the plates whose tag names the camp's species through, untagged ones only inside
its spawn corridor, any other kibo's plate keeps FieldCombat's guard (no provoke, away from it). No card is thrown,
nothing is bought.

WorldFight (tasks/combat/world_fight.py) is the model: route_run over a RoutePlan, a stop handler that provokes
the field fight, a fight on the way near the stop counting for it.
"""
import math
import time
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass

from alasio.base.exception import GameTooManyClickError
from alasio.base.scheduler.task_entry import alasio_task
from alasio.base.timer import Timer
from alasio.logger import logger

from module.base.frames import save_frame, save_sheet
from module.base.lang import game_lang
from module.base.private import PrivateSheet
from module.config.config_file import ConfigFile
from module.turns import TurnLimit, turn_delay, turn_stopped
from tasks.chest.indicator import SCREEN_CENTRE_X
from tasks.combat.boss_count import BossCountMixin, BossUsedUp
from tasks.combat.enemy import enemy_bars
from tasks.combat.field import FIELD_RETREAT_HP, KIBO_QUIET, FieldCombat, FieldWorldGuard, SpecialNamed
from tasks.combat.keywords import CharacterKit
from tasks.combat.state import JOYSTICK_RADIUS
from tasks.combat.world_fight import elite_boss, elite_options
from tasks.daily.calls import quests_call
from tasks.daily.keywords import ActivityQuest_7, ActivityQuest_11
from tasks.explore.minigames.camp_defeat import in_corridor
from tasks.home.base import home_coin_guide
from tasks.kibo.farm import BOSS_DAILY_LIMIT, BossDailyRecord, species_family
from tasks.kibo.kibo import FOCAL_PX
from tasks.kibo.plate import plate_over, plate_scale
from tasks.kibo.plate_tracks import LINK_SCALE
from tasks.kibo.plate_view import OPEN_X, is_plate_covered, is_plate_kept_up, plate_after, plate_turn
from tasks.kibo.shiny import is_rare_name, is_shiny_name, plate_name, unproven_strict
from tasks.kibo.special import CLEAR_SECONDS, FIGHT_HIDES, SCAN_CLIENTS
from tasks.map.bigmap.scan import areas_meet
from tasks.map.control.lockon import FIGHT_LOCKON, lock_star
from tasks.map.keywords import MapMarkerType, MapPlane
from tasks.map.route.planner import RoutePlan, plan_route
from tasks.map.route.record import RouteRecord, respawn_time
from tasks.map.route.target import select_targets
from tasks.map.world.world import DONE, FAILED, SKIP, World
from tasks.particle.drop import drop_products
from tasks.particle.gate import CampGate
from tasks.particle.lock import SPECIAL_SIGNS, ParticleLock
from tasks.particle.plan import (
    CURRENCY_PARTICLE, PARTICLE_CURRENCY, PARTICLE_OPTIONS, PARTICLE_PLANES, PROTECTED_CAMP_M, ParticleGain,
    camp_elements, element_particles, elite_targets, is_elite, leg_seconds, leg_value, particle_targets,
    particle_targets_of, particle_weights, particles_reached, sort_legs, target_camp,
)
from tasks.particle.story import camp_end, camp_line, run_line
from tasks.particle.ui import ParticleUI
from tasks.planner.particle import particle_need
from tasks.stroll.census import CENSUS_MERGE, KIBO_KINDS, NOTIFY_KINDS, PROTECTED_KINDS, Census

# A fight on the way this close to the camp the route goes to is that camp's (aggro range of a camp)
CAMP_DOMAIN = 20.
# A camp closer than this to where she stands is around her: one look in its direction does not show all of it
CAMP_AROUND = 8.
# Metres it may stand higher or lower: beyond, a ledge may hide it
CAMP_LEVEL = 4.
# Seconds its place is looked at after the fight next to it
NEIGHBOUR_SECONDS = 1.5
# Her place right after a fight: two readings this close to each other, within so many seconds
PLACE_METRES = 2.
PLACE_SECONDS = 2
# Seconds between the pictures of the two readings: the next one may show the very same moment
PLACE_APART = 0.5
# False: the look is only compared with what the visit finds (ParticleNeighbourCheck), the route goes there all the
# same. How far a plate is seen for sure is not known, True once no "nothing there" was followed by a fight or a plate:
# a visit also ends in 'none' beside kibo whose plates could not be read
NEIGHBOUR_SKIP = False
# Seconds after a kill until an elite stands again (spawnerReborn 6|60) and is planned again
ELITE_RESPAWN = 65
# Seconds between two looks at the big map for special kibo (as the 全图逛街)
KIBO_RESCAN = 1800
# Sightings of special kibo count this long (a 异色 kibo stays up to a day)
KIBO_FRESH = 86400
# Minutes to the next run when the targets are not reached (the camps are back 10 min after their fight)
NEXT_RUN_MINUTES = 60
KIBO_NAMES = {'special_kibo': '异色奇波', 'rare_kibo': '珍迹奇波'}
# Out of a fight before the menus: screenshots in a row without enemy bar, auto battle or combo, and seconds at most
CLEAR_FRAMES = 3
LEAVE_SECONDS = 40
# Sheets with the plates of a camp kept in log/plates, one per camp fought
PLATE_SHEETS = 30
# Other camps within this many metres: their kibo are enemies like those of the camp the route goes to
CAMPS_AROUND = 30.
# Seconds, and px the star of lock-on may move, in which what was read on the plate of the locked kibo still counts: its
# plate flickers, and that of a big one is above the picture from close by. On a slow computer that is less than two
# looks (12-25: up to 5 s each): with nothing special here so many looks count as well, up to so many seconds
OWN_SECONDS = 5
OWN_LOOKS = 2
OWN_MOST = 12
OWN_STAR_PX = 250
# A plate that was not read is read after all: px its next one is off at most, looks that have to read it, and seconds
# from the first to the last of them: two quick pictures show the same moment
UNSURE_PX = 100
UNSURE_LOOKS = 2
UNSURE_APART = .5
# One look is enough up to so many seconds after the one that did not read it, if she sees as many plates as ever from
# here and reads every one of them, the next at most so many px off: none of 184 such looks was another plate
# (12-25, 12-26). Later than that 3 of 70 were
SOON_SECONDS = 2.5
SOON_PX = 200
# A plate this far up may leave the picture through the top while its kibo stands right next to her (小黑小白): one look
# at a plate near its place does not answer for it. On 12-28 08:58 such a kibo showed its plate on the look right before
# the hit only, the plate of one farther off ended the wait, and the hit landed on the one that was never read
HIGH_PX = 130
# With one plate less this many px to its sides it may stand behind another one, which came to its place. While she
# stands still 99 of 100 plates move less than 308 px to a side from one look to the next (202 of 12-24 and 12-25)
CROWD_PX = 300
# Times she looks again from the same place before she moves, which takes a look more: in 19 of the 37 waits of 12-25
# 19:23 she moved before a second look, the next look read 9 of the 18 others. None of the 15 stands of 12-25 and 12-26
# with more than 4 looks came to a fight after these
UNSURE_STAYS = 2
# But at least for so many seconds while it is in the picture with nothing in front of it. Two looks are 2 to 4 s here,
# and .6 s on a fast computer, where no plate can be read UNSURE_LOOKS times UNSURE_APART: in 80 visits of such a one
# (12-29) 125 of 294 stands had one look, every walk lost the places, and she attacked twice. From one look to the
# next, .3 s later, 1 plate of 5 is read that was not
UNSURE_STAY_SECONDS = 4.
# What was seen this many seconds ago is turned and walked to
SEEN_SECONDS = 8
# Degrees off the middle of the picture from which on the view is turned
FACE_DEGREES = 12
# From so many degrees on the middle of the new view was not in the picture before
SIDE_DEGREES = 45
# Turns of a visit to plates behind something (is_plate_covered), one for each and none while one of before is lost. On
# 12-25 and 12-26 these held the fight back for 258 of the 893 s that went by with a plate not read: from the same place
# it stays hidden
COVER_TURNS = 3
# Size of a plate up to which she walks, and how long
WALK_FAR = ((1.35, 1.4), (2., .8))
# Looks in a row that lock on something without a plate before she moves on: from the same place the next look says the
# same (12-24: 26 and 16 looks at a 重岩蹄 34 m off). A plate that is not sure is read on another look. That was
# measured with looks 1 to 3 s apart: at least so many seconds are from the first to the last
SAME_LOOKS = 2
SAME_APART = 1.
# Walks in a row to something locked on without a plate. In the two rounds of 12-24 the first showed a kibo to fight
# 6 times of 14, the second 3 of 7, a third or later one never (5): its plate is hidden by a tree or the ground, or
# it is far off
STAR_WALKS = 2
# Nor to one whose star is this low in the picture: a kibo so near would show its plate, this one stands below the
# ground she sees, down a slope or behind a rock. After none of 32 such walks the visit was won, after 17 of 39 to a
# higher one it was, the lowest of these at 295 (12-24, 12-25)
STAR_LOW = 330
# True: with nothing special here (particle_clear_look) what is locked on without a plate is attacked too, STAR_WALKS
# times. The ride there would be the only proof. Until that was seen to hold live (12-25) the line ParticleUnread and
# the picture <camp>_unread tell where it would have been done
ATTACK_UNREAD = False
# True: before a camp she gets off and on the mount, and what the game shows then tells if a special kibo is near
# (special_clear_scan, 9 to 13 s). On foot nothing shows a special kibo right next to her whose plate is above the
# picture. A sign ends the visit. No sign changes nothing: what the scan proves is forgotten at once, for an elite that
# comes into the fight too (EliteHold)
SCAN_CAMPS = True
# True: such a scan is a proof too, a plate that is not read holds nothing back after it. On 12-28 06:29 as many visits
# were won with it as without
SCAN_PROOF = False
# What plate_reading() makes of the HP bar under the 「Lv.N」 of an enemy that fights, no name
NO_NAME = frozenset('一二三十')
# plate_reading() gives these up before it reads a name. A second reading tells if there is one: on 29 pictures around
# special kibo 6 plates were given up, 4 had a name, a 星彩 among them (12-23)
NOT_READ = ('size', 'icon')
# How far from the place of the proof a fight may go on without the pauses: it covers COVER_METRES around that place
CALM_METRES = 10.
# Pictures of a plate without a name inside a fight, a camp and in all, and seconds between two of them
FIGHT_PICTURES = 2
FIGHT_FILES = 40
FIGHT_APART = 10.
# A lock on a kibo of the camp is kept for so many seconds after its plate was read last, and for so many times that she
# walks up to it or waits for another look, without one that may attack. On 12-28 she let it go before nearly every walk
# and locked on anew after it: 136 s in the 17 visits without a win, for 151 s of walks. At 10 s a slow computer had
# two walks in it: on 12-28 09:10 a visit ended after the second, on the way to the kibo with the lock on it
#
# KEEP_WALKS and STEP_SIZE are off, they showed no gain with REACH_SECONDS. Two slots of 12-28 went to 12 camps with 3
# walks, 55 s and 1.35 and to the same 12 without, in turn. 08:56 to 09:34: 4 camps won with them, 278 s for each, and
# 2 without, 474 s (load 16). 10:40 to 11:06: 1 with, 790 s, and 5 without, 148 s (load 9). In all 5 of 24 visits,
# 380 s, and 7 of 24, 241 s; 8 of 24 came to an attack both ways. What holds her up are the plates that are not read
KEEP_SECONDS = 20
KEEP_WALKS = 0
# Turns to a kibo of the camp before the lock-on, a visit
LOCK_FACES = 2
# A camp without a fight is left so many seconds and looks after the last thing that brought one nearer: one of its kibo
# read, an attack, a walk to what is locked on. Seconds alone gave a slow computer half of the looks (12-24 02:37: 23 in
# a visit without a fight, 1.9 s each; 18:00 and later: 11 to 14, 3.4 to 4.0 s each). While a plate that is not read
# keeps her waiting (KIBO_QUIET) it takes longer
IDLE_SECONDS = 15
IDLE_LOOKS = 5
IDLE_QUIET_SECONDS = 25
# The same in all, whatever is seen, and the seconds after which it is left with fewer looks too. On 12-26 the 19
# visits without a fight took 40 s each. After an attack it goes on for so many seconds more
ALL_SECONDS = 25
ALL_LOOKS = 8
# Not after ALL_SECONDS but after so many, if one of its kibo was read within OWN_RECENT, or the lock on it is kept
# (KEEP_SECONDS): she is on her way to it. On 12-28 the 25 s ended 11 of 17 visits like that. In the visits of 12-24 and
# 12-25, which had no such limit, 15 of 52 that had read one began their fight between 26 and 50 s, 66 s of looking for
# each; without one 8 of 61, 121 s each. A new camp costs more, about 250 s for a fight won. It was off from 0.4.62 to
# 0.4.72: KIBO_QUIET is 20 of the 25 s, so one plate not read after the 5th second ended the visit (12-29: 49 of 80)
OWN_RECENT = 10
REACH_SECONDS = 55
MOST_SECONDS = 75
HIT_SECONDS = 15
# Bursts of attacks after which she steps up to what is locked on: they did not start a fight from there. To one whose
# plate is still small after the first: of 67 visits with attacks (12-24 to 12-28) that one started a fight in 17, the
# second in 18 of 41. Off with a size of 0, see KEEP_WALKS
MISSED_BURSTS = 2
STEP_SIZE = 0.
STEP_SECONDS = .8
# Between two looks at the lines that say what was got (drop.py), one stays for about 3 s
DROP_SECONDS = 1.
# A short push towards a kibo of the camp that is not locked on, before it is attacked: she looks there then
AIM_SECONDS = .3
# Seconds until the star is gone after a lock-on is let go
LET_GO_SECONDS = .5
# Degrees of a turn when nothing was seen, and how many
TURN_AROUND = 120
TURNS_AROUND = 2
# Looks that read plates, all of them of kibo that no camp here has: she turns round once and leaves. On 61 visits of
# 12-25 none with two such looks and no kibo of the camp was won. Seconds until such a place is gone to again, and so
# many of one group (ParticleCamp) rest its other places as well
WRONG_LOOKS = 2
WRONG_REST = 3 * 3600
WRONG_PLACES = 2
# Camps in a row without a fight after which the rest of a leg is left. Legs with a camp this close to one of them, or
# with one of the same groups, go last, metres. 12-25 19:24: 9 visits next to each other took the whole time of the run
EMPTY_CAMPS = 3
EMPTY_METRES = 150.


def guide_particle_choices(characters):
    """Farm the planned attackers' elements and light/wood used by planned supports."""
    elements = set()
    for character in characters:
        kit = CharacterKit.find_or_none(character.name)
        if kit is None:
            continue
        currencies = element_particles((kit.element,))
        roles = ('爆发', '破坏', '猛攻')
        elements.update(CURRENCY_PARTICLE[currency] for currency in currencies
                        if kit.position_name in roles or CURRENCY_PARTICLE[currency] in ('light', 'wood'))
    return tuple(option for option in PARTICLE_OPTIONS if option in elements)


def is_plate_named(text, why):
    """
    Args:
        text (str): Read on a plate, as plate_reading() returns it
        why (str): Why it is not sure

    Returns:
        bool: If there is a name on it, or the picture ends where it would be
    """
    return why in ('special', 'place', 'word', 'edge') or why == 'text' and any(
        '\u3040' <= char <= '\u9fff' and char not in NO_NAME  # cn-only: strokes of a level tag, no word of the game
        for char in text)


def walk_seconds(size):
    """
    Args:
        size (float): Of a plate, 0 for a star

    Returns:
        float: Seconds to walk up to it, 0 if it is close
    """
    return next((seconds for far, seconds in WALK_FAR if size <= far), 0.)


@dataclass
class UnsurePlate:
    """
    A plate that was not read and holds the fight back
    """
    # Where it was on the screen last. None if she moved since and it may be anywhere, only y if she walked up to it
    x: int | None
    y: int | None
    # Plates that were within CROWD_PX of it, with itself
    crowd: int
    # time.time() of the last look that did not read it, looks in a row that did since, and when the first of these was
    at: float
    # When the picture of the last look that showed it was taken, 0 if she moved since
    shown: float = 0.
    # Its size, 0 if that is not known
    size: float = 0.
    # If something was above it that may be the word SPECIAL
    word: bool = False
    # If one look showed the colours of that word there: a read with the word taken back (CampGate) tells nothing of it
    coloured: bool = False
    reads: int = 0
    read_at: float = 0.
    # If it was once so far up that it may have left through the top
    high: bool = False

    def is_like(self, size):
        """
        Returns:
            bool: If a plate of this size may be this one: that of a kibo farther off is smaller. It is larger only
                where she walked up to it. Without a size nothing tells them apart, where it matters (HIGH_PX) it is
                another one
        """
        if not self.size or not size:
            return not self.high
        return self.size <= LINK_SCALE * size and (self.y is None or size <= LINK_SCALE * self.size)

    def is_at(self, icon):
        return (self.x is not None and abs(icon[0] - self.x) <= UNSURE_PX
                and (self.y is None or abs(icon[1] - self.y) <= UNSURE_PX))

    def is_near(self, icons):
        return self.x is not None and self.y is not None and any(
            math.dist((self.x, self.y), icon) <= SOON_PX for icon in icons)

    def crowd_of(self, icons):
        return [icon for icon in icons if self.x is not None and abs(icon[0] - self.x) <= CROWD_PX]


class ParticleFarmOver(Exception):
    pass


def particle_leg_elites(leg):
    """
    Returns:
        list[WorldBoss]: The elites a leg goes to, [] for a leg to camps
    """
    return [elite_boss(t) for t in leg.targets if is_elite(t)]


class ParticleSpecialStop(Exception):
    """
    A special kibo near during a camp fight: no further input, the camp is left. The first argument is what
    field_special_kibo() gives, or ('name', name) and a SpecialNamed as the second
    """


class ParticleFarm(ParticleLock, BossCountMixin, FieldWorldGuard, FieldCombat, World, ParticleUI):
    # Camp kibo start their fight within a few metres, a walk blocked closer than 12 m fights from there
    STOP_THRESHOLD = 3.
    STOP_BLOCKED = 12.

    particle_amounts: dict = None
    particle_caps: dict = None
    particle_weights: dict = None
    # Currency id -> amount the growth plan needs held, None if unknown or not asked for
    particle_plan_goal: dict = None
    particle_gain: ParticleGain = None
    particle_record: RouteRecord = None
    # The stop the route walks to, and the camp a fight on the way near it beat
    particle_walking = None
    particle_beaten_on_way = None
    # Targets of the leg that is run
    particle_leg_targets = ()
    # Camps in a row without a fight, how many places of a group had none of its kibo: {(kind, ParticleCamp id): n}, and
    # the places of the leg that rest for it
    particle_empty = ()
    particle_wrong: Counter = None
    # How the visits of this run ended, {story.ENDS: camps}
    particle_ends: Counter = None
    particle_resting = ()
    # RouteTarget.key -> what the look at a camp next to one just won gave, until it is visited
    particle_looked: dict = None
    # The plate gate of the camp being fought, None elsewhere
    _particle_gate: CampGate = None
    # Every plate that was looked at before the fight of that camp was started, None elsewhere, and the looks
    _particle_sheet: PrivateSheet = None
    _particle_looks = 0
    _particle_seen: Counter = None
    # The first look after a lock-on at that camp, written when the camp is over
    _particle_locked = None
    # (time, star) of the last look that read the plate of the locked kibo as one of the camp
    _particle_own = None
    # (time its plate was read, star, x of its plate or None, size) of a kibo of the camp that stays locked on, and the
    # walks up to it since a look that may attack
    _particle_kept = None
    _particle_kept_walks = 0
    # The plates that were not read and hold the fight back, and how often she looked again from this place
    _particle_unsure: tuple[UnsurePlate, ...] = ()
    # Plates near the top that were read, but not for as long as the word SPECIAL may take to come (particle_new_look)
    _particle_new: tuple[UnsurePlate, ...] = ()
    _particle_stays = 0
    # time.time() of the first of them
    _particle_stay_at = 0.
    # _field_kibo_at when the camp began
    _particle_quiet_before = 0.
    # Those of _particle_unsure that the last look did not read: _field_kibo_at is set for them a moment after it
    _particle_doubted: tuple[UnsurePlate, ...] = ()
    # (time, x, size of the plate) of what is to be turned to, and the turns without anything
    _particle_target = None
    # The star of lock-on on the look that saw what to walk to
    _particle_target_star = None
    _particle_turns = 0
    # Turns of the view of which it is not known that they were taken, over the whole visit
    _particle_turns_blind = 0
    # field_look_on(): the seconds of the visit are the limit
    FIELD_LOOKS = 1000
    # A camp stands around her, and the squad goes back right after the last one
    FIELD_LOOK_ROUND = True
    # A fight on the way was left by a teleport, the camp of that walk was not reached
    _particle_left = False
    # The first look before the fight, looks in a row to something locked on without a plate, walks in a row to that,
    # turns before the lock-on
    _particle_since = 0.
    # (time, looks) of the last step towards a fight
    _particle_step = 0., 0
    # (time, looks) of the last look that read a kibo of the camp
    _particle_own_read = 0., 0
    # If no special kibo can be here (is_special_seen_clear), and (x, size) of the plate to attack if something else is
    # locked on
    _particle_clear = False
    _particle_aim = None
    # If what is locked on is attacked without its plate, and the first look of this camp that would have attacked it
    # (ATTACK_UNREAD)
    _particle_blind = False
    _particle_unread = None
    # When looks showed plates that all name kibo of no camp here, and if she went closer before the first attack
    _particle_others = ()
    _particle_closer = False
    _particle_same = 0
    _particle_same_at = 0.
    _particle_star_walks = 0
    _particle_faces = 0
    # If a turn to a plate showed another side (SIDE_DEGREES): _field_turned until every plate there is read
    _particle_side = False
    # (x, y, size, plates within CROWD_PX of it) of the plate behind something to turn to on this look, where those are
    # that had their turn and were not read since, (None, None) if she moved after it, and the turns so far
    _particle_covered = None
    _particle_covers = ()
    _particle_cover_turns = 0
    # Every plate of the last look before the fight
    _particle_shown = ()
    # The camp and those around it, whose kibo are attacked as well
    _particle_camps = ()
    # The look after bursts of attacks that did not start a fight, written when the camp is over
    _particle_missed = None
    # When a look before the fight told last that nothing special is here, and if a special name was read since
    _particle_clear_at = 0.
    _particle_clear_place = None
    _particle_named = False
    # Looks of the fight that waited for a plate, those that did not (particle_fight_plates), and pictures of plates
    # without a name: (what the look did, screenshot)
    _particle_pauses = 0
    _particle_passed = 0
    # Of the pauses, those of a name that only the second reading showed, and if the last look had no pauses
    _particle_second = 0
    _particle_calm = False
    _particle_shot_at = 0.
    _particle_shots = ()
    # What each look before the fight told (ParticleVisit), the bursts of attacks that were to start it, and when the
    # last one was
    _particle_why = None
    _particle_attacks = 0
    _particle_hit_at = 0.
    # Bursts with a plate in the picture that was read on a look before only (CampGate)
    _particle_carried = 0
    # What the last looks before a hit said (field_start_held), and how long they took
    _particle_held = None
    _particle_held_seconds = 0.
    # Species of the kibo of the camps on the last look that read one, those of them she struck at, the products named
    # by the lines so far and when they were looked at, and the camps around of which one fell to her
    # (particle_fell_look)
    _particle_own_species = frozenset()
    _particle_struck = frozenset()
    _particle_drops = frozenset()
    _particle_drops_at = 0.
    _particle_fell = ()

    """
    Settings
    """

    def particle_choice(self):
        """
        Returns:
            tuple[tuple[str, ...], str]: Particles to farm; the setting that chose them, for the log
        """
        mode = self.config.ParticleFarm.ElementMode
        if mode == 'custom':
            chosen = tuple(e for e in self.config.ParticleFarm.Elements if e in PARTICLE_OPTIONS)
            if chosen:
                return chosen, 'ParticleFarm.Elements'
            logger.warning('No particle chosen, farming all of them')
        elif mode == 'plan' and self.particle_plan_goal is not None:
            # What the plan is short of, whether or not the coin guide has a use for it
            return tuple(e for e in PARTICLE_OPTIONS if PARTICLE_CURRENCY[e] in self.particle_plan_goal), \
                'the growth plan'
        elif home_coin_guide(self.config):
            from tasks.planner.model import plan_load
            plan = plan_load(self.config)
            chosen = guide_particle_choices(plan.characters) if plan is not None else ()
            if chosen:
                return chosen, 'Home.CoinGuide'
        return PARTICLE_OPTIONS, 'ParticleFarm.ElementMode'

    @property
    def particle_chosen(self):
        return self.particle_choice()[0]

    def particle_nothing(self, amounts):
        """
        Args:
            amounts (dict[int, int]): Of a run with nothing to do

        Returns:
            str: Why, for the log: the settings together can leave nothing to farm
        """
        chosen, by = self.particle_choice()
        goals = particle_targets_of(self.particle_caps, self.particle_target)
        reached = [f'{self.particle_name(c)} {amounts.get(c, 0)}/{goals[c]}'
                   for c in map(PARTICLE_CURRENCY.get, chosen) if goals[c]]
        if not reached:
            return f'{by} is short of no particle'
        left = '' if len(chosen) == len(PARTICLE_OPTIONS) else ', the others are not farmed'
        return f'{", ".join(reached)} reached the target, chosen by {by}{left}'

    @property
    def particle_target(self):
        """
        Returns:
            int | dict[int, int]: The target of the settings, or with ElementMode 'plan' what the growth plan needs in
                all, per currency id
        """
        if self.config.ParticleFarm.ElementMode == 'plan' and self.particle_plan_goal is not None:
            return self.particle_plan_goal
        return int(self.config.ParticleFarm.Target)

    """
    Amounts
    """

    def particle_update(self):
        """
        Read the particles and update the weights and the dashboard

        Pages:
            in: Any
            out: page_main
        """
        amounts, caps = self.particle_read()
        self.particle_amounts, self.particle_caps = amounts, caps
        self.particle_plan_goal = None
        if self.config.ParticleFarm.ElementMode == 'plan':
            need = particle_need(self.config, amounts=amounts) if amounts else None
            if need is None:
                logger.info('What the growth plan needs is not known, the target of the settings is used')
            else:
                logger.attr('ParticleNeed', {CURRENCY_PARTICLE[c]: n for c, n in need.items()})
                self.particle_plan_goal = {c: amounts.get(c, 0) + need[c] for c in CURRENCY_PARTICLE if c in need}
        self.particle_weights = particle_weights(amounts, caps, self.particle_target, self.particle_chosen)
        if not amounts:
            # What is short is still told by the last read, better than all the same
            last = particle_weights(*self.particle_last(), self.particle_target, self.particle_chosen)
            if any(last.values()):
                self.particle_weights = last
        self.particle_dashboard()
        self.ui_goto_main()

    def particle_dashboard(self, gain=0):
        amounts, caps = self.particle_amounts or {}, self.particle_caps or {}
        if not amounts:
            return
        goals = particle_targets_of(caps, self.particle_target)
        chosen = [c for c in CURRENCY_PARTICLE if CURRENCY_PARTICLE[c] in self.particle_chosen and goals[c]]
        if not chosen:
            return
        done = sum(min(amounts.get(c, 0), goals[c]) for c in chosen)
        total = sum(goals[c] for c in chosen)
        lowest = min(chosen, key=lambda c: amounts.get(c, 0) / max(goals[c], 1))
        eta = f'{self.particle_name(lowest)} {amounts.get(lowest, 0)}/{goals[lowest]}'
        with self.config.batch_set():
            card = self.config.ParticleOverall
            card.Progress = round(100 * done / total) if total else 0
            card.Eta = eta
            card.Value = sum(amounts.values())
            card.Total = sum(goals.values())
            from alasio.base.timer import getnow
            card.Time = getnow()
        if gain:
            self.config.ParticleFarmToday.update()
            self.config.ParticleFarmToday.add(gain)

    """
    Special kibo
    """

    def particle_census(self):
        return Census(ConfigFile(self.config, 'census'))

    def particle_kibo_scan(self, plane, areas):
        """
        Special and rare kibo of the big map into the census (as Stroll.stroll_kibo_scan): each new one is logged
        and sent to the owner, the camps around them are not farmed.

        Args:
            plane (MapPlane):
            areas (list[tuple]): (x1, z1, x2, z2) to look at

        Returns:
            list[tuple]: What was looked at: the views, and those of `areas` with nothing around them missed

        Pages:
            in: Any
            out: page_main
        """
        census = self.particle_census()
        since = time.time() - KIBO_FRESH
        wanted = [kind for kind in MapMarkerType.instances.values() if kind.id in KIBO_KINDS]
        for marker in self.bigmap_scan(plane, wanted=wanted, areas=areas):
            kind = KIBO_KINDS.get(marker.kind.id) if marker.kind is not None else None
            if kind is None or marker.position is None:
                continue
            if census.near(plane.id, marker.position, (kind,), CENSUS_MERGE, since=since) is None:
                x, z = marker.position
                logger.warning(f'发现{KIBO_NAMES[kind]} at ({x:.0f}, {z:.0f}) on {plane.cn}, never attacked')
                from module.notify import notify_special_kibo
                notify_special_kibo(self.config, kind=NOTIFY_KINDS[kind], plane=plane.cn, position=marker.position,
                             action=(
                    '锄大地已避开它附近的奇波营地，零攻击', 'the sweep keeps away from the camps near it, not attacked',
                    '近くのキボの群れを避けて周回します。攻撃しません'))
            census.add(plane.id, kind, marker.position)
        census.save()
        self.ui_goto_main()
        # An area can reach past the last view at the edge of the map: it is looked at if no view of it is missing
        return list(self.bigmap_scanned) + [
            area for area in areas if not any(areas_meet(area, missed) for missed in self.bigmap_missed)]

    def particle_scan_fresh(self, plane, points, now=None):
        """
        Look at the big map around the way of a leg for special kibo unless that was done in the last KIBO_RESCAN
        seconds (by this run or the one before). Only where she goes: the whole of 弗利斯城邦 took 9 to 15 min (live
        12-15, 12-22)

        Args:
            plane (MapPlane):
            points (list[tuple]): (x, z) of the landing and the stops of a leg, fights on the way as well keep away
                from what the census has

        Returns:
            bool: If looked at now
        """
        now = time.time() if now is None else now
        file = self.particle_file
        looks = ((file.load() if file.exists() else {}).get('looks') or {}).get(str(plane.id)) or []
        # Rows [x1, z1, x2, z2, time]
        looks = [row for row in looks if 0 <= now - row[4] < KIBO_RESCAN]
        areas = [area for area in map(self._particle_area, points) if not self._particle_looked(looks, area)]
        if not areas:
            logger.info(f'{plane.cn}: big map around this leg looked at within {KIBO_RESCAN // 60} min')
            return False
        seen = self.particle_kibo_scan(plane, areas)
        data = file.load() if file.exists() else {}
        # Whole planes of versions before 0.4.15
        data.pop('scans', None)
        data.setdefault('looks', {})[str(plane.id)] = looks + [
            [round(float(value), 1) for value in area] + [int(now)] for area in seen]
        file.save(data)
        return True

    @staticmethod
    def _particle_area(point):
        """(x1, z1, x2, z2) around a camp in which a special kibo keeps her away"""
        x, z = point
        return x - PROTECTED_CAMP_M, z - PROTECTED_CAMP_M, x + PROTECTED_CAMP_M, z + PROTECTED_CAMP_M

    @staticmethod
    def _particle_looked(looks, area):
        """If the corners of an area lie in areas looked at, all of these are larger"""
        x1, z1, x2, z2 = area
        return all(any(row[0] - 0.1 <= x <= row[2] + 0.1 and row[1] - 0.1 <= z <= row[3] + 0.1 for row in looks)
                   for x in (x1, x2) for z in (z1, z2))

    def particle_protected(self, plane):
        """
        Returns:
            list[tuple]: (x, z) of the special and rare kibo of the census on a plane
        """
        since = time.time() - KIBO_FRESH
        return [(row[1], row[2]) for row in self.particle_census().rows(plane, since=since)
                if row[0] in PROTECTED_KINDS]

    """
    Route
    """

    """
    Plates at a camp (the rule of challenge_plates.py, apc-plate-guard-policy 12-15): the camp's kibo show name plates
    before they engage, FieldCombat would never provoke them. At a planned camp a plate whose tag names one of the
    camp's species is a target; a plate without a readable tag only inside the camp's spawn corridor (8 m); any other
    species' plate pauses (FieldCombat's guard); a special kibo near stops the camp at once, mid-fight too.
    """

    @contextmanager
    def particle_gate(self, target):
        """
        Install the plate gate of a camp while it is fought

        Yields:
            CampGate | None: None for a target that is no particle camp
        """
        self._particle_sheet = self._particle_locked = self._particle_missed = None
        self._particle_since, self._particle_step, self._particle_own_read = 0., (0., 0), (0., 0)
        self._particle_clear = self._particle_blind = False
        self._particle_aim = self._particle_unread = None
        self._particle_same = self._particle_star_walks = self._particle_faces = 0
        self._particle_side, self._particle_covered, self._particle_covers = False, None, ()
        self._particle_cover_turns = 0
        self._particle_others, self._particle_closer = (), False
        self._particle_same_at = 0.
        self._particle_own = self._particle_target = self._particle_target_star = None
        self._particle_kept, self._particle_kept_walks = None, 0
        self._particle_unsure, self._particle_new, self._particle_stays = (), (), 0
        self._particle_quiet_before, self._particle_doubted = self._field_kibo_at, ()
        self._particle_clear_at, self._particle_clear_place, self._particle_named = 0., None, False
        self._particle_pauses = self._particle_passed = self._particle_second = 0
        self._particle_calm = False
        self._particle_shot_at, self._particle_shots = 0., []
        self._particle_turns = self._particle_turns_blind = self._particle_attacks = 0
        self._particle_hit_at = 0.
        self._particle_carried = 0
        self._particle_why = Counter()
        self._particle_held, self._particle_held_seconds = Counter(), 0.
        self._particle_shown = ()
        self._particle_own_species = self._particle_struck = self._particle_drops = frozenset()
        self._particle_drops_at, self._particle_fell = 0., ()
        self.particle_lock_reset(target)
        camp = target_camp(target) if target is not None else None
        if camp is None:
            yield None
            return
        # Every other camp has kibo of another species within reach of a look (12-23, the spawns of all camps)
        bystanders = not unproven_strict(self.config)
        self._particle_camps = camp, *(self.particle_camps_around(target) if bystanders else ())
        species = {kibo for near in self._particle_camps for kibo in near.species}
        gate = CampGate(species, label=f'ParticleCamp {camp.id} {camp.cn}')
        gate.bystanders = bystanders
        gate.corridor = lambda plate: in_corridor(self, target, target.position, plate)
        previous, self._particle_gate = self._particle_gate, gate
        self._particle_sheet, self._particle_looks = PrivateSheet(), 0
        self._particle_seen = Counter()
        try:
            yield gate
        finally:
            self._particle_gate = previous

    @staticmethod
    def particle_camps_around(target):
        """
        Returns:
            list[ParticleCamp]: The other camps within CAMPS_AROUND metres, elites are none. A random one stands there
                every day too, with one of its kibo. The same camp once more if it has another place there
        """
        near = (other for other in select_targets(target.plane, categories=('enemy_fixed', 'enemy_random'))
                if 0. < math.dist(other.position, target.position) <= CAMPS_AROUND)
        return [camp for other in near if not is_elite(other) and (camp := target_camp(other)) is not None]

    def particle_sheet_add(self, plates):
        """
        A cut-out of every plate of a look before the fight is started, with what was read. The names are in the log
        line of the gate at that time
        """
        image = self.device.image
        self._particle_looks += 1
        if not plates:
            return
        readings = [self._particle_gate.reading(image, plate) for plate in plates]
        self._particle_seen.update(why or 'read' for _, _, why in readings)
        now = time.strftime('%H:%M:%S')
        self._particle_sheet.add(image, [(plate.icon[0] - 15, plate.icon[1]) for plate in plates],
                                 [f'{now} {species or "? " + why}' for species, _, why in readings])

    def particle_sheet_keep(self, target, write=True):
        """
        Once the camp is over: a picture takes seconds to write on a small host (12-23: 1.7-3.5 s), half of the time a
        fight has to be started in

        Args:
            target (RouteTarget):
            write (bool): False for the line in the log alone
        """
        sheet, self._particle_sheet = self._particle_sheet, None
        locked, self._particle_locked = self._particle_locked, None
        missed, self._particle_missed = self._particle_missed, None
        unread, self._particle_unread = self._particle_unread, None
        shots, self._particle_shots = self._particle_shots, ()
        if sheet is None:
            return
        file = 'not written' if sheet.cells else 'no plate'
        if write:
            name = f'{target.plane}_{target.position[0]:.0f}_{target.position[1]:.0f}'
            if sheet.cells:
                file = save_sheet(sheet, 'plates', name, keep=PLATE_SHEETS)
            if locked is not None:
                save_frame(locked, 'particle', f'{name}_locked')
            if missed is not None:
                save_frame(missed, 'particle', f'{name}_missed')
            if unread is not None:
                save_frame(unread, 'particle', f'{name}_unread')
            for number, (did, image) in enumerate(shots):
                save_frame(image, 'particle_fight', f'{name}_{did}_{number}', keep=FIGHT_FILES)
        logger.attr('ParticlePlates', f'{self._particle_looks} looks, {dict(self._particle_seen)}, '
                                      f'{sheet.left_out} left out, {file}')

    def field_kibo_plates(self):
        seen = super().field_kibo_plates()
        gate = self._particle_gate
        if gate is None:
            return seen
        if not self._field_starting:
            unsure = self.particle_fight_plates(seen)
            if not enemy_bars(self.device.image):
                # Reading takes up to 0.6 s: not while one fights her
                self.particle_fell_look(self.device.image)
            return unsure
        star = lock_star(self.device.image)
        self.particle_lock_look(star)
        gate.look(self.device.image, self.particle_shown_at(), seen)
        self._particle_shown = seen
        self.particle_sheet_add(seen)
        unsure = gate.filter(self, seen, star=star, tags=False)
        names = self.particle_special_look(seen)
        now = time.time()
        self._particle_since = self._particle_since or now
        if not self._particle_step[1]:
            self._particle_step = now, self._particle_looks
        since = self.particle_clear_look(names)
        self._particle_clear = bool(since)
        if self._particle_clear:
            self._particle_clear_at, self._particle_clear_place = since, self.minimap.position
            # A plate that is not read keeps nothing back then
            unsure, self._particle_unsure = [], ()
            self._field_kibo_at = self._field_special_at
        own = {gate.species(self.device.image, plate) for plate in seen if gate.is_own(self.device.image, plate)}
        if own:
            self._particle_own_species = frozenset({gate.locked} if gate.locked in own else own)
            self._particle_own_read = self._particle_step = now, self._particle_looks
            self._particle_star_walks = 0
        elif seen and gate.sure and (not self._particle_others
                                     or self.particle_shown_at() - self._particle_others[-1] >= SAME_APART):
            self._particle_others += self.particle_shown_at(),
        self.particle_same_look(seen, star)
        self._field_own = self.particle_own_look(seen, star)
        self.particle_keep_look(seen, star)
        self.particle_unsure_look(seen, unsure)
        self.particle_cover_look(seen)
        self._particle_known += (self.particle_shown_at(),
                                 self._particle_clear
                                 or bool(seen) and gate.sure and not unsure and not self._particle_unsure),
        self.particle_target_look(seen, star)
        self._particle_why[self.particle_why(seen, unsure, star)] += 1
        if self.is_particle_same() and not self._field_own or self.particle_time_over():
            self._field_idle = True
        if gate.locked and not self._field_own and gate.locked not in gate.names.values():
            # A kibo of no camp is locked on, nothing comes of waiting beside it
            self._field_idle = True
        if not self._field_own:
            # Else she strikes now, that look is read after it
            self.particle_fell_look(self.device.image)
        if self.is_particle_camp_fallen(self._particle_camps[0]):
            # Nobody is left to strike
            self._field_own, self._field_idle = False, True
        return unsure

    def particle_special_look(self, seen):
        """
        Args:
            seen (list[KiboPlate]): Every plate of this look, after gate.look()

        Returns:
            list[tuple[str, str]]: Name and why it is not read, of each

        Raises:
            ParticleSpecialStop: If one names a special kibo, or the word SPECIAL is on the screen
        """
        gate, image = self._particle_gate, self.device.image
        names = [gate.reading(image, plate)[1:] for plate in seen]
        special = 'SPECIAL' if gate.is_word_shown(image) else \
            next((name or 'SPECIAL' for name, why in names if why == 'special'), None)
        if special is not None:
            self._particle_why['a special name'] += 1
            plate = next((plate for plate, (_, why) in zip(seen, names) if why == 'special'), None)
            # The word may stand above a plate that is not found
            named = SpecialNamed('SPECIAL', True) if plate is None else self.field_special_named(plate, special)
            raise ParticleSpecialStop(('name', special), named)
        return names

    def particle_fell_look(self, image):
        """
        Read if a kibo of a camp fell: a line with a product of the kibo she struck at, that was on no look of the
        visit before. On 12-28 the first strike beat the only kibo of a camp, no fight was ever seen and the visit
        was counted as empty. It tells what to count, never what to strike.
        """
        now = time.time()
        if not self._particle_struck or self._particle_fell or now - self._particle_drops_at < DROP_SECONDS:
            return
        self._particle_drops_at = now
        new = drop_products(image) - self._particle_drops
        # All of the visit: a line misread on one look is no new one on the next
        self._particle_drops |= new
        self._particle_fell = tuple(camp for camp in self._particle_camps
                                    if new & set(camp.products) and self._particle_struck & set(camp.species))
        if self._particle_fell:
            logger.attr('ParticleFell', f'{" / ".join(f"{camp.id} {camp.cn}" for camp in self._particle_fell)}, '
                                        f'got {sorted(new)}')

    def is_particle_camp_fallen(self, camp):
        """
        Returns:
            bool: If the kibo that fell was the only one of the camp
        """
        return self._particle_fell == (camp,) and camp.kind == 'enemy_fixed' and camp.members == 1

    def particle_fight_plates(self, seen):
        """
        Plates of a look inside the fight. One that is not read stopped the fight for up to 5 s, and more than half of
        the time of a fight went into that (12-25: 290 of 516 s). What was not read had a name on it 10 times of 214
        (12-24, 12-25), the rest are the levels of the enemies she fights, over an HP bar that was not recognized, and
        lights that look like the icon.

        None of 309 pictures around a special kibo was told by a plate that is not read (12-22 to 12-25). In a fight on
        foot it is told by the word SPECIAL above it and the name, neither its marker nor its figure on the minimap
        shows. So without particle_calm_over() only a plate with a name on it stops the fight.

        Args:
            seen (list[KiboPlate]):

        Returns:
            list[KiboPlate]: Those that are to stop it

        Raises:
            ParticleSpecialStop: If one names a special kibo
        """
        gate, image = self._particle_gate, self.device.image
        self._field_own = False
        if not seen:
            return seen
        over = self.particle_calm_over()
        if over and self._particle_calm:
            logger.attr('ParticleCalm', f'over: {over}')
        self._particle_calm = calm = not over
        unsure = gate.filter(self, seen, tags=not calm)
        self._field_own = gate.own
        readings = [gate.reading(image, plate) for plate in seen]
        for plate, (_, text, why) in zip(seen, readings):
            if why == 'special':
                raise ParticleSpecialStop(('name', text or 'SPECIAL'), self.field_special_named(plate, text))
        if any(species in gate.names.values() for species, _, _ in readings):
            self._particle_own_read = time.time(), max(self._particle_looks, 1)
        named = [plate for plate, (species, text, why) in zip(seen, readings)
                 if not species and is_plate_named(text, why)]
        if calm and unsure and not named:
            # One is enough to stop, a reading takes up to seconds on a slow computer
            named = next(([plate] for plate, (species, _, why) in zip(seen, readings)
                          if not species and why in NOT_READ and self.is_particle_name(plate)), [])
            self._particle_second += bool(named)
        if calm:
            self._particle_passed += bool(unsure and not named)
            # With a name on one of them she keeps away from all that are not read, not only from that one. One inside
            # the camp is not listed by the gate
            unsure = unsure + [plate for plate in named if plate not in unsure] if named else []
        self._particle_pauses += bool(unsure)
        if not named and not gate.sure:
            self.particle_fight_shot('paused' if unsure else 'passed', seen)
        return unsure

    def is_particle_name(self, plate):
        """
        The second reading of a plate that plate_reading() gave up. The name of a special one ends the calm of the visit

        Returns:
            bool: If there is a name on it
        """
        name = plate_name(self.device.image, plate)
        if is_rare_name(name):
            raise ParticleSpecialStop(('name', name), self.field_special_named(plate, name))
        if is_shiny_name(name):
            self._particle_named = True
        return is_plate_named(name, 'text')

    def particle_calm_over(self):
        """
        Returns:
            str: Why every plate that is not read stops this fight. '' if only one with a name does: the ride here
                showed that nothing special is near, not longer ago than that proof holds and not farther than
                CALM_METRES from here, no sign of one was seen since, and a kibo of the camp was read. Never under the
                strict setting or on JP (particle_clear_look)
        """
        if not self._particle_clear:
            return 'no proof'
        if not self._particle_own_read[1]:
            return 'no kibo of the camp was read'
        if self._particle_named:
            return 'the name of a special kibo'
        if self._special_sign_at >= self._particle_clear_at:
            return 'a sign of a special kibo'
        seconds = time.time() - self._particle_clear_at
        if seconds > CLEAR_SECONDS:
            return f'the proof is {seconds:.0f} s old'
        here, place = self.minimap.position, self._particle_clear_place
        if here is None or place is None:
            return 'her place is not known'
        metres = math.dist(here, place)
        return f'{metres:.0f} m from the place of the proof' if metres > CALM_METRES else ''

    def particle_fight_shot(self, did, plates):
        """
        Keep a picture of a plate without a name, what it is can only be seen on one. Written when the camp is over

        Args:
            did (str): 'paused' or 'passed'
            plates (list[KiboPlate]):
        """
        now = time.time()
        if len(self._particle_shots) >= FIGHT_PICTURES or now - self._particle_shot_at < FIGHT_APART:
            return
        self._particle_shot_at = now
        self._particle_shots.append((did, self.device.image.copy()))
        logger.attr('ParticleFight', f'{self._particle_gate.label}, {did} beside {plates}, picture kept')

    def particle_clear_look(self, names):
        """
        The camp's kibo stand among others, behind trees and buttons, and one plate of four that is not read kept every
        second visit without a fight (12-24, 12-25). What has to be sure is that nothing special is here, and the marker
        tells that better than the plates: it shows through everything. Not under the strict setting.

        Args:
            names (list[tuple[str, str]]): Name and reason of the plates of this look

        Returns:
            float: Since when no special kibo can be here, by the looks of the way (special_seen_since) or the scan from
                the mount (particle_scan), and by this one. 0. if one can
        """
        if not self._particle_gate.bystanders or any(why == 'special' for _, why in names):
            return 0.
        return max(self.special_seen_since(), self.particle_scan_since())

    def particle_scan_since(self):
        """
        What the scan from the mount proves, by the rules of the looks of the ride (special_seen_since): nothing near a
        place of a 珍迹 kibo, nothing until FIGHT_HIDES after a fight that hides the marker. And nothing at all once she
        fought since: what came near meanwhile was hidden, and on foot the game does not search as far as at the scan.
        A bar on this look is the fight that begins now, the scan before it is what lets that go on without pauses.

        Returns:
            float: When it was, time.time(). 0. if it proves nothing here and now
        """
        if not SCAN_CAMPS or not SCAN_PROOF or not self.field_marker_clear() or self.is_rare_place():
            return 0.
        at = self._special_clear[0]
        if (self._special_fight_at >= at
                or time.time() - max(self._special_hidden_at, self._special_fight_at) < FIGHT_HIDES):
            self._particle_why['a fight after the scan'] += 1
            return 0.
        return at

    def particle_scan(self, target):
        """
        The scan from the mount beside a camp whose kibo are to be attacked, if the way here proved nothing. An elite
        has its own (field_fight). It is there to stop her; only with SCAN_PROOF it lets her do more than without it.

        Raises:
            ParticleSpecialStop: If it showed a sign of a special kibo
        """
        if (not SCAN_CAMPS or target is None or is_elite(target) or target_camp(target) is None
                or unproven_strict(self.config) or game_lang() not in SCAN_CLIENTS or self.special_seen_since()):
            return
        if SCAN_PROOF and self.is_rare_place():
            logger.attr('ParticleScan', 'a place of a 珍迹 kibo, its absence cannot be proven')
            return
        before = self._special_clear
        if before is not None and (not SCAN_PROOF or self._special_fight_at >= before[0]):
            # The one before the last fight is not enough, nor one from up to 30 m away to find what is next to her
            self._special_clear = None
        start = time.time()
        clear = self.special_clear_scan()
        logger.attr('ParticleScan', f'nothing special near: {clear}, {time.time() - start:.1f}s')
        sign = not clear and self.field_marker_sign(start)
        if not SCAN_PROOF and not sign:
            # As if there had been no scan
            self._special_clear = before
        if sign:
            x, z = self.minimap.position or target.position
            raise ParticleSpecialStop(('marker', x, z, time.time()))

    def particle_same_look(self, seen, star):
        """
        Count the looks in a row that lock on something without a plate
        """
        if star is None or seen and (self._particle_gate.locked or not self._particle_clear
                                     or self._particle_own_read[1] == self._particle_looks):
            self._particle_same = 0
            return
        self._particle_same += 1
        if self._particle_same == 1:
            self._particle_same_at = self.particle_shown_at()

    def is_particle_same(self):
        """
        Returns:
            bool: If the next look from here would only show the same star without a plate
        """
        return (self._particle_same >= SAME_LOOKS
                and self.particle_shown_at() - self._particle_same_at >= SAME_APART)

    def particle_shown_at(self):
        """
        Returns:
            float: When the picture came from the game, now if the device does not know it
        """
        return self.device.frame_time or time.time()

    def particle_why(self, seen, unsure, star):
        """
        Returns:
            str: Why this look attacks or not, for the line of the visit in the log
        """
        gate = self._particle_gate
        if not self._field_own and (unsure or seen and not gate.sure):
            return 'a plate not read'
        if time.time() - self._field_kibo_at < KIBO_QUIET:
            return 'quiet after a plate not read'
        if self._field_own:
            if self._particle_blind:
                return 'locked on, nothing special near'
            return 'its own, another one locked on' if self._particle_aim else \
                'its own' if seen and (gate.own or gate.locked) else 'its own, read before'
        if not seen:
            return 'no plate' if star is None else 'locked on, no plate'
        return 'another one locked on' if gate.locked else 'no plate at the star' if star is not None else 'not its own'

    def particle_time_over(self):
        """
        Returns:
            bool: If this camp had its seconds without a fight
        """
        if not self._particle_since:
            return False
        now, looks = time.time(), self._particle_looks
        seconds = now - self._particle_since
        if seconds >= MOST_SECONDS:
            return True
        if now - self._particle_hit_at < HIT_SECONDS:
            return False
        reached = self._particle_own_read[1] and now - self._particle_own_read[0] <= OWN_RECENT
        if seconds >= (REACH_SECONDS if reached or self.is_particle_kept() else ALL_SECONDS) and looks >= ALL_LOOKS:
            return True
        since, step = self._particle_step
        return (now - since >= (IDLE_SECONDS if self._particle_clear else IDLE_QUIET_SECONDS)
                and looks - step >= IDLE_LOOKS)

    def is_particle_elsewhere(self):
        """
        Returns:
            bool: If the camp is not here: plates of other kibo were read, none of its own
        """
        return len(self._particle_others) >= WRONG_LOOKS and not self._particle_own_read[1]

    def particle_closer(self):
        """
        Up to the kibo of the camp that is locked on, once, before the first attack. On 21 of the 32 pictures kept at a
        second burst (12-24, 12-25) the first had hit nothing, the kibo stood too far off. How far cannot be read: a
        plate is as big at 5 m as at 15 m. The next look tells if it may be attacked.

        Returns:
            bool: If she walked
        """
        target, star = self._particle_target, lock_star(self.device.image)
        if self._particle_closer or self._particle_attacks or star is None or target is None or not target[2]:
            return False
        self._particle_closer = True
        seconds = walk_seconds(target[2])
        if not seconds:
            return False
        logger.info(f'Camp: closer before the first attack, size {target[2]:.1f}, {seconds}s')
        self.particle_walk(math.degrees(math.atan((star[0] - SCREEN_CENTRE_X) / FOCAL_PX)), seconds)
        self._particle_step = time.time(), self._particle_looks
        return True

    def field_tap(self, button):
        super().field_tap(button)
        if button is FIGHT_LOCKON:
            self._particle_kept = None
        if button is FIGHT_LOCKON and not self._particle_locking:
            # The view may turn as soon as nothing is locked on
            self.particle_tracks_lost()

    def particle_tracks_lost(self):
        """
        No plate of the next look is surely one of those before
        """
        if self._particle_gate is not None:
            self._particle_gate.tracks.moved()
        self._particle_new = ()
        for plate in self._particle_unsure:
            plate.shown = 0.

    def field_start_stay(self):
        if self.is_particle_stay():
            logger.info('Camp: a plate is not read, another look from here')
            return True
        if self._particle_lock_calm and self.is_particle_kept():
            # Closer with the lock on, nothing is hit before every plate is read. Only where a lock-on starts no fight
            self._field_idle = True
            return True
        return False

    def field_word(self, plate):
        gate, word = self._particle_gate, super().field_word(plate)
        if word == 'word' and gate is not None \
                and gate.is_word_empty(self.device.image, plate, self.field_plates_shown()):
            return ''
        return word

    def is_field_start_seen(self, plates):
        return self._particle_gate is not None and self._particle_gate.is_proven(self.device.image, plates)

    def field_start_held(self):
        began = time.time()
        held = super().field_start_held()
        if held in ('', 'new plate', 'word'):
            held = self.particle_last_look() or held
        # Last, and only where a hit would follow: it takes longer than a look
        held = held or self.field_missed_look(self.field_plates_shown())
        if self._field_missed_special is not None and held == 'special':
            plate, text = self._field_missed_special
            raise ParticleSpecialStop(('name', text or 'SPECIAL'), self.field_special_named(plate, text))
        self._particle_held[held or 'hit'] += 1
        self._particle_held_seconds += time.time() - began
        return held

    def particle_last_look(self):
        """
        The picture right before the hit, read like every look before it. What was read a moment ago is no reason to
        hit: another kibo may be locked on now. A plate that only this picture shows is remembered as well, on the next
        one it may be above the picture (HIGH_PX).

        Returns:
            str: What holds the hit back, '' if nothing does

        Raises:
            ParticleSpecialStop: If a plate names a special kibo
        """
        gate, image = self._particle_gate, self.device.image
        if gate is None or self._particle_clear:
            return ''
        seen, star = super().field_kibo_plates(), lock_star(image)
        gate.look(image, self.particle_shown_at(), seen)
        gate.filter(self, seen, star=star, tags=False)
        self.particle_special_look(seen)
        doubt = [plate for plate in seen if not gate.species(image, plate)]
        if doubt:
            self._field_kibo_at = now = time.time()
            for plate in doubt:
                x, y = plate.icon
                self._particle_unsure = tuple(other for other in self._particle_unsure if not other.is_at((x, y))) + (
                    UnsurePlate(x, y, sum(abs(other.icon[0] - x) <= CROWD_PX for other in seen), now,
                                self.particle_shown_at(), plate_scale(image, plate),
                                word=gate.reading(image, plate)[2] == 'word', high=y <= HIGH_PX,
                                coloured=gate.is_word_coloured(image, plate)),)
        gone = self.particle_plate_gone(seen)
        if doubt:
            return 'a plate not read'
        if gone:
            return 'a plate is gone'
        if gate.is_empty_early(image, seen):
            # Nothing of the word there, on too few looks: she looks on, the wait does not begin
            return 'the word not surely away'
        return '' if seen and gate.own else 'its own not locked on'

    def field_attack(self, taps=3):
        if not self._field_starting:
            super().field_attack(taps)
            return
        aim, self._particle_aim = self._particle_aim, None
        # She steps forward with every hit
        self.particle_tracks_lost()
        if aim is None and self.particle_closer():
            return
        if aim is not None:
            # Away from what is locked on, to the kibo that was read
            self.particle_let_go()
            if abs(self.particle_go(*aim, least=AIM_SECONDS)) > SIDE_DEGREES:
                # None of what is before her now was in the picture: a whole look first
                return
            self.device.screenshot()
            if self.field_start_held():
                return
        self._particle_attacks += 1
        self._particle_step = time.time(), self._particle_looks
        self._particle_hit_at = time.time()
        self._particle_carried += bool(self._particle_gate is not None and self._particle_gate.carried)
        star, target = lock_star(self.device.image), self._particle_target
        if self._particle_attacks == MISSED_BURSTS:
            self._particle_missed = self.device.image.copy()
        before = self.device.image.copy()
        super().field_attack(taps)
        self.particle_strike(before)
        degree = 0. if star is None else math.degrees(math.atan((star[0] - SCREEN_CENTRE_X) / FOCAL_PX))
        if self._particle_blind:
            # How far it is off is not known
            self._particle_star_walks += 1
            self.particle_walk(degree, WALK_FAR[0][1])
        elif (self._particle_attacks >= MISSED_BURSTS and (star is not None or aim is not None)
              or star is not None and target is not None and 0. < target[2] <= STEP_SIZE):
            # The burst before did not start a fight either, or it is still far off: closer for the next one
            self.particle_walk(degree, STEP_SECONDS)

    def particle_strike(self, before):
        """
        Remember what she struck at, and the lines that were there before

        Args:
            before (np.ndarray): The look before the strike. Read after it, a strike waits for nothing
        """
        if self._particle_blind or not self._particle_camps or self._particle_camps[0].kind == 'boss':
            return
        if self._particle_struck:
            self.particle_fell_look(before)
        else:
            self._particle_drops = drop_products(before)
        self._particle_struck |= self._particle_own_species

    def particle_own_look(self, seen, star):
        """
        Args:
            seen (list[KiboPlate]): Every plate of this look, read by the gate
            star (tuple[int, int] | None): lock_star()

        Returns:
            bool: If what an attack hits is surely an ordinary kibo of a camp, by its plate on this look. One read a
                moment ago does not count: the lock may have gone over to a tall kibo next to her, whose plate is above
                the picture. Never with a plate in the picture that was not read, unless nothing special can be here
                (particle_clear_look)
        """
        gate = self._particle_gate
        self._particle_aim, self._particle_blind = None, False
        if self._field_lock_new or gate.locked and gate.locked not in gate.names.values():
            # Another one may be locked on now
            self._particle_own = None
        if self._particle_clear:
            return self.particle_clear_own(seen, star)
        if gate.locked and not gate.own:
            self._particle_own = None
        if star is None and self._field_lock_kept:
            # The view did not turn to what is locked: what is next to the crosshair is not it
            return False
        if seen and gate.own:
            if star is not None:
                self._particle_own = time.time(), star
            return True
        return False

    def particle_keep_look(self, seen, star):
        """
        If the lock on a kibo of the camp is to stay while its plate is not read: the star is where it was, nothing on
        this look may be a sign of a special kibo, and no kibo of another species is under it. It says where to walk,
        not what may be attacked, that is particle_own_look() alone.
        """
        gate, image = self._particle_gate, self.device.image
        kept, self._particle_kept = self._particle_kept, None
        if self._field_own:
            self._particle_kept_walks = 0
        if star is None or any(gate.reading(image, plate)[2] in SPECIAL_SIGNS for plate in seen):
            return
        if not self._particle_lock_calm and (
                self._particle_unsure or any(not gate.species(image, plate) for plate in seen)):
            # Where a lock-on may start a fight none is kept beside a plate that is not read
            return
        off, plate = min(((plate_over(image, plate, star), plate) for plate in seen), key=lambda row: row[0],
                         default=(math.inf, None))
        if off == math.inf:
            if kept is not None and math.dist(kept[1], star) <= OWN_STAR_PX:
                self._particle_kept = kept[0], star, None, kept[3]
            return
        x, size = plate.icon[0], plate_scale(image, plate) or plate.scale
        if gate.is_own(image, plate):
            self._particle_kept = time.time(), star, x, size
        elif not gate.species(image, plate) and kept is not None and math.dist(kept[1], star) <= OWN_STAR_PX:
            self._particle_kept = kept[0], star, x, size

    def is_particle_kept(self):
        return (self._particle_kept is not None and self._particle_kept_walks < KEEP_WALKS
                and time.time() - self._particle_kept[0] <= KEEP_SECONDS)

    def particle_walk_kept(self):
        """
        Up to the kibo of the camp that is locked on. Close to it the next look is from here
        """
        _, star, x, size = self._particle_kept
        self._particle_kept_walks += 1
        # What was read before the walk is no reason to attack after it
        self._particle_target = self._particle_own = None
        seconds = walk_seconds(size)
        logger.info(f'Camp: the lock on its own kibo stays, size {size:.1f}, {seconds}s up to it')
        self.particle_walk_ahead(x, math.degrees(math.atan((star[0] - SCREEN_CENTRE_X) / FOCAL_PX)), seconds)

    def is_particle_recent(self, since, look):
        """
        Returns:
            bool: If a kibo of the camp that was read a moment ago still counts with nothing special here, by
                OWN_SECONDS or OWN_LOOKS
        """
        seconds = time.time() - since
        return seconds <= OWN_SECONDS or self._particle_looks - look <= OWN_LOOKS and seconds <= OWN_MOST

    def particle_clear_own(self, seen, star):
        """
        particle_own_look() with nothing special here: any kibo of the camp that is read is attacked, wherever the star
        is. With none in the picture it is the one locked on that was read a moment ago. With ATTACK_UNREAD it is
        whatever is locked on, if a kibo of the camp was read a moment ago, or after SAME_LOOKS looks at it, but not
        after a turn of the view (_field_turned).
        """
        gate, image = self._particle_gate, self.device.image
        if star is not None and gate.locked in gate.names.values():
            self._particle_own = time.time(), star
            return True
        own = [plate for plate in seen if gate.is_own(image, plate)]
        if own:
            sizes = {plate.icon: plate_scale(image, plate) or plate.scale for plate in own}
            plate = max(own, key=lambda p: sizes[p.icon])
            self._particle_aim = plate.icon[0], sizes[plate.icon]
            return True
        if star is None or gate.locked:
            return False
        if self._particle_own is not None and math.dist(self._particle_own[1], star) <= OWN_STAR_PX \
                and self.is_particle_recent(self._particle_own[0], self._particle_own_read[1]):
            return True
        if self._field_lock_kept or self._field_turned:
            return False
        unread = self._particle_star_walks < STAR_WALKS and (
            self._particle_own_read[1] > 0 and self.is_particle_recent(*self._particle_own_read)
            or self.is_particle_same())
        if unread and self._particle_unread is None:
            self._particle_unread = image.copy()
            shown = [look[0] for look in self._special_looks]
            logger.attr('ParticleUnread', f'{gate.label}, locked on without a plate: {star}, '
                                          f'{"attacked" if ATTACK_UNREAD else "not attacked"}, nothing special on '
                                          f'{len(shown)} looks from the mount within '
                                          f'{max(shown, default=0.) - min(shown, default=0.):.0f}s')
        self._particle_blind = unread and ATTACK_UNREAD
        return self._particle_blind

    def particle_unsure_look(self, seen, unsure):
        """
        No fight is started for KIBO_QUIET s after a plate that was not read, the kibo may stand beside the picture. If
        looks after it read a plate at its place, it was that one. Not with one plate less around it: it may be hidden
        behind another. What leaves the picture elsewhere does not matter.
        """
        gate, image, now = self._particle_gate, self.device.image, time.time()
        for plate in self._particle_doubted:
            plate.at = max(plate.at, self._field_kibo_at)
        read = [plate.icon for plate in seen if gate.species(image, plate)
                and (gate.bystanders or gate.is_own(image, plate))]
        doubt = [plate.icon for plate in seen if plate.icon not in read]
        shown = self.particle_shown_at()
        waited = [plate for plate in self._particle_unsure if now - plate.at <= KIBO_QUIET]
        sizes = {plate.icon: plate_scale(image, plate) for plate in seen if waited or plate.icon in doubt}
        sure = [icon for icon in read if not gate.is_word_taken(image, icon)]
        left = [plate for plate in waited if not any(plate.is_at(icon) for icon in doubt)
                and not (seen and self.is_particle_read(plate, sure if plate.coloured else read, doubt, sizes))]
        if not doubt and not gate.doubt and len(read) >= gate.tracks.most:
            # As many as ever since she stands here, all of them read: one look is enough soon after it
            left = [plate for plate in left if plate.word or plate.high or shown - plate.shown > SOON_SECONDS
                    or not plate.is_near([icon for icon in read if plate.is_like(sizes[icon])])]
        words = [plate.icon for plate in seen if gate.reading(image, plate)[2] == 'word']
        coloured = [plate.icon for plate in seen if gate.is_word_coloured(image, plate)]
        for x, y in doubt:
            before = [plate for plate in waited if plate.is_at((x, y))]
            if unsure or before:
                plate = UnsurePlate(x, y, 0, now if unsure else max(plate.at for plate in before), shown, sizes[x, y])
                plate.crowd = max([len(plate.crowd_of(read + doubt)), *(other.crowd for other in before)])
                plate.word = (x, y) in words or any(other.word for other in before)
                plate.coloured = (x, y) in coloured or any(other.coloured for other in before)
                plate.high = y <= HIGH_PX or any(other.high for other in before)
                left.append(plate)
        self._particle_doubted = tuple(plate for plate in left if plate.at == now)
        self._particle_unsure = tuple(left)
        left += self.particle_plate_gone(seen)
        if waited and not (left and max(plate.at for plate in left) >= max(plate.at for plate in waited)):
            if not left:
                logger.info('The plates that were not read are read now')
            # Not that of a special kibo or of a plate that was overlooked, nor one from before this camp. Of those
            # that are left each has its own time: one that was read since does not hold the fight back for longer
            # than the last of them does
            self._field_kibo_at = min(self._field_kibo_at, max(
                self._field_special_at, self._field_missed_at, self._particle_quiet_before,
                *(plate.at for plate in left)))
        if self._particle_side and gate.sure and not left:
            # What the turn showed has its names
            self._field_turned = self._particle_side = False

    def particle_cover_look(self, seen):
        """
        Which plate of this look is to be turned to because something is in front of it. One that had its turn is no
        other one: it is looked for where it is after that, and while it is not in the picture any may be it.
        """
        gate, image = self._particle_gate, self.device.image
        self._particle_covered = None
        plates = {plate.icon: gate.species(image, plate) for plate in seen}
        covers, lost = [], False
        for place in self._particle_covers:
            here = [icon for icon in plates if place[0] is not None and max(
                abs(icon[0] - place[0]), abs(icon[1] - place[1])) <= UNSURE_PX]
            unread = [icon for icon in here if not plates[icon]]
            if unread or not here:
                covers.append(min(unread, key=lambda icon: math.dist(icon, place), default=place))
                lost |= not here
        self._particle_covers = tuple(covers)
        if (lost or self._particle_cover_turns >= COVER_TURNS or self.particle_time_over()
                or self.is_particle_elsewhere() or self._particle_clear and self._field_own):
            return
        hidden = [(abs(plate_turn(plate.icon[0], size, OPEN_X)), plate.icon, size) for plate in seen
                  if not plates[plate.icon] and plate.icon not in covers
                  and is_plate_covered(plate.icon, size := plate_scale(image, plate), image.shape)
                  # Before her and over the top of the picture: no turn helps, and it holds the fight back
                  and not is_plate_kept_up(plate.icon, size, OPEN_X)]
        if hidden:
            _, (x, y), size = min(hidden)
            self._particle_covered = x, y, size, sum(abs(other - x) <= CROWD_PX for other, _ in plates)

    def field_start(self, plates, locked):
        if self._particle_gate is not None and self._particle_covered is not None:
            self.particle_uncover()
            return False
        if self.is_particle_wait():
            return locked
        return super().field_start(plates, locked)

    def particle_uncover(self):
        """
        No look from here reads a plate that is behind a button, a portrait or the lines of a quest, or cut by the edge
        of the picture: the view is turned to it at once.
        """
        x, y, size, crowd = self._particle_covered
        self._particle_covered = None
        self._particle_cover_turns += 1
        # Not read and turned away from: it holds the fight back like any other, also where the camp's own ones stand
        self._field_kibo_at = now = time.time()
        known = [plate for plate in self._particle_unsure if plate.is_at((x, y))]
        for plate in known:
            plate.at = now
        if not known:
            self._particle_unsure += UnsurePlate(x, y, crowd, now, self.particle_shown_at(), size, high=y <= HIGH_PX),
        self.particle_let_go()
        degree = plate_turn(x, size, OPEN_X)
        logger.info(f'Camp: something is in front of the plate at {x}, {y}, size {size:.1f}, turn {degree:.0f} degrees')
        self.particle_turn_seen(degree)
        self._particle_covers += size and plate_after(x, y, size, degree) or (None, None),

    def particle_plate_gone(self, seen):
        """
        Hold the fight back for the plates of particle_new_look(), unless nothing special can be here

        Returns:
            tuple[UnsurePlate, ...]: Those that hold it back now
        """
        gone = self.particle_new_look(seen)
        if not gone or self._particle_clear:
            return ()
        logger.info(f'Camp: the plate at {gone[0].x}, {gone[0].y} is gone before it could show a word above it')
        self._field_kibo_at = now = time.time()
        for plate in gone:
            plate.at = now
        self._particle_unsure += gone
        return gone

    def particle_new_look(self, seen):
        """
        A plate near the top that was read once, a moment after it came, and is gone while she stands still: the word
        SPECIAL would have come later and above the picture. It counts as one that was not read. So does one that was
        not read where the camp stands: there it holds nothing back as long as it shows.

        Returns:
            tuple[UnsurePlate, ...]: Those that are gone
        """
        gate, image, now, shown = self._particle_gate, self.device.image, time.time(), self.particle_shown_at()
        gone = tuple(plate for plate in self._particle_new if not any(
            plate.is_at(other.icon) and plate.is_like(plate_scale(image, other)) for other in seen))
        self._particle_new = tuple(
            UnsurePlate(*plate.icon, sum(abs(other.icon[0] - plate.icon[0]) <= CROWD_PX for other in seen), now, shown,
                        plate_scale(image, plate), word=True, high=True)
            for plate in seen
            if plate.icon[1] <= HIGH_PX and not (gate.species(image, plate) and gate.is_proven(image, [plate]))
            and not any(other.is_at(plate.icon) and other.is_like(plate_scale(image, plate))
                        for other in self._particle_unsure))
        return gone

    def is_particle_read(self, plate, read, doubt, sizes):
        """
        Args:
            plate (UnsurePlate):
            read (list[tuple[int, int]]): Places of the plates of this look that surely name an ordinary kibo
            doubt (list[tuple[int, int]]): Those of the others
            sizes (dict): Size of the plate at each place, 0 or None if that is not known

        Returns:
            bool: If the looks up to this one tell that it was a plate of an ordinary kibo
        """
        here = [icon for icon in read if plate.is_at(icon) and plate.is_like(sizes[icon])]
        if not here or plate.crowd_of(doubt) or len(plate.crowd_of(read)) < plate.crowd:
            plate.reads = 0
            return False
        shown = self.particle_shown_at()
        plate.reads += 1
        if plate.reads == 1:
            plate.read_at = shown
        # It may walk a little
        plate.x, plate.y = min(here, key=lambda icon: abs(icon[0] - plate.x))
        return plate.reads >= UNSURE_LOOKS and shown - plate.read_at >= UNSURE_APART

    def is_particle_stay(self):
        """
        Returns:
            bool: If she looks again from here, for a plate that was not read. A walk or a turn loses its place
        """
        if all(plate.x is None for plate in self._particle_unsure):
            return False
        now = time.time()
        if not self._particle_stays:
            self._particle_stay_at = now
        if self._particle_stays >= UNSURE_STAYS and (
                now - self._particle_stay_at >= UNSURE_STAY_SECONDS or not self.is_particle_unsure_shown()):
            return False
        self._particle_stays += 1
        return True

    def is_particle_wait(self):
        """
        Returns:
            bool: If only the wait for a plate of before holds her back (KIBO_QUIET), with a kibo of the camp and every
                plate here surely read: she waits where she stands. A walk or a turn shows other plates, and one that is
                not read there begins the wait anew
        """
        gate, shown = self._particle_gate, self._particle_shown
        return (gate is not None and time.time() - self._field_kibo_at < KIBO_QUIET and not self.particle_time_over()
                and any(gate.is_own(self.device.image, plate) for plate in shown)
                and gate.is_proven(self.device.image, shown))

    def is_particle_unsure_shown(self):
        """
        Returns:
            bool: If one of the plates that were not read is on this look, and another look from here may read it
        """
        image = self.device.image
        return any(unsure.is_at(plate.icon) and not is_plate_covered(
            plate.icon, plate_scale(image, plate) or plate.scale, image.shape)
            for plate in self._particle_shown or () for unsure in self._particle_unsure)

    def particle_moved(self):
        """
        She turned or walked: where the plates that were not read are is not known any more
        """
        self._particle_stays = 0
        self._particle_lock_used = self._particle_lock_still = False
        self._particle_lock_before = None
        self._particle_covers = tuple((None, None) for _ in self._particle_covers)
        self.particle_tracks_lost()
        for plate in self._particle_unsure:
            plate.x, plate.y, plate.reads = None, None, 0

    def particle_target_look(self, seen, star):
        """
        What to turn and walk to: a kibo of a camp, else one that was not read, else what is locked on, if it is not
        below the ground she sees (STAR_LOW)
        """
        gate, image = self._particle_gate, self.device.image
        middle = SCREEN_CENTRE_X
        own = [plate for plate in seen if gate.is_own(image, plate)]
        plates = own or [plate for plate in seen if not gate.species(image, plate)]
        if plates:
            plate = min(plates, key=lambda p: abs(p.icon[0] - middle))
            self._particle_target = time.time(), plate.icon[0], plate_scale(image, plate) or plate.scale
            self._particle_target_star = star
        elif star is not None and not seen:
            if star[1] < STAR_LOW:
                self._particle_target, self._particle_target_star = (time.time(), star[0], 0.), star
            elif self._particle_target_star is None or math.dist(self._particle_target_star, star) > OWN_STAR_PX:
                # The lock-on turned the view: what was seen before is not in that direction any more
                self._particle_target = None

    def field_look_on(self):
        """
        Turn and walk to what was seen. The plate of a kibo far off, behind the buttons or at the edge is not read, and
        an attack does not reach it. With nothing seen the view is turned.
        """
        if self.particle_time_over():
            logger.info(f'Camp: {time.time() - self._particle_since:.0f} s without a fight')
            return False
        if self._particle_camps and self.is_particle_camp_fallen(self._particle_camps[0]):
            logger.info('Camp: its only kibo fell')
            return False
        self._particle_same = 0
        if self.is_particle_wait():
            self._field_stays = True
            return True
        if self._field_own:
            if not self.particle_face():
                logger.info('Its own kibo is next to her or locked on, attack on')
                self._field_stays = True
            return True
        if self.is_particle_kept():
            self.particle_walk_kept()
            self._field_stays = True
            return True
        self.particle_let_go()
        target, self._particle_target = self._particle_target, None
        if self.is_particle_elsewhere():
            # Nothing here is worth a walk, what she does not see yet may be
            target = None
        # A star without a plate has no size
        unseen = target is not None and not target[2]
        if target is not None and time.time() - target[0] <= SEEN_SECONDS \
                and not (unseen and self._particle_star_walks >= STAR_WALKS):
            self._particle_star_walks += unseen
            self.particle_go(*target[1:])
            if unseen:
                self._particle_step = time.time(), self._particle_looks
            return True
        if self._particle_turns >= TURNS_AROUND:
            return False
        logger.info('Camp: nothing seen here, turn')
        self._field_turned, self._particle_side = True, False
        if self.particle_turn(TURN_AROUND) is False and self._particle_turns_blind < TURNS_AROUND:
            # That side was not looked at
            self._particle_turns_blind += 1
        else:
            self._particle_turns += 1
        return True

    def particle_let_go(self):
        """
        The view stays on what is locked, and the next lock-on is to take what stands in front of her then
        """
        if lock_star(self.device.image) is not None or not self._field_gold and self.is_field_locked_on():
            self.field_tap(FIGHT_LOCKON)
            # Its star is gone on the next look, or that would take the lock for one of before
            for _ in self.loop(timeout=Timer(LET_GO_SECONDS)):
                pass

    def field_lock_face(self):
        """
        With a kibo of the camp in the picture, but aside, the lock-on took another one (12-24 08:46: a kibo
        without a plate, and she walked away from the camp after it)
        """
        gate = self._particle_gate
        if gate is None or not (gate.own or self._particle_aim) or self._particle_faces >= LOCK_FACES \
                or self._particle_lock_first:
            return False
        if not self.particle_face():
            return False
        self._particle_faces += 1
        return True

    def particle_face(self):
        """
        Returns:
            bool: If she turned to the kibo of the camp of this look, which stands aside with nothing locked on
        """
        target = self._particle_target
        if target is None or not target[2] or lock_star(self.device.image) is not None:
            return False
        _, x, size = target
        if abs(math.degrees(math.atan((x - SCREEN_CENTRE_X) / FOCAL_PX))) < FACE_DEGREES:
            return False
        self._particle_target = None
        self.particle_go(x, size)
        return True

    def particle_go(self, x, size, least=0.):
        """
        Args:
            x (int): Of the plate or the star on screen
            size (float): Of the plate, 0 for a star
            least (float): Seconds to walk at least, she looks where she walked

        Returns:
            float: Degrees the view was turned
        """
        degree = math.degrees(math.atan((x - SCREEN_CENTRE_X) / FOCAL_PX))
        seconds = max(walk_seconds(size), least)
        turn = plate_turn(x, size) if abs(degree) >= FACE_DEGREES else 0.
        logger.info(f'Camp: to the plate at {x}, {turn or degree:.0f} degrees, size {size:.1f}, {seconds}s')
        if turn:
            self.particle_turn_seen(turn)
            x, degree = SCREEN_CENTRE_X, 0.
        self.particle_walk_ahead(x, degree, seconds)
        return turn

    def particle_walk_ahead(self, x, degree, seconds):
        """
        Args:
            x (int | None): Of the plate she walks to, None if it is not in the picture
            degree (float): Off the middle of the picture
            seconds (float):
        """
        ahead = [(plate, plate.reads) for plate in self._particle_unsure
                 if None not in (plate.x, x) and abs(plate.x - x) <= 1]
        self.particle_walk(degree, seconds)
        if seconds:
            # Straight ahead of her all the way, the others go apart
            for plate, reads in ahead:
                plate.x, plate.y, plate.reads = int(x), None, reads

    def particle_turn_seen(self, degree):
        """
        A turn to a plate. Where one of known size is after it is known, the place of the others is lost. What fights
        without having shown its name is not attacked if that side was not in the picture before (_field_turned), until
        every plate there is read.
        """
        places = self.particle_places(degree)
        if self.particle_turn(degree) is not False:
            self.particle_places_set(places)
        if abs(degree) > SIDE_DEGREES and not self._field_turned:
            self._field_turned = self._particle_side = True

    def particle_walk(self, degree, seconds):
        if seconds:
            push = math.radians(degree)
            self.joystick_hold(dx=math.sin(push) * JOYSTICK_RADIUS, dy=-math.cos(push) * JOYSTICK_RADIUS,
                               duration=seconds)
            self.particle_moved()

    def particle_turn(self, degree):
        """
        Returns:
            bool: If the view is known to have turned
        """
        seen = self.joystick.camera_turn_rest(degree).seen
        self.particle_moved()
        # Where it points is read anew by the walk
        self.map_camera = None
        return seen

    def field_locked_look(self):
        gate = self._particle_gate
        if gate is not None:
            name, off = gate.nearest
            star = lock_star(self.device.image)
            camps = dict.fromkeys(f'{camp.id} {camp.cn}' for camp in self._particle_camps
                                  if gate.names.get(name) in camp.species)
            logger.attr('ParticleLock', f'{gate.label}, locked on: {star}, its plate or the nearest to the crosshair: '
                                        f'{name or "no plate"}, {off:.0f} px, surely of a camp here: {self._field_own}'
                                        f'{" (" + " / ".join(camps) + ")" if self._field_own and camps else ""}')
            if self._particle_locked is None:
                self._particle_locked = self.device.image.copy()

    def field_special_kibo(self):
        special = super().field_special_kibo()
        if special is not None and self._particle_gate is not None:
            raise ParticleSpecialStop(special)
        return special

    def particle_camp_fight(self, target, provoke):
        """
        field_fight() with the camp's plate gate and elements

        Returns:
            str: field_fight()'s result, 'special' when a special kibo came near, 'left' after a teleport away
        """
        self.combat_enemies = camp_elements(target_camp(target)) if target is not None else ()
        # An elite of its own name: its bar is read, one that says 异色 / 星彩 is left
        boss = {'boss': elite_boss(target), 'shiny_action': 'abort'} if target is not None and is_elite(target) else {}
        try:
            if provoke:
                self.particle_scan(target)
            with self.particle_gate(target):
                result = self.field_fight(provoke=provoke, **boss)
            if result == 'none' and self._field_elite_left:
                # Not empty, she went away from it
                result = 'left'
            if result == 'left':
                self.particle_go_away(target)
            return result
        except ParticleSpecialStop as e:
            logger.warning(f'A special kibo is near {e.args[0]}: the camp is left, nothing pressed')
            self.control_release()
            self.device.screenshot_interval_set()
            if e.args[0][0] == 'marker' and self.field_special_marker():
                logger.info('The special kibo is gone, the camp is fought at its next turn')
                return 'special'
            if e.args[0][0] == 'name' and self.particle_special_plate(*e.args[1:]):
                return 'special'
            self.field_kibo_away()
            return 'special'
        finally:
            self.combat_enemies = ()

    def particle_special_plate(self, named):
        """
        Hand a special kibo that its plate told to the catch, as its marker does (field_special_marker())

        Args:
            named (SpecialNamed):

        Returns:
            bool: If it is caught or gone
        """
        plane, place = self.minimap.plane, self.minimap.position
        named = self.field_special_sure(named)
        if named is None:
            # On the way she walks on, maybe to a camp close by: nothing is struck there for a while
            self._field_kibo_at = self._field_special_at = time.time()
            return False
        # A lock-on that is still on holds the view
        self.particle_let_go()
        end = self.special_plate_spot(named.name, named.bearing, word=named.word)
        logger.attr('ParticleSpecial', f'{named.name}, word read: {named.word}, {end}')
        if end == 'gone' and (named.word or is_shiny_name(named.name)):
            # It may still be there: nothing is struck here for a while, and it is not searched for again
            self.special_plate_gone(plane, place)
        return end != 'left'

    def particle_next_place(self, target):
        """
        Args:
            target (RouteTarget | None): The camp she leaves, None on the way: the one she walks to rests then too

        Returns:
            tuple[float, float] | None: World (x, z) the leg goes to next, None after its last camp
        """
        if target is None and self.particle_walking is not None:
            target = self.particle_walking.target
        targets = list(self.particle_leg_targets)
        after = targets[targets.index(target) + 1:] if target in targets else ()
        return next((other.position for other in after
                     if self.particle_record is None or self.particle_record.available(other)), None)

    def particle_go_away(self, target=None):
        """
        Away from an enemy that is not hit (field_fight() 'left')

        Args:
            target (RouteTarget | None): The camp she leaves

        Raises:
            ParticleFarmOver: If no teleport works, the next walk would meet it again
        """
        self.particle_capture('left')
        if not self.field_go_away(toward=self.particle_next_place(target), camp=target and target.position):
            raise ParticleFarmOver('no way out of a fight')

    def particle_team_ok(self):
        """
        Returns:
            bool: If the team can fight (as WorldFight.world_fight_team_ok, without the swap)

        Pages:
            in: page_main
        """
        self.device.screenshot()
        active = self.hp_ratio() if self.is_hp_bar() else None
        known = [hp for hp in [active] + self.team_side_hp() if hp is not None]
        if known and max(known) < FIELD_RETREAT_HP + 0.1:
            logger.warning('The whole team is low, no fight now')
            return False
        return True

    def route_walk(self, via, stop, threshold=None, height=None):
        self.particle_walking = stop
        try:
            return super().route_walk(via, stop, threshold=threshold, height=height)
        finally:
            self.particle_walking = None

    def handle_walk_combat(self):
        """
        A camp on the way attacked: fought; near the camp the route goes to, it is that camp
        """
        if self.field_must_leave():
            return super().handle_walk_combat()
        stop = self.particle_walking
        here = self.minimap.position
        near = (stop is not None and stop.target is not None and here is not None
                and math.dist(here, stop.target.position) <= CAMP_DOMAIN)
        result = self.particle_camp_fight(stop.target if near else None, provoke=False)
        here = self.minimap.position
        if result == 'win' and stop is not None and stop.target is not None and here is not None:
            if (math.dist(here, stop.target.position) <= CAMP_DOMAIN
                    and (not is_elite(stop.target) or self.field_boss_met(elite_boss(stop.target)))):
                self.particle_beaten_on_way = stop.target
        self._particle_left = result == 'left'
        return result in ('win', 'none', 'avoid', 'shiny', 'special')

    def handle_world_combat(self):
        result = self.field_fight()
        self._particle_left = result == 'left'
        if self._particle_left:
            self.particle_go_away()
        return result in ('win', 'none', 'avoid', 'shiny')

    def handle_world_stuck(self, stop):
        left, self._particle_left = self._particle_left, False
        # Not reached because she went away from a fight on the way: no failure of the camp, it rests SKIPPED_RETRY
        return SKIP if left else super().handle_world_stuck(stop)

    def particle_enough(self):
        """
        Returns:
            bool: If the expected amounts reach the targets
        """
        estimate = self.particle_gain.estimate(self.particle_amounts or {})
        return bool(estimate) and particles_reached(estimate, self.particle_caps or {}, self.particle_target,
                                                    self.particle_chosen)

    def particle_elite_look(self):
        """
        A fight hides the marker of a special kibo: look once more where an elite fell, before the route leads away,
        and react as the player set it (SpecialKibo).

        Returns:
            bool: If none is near, or it is caught or gone

        Pages:
            in: page_main, at the elite
            out: page_main
        """
        if self.special_after_fight() is None:
            return True
        self.control_release()
        if self.handle_special_marker():
            return True
        logger.warning('A special kibo stays near this elite, the route goes on without another fight here')
        return False

    def particle_neighbours(self, target):
        """
        A fight draws in the kibo of a camp next to it (12-23 20:49: 36 s at a camp 19 m from the one just won, nobody
        there). One look at the place of each from where she stands: with nothing there it rests until it respawns
        (NEIGHBOUR_SKIP), with a plate or an enemy, or if the look does not tell, the route goes there.

        Args:
            target (RouteTarget): The camp just won

        Pages:
            in: page_main
            out: page_main
        """
        for other in self.particle_leg_targets:
            if other.key == target.key or is_elite(other) or not other.reborn.startswith('6|') \
                    or not self.particle_record.available(other) \
                    or math.dist(other.position, target.position) > CAMP_DOMAIN:
                continue
            found = self.particle_neighbour_look(other)
            go = 'go' if found else 'skip' if NEIGHBOUR_SKIP else 'would skip'
            logger.attr('ParticleNeighbour', f'{target_camp(other).cn} at {other.position}: '
                                             f'{found or "nothing there"}, {go}')
            self.particle_looked = {**(self.particle_looked or {}), other.key: go}
            if not found and NEIGHBOUR_SKIP:
                now = time.time()
                self.particle_record.skipped(other, now=now, cooldown=respawn_time(other.reborn, now, other.kind) - now)

    def particle_place(self):
        """
        Returns:
            tuple[float, float]: Where she stands, read twice: right after a fight one reading may be metres off
                (12-23 20:48:59: 19.8 m and 14 m to the same camp in one second). None if it is not sure
        """
        timer = Timer(PLACE_SECONDS, count=3).start()
        last = None
        for _ in self.loop(skip_first=False):
            here = self.minimap.update(self.device.image).position
            now = self.particle_shown_at()
            if here is None:
                last = None
            elif last is None:
                last = now, here
            elif now - last[0] >= PLACE_APART:
                if math.dist(here, last[1]) <= PLACE_METRES:
                    return here
                last = now, here
            if timer.reached():
                return None

    def particle_height(self, here):
        """
        Returns:
            float | None: Her height: as the walk knows it. After a fight that took her away from there it is that
                of the ground, if the map has but one there
        """
        height = self.nav_height_here(here)
        if height is not None:
            return height
        walk = self.nav_walk()
        mesh = getattr(walk, 'mesh', None)
        if mesh is None:
            return None
        heights = [mesh.height(triangle, here) for triangle in mesh.candidates(here, radius=1.)]
        heights = [float(height) for height in heights if height is not None]
        return sum(heights) / len(heights) if heights and max(heights) - min(heights) <= CAMP_LEVEL / 2 else None

    def particle_neighbour_look(self, other):
        """
        Returns:
            str: What is seen there or why the look does not tell, '' if nothing is there
        """
        here = self.particle_place()
        if here is None:
            return 'her place is not known'
        height = self.particle_height(here)
        if height is None:
            return 'her height is not known'
        metres = math.dist(here, other.position)
        if not CAMP_AROUND <= metres <= CAMP_DOMAIN or abs(other.height - height) > CAMP_LEVEL:
            return f'not in sight, {metres:.0f} m, {other.height - height:+.0f} m up'
        bearing = math.degrees(math.atan2(other.position[0] - here[0], other.position[1] - here[1]))
        if not self.camera_set(bearing, threshold=8):
            return 'the view did not turn'
        turned = self.minimap.position
        if turned is None or math.dist(turned, here) > PLACE_METRES:
            return 'her place changed with the turn'
        timer = Timer(NEIGHBOUR_SECONDS, count=3).start()
        self._field_starting = True
        try:
            for _ in self.loop(skip_first=False):
                plates, bars = self.field_kibo_plates(), enemy_bars(self.device.image)
                if plates or bars:
                    return f'{len(plates)} plates, {len(bars)} enemies'
                if timer.reached():
                    return ''
        finally:
            self._field_starting = False

    def particle_stop(self, stop):
        """
        Route handler at a camp: provoke it and fight it out.

        Returns:
            str: DONE if cleared, SKIP if nobody is there (cleared lately, by someone else), FAILED otherwise

        Raises:
            ParticleFarmOver: When the team cannot go on

        Pages:
            in: page_main, at the camp
            out: page_main
        """
        target = stop.target
        camp = target_camp(target)
        logger.hr(f'Particle camp {camp.cn if camp else target.ref} at {stop}', level=2)
        if not self.particle_team_ok():
            raise ParticleFarmOver('team low')
        start = time.time()
        result = self.particle_camp_fight(target, provoke=True)
        logger.attr('ParticleVisit', f'{camp.cn if camp else target.ref}, {result}, {time.time() - start:.0f}s, '
                                     f'{self._particle_attacks} attacks to start it, {self._particle_turns} turns, '
                                     f'nothing special near: {self._particle_clear} '
                                     f'({len(self._special_looks)} from the mount), '
                                     f'{self._particle_carried} attacks by a plate read a look before, '
                                     f'{self._particle_cover_turns} turns to a plate behind something, '
                                     f'{self._particle_locks} lock-ons before every plate was read, '
                                     f'{self._particle_pauses} pauses in the fight, {self._particle_second} of them by '
                                     f'a second reading, {self._particle_passed} passed, '
                                     f'last looks {dict(self._particle_held or {})} in '
                                     f'{self._particle_held_seconds:.1f}s, looks {dict(self._particle_why or {})}')
        seconds = time.time() - start
        # Nothing is written while the team is low and enemies may still be near
        self.particle_sheet_keep(target, write=result != 'retreat')
        looked = (self.particle_looked or {}).pop(target.key, None)
        if looked:
            logger.attr('ParticleNeighbourCheck', f'the look said {looked}, the visit {result}, '
                                                  f'plates {dict(self._particle_seen or {})}')
        if result == 'special':
            self.particle_told(target, result, seconds)
            # Rests SKIPPED_RETRY: the special kibo may have moved on by then
            return SKIP
        if is_elite(target):
            result = self.field_boss_result(result, elite_boss(target))
        if result == 'none' and self.particle_beaten_on_way is target:
            logger.info('Nothing here, the fight on the way was the camp')
            result = 'win'
        self.particle_beaten_on_way = None
        fell = self._particle_fell if result in ('none', 'left') and not is_elite(target) else ()
        away = result == 'left'
        if fell and self.is_particle_camp_fallen(camp):
            logger.attr('ParticleCamp', f'{result}, its only kibo fell')
            result, fell = 'win', ()
        self.particle_told(target, result, seconds, fell=bool(fell))
        if fell:
            # Not the camp: the others of it may stand there, or it was one of the camp beside it
            self.particle_gain.add_kibo(fell[0])
            logger.attr('ParticleCamp', f'{result}, one fallen')
            self.particle_empty = ()
            return SKIP
        logger.attr('ParticleCamp', result)
        self.particle_empty = (*self.particle_empty, target) if result == 'none' else ()
        if result == 'none' and self.is_particle_elsewhere():
            self.particle_wrong_place(target)
        if result == 'left':
            # Not won and no failure of the camp: rests SKIPPED_RETRY
            return SKIP
        if result != 'win':
            # Evidence of camps found empty or fled from (live 12-15: 4 of 13 stops 'none')
            self.particle_capture(f'{target.plane}_{target.position[0]:.0f}_{target.position[1]:.0f}_{result}')
        if result == 'win':
            if camp is not None:
                self.particle_gain.add(camp)
            if is_elite(target):
                record = BossDailyRecord.for_config(self.config)
                boss = elite_boss(target)
                logger.attr('EliteToday', f'{boss.cn} {record.add(boss.id)}/{BOSS_DAILY_LIMIT}')
                record.save()
                self.particle_elite_look()
            logger.attr('ParticleFarmCleared', f'{self.particle_gain.cleared} and {self.particle_gain.kibo} single '
                                               f'kibo, about {self.particle_gain.total} particles')
            if camp is not None and not away:
                self.particle_neighbours(target)
            return DONE
        if result == 'retreat':
            self.particle_record.failed(target, reached=True)
            raise ParticleFarmOver('retreat')
        if result == 'none':
            # Respawning, or beaten by another task: rests SKIPPED_RETRY, no failure day
            return SKIP
        # 'avoid' / 'shiny': a kibo stayed next to it, 'timeout'
        return FAILED

    def particle_told(self, target, result, seconds, fell=False):
        """
        The line for the player on how a camp ended (story.camp_end)
        """
        camp = target_camp(target)
        end = camp_end(result, self._particle_why, attacks=self._particle_attacks, fell=fell,
                       elsewhere=self.is_particle_elsewhere(), own=bool(self._particle_own_read[1]))
        self.particle_ends = self.particle_ends or Counter()
        self.particle_ends[end] += 1
        logger.attr('ParticleCampEnd', camp_line(camp.cn if camp else target.ref, end, seconds))

    def particle_wrong_place(self, target):
        """
        The data has a camp here, the game has other kibo: not again in this run. After WRONG_PLACES of a group all its
        places rest
        """
        self.particle_wrong = self.particle_wrong or Counter()
        self.particle_wrong[target.kind, target.ref] += 1
        wrong = [target]
        if self.particle_wrong[target.kind, target.ref] >= WRONG_PLACES:
            wrong = [other for other in select_targets(target.plane, categories=(target.kind,))
                     if other.ref == target.ref]
        logger.attr('ParticleWrongPlace', f'camp {target.ref} {target_camp(target).cn} is not at {target.position}, '
                                          f'{len(wrong)} places of it rest')
        self.particle_resting = (*self.particle_resting, *wrong)
        self.particle_wrong_rest()

    def particle_wrong_rest(self):
        for target in self.particle_resting:
            self.particle_record.skipped(target, cooldown=WRONG_REST)

    def is_particle_leg_empty(self):
        """
        Returns:
            bool: If the last EMPTY_CAMPS camps gave no fight, here or on the legs before
        """
        return len(self.particle_empty) >= EMPTY_CAMPS

    def particle_elsewhere(self, legs):
        """
        After a leg that was left (is_particle_leg_empty)

        Args:
            legs (list[tuple[MapPlane, RouteLeg]]): Those that are left, the best first

        Returns:
            list[tuple[MapPlane, RouteLeg]]: Those near the camps without a fight, or with the same groups, last
        """
        empty, self.particle_empty = self.particle_empty, ()
        groups = {(target.kind, target.ref) for target in empty}

        def same(row):
            return any((target.kind, target.ref) in groups or target.plane == other.plane
                       and math.dist(target.position, other.position) <= EMPTY_METRES
                       for target in row[1].targets for other in empty)

        legs = sorted(legs, key=same)
        names = '、'.join(dict.fromkeys(target_camp(target).cn for target in empty))
        to = legs[0][1].teleport.cn if legs else '没有别的营地了 / no camp is left'
        logger.warning(f'连着 {len(empty)} 个营地没打起来（{names}），换个地方：{to} / '
                       f'{len(empty)} camps in a row without a fight, going elsewhere')
        return legs

    def particle_plan(self, plane):
        """
        Returns:
            RoutePlan | None: The camps of a plane worth farming, the best legs first
        """
        targets = self.particle_record.filter(
            particle_targets(plane.id, self.particle_weights, protected=self.particle_protected(plane.id)))
        teleports = self.world_teleports(plane)
        if not targets or not teleports:
            logger.info(f'{plane.cn}: no particle camp to farm')
            return None
        plan = plan_route(targets, teleports, plane=plane)
        sort_legs(plan, self.particle_weights)
        logger.info(f'{plane.cn}: {len(targets)} camps in {len(plan.legs)} legs')
        return plan

    def particle_elites(self):
        """
        Returns:
            list[WorldBoss]: Elites with kills left today, without those the kibo farm is set to catch
        """
        if not self.config.ParticleFarm.Elites:
            return []
        wanted = set()
        if self.config.cross_get('KiboCatch', 'Scheduler', 'Enable', default=False) \
                and self.config.cross_get('KiboCatch', 'KiboCatch', 'Mode', default='codex') == 'farm':
            wanted = {s.id for s in species_family(
                self.config.cross_get('KiboCatch', 'KiboCatch', 'FarmSpecies', default=0),
                include_family=self.config.cross_get('KiboCatch', 'KiboCatch', 'FarmFamily', default=True))}
        record = BossDailyRecord.for_config(self.config)
        return [e for e in elite_options() if e.pet not in wanted and record.remaining(e.id)]

    def particle_elite_legs(self, plane, elites):
        """
        Returns:
            list[RouteLeg]: One for every elite of a plane worth farming
        """
        targets = self.particle_record.filter(elite_targets(
            plane.id, elites, self.particle_weights, protected=self.particle_protected(plane.id)))
        teleports = self.world_teleports(plane)
        if not targets or not teleports:
            return []
        logger.info(f'{plane.cn}: elites {[elite_boss(t).cn for t in targets]}')
        return plan_route(targets, teleports, plane=plane, max_leg_stops=1).legs

    def particle_legs(self):
        """
        The legs of every map, by weighted particles per second across the maps (弗利斯城邦's camps of three gave ~9.7
        a minute against ~6.7 on 新芽山谷 in the plan of 12-15). Planned with the census as it is, each map's big map
        is looked at around the way of a leg before it (particle_sweep).

        Returns:
            list[tuple[MapPlane, RouteLeg]]:
        """
        legs = []
        elites = self.particle_elites()
        for plane_id in PARTICLE_PLANES:
            plane = MapPlane.find(plane_id)
            legs += [(plane, leg) for leg in self.particle_elite_legs(plane, elites)]
            plan = self.particle_plan(plane)
            if plan is not None:
                legs += [(plane, leg) for leg in plan.legs]
        legs.sort(key=lambda p: leg_value(p[1], self.particle_weights) / leg_seconds(p[1]), reverse=True)
        return legs

    def particle_sweep(self, deadline):
        """
        Farm the camps of every map until the deadline or the targets. The deadline starts with the first leg: the
        reading, the squad and the first look at the big map are no farming time (live 12-15: 13 min of them took a
        whole 10 min budget).

        Args:
            deadline (Timer): Not started yet

        Returns:
            str: Why it ended: 'time', 'enough', 'team', 'camps'

        Pages:
            in: Any
            out: page_main
        """
        misses, self.particle_empty = 0, ()
        legs = self.particle_legs()
        # id of a leg -> time.time() from when its elite stands again
        ready = {}
        try:
            while legs:
                # The best leg of now. Only elites that are not back yet: the one that is first, its teleport and walk
                # take part of the wait
                now = time.time()
                index = next((i for i, (_, leg) in enumerate(legs) if ready.get(id(leg), 0) <= now), None)
                if index is None:
                    index = min(range(len(legs)), key=lambda i: ready[id(legs[i][1])])
                    self.particle_wait(ready[id(legs[index][1])] - now, deadline)
                plane, leg = legs.pop(index)
                if turn_stopped(self.config) or deadline.started() and deadline.reached():
                    return 'time'
                if self.particle_enough():
                    return 'enough'
                # A special kibo may have come since the last look
                self.particle_scan_fresh(
                    plane, [leg.teleport.landing] + [stop.position for stop in leg.stops])
                if turn_stopped(self.config):
                    return 'time'
                protected = self.particle_protected(plane.id)
                if any(math.dist(t.position, p) <= PROTECTED_CAMP_M for t in leg.targets for p in protected):
                    logger.info(f'A special kibo near the leg of {leg.teleport.cn}, it is skipped')
                    continue
                if not deadline.started():
                    logger.info(f'Farming starts, {deadline.limit / 60:.0f} min')
                    deadline.start()
                self.particle_leg_targets, self.particle_looked = leg.targets, {}
                try:
                    # In the opening of the big map for its teleport: how often the elite can still be fought today
                    with self.boss_count_on_way(particle_leg_elites(leg),
                                                lambda: BossDailyRecord.for_config(self.config)):
                        run = self.route_run(RoutePlan(plane=plane.id, legs=[leg], unreachable=[]),
                                             self.particle_stop, record=self.particle_record, deadline=deadline,
                                             enough=lambda: self.is_particle_leg_empty() or self.particle_enough())
                except BossUsedUp:
                    continue
                finally:
                    if self.particle_resting:
                        # The route gave the place she stood at the short rest of an empty camp
                        self.particle_wrong_rest()
                        self.particle_record.save()
                        self.particle_resting = ()
                self.ui_goto_main()
                empty = self.is_particle_leg_empty()
                if run.done:
                    misses = 0
                    if self.particle_elite_left(leg):
                        ready[id(leg)] = time.time() + ELITE_RESPAWN
                        legs.insert(index, (plane, leg))
                elif run.failed or empty:
                    misses += 1
                if empty:
                    legs = self.particle_elsewhere(legs)
                if misses >= self.FAILURES_IN_ROW:
                    logger.warning('Too many legs without a camp cleared in a row')
                    return 'camps'
                if run.aborted == 'time' or run.aborted == 'enough' and not empty:
                    return run.aborted
        except ParticleFarmOver as e:
            logger.info(f'Particle farm over: {e}')
            return 'team'
        return 'camps'

    def particle_elite_left(self, leg):
        """
        After a kill. When our own count says it was the last one of the day, the game is asked.

        Returns:
            bool: If a leg goes to an elite that comes back today

        Pages:
            in: page_main
            out: page_main
        """
        record = BossDailyRecord.for_config(self.config)
        for elite in particle_leg_elites(leg):
            if record.remaining(elite.id):
                return True
            self.boss_count_forget(elite)
            if self.boss_left_today(elite, record):
                return True
        return False

    def particle_wait(self, seconds, deadline):
        """
        Stand until an elite is back, nothing else is left to do meanwhile

        Pages:
            in: page_main
            out: page_main
        """
        wait = Timer(seconds).start()
        logger.info(f'Only elites are left, the next one is back in {seconds:.0f} s')
        for _ in self.loop(timeout=seconds + 5):
            self.device.stuck_record_clear()
            if wait.reached() or turn_stopped(self.config) or deadline.started() and deadline.reached():
                break

    def particle_leave_combat(self):
        """
        Out of the fight before any menu: a retreat at low HP leaves the camp's kibo on the character, and 编队
        does not open in combat (live 12-15 21:46: MENU_GOTO_TEAM tapped until GameTooManyClickError).

        Returns:
            bool: If out of the fight
        """
        return self.field_leave_combat(seconds=LEAVE_SECONDS, clear_frames=CLEAR_FRAMES)

    def particle_squad(self, enable):
        """
        The strongest trio for the camps, and back afterwards (TeamSet.team_combat). Going back is never fatal:
        the squad to go back to stays in the team file, the next run (or any task's combat scope) restores it.
        """
        if not self.config.ParticleFarm.CombatSquad:
            return
        from tasks.tool.team import TeamSet, combat_pending
        if not enable and not combat_pending(self.config.config_name):
            return
        try:
            TeamSet(config=self.config, device=self.device).team_combat(enable)
        except GameTooManyClickError as e:
            if enable:
                raise
            logger.warning(f'The squad could not be switched back ({e}), the next run does it')
            self.device.click_record_clear()
            self.ui_goto_main()

    def particle_capture(self, name):
        """A screenshot for the owner and the next fix, log/particle/<time>_<name>.png, the UID masked"""
        image = self.device.image
        if image is None:
            return ''
        file = save_frame(image, 'particle', name)
        logger.info(f'Saved {file}')
        return file

    @alasio_task('ParticleFarm')
    def run(self):
        # The camps that drop particles are all of groupType 0. Under SpecialKibo.Unproven strict each one is fought
        # only after a mount scan next to it showed no special kibo (field_fight, special_clear_scan)
        self.particle_update()
        before = dict(self.particle_amounts or {})
        if before and particles_reached(before, self.particle_caps, self.particle_target, self.particle_chosen):
            logger.info(f'Nothing to farm because {self.particle_nothing(before)}')
            self.config.task_delay(server_update=True)
            return
        weights = {CURRENCY_PARTICLE[c]: round(w, 2) for c, w in self.particle_weights.items()}
        logger.attr('ParticleWeights', weights)

        self.particle_record = RouteRecord.for_config(self.config.config_name)
        self.particle_gain = ParticleGain()
        self.particle_ends = Counter()
        # Started by particle_sweep with the first leg
        deadline = TurnLimit(self.config, self.config.ParticleFarm.TimeLimit * 60)
        teleports = self.world_teleports_load()
        ended = 'time'
        if not turn_stopped(self.config):
            self.particle_squad(True)
            ended = self.particle_sweep(deadline)
        self.particle_record.save()
        self.world_teleports_save(teleports)
        logger.attr('ParticleFarmEnd', f'{ended}, {self.particle_gain.cleared} camps')
        line = run_line(self.particle_ends or {})
        if line:
            logger.attr('ParticleRun', line)
        gain = 0
        if self.particle_leave_combat():
            self.particle_squad(False)
            if self.particle_gain.cleared or not turn_stopped(self.config):
                # The reading takes a minute, nothing changed if a stop came before the first camp
                self.particle_update()
            if before and self.particle_amounts:
                gain = sum(max(self.particle_amounts.get(c, 0) - before.get(c, 0), 0) for c in CURRENCY_PARTICLE)
                logger.attr('ParticleGain', {CURRENCY_PARTICLE[c]: self.particle_amounts.get(c, 0) - before.get(c, 0)
                                             for c in CURRENCY_PARTICLE})
        else:
            # No menu opens in a fight: the squad goes back and the gain is read on the next run
            logger.warning('Still in a fight: the squad and the particles wait for the next run')
        self.particle_dashboard(gain=gain)
        if self.particle_gain.cleared:
            quests_call(self.config, ActivityQuest_7, ActivityQuest_11)
        if self.particle_amounts and particles_reached(self.particle_amounts, self.particle_caps,
                                                       self.particle_target, self.particle_chosen):
            self.config.task_delay(server_update=True)
        elif not before and not self.particle_amounts:
            # Nothing tells when it is enough (no 元素石炉 yet, an unreadable panel): one run a day, not one an hour
            logger.warning('The particles were not readable before and after the run, next run tomorrow')
            self.config.task_delay(server_update=True)
        elif ended == 'time':
            turn_delay(self.config, more=True)
        else:
            self.config.task_delay(minute=NEXT_RUN_MINUTES, server_update=True)
