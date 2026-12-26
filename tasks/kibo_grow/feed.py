"""
What KiboGrow and its 潜能训练 read alike: the kibo on 奇波喂食, the tip of a material, a kibo of 奇波小屋 by its score.
"""
from alasio.base.timer import Timer
from alasio.logger import logger

from assets.kibo_grow.asset import ITEM_TIP
from module.base.button import ClickButton
from module.base.words import variants
from module.ocr.ocr import Digit, Ocr
from tasks.grow.kibo import OCR_FEED_LEVEL, GrowKibo

from .plan import species_by_name

# 奇波喂食: name and score of the kibo
OCR_FEED_NAME = Ocr((898, 104, 1030, 136), name='OCR_FEED_NAME')
OCR_FEED_SCORE = Digit((942, 142, 1002, 164), name='OCR_FEED_SCORE')
# Item tip: 拥有数量 and its title (尤尼)
OCR_TIP_COUNT = Digit((164, 207, 320, 229), name='OCR_TIP_COUNT')
OCR_TIP_NAME = Ocr((524, 212, 760, 246), name='OCR_TIP_NAME')
TIP_CLOSE = ClickButton((1138, 186, 1174, 222), name='TIP_CLOSE')
# 奇波小屋: the selected kibo's name
OCR_BOX_NAME = Ocr((840, 102, 1010, 128), name='OCR_BOX_NAME')
# Box grid 6 x 5, the score under each kibo
BOX_COLUMNS = tuple(125 + round(104.4 * i) for i in range(6))
BOX_ROWS = tuple(154 + round(110.75 * i) for i in range(5))
BOX_SCORES = tuple(Digit((x - 12, y - 11, x + 38, y + 11), name='OCR_BOX_SCORE') for y in BOX_ROWS for x in BOX_COLUMNS)


def cjk(text):
    """Text of a label without the icons OCR reads around it: CJK, the kana of a JP name and the dot of 好胜·优良."""
    for dot in '.・-—一':
        if dot != '一':
            text = (text or '').replace(dot, '·')
    return ''.join(c for c in (text or '') if '一' <= c <= '鿿' or '぀' <= c <= 'ヿ' or c == '·')


class KiboFeed(GrowKibo):
    def feed_kibo_read(self):
        """
        Returns:
            tuple[KiboSpecies | None, int, int]: The kibo (species by its name), level, score

        Pages:
            in: 奇波喂食
        """
        last, stable = None, Timer(0.6, count=2).start()
        species, level, score = None, 0, 0
        for _ in self.loop(timeout=8):
            species, level, score = now = self.feed_kibo_parse()
            if now != last:
                last = now
                stable.reset()
                continue
            if species is not None and stable.reached():
                break
        logger.attr('Kibo', f'{species.cn if species else None} Lv{level} score {score}')
        return species, level, score

    def feed_kibo_parse(self):
        """
        Returns:
            tuple[KiboSpecies | None, int, int]: The kibo on the current screenshot, level, score
        """
        image = self.device.image
        species = species_by_name(cjk(OCR_FEED_NAME.ocr_single_line(image)))
        return species, OCR_FEED_LEVEL.ocr_single_line(image), OCR_FEED_SCORE.ocr_single_line(image)

    def tip_parse(self, name):
        """
        Returns:
            int: Owned count of the item tip on the current screenshot, 0 if it is not `name` or not read
        """
        image = self.device.image
        if cjk(OCR_TIP_NAME.ocr_single_line(image)) not in variants(name):
            return 0
        return OCR_TIP_COUNT.ocr_single_line(image)

    def tip_count(self, button, name):
        """
        Owned count of the material behind `button`, from its item tip, if the tip is `name`.

        Returns:
            int: 0 if it is another item or not read
        """
        count, looks, done = 0, [], False
        # A tap between two icons opens nothing
        for _ in self.loop(timeout=6):
            if self.appear(ITEM_TIP):
                if not done:
                    looks.append(self.tip_parse(name))
                    # The tip fades in: what two looks in a row say
                    if looks[-2:] == [looks[-1]] * 2:
                        count = looks[-1]
                    elif len(looks) < 6:
                        continue
                    done = True
                self.click_interval(TIP_CLOSE, interval=2)
                continue
            if done:
                break
            self.click_interval(button, interval=3)
        return count

    def box_select(self, species, score):
        """
        Select the kibo of `score` (its score under the sprite) in the box on show and check its name.

        Returns:
            bool: If selected
        """
        image = self.device.image
        for index, ocr in enumerate(BOX_SCORES):
            if ocr.ocr_single_line(image) != score:
                continue
            x, y = BOX_COLUMNS[index % 6], BOX_ROWS[index // 6] - 40
            button = ClickButton((x - 30, y - 30, x + 30, y + 30), name=f'BOX_CELL_{index}')
            for _ in self.loop(timeout=10):
                if species_by_name(cjk(OCR_BOX_NAME.ocr_single_line(self.device.image))) == species:
                    return True
                self.click_interval(button, interval=2)
        logger.warning(f'No kibo of score {score} in the box')
        return False
