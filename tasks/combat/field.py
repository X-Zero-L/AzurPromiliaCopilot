import math
import time
from dataclasses import dataclass, replace

from alasio.base.timer import Timer
from alasio.logger import logger

from assets.combat.state.asset import COMBAT_EXIT
from module.base.button import ClickButton
from module.base.frames import save_frame
from tasks.combat.boss_catch import (
    BOSS_HP_BAR,
    STAGE2_MARGIN,
    boss_bar,
    boss_bar_ends,
    boss_name_fits,
    boss_name_ocr,
    is_boss_weakened,
    mask_and_save_boss_screenshot,
)
from tasks.combat.boss_name import BossNames
from tasks.combat.controller import CombatController
from tasks.combat.elite_hold import OUT_SPARE, EliteHold, elite_field
from tasks.combat.enemy import enemy_bars
from tasks.combat.pauses import FightPauses
from tasks.combat.state import JOYSTICK_RADIUS, WALK_SPIRAL, CombatState
from tasks.combat.team import SIDE_PORTRAITS, CombatTeam
from tasks.kibo.plate import PLATE_READ_MOST, KiboPlate, guard_levels, guard_missed, guard_plates, plate_scale
from tasks.kibo.shiny import (
    PROOF_ORDINARY, WORD_SECONDS, enemy_proof, is_rare_name, is_shiny_name, plate_ordinary, plate_word, unproven_strict)
from tasks.map.control.lockon import FIGHT_LOCKON, is_lockon_active, lock_star
from tasks.map.resource.const import CAMERA_FOCAL
from tasks.map.resource.resource import bearing
from tasks.map.route.ground import floor_ahead
from tasks.map.route.navmesh import load_navmesh
from tasks.stroll.census import special_kibo_near
from tasks.world.keywords import WorldBoss

# The skill cluster, the same on the world HUD and the dungeon HUD
FIGHT_ATTACK = (1023, 530)
FIGHT_SKILL = ClickButton((885, 456, 909, 480), name='FIGHT_SKILL')
# The character's ultimate (星决技) is the round button left of the attack, the kibo's skill the one above the skill
# (CN and JP alike; a team in a stage without kibo, 训练 lessons, has no button up there). Read from the icons (the
# ultimate carries the character's own glyph, the kibo button the kibo's) and live 12-18: a tap at the lower one gave
# 源千代's 星决技 cut-in, taps at the upper one are the kibo casts the codex counts
FIGHT_ULTIMATE = ClickButton((890, 571, 914, 595), name='FIGHT_ULTIMATE')
FIGHT_KIBO = ClickButton((958, 389, 982, 413), name='FIGHT_KIBO')
# Evade / dash boot button directly below attack (center ~1026, 662; matches DASH_BUTTON in joystick.py)
FIGHT_EVADE = ClickButton((1010, 646, 1042, 678), name='FIGHT_EVADE')
# Counter / parry shield button directly right of attack (center ~1160, 526; 反制)
FIGHT_COUNTER = ClickButton((1144, 510, 1176, 542), name='FIGHT_COUNTER')
# The ring around the kibo skill fills up while it charges (hits charge it; full on entering a daily stage)
KIBO_RING_CENTER = (970, 401)
KIBO_RING_RADIUS = 36
# Seconds between two taps of the character skill and the ultimate, a tap on cooldown does nothing
SKILL_INTERVAL = 4
ULTIMATE_INTERVAL = 6
# Seconds a member fights before the next one comes in, members entering the field use their tag-in skill
SWITCH_INTERVAL = 25

# Nothing left on screen this long after fighting: the fight is over
FIELD_END = 5
# Seconds to wait at the start for something to fight before looking around
FIELD_ENGAGE = 8
# The same after field_look_on(): a look, lock-on, and the attacks of two looks
FIELD_ENGAGE_LOOK = 7
# The owner's rule for every fight in the open world: a 异色 / 星彩 / 闪光 kibo, a 珍迹 kibo, any kibo with a marker
# of its own (特殊奇波) is never attacked ("这种你绝对不能打他"). So nothing starts a fight here: attacks only answer
# enemies that fight (an HP bar, the COMBO counter, native auto battle), and a kibo name plate around the character
# during a fight (a creature that is not fighting: a wild kibo, a special one among them) is run away from before
# anything is pressed. Near a special kibo nothing is pressed at all, skills and ultimates reach it too.
# Plates are looked for around the character; the skill cluster and the side portraits carry round icons like theirs
KIBO_GUARD_AREA = (150, 60, 1100, 600)
KIBO_GUARD_HUD = (800, 290, 1280, 720)
KIBO_GUARD_MINIMAP = (0, 0, 245, 205)
KIBO_PLATE_PERSIST_PX = 160
# Before a fight is started (field_fight(provoke=True)) the 「Lv.」 of a plate is looked for all over the screen,
# between the buttons too: lock-on takes a kibo from there as well. Up to the very top: that is where a tall kibo right
# beside her has it (小黑小白, live 12-28 19:17, its icon at y 11). On 6500 pictures of the world of 12-25 to 12-28
# the rows above 20 bring 37 plates that were overlooked, and nothing that is none but the bar of a boss in its fight
KIBO_START_AREA = (0, 0, 1280, 680)
# A name that says 异色 or 星彩 is to be read again within so many seconds and two pictures at least, on a plate of
# about that size
NAME_AGAIN_SECONDS = 1.5
NAME_AGAIN_SIZE = 1.3
# x of the middle of the screen
SCREEN_MIDDLE = 640
# Seconds after a kibo plate was seen in which no fight is started, longer than field_fight() looks for one: a kibo that
# is out of the picture on one look is still there (live 12-23: 5 looks with 木兜兜, one without, 3 attack presses)
KIBO_QUIET = 20.
# Seconds from a lock-on until the view stands, as after a drag (camera_drag.TURN_SECONDS)
LOCK_SECONDS = 1.2
# The same in a fight that only the COMBO counter or native auto battle shows, no HP bar: nothing is pressed
KIBO_QUIET_FIGHT = 5.
# A run over open ground to where an enemy may be: metres a second, metres kept to the end of the floor (she runs on for
# a moment and her place is a metre off), the shortest one worth it, and seconds to find her place on the map before it
SEARCH_RUN = 6.
SEARCH_STOP = 1.5
SEARCH_SHORTEST = .5
SEARCH_FIX_SECONDS = 5.
# Out of the battle field of an elite: runs of so many seconds, how many, and the turns to the side, degrees, where the
# straight way has no floor
ELITE_OUT_RUN = 2.
ELITE_OUT_RUNS = 5
ELITE_OUT_TURNS = (0, 35, -35, 70, -70)
# Seconds between two searches for her place on the whole map in a fight
ELITE_SEARCH_SECONDS = 2.
# A run away from a kibo, seconds; after this many runs the fight is left to it ('avoid')
KIBO_AWAY_RUN = 2.5
# The same for star-link mode that does not open: out of the reach of what hits her, not out of sight of the kibo
SHUT_STEP_RUN = 0.8
# On the screen, 0 is ahead
SHUT_STEP_TURNS = (180, 135, 225, 90, 270)
KIBO_AWAY_TRIES = 3
# A special kibo the big-map scans saw (tasks/stroll/census.py) is near within this many metres, and still counts this
# long after it was last seen: 异色 sightings last a day (their letters go after 86400 s), a 珍迹 kibo stays until the
# Monday / Thursday refresh
SPECIAL_KIBO_METRES = 40.
SPECIAL_KIBO_AGE = 86400
SPECIAL_KIBO_REFRESH = 1.5
# Leave the fight below this HP of the member on the field, running back this many seconds: out of the
# battle field of a field elite (20 m, world_enemy_group battleRadius), which ends its fight
FIELD_RETREAT_HP = 0.2
FIELD_RETREAT_RUN = 5
# Leaving a fight before a menu: seconds without a sign of it that end it, seconds of fighting back first, and the
# headings of the runs (joystick dx, dy: +dy is back, away from what the camera looks at)
FIELD_LEAVE_CLEAR = 3
FIELD_LEAVE_FIGHT = 90
# A fight can go on with nothing of it on screen (12-24 12:59 and 18:25: 编队 and 家园 refused after a camp was won, the
# whole HUD as in peace). Turns that show the rest of the world after FIELD_END, degrees each, and seconds of looking
# after one
FIELD_LOOK_TURNS = 2
FIELD_LOOK_DEGREES = 120
FIELD_LOOK_SECONDS = 1
# Metres from here to the landing of the teleport that ends such a fight, and teleports to try. Enemies turn back 20 m
# from their group
FIELD_AWAY_METRES = 50
# The same from her and from the camp she leaves, where that is known. Its kibo notice her from 10 m and walk within 6 m
# of their places, and they lost her before a teleport is over (docs/DATA.md)
FIELD_AWAY_CAMP = 30
FIELD_AWAY_TRIES = 2
FIELD_LEAVE_HEADINGS = ((0, 1), (0, 1), (0.7, 0.7), (0.7, 0.7), (-0.7, 0.7), (-0.7, 0.7))
# Switch to another member below this HP
FIELD_SWITCH_HP = 0.45
# Bars of elites and bosses sit at the top of the screen (y 47), the floating bars of mobs below it; a floating bar
# this thin belongs to an enemy far away (2-3 px far, 6 and more close by)
ENEMY_TOP_BAR_Y = 80
FAR_BAR_HEIGHT = 3
# Weakening a boss to catch it: a reading may be this much above the lowest one before (hit flash, the tick of the
# catch threshold), more is a misread
BOSS_HP_NOISE = 0.05
# Seconds a boss to catch is left alone while its HP is not readable, then the fight is given up. An effect over the bar
# is gone after one or two looks
BOSS_UNREAD_SECONDS = 10
# Seconds the name of a boss has for its two readings before low HP of the member on the field end the fight. With a
# name a healthy member is changed in
FIELD_NAME_HURT = 2
# What a second look confirms (a bar, the name of a boss, its HP to catch) is at least this many seconds old: an effect
# lasts longer than a quick look
FIELD_CONFIRM = 0.6


def ring_fill(image, center, radius, threshold=190):
    """
    Returns:
        float: Part of the ring that is lit, 0 to 1
    """
    cx, cy = center
    hits = 0
    for k in range(48):
        theta = 2 * math.pi * k / 48
        lit = False
        for r in (radius - 1, radius, radius + 1):
            x = int(round(cx + r * math.cos(theta)))
            y = int(round(cy + r * math.sin(theta)))
            if image[y, x].min() > threshold:
                lit = True
                break
        hits += lit
    return hits / 48


# Results of field_fight() after which nothing may be cast here either: a kibo that must not be hit is still near
FIELD_REFUSED = frozenset({'unproven', 'avoid', 'shiny', 'shiny_starlink'})


class FieldCombat(CombatState, CombatTeam, CombatController):
    """
    Fights in the open world.

    Native auto battle stays on in the field: the world HUD shows 待机中 while nothing is in its reach
    and 自动战斗中 while it fights. It does not start a fight with a creature that does not attack,
    and any input (joystick, a tap on the cluster) hands the control to the player for a while
    (the banner is gone ~30 s). So the fight is mixed: native auto battle fights when it does,
    otherwise the enemies on screen are fought by hand by the controller of the commissions
    (tasks/combat/controller.py: a look every ~0.25 s, the kits of the team, the team kept from one fight of a
    task to the next), a walk toward a far enemy in between.

    Kibo guard (the owner's rule, KIBO_GUARD_AREA): nothing is attacked that does not fight, a kibo name plate
    next to a fight is run away from before any input, nothing at all is pressed near a special kibo.

    Tasks bring the character next to the enemies (World.world_goto, a route) and call field_fight().
    """
    _field_switch = None
    _field_skill = None
    _field_ultimate = None
    # Which side portrait the next turn of the rotation takes
    _field_rotation = 0
    # field_kibo_plates() looks in KIBO_START_AREA too
    _field_starting = False
    # If a plate on the last look is surely that of an enemy of the task (PlateGate.own)
    _field_own = False
    # When a kibo was last seen by field_fight()
    _field_kibo_at = 0.
    # The same for a special kibo alone
    _field_special_at = 0.
    # The same for a plate that the looks overlooked, field_missed_look(): that others are read does not end its time
    _field_missed_at = 0.
    # (plate, text) of one of those that names a special kibo, None without one on the last look
    _field_missed_special = None
    # If the first look after a lock-on is still to come
    _field_lock_new = False
    # If the lock-on button looked active before field_start() tapped it: sandy ground does too
    _field_gold = False
    # If the lock is one of before field_start(): the view did not turn to what is locked
    _field_lock_kept = False
    # If nothing comes of waiting any longer in this place: nothing is locked on, or a kibo that was not read is near
    _field_idle = False
    # If field_look_on() left her where she was with the lock-on on an enemy of the task: it needs no new one
    _field_stays = False
    # Turns and walks to what was seen, by field_look_on(), before a fight that is to be started is given up. 0: the
    # walk around of WALK_SPIRAL
    FIELD_LOOKS = 0
    # If the task can turn the view and teleport (FieldWorldGuard), and if it looks around before a fight counts as won
    FIELD_CAN_LEAVE = False
    FIELD_LOOK_ROUND = False
    # The view was turned with nothing in sight. An enemy that shows up then has no more than its HP bar, it may be a
    # special kibo: it is not hit, whatever SpecialKibo.Unproven says (the owner's rule, 12-24). Until the plate of an
    # enemy of this task was read and attacked
    _field_turned = False
    # When the last picture without any sign of a fight was taken
    _field_calm_at = 0.
    # The HP bar of a boss in the last field_fight(): if it was shown, and the names read off it
    _field_boss_shown = False
    _field_boss_names = ()
    # If the last field_fight() went away from an elite without a name, and nothing was hit since
    _field_elite_left = False
    # If this is the battle field of an elite she did not come for: nothing starts a fight there but lock-on
    _field_elite_place = False

    def field_timers_reset(self):
        """
        Timers of a fight by hand: the next member, the skill, the ultimate
        """
        self._field_switch = Timer(SWITCH_INTERVAL).start()
        self._field_skill = Timer(SKILL_INTERVAL)
        self._field_ultimate = Timer(ULTIMATE_INTERVAL)

    def field_attack(self, taps=3):
        """
        A burst of normal attacks, one touch per tap
        """
        x, y = FIGHT_ATTACK
        builder = self.device.touch
        for _ in range(taps):
            builder.down(x, y).commit().wait(40)
            builder.up().commit().wait(180)
        builder.send()
        self.device.stuck_record_clear()

    def field_tap(self, button):
        """
        A tap that may repeat for a whole fight, out of the record of repeated clicks
        """
        self.device.click(button)
        self.device.click_record_remove(button)

    def is_field_locked_on(self, image=None):
        """
        Returns:
            bool: If lock-on is on
        """
        return is_lockon_active(getattr(self.device, 'image', None) if image is None else image)

    """
    Kibo guard
    """

    def _notify_shiny_boss(self, boss_name, shot='', shiny_action='abort', doubt=False):
        """Send a deduplicated OnePush alert when a 异色/特殊 boss or elite is detected, or may be one (`doubt`)."""
        from module.notify import notify_shiny
        from tasks.map.keywords import MapPlane
        mm = getattr(self, 'minimap', None)
        plane_id = getattr(mm, 'plane', 0) if mm is not None else 0
        plane_obj = MapPlane.find(plane_id) if plane_id else None
        if doubt:
            action = ('名字看不清，没有攻击，已经离开', 'its name was not clear, not attacked, left alone',
                      '名前を読み取れないため、攻撃せずに離れました')
        elif shiny_action == 'starlink_only':
            action = ('已零攻击切入星结模式', 'star-link mode without an attack', '攻撃せずにスターリンクを始めました')
        elif shiny_action == 'catch':
            action = ('已确认异色/特殊头目，开始打残并用星结卡收服', 'weakening it to catch with star-link cards',
                      '特殊なボスを確認しました。HP を削ってステラカードで捕まえます')
        else:
            action = ('已零攻击立刻撤退保护，等待你上线收服', 'left at once without an attack, it waits for you',
                      '攻撃せずにすぐ離れました。ご自身で捕まえてください')
        return notify_shiny(
            getattr(self, 'config', None),
            label=f'{"可能是" if doubt else ""}异色/特殊头目 {boss_name}',
            plane=plane_obj.cn if plane_obj is not None else '',
            position=getattr(mm, 'position', None) if mm is not None else None,
            action=action,
            screenshot=shot,
        )

    def field_kibo_plates(self):
        """
        Returns:
            list[KiboPlate]: Kibo name plates around the character on this screenshot (tasks/kibo/plate.py), with or
                without the icon a species gets with its first catch. A creature that is not fighting: the plate of a
                kibo enemy gives way to its HP bar once it fights
        """
        self._field_own = False
        return self.field_plates_shown(starting=self._field_starting)

    def field_plates_shown(self, starting=True):
        """
        Args:
            starting (bool): If a fight may be started: all over the screen, those without an icon too

        Returns:
            list[KiboPlate]: As field_kibo_plates(), whatever they are to the task
        """
        x1, y1, x2, y2 = KIBO_GUARD_HUD
        mx1, my1, mx2, my2 = KIBO_GUARD_MINIMAP
        plates = [
            plate
            for plate in guard_plates(self.device.image, area=KIBO_GUARD_AREA)
            if not (x1 <= plate.icon[0] <= x2 and y1 <= plate.icon[1] <= y2)
            and not (mx1 <= plate.icon[0] <= mx2 and my1 <= plate.icon[1] <= my2)
        ]
        if starting:
            plates += guard_levels(self.device.image, area=KIBO_START_AREA, known=plates)
        return plates

    def field_start(self, plates, locked):
        """
        One look of starting a fight with enemies that stand still, the one place where something is attacked that does
        not fight yet. Lock-on comes first and is no attack. The attacks follow on a later look, only at what its plate
        says is an enemy of this task (PlateGate): an enemy with an HP bar is fought by field_fight() itself, and
        whatever has neither may be a kibo.

        Args:
            plates (list[KiboPlate]): field_kibo_plates()
            locked (bool): If lock-on was tapped

        Returns:
            bool: If lock-on is tapped now
        """
        if locked and self._field_lock_new:
            self._field_lock_new = False
            self.field_locked_look()
        blocked = plates or time.time() - self._field_kibo_at < KIBO_QUIET
        early = blocked and not locked and self.is_field_lock_early()
        if blocked and not early:
            if self.field_start_stay():
                return locked
            self._field_idle = True
            if locked:
                logger.info(f'A kibo is near {plates}, no fight is started')
                if not self._field_gold and self.is_field_locked_on():
                    self.field_tap(FIGHT_LOCKON)
            return False
        if not locked and self.field_special_now():
            self._field_kibo_at = self._field_special_at = time.time()
            return False
        if not locked and (not self.is_field_lock_clear() if early else self.field_lock_face()):
            return False
        if not locked:
            self.field_lock_on()
            return True
        if self._field_own and not self._field_elite_place and not self.field_start_held():
            self._field_turned = False
            self.field_attack()
        return True

    def field_lock_on(self):
        """
        Lock on to what stands in front of her
        """
        self._field_lock_new = True
        self._field_gold = False
        self._field_lock_kept = lock_star(self.device.image) is not None
        if self._field_lock_kept:
            # Still on from before: a tap would let go (12-24 00:32: on, off and on again in one visit)
            return
        for _ in range(2):
            gold = self.is_field_locked_on()
            self.field_tap(FIGHT_LOCKON)
            # The view turns to what was locked: the plate next to the crosshair is not its own yet, and one may
            # come into the picture. The next picture is from after that, however long reading it takes
            for _ in self.loop(timeout=Timer(LOCK_SECONDS)):
                if self.is_field_lock_seen():
                    break
            on = self.is_field_locked_on()
            if on or not gold:
                break
            # It was on, with its star out of the picture: that tap let go
        self._field_gold = gold and on
        self._field_idle = not on

    def is_field_lock_seen(self):
        """
        Returns:
            bool: If what was locked on is seen, and the view stands (instead of LOCK_SECONDS)
        """
        return False

    def is_field_lock_early(self):
        """
        Returns:
            bool: If lock-on may come while a plate is not read yet. It starts no fight, and nothing is hit before
                every plate is read
        """
        return False

    def is_field_lock_clear(self):
        """
        The last look before such a lock-on, on the screenshot of field_special_now().

        Returns:
            bool: If this screenshot surely shows nothing special
        """
        return False

    def is_field_lock_fight(self):
        """
        On the first look that shows a fight.

        Returns:
            bool: If it began right after a lock-on, with nothing hit and not everything known that stood here: she
                leaves without a hit
        """
        return False

    def field_start_stay(self):
        """
        A plate is not read, no fight is started on this look.

        Returns:
            bool: If the next look is from here too, with the lock-on as it is
        """
        return False

    def field_locked_look(self):
        """
        The first look after a lock-on. Tasks that attack what stands still keep a record of what it turned to.
        """

    def field_lock_face(self):
        """
        Before a lock-on, which takes what stands in front of her, whatever that is.

        Returns:
            bool: If she turned or walked to an enemy she saw, for another look first
        """
        return False

    def field_search_walk(self, dx, dy, duration):
        """
        Nothing fights on screen: a short run to where an enemy may be

        Args:
            dx (int): -1 to 1, right on the screen
            dy (int): -1 to 1, down on the screen, negative is forward
            duration (float): Seconds
        """
        self.joystick_hold(dx=dx * JOYSTICK_RADIUS, dy=dy * JOYSTICK_RADIUS, duration=duration)

    def field_look_on(self):
        """
        What stands still was not attacked from here. Tasks with FIELD_LOOKS turn or walk to what they saw, or set
        _field_stays if the lock-on still counts.

        Returns:
            bool: False if there is nothing more to look for

        Pages:
            in: page_main
            out: page_main
        """
        return False

    def field_special_now(self):
        """
        The last look before something that does not fight yet is pressed: reading the names took up to seconds, a
        special kibo may have come since. Tasks of the open world look (FieldWorldGuard).

        Returns:
            bool: If a special kibo shows on a new screenshot
        """
        return False

    def field_start_held(self):
        """
        The last looks before a hit on something that does not fight yet. The word SPECIAL comes a moment after its
        plate, and the name of a 闪光 kibo is the plain one: every plate on screen has to be there for WORD_SECONDS and
        have nothing written above it. field_special_now() comes last, right before the hit.

        Returns:
            str: What holds the hit back, '' if nothing does
        """
        before = self.field_plates_shown()
        rest = 0. if self.is_field_start_seen(before) else \
            WORD_SECONDS - time.time() + (getattr(self.device, 'frame_time', None) or time.time())
        if rest > 0:
            for _ in self.loop(timeout=Timer(rest)):
                pass
        self.device.screenshot()
        for plate in self.field_plates_shown():
            if all(math.dist(plate.icon, other.icon) > KIBO_PLATE_PERSIST_PX for other in before):
                logger.info(f'{plate} was not there a moment ago, another look before the first hit')
                return 'new plate'
            if self.field_word(plate):
                logger.info(f'Something is written above {plate}, another look before the first hit')
                return 'word'
        if self.field_special_now():
            self._field_kibo_at = self._field_special_at = time.time()
            return 'special'
        return ''

    def field_missed_look(self, known, reads=None):
        """
        Before a hit on an ordinary kibo: if the screenshot has a plate that every look overlooked by its size
        (guard_missed()). It only holds the hit back, for KIBO_QUIET like any plate that is not read. Nobody turns to it
        or walks there, so a task whose time is over by then leaves without a hit. One that surely names an ordinary
        kibo changes nothing. For kibo: the enemies of a challenge that stand still have a plate without a name.

        Args:
            known (list[KiboPlate]): What is known of this screenshot
            reads (callable): (image, plate) to (text, why it is not surely an ordinary one, '' if it is), None for
                plate_ordinary()

        Returns:
            str: What holds the hit back, 'special' or 'overlooked', '' if nothing does
        """
        image, held, self._field_missed_special = self.device.image, '', None
        for plate in guard_missed(image, area=KIBO_START_AREA, known=known):
            text, why = (reads or plate_ordinary)(image, plate)
            # No picture tells how a special one of that size reads
            why = why or ('size' if plate.scale > PLATE_READ_MOST else '')
            logger.info(f'{plate} of size {plate.scale} was overlooked: {text!r}, {why or "ordinary"}')
            if why == 'special' and held != 'special':
                held, self._field_missed_special = 'special', (plate, text)
            elif why and not held:
                held = 'overlooked'
        if held:
            self._field_kibo_at = self._field_missed_at = time.time()
            save_frame(image, 'overlooked', held, quick=True)
        if held == 'special':
            self._field_special_at = self._field_kibo_at
        return held

    def field_word(self, plate):
        """
        Args:
            plate (KiboPlate): On the picture right before a hit

        Returns:
            str: plate_word(), '' if surely nothing is written above it
        """
        return plate_word(self.device.image, plate)

    def is_field_start_seen(self, plates):
        """
        Args:
            plates (list[KiboPlate]): field_plates_shown() on this screenshot

        Returns:
            bool: If the looks before tell that every one of them is there for WORD_SECONDS already, with nothing
                written above it
        """
        return False

    def field_special_kibo(self):
        """
        A special kibo (异色 / 星彩 / 闪光, 珍迹, 特殊奇波) known near the character. Tasks that know where the
        character is give it.

        Returns:
            tuple | None: Where it is, None if none is known near
        """
        return None

    def field_special_marker(self):
        """
        React to a special kibo whose marker field_special_kibo() saw, ('marker', ...)

        Returns:
            bool: If it is gone, the fight may go on
        """
        return False

    def field_boss_named(self):
        """
        The boss on screen has its ordinary name, in a quest also none that could be read in BOSS_NAME_SECONDS: from
        here on it is fought. Called on every look of that fight, but not of one that weakens a boss for star-link.
        """

    def field_name_needed(self):
        """
        Returns:
            bool: If an elite or a boss is left alone when its name cannot be read, and nothing is pressed before it was
                read twice: it may be a special one
        """
        return True

    def field_here(self):
        """
        Returns:
            tuple[float, float] | None: World (x, z) where she stands, None if the task does not know
        """
        return None

    def field_elite_near(self, boss=None):
        """
        Args:
            boss (WorldBoss | None): The one she came for

        Returns:
            WorldBoss | None: The elite or boss in whose battle field she may be, by its own place
        """
        return boss if isinstance(boss, WorldBoss) else None

    def field_elite_out(self, boss):
        """
        Out of the battle field of an elite whose name is not known.

        Args:
            boss (WorldBoss | None): Of field_elite_near(), None for one that only its plate told of

        Returns:
            bool: If she is out of it
        """
        self.field_retreat()
        return True

    def field_clear(self):
        """
        Returns:
            bool: If it is proven that no special kibo stands here (FieldWorldGuard)
        """
        return False

    def field_marker_clear(self):
        """
        Asked when a fight begins, which hides the marker.

        Returns:
            bool: If a complete look for a special kibo close by, shortly before, showed none (FieldWorldGuard)
        """
        return False

    def field_marker_sign(self, since):
        """
        Args:
            since (float): time.time()

        Returns:
            bool: If there was any sign of a special kibo since then, on one look only too
        """
        return False

    def field_strict(self, boss=None):
        """
        Args:
            boss (WorldBoss | None): The boss or elite to fight

        Returns:
            bool: If enemies that are not proven ordinary are left alone: the player's setting (SpecialKibo.Unproven),
                or a task that never attacks them (the kibo farm, except the boss of its route)
        """
        return unproven_strict(getattr(self, 'config', None))

    def field_unproven_log(self, zh, en):
        """
        The line for the player when something is not fought: what, and the setting that decided it.

        Args:
            zh (str): What is not fought, in Chinese
            en (str): The same in English
        """
        if unproven_strict(getattr(self, 'config', None)):
            logger.warning(f'{zh}：认不准是不是特殊奇波，不打（设置「奇波系统 → 特殊奇波」为严格保护） / '
                           f'{en}: may be a special kibo, not fought (Kibo > Special Kibo is Strict)')
        else:
            logger.warning(f'{zh}：认不准是不是特殊奇波，不打（定点刷种只用星结卡） / '
                           f'{en}: may be a special kibo, not fought (the farm uses star-link cards only)')

    def field_must_leave(self, groups=(), boss=None):
        """
        Asked before the first hit, also by the fights that do not go through field_fight(): if enemies that are not
        proven ordinary are left alone (field_strict) and these are not proven.

        Args:
            groups (tuple[int, ...]): world_enemy_group ids of the enemies, () if the caller does not know them
            boss (WorldBoss | None): The boss or elite to fight

        Returns:
            bool: True to press nothing and leave
        """
        if not self.field_strict(boss):
            return False
        if not groups and boss is not None:
            groups = (boss.enemy_group,)
        if enemy_proof(groups=groups) == PROOF_ORDINARY:
            return False
        # A boss is not covered by the scan
        return boss is not None or not self.field_clear()

    def starlink_shut_step(self, sure=False):
        """
        Back from what is in front of her. The first tap right after a run opened star-link mode in 102 of 111 cases of
        December, one more tap where the last went unheard in 24 of 77.
        Straight back, else the way next to it that has no water, cliff or rock.

        Args:
            sure (bool): Only where the place, the view and the ground are read. False to step back anyway

        Returns:
            bool: If she moved, False if there is no such way
        """
        from tasks.kibo.stand import is_step_free
        minimap = getattr(self, 'minimap', None)
        here = minimap.position if minimap is not None else None
        if sure and here is not None:
            # The lock-on turned the view since the walk there, and back is back from the view
            fix = minimap.update(self.device.image, rotation=False)
            here = fix.position if fix.camera is not None else None
            if here is not None:
                self.joystick.camera = fix.camera
        if sure and here is None:
            logger.info('No step back, the place or the view is not read')
            return False
        walk = self.nav_walk() if here is not None and hasattr(self, 'nav_walk') else None
        for turn in SHUT_STEP_TURNS if walk is not None or not sure else ():
            if walk is None or is_step_free(walk, here, (self.joystick.camera + turn) % 360):
                angle = math.radians(turn)
                self.joystick_hold(dx=JOYSTICK_RADIUS * math.sin(angle), dy=-JOYSTICK_RADIUS * math.cos(angle),
                                   duration=SHUT_STEP_RUN)
                return True
        logger.info('No free ground for a step back')
        return False

    def field_kibo_away(self, plates=()):
        """
        Run away from a kibo: from plates on screen towards the other side and back, otherwise straight back.
        Any input also takes the control from native auto battle for a while, it does not swing at it either.

        Args:
            plates (list[KiboPlate]):
        """
        dx = 0.
        if plates:
            x = sum(plate.body[0] for plate in plates) / len(plates)
            dx = -0.7 if x > 640 else 0.7
        self.joystick_hold(dx=dx * JOYSTICK_RADIUS, dy=JOYSTICK_RADIUS, duration=KIBO_AWAY_RUN)

    def field_far_walk(self, bars):
        """
        Step toward a far enemy: its floating bar is thin and high on the screen. The width of the red fill is its HP,
        not the distance, and the bar of an elite or a boss sits at the top whatever the distance. Only walks when no
        close enemy or elite bar is on screen.

        Args:
            bars (list[EnemyBar]): Enemies on screen

        Returns:
            bool: If walked
        """
        if not bars or any(bar.y <= ENEMY_TOP_BAR_Y or bar.h > FAR_BAR_HEIGHT or bar.y >= 300 for bar in bars):
            return False
        dx = max(min((bars[0].center[0] - 640) / 320, 1.), -1.)
        self.control_release()
        self.joystick_hold(dx=dx * JOYSTICK_RADIUS, dy=-JOYSTICK_RADIUS, duration=0.6)
        return True

    def field_switch(self, hp, urgent=False):
        """
        The next member comes in now and then, at once when the one on the field is low

        Args:
            hp (float | None): hp_ratio(), None if the bar is not on screen
            urgent (bool): Emergency low-HP swap (`hp < FIELD_RETREAT_HP`) when a healthy teammate is available

        Returns:
            bool: If a switch was requested
        """
        if urgent and 'switch' in (self._control_pending or {}):
            return False
        since = self._field_switch.current_time()
        if since < (1.4 if urgent else 3):
            return False
        low = hp is not None and hp < FIELD_SWITCH_HP
        if not low and since < SWITCH_INTERVAL:
            return False
        # The side portraits are the other two in team order: taking the top one every time swaps two members
        # and never brings the third in. The healthiest one when low, otherwise top and bottom by turns
        side_hp = self.team_side_hp()
        now_sw = time.time()
        ctrl_sides = list(getattr(self, '_control_sides', ()) or ())
        ctrl_refused = getattr(self, '_control_refused', None) or {}
        urgent_tries = getattr(self, '_urgent_side_tries', None) or {}

        def _side_blocked(idx: int) -> bool:
            if urgent and urgent_tries.get(idx, 0) >= 2:
                return True
            if idx < len(ctrl_sides) and ctrl_sides[idx] is not None:
                return now_sw < ctrl_refused.get(ctrl_sides[idx], -1e18)
            return False

        if urgent:
            healthy_known = [
                i
                for i, h in enumerate(side_hp)
                if not _side_blocked(i) and h is not None and h >= FIELD_RETREAT_HP + 0.08
            ]
            safer_known = [
                i
                for i, h in enumerate(side_hp)
                if not _side_blocked(i) and h is not None and h >= max(0.08, (hp or 0.) + 0.04)
            ]
            any_visible_hp = any(h is not None for h in side_hp)
            unknown_slots = (
                []
                if any_visible_hp
                else [i for i, h in enumerate(side_hp) if not _side_blocked(i) and h is None]
            )
            if healthy_known:
                index = max(healthy_known, key=lambda i: side_hp[i])
            elif safer_known:
                index = max(safer_known, key=lambda i: side_hp[i])
            elif unknown_slots and getattr(self, '_urgent_null_tries', 0) < len(SIDE_PORTRAITS):
                # Glowing gold Ultimate-Ready border can occlude a healthy teammate's side HP bar (`None`);
                # try each non-refused `None` side slot once before declaring the whole team low.
                tries = getattr(self, '_urgent_null_tries', 0)
                self._urgent_null_tries = tries + 1
                index = unknown_slots[tries % len(unknown_slots)]
            else:
                return False
        elif low:
            # Never swap out a <45% HP dealer into `[None, None]` (KO'd), refused, or a lower-HP teammate
            better = [
                i
                for i, h in enumerate(side_hp)
                if not _side_blocked(i) and h is not None and h >= max(FIELD_SWITCH_HP, (hp or 0.) + 0.08)
            ]
            if not better:
                return False
            index = max(better, key=lambda i: side_hp[i])
        else:
            index = self._field_rotation % len(SIDE_PORTRAITS)
            self._field_rotation += 1
        if urgent:
            # The controller confirms a change of slot and retries a dropped tap itself.
            if self._control_pending is not None and index < len(ctrl_sides) and ctrl_sides[index] is not None:
                return self.control_switch_to(ctrl_sides[index], now_sw)
            new_tries = dict(urgent_tries)
            new_tries[index] = new_tries.get(index, 0) + 1
            self._urgent_side_tries = new_tries
        text = 'unknown' if hp is None else f'{hp:.0%}'
        logger.info(f'Switch the member on the field, HP {text}, side {index} of {side_hp}')
        if hasattr(self, 'control_release'):
            self.control_release()
        self.field_tap(SIDE_PORTRAITS[index])
        self._field_switch.reset()
        return True

    def field_leave_combat(self, seconds=40, clear_frames=3, *, check_challenge=False, fight=False):
        """
        Out of a fight of the field before any menu: menus do not open in combat (交战状态下无法进行该操作, live
        12-18 after 编队; 12-15 MENU_GOTO_TEAM tapped until GameTooManyClickError). Run back until no enemy bar, no
        auto battle and no combo counter for `clear_frames` screenshots. After a blocked menu entry, also
        check for an active world challenge: the enemies can all be behind the camera.

        Args:
            seconds (int): Seconds of running back before giving up
            clear_frames (int): Screenshots without a fight that end it
            check_challenge (bool): After a blocked menu entry: an active world challenge counts as a fight too, and
                the fight is over only after FIELD_LEAVE_CLEAR seconds without any sign (enemies that chase come
                back on screen within them). If there was none at all the game knows better than the screen: a
                teleport away (FIELD_CAN_LEAVE). Under field_strict, where she stands is not known, or after a turn
                of the view (_field_turned), at once
            fight (bool): Fight what fights first (field_fight, nothing started, special kibo never attacked, nothing
                at all under field_strict), run back only if that does not end it. Every retreat-only
                try in production failed (12-20 04:04, 12-22 00:01 and 01:34): the enemies chased, or the runs led back
                into their battle field

        Returns:
            bool: If out of the fight

        Pages:
            in: page_main
            out: page_main
        """
        from assets.combat.finish.asset import DEFEAT_CHECK, DEFEAT_REVIVE
        from assets.explore.asset import MG_SUBMAP_CHALLENGE_CHECK, MG_SUBMAP_RESTART
        from module.base.button import get_button
        from tasks.combat import enemy
        can_leave = check_challenge and self.FIELD_CAN_LEAVE
        if can_leave and (self.field_strict() or not self.field_place_known() or self._field_turned):
            # A fight hides the marker of a special kibo, so no scan proves anything in this one, and without a place
            # the census of the big map cannot be asked either: nothing is hit back. Nor is what the turns at the end
            # of the fight before may have shown, field_fight() would start without knowing of them
            logger.info('In a fight, and nothing is hit back here: away')
            return self.field_go_away()
        retreats = 0
        clear = Timer(1.5, count=clear_frames - 1)
        away = 1
        fought = not fight or self.field_must_leave()
        timeout = Timer(seconds).start()
        quiet = Timer(FIELD_LEAVE_CLEAR, count=clear_frames)
        seen = False
        for _ in self.loop(skip_first=False):
            if timeout.reached():
                logger.warning(f'Still in a fight after {seconds} s')
                return can_leave and self.field_go_away()
            if self.appear(DEFEAT_CHECK) and self.appear(DEFEAT_REVIVE):
                self.handle_world_revive()
                self.ui_goto_main()
                clear.clear()
                quiet.clear()
                continue
            if not self.is_in_main():
                if self.ui_additional():
                    continue
                clear.clear()
                quiet.clear()
                continue
            fighting = enemy.enemy_bars(self.device.image) or self.is_auto_fighting() or self.is_combo()
            # The restart link is lower when a second objective is present. Never press it.
            challenge = (check_challenge and self.appear(MG_SUBMAP_CHALLENGE_CHECK, similarity=0.75)
                         and get_button(MG_SUBMAP_RESTART).match_template(
                             self.device.image, search=(16, 282, 140, 372), similarity=0.70))
            seen = bool(seen or fighting or challenge)
            if fighting and not fought:
                fought = True
                self.control_release()
                result = self.field_fight(timeout=FIELD_LEAVE_FIGHT, provoke=False, shiny_action='abort')
                logger.info(f'Fought back before the menu: {result}')
                if result == 'left':
                    return self.field_go_away()
                clear.clear()
                quiet.clear()
                timeout.reset()
                continue
            if fighting or challenge:
                clear.clear()
                quiet.clear()
                self.control_release()
                # Away from the battle field (20 m around the enemy group) and never back into it: back from an enemy
                # on screen, forward from a challenge whose enemies are behind the camera, then the same way turned
                # to one side and the other if a cliff holds the run. The 12-20 square of back, right, forward, left
                # ran back to where the fight was
                if not retreats:
                    away = 1 if fighting else -1
                dx, dy = FIELD_LEAVE_HEADINGS[retreats % len(FIELD_LEAVE_HEADINGS)]
                if away > 0 and dx == 0:
                    self.field_retreat()
                else:
                    self.joystick_hold(dx=dx * JOYSTICK_RADIUS, dy=dy * away * JOYSTICK_RADIUS,
                                       duration=FIELD_RETREAT_RUN)
                retreats += 1
                continue
            if check_challenge:
                if quiet.start().reached():
                    if seen or not can_leave:
                        return True
                    # No look around: what a turn would show is not hit
                    logger.warning('The menu is shut by a fight that is nowhere to be seen, away from here')
                    return self.field_go_away()
            elif clear.start().reached():
                return True
        return False

    def field_retreat(self):
        """
        Run back, away from what the camera looks at: the enemy locked on
        """
        logger.info('Retreat')
        self.joystick_hold(dx=0, dy=JOYSTICK_RADIUS, duration=FIELD_RETREAT_RUN)

    def field_boss_met(self, boss):
        """
        A fight that is won near the spot of a boss is not always one with it.

        Args:
            boss (WorldBoss):

        Returns:
            bool: If the last field_fight() was with `boss`: its HP bar was shown and has no other name
        """
        fits = [boss_name_fits(name, boss) for name in self._field_boss_names]
        if True in fits:
            return True
        return self._field_boss_shown and False not in fits

    def field_boss_result(self, result, boss):
        """
        Args:
            result (str): What field_fight() returned at the spot of `boss`
            boss (WorldBoss):

        Returns:
            str: 'none' for a win over something else, the boss is not there then
        """
        if result == 'win' and not self.field_boss_met(boss):
            logger.info(f'A fight was won, but not with {boss.cn}: its HP bar was not shown')
            return 'none'
        return result

    def field_fight(
        self,
        timeout=240,
        skip_first_screenshot=True,
        provoke=False,
        catch_hp=0.,
        boss=None,
        shiny_action=None,
        on_shiny=None,
        groups=(),
        proven=None,
    ):
        """
        Fight what is around until nothing is left on screen. Nothing is attacked that does not fight, and no input
        is made next to a kibo that is not fighting (see KIBO_GUARD_AREA).

        Args:
            timeout (int): Seconds a fight may take
            provoke (bool): The caller knows that enemies stand here (a quest fight, an elite at its spot): what
                stands still is locked on to, and attacked if it is surely one of them, see field_start(). False:
                nothing starts a fight
            catch_hp (float): >0 to stop combat once top boss HP <= `catch_hp` (and throttle attacks inside
                `(catch_hp, catch_hp + STAGE2_MARGIN]`). Returns `'catch_ready'` instead of killing the boss.
            boss (WorldBoss | None): Expected boss/elite for the shiny/special name guard
            shiny_action (str | None): `'abort'` (retreat immediately without attacking), `'starlink_only'`, or
                `'catch'` (weaken it to `catch_hp`, then star-link it; only with `catch_hp > 0`, else it is aborted),
                `'special'` (not hit here, the caller goes on). The last two for `boss` only, any other special one
                is aborted
            on_shiny (callable | None): Optional `(name, screenshot_path)` callback when a special boss spawns
            groups (tuple[int, ...]): world_enemy_group ids of the enemies if the caller knows them, `boss` has its own
            proven (ProvenEnemy | None): Enemies whose plain names the caller read on their own plates, for the plate of
                an elite, `Lv.63ELITE`, that has none

        Returns:
            str: 'win' fought and nothing left, 'none' nothing to fight here, or nothing came after her when she went
                    away from an elite whose bar did not show (_field_elite_left, EliteHold),
                'retreat' HP of the member on the field went low, 'avoid' a kibo stayed next to the fight,
                'shiny' special/shiny boss encountered and aborted safely,
                'shiny_starlink' special/shiny boss encountered with `shiny_action == 'starlink_only'`,
                'shiny_special' `boss` is a special one and `shiny_action == 'special'`: its name is the last one of
                    _field_boss_names, nobody was told yet,
                'catch_ready' boss HP reached `<= catch_hp`, 'timeout',
                'unproven' left without a hit, the enemies may be special kibo (field_must_leave), or the name of an
                elite or a boss could not be read (field_name_needed), or her HP went low before it was,
                'left' the fight goes on with an enemy that only a turn of the view showed (_field_turned), or began
                right after a lock-on with something not known here (is_field_lock_fight()), nothing pressed since, the
                caller goes away from it

        Pages:
            in: page_main
            out: page_main
        """
        logger.hr('Field fight', level=2)
        self._urgent_side_tries = {}
        self._urgent_null_tries = 0
        if boss is None:
            boss = getattr(self, '_field_fight_boss', None)
        if shiny_action is None:
            shiny_action = getattr(self, '_field_fight_shiny_action', 'abort')
        if self.field_must_leave(groups, boss):
            self.field_unproven_log('这场战斗', 'This fight')
            self.field_leave_combat()
            logger.attr('FieldFight', 'unproven')
            return 'unproven'
        # A look at what stands still takes over a second as it is
        self.device.screenshot_interval_set('combat' if not (provoke and self.FIELD_LOOKS) else None)
        self.field_timers_reset()
        fought = False
        locked = False
        start = time.time()
        idle = Timer(FIELD_END, count=3)
        engage = Timer(FIELD_ENGAGE, count=6).start()
        holds = 0
        looks_on = 0
        self._field_idle = False
        aways = 0
        self._field_boss_shown, self._field_boss_names = False, []
        # Which boss it is, also of one that joins later
        whose = BossNames(lambda image: boss_name_ocr(image), boss=boss, confirm=FIELD_CONFIRM,
                          strict=self.field_name_needed())
        self._field_boss_names = whose.names
        hold = EliteHold(self, whose, boss=boss, proven=proven)
        self._field_elite_left = False
        # Turns of the view after the last sign of the fight
        turns = blind = 0
        self._field_turned = False
        self._field_calm_at = 0.
        # Bars and plates of the last frame: one alone counts from its second frame, a red effect may look like a
        # bar, the flash of a skill like the icon of a plate
        bars_shown = Timer(FIELD_CONFIRM, count=1)
        last_plates = []
        result = 'timeout'
        # Native auto battle fights without a click, the stuck detector must not count it as stuck
        stuck_timer = Timer(10).start()
        # Grace window after an emergency low-HP tag-in swap so the HUD HP bar can update before deciding to retreat
        urgent_grace = Timer(1.8, count=3)
        # A boss can leap out of reach. Try twice until another hit lands.
        boss_no_hit = Timer(2.4, count=5)
        boss_relock_at = 0.
        last_bar_lives = best_layer_hp = None
        gap_attempts = 0
        next_gap_at = 0.
        gap_lock_at = 0.
        # Keep Phase-2 boss combat alive up to 12s while golden target-lock persists even if red HP bar hid
        boss_lock_hold = Timer(12.0, count=20)
        lowest_boss_hp = 1.0
        # A boss to catch whose HP is not readable is not hit
        boss_was_read = False
        # A special boss that is fought on purpose (shiny_action 'catch'): confirmed, its name no longer blocks
        special_on = False
        boss_unread = Timer(BOSS_UNREAD_SECONDS, count=5)
        catch_shown = Timer(FIELD_CONFIRM, count=1)
        retreat_hp = 0.08 if boss is not None else FIELD_RETREAT_HP
        low_hp_streak = 0
        # The same while the name of a boss is waited for
        low_unnamed = 0
        last_ctrl_switch_at = 0.
        # The controller fights by hand from the first look that needs it on (tasks/combat/controller.py)
        manual = False
        pauses = FightPauses()
        prev_disable_hp_lock = getattr(self, '_control_disable_hp_lock', False)
        self._control_disable_hp_lock = True
        try:
            for _ in self.loop(skip_first=skip_first_screenshot and self.device.has_cached_screenshot()):
                pauses.look()
                if time.time() - start > timeout:
                    logger.warning('Field fight timeout')
                    break
                if stuck_timer.reached():
                    self.device.stuck_record_clear()
                    stuck_timer.reset()

                from assets.combat.finish.asset import DEFEAT_CHECK, DEFEAT_REVIVE
                if self.appear(DEFEAT_CHECK) and self.appear(DEFEAT_REVIVE):
                    self.control_release()
                    self.handle_world_revive()
                    self.ui_goto_main()
                    result = 'retreat'
                    break
                if self.handle_fight_guide():
                    # Nothing that counts the seconds without an enemy goes on under it
                    pauses.why = 'guide card'
                    idle.clear()
                    engage.reset()
                    boss_no_hit.clear()
                    continue

                asked = time.time()
                special = self.field_special_kibo()
                pauses.search += time.time() - asked
                if special is not None:
                    self._field_kibo_at = self._field_special_at = time.time()
                    pauses.why = 'special'
                if special is not None and special[0] == 'marker':
                    # Its marker is on screen: no attack from here on, star-link as the player set it, then the fight
                    # goes on without it, or is left to it
                    self.control_release()
                    if not self.field_special_marker():
                        self.field_leave_combat()
                        result = 'avoid'
                        break
                    locked = False
                    self._manual_locked = False
                    bars_shown.clear()
                    last_plates = []
                    continue
                if special is not None:
                    # Nothing pressed near a special kibo, not even the lock: away, then look again
                    self.control_release()
                    if aways >= KIBO_AWAY_TRIES:
                        logger.warning(f'A special kibo stays near {special}, leave the fight')
                        result = 'avoid'
                        break
                    logger.warning(f'A special kibo is near {special}: no attack, move away')
                    aways += 1
                    self.field_kibo_away()
                    locked = False
                    self._manual_locked = False
                    bars_shown.clear()
                    last_plates = []
                    continue

                # Its HP on its last bar: 1.0 while there is one more below the bar shown
                bar = boss_bar(self.device.image)
                now = time.time()
                boss_special = whose.look(self.device.image, bar is not None, now, boss_bar_ends(self.device.image))
                if whose.is_plate:
                    # Over the head of an elite, not a boss bar
                    bar = None
                boss_hp = bar.last if bar is not None else None
                boss_was_read = boss_was_read or boss_hp is not None
                boss_active = whose.is_shown(now)
                self._field_boss_shown = self._field_boss_shown or boss_active
                # Nothing since then says that it is a plain one: left alone, and no card for it either
                doubt = '' if boss_special else whose.unsure(now)
                if special_on and (not boss_special or is_boss_weakened(boss_special, boss)):
                    # Already accepted this special boss for the catch flow: keep fighting it
                    boss_special = doubt = ''
                elif boss_special or doubt:
                    boss_special = boss_special or doubt
                    self.control_release()
                    if shiny_action in ('catch', 'special') and (
                            doubt or special_on or catch_hp <= 0 or not is_boss_weakened(boss_special, boss)):
                        # Not the one that is to be caught, or not surely
                        shiny_action, special_on = 'abort', False
                    if shiny_action == 'special':
                        logger.warning(f'发现异色/特殊头目 {boss_special}，按特殊奇波的流程打残再收服')
                        self._field_boss_names.append(boss_special)
                        result = 'shiny_special'
                        break
                    logger.warning(f'头目名字 {boss_special} 看不清，可能是异色/特殊，不打' if doubt
                                   else f'发现异色/特殊头目 {boss_special}')
                    shot = mask_and_save_boss_screenshot(self.device.image, prefix='shiny_boss')
                    self._notify_shiny_boss(boss_special, shot=shot, shiny_action=shiny_action, doubt=bool(doubt))
                    if on_shiny is not None:
                        on_shiny(boss_special, shot)
                    if shiny_action == 'catch' and not doubt and catch_hp > 0:
                        # The player chose to weaken and catch it (ShinyBossAction catch): the catch HP stops the fight
                        special_on = True
                        self._field_boss_names.append(boss_special)
                        whose.allow(self.device.image)
                        doubt = ''
                    elif shiny_action == 'starlink_only' and not doubt:
                        result = 'shiny_starlink'
                        break
                    else:
                        self.field_retreat()
                        result = 'shiny'
                        break
                if not special_on and whose.is_given_up(now):
                    self.control_release()
                    logger.warning(f'{boss.cn if boss is not None else "头目/精英"}：血条上的名字读不出来，'
                                   f'可能是异色/特殊奇波，不打，离开 / The name on its bar cannot be read '
                                   f'({whose.unread} readings), it may be a special kibo: not fought')
                    mask_and_save_boss_screenshot(self.device.image, prefix='boss_unread')
                    self.field_retreat()
                    result = 'unproven'
                    break
                if not special_on and whose.wait(now):
                    # Not a hit before its name, also while its bar is hidden for a look: that of a special one ends the
                    # fight above
                    pauses.why = 'boss name'
                    self.control_release()
                    # Nobody hits meanwhile, that is no boss out of reach
                    boss_no_hit.clear()
                    gap_lock_at = 0.
                    hp = self.hp_ratio() if self.is_hp_bar() else None
                    low_unnamed = low_unnamed + 1 if hp is not None and hp < retreat_hp else 0
                    if low_unnamed >= 2 and now - whose.first >= FIELD_NAME_HURT:
                        # What stands there hits her meanwhile. Nobody is changed in: some strike as they come in
                        logger.warning(f'{boss.cn if boss is not None else "头目/精英"}：血条上的名字还没读出来，'
                                       f'出战角色生命只剩 {hp:.0%}，离开 / HP {hp:.0%} before its name was read, away')
                        self.field_retreat()
                        result = 'unproven'
                        break
                    if self.is_auto_fighting():
                        self.joystick_hold(dx=0, dy=JOYSTICK_RADIUS, duration=0.1)
                    continue
                if whose.first and catch_hp <= 0:
                    self.field_boss_named()
                if bar is not None:
                    if catch_hp > 0 and boss_hp is not None and 0.0 < boss_hp <= catch_hp:
                        self.control_release()
                        if not catch_shown.start().reached():
                            # An effect over its dots or its bar shows on one look
                            continue
                        if self.is_auto_fighting():
                            # Take control from native auto battle without hitting the boss
                            self.joystick_hold(dx=0, dy=JOYSTICK_RADIUS, duration=0.1)
                        logger.info(f'Boss HP {boss_hp:.1%} <= catch_hp {catch_hp:.1%}, ready for Star-link')
                        result = 'catch_ready'
                        break
                    catch_shown.clear()
                else:
                    catch_shown.clear()

                bars = enemy_bars(self.device.image)
                # Dedicated WorldBoss arenas already enforce 40m census (`field_special_kibo`) and shiny-name OCR;
                # skip 0.70 plate false positives on boss fire orbs so `field_kibo_away` never leashes a 3% boss
                self._field_starting = provoke and not fought
                near = self.field_kibo_plates() if boss is None or self._field_starting else []
                if near:
                    self._field_kibo_at = time.time()
                plates = near if boss is None else []
                auto = self.is_auto_fighting()
                combo = self.is_combo()
                if not bars:
                    bars_shown.clear()
                seen = bool(bars) and bars_shown.start().reached()
                kibo = bool(
                    plates
                    and last_plates
                    and any(
                        math.hypot(p.icon[0] - lp.icon[0], p.icon[1] - lp.icon[1]) <= KIBO_PLATE_PERSIST_PX
                        for p in plates
                        for lp in last_plates
                    )
                )
                last_plates = plates
                if boss is not None:
                    # The combo can fade while hits still land. Count small hits together on the bar shown.
                    progress = False
                    if bar is not None and bar.lives:
                        if last_bar_lives is None or bar.lives < last_bar_lives:
                            progress = last_bar_lives is not None
                            last_bar_lives = bar.lives
                            best_layer_hp = bar.ratio
                        elif bar.lives == last_bar_lives and bar.ratio is not None:
                            if best_layer_hp is None or bar.ratio <= best_layer_hp - 0.005:
                                progress = best_layer_hp is not None
                                best_layer_hp = bar.ratio
                    if combo or progress:
                        boss_no_hit.reset()
                        gap_attempts = 0
                        next_gap_at = 0.
                        gap_lock_at = 0.
                eff_final_hp = boss_hp
                # So late it is the HP of seconds ago, the hits since may have taken it past its mark
                boss_unknown = catch_hp > 0 and (
                    self.is_picture_late() or boss_hp is None and (bar is not None or boss_was_read))
                if catch_hp > 0 and eff_final_hp:
                    # The HP of a boss only goes down: a frame read as an upper bar (1.0) after its last bar showed
                    # 15 % let ultimates go and killed it (live 12-21, twice)
                    lowest_boss_hp = min(lowest_boss_hp, eff_final_hp)
                    eff_final_hp = min(eff_final_hp, lowest_boss_hp + BOSS_HP_NOISE)
                primary_active = bool(seen or boss_active or auto or combo)
                if primary_active:
                    boss_lock_hold.clear()
                boss_locked = False
                if (
                    not primary_active
                    and boss is not None
                    and (catch_hp <= 0 or boss_was_read)
                    and fought
                    and not plates
                    and self.is_field_locked_on()
                ):
                    if not boss_lock_hold.started():
                        boss_lock_hold.start()
                    boss_locked = not boss_lock_hold.reached()
                if primary_active and self._field_turned and (boss is None or bar is None):
                    self.control_release()
                    if auto:
                        # Native auto battle hits it, a push of the joystick takes over from it
                        self.joystick_hold(dx=0, dy=JOYSTICK_RADIUS, duration=0.1)
                    logger.attr('FieldLeft', f'an enemy that only a turn of the view showed, {len(bars)} HP bars and '
                                             f'nothing that says what it is, {"after" if fought else "before"} the '
                                             f'fight: not attacked')
                    result = 'left'
                    break
                if not bars and not primary_active:
                    self._field_calm_at = getattr(self.device, 'frame_time', None) or now
                if primary_active and not fought and self.is_field_lock_fight():
                    self.control_release()
                    if auto:
                        self.joystick_hold(dx=0, dy=JOYSTICK_RADIUS, duration=0.1)
                    result = 'left'
                    break
                if primary_active or boss_locked:
                    if not fought and self.FIELD_LOOKS:
                        self.device.screenshot_interval_set('combat')
                    fought = True
                    self._field_turned = False
                    idle.clear()
                    hp = self.hp_ratio() if self.is_hp_bar() else None
                    order = hold.look(now, hp)
                    if order:
                        # An elite is near whose name is not known: not a hit, by hand or by native auto battle
                        pauses.why = 'elite name'
                        self.control_release()
                        # That is no boss out of reach
                        boss_no_hit.clear()
                        gap_lock_at = 0.
                        if auto or order != 'wait':
                            # A push of the stick takes over from native auto battle for about 30 s, also while she
                            # looks for the way and opens the map
                            self.joystick_hold(dx=0, dy=JOYSTICK_RADIUS, duration=0.1)
                        if order == 'wait':
                            continue
                        # After the push: writing it takes a slow computer some tenths of a second
                        mask_and_save_boss_screenshot(self.device.image, prefix=f'elite_{order}')
                        if order == 'leave' or not self.field_elite_out(self.field_elite_near(boss)):
                            if not (self.FIELD_CAN_LEAVE and self.field_go_away()):
                                self.field_retreat()
                            result = 'unproven'
                            break
                        hold.went()
                        self._field_elite_left = True
                        locked = False
                        self._manual_locked = False
                        bars_shown.clear()
                        last_plates = []
                        low_hp_streak = 0
                        continue
                    if plates and not kibo:
                        # A plate on this frame only: nothing pressed until the next frame tells
                        pauses.why = 'plate'
                        self.control_release()
                        continue
                    if kibo:
                        # Enemies fight next to a kibo that does not: away from it first, then fight
                        pauses.why = 'kibo'
                        self.control_release()
                        if aways >= KIBO_AWAY_TRIES:
                            logger.warning(f'A kibo stays next to the fight {plates}, leave the fight')
                            result = 'avoid'
                            break
                        logger.warning(f'A kibo is next to the fight {plates}: move away from it first')
                        aways += 1
                        self.field_kibo_away(plates)
                        locked = False
                        self._manual_locked = False
                        bars_shown.clear()
                        last_plates = []
                        continue
                    now_hp = time.time()
                    critical = hp is not None and hp < retreat_hp
                    if critical:
                        low_hp_streak += 1
                    elif hp is not None:
                        low_hp_streak = 0
                        self._urgent_null_tries = 0
                        self._urgent_side_tries = {}
                    if (boss is None and bar is None and not seen
                            and time.time() - self._field_kibo_at < KIBO_QUIET_FIGHT):
                        # The kibo of a look ago is out of the picture and no bar says what is fought: wait for one
                        pauses.why = 'quiet'
                        self.control_release()
                        if low_hp_streak >= 2:
                            logger.warning(f'HP of the member on the field is {hp:.0%} next to a kibo')
                            self.field_retreat()
                            result = 'retreat'
                            break
                        continue
                    # By hand the controller swaps a low member itself
                    if not manual and self.field_switch(hp):
                        low_hp_streak = 0
                        continue
                    # Require >=2 consecutive low-HP frames (outside tag-in flash) before urgent swap/retreat;
                    # during the 1.6s grace window fall through to `control_step` so dodges/ultimates keep firing!
                    in_grace = (
                        (urgent_grace.started() and not urgent_grace.reached())
                        or now_hp - last_ctrl_switch_at < 1.6
                        or (manual and 'switch' in (self._control_pending or {}))
                    )
                    if critical and low_hp_streak >= 2 and not in_grace:
                        if manual and self.field_switch(hp, urgent=True):
                            low_hp_streak = 0
                            urgent_grace.reset()
                            continue
                        if boss is None:
                            logger.warning(f'HP of the member on the field is {hp:.0%}')
                            self.control_release()
                            self.field_retreat()
                            result = 'retreat'
                            break
                    if auto and catch_hp <= 0:
                        # Native auto battle has it (skipped in catch_hp mode so APC owns the cutoff)
                        self.control_release()
                        continue
                    if not manual:
                        manual = True
                        self.control_reset(keep_team=True, record_ocr=False)
                        self._control_is_boss = boss is not None
                    if boss is None and self.field_far_walk(bars):
                        pauses.why = 'far'
                        self._manual_locked = False
                        continue
                    if boss_unknown:
                        # The value of a look before says nothing about the hits since: 85.8 % stayed in the log while
                        # the bar fell to 2 % (live 12-22, 阿玛尔蒂亚)
                        pauses.why = 'boss unread'
                        self.control_release()
                        if auto:
                            # Native auto battle hits on, a push of the joystick takes over from it
                            self.joystick_hold(dx=0, dy=JOYSTICK_RADIUS, duration=0.1)
                        if not boss_unread.started():
                            boss_unread.start()
                            if bar is None and not self.is_field_locked_on():
                                self.field_tap(FIGHT_LOCKON)
                        elif boss_unread.reached():
                            logger.warning(f'HP of the boss not readable for {BOSS_UNREAD_SECONDS}s, no more hits')
                            break
                        continue
                    boss_unread.clear()
                    if (
                        boss is not None
                        and (catch_hp <= 0 or eff_final_hp is None or eff_final_hp > catch_hp + 0.05)
                        and len(bars) >= 2
                        and getattr(self, '_control_hp_locked', False)
                        and now_hp - boss_relock_at >= 4.5
                    ):
                        boss_relock_at = now_hp
                        self.field_tap(FIGHT_LOCKON)
                        self._manual_locked = True
                    eff_boss_hp = eff_final_hp
                    throttle = bool(
                        catch_hp > 0 and eff_boss_hp is not None and eff_boss_hp <= catch_hp + STAGE2_MARGIN
                    )
                    # No ultimates or kibo skills once a burst could take the boss past its threshold: one ultimate
                    # took 森彩灵蝶 from 71 % to 18 % (live 12-20)
                    # Weakening a boss to catch it: no ultimates and kibo skills at all, a multi-bar boss reads 100 %
                    # on its upper bars and one ultimate took 森彩灵蝶 from 71 % to 18 % (live 12-20/21)
                    hold_burst = bool(catch_hp > 0)
                    self._field_elite_left = False
                    if hold_burst:
                        act = self.control_step(bars, throttle=throttle, no_burst=True)
                    else:
                        act = self.control_step(bars, throttle=throttle)
                    if catch_hp > 0:
                        hp_text = f'{eff_boss_hp:.1%}' if eff_boss_hp is not None else '?'
                        logger.info(f'[BossWeaken] {act} at {hp_text}{" (throttle)" if throttle else ""}')
                    if throttle and critical and 'switch' in (self._control_pending or {}):
                        # Throttling skips control_plan(), but a dropped defensive switch still needs its retry.
                        retry = self._control_switch_pending(now_hp)
                        if retry is not None and self.control_switch_to(retry, now_hp):
                            act = 'switch'
                    if act == 'switch':
                        last_ctrl_switch_at = time.time()
                        low_hp_streak = 0
                    # Let the controller dodge or switch first. Only follow a basic attack with a run.
                    bx1, by1, bx2, by2 = BOSS_HP_BAR
                    has_adds = any(
                        not (
                            hasattr(eb, 'x')
                            and bx1 - 4 <= eb.x and eb.x + eb.w <= bx2 + 4
                            and by1 - 4 <= eb.y and eb.y + eb.h <= by2 + 4
                        )
                        for eb in bars
                    )
                    if (
                        boss is not None
                        and not has_adds
                        and (not bar.shield if bar is not None else boss_locked)
                        and (catch_hp <= 0 or eff_final_hp is None or eff_final_hp > catch_hp + 0.05)
                        and gap_attempts < 2 and boss_no_hit.start().reached() and now_hp >= next_gap_at
                        and not critical and not in_grace and act in ('attack', 'hold')
                    ):
                        if not self.is_field_locked_on():
                            # Wait briefly for a lock-on tap to register; if dropped, retry up to the attempt cap.
                            if gap_lock_at == 0.:
                                self.control_release()
                                self.field_tap(FIGHT_LOCKON)
                                gap_lock_at = now_hp
                            elif now_hp - gap_lock_at >= 1.5:
                                gap_attempts += 1
                                gap_lock_at = 0.
                            continue
                        gap_attempts += 1
                        next_gap_at = time.time() + 5.
                        gap_lock_at = 0.
                        logger.info(f'No hits on the boss for 2.4s, close the gap (try {gap_attempts})')
                        self.control_release()
                        self.joystick_hold(dx=0, dy=-JOYSTICK_RADIUS, duration=0.85)
                        self._manual_locked = True
                    continue

                # Nothing fights on screen: nothing is pressed, what attacks shows up again with its bar or the counter
                if fought:
                    pauses.why = 'nothing on screen'
                    self.control_release()
                    if not idle.started():
                        if boss is not None and not self.is_field_locked_on():
                            # Re-lock camera once in case an agile boss (e.g. 幻域兽·阿玛尔蒂亚) leaped behind us
                            self.field_tap(FIGHT_LOCKON)
                        idle.start()
                    if self.FIELD_LOOK_ROUND and boss is None and idle.reached():
                        if bars:
                            # On its first look, the next one tells if an enemy fights there
                            continue
                        if turns < FIELD_LOOK_TURNS:
                            # What fights may be out of the picture. What comes back by itself did so by now
                            self._field_turned = True
                            if self.field_look_behind() is False and blind < FIELD_LOOK_TURNS:
                                # That side was not looked at
                                blind += 1
                            else:
                                turns += 1
                            idle = Timer(FIELD_LOOK_SECONDS, count=2).start()
                            continue
                    if idle.reached():
                        logger.info('Nothing left on screen, the fight is over')
                        result = 'none' if self._field_elite_left else 'win'
                        break
                    continue
                # Nothing fights yet: wait a moment, then look around, an outward spiral like the commission walk. A
                # creature that does not fight is never attacked to start one, except enemies the caller knows of
                # (provoke)
                look_on = provoke and self.FIELD_LOOKS
                if not engage.reached() and not (look_on and self._field_idle):
                    if provoke and not boss_unknown:
                        self._field_elite_place = self.field_elite_near(boss) not in (None, boss)
                        locked = self.field_start(near, locked)
                    continue
                if look_on and bars:
                    # A bar on its first look: the next one tells if an enemy fights
                    continue
                if look_on:
                    looks_on += 1
                    if looks_on > self.FIELD_LOOKS or not self.field_look_on():
                        logger.info('Nothing to fight here')
                        result = 'none'
                        break
                    self.device.stuck_record_clear()
                    locked = locked and self._field_stays
                    self._field_idle = self._field_stays = False
                    engage = Timer(FIELD_ENGAGE_LOOK, count=3).start()
                    continue
                max_holds = 2 if provoke else len(WALK_SPIRAL) // 2
                if holds >= max_holds:
                    logger.info('Nothing to fight here')
                    result = 'none'
                    break
                dx, dy, duration = WALK_SPIRAL[holds]
                holds += 1
                self.device.stuck_record_clear()
                self.field_search_walk(dx, dy, min(duration, 2.5))
                locked = False
                engage = Timer(3.5 + LOCK_SECONDS if provoke else 6, count=2 if provoke else 3).start()
                continue
        finally:
            self._field_starting = False
            if fought:
                self._special_fight_at = time.time()
            self._control_disable_hp_lock = prev_disable_hp_lock
            if manual:
                self.control_end()
            pauses.log()
        self.device.screenshot_interval_set()
        logger.attr('FieldFight', result)
        return result

    """
    Hooks of the world navigation (tasks/map/world World) and of the walk: a route task that mixes
    FieldCombat in before World fights what attacks it on the way.
    """

    def is_world_combat(self):
        """
        Returns:
            bool: If native auto battle fights something in reach. Never where it would only be left: a walk that
                does not stop gets away best
        """
        return self.is_auto_fighting() and not self.field_must_leave()

    def handle_world_combat(self):
        """
        Returns:
            bool: If handled, the walk goes on after the fight (or away from a kibo it was next to)
        """
        return self.field_fight() in ('win', 'none', 'avoid', 'shiny')

    def handle_walk_combat(self):
        """
        The walk of the navigation saw a fight start (HP lost, or the banner)

        Returns:
            bool: True to walk on, False to end the walk ('combat')
        """
        if self.field_must_leave():
            from tasks.map.control.state import NavState

            return NavState.handle_walk_combat(self)
        return self.field_fight() in ('win', 'none', 'avoid', 'shiny')


@dataclass(frozen=True)
class SpecialNamed:
    """A special kibo that its plate tells"""
    # 'SPECIAL' if that word was read, else the name
    name: str
    word: bool
    # World bearing, None if it is not known
    bearing: float | None = None
    plate: KiboPlate | None = None
    # When the picture came from the game, None if the device does not know it
    shown: float | None = None


class FieldWorldGuard:
    """
    Mixin of the open-world tasks that fight (FieldCombat with World, before FieldCombat in the bases): a special kibo
    the census of the big map saw near the minimap position counts as near, nothing is pressed there.
    """
    FIELD_CAN_LEAVE = True
    _elite_searched = 0.
    # The picture of that search: a place read twice on one picture would confirm itself
    _elite_picture = None

    def field_place_known(self):
        """
        Returns:
            bool: If the census of the big map can be asked here, field_special_kibo() knows of none without a place
        """
        return bool(self.minimap.plane) and self.minimap.position is not None

    def field_search_walk(self, dx, dy, duration):
        """
        The open world has cliffs and water: no further than the map shows floor, and not at all while it does not know
        her place, however slow the host is. JP 12-26 18:25 PL10307: the map had just lost her, the second of these
        runs went down the cliff beside the camp.
        """
        mesh = load_navmesh(self.minimap.plane) if self.minimap.plane else None
        # In a story dungeon, that has a door instead of the menu, `plane` is still that of the world outside
        inside = self.appear(COMBAT_EXIT) and not self.is_in_main()
        if inside or mesh is None or mesh.vertex_y is None or mesh.tags is None:
            super().field_search_walk(dx, dy, duration)
            return
        fix = self.field_search_fix()
        if fix is None:
            logger.info('Her place on the map is not known, she does not run to look for an enemy')
            return
        heading = (fix.camera + math.degrees(math.atan2(dx, -dy))) % 360
        height = self.nav_height_here(fix.position)
        free = floor_ahead(mesh, fix.position, heading, SEARCH_RUN * duration + SEARCH_STOP, height=height)
        seconds = (free - SEARCH_STOP) / SEARCH_RUN
        if seconds < SEARCH_SHORTEST:
            logger.info(f'Floor for only {free:.1f} m at {heading:.0f}° from {fix.position}, no run there')
            return
        self.joystick.camera = fix.camera
        super().field_search_walk(dx, dy, min(duration, seconds))

    def field_here(self):
        return self.minimap.position

    def field_elite_near(self, boss=None):
        if (self.minimap.plane and self.minimap.position is None and hasattr(self.minimap, 'update')
                and self.device.image is not self._elite_picture
                and (getattr(self.minimap, 'pending', None) is not None
                     or time.time() - self._elite_searched >= ELITE_SEARCH_SECONDS)):
            # Half a second for the whole map. What it found counts once the next picture confirms it, that is quick
            self._elite_searched = time.time()
            self._elite_picture = self.device.image
            self.minimap.update(self.device.image, rotation=False)
        plane, here = self.minimap.plane, self.minimap.position
        if plane and here is not None:
            near = elite_field(plane, here)
        else:
            # Not known where she is: beside any of them for all she knows
            near = super().field_elite_near(boss) or next(
                (elite for elite in WorldBoss.instances.values() if elite.plane_id == plane), None)
        # In a story dungeon, that has a door instead of the menu, `plane` is still that of the world outside
        if near is not None and self.appear(COMBAT_EXIT) and not self.is_in_main():
            return None
        return near

    def field_elite_out(self, boss):
        """
        Straight away from its place, where the map shows floor. From one that only its plate told of, whose place
        nobody knows: back. Around 猎燃狂鲨 and 蓝晶刺 is no floor out of it, she leaves by a teleport there.
        """
        mesh = load_navmesh(self.minimap.plane) if boss is not None and self.minimap.plane else None
        if mesh is None or mesh.vertex_y is None or mesh.tags is None:
            return super().field_elite_out(boss)
        edge = boss.battle_radius + OUT_SPARE
        for _ in range(ELITE_OUT_RUNS):
            fix = self.field_search_fix(seconds=ELITE_OUT_RUN, hands=True)
            if fix is None:
                logger.info('Her place on the map is not known, no way out of the battle field')
                return False
            metres = math.dist(fix.position, boss.position)
            if metres >= edge:
                logger.info(f'Out of the battle field of {boss.cn}, {metres:.0f} m from its place')
                return True
            away = bearing(boss.position, fix.position) if metres > 1. else (fix.camera + 180) % 360
            height = self.nav_height_here(fix.position)
            ways = []
            for turn in ELITE_OUT_TURNS:
                free = floor_ahead(mesh, fix.position, away + turn, SEARCH_RUN * ELITE_OUT_RUN + SEARCH_STOP,
                                   height=height) - SEARCH_STOP
                ways.append((free * math.cos(math.radians(turn)), away + turn, free / SEARCH_RUN))
            _, heading, seconds = max(ways, key=lambda way: way[0])
            if seconds < SEARCH_SHORTEST:
                logger.info(f'No floor further away from {boss.cn}, {metres:.0f} m from its place')
                return metres > boss.battle_radius
            self.joystick.camera = fix.camera
            self.joystick.hold(heading % 360, seconds, run=True)
        return False

    def field_search_fix(self, seconds=SEARCH_FIX_SECONDS, hands=False):
        """
        Args:
            seconds (float): For the map to find her
            hands (bool): If native auto battle is kept off meanwhile

        Returns:
            Fix | None: Her place and view read now, None if the map does not find her
        """
        for _ in self.loop(skip_first=False, timeout=Timer(seconds, count=5)):
            if hands and self.is_auto_fighting():
                self.joystick_hold(dx=0, dy=JOYSTICK_RADIUS, duration=0.1)
                continue
            fix = self.minimap.update(self.device.image, rotation=False)
            if fix.local and fix.position is not None and fix.camera is not None:
                return fix
        return None

    def field_look_behind(self):
        """
        Turn the view by FIELD_LOOK_DEGREES and wait until it stands

        Returns:
            bool: If it is known to have turned
        """
        seen = self.joystick.camera_turn_rest(FIELD_LOOK_DEGREES).seen
        # Where it points is read anew by the walk
        self.map_camera = None
        return seen

    def field_go_away(self, toward=None, camp=None):
        """
        Teleport out of a fight. The big map opens in one, and its teleport works (12-21 22:54, 17 s after 编队 was
        refused). A world challenge that runs is given up by it.

        Args:
            toward (tuple[float, float] | None): World (x, z) on this plane she goes to next: the landing nearest to it
                spares a second teleport (12-26 13:35: 288 m away, and 19 s later to one 32 m from the camp she left)
            camp (tuple[float, float] | None): Where what she leaves belongs, None if that is not known

        Returns:
            bool: If she stands at another landing

        Pages:
            in: page_main
            out: page_main
        """
        self.world_teleports_load()
        found = self.world_position()
        if found is None:
            return False
        plane, position = found
        least = FIELD_AWAY_METRES if camp is None else FIELD_AWAY_CAMP
        away = [(math.dist(teleport.landing[:2], position), teleport) for teleport in self.world_teleports(plane)
                if camp is None or math.dist(teleport.landing[:2], camp) >= least]
        # One that worked before first, any other may be locked
        away = sorted((row for row in away if row[0] >= least),
                      key=lambda row: (row[1] not in self.teleports_activated,
                                       math.dist(row[1].landing[:2], toward or position)))
        for metres, teleport in away[:FIELD_AWAY_TRIES]:
            logger.info(f'Out of the fight: teleport to {teleport.cn}, {metres:.0f} m away')
            if self.teleport(teleport):
                self.map_init(teleport.arrival_plane, teleport.landing)
                self._field_turned = False
                return True
        self.ui_goto_main()
        logger.warning('No teleport out of the fight')
        return False

    def field_special_kibo(self):
        """
        Returns:
            tuple | None: (kind, x, z, last seen) of a special kibo within SPECIAL_KIBO_METRES, None if none known.
                Kind 'marker' for one whose marker is on screen
        """
        sight = self.special_look_now()
        if sight is not None:
            return 'marker', *(sight.position or self.minimap.position or (0., 0.)), time.time()
        if (hasattr(self.minimap, 'update') and getattr(self.minimap, 'map', None) is not None
                and self.minimap.position is not None and self.device.image is not None
                and (not hasattr(self, 'is_in_main') or self.is_in_main())
                and time.time() - getattr(self.minimap, 'position_time', 0.) >= SPECIAL_KIBO_REFRESH):
            self.minimap.update(self.device.image, rotation=False)
            if self.minimap.position is None:
                # Lost, and searched on the whole map: field_elite_near() comes next with this very picture
                self._elite_picture = self.device.image
        plane, position = self.minimap.plane, self.minimap.position
        if not plane or position is None:
            return None
        return self.rare_near() or special_kibo_near(self.config, plane, position, metres=SPECIAL_KIBO_METRES,
                                                     since=time.time() - SPECIAL_KIBO_AGE)

    def field_special_marker(self):
        return self.handle_special_marker()

    def field_special_named(self, plate, text):
        """
        Args:
            plate (KiboPlate): On this screenshot, one that is read as that of a special kibo
            text (str): Its name as read

        Returns:
            SpecialNamed:
        """
        image = self.device.image
        word = plate_word(image, plate) == 'special'
        camera = self.minimap.update(image, rotation=False).camera
        aside = math.degrees(math.atan((plate.icon[0] - SCREEN_MIDDLE) / CAMERA_FOCAL))
        return SpecialNamed('SPECIAL' if word else text, word, None if camera is None else (camera + aside) % 360,
                            replace(plate, scale=plate_scale(image, plate) or plate.scale),
                            getattr(self.device, 'frame_time', None))

    def field_special_sure(self, named):
        """
        Before a special kibo that is known by its plate is handed to the catch (special_plate_spot()). Nothing is
        pressed from here on. The word SPECIAL is a sure sign, and so is the name of a 珍迹 one, no other comes near
        it. 「异色」 or 「星彩」 before a name may be misread: that has to be read once more, on another picture of the
        same plate. A name without it there does not make it a plain 珍迹 one, the only kind that may be weakened.

        A fight is left before a 珍迹 one, its try would be spent on being hit; the catch of the others does that by
        itself. With a marker after the fight it is no plain 珍迹 one.

        Args:
            named (SpecialNamed):

        Returns:
            SpecialNamed | None: Its bearing is None after she ran. None if it is not sure, or the fight does not end
        """
        self.control_release()
        if not named.word and (is_shiny_name(named.name) or not is_rare_name(named.name)):
            named = self._field_special_again(named)
            if named is None:
                logger.info('The name of a special kibo was read once and not again, nothing is hit here')
                return None
        if not named.word and not is_shiny_name(named.name) and self.is_special_hidden():
            if not self.field_leave_combat():
                logger.warning(f'{named.name}: the fight beside it does not end, it is left')
                return None
            marker = self.special_after_fight() is not None
            if not marker and self.is_special_hidden():
                logger.warning(f'{named.name}: a fight hides whether it has a marker, it is left')
                return None
            named = replace(named, name='SPECIAL' if marker else named.name, word=marker, bearing=None)
        return named

    def _field_special_again(self, named):
        """
        Returns:
            SpecialNamed | None: As read on another picture, of a plate at that place and of that size
        """
        self.device.screenshot()
        for _ in self.loop(timeout=Timer(NAME_AGAIN_SECONDS, count=2)):
            image, shown = self.device.image, getattr(self.device, 'frame_time', None)
            if shown is not None and shown == named.shown:
                continue
            plates = self.field_plates_shown()
            for plate in plates + guard_missed(image, area=KIBO_START_AREA, known=plates):
                size = plate_scale(image, plate) or plate.scale
                if (math.dist(plate.icon, named.plate.icon) > KIBO_PLATE_PERSIST_PX
                        or not 1 / NAME_AGAIN_SIZE <= size / named.plate.scale <= NAME_AGAIN_SIZE):
                    continue
                text, why = plate_ordinary(image, plate)
                if why != 'special':
                    continue
                again = self.field_special_named(plate, text)
                if again.word or is_shiny_name(text):
                    return again
        return None

    def field_boss_named(self):
        self.follower_elite_out()

    def special_seen_first(self):
        # The second look may miss it, nothing is hit until it is over and no fight is started for a while. No plate
        # that is read ends that wait (ParticleFarm)
        self.control_release()
        self._field_kibo_at = self._field_special_at = time.time()

    def field_special_now(self):
        self.device.screenshot()
        if not self.is_special_here():
            return False
        logger.warning('A special kibo is near, no fight is started')
        return True

    def field_marker_clear(self):
        # The scan from the mount, and no sign since then
        return self.is_special_clear() and not self.field_marker_sign(self._special_clear[0])

    def field_marker_sign(self, since):
        return bool(self._special_hits) or self._special_sign_at > since or self.is_special_once_near()

    def field_clear(self):
        return self.special_clear_scan()
