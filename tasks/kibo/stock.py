"""
Shared starlink card stock and locked recipe cache: config/<config name>.cards.json.

Updated incrementally by the tasks that already visit the relevant screens:
- DataUpdate on page_bag sub-tab 1 (full bag scan of all 10 card items)
- HomeHatch on entering the hatch card chooser (updates the 5 white/green/blue cards)
- KiboCatch on opening the starlink card column or consuming a card
- HomeProduce on inspecting card counts or hitting locked recipes on 共鸣石台

Read by HomeProduce (`tasks/home/cards.py`) so card crafting stays accurate even before
visiting 共鸣石台, and so raw-material gather needs reflect what the player actually lacks.
"""
import functools
import time

from module.config.config_file import ConfigFile
from module.ocr.ocr import Digit
from tasks.item.icon import SCALE_BAG, ItemIcon, item_find
from tasks.item.keywords import Item
from tasks.kibo.card import FAMILIES, family_cards
from tasks.kibo.keywords import StarlinkCardKind

# Bag item grid area (same as tasks.combat.potion.BAG_GRID)
BAG_GRID_AREA = (100, 130, 900, 680)
# Re-check locked recipes after this many seconds (or earlier if HomeLevel increases)
LOCKED_RECIPE_TTL = 12 * 3600

ALL_CARD_KINDS = tuple(sorted(
    (c for c in StarlinkCardKind.instances.values() if c.item),
    key=lambda c: c.rarity_order,
))
ALL_CARD_ITEMS = tuple(c.item for c in ALL_CARD_KINDS)


@functools.lru_cache(maxsize=1)
def _card_icons():
    """Build ItemIcon matchers lazily so importing tasks.kibo.stock does no image I/O."""
    return tuple((card.item, ItemIcon(Item.find(card.item))) for card in ALL_CARD_KINDS)


def card_item_id(card_or_item):
    """
    Resolve an int item id, StarlinkCardKind, HomeProduct, or ('common_item', id[, n]) tuple to common_item id.
    """
    if isinstance(card_or_item, tuple) and len(card_or_item) >= 2:
        return int(card_or_item[1])
    output = getattr(card_or_item, 'output', None)
    if isinstance(output, tuple) and len(output) >= 2:
        return int(output[1])
    item = getattr(card_or_item, 'item', None)
    if item:
        return int(item)
    return int(card_or_item)


def scan_bag_cards(image):
    """
    Scan a page_bag (sub-tab 1 道具) screenshot for every starlink card icon and OCR its stack count.

    Args:
        image: Screenshot image (RGB/BGR array in 1280x720 coordinates)

    Returns:
        dict[int, int]: {common_item_id: count} for all 10 card items (absent cards map to 0)
    """
    icons = _card_icons()
    found = item_find(image, [icon for _, icon in icons], BAG_GRID_AREA, SCALE_BAG)
    icon_to_item = {icon: item_id for item_id, icon in icons}
    counts = {item_id: 0 for item_id, _ in icons}
    for icon, button in found.items():
        x1, y1, x2, y2 = button.area
        x, y = (x1 + x2) // 2, (y1 + y2) // 2
        count = Digit((x - 42, y + 40, x + 42, y + 61), name='CardCount').ocr_single_line(image)
        counts[icon_to_item[icon]] = max(count, 0)
    return counts


class CardStockRecord:
    """
    Persistent per-config cache of starlink card item counts and temporarily locked 共鸣石台 recipes.
    """

    def __init__(self, file, readonly=False):
        """
        Args:
            file (ConfigFile):
            readonly (bool): True on template config so nothing is read/written on disk
        """
        self.file = file
        self.readonly = readonly
        data = file.load() if (not readonly and file.exists()) else {}
        self.counts = {}
        for k, v in (data.get('counts') or {}).items():
            try:
                self.counts[int(k)] = max(int(v), 0)
            except (TypeError, ValueError):
                continue
        self.time = int(data.get('time', 0) or 0)
        self.bag_time = int(data.get('bag_time', 0) or 0)
        self.locked = {}
        for k, entry in (data.get('locked') or {}).items():
            try:
                rid = int(k)
                if isinstance(entry, dict):
                    self.locked[rid] = {
                        'home_level': int(entry.get('home_level', 0) or 0),
                        'time': int(entry.get('time', 0) or 0),
                    }
                else:
                    self.locked[rid] = {'home_level': int(entry or 0), 'time': self.time}
            except (TypeError, ValueError):
                continue

    @classmethod
    def for_config(cls, config, folder=None):
        """
        Args:
            config (Config | str): Config object or config name
            folder (str | None): Optional override directory for ConfigFile (mainly tests)
        """
        readonly = folder is None and bool(getattr(config, 'is_template_config', False))
        return cls(ConfigFile(config, 'cards', folder=folder), readonly=readonly)

    @property
    def known(self):
        return bool(self.counts) or self.bag_time > 0

    def has(self, card_or_item):
        return card_item_id(card_or_item) in self.counts

    def count(self, card_or_item, default=0):
        return self.counts.get(card_item_id(card_or_item), default)

    def stock_dict(self):
        """Return {('common_item', item_id): count} for every recorded card."""
        return {('common_item', item_id): count for item_id, count in self.counts.items()}

    def update_counts(self, mapping, full=False, now=None):
        """
        Update counts from a mapping of {card_or_item: count}.

        Args:
            mapping (dict):
            full (bool): True when from a full bag scan (absent cards become 0 and bag_time is updated)
            now (float | int | None): Timestamp override
        """
        ts = int(time.time() if now is None else now)
        if full:
            self.counts = {item_id: 0 for item_id in ALL_CARD_ITEMS}
            self.bag_time = ts
        for k, v in mapping.items():
            self.counts[card_item_id(k)] = max(int(v), 0)
        self.time = ts

    def set_card(self, card_or_item, count, now=None):
        ts = int(time.time() if now is None else now)
        self.counts[card_item_id(card_or_item)] = max(int(count), 0)
        self.time = ts

    def consume(self, card_or_item, delta=1, now=None):
        """Decrement a card count if it is already known in the cache."""
        ident = card_item_id(card_or_item)
        if ident not in self.counts:
            return
        self.counts[ident] = max(self.counts[ident] - max(int(delta), 0), 0)
        self.time = int(time.time() if now is None else now)

    def update_slots(self, slots, known_zero_before=True, known_zero_after=None, now=None):
        """
        Reconcile the live starlink picker column slots into per-card counts.

        In star-link mode, only cards with count > 0 appear, grouped weakest-first by colour.
        When a 2-card colour shows only 1 slot, its picture tells which one it is. Without that, any prior knowledge
        that the stronger card was the only owned card in that colour is preserved; otherwise the slot is attributed
        to the weaker card.

        Args:
            slots (list[CardSlot]): Visible slots in the star-link column, weakest first
            known_zero_before (bool): True if nothing can be scrolled off above `slots[0]`
            known_zero_after (bool | None): True if nothing can be truncated below `slots[-1]`;
                defaults to `known_zero_before`
            now (float | int | None): Timestamp override

        Returns:
            dict[int, StarlinkCardKind]: slot.index -> matched StarlinkCardKind
        """
        if not slots:
            return {}
        if known_zero_after is None:
            known_zero_after = known_zero_before
        visible_fam_idxs = [FAMILIES.index(s.family) for s in slots if s.family in FAMILIES]
        if not visible_fam_idxs:
            return {}
        min_idx = min(visible_fam_idxs)
        max_idx = max(visible_fam_idxs)
        ts = int(time.time() if now is None else now)
        slot_cards = {}
        for fam_idx, family in enumerate(FAMILIES):
            fam_cards = family_cards(family)
            fam_slots = [s for s in slots if s.family == family]
            if not fam_slots:
                if fam_idx < min_idx:
                    should_zero = known_zero_before
                elif fam_idx > max_idx:
                    should_zero = known_zero_after
                else:
                    # Strictly between two visible families in the sorted column: definitely 0
                    should_zero = True
                if should_zero:
                    for card in fam_cards:
                        self.counts[card.item] = 0
                continue
            if len(fam_slots) >= len(fam_cards):
                for card, slot in zip(fam_cards, fam_slots):
                    cnt = max(int(slot.count), 0)
                    # A card only appears in the Star-link column if owned (>= 1); ignore OCR read failures (0)
                    if cnt > 0:
                        self.counts[card.item] = cnt
                    slot_cards[slot.index] = card
            elif len(fam_cards) == 2 and len(fam_slots) == 1:
                weak, strong = fam_cards
                slot = fam_slots[0]
                at_top = slot is slots[0]
                at_bottom = slot is slots[-1]
                kind = getattr(slot, 'kind', None)
                if kind is weak or kind is strong:
                    # Told by its picture
                    chosen, other = (weak, strong) if kind is weak else (strong, weak)
                elif self.counts.get(strong.item, 0) > 0 and self.counts.get(weak.item, 0) == 0:
                    chosen, other = strong, weak
                elif at_top and not known_zero_before and (
                    self.counts.get(strong.item, 0) > 0 and self.counts.get(weak.item, 0) > 0
                ):
                    # Weak sibling scrolled off the top edge of a scrolled viewport
                    chosen, other = strong, weak
                else:
                    chosen, other = weak, strong
                cnt = max(int(slot.count), 0)
                if cnt > 0:
                    self.counts[chosen.item] = cnt
                can_zero_other = not (
                    (other is weak and at_top and not known_zero_before)
                    or (other is strong and at_bottom and not known_zero_after)
                )
                if can_zero_other:
                    self.counts[other.item] = 0
                slot_cards[slot.index] = chosen
        self.time = ts
        return slot_cards

    def mark_locked(self, recipe_id, home_level=0, now=None):
        ts = int(time.time() if now is None else now)
        self.locked[int(recipe_id)] = {'home_level': int(home_level), 'time': ts}

    def clear_locked(self, recipe_id):
        self.locked.pop(int(recipe_id), None)

    def is_locked(self, recipe_id, home_level=0, now=None, ttl=LOCKED_RECIPE_TTL):
        entry = self.locked.get(int(recipe_id))
        if not entry:
            return False
        if home_level > entry.get('home_level', 0):
            return False
        ts = time.time() if now is None else now
        return (ts - entry.get('time', 0)) < ttl

    def locked_recipes(self, home_level=0, now=None, ttl=LOCKED_RECIPE_TTL):
        ts = time.time() if now is None else now
        return {rid for rid in self.locked if self.is_locked(rid, home_level=home_level, now=ts, ttl=ttl)}

    def save(self):
        if self.readonly:
            return
        self.file.save({
            'time': self.time,
            'bag_time': self.bag_time,
            'counts': {str(k): v for k, v in sorted(self.counts.items())},
            'locked': {str(k): v for k, v in sorted(self.locked.items())},
        })
