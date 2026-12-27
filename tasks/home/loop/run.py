"""
家园循环模式 at work (HomeLoop.Mode run). The plan is the one of the dry run, the hands are those of the chores: the
same lists, cards and drags as the other modes, nothing here reads a picture of its own.

The production buildings (HomeProduce), the kitchen (HomeCook), the mill (HomeMill) and the sale (Home) go by it, and no
order is left out as too much work. Farming stays with the mode the player has on; so does feeding, but the table is
kept fuller: see feed_target(). With HomeLoop.Foods auto the plan picks the food, its cards are opened for the
ingredients nobody read, and the farm sows what it takes beside the crops of the guide. With HomeLoop.Ranch exchange the
kibo APC put on the ranch make way for idle ones the plan has more use for.
"""
import math
import time
from collections import Counter

from alasio.logger import logger

from module.base.server_day import server_day
from tasks.home.base import home_arg, home_hours, home_loop_leads, known_player_level
from tasks.home.cook import GUIDE_GOLD_DISHES
from tasks.home.farm import GUIDE_CROPS
from tasks.home.feed import food_options
from tasks.home.keywords import HomeBuilding, HomeCooking, HomeProduct, HomeSeed
from tasks.home.loop.catalog import base_key, seed_crops
from tasks.home.loop.daily import HomeDaily
from tasks.home.loop.day import item_name
from tasks.home.loop.economy import PLOT_USE, SaleRule
from tasks.home.loop.gather import ranch_swaps
from tasks.home.loop.notes import MILL, STATION_TASKS, HomeLoopNotes
from tasks.home.loop.plan import raw_goods
from tasks.home.loop.state import key_of
from tasks.home.mill import mill_recipes
from tasks.home.needs import needs_load, needs_ref, needs_save
from tasks.home.produce import material_keys
from tasks.home.ranch import RanchRecord, mine_on_ranch, ranch_protected, ranch_removable, species_products
from tasks.home.sale import guide_dishes, sale_goods
from tasks.kibo.keywords import KiboSpecies


# A stack an open order wants some of goes only if it is worth this many of the order
ORDERS_WORTH = 4
# The best star of a crop or flour gets a row of its own if it fills this part of the batch, else the lowest is asked
ROW_PART = 4
# The table is filled up when less than this part of it is left. What lies on it is not lost, and an empty one costs
# every station two fifths of its pace
TABLE_PART = .75
# Food for so many hours is worth a visit of its own when the table does not last
FOOD_VISIT = 2
# Cards of food opened on a visit for their ingredients alone, about 5 s each
LOOKS = 4
# Seconds until such a number is read again: of any ingredient, and of one the food of the plan lacks
LOOK_AGE, LOOK_SHORT = 7 * 86400, 8 * 3600
# The mill or the kitchen is called if what it could start is worth so many hours of the whole plan, a visit takes one
# to two minutes
CALL_HOURS = 1
# Seconds until the ranch is looked through again for exchanges, the 20 boxes take 100 s
RANCH_AGE = 7 * 86400


class HomeLoopRun(HomeLoopNotes):
    # Raw goods HomeProduce keeps (MaterialReserve) and what the orders, the forge and the cards take, of this visit
    loop_reserves = {}
    # LoopDay of the batches of this visit, and what they took so far: key -> amount
    loop_doing = None
    loop_spent = {}
    # If the station has a row to spare for a few pieces of a better star
    loop_room = False

    def loop_leads(self):
        """
        Returns:
            bool: If the loop does the work of this visit itself
        """
        return self.loop_state is not None and home_loop_leads(self.config)

    def loop_begin(self):
        super().loop_begin()
        self.loop_reserves = {}
        self.loop_doing = None
        self.loop_spent = Counter()

    def loop_kept(self):
        kept = super().loop_kept()
        for key, amount in self.loop_reserves.items():
            kept[key] = kept.get(key, 0) + amount
        return kept

    def loop_call(self, task, day, now):
        """
        The mill, the pot and the kitchen have tasks of their own, and those come back at the pace of Home if nothing
        works: live 12-26 the mill was free from 09:40 to 14:26 with 185 红茄酱 to make since 10:55, and the kitchen
        had no sauce until then. The home is open at the end of any of its tasks, no start of the game is needed.
        Twice in the pace at most, whatever goes wrong there.
        """
        if not self.loop_leads():
            return
        worth = Counter()
        for key, amount in day.start:
            recipe = day.catalog.recipes[key]
            if (other := STATION_TASKS.get(recipe.building)) and other != task:
                worth[other] += day.plan.worth.get(recipe.output, 0) * recipe.yields * amount
        for other, coins in worth.items():
            if coins <= day.plan.coins / 24 * CALL_HOURS:
                continue
            if now - self.loop_state.called.get(other, 0) < home_hours(self.config) * 3600 / 2:
                continue
            logger.info(f'[LoopCall] {other} could start {coins:.0f} coins of the plan')
            if self.config.task_call(other, force_call=False):
                self.loop_state.called[other] = now

    def loop_work(self):
        """
        Returns:
            LoopDay | None: What to do on this visit, None if the plan failed: the chores go on without it
        """
        try:
            self.loop_records()
            return self.loop_today()
        except Exception as e:
            logger.exception(e)
            logger.error('Bug: the plan of the home loop failed, it starts and sells nothing on this visit')
            return None

    """
    Production
    """

    def produce_rest(self, reserves, reserve):
        finish = super().produce_rest(reserves, reserve)
        if not self.loop_leads():
            return finish
        self.loop_reserves = dict.fromkeys(raw_goods(), reserve)
        for ref, amount in reserves.items():
            self.loop_reserves[key_of(ref)] = self.loop_reserves.get(key_of(ref), 0) + amount
        day = self.loop_work()
        if day is None:
            return finish
        batches = {}
        for key, amount in day.start:
            recipe = day.catalog.recipes[key]
            # the kitchen and the mill have tasks of their own, 木炭 of another wood is not told apart by the hands
            if recipe.building not in STATION_TASKS and '#' not in key:
                batches.setdefault(recipe.building, []).append((HomeProduct.find(recipe.product), amount))
        if not batches:
            return finish
        logger.hr('Loop production', level=1)
        self.building_list_open()
        slots = self.building_layout().slots_of
        for ident in sorted(batches, key=lambda b: (slots(b) or [99])[0]):
            building = HomeBuilding.find(ident)
            tile = self.building_goto(building) or self.building_find(building)
            if tile is None:
                logger.warning(f'{building.cn} is not in the building list')
                continue
            finish += self.loop_timed(f'station:{ident}',
                                      lambda b=building, t=tile, n=batches[ident]: self.loop_fill(b, t, n))
        return finish

    def loop_fill(self, building, tile, batches):
        """
        Fill the free rows of a building.

        Args:
            building (HomeBuilding):
            tile (ClickButton): Of it, in view
            batches (list[tuple[HomeProduct, int]]): The most wanted first

        Returns:
            list[int]: Seconds until each working row is done

        Pages:
            in: page_home_building
            out: page_home_building
        """
        from tasks.base.page import page_home_building
        kept = {_ref(key): amount for key, amount in self.loop_kept().items()}
        self.loop_station = building.id
        try:
            self.produce_open_tile(building, tile)
            # the queue as it is now goes into the record before anything is added to it
            finish = self.panel_finish_times()
            started = 0
            for recipe, amount in batches:
                if not self.panel_idle_rows():
                    break
                made, _, goods = self.produce_recipe(building, recipe, None, 0, reserves=kept, guide=True,
                                                     amount=amount)
                if made is None:
                    # not confirmed: no second tap on a start that may have gone through
                    break
                started += made
                if made:
                    logger.attr('LoopBatch', f'{made} {recipe.cn}: ' + ', '.join(
                        f'{item_name(key_of(ref))} {owned} - {need * made}, keeps {kept.get(ref, 0)}'
                        for ref, (owned, need) in zip(material_keys(recipe, goods), goods)))
            self.produce_made += started
            if started:
                self.device.screenshot()
                finish = self.panel_finish_times()
        finally:
            self.loop_station = 0
        self.ui_goto(page_home_building)
        return finish

    """
    Kitchen, pot and mill
    """

    def loop_batches(self, task):
        """
        Args:
            task (str): Of its stations, STATION_TASKS

        Returns:
            dict[int, list[tuple[Recipe, int]]] | None: HomeBuilding id -> what to start there, the most wanted first.
                None if the loop does not lead, its plan failed or knows nothing to make: the mode the player has on
                does the work
        """
        if not self.loop_leads():
            return None
        # what the forge and the buildings to place take
        self.loop_reserves = {key_of(ref): amount for ref, amount in needs_load(self.config, 'reserve').items()}
        day = self.loop_work()
        if day is None or not day.plan.rate:
            return None
        self.loop_doing, self.loop_spent = day, Counter()
        out = {}
        for key, amount in day.start:
            recipe = day.catalog.recipes[key]
            if STATION_TASKS.get(recipe.building) == task:
                out.setdefault(recipe.building, []).append((recipe, amount))
        logger.attr('LoopBatches', {HomeBuilding.find(b).cn: [(day.names[r.key], n) for r, n in rows]
                                    for b, rows in out.items()})
        return out

    def loop_rows(self, batches, start, task=''):
        """
        Args:
            batches (list[tuple[Recipe, int]]): For the station whose panel is open
            start (callable): (recipe, amount) -> pieces started, None if the start is not confirmed
            task (str): Of the station. The plan has a batch for each free row: if one cannot be started, it is asked
                once more, without that one (live 12-26: three of four batches were none, and the pot stood still with
                50 红萝排骨汤 next in line)

        Returns:
            int: Pieces started
        """
        started, refused = 0, False
        while batches:
            more = []
            for at, (recipe, amount) in enumerate(batches):
                # a row holds one star of each ingredient; every batch gets one before any but the food gets a second
                rest, rows = len(batches) - at - 1, 0
                kept = 0 if recipe.output in self.loop_doing.plan.feed else rest
                while amount > 0 and (idle := self.panel_idle_rows()) > (kept if rows else 0):
                    self.loop_room = idle > rest + 1
                    made = start(recipe, amount)
                    if made is None:
                        # no second tap on a start that may have gone through
                        return started
                    if not made:
                        if not rows:
                            self.loop_refused.add(recipe.key)
                            refused = True
                        break
                    started += made
                    amount -= made
                    rows += 1
                else:
                    if rows and amount > 0:
                        # the batches after it may leave their rows
                        more.append((recipe, amount))
            batches = more
            if not batches and refused and task and self.panel_idle_rows():
                batches = (self.loop_batches(task) or {}).get(self.loop_station, ())
                task = ''
        return started

    def loop_spare(self, item, owned, reserve):
        """
        Args:
            item (int): Of any star
            owned (int): Of the star the card shows
            reserve (int): The player's

        Returns:
            int: What a batch may take of this star. The other stars count for what is kept
        """
        key = base_key(f'common_item:{item}')
        kept = reserve + self.loop_kept().get(key, 0) + sum(needs.get(key, 0) for _, needs, _ in self.loop_doing.orders)
        others = max(self.loop_doing.stock.get(key, 0) - self.loop_spent[key] - owned, 0)
        return owned - max(kept - others, 0)

    def loop_took(self, name, amount, materials):
        """
        Args:
            name (str): Of the product, with its star
            amount (int): Started
            materials (list[tuple[int, int, int]]): (item, owned, needed of one piece)
        """
        for item, _, need in materials:
            self.loop_spent[base_key(f'common_item:{item}')] += need * amount
        logger.attr('LoopBatch', f'{amount} {name}: ' + ', '.join(
            f'{item_name(f"common_item:{item}")} {owned} - {need * amount}' for item, owned, need in materials))

    def loop_left(self, building):
        """
        Returns:
            list[int]: Seconds until the queue of a station is done as the record has it, [] if it is
        """
        station = self.loop_state.stations.get(building)
        left = int(station.until - time.time()) if station is not None else 0
        return [left] if left > 0 else []

    def cook_spare(self, material, owned):
        if self.loop_doing is None:
            return super().cook_spare(material, owned)
        return self.loop_spare(material.items[0], owned, self.config.HomeCook.MaterialReserve)

    def loop_cook(self, batches):
        """
        Cook what the plan wants: the food of the table, and dishes for the sale.

        Args:
            batches (dict): loop_batches()

        Returns:
            tuple[int, list[int]]: Food started, seconds the working rows need
        """
        logger.hr('Loop cooking', level=1)
        started, finish = 0, []
        looks = self.loop_looks()
        # a look changes the plan of both stations: first the one it is in
        kitchens = [building for building, task in STATION_TASKS.items() if task == 'HomeCook']
        for ident in sorted(kitchens, key=lambda b: b not in looks):
            station = self.loop_state.stations.get(ident)
            # an empty queue may have left food there
            done = station is not None and station.queue and not self.loop_left(ident)
            if not (done or ident in batches or ident in looks) or not self.cook_open(ident):
                finish += self.loop_left(ident)
                continue
            self.panel_collect()
            for dish in looks.get(ident, ()):
                if dish is not None:
                    self.loop_state.looks[str(dish.id)] = int(time.time())
                if dish and self.cook_select(dish.cn) and (card := self.panel_card([m.amount for m in dish.materials])):
                    self.cook_card_seen(dish, card[1], self.panel_material_stars(len(card[1])))
            if ident in looks:
                # with these numbers the plan may cook them now
                batches = self.loop_batches('HomeCook') or batches
            started += self.loop_rows(batches.get(ident, ()), self.loop_dish, task='HomeCook')
            # when the whole queue is done: the next visit is no matter of the first small rows
            self.panel_finish_times()
            finish += self.loop_left(ident)
        needs_save(self.config, 'cook', {}, crops=self.loop_crops())
        return started, finish

    def loop_crops(self):
        """
        Returns:
            dict[tuple[str, int], int]: Crops a day of the plan takes and the bag lacks: the farm of a player without
                the guide mode sows them, that mode goes by its own seed plan
        """
        day, need = self.loop_doing, Counter()
        for key, amount in day.plan.rate.items():
            for item, each in day.catalog.recipes[key].materials:
                if item in day.catalog.crops:
                    need[item] += each * amount
        # a number nobody read is no shortage
        return {needs_ref(item): math.ceil(short) for item, amount in need.items()
                if item not in day.blind and (short := amount - day.stock.get(item, 0)) > 0}

    def loop_dish(self, recipe, amount):
        """
        A row of a dish: food of the lowest star, 100 satiety is the most a piece gives, for the sale of the best. The
        star of a dish is the average of its ingredients, the rest is the chance of the next one, and every star is
        worth more than the one before: the best go together, and what is left of them comes first, the game shows no
        other star until they are gone.

        Returns:
            int | None: Dishes started, None if the start is not confirmed

        Pages:
            in: page_home_cook of the station
        """
        dish = _dish(recipe)
        if dish is None:
            return 0
        if not self.cook_select(dish.cn) or self.panel_is_locked():
            # some are learned from an item, the level does not tell: 红茄烘蛋 was looked for 30 to 40 s on each visit.
            # What was cooked this week is learned, the list was misread
            if recipe.key not in HomeDaily(self.config).measured(int(time.time()))[0]:
                self.loop_state.note_locked(recipe.key)
            return 0
        self.loop_state.locked.pop(recipe.key, None)
        if recipe.output in self.loop_doing.plan.feed:
            tries = ((False, 1),)
        else:
            tries = ((True, 1 if self.loop_room else math.ceil(amount / ROW_PART)), (False, 1), (True, 1))
        for high, least in tries:
            made = self.cook_guide_card(dish, high=high, amount=amount, least=least)
            if made is None:
                return None
            if made:
                self.loop_batch(self.loop_station, recipe.product, made, dish.time)
                self.loop_took(dish.cn, made, self.loop_seen)
                return made
        return 0

    def loop_looks(self):
        """
        Returns:
            dict[int, list[HomeCooking]]: HomeBuilding id -> the gold dishes and the food of the table with an
                ingredient nobody read: 新鲜的兽肉, 糖心包菜 and 金麦 are in no other card, and without their numbers
                the plan never cooks the dish
        """
        day, out, now = self.loop_doing, {}, time.time()
        gold = {HomeCooking.find(dish).variants[0][1] for dish in GUIDE_GOLD_DISHES}
        for recipe in day.catalog.recipes.values():
            if (recipe.product in gold or recipe.output in day.plan.feed) and any(
                    item in day.blind for item, _ in recipe.materials):
                dish = _dish(recipe)
                # a card that could not be read is not opened again on every visit
                if now - self.loop_state.looks.get(str(dish.id), 0) > LOOK_SHORT:
                    out.setdefault(recipe.building, []).append(dish)
        for recipe in self.loop_food_looks():
            if (dish := _dish(recipe)) not in out.setdefault(recipe.building, []):
                out[recipe.building].append(dish)
        return {building: dishes for building, dishes in out.items() if building in STATION_TASKS}

    def loop_food_looks(self):
        """
        The plan takes an ingredient nobody read for none at all, so it would never pick its food: only the cards of
        food show 醇厚的奶 or 新鲜的禽肉. What the farm sowed for a food of the plan is on no other card either, and a
        count in doubt is none until a second read.

        Returns:
            list[Recipe]: Food whose cards show the most of what was not read for LOOK_AGE, or was lacked or in doubt
                LOOK_SHORT ago
        """
        if not self.loop_picks_food():
            return []
        day, state, now = self.loop_doing, self.loop_state, time.time()
        read, doubts = Counter(), set()
        for key, count in state.counts.items():
            read[base_key(key)] = max(read[base_key(key)], count.time)
            if count.doubt is not None:
                doubts.add(base_key(key))
        made = {recipe.output for recipe in day.catalog.recipes.values()}
        cards = []
        for recipe in day.catalog.recipes.values():
            if recipe.output not in day.catalog.foods or (dish := _dish(recipe)) is None:
                continue
            looked, fed = now - state.looks.get(str(dish.id), 0), day.plan.feed.get(recipe.output, 0)
            items = {item for item, each in recipe.materials if item not in made and (
                min(looked, now - read[item]) > LOOK_AGE
                or min(looked, now - read[item]) > LOOK_SHORT and (
                    item in doubts and item in day.blind or day.stock.get(item, 0) < fed * each))}
            cards.append((items, recipe))
        out = []
        while len(out) < LOOKS and cards:
            items, recipe = max(cards, key=lambda card: len(card[0]))
            if not items:
                break
            out.append(recipe)
            cards = [(rest - items, other) for rest, other in cards if other is not recipe]
        return out

    def feed_allowed_foods(self):
        foods = super().feed_allowed_foods()
        if not self.loop_leads() or not self.loop_picks_food():
            return foods
        # the plan is the one of the last visit, the player may have picked its dish as theirs since
        wanted = set(self.loop_state.day_plan.get('feed') or {}) - self.loop_no_food()
        return foods + [food for food in food_options()
                        if food not in foods and base_key(f'common_item:{food.id}') in wanted]

    def farm_extra_crops(self):
        """
        Returns:
            dict[int, int]: Crop id -> seeds the plan still wants today for the food it picks, as many as grow on the
                plots the crops of the guide and what was sown today leave free. 0 for every other crop but the guide's
        """
        if not self.loop_leads() or not self.loop_picks_food():
            return {}
        today = server_day()
        sown = self.loop_state.sown.get(today) or {}
        without = self.loop_state.seedless.get(today) or ()
        wanted = self.loop_state.day_plan.get('seeds') or {}
        crops = {HomeSeed.find(crop.seed).crop_id: (key, crop)
                 for key, crop in seed_crops(known_player_level(self.config, default=0)).items()}
        room = self.loop_plots() * 24 * PLOT_USE - sum(
            (crop.seeds if ident in GUIDE_CROPS else sown.get(str(ident), 0)) * crop.hours
            for ident, (_, crop) in crops.items())
        out = {}
        for ident, (key, crop) in crops.items():
            if ident not in GUIDE_CROPS:
                more = min(wanted.get(key, 0) - sown.get(str(ident), 0), int(room / crop.hours))
                out[ident] = max(more, 0) if ident not in without else 0
                room -= out[ident] * crop.hours
        return out

    def farm_sown(self, seed, amount):
        super().farm_sown(seed, amount)
        if self.loop_state is not None and amount:
            sown = self.loop_state.sown.get(server_day()) or {}
            sown[str(seed.crop_id)] = sown.get(str(seed.crop_id), 0) + amount
            self.loop_state.sown = {server_day(): sown}
            # at once: a visit that breaks off later would sow them again
            self.loop_state.save()

    def farm_seedless(self, crops):
        super().farm_seedless(crops)
        if self.loop_state is not None:
            today = server_day()
            self.loop_state.seedless = {today: sorted({*self.loop_state.seedless.get(today, ()), *crops})}

    def feed_target(self):
        target = super().feed_target()
        if not self.loop_leads():
            return target
        target = max(target, int(self.loop_state.table_max * TABLE_PART))
        logger.attr('LoopFeedTarget', target)
        return target

    def food_out(self, foods):
        super().food_out(foods)
        if self.loop_doing is not None:
            # this visit emptied the pot before it fed
            for food in foods:
                self.loop_state.note_count(f'common_item:{food.id}', 0)

    def table_hours(self):
        if self.loop_doing is None or self.loop_planned is None:
            return super().table_hours()
        return self.loop_planned.lasts

    def food_ready(self):
        day = self.loop_planned
        if self.loop_doing is None or day is None or day.coming * day.hours <= day.use * FOOD_VISIT:
            return super().food_ready()
        return day.ready

    def loop_food_left(self):
        """
        Returns:
            bool: False if no food for the table was in the bag at the last look and none was cooking before this
                visit: a look at the whole strip for nothing is 17 s. The Home task looks all the same
        """
        if not self.loop_leads() or self.loop_doing is None or not (foods := self.feed_allowed_foods()):
            return True
        begun, recipes = Counter(), self.loop_doing.catalog.recipes
        for key, amount in self.loop_begun:
            if key in recipes:
                begun[recipes[key].output] += amount
        state = self.loop_state
        return any(state.count(key) != 0 or state.pending.get(key, 0) > begun[key]
                   for key in (f'common_item:{food.id}' for food in foods))

    def loop_mill(self, batches):
        """
        Grind what the plan wants.

        Args:
            batches (dict): loop_batches()

        Returns:
            list[int] | None: Seconds until the queue is done, None if the homestead has no mill
        """
        logger.hr('Loop milling', level=1)
        self.mill_started, self.mill_more = [], False
        needs_save(self.config, 'mill', {})
        if MILL in batches:
            if not self.mill_open():
                return None
            self.loop_rows(batches[MILL], self.loop_flour, task='HomeMill')
            self.device.screenshot()
            self.panel_finish_times()
        return self.loop_left(MILL)

    def loop_flour(self, recipe, amount):
        """
        A row of a flour, of the best star that fills its part of the row, or of what is left of it if that can wait.

        Returns:
            int | None: Flours started, None if the start is not confirmed

        Pages:
            in: page_home_produce of the mill
        """
        flour = next((r for r in mill_recipes() if f'common_item:{r.outputs[0]}' == recipe.output), None)
        if flour is None:
            return 0
        best, most, day = None, 0, self.loop_doing
        # the flour in the bag lasts for two visits, a row of the next one is only there on the one after: the better
        # crops first, a few of them are a row
        used = day.plan.rate.get(recipe.key, 0) * recipe.amount
        small = self.loop_room or 0 < used * day.hours * 2 <= day.stock.get(recipe.output, 0) * 24
        for high in (True, False):
            card = self.mill_card(flour, guide=True, high=high, plain=True)
            if card is None:
                continue
            can = min(amount, recipe.limit,
                      self.loop_spare(card.crop, card.owned, self.config.HomeMill.CropReserve) // card.need)
            if can > most:
                best, most = card, can
            if card.quality == 1 or can * ROW_PART >= amount or small and can > 0:
                break
        if best is None:
            return 0
        if best is not card:
            live = self.mill_card(flour, guide=True, high=best.high, plain=True)
            if live is None or (live.quality, live.owned) != (best.quality, best.owned):
                return 0
        if not self.panel_set_quantity(most):
            return 0
        if not self.panel_start(retry=False):
            return None
        self.mill_started.append((best, most))
        self.loop_state.note_used(f'common_item:{best.crop}', best.need * most)
        self.loop_batch(MILL, recipe.product, most, flour.time)
        self.loop_took(f'Q{best.quality} {flour.cn}', most, [(best.crop, best.owned, best.need)])
        return most

    """
    Ranch
    """

    def loop_swaps(self):
        """
        Returns:
            bool: If the loop exchanges kibo on the ranch (HomeLoop.Ranch). HomeRanch.Replace empty_only, chosen by
                name, forbids it for every mode
        """
        return (self.loop_leads() and home_arg(self.config, 'HomeLoop', 'Ranch', 'keep') == 'exchange'
                and self.config.HomeRanch.Replace != 'empty_only')

    def ranch_policy(self):
        # the chore only fills free places, with exchanges of its own the two would undo each other's
        return 'empty_only' if self.loop_swaps() else super().ranch_policy()

    def ranch(self):
        added = super().ranch()
        if self.loop_swaps() and time.time() - self.loop_state.ranch_time >= RANCH_AGE:
            added += self.loop_ranch()
        return added

    def loop_ranch(self):
        """
        Exchange kibo APC put on the ranch for idle ones that bring more coins, see ranch_swaps(). The boxes are only
        looked through if the species of the codex have one. A place that stays free is filled by the chore of the
        next day.

        Returns:
            int: Kibo put on the ranch

        Pages:
            in: Any
            out: page_home_ranch_manage if the boxes were looked through, else unchanged
        """
        day, record = self.loop_work(), RanchRecord(self.config)
        if day is None or day.home is None:
            return 0
        self.loop_state.ranch_time = int(time.time())
        # at once: a visit that gets stuck here would come back to it each time, and never reach the farm and the orders
        self.loop_state.save()
        # what the characters, the homestead and the open orders lack
        wanted = {f'{table}:{item}' for table, item in self.ranch_wants(orders=False)}
        wanted |= {key for key, amount in self.loop_state.board_needs().items() if amount > day.stock.get(key, 0)}

        def swaps(ranch, leaves, comes):
            pairs, coins = ranch_swaps(day.home, day.catalog, ranch, leaves, comes, wanted=wanted)
            logger.attr('LoopRanchSwaps', f'{[(_kibo(a), _kibo(b)) for a, b in pairs]}, {coins:.0f} coins a day more')
            return pairs

        # with one of every species the codex has: the kinds it would take, and the next best if none of those is idle
        kinds = {species: frozenset(goods) for species, goods in species_products().items()}
        wants = set()
        for _ in range(2):
            wants |= {kinds[species] for _, species in swaps(record.mine, record.mine, [
                species for species, kind in kinds.items() if species in self.ranch_codex() and kind not in wants])}
        if not wants:
            return 0
        useful = {species for species, kind in kinds.items() if kind in wants}
        self.ranch_open()
        ranch, idle = self.ranch_scan(useful)
        logger.attr('Ranch', sorted(kibo.name for kibo in ranch))
        record.mine = mine_on_ranch(record.mine, ranch)
        leaves = ranch_removable(ranch, 'mine_only', record.mine, ranch_protected(self.config.HomeRanch.Protected))
        off, on = [], []
        for pair in swaps(*[[kibo.species for kibo in part] for part in (ranch, leaves, idle)]):
            for species, part, out in zip(pair, (leaves, idle), (off, on)):
                out.append(next(kibo for kibo in part if kibo.species == species))
                part.remove(out[-1])
        added = self.ranch_exchange(off, on, record, lambda species: species is not None and species.id in useful)
        record.save(self.ranch_wanted)
        logger.attr('LoopRanchAdded', added)
        return added

    """
    Sale
    """

    def loop_surplus_due(self):
        """
        Returns:
            bool: If the stock list is read to its end for the goods only for sale (Home.SellSurplus). No record counts
                them, and a visit to the page is 45 s: with the loop once a game day, again if it was cut short
        """
        return not self.loop_leads() or self.loop_state.surplus_day != server_day()

    def sell_guide_goods(self, guide=True, surplus=False, goods=None):
        # The plan counts the goods where it reads them: all of them on the first visit of a game day
        whole = bool(goods) and self.loop_state is not None and self.loop_state.sale_day != server_day()
        total = super().sell_guide_goods(guide=guide, surplus=surplus, goods=goods, whole=whole)
        if self.sale_list_read and self.loop_state is not None:
            if surplus:
                self.loop_state.surplus_day = server_day()
            if whole:
                self.loop_state.sale_day = server_day()
        return total

    def loop_sale_goods(self):
        """
        Returns:
            dict[str, tuple[HomeSellPrice, bool]]: See tasks/home/sale.py sale_goods(): the handicrafts the day plan
                lets go, at the base price too if they waited long enough for a 行情 or the next week has no room for
                them. Of the food only the gold dishes of the guide the player does not keep (loop_own_food()). A dish
                nobody counted goes marked up, and the walk through the list counts it
        """
        day = self.loop_work()
        if day is None:
            return {}
        now, wanted = time.time(), self.loop_state.board_needs()
        out, shown = {}, {}
        for name, (price, _) in sale_goods(guide=True).items():
            key = base_key(key_of(price.item))
            rule = day.sales.get(key)
            if price.item in guide_dishes() and key not in day.stock and day.catalog.sold(key):
                rule = SaleRule(1, 0)
            # a stack goes as a whole, with what the orders on the board want of it
            if rule is not None and rule.marked_up >= ORDERS_WORTH * wanted.get(key, 0):
                # at the base price only if most of it may go
                usual = rule.usual * 2 > rule.marked_up
                out[name] = price, usual
                way = f'at any price: {rule.why}' if usual else 'marked up'
                shown[price.cn] = f'{self.loop_state.expected(key_of(price.item), now)} {way}'
        logger.attr('LoopSale', shown)
        return out


def _dish(recipe):
    """
    Returns:
        HomeCooking | None: The card of a recipe of the plan
    """
    return next((d for d in HomeCooking.all() if d.variants and d.variants[0][1] == recipe.product), None)


def _kibo(species):
    return KiboSpecies.find(species).cn


def _ref(key):
    table, _, ident = key.partition(':')
    return table, int(ident)
