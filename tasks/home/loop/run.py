"""
家园循环模式 at work (HomeLoop.Mode run). The plan is the one of the dry run, the hands are those of the chores: the
same lists, cards and drags as the other modes, nothing here reads a picture of its own.

The production buildings (HomeProduce), the kitchen (HomeCook), the mill (HomeMill) and the sale (Home) go by it, and no
order is left out as too much work. Farming and feeding stay with the mode the player has on.
"""
import math
import time
from collections import Counter

from alasio.logger import logger

from tasks.home.base import home_loop_leads
from tasks.home.cook import GUIDE_GOLD_DISHES
from tasks.home.keywords import HomeBuilding, HomeCooking, HomeProduct
from tasks.home.loop.catalog import base_key
from tasks.home.loop.day import item_name
from tasks.home.loop.notes import MILL, STATION_TASKS, HomeLoopNotes
from tasks.home.loop.plan import raw_goods
from tasks.home.loop.state import key_of
from tasks.home.mill import mill_recipes
from tasks.home.needs import needs_load, needs_ref, needs_save
from tasks.home.produce import material_keys
from tasks.home.sale import sale_goods


# A stack an open order wants some of goes only if it is worth this many of the order
ORDERS_WORTH = 4
# The best star of a crop or flour gets a row of its own if it fills this part of the batch, else the lowest is asked
ROW_PART = 4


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

    def loop_rows(self, batches, start):
        """
        Args:
            batches (list[tuple[Recipe, int]]): For the station whose panel is open
            start (callable): (recipe, amount) -> pieces started, None if the start is not confirmed

        Returns:
            int: Pieces started
        """
        started = 0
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
                        break
                    started += made
                    amount -= made
                    rows += 1
                else:
                    if rows and amount > 0:
                        # the batches after it may leave their rows
                        more.append((recipe, amount))
            batches = more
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
        for ident in (building for building, task in STATION_TASKS.items() if task == 'HomeCook'):
            station = self.loop_state.stations.get(ident)
            # an empty queue may have left food there
            done = station is not None and station.queue and not self.loop_left(ident)
            if not (done or ident in batches or ident in looks) or not self.cook_open(ident):
                finish += self.loop_left(ident)
                continue
            self.panel_collect()
            for dish in looks.get(ident, ()):
                if dish and self.cook_select(dish.cn) and (card := self.panel_card([m.amount for m in dish.materials])):
                    self.cook_card_seen(dish, card[1], self.panel_material_stars(len(card[1])))
            if ident in looks:
                # with these numbers the plan may cook them now
                batches = self.loop_batches('HomeCook') or batches
            started += self.loop_rows(batches.get(ident, ()), self.loop_dish)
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
        if dish is None or not self.cook_select(dish.cn) or self.panel_is_locked():
            return 0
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
        day, out = self.loop_doing, {}
        gold = {HomeCooking.find(dish).variants[0][1] for dish in GUIDE_GOLD_DISHES}
        for recipe in day.catalog.recipes.values():
            if (recipe.product in gold or recipe.output in day.plan.feed) and any(
                    item in day.blind for item, _ in recipe.materials):
                out.setdefault(recipe.building, []).append(_dish(recipe))
        return {building: dishes for building, dishes in out.items() if building in STATION_TASKS}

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
            self.loop_rows(batches[MILL], self.loop_flour)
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
    Sale
    """

    def loop_sale_goods(self):
        """
        Returns:
            dict[str, tuple[HomeSellPrice, bool]]: See tasks/home/sale.py sale_goods(): the handicrafts the day plan
                lets go, at the base price too if they will not see their day before the week ends or lie there for
                more than a week. Of the food only the gold dishes of the guide
        """
        day = self.loop_work()
        if day is None:
            return {}
        now, wanted = time.time(), self.loop_state.board_needs()
        out, shown = {}, {}
        for name, (price, _) in sale_goods(guide=True).items():
            key = base_key(key_of(price.item))
            rule = day.sales.get(key)
            # a stack goes as a whole, with what the orders on the board want of it
            if rule is not None and rule.marked_up >= ORDERS_WORTH * wanted.get(key, 0):
                # at the base price only if most of it may go
                usual = rule.usual * 2 > rule.marked_up
                out[name] = price, usual
                shown[price.cn] = f'{self.loop_state.expected(key, now)} {"at any price" if usual else "marked up"}'
        logger.attr('LoopSale', shown)
        return out


def _dish(recipe):
    """
    Returns:
        HomeCooking | None: The card of a recipe of the plan
    """
    return next((d for d in HomeCooking.all() if d.variants and d.variants[0][1] == recipe.product), None)


def _ref(key):
    table, _, ident = key.partition(':')
    return table, int(ident)
