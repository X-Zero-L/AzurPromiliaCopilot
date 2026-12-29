# 游戏数据（关键字）

APC 的关卡名、任务名、道具名、地图与传送点、图标模板来自游戏自身的配置表，做法同 SRC 的 `keyword_extract`：离线解包 → 生成 Python 关键字模块 → 提交进仓库。运行时只 import 生成的模块，**不依赖数据仓库**。

## 数据来源

- 数据来自 [AzurPromiliaData](https://github.com/X-Zero-L/AzurPromiliaData)：从官方客户端解出的配置表和文本，`apc/` 目录是 APC 用的整理数据（关卡、任务、道具、配方、道具图标，以及大世界的地图、区域、标记点、摆放物、采集物、首领、奇波和地图贴图）。解包工具不公开。
- 国服客户端 1.0.1（资源 35614636，2026-12-20 更新）只有简体中文。`jp` 来自官方日服 Android 客户端（1.0.0，资源 3538220 / 35381905，12-18 更新）：两区 2265 张表结构相同，APC 用到的表行 ID 全部对齐，日语按“表结构相同 + 行 ID 相同”合并，不按位置猜。`cn` 始终以国服为准。两区都没有英文，`en` 为空字符串（`text('en-US')` 回落到中文）。
- 生成物头部写明数据版本，例如 `# Data: client 1.0.1, resources 2868078.35614636.35614636.35614636.35614636`（static.default.raw_base.raw_nostreaming.raw_streaming）；日文另起一行，没有 APK 的客户端没有 static。
- 已与实机截图文字逐字核对：日常委托 3/3、危机讨伐 8/8、往厄残影 1/1、日/周活跃 20/20（目标值、积分一致）、游记任务 8/8（经验一致）、生产建筑 3/3、订单标题 11/11。

## 游戏更新后重新生成

AzurPromiliaData 在游戏更新后更新数据，拉取后在 APC 里重新生成：

```bash
git -C /path/to/AzurPromiliaData pull
python -m dev_tools.keyword_extract --data /path/to/AzurPromiliaData/apc   # 或 APC_DATA=...
python -m dev_tools.keyword_extract --data ... --check   # 生成物与数据一致时退出码 0
python -m dev_tools.words_extract --data /path/to/AzurPromiliaData   # 界面词 中 -> 日，补进 module/base/words_jp.json，已有的不动
python -m dev_tools.route_extract grid --data ...         # 路线规划的可走网格（用游戏的导航网格 nav_meshes，没有时用 objects.json 和地图贴图），--check 同上
python -m dev_tools.event_sim_extract --data /path/to/AzurPromiliaData   # 养成活动的数据（assets/event/sim/<活动 id>.json），新的修行活动只要重跑
python -m module.config.gen                               # 配置选项由关键字生成
```

首领各条血量的占比（`enemy.hpIndex`）从 `apc/` 旁边的 `CN/tables/enemy.json` 读取，所以要用完整的仓库目录。

生成器只改有变化的文件，并删除不再引用的图标；表结构变了的话先看 diff 再提交。

`--data` 必须是一次完整生成的投影（数据仓库 `apc/`，或带全部导出参数 `--icons --map-textures --nav-meshes --colliders --quest-graphs --gate-shapes --extra-texts <日服表>` 的一次 `project-current`）：少了哪类导出，生成器就会把对应的图标、模板当作已删除。不由本生成器生成的关键字模块（`tasks/home/keywords/saddle_recipe.py`）列在 `KEPT_MODULES`，包的 `__init__` 继续导入它。

## 生成的模块

所有类都继承 `module/ocr/keyword.py` 的 `Keyword`：`id`（游戏表 ID）、`name`（变量名 `类名_ID`，可作配置选项值）、`cn` / `en` / `jp`。手写的类在各包的 `classes.py`，其他文件不要手改。

| 包 | 类 | 内容（游戏表） |
| --- | --- | --- |
| `tasks/dungeon/keywords` | `DailyDungeonTab`、`DailyDungeon`、`DailyStage` | 日常委托页签（基础材料 / 首领挑战 / 武备获取）；关卡家族（银光闪闪 …，20 个），`difficulties`、每个难度的 `stage_id` / `dungeon_id` / `stamina` / `recommended_level` / `unlock`，`reward_preview`（`dungeon_material*`） |
| `tasks/crisis/keywords` | `CrisisStage`、`CrisisDifficulty` | 危机讨伐 46 关：`kind`（regular / surprise）、`difficulty`、`recommended_level`、`cost`（难度 II 为 1 晶钥石 `currency 411`，III 为 1 异辉晶钥石 `412`）（`dungeon_crisiscrusade*`） |
| `tasks/weekly/keywords` | `WeeklyBoss`、`WeeklyStage` | 往厄残影首领（暗焰兽 …）及各难度消耗（40 原初之流）、推荐等级（`dungeon_weekly`） |
| `tasks/abyss/keywords` | `AbyssMode`、`AbyssStage`、`AbyssRoom`、`AbyssStarTask`、`AbyssMilestone`、`AbyssRotation`、`AbyssBuff`、`AbyssText` | 日渡尘影：模式 3 个（塑流圜影、恒溯圜影、汐变圜影：类型、队伍数、关卡、星级奖励的星数、开启条件 `13111#<关卡>`；汐变圜影随期轮替，`rotations`、`stage_keywords(now)`、`direct_pass` / `skip(best)` 新一期直接三星通关的层数）；关卡 35 个（`index` 1–7、队伍数、每队一间 `rooms`：副本、怪物等级、时限秒数、表里的体力（needPower 20，实际不扣：12-04 七场战斗体力只随时间回复）、推荐属性、可选 buff；三颗星的条件与文字 `stars`、首通奖励 `first_clear`、`previous`）；星级奖励（名为页面上的 获得9颗星星）；汐变圜影各期（服务器时间起止、`AbyssRotation.current(now)`）；buff；页面文字（`words` 里有文字的行，`pattern()` 把 {0} 变成数字组）（`abbys_*`、`dungeon`、`words`） |
| `tasks/combat/keywords` | `CharacterKit`、`KitSlot`、`CombatSkill`、`SkillLevel`、`KiboSpecial`、`Element`、`ElementMark` | 可玩角色 23 个的战斗配置：主 / 副属性（`Element` 即 `element_type` id）、职业、两位主角的性别（199001 女、199002 男）、技能槽位（游戏的槽位号 `slot` 与 `role`：attack、heavy_attack、skill 星鸣技、ultimate 星决技、command_kibo、dodge_forward / dodge_back、limit_evade 极限闪避、double_jump、exit / entry 星携技、dodge_attack、extreme_counter 极限反击、coop、counter 反制、aerial；`kit.skill('ultimate')`）、换人技 `swap`、战斗 HUD 头像模板；技能 750 个（冷却毫秒、冷却段数、能量消耗、按键触发类型、按住超时、打断优先级、Tag；每级显示冷却 / 能量 / 数值，`description(level)` 取该级或最近有文字等级的描述；战斗图标模板 `icon_file`）；奇波专属技 239 个（专属技能、合击，HUD 奇波按钮图标模板）；属性与克制 `against(defender)`（‱）；元素印记 1–9（`common_annotation` 自己的 id，`element` 为所属属性，持有 / 消耗效果）（`hero`、`hero_battle_info`、`hero_clothing`、`skill`、`skillsub_logic`、`skill_level`、`pet`、`common_annotation`、`element_type`） |
| `assets/combat/icons/` | — | 技能战斗图标与角色战斗 HUD 头像（HeroM），格式同地图图标；`index.json` 记录 图标路径 → 文件、源尺寸、使用它的关键字（`CombatSkill_<id>`、`CharacterKit_<id>`、`KiboSpecial_<id>`） |
| `tasks/daily/keywords` | `ActivityQuest` | 日常 / 周常活跃 20 条：`tab`、`target`（进度分母）、`points`（x20 / x40）、`jump`（`activity`） |
| `tasks/battle_pass/keywords` | `BattlePassTask` | 游记任务：`tab`（daily / weekly / season）、`target`、`exp`（`battle_pass_task`） |
| `tasks/home/keywords` | `HomeBuilding`、`HomeProduct`、`HomeCooking`、`HomeSeed`、`HomeFood`、`HomeOrder` | 建筑组（生产组、队列数、奇波工作与工种、体型、按家园等级的数量上限）；制造配方（产出、材料、时间）；烹饪配方（如小份波波饼：4 金麦，10 秒，5 个品质的产出；`Material.quality=False` 是不计入品质的材料，如禽肉卷饼的新鲜的禽肉）；种子（普通金麦种子：900 秒，每颗收 4；果树 `grow_seconds` 到第一次收获、`regrow_seconds` 每次再生；`seed_odds` 下一星种子 / 同种子 / 无，‱）；食物（`pet_satiety` 进家园饱腹度）；订单（需求、奖励；同名订单有多条，用 `find_all`） |
| `tasks/home/keywords` | `HomeLevel`、`HomeLaborType`、`HomeLaborJob`、`HomeLaborEfficiency`、`HomeTalent`、`HomeSellPrice`、`HomeShopGoods`、`HomeTechnology`、`HomeForging`、`HomeRanchDrop`、`HomeBuildingRecipe` | 家园等级（工人、牧场工人、餐桌饱腹度、`cap(group)` 建筑数量上限，如 18 级旱田 24 块、良田 4 块）；工种、工作（饱腹消耗 秒/点）、劳作分数效果表（‱）；天赋；交易站收购价；栗栗花商店商品（种子包、价格、限购、刷新、星识等级）；科技；锻造铺配方；牧场产物；工作台造建筑的配方（`tab` 301 生产：建筑与田地，303：装饰；材料、时间、解锁条件，科技解锁指向 `HomeTechnology`）（`home_level`、`home_building_num`、`home_labor_*`、`home_talent`、`home_exchange_item`、`goods`、`home_technology`、`accessory_product`、`home_drop`、`products` 产出为建筑的行） |
| `tasks/item/keywords` | `Item`、`Currency`、`resolve_item()` | 以上模块引用到的道具 / 货币：`quality`、`type`、游戏图标路径 `icon`、模板 `icon_file` |
| `assets/grow/icons/` | — | 装备图标 147 张（每件一张，互不相同），格式同道具图标；`index.json` 记录 装备 id → 文件、源尺寸。由 `dev_tools/gear_extract.py --icons <图标导出目录>` 生成 |
| `assets/item/icons/` | — | 道具图标，`<源 PNG sha256 前 16 位>.webp`，最长边 128 px，带透明通道；`index.json` 记录 图标路径 → 文件、源尺寸、使用它的道具 |
| `tasks/map/keywords` | `MapPlane`、`MapRegion`、`MapZone`、`MapPlace`、`MapLabel`、`Teleport`、`MapMarkerType`、`SceneDoor`、`ScenePoint` | 有小地图贴图的地图 19 张（新芽山谷 100000、弗利斯城邦 101000、家园 701001、夏露露村 200000 …）：贴图、切块、解出尺寸、中心、场景尺寸、旋转，`world_to_map()` / `map_to_world()`；区域 9 / 等级区 33 / 地点 43 的多边形，`at(plane, x, z)` 查点所在区域；大地图地名 44 个；传送点 29 个（星脉节点 / 简易节点 / 日渡塔遗迹）+ 跨地图出口 4 个：位置、落点、到达地图、显示条件、图标；大地图筛选类型 36 个（`world_area`、`world_borthpos`、`world_filter_mark`、`world_filter`）；场景之间的门 28 个（`SceneDoor`：门所在地图与位置、交互文字「传送」、出现 / 消失条件、落点；`into(plane)` 进入某地图的门，如弗利斯领主家 263000 的门在弗利斯城邦 (188.0, 622.6)，`out_of(plane)` 它的出口）；任务传送与 HUD 追踪、门的落点 245 个（`ScenePoint`：`QuestAction.transfer` 的 id → 场景、地图、位置、朝向）（`worldmap_<scene>` 交互动作 10、`world_borthpos`） |
| `tasks/world/keywords` | `WorldBoss` | 大世界首领 7、头目 18、幻域兽 2：位置、落点、怪物组、可捕捉的奇波、出现条件、首通宝箱奖励（`world_filter_mark` type 11 / 96、`world_enemy_group`、`boss_first_chest_drop`） |
| `tasks/gather/keywords` | `GatherCategory`、`GatherItem`、`CollectionBuilding` | 采集物页签 5 个、采集物 48 种（道具、产出它的 spawner、各地图节点数）、野外采集建筑 36 座（`world_collecting`、`home_collection_world`） |
| `tasks/kibo/keywords` | `KiboSpecies`、`KiboEgg`、`KiboLabour` | 奇波 258 种（属性、阶别、可否捕捉、栖息地点、劳作工种与评分、野外摆放数）、奇波蛋 94 种（孵化时间、能确定时孵出的奇波）、工种 9 个（`pet`、`pet_home_talent`、`pet_egg`、`home_labor_type`） |
| `tasks/kibo/keywords` | `KiboSource` | 图鉴 216 种奇波从哪来：`fights` 战斗（营地 `enemy_fixed` / 头目 `boss`：地图、位置、怪物组、七档地图难度下的最高等级）、`random_fights` 随机营地 `enemy_random` 的名单（再加群星的试炼·一前后、白天夜晚、权重）、`bosses` 大世界首领、`egg_shops` / `egg_wild` 奇波蛋。野外能抓的地方只有营地和首领，规则见下 |
| `assets/map/<plane>/objects.json` | — | 地图上全部静态摆放物（约 9000 个 / 张），按分类（`stone` `ore` … `chest` `astraxiom` `challenge` `kibo_puzzle` `wumi` `enemy_fixed` `boss` `kibo` `kibo_egg` `star_node` `collection_building` …）列出 `[x, z, y, id, spawner, region, ref]`；`ref` 的含义写在文件头（怪物组 / 奇波 / 奇波蛋 / 标记点）；文件头还有刷新规则 `reborn`（spawner → `spawnerReborn`）和出现条件 `appear`（物件 → `appearCond`） |
| `assets/map/<plane>/walk.{png,json}` | `nav_meshes` | 路线规划用的可走网格，2 m 一格：不可达 / 陆地 / 水 / 道路 / 贴近障碍，由 `dev_tools/route_extract.py` 从游戏为场景烘焙的导航网格（角色半径 0.5 m、坡度 50°、台阶 0.45 m）生成：网格按 0.5 m 栅格化，上下两层（桥和桥下的河、悬崖顶和崖下的地面），相邻地面高差超过 1 m 且没有一层接得上的是悬崖；一格一半以上没有地面为不可达，离不可达 1.25 m 以内为「贴近障碍」（代价 3，绕得开就绕），网格的水与道路标签（tag 1 / 4）为水和道路；边界和空气墙 SDF、离已知点 120 m 以外仍为不可达。没有导航网格的地图仍用 4 m 的贴图网格（水的颜色模型、物件位置和高度）。终点在不可达格（矿在石头上、果树）时从 6 m 内最近的可走格起算，也不在网格上相连的小岛上找路 |
| `assets/map/<plane>/navmesh.npz` | `nav_meshes` | 可玩区域内的导航网格三角形（x、z）、标签、连接与图块交界处的通道，以及玩家在网格各连通块之间的连接（`player_*`：台阶 ≤ 0.6 m、跳上 ≤ 1.5 m、跳过 ≤ 2.5 m 的缺口、跳下 ≤ 6 m（单向），两端边界相对且中间没有更高的地面；上限为估计值，未实测），由 `route_extract.py grid` 一并生成；路径经过这些连接时，起跳点是带 `kind`（step / jump / gap / drop）与 `height` 的 `LinkPoint`，下一个点是落点；`tasks/map/route/navmesh.py` 在三角形上做 A*，再用漏斗算法拉直（贴墙的通道端点内收 0.6 m）。`WalkGrid.path()` 先问网格：两端在同一连通块、不穿过网格里网格不知道的障碍（灌木、矿、卡住过的格子；穿过时去掉那几个三角形再问，最多 6 次）、长度不超过直线的 1.5 倍或 +10 m 时用它，否则用格子 A* |
| `assets/combat/route/<场景>.npz`、`index.json` | — | 危机讨伐手动战斗里几处「前往调查」之间的路（`dev_tools/combat_route_extract.py`）：地点取自场景摆放物的 `autoBattleIndex` 顺序（`worldmap_<场景>`），路沿场景美术的导航网格求最短，每 0.5 m 一格记录剩余米数和地面高度；离墙或边缘 2.5 m 以内的格子代价更高，旁边有宽路就不钻窄缝。落差 4 m 以上的边缘单独标出（数组 `fall`；站不住的陡坡，坡下没有地面的，也算边缘，但仍记录坡面高度和退回去的代价），7 m 以内代价更高，路离悬崖远一些；高于 0.4 m 的台阶算作墙或要跳的坎，不算走得上去。每一段的地面都从关卡起点算起：掉下去后游戏把人放回起点，先按上一处的路走回去，再走这一段。副本到场景没有直接的表，按敌人种类、数量和波次对应，46 关各只有一个场景符合；只有一处地点的场景不生成。导航网格不连通的两段（620 第 3 处、637 第 2 处）改用场景碰撞体求路，小缺口和台阶跳过去，由走法起跳。一格有上下两层地面时，记录从上一处走过去的那一层。620 第 3 处实机从悬崖边掉下去过，637 第 2 处要翻一段乱石，两者都未经实机验证，自动选关先跳过这两个场景的关卡（`stage_route.UNPROVEN`），实机赢两次才放开；630 已由 10202 和 10405 两场胜利验证（12-23）。`tasks/combat/stage_route.py` 读取地图并推算她站在哪：标记的米数和方向之外，标记在画面里的高度给出她脚下的高度（镜头竖直视角 60°，对照 10405 实机 38 帧，中位误差约 3 像素）；画面按拍下的时间算，不按看到的时间算；朝悬崖走和拐弯时一步一停，一步没走动就换个方向 |
| `assets/combat/route/<场景>_sky.npz` | — | 悬崖边的路上，从她身后的镜头看出去，哪些方向被场景挡住、哪些方向露出天空（`dev_tools/combat_skyline_extract.py`，读场景碰撞体，先跑上面那个脚本）：路两侧 25 m 内每 2 m 一处、两个眼高，水平每 2°、仰角从 -20° 起每 2° 一位。标记只给出米数，说不出她在圆周的哪一侧：12-24 在 10402 她以为自己在路上，实际偏了 16 m，从树根边掉了下去。`tasks/combat/skyline.py` 拿画面里的天空和这张表对照，把她定到 2～3 m 以内；同一米数的地方没有一处对得上（误差超过 3%）就当作不知道，位置不变。碰撞体没有树叶，画面里多出来的遮挡算得轻一些。目前只有 620 |
| `assets/explore/chick/<挑战>.npz` | `nav_meshes` | 变身菜鸡七处场地里站得住的地面（`dev_tools/chick_extract.py`，由场景碰撞体和导航网格算出，含屋顶、墙头和平台；25 cm 一格，每格由下到上记录各层地面 `floors` 和它上方的顶 `ceilings`，单位是比挑战点高多少厘米；两块碰撞体之间她掉不进去的窄缝按填平处理；只保留从起点走、落、飞得到的地面）。只有数字，不含画面。游戏更新后重做：`python -m dev_tools.chick_extract --data ../AzurPromiliaData/apc`，同样的数据得到同样的文件。缺少文件的场地跳过不玩，日志里有说明 |
| `tasks/explore/minigames/altar_pillars.py` | `playable_<挑战>.asset` | 辉印祭坛十根列序石柱的初始角度、每次转动的角度和上中下层的联动关系（`dev_tools/altar_pillars_extract.py`，读取游戏的挑战摆放文件，三层都转到 0 度即完成），据此算出最少的按键顺序。游戏更新后重做：把这些文件存成 JSON 后运行 `python -m dev_tools.altar_pillars_extract <目录>`，与表中数字核对 |
| `assets/map/icons/` | — | 上面关键字用到的地图图标，格式同道具图标；`index.json` 记录 图标路径 → 文件、源尺寸、使用它的关键字 |

道具引用统一为 `(table, id, amount)`，如 `('currency', 3, 30)` = 30 原初之流，用 `resolve_item(ref)` 取对象。

## 在任务里使用

```python
from tasks.dungeon.keywords import DailyDungeon
from tasks.item.keywords import Item

stage = DailyDungeon.find(self.config.DailyDungeon.Stage)   # 配置值是 'DailyDungeon_101'
cost = stage.stage(2).stamina                                # 30

for row in self.ocr_rows():                                  # OCR 结果
    keyword = DailyDungeon.find_ocr(row.ocr_text)            # 容错：NFKC、去空白标点、包含、相似度
```

- `find(x)`：关键字对象 / ID / 变量名 / 任意语言的原文（规范化后完全相等），找不到抛 `KeywordNotFound`。
- `find_ocr(text, candidates=..., threshold=0.75)`：OCR 用，先精确，再“OCR 文本包含唯一关键字”（`银光闪闪 II`），再相似度；可用 `candidates` 限定为当前页签。
- 图标识别：`Item.icon_file` 是透明背景的完整图标，屏幕上的图标会缩放并叠在品质底板上，匹配前先按格子大小缩放模板、用 alpha 作掩码。

### 大世界：坐标与地图

位置一律是世界坐标（米）`(x, z)`，x 向东、z 向北，和游戏表一致；像素只在和图片打交道的模块里出现。

```python
from tasks.map.keywords import MapPlace, MapPlane, MapRegion, Teleport
from tasks.gather.keywords import GatherItem

plane = MapPlane.find('新芽山谷')                   # MapPlane_100000，8×8 张 1024 px 切块，2100 m
u, v = plane.world_to_map(-92.7, -511.3)           # 贴图像素 (3691.5, 5918.9)，第 0 行在北
x, z = plane.map_to_world(u, v)                    # 换回世界坐标
MapPlace.at(plane, x, z).cn                        # '猎影丘陵'，MapRegion.at(...) 是 '狼嚎平原'

node = Teleport.find('狼嚎平原·星脉节点')            # 大地图详情标题即关键字文本
node.position, node.landing                        # 物件 (-227.322, -602.819)，传送后站在 (-220.018, -611.864)
tracker.set_plane(node.arrival_plane, node.landing)   # MinimapTracker 从落点开始跟踪

ore = GatherItem.find('风铜矿')                     # 产出它的节点：objects.json 里 spawner 属于 ore.spawners 的行
```

- 贴图像素：u 向右、v 向下，原点在贴图左上角；切块地图是拼接后的整图，`tile(u, v)` 给出 `(行, 列)`。`texture_size` 是 Android 上**解出**的尺寸，单张地图解出 1024 px，小于表里的 `map_size` 2048。
- `rotation`（`mapRotation`）是世界顺时针转入贴图的角度：家园 90°（东在贴图下方），夏露露村 180°；用场景物件叠在贴图上核对过。
- 贴图本身不在 APC 仓库里：切块、总览、SDF 遮罩和图标在数据仓库 `apc/map_textures/`（无损 WebP，`map_textures.json` 记录资源路径、尺寸、所属地图和行列），定位用的特征图由 `dev_tools/map_extract.py` 生成。
- 区域多边形会重叠（等级区跨区域），`at()` 取包含该点的最小多边形；区域多边形没盖到的地方，`MapRegion.at()` 用该点所在等级区或地点的上级区域。

### 大世界：奇波在哪能抓

唯一的规则在 `tasks/kibo/target.py` 的 `camp_fights()`，刷种、收集、星结、图鉴计划都用它：

- **能抓的是营地**：`KiboSource.fights` 和 `random_fights` 里有怪物组的战斗（统一从 `target.camp_fights` 取），去掉头目本身和头目 25 米内的。头目另走 `WorldBoss`。离地 15 米以上的 6 处（鸟和摩空球，19 到 113 米）也去掉，卡扔不到：`target.AIR_CAMPS`，测试拿导航网格核对；没有哪种奇波因此没地方可去。其余悬空的营地都在 10 米内，照常去。
- **场景里的奇波摆放（`objects.json` 的 `kibo` 分类，854 个）不是**：没有怪物组，是夏露露村的居民或等任务的角色（752 个 `initStatus` 为 1）。12-02 到 12-24 的日志：105 次到了附近没有营地的摆放点，一次奇波都没见到；抓到的 30 只，38 米内都有营地。所以 `KiboSource` 里没有它们，小游戏仍把 `kibo` 分类当障碍物用。
- **`initStatus`**（场景表 `worldmap_<场景>`）：1 表示一开始关着，任务走到才打开；投影里是 `off`。生成 `fights` 时去掉这些战斗（目前是怪物组 476、523 共 4 处，森彩灵蝶和怯影之翼的剧情战），游戏更新后自动跟着变。
- **营地等级**（`fights` 最后一项）：地图难度 I 到 VII 时这个怪物组的最高等级，0 是该地图没有这一档（弗利斯城邦从 II 开始）。来自 `enemy_pack.levelAreaParameter` 选出的等级区和 `world_difficulty_obj_level`。和 12-20/21 实机的 76 个名牌比：读对的都和表一致。选点用它，动手前以名牌上的等级为准（`kibo_beatable()`）。
- **一个营地站着谁**（`keywords/pack.py`，`python -m dev_tools.pack_extract` 生成）：怪物组 `enemyList` 里的成员同时在场（多数 1 到 3 只，可以是几个种类），不是几选一；`enemy.enemyType` 2 是精英，血条上有 ELITE。`enemy_fixed` 的营地没有时间或天气的条件，有一部分要等主线，见下一条。
- **要等主线的营地**（`appearCond`，`objects.json` 的 `appear`，规则在 `tasks/kibo/camp_story.py`）：新芽山谷 102 处摆放（91 固定、11 随机）要主线「约定的夙愿之星」做到第 11 个节点（`12045#106022#11`），弗利斯城邦 10 处要「风暴阴霾之下」第 21 个节点（`12045#102035#21`）。磐甲兽、风灵苞、风灵朵、岚音花、火岩灵、火岩卫、库库、库库尔、库库尔克的营地全在这里面。奇波收集、星结奇波和定点刷种这样判断：同一条件的营地里见过奇波，或者星结过只住在那里的种类，就算开了；一天内读到剧情没到，不去；读到的剧情更旧，每天（04:00 起算）先去一处，空的就不再去别处；从没读到过剧情，每天先去两处。日志会写是哪个主线。12-27 以前没有这条，会去还没开的营地白跑
- **随机营地**（`enemy_random`，新芽山谷 68 个、弗利斯城邦 21 个，和普通营地一样 10 分钟刷新）：`objects.json` 的 `ref` 是 `world_enemy_group_random` 的行，不是怪物组。每行按时段（0 全天、1 白天、2 夜晚；由秋日守望者 / 暗夜守望者、小暮鸮推断，还没有实机核对）列出怪物组和权重；`commonCondition` `2007#400201`（完成群星的试炼·一）之后换成 `conditionCompleteEnemyGroup`，多出各家的进化形态，地图等级 I 也有（实机 12-25：炎灼角羊 Lv.11）。地图等级页写的「II 级新增 12 种」就是这些。0.4.41 以前把行号当怪物组：新芽山谷的 68 个认不出，弗利斯城邦有 15 个认成了别的奇波。
- **试炼做没做**（`tasks/base/account.py` `first_trial_load`）：大地图上读到过地图等级，或 `WorldTrial.Done` 至少 1，就是做了；三天内读到星识不到 25 是没做；都不知道时两份名单都算，日志写明，到现场以名牌为准。
- **会主动攻击的奇波**（`tasks/kibo/stand.py`，`world_obj_property`）：野外营地只用到三行数值，主动攻击的都是 2001：10 米内开始警觉（每秒 10，5 米内每秒 40，到 70 就打，约 7 秒和 2 秒），四面都是 360 度，从背后靠近没有用；追 30 米，离开 5 秒后脱战；每只在原位 6 米内走动。1058 个营地里 83 个有这样的奇波（弗利斯城邦 54，新芽山谷 29），其中 47 个同时站着不攻击的。所以站在离营地中心 16 米处（10 + 6）星结：干的地面，和营地高度差 5 米以内，中间没有挡住视线的地形；82 个营地有这样的位置，都能从传送点走到，只有 (353.8, 1329.3) 四周全是湖水。但名牌约 10 米才显示，16 米外几乎看不到，所以到了那里不再先看，直接往营地走，想要的名牌一出现就停下，从那里星结；一路没看到才走到中间转一圈找。
- **停在高处的奇波**（`tasks/kibo/high.py`）：营地的高度（`objects.json` 的 y）比脚下行走网格的地面高 3 米以上的有 48 个（两张地图共 1132 个营地），多半是鸟：柔风鹰、风剪鹰、旋风鹰、火花雀、焰火雀、火烈鹰、飞信雀、长尾啾，还有摩空球、啵啵丁。最高的几只在 8 到 9 米，站在正下方时它们在画面上方以外（12-26 实看：镜头抬两次，约 54 度，才看到）。12-27 实看：站在 12 米外，三只都在画面里，却都没有名牌。所以站在旁边 4 到 10 米的干地面上，水平和高度合起来不超过名牌的显示距离，镜头抬一次看，再抬一次看（鸟会绕圈飞，每次看 2.5 秒）；46 个营地有这样的位置，(-28.1, 167.3) 和 (-38.2, 196.8) 的摩空球在山谷上方约 30 米，没有；(-165, 15.5) 和 (-399.8, -54.6) 的摩空球有位置，但走不到。星结时准星从该仰角开始，尚未实机。拖动镜头有时不算数（刚落地那一秒），看画面有没有变，没变就再拖一次。
- **会飞的奇波**（`pack.py` 的 `FLYING`，`world_enemy_group.defaultMoveTypeList` 为 2；3 是在水里）：51 组，鸟、蝴蝶、萤、蝙蝠、鼯鼠。营地在地面上时也可能正好飞在头顶（12-27 在 (385, -128.8) 就是），平视转一圈没有时，会再抬头看一圈（奇波收集、星结奇波、定点刷种；要打的不看，天上的打不到）。
- **名牌的显示距离**（`plate_view.py` 的 `PLATE_SHOWN`）：约 10 米，从角色量起，水平和高度一起算。录像里同一块名牌从两个位置看，交会得 35 对：中位 2.5 米，九成在 7.7 米内，最远 9.9 米（误差 2 米）；火灵偶/焰灵偶营地 10.9 米（误差 2 米）还能读到，约 14 米以外的飞鸟都没有名牌。更远处看不到名牌，不能当作没有奇波
- **星结的距离**：12 月日志里能算出距离的 110 次（按营地位置估算，误差几米）：12 到 16 米 15 次里 11 次锁定，命中 15、丢空 4；8 米以内命中 32、丢空 12；16 米以外样本太少。表里没有距离系数，成功率不随距离变。小屋满的时候每张都退回，要先排除。
- **点了星结没打开**：游戏没有提示。有效的一次 0.9 秒左右打开，382 次里只有 2 次超过 2.2 秒；没反应的一次就是没算数。12 月日志：旁边有敌人血条时 28 次点击算数 8 次，打首领时 141 次里 89 次，其他 358 次里 285 次。`fight_prohibit` 里没有星结，所以多半是被打中或脚没着地的那一刻点不开，还没有完全证实。没反应就后退 0.8 秒马上再点。
- **谁会主动攻击**（`world_obj_property`，怪物组的 `worldPropertyList`）：`weakAlertValueAdd` 大于 0 的，10 米内开始警觉、5 米内很快动手（笑面蝠、水岩卫、尖牙虎、烈猛鲨等），`pack.py` 里记着这个距离；其余的表里不主动。实机 12-25 有两种表里不主动的（嘻哈蝠、蓝角刺）在 1.8 和 1.9 米处也动了手，`strongAlertRadius` 是 2 米，推测贴身都会打，还没有专门验证。
- **伪装的奇波**（`tasks/kibo/mimic.py`，`pack.py` 的 `MIMICS`）：炎晶甲、赤晶甲、菜鸡、蓝宝刺、蓝角刺、蓝晶刺会伪装起来，没有名牌，那几种刺和炎晶甲看上去就是一块水晶石头。来自 `world_ai`：怪物组 `enemyAI` 的子树里有 `TagBool_IsMimicable#true`，11 个怪物组、31 处营地；夜里的动作是 `Sleep2`。12-28 夜里，炎晶甲就在她旁边 1 米、蓝晶刺 2.5 米，都在画面里，却被当成空营地；12-27 白天炎晶甲两次都醒着，有名牌；蓝晶刺白天是什么样，还没有画面。12-25 在 1.8 米处看到一只蓝角刺醒来。行为树本身没有导出，怎样才会醒，还没有实机证实。星结能锁定伪装中的奇波：12-28 游戏时间 12.9 时，从 6-8 米外第一张卡就抓到了蓝宝刺（36.9 %）。锁定的范围比奇波大，卡却朝准星飞：同一天石头在准星右上方约 65、58 像素，也锁上了，5 张卡全飞了回来，所以飞回来后下一张对准锁定范围的正中。所以奇波收集去没抓过的这几种时站在旁边 7 米，先对着那块石头星结，锁不到再从上面走过去、转一圈看，绝不攻击；没看到不算空营地，也不算三次机会之一；这样的营地每天最多去 3 次，读得到游戏时间时白天、夜晚各最多 2 次（白天按 6 到 18 点算，表里没有），某个时段真的星结到过伪装的奇波以后，那个时段不再限制（`is_hidden_left()`）。日志 `[KiboHidden]` 记下结果和游戏时间，画面在 `log/hidden_camp`。
- **营地刷新**（`spawnerReborn`）：抓完 10 分钟后回来（`6|600`），要传送一次才看得到；三处例外见 `target.reborn_seconds()`。12-21 的保留画面：抓过后 17 分钟到 18 小时回去 9 次，9 次都有奇波；第一次到营地 36 次，30 次看得到本营地的奇波（名字、等级和方向核对过，另有 1 次分不清是不是旁边营地的）。0.4.20 及以前只认得出其中 19 次，所以旧记录里的「没有奇波」不算数（`target.LOOK`）。样本只有雾叶密林一带的蝴蝶和蝙蝠；17 分钟以内没有实机数据，10 分钟来自表格。相反的旧记录：12-07 到 12-16 缘岩山地的菜鸡、加杜抓过后，到第二天 04:00 之后去看仍是空的，24 到 32 小时后才又见到；那时用的是旧的识别，可能是看漏。

### 大世界：星结成功率

- **表里的数字**：每种卡的捕捉系数 `pet_catchitem.catchModulus`（奇特 28、精美 40、珍贵 48、出众 58、闪耀 68、卓然 78、鎏光 90、无瑕 115），加上地图难度的 `pet_catchitem_world.areaPlus`；奇波自己的难度 `pet.catchModulus`（6000 到 20000，多数 10000 或 15000）；奇波等级超过连结之力时 `pet_level_decay` 每级再减约 7 %（小怪）。怎么合成最后的百分比在客户端里，没有查到，所以起始档用实测。
- **挣脱后成功率上升**：表里有准确的倍数，`pet_catchitem.normalUpRate`（小怪；精英是 `eliteUpRate`，首领是 `bossUpRate`），七个数对应七档地图难度，从第一张起就算，没有硬保底（`normalGuaranteeNum` 9999）。出众是 1.20 / 1.18 / 1.16 / 1.14 / 1.12 / 1.10 / 1.08，闪耀 1.24 到 1.12，卓然 1.28 到 1.16，鎏光 1.32 到 1.20。精英低一些：出众 1.16 / 1.14 / 1.12 / 1.10 / 1.08 / 1.06 / 1.04。实测对得上（12-25，出众）：小怪普隆（难度 I）61.5 → 73.8 → 88.5，木兜兜（II）38.3 → 45.2；精英磐甲兽（I）53.8 → 62.4 → 72.4，落星猫（II）34.3 → 39.1 → 44.6；精英黑白无安（II）用闪耀 49.5 → 58.4 → 68.9 是 1.18。丢空退回的卡不加这个倍数（34.3 % 连着三次没变）；木兜兜丢空后从 35.5 到了 38.3，原因没有查到。
- **丢几张划算**（按上面的倍数算，63 级落星猫，出众起始 34.3 %）：命中三次抓到 78 %，五次 95 %，八次 99.9 %，每抓一只都是约 2.5 张。所以收集奇波丢满五次后，成功率还在 30 % 以上时最多再丢三次（`COLLECT_THROWS_MORE`）。
- **紫卡在弗利斯城邦（难度 II）划不来**：系数加 `areaPlus` 后珍贵 83、出众 88、闪耀 90、卓然 98、鎏光 110、无瑕 135，闪耀只比出众高一点，估算每只约 2.2 张，出众约 2.5 张（算出来的，没有对比实测）。
- **实测**（满血，第一张卡，锁定面板上的数字，国服 12-20 到 12-25）：

| 奇波 | 等级 | 奇特 | 精美 | 珍贵 | 出众 |
| --- | --- | --- | --- | --- | --- |
| 小浮蝶 | 26 到 28 | 29 | | 97 | |
| 晶晶萤 | 32 | 0.5 | 31 | 57 | 66 |
| 夜蝠 | 32 | | | 56 | |
| 小夜蝠 | 32 | | | 78 | |
| 普隆 | 43 | 0.6 | 0.7 | 46 | 62 |
| 普隆 | 45 | 0.6 | 0.7 | 40 | 56 |

- 0.5 % 左右是游戏给的下限，不是读错（12-20、12-21 的画面核对过）。
- **0.0 多半不是成功率**：刚锁定或锁定快没了时，数字和旁边的「星结卡加成」一起淡入淡出，中间会读到 0.0，也可能一帧什么都没有（同一只下一眼是 77.5、43.1、29.0；录像里 403 帧锁定画面没有一帧是 0.0，36 帧没有数字，其中 23 帧连加成也没有）。所以 0.0 要有「星结卡加成」在旁边、连着两帧都是才算数；数字和加成都没有时最多看四帧（`RATE_UNSURE`），还是没有才当作亮天空。以前只看一帧，12-25 的 114 次瞄准有 15 次停在这里没丢卡，其中有几次真是空的没有查到。
- **首领**：这样的锁定不再结束整次星结，手指继续扫完剩下的位置（退出再进要 6 到 10 秒，它还在打人）。没能丢出卡的首领星结会在 `log/boss_starlink/` 留最多十张画面（开头、锁定、没有数字的几帧、结尾），一共留 100 张。
- **起始档**（`catch.START_CARDS`）：26 级起从珍贵开始，43 级起从出众开始，更低的从最便宜的往上试。每多试一档约 25 秒。33 到 42 级没有实测，按 26 级那一档。
- **抓到没有**：提示条要离开星结模式后才出现，一次只出一条，下一条隔约 12 秒；一群奇波里抓到一只后，准星下马上是下一只。所以按下一次锁定的面板判断（`KiboCatchUI.is_hit_caught`）：次数加一是抓到，不变是挣脱，一边有数字一边没有是换了种类（从没星结过的种类不显示数字），说明不了什么；五次已满时看成功率，同一种卡下挣脱的那只会升到 1.03 到 1.2 倍，不升就是换了一只（丢卡时不到 30 % 的，不升也说明不了什么）。都看不出来的，丢卡时成功率在 50 % 以上记为「大概抓到」，只计入今日和本周数量，不计入图鉴进度。面板上的数字只在这次命中的都是同一种时才记到提示条上的那一种名下，否则只加一，也不会加到五。
- **收手**（`KiboCatchUI.aim_x` / `aim_cancel`）：红叉不保证留住卡。12-24 到 12-28 正式环境里没丢卡就松手的瞄准，下次读卡少一张的：红叉 11 次里 1 次（164 变 163，当时画面很慢，移过去 300 毫秒就松了手），锁定过又原地松手 46 次里 1 次，没锁定过原地松手 74 次里 1 次，次数太少，分不出高下。现在在红叉上先看一张画面：视角转过去、没有锁定才松手，最多等 1.5 秒；还锁着就换到没锁定的方向松手。锁定过的要连续两张没有锁定才算。手指在红叉上时红叉的样子和手指在扔卡按钮上时一样（日服 12-29），证明不了它收到了手指，每次的最后一张留在 `log/aim_x`（40 张）。每次收手前后的卡数在日志的 `[AimCancel]` 行。同一天 20 次收手都没丢卡（107 张前后一样），其中 1 次锁定着在红叉上松手。另有 2 次游戏自己已经结束了瞄准，手指还按着：退出星结的小叉从暗变回亮红（笔画比周围圆盘红多少：没在瞄准 81 到 142，瞄准中最多 26，风景最多 32），这时成功率照样会显示、镜头照样会转。现在连续两张看到就不扔卡，移到红叉上，等画面转开、没有锁定了再松手（`is_aim_over`）。

### 大世界：路线

`tasks/map/route` 把数据变成路线：选目标（采集物、物件分类、奇波、首领），按最近的已解锁传送点落点分组，组内最近邻 + 2-opt 排序，切成有长度上限的段，每段从一个落点出发；直线穿过湖、陡坡或不可达区域时换成网格上的 A* 绕行点。

```python
from tasks.map.route.planner import plan_route
from tasks.map.route.record import RouteRecord
from tasks.map.route.target import select_targets

record = RouteRecord.for_config(self.config.config_name)        # config/<配置名>.route.json
targets = record.filter(select_targets(100000, items=['风铜矿'], categories=['chest']))
plan = plan_route(targets, teleports=unlocked)                   # unlocked: 大地图上已激活的 Teleport
for leg in plan.legs:                                            # leg.teleport → 落点 leg.start
    for stop in leg.stops:                                       # stop.kind == 'via' 只是途经点
        ...
        record.done(stop.target)                                 # 或 record.failed(stop.target)
record.save()
```

- 刷新规则来自 `spawnerReborn`：采集物 `2` 每天 04:00（UTC+8）刷新，奇波蛋 `1|252000` 拾取后 70 小时（1501 / 1502 组的蛋窝按 `world_reborn_group` 每 3 天的 04:00 整组换一批），怪物 `6|600` 打完 10 分钟；没有规则的（宝箱、解谜、星律）不再出现。
- `plan.stats()` 给出段数、每个目标的步行米数、目标间直线穿水 / 穿不可达的比例；`python -m dev_tools.route_extract stats --data ... --tables <数据仓库>/CN/tables --out <私有目录>` 在贴图上画出路线（图里是游戏贴图，不进仓库）。
- `WalkGrid.learn(track)` 把实际走过的轨迹标成可走、代价更低，可存成配置目录下的文件；可走网格本身只来自数据。

## 在配置生成里使用（`module/config/gen.py`）

选项列表和翻译在生成时从关键字注入，yaml 里只写默认值：

```yaml
# module/config/combat/combat.args.yaml
DailyDungeon:
  args:
    Stage:
      value: DailyDungeon_101
      option: [DailyDungeon_101]   # 由 gen.py 覆盖
```

```python
# module/config/gen.py
from alasio.config_dev.parse.base import args_yaml_postprocess, i18n_json_postprocess
from alasio.ext.deep import deep_set


class Generator(IndexGenerator):
    @args_yaml_postprocess('combat')
    def daily_dungeon_options(cls, data):
        from tasks.dungeon.keywords import DailyDungeon
        options = [d.name for d in sorted(DailyDungeon.all(), key=lambda d: (d.tab_keyword.sort, d.sort))]
        return deep_set(data, keys='DailyDungeon.args.Stage.option', value=options)

    @i18n_json_postprocess('combat')
    def daily_dungeon_i18n(cls, data):
        from tasks.dungeon.keywords import DailyDungeon
        for d in DailyDungeon.all():
            for lang in ('zh-CN', 'en-US'):
                # en 暂无数据时 text() 回落到中文
                label = f'{d.tab_keyword.text(lang)} - {d.text(lang)}'
                data = deep_set(data, keys=['DailyDungeon', 'Stage', lang, 'option_i18n', d.name], value=label)
        return data
```

## 注意

- ID 是游戏策划表 ID，同一版本内稳定；与 2025 年测试版历史导出（`PotRooms/AzurPromiliaData`）大量不同（历史 812 个道具 ID 中 633 个在当前客户端已不存在），不要沿用历史 ID。
- 名称以游戏表为准，旧代码里的简称不同：订单“狼神石俑批量委托”需求道具是 `迷你狼神石俑`，“兽肉收购”是 `新鲜的兽肉`；金麦有 普通 / 优质 / 卓越 / 完美 / 臻品 五个品质道具；旧代码的“危机金券 / 蓝券”在游戏里叫 晶钥石 / 异辉晶钥石。
- 消耗写的是表里的配置值；实测体力在领取奖励时扣除，`reward_preview` 只是展示，不是掉落概率。
- 大世界里只有静态摆放的东西：随机精英、野外奇波蛋、特殊奇波等由服务器刷出（标记点 `worldId 0`），表里只有模板；传送点是否已激活也是账号数据，要从大地图上看。
