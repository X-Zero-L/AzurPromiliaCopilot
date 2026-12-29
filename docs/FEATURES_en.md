**| English | [简体中文](FEATURES.md) |**

# APC feature reference

What each task does, which setting decides, and whether it is on by default, in the order of the menu on the left. For a short overview see the [README](../README_en.md#features), for setup the [installation guide](INSTALL.md) (Chinese), for technical details the [development plan](PLAN.md) (Chinese).

- Tasks marked "off by default" have to be switched on by you. All others are on in a new config.
- Every setting is explained right below it in the interface. This page only covers the main points.
- Game terms without an English name are kept in Chinese, as in the interface.

## True for every task

- APC never spends 秘虹晶 (premium currency), never pulls gacha and never buys stamina with premium currency.
- It never attacks a kibo it has recognized as off-color, flash or star-color, it only throws star-link cards at one. The only exception is one you turn on yourself: "Weaken and catch" for "Shiny / Special Boss Guard". It does not attack a rare kibo (珍迹) either, unless you choose "Weaken, then catch". For enemies it cannot tell apart, see [Special Kibo](#special-kibo).
- It never releases a kibo.
- It never uses the 幻彩 star-link card.
- APC blacks out your UID, your nickname and the phone number of the login in every screenshot it keeps, and removes phone numbers from the log. The names of the team stay readable in shots of a running minigame, your nickname may be among them: have a look before you share one.

## APC Settings

**Platform**
- An Android emulator or phone (ADB), with the official CN, Bilibili or JP client.
- Opens the emulator when it is not running (Windows: MuMu 12, LDPlayer 9, BlueStacks 5, Nox, MEmu) and restarts it when it hangs, a limited number of times. An emulator you opened yourself is not closed unless you allow it.
- Or no emulator at all: the official web cloud game, or Bilibili cloud gaming (scan a code with the phone app). Log in on the cloud game page on the left.
- An idle cloud session is closed, so it does not use up your play time ("Exit Cloud Session When Idle"). It stays open if the next task is less than 3 minutes away, which saves a new login and the queue.

**Running unattended**
- Starts the game, waits for resource updates, and restarts after 04:00 to claim the monthly card and the sign-in.
- Skips story dialogues (the main story and the quests can be set to play them), and revives the team when everyone is down in the open world.

**Error Handling**
- Unknown dialogs are only left by close, cancel or back. APC never confirms them and never presses a button with a price.
- Forced guides on the first visit of a feature: steps that only open, close, switch or select are answered. Steps that spend, sell, buy, deliver an order, pull or start a fight are left to you, the task is paused and the message quotes the guide; or set it to take the game's own skip after 3 minutes (off by default).
- A stuck task first goes back to the main screen. If that fails, the game is restarted and the task tried again.
- A task that keeps failing is paused alone (30 minutes, 2 hours, then until 04:00) while the others go on. Shops, Special Exchange, World Shops and Character Affinity spend currency, so they are not retried and rest until 04:00 at once.
- Only when a lost connection, a black picture or maintenance cuts one of them off, it runs once more: it looks at the limits left first, buys nothing twice and counts what was spent.
- Running the task by hand or updating APC ends the pause.
- If a system window (such as the question about notifications) is in front of the game at its start, APC waits up to 2 minutes for your answer, then restarts the game once. If the window is there again, it waits another 2 minutes, then stops and tells you. It never answers for you.
- During game maintenance APC waits and goes on by itself afterwards. When the game asks for an update it is restarted. If a new version has to be installed, you are told, and APC goes on once it is there.
- In the queue of the web cloud game APC waits as long as the queue moves, at most 3 hours.
- If a cloud machine of Bilibili cloud gaming does not log in, APC takes the next one (common, usually a few are needed, at most 25). If none works, you are told and APC tries again later; it stops after half a day without a login.
- If the game reports abnormal behaviour of the client or a ban, APC stops at once and tells you. It does not restart or try again, nor start by itself after a restart of the computer or container. Look at your account before you start it again.
- If you open the game on your phone, APC does not throw you out at once: by default it logs in again after 30 minutes and tells you when. It can also stop until you start it. If the computer restarts or APC is updated during the wait, it logs in at once.
- APC only stops when several tasks fail in a row or when it needs you, and then says why and what to do. If a newer version is out, it tells you to update first.
- With "Enable Exception Handling" off, it stops at the first error.

**Taking Turns**
- Exploration, gathering, field chests, particles, the map stroll, kibo farming and the side quests have no fixed end. They take turns once everything else is done. "Share of Exploration" sets how much more time world exploration and kibo collection (until every kibo was star-linked once) get; one that found nothing for 30 minutes gets the normal share that day.
- The main story comes last.
- When you press stop, these tasks and the main story finish only the step they are at (one spot, one fight) instead of the rest of their time, and go on after the next start. So do the longer daily tasks (kibo duels, commissions, crisis hunts, the abyss, training, growth, affinity, shops, home): they stop after the fight, character or shop they are at. Other tasks run to their end first.

**Notifications** (nothing is sent until you choose a Channel)
- Bark, ServerChan, PushPlus, WeCom, DingTalk, Lark, Telegram, Discord and ntfy. Start sends a test message.
- Five kinds of messages, each with its own switch: APC Stopped, Task Paused / Maintenance, Needs You (the kibo box is full, a mine at home has no kibo; at most once a day; an event with rewards left that APC does not play for: once 3 days and once 1 day before it ends), Special Kibo and Daily Report.
- Messages and the report are in Chinese, English or Japanese: the one you chose in the language menu of the page (Chinese if you never did), or the one set as Message Language.
- The key stays on your computer.

**Daily Report**
- At the "Hour" you set (22 by default), the log gets the day's activity, runs, income and spending, and what was not done and why. It can be sent to your phone too. Start shows it at any time.
- It also names what waits for you: a full kibo box, duelists APC cannot beat, steps of side quests you have to do, events that are not open yet, locked goods the event shop saves for, and events with rewards left and the days they still run (noted when Freebies looks at the events page each day).

## Daily & Rewards

**Daily Activity, Battle Pass**
- Claims quests, activity chests, battle pass experience and level rewards.
- Below 100 daily activity it tells which quests are open, which task that is off would do them, and whether the tasks that are on are enough. Nothing is switched on for you.
- The 5-star 灵子 selector box of level 30 is left to you. With "Choose the battle pass 灵子" on, APC picks for the class most of your team has.

**Freebies**
- Mail, sign-in, journey record, events, codex survey, achievements and free shop packs, each with a switch.
- Checks the letters at the Pami Post and sends you a message when one reports a special kibo.
- Events with one delivery a day (栗栗花的大计划): hands in raw materials of the homestead for the rewards. What the growth plan or the homestead is short of stays, and the Daily Report says what went and what is missing. The first time it talks to 栗栗花 in the homestead; the dialogue is skipped or played as set under Side Quests. "Event deliveries" turns it off.
- Only takes what is free and never taps a price. The 5-star 灵子 selector box at 300 journey points is left to you.

**Gift Codes** (off by default)
- Redeems the public codes that ship with APC while they are valid ("Public Codes"), and the ones you enter.
- Each code is submitted only once. APC does not look for codes online.

## Commissions & Challenges

**How it fights**
- Cleared commissions use the game's own auto battle. Where there is none, APC fights by hand with your characters' skills.
- By default it plays the highest difficulty your team wins. After a loss it goes one lower and remembers that, until the team is stronger or 14 days have passed. Where the daily commission is picked automatically, the growth plan is asked first: the lower difficulty is only played for something you lack, else another stage is.

**Daily Commissions**
- "Stage" is automatic by default: it farms what your growth plan lacks most. You can also fix one stage.
- "Chest Multiplier" is up to 3x by default: the same stamina with fewer fights.
- Double-drop events come first. Each week it also does the runs the battle pass asks for.
- It keeps stamina for Weekly Remnant while that has rewards left this week.
- "Keep Stamina" and "Max Runs per Day" set limits.

**Event Stages (祖灵战歌)**
- New stages first (the first claim costs no stamina), then stamina for the 6 bonus claims of the day, then Daily Commissions.
- Claims the rewards for stars and clears. A stage your team loses is remembered, and the highest one it wins is played instead.
- "Event Stages" can be switched off, or set to put the rest of the stamina into the event too.

**Event Training Sims** (花会缘结之约, 刃鸣！狩猎盛典！; still being tested, off by default)
- Plays run after run to its ending: training, rest, outings, guild, hunts, shop, story options and the fights of the trials. It costs no stamina.
- Every step is chosen by numbers: the gain on the screen, the chance to fail, the stamina and what is missing for the goal, with data from the game. It never confirms a dialog it does not know.
- Missing endings first, then missions and rewards, and one go at the endless trial with a high score. Between runs it upgrades the supporters with the items of the event.
- You can pick one of the two events, all endings only or a certain ending, and limit the time of a turn. The game keeps a run that is not finished, the next turn goes on with it.
- Missions and ending rewards that are done are claimed the same day, whatever the goal.
- An event that asks for a part of the story first waits, and the daily report says so. With "Unlock Events Early" on, APC opens it with the game's 提前体验, which changes the order of the story.
- An event that then wants a quest of its own (such as 开幕，狩猎盛典！) has it played (can be turned off). Its scenes are skipped or played as set for the side quests.
- If the page that opens is not the one of the event, nothing on it is clicked, you get a message and the next try is tomorrow.

**Stamina Potions**
- Expiring potions (凝萃原初水滴) are used before they run out.
- Normal potions (原初水滴) are not used by default. You can allow them when stamina is short and set how many to keep.

**Weekly Remnant, Crisis**
- Weekly Remnant claims its 3 rewards a week, with the boss chosen by the growth plan. If a character was waiting for that boss material, its rank rises the same day (with both rank-up settings on).
- Crisis plays the highest tier the team wins, stages not cleared yet first. In 12 stages the way between the waves is not proven yet (such as 外围清扫): auto leaves them out and the daily report says so, choose one by hand to try it. Turn on "First Clears of Lower Tiers" to do those of the lower tiers too.
- Crisis uses up its keys within the week by default. To save keys, set "Use of the Keys" to fixed runs.
- Open surprise stages are fought with their own keys, at most 2 fights a day ("Surprise Stages per Day", 0 for none), and never without enough of them.

**Main Quest Clears, Training**
- Finishes first clears and three stars of main quest stages, and the training lessons. Neither costs stamina.
- Stages far above your team's level wait, and lessons APC cannot do are skipped.

**Sunset Echoes (日渡尘影)** (off by default)
- Plays stage by stage, fills in missing stars and claims the rewards. Costs no stamina.
- Some stages need two teams. Run Team Setup once and APC builds the second one without touching your growth squads. Otherwise it uses the preset teams set under "Two Teams".
- Stops for the day after 3 fights without a gain ("Tries Without a Gain").
- Tells you when a two-team stage is stuck in a room it cannot win, or gives it up if you turn on "Give Up a Stuck Stage".

**Trial of the Stars** (off by default)
- Plays each trial once your level allows it, which unlocks higher map levels. Costs no stamina.
- The game raises the map level afterwards. By default APC sets it back.

**World Bosses** (off by default)
- Fights the 7 bosses of the open world every day, once each by default and up to 5 times ("Clears Per Boss"). The count is shared with Kibo Star-Link, and your own kills count too.
- Defeats them, or weakens and star-links them until it has enough of a kind, or only looks for special ones.
- A special one is never attacked: APC leaves and sends a screenshot.
- A boss that beats the team is left for the day, after two such days for a week. Bosses the story still closes off are skipped.

**Field Elites** (off by default)
- Fights as many as the daily, weekly and battle pass quests need. "Extra Elites a Day" adds more.
- Goes to both Newbud Valley (10 elites) and Fris City (8), the shortest way plus fight first. An elite that drops gear materials or particles your growth plan still lacks counts more. You can put one of the maps first.
- Elites more than 5 levels above the highest character of your team come last (you can change that): only if the others are not enough for the quests, the lowest level first. One that beats the team is left alone for 3 days, after another loss for 7. The log says which ones and why.
- "Weaken and Catch Boss" is off by default. When on, catchable bosses are weakened and caught.
- Does not fight when the whole team is low on health, and uses no revive items.

**Element Particle Sweep** (off by default)
- Defeats camps of wild kibo for element particles, the scarcest element first. It can also farm only what the growth plan still lacks, or the elements and target amount you choose.
- Before each camp it gets on the mount and looks for a special kibo nearby (about 10 s, not on the JP server yet). If one shows, nothing is attacked.
- After three camps in a row without a fight it goes somewhere else. A camp where other kibo stand is left at once, and the log says so.
- Turn on "Elites as well" to fight elites too (off by default): up to five times a day each, one gives about as much as six camps.
- Leaves camps alone where the big map marks a special kibo nearby. If the icon of one shows on the way, the settings under [Special Kibo](#special-kibo) decide.
- A fight only starts when every name plate in view was read and is an ordinary kibo. A plate that cannot be read stops the attacks in a fight as well.
- The last picture before a strike is searched for plates of more sizes, up to those right beside the camera (particle sweep, plain kibo of the shiny hunt). What it finds can only hold the strike back. Known limit: a faded plate, or one behind the menu, the map or the edge of the picture, can still be missed.
- A special kibo that its name plate tells at a camp (particle sweep, plain kibo of the shiny hunt) stops the strikes at once and is handled as you set it for special kibo, caught if you chose that, in the middle of a fight too. A special name alone, without the word SPECIAL or a marker, has to be read on a second picture first.
- Moves on after 15 seconds at a camp without progress. On a slow computer it looks at a minimum number of pictures first.
- By default the three highest-level characters fight, and your own squad is put back afterwards ("Use the combat squad").

## Homestead

APC visits the homestead every few hours ("Run interval", 4 by default) and does the following in one trip. Each part has its own switch.

**Collect and Farm**
- Collects everything. Plants what orders and cooking need first, then fills the fields by "Filler crops".
- Buys missing seeds with 闪亮的硬币 (homestead coins), within "Seed spending a day" and keeping "Coins to keep".
- "Buy out the daily seed packs" is off by default.
- Turns 批量购买 (batch purchase) off at the foot of the NPC shops and leaves it off: while it is on, every card that was tapped stays selected and is paid for with the next one.

**Fruit trees**
- Buys the fruit tree seeds that are sold only once and plants them on 良田.
- If no 良田 is free, it only clears ripe ordinary crops by default, and never a fruit tree.

**Cultivate fields** (off by default)
- Expands the homestead, cultivates fields, and places finished buildings and totems.
- Uses free ground only. It never moves or puts away what you placed. It looks for about 5 minutes at most, and goes on the next day if it found none.
- Fields, buildings and decorations share one limit of the game. Once it is reached, APC says so in the log and looks again after 3 days. Take some decorations back to make room.

**Food table, Kibo labour**
- Refills the table by what the working kibo eat, only with the "Foods to use".
- Sends the best idle kibo to work that lacks hands. Kibo in squads, on the ranch or used as mounts stay where they are.
- When all places are taken, nobody is swapped by default. "Balance the work types" and "Swap in better kibo (trial)" are up to you.
- A mine or other gathering building without a kibo is reported in the log once a day. The other home tasks check while they pass the building list; only what they missed by midday is looked up separately.

**Ranch**
- Free places get kibo that make the materials you lack.
- "Replace kibo on the ranch" decides who may be swapped on a full ranch. By default only kibo APC put there.
- Kibo listed under "Kept kibo" are never taken off, whatever the setting.

**Insights, Totems, Forge**
- Spends insight points every day.
- "Buy totems" is off by default. On, it buys the 10 totems at 5000 闪亮的硬币 each. "Upgrade totems" is off by default too and also needs "Cultivate fields".
- Forges 5 pieces of gear a week for the battle pass.

**Order board, Make order goods**
- Hands in orders that are ready and makes what the others lack, the quickest first.
- Orders that cannot be done within a week are replaced with the free refreshes.
- With materials to spare, it tops up star-link cards to the target stock and makes the mount saddles you do not have.
- Processed goods in stock are used for orders too. If you save them for buildings, switch "Make order goods" off.

**Cooking pot, Mill, Hatchery**
- The pot cooks the chosen recipe up to the target stock. The mill makes the flour and salt cooking needs, then grinds spare crops, keeping "Crops kept" of each.
- The hatchery starts with species your codex lacks, then those your kibo plan wants, then random eggs that may hatch a species you lack or never star-linked, the best chance first, then those best at homestead work. Each egg takes the cheapest white, green or blue card, and at least 20 of each kind are kept.

**Homestead coin guide** (off by default)
- Plants, mills and produces to earn homestead coins with gold dishes instead.
- It cooks them from two stars on. "One-star gold dishes too" is off by default: it grinds plain crops as well and sells one-star dishes, an estimated 180,000 coins more a day.
- "Sell boosted finished goods" is a switch of its own, off by default, and only works in this mode.

**Homestead loop mode** (in development, off by default)
- "Dry run": after each homestead task the log says how long each building runs and what it will lack first. It also counts the hours buildings stood still each day, and what orders and sales paid.
- It also names a mine without a kibo and what that costs a day. The daily report shows the real income beside the planned one.
- A dry run clicks and spends nothing. The homestead tasks and the coin guide run as before.
- "Run" (experimental; production, cooking, milling and the sale of marked-up goods have all run in the game): rows left free by orders, star bond cards and saddles are filled by the plan of the day; cooking and milling follow it as well. With "Sell boosted finished goods" on, handicrafts and gold dishes are sold by it too: what is marked up today goes, the rest waits for its day.
- What waited for days without a mark-up goes at the base price. So does, before the week ends, what next week's allowance has no room for, judged by what was really made in the last days. The dish picked for cooking and the foods allowed on the table are not sold.
- With "Wait for a mark-up" set to "Longer", goods wait more days before they go at the base price. Simulated over ten weeks this brought 1 to 2 % more, with almost no difference in the first month. The default is "Usual".
- The food table is kept fuller than in the other modes, with one full table of food in reserve. If the table would run empty before the next visit, it comes back as soon as the food is cooked.
- With "Food for the table" set to "Pick by itself", it picks the dishes that pay best for the kibo, and the farm sows some more of the crops they take. By default it only uses "Foods to use".
- The rest of the farming stays with the mode you use now.
- With "Exchange kibo on the ranch" set to "Only kibo APC put there", it looks through the ranch about once a week and exchanges APC's own kibo for ones that bring more home coins. Off by default.

**Sell the goods only for sale** (off by default)
- Sells mutated crops that cannot be eaten. Does not need the coin guide.

## Open World

**Open-World Collectibles** (off by default)
- Collects Astraxiom, Wumi, books, scenic points, facilities, world bosses, puzzles, kibo eggs and field chests to raise each region's exploration. "Categories" decides which.
- By default it finishes the regions with the least left first. It can also start with the least explored region, or follow the regions and order you choose.
- World bosses missing from your codex are caught, the others defeated. "World Boss Strategy" can be set to never use cards.
- Bosses that need main story progress are left for later. The region card on the overview names the quest they wait for.
- Building facilities uses your wood, ore and similar materials. A facility you lack materials for is skipped.
- If the game shows a region as incomplete, APC goes back for what it missed.

**Exploration challenges and minigames**
- Part of the exploration: played from easy to hard for three stars once the other collectibles are done. To leave them out, set "Exploration Challenge & Minigame Mode" to Disabled.
- Still being improved, some games and spots cannot be won yet. A spot lost 3 times in a row, or won with one or two stars, waits for a better solution in an APC update. Those with fights are also tried again when your 星识等级 goes up.
- A kind that the present solver nearly always loses gets one try a day until the solver is updated. Challenges you reset by hand are not held back that day.
- Where the game counts every challenge of a region as finished, those without a star in the record are played last, after everything that 探索度 still misses.
- When the game counts fewer of them as done than APC has recorded, APC looks at up to 3 tents a day and plays the ones without the tick of a finished challenge again.
- A round only counts as won when APC has seen its result page, a reward chest or the tick on the tent. If not, it is tried again later, 3 times at most until APC has a new method.
- For challenges with fights, the three highest-level characters step in and your squad is put back afterwards.
- 守护稻草人 (scarecrow) is left out for now: the current way to play it has never won.
- Four of the 阻止捣乱的地息灵 (mole) fields have wild kibo right beside the holes. They are left out for now, so that no special kibo is hit.

**Mount Auto-Feed**
- Puts dishes into the snack bag of a hungry mount. When the dishes run out, raw ingredients are not used by default.

**Astraxiom Offering**
- Offers newly collected Astraxiom and claims the level rewards.

**Field Chests** (off by default)
- Opens every chest in the chosen regions by default. With "Open All Field Chests" off, it stops at 10 a week.
- "Daily Respawns Only" checks only the spots that refill every day.

**Open-World Gathering** (off by default)
- Gathers what you choose, by default building materials and wild kibo eggs. What your orders lack is a choice too.
- What you chose is gathered once a day. When the homestead lacks a field material, a trip of at most 10 minutes fetches just that: never, on the maps you chose (default), or on every map that has it.
- The best route goes first; it can also follow the order of your list.

**Activate Teleports** (off by default)
- Walks to teleports that are not active yet and activates them.

**Exploration Calibration & Region Reset** (run by hand)
- Checks APC's records against the exploration shown in the game, or clears a region's records so it is scanned again. Your game progress is not touched.

## Kibo

### Special Kibo

- When an off-color, flash or star-color kibo is within 35 m (farther at the moment you get on the mount: seen up to 96 m, with a smaller icon), the game shows a coloured kibo icon with its distance. Every open-world task watches for it while walking and fighting, and stops attacking when it shows.
- For each of the three you choose "Catch it" (default), "Only notify" or "Stop and wait for me". "Catch it" walks there, throws star-link cards only, never attacks, then goes on with the task.
- "Shiny / Special Boss Guard" of Kibo Catching is "Abort Combat" by default. With "Weaken and catch", an off-color or star-color field elite, met on the way or gone to by a task, that cannot be caught because its HP is too high is first hit with normal attacks of the character on the field down to the HP it can be caught at (30%), then cards follow. APC measures what each hit takes, uses no skills and keeps your own kibo away. It does not hit while the name, the HP or the kibo around cannot be read, and leaves if one more hit might kill it. It can still die this way, and then it is gone. A flash one is not hit: its name is the ordinary one, so it cannot be told apart in the fight. This way has not caught one in the real game yet.
- One farther off is turned to on the mount, and its place and height are told from there before she gets off or flies to it. If the search was at the wrong place and it shows again, it is looked for once more at once, up to 3 times in half an hour.
- Close by and in a fight the icon gives way to the word SPECIAL above the kibo. APC knows both, and throws only while it sees one of them above the crosshair, so that no good card goes to an ordinary kibo next to it. With another kibo standing at the crosshair it aims at the marked one itself first, then tries other sides. If every side is blocked, it throws all the same while the house has room for two (that clears the way); with less room it leaves and asks you to make some. It keeps trying while the kibo is there, by default for up to 15 minutes and 15 cards (both can be changed, 0 is no limit), or down to the cards you keep. Without a time limit it also leaves after 12 rounds in a row without a card used up, for a stop, and 10 minutes before the daily reset.
- Before it goes to one it puts your own kibo away, which would attack it by itself. If that fails, it does not go near and tells you. On foot and in the air the way ends where a card reaches the kibo, never beside it, and at least 17 m from the place of a field elite.
- If it is the field elite itself, cards fly from 17 m only, outside the range it attacks at. At a rate of 0% at full HP none does: you are told, and it is left alone until the daily reset (04:00). A new one stands there after that, so its place is kept until then only.
- Every task that goes to fight a field elite stops 25 m off first, puts your own kibo away and looks: it walks up only if no marker of a special kibo shows, on every visit: a beaten elite is back after a minute, and the new one may be special too. Your own kibo joins the fight as soon as the ordinary name of the elite is read (it waits 3 seconds at most). No task goes to fight an elite that is known to be special.
- The place of one that was not caught is kept, also after a failed task or a restart of the game: the next task that teleports goes back to it first. Several are visited one after the other, those with a known name first, then the nearest; after 10 minutes no further one is begun, the next task goes on with them. Another special kibo met on the way is caught first, then it goes on to the place it was heading for. Up to 3 tries within a day, at least 10 minutes apart (at a field elite, three that never got to see a catch rate, for no way up to it or another fight, count as one). It ends when the kibo is caught or not seen at its place any more, or when your card limits stopped the catch. Two were still there after a restart and were caught 34 and 70 minutes after they were seen; how long they stay at most is not known.
- At a rate of 0%, or one that cannot be read, no card is thrown. When 5 cards in a row come back without touching it, APC leaves too and tells you.
- You can set which cards to use and how many of each to keep. The 幻彩 card is never used: each card is told by its picture, and a last one that is not recognised is not thrown. It flies or teleports to one on another level, such as a floating island. One that flies too high to reach is reported to you with distance and direction, and tried only once more.
- If more special kibo stand near, the next one is caught before it moves on.
- A boss can be off-color or star-color itself: its name is read off its HP bar before the first hit (if it cannot be read, for up to 3 seconds). A special one is left at once and you are told, or caught as described above with "Weaken and catch".
- During a boss fight the game hides the icon, and it shows again afterwards. When farming a boss, APC waits a few seconds after each one, looks again, and deals with a special kibo first.
- For rare kibo (珍迹) the default is "Only notify". "Weaken, then catch" looks at the success rate first and throws at once if it is high enough; only if not, it hits the kibo lightly. It can die this way, and then it is gone. Its plate has no mark, only the name of its species: when the kibo hunts, the collection or the particle sweep read that name, this setting decides too. They throw none of their own cards at it and do not attack it.
- The flash kibo seen so far (库库尔, 萤萤, 木灵苞, 岩甲蜥) had their plain name on the plate, only the word SPECIAL above it gives them away. Before the particle sweep and the minigames with strikes attack a kibo, they look at that place: with the word there, or with the place behind an icon or outside the picture, it does not count as an ordinary one.
- "Enemies that cannot be told apart" decides what to do with the rest, for every fight in the open world.
- "Fight as usual" (default): attacks when nothing looks special. The chance of hitting such a flash kibo is below 0.1%.
- "Strict": attacks only enemies the game data says can never be special, or camps where APC got on the mount and looked first without the icon showing (no guarantee). The price: Field Elites are skipped all day, the particle sweep takes about 20 s more per camp, and many story fights, chests, puzzles and minigames are skipped.
- Minigames that need strikes are begun only after such a look at the place, and left if the icon shows.
- One exception: while APC leaves, the game's own auto battle may hit what stands next to you.

**Kibo Catching**
- By default it fills codex gaps: species you lack come first, and those you own but are known never to have star-linked (the exploration panel counts only star-linked ones). 20 a week, spread over the days.
- Goes only to camps where kibo can really be caught. Camps far above your team's level are left out, and the level on the name plate is checked before a card is thrown.
- Also sees species you have never caught (their name plate has no card icon, they are known by name), and goes for the ones missing from your codex first.
- Species marked "(not in the wild)" in the options come only from eggs, evolution or events.
- "Targeted Species / Boss Farm" keeps catching one species and its evolution line (e.g. 森彩灵蝶). Wild ones are only caught with cards, never attacked. Bosses have to be weakened first.
- With "Farm Action" set to "Shiny hunt", the four butterfly species are cleared when they are surely plain, so they respawn. Everything else is caught with cards. She looks for special kibo from the mount first; on the JP client nothing is cleared for now. If all that keeps her from it is one name plate behind a button or at the edge of the picture, she turns the view once and reads again before it is a card.
- With "Cheapest" as the card, a better one is used when the success rate is too low, up to blue.
- No card is thrown at a rate of 0%: a better card is tried first; if it is still 0%, or the game says the HP or the level is too high, this kibo is left (a boss is weakened further). At a rate that cannot be read, one card at most.
- Before every card for an ordinary kibo it looks whether a special one is in sight (its icon, its name plate, the word "SPECIAL"). If so, the ordinary one gets no more cards and the special one is handled as you set it for special kibo. That includes flash kibo, which have a plain name with "SPECIAL" above it. A mark of the last day on the big map only stops attacks, not cards. A 珍迹 kibo is told here by its name plate only, not by its icon. Cards thrown in minigame strongholds are not covered.
- When 5 cards in a row come back without touching the same kibo, APC goes on to the next place. After more than 20 cards in a row without a catch, when their rates promised several, something is probably wrong: no more are thrown that day, and you get a message. Special kibo are counted apart. The number is a setting of Special Kibo, 0 never stops.
- "Card Reserve" of each card is kept. Catching stops when cards run short.
- With a full kibo box nothing can be caught and no egg hatched: no task throws cards any more, bosses are only beaten, the round of the collecting task ends at once, a special kibo is left where it is, and a message asks you to make room. APC looks again every two hours and goes on once there is room.
- When the kibo box is nearly full, the last slots are kept for special kibo ("Special Kibo > Free slots kept for special kibo", 5 by default, 0 keeps none): only special kibo, 珍迹 and the first catch of a species go in. The very last slot is only for special kibo and 珍迹: nothing else is caught then, and no hatched egg is taken. If you have 珍迹 caught, one more slot is kept until the rare kibo task is done for the day. From 20 free slots on, what only fills a number stops first: the daily and weekly catch targets, and eggs that cannot hatch a new species. Kibo Box Organizer counts the slots every day; while it is off, a task about to catch kibo or take eggs counts them itself, about once in 30 hours; with many slots free it only looks at the first box and the last ones.
- Before going to a boss, APC reads on the big map how many fights are left today, so your own kills count too. A boss with none left is skipped for the day. The particle sweep and Field Elites do the same.
- From a special boss APC retreats at once and tells you. It can also be set to throw cards only.

**Kibo Collection** (off by default)
- Star-links every species once, then up to five of each (the first five pay 星识经验). For the exploration panel alone, set Catches per Species to 1.
- A hatched kibo counts as one star-link of its species; whether an evolved one does is not known yet. The first run reads the count of each species from the codex, about 10 seconds each.
- Goes first where the most species never star-linked are for the least travel, those that raise 探索度 most before others. On the way it only hits back at enemies it can confirm as ordinary.
- With several maps it starts with the one that brings more new species a minute ("Map Order").
- While wild kibo eggs can still hatch a species never star-linked, it picks up those close to a stop, and the others in the time left ("Pick Up Wild Kibo Eggs", can be turned off). Once the eggs hatch too few new species for the minutes they take, it leaves them and ends the round early; the gathering task still picks eggs up.
- 环影猴, 铁鬃霸主 and a few others exist in the wild only as a world elite or boss. Others, 钻山蜥 and 炎晶甲 for example, have camps and an elite. With "Catch New Kibo from World Bosses" on, one never star-linked is fought down to the HP it can be caught at and then caught; those with camps only after three visits there brought no catch. Once per species, two tries a day at most, each uses up 5 purple or gold cards at most, and all bosses together 10 a day ("Cards a Day for World Bosses"; off by default).
- "Species First" can put the hardest to get first: no egg, few camps, many points of 探索度. With too few places in the kibo boxes, the easy ones get no card as long as a harder one is still to be looked for. The default stays the fastest first.
- The kibo of some camps change: by day and by night, and once 群星的试炼·一 is done evolved ones such as 炎灼角羊 and 霜灵偶 appear there. Until then the log says so.
- 尖牙虎, 炎豹 and others attack by themselves: they are star-linked from outside the range at which they notice you.
- When the lock lands on a kibo beside the wanted one that has all its catches, the aim moves on to the plate of the wanted one. Without it in sight she looks round once more, and the species stays wanted for the run.
- Keeps 20 cards of each kind by default. Once done it stays home; what is left and why is in the log.
- Kibo far too strong for your team are left until it has grown or the map level is lower.
- Stops with 1 free slot left in the kibo boxes, it is for special and 珍迹 kibo.
- Leaves out species that are only a world boss, and 珍迹 kibo.

**Rare Kibo (珍迹)**
- Looks every day whether the big map tells of a 珍迹 kibo (星云伊欧 in 新芽山谷, 绒心布里尼 in 弗利斯城邦, new on Mondays and Thursdays) and sends you one message when there is one.
- With "When One Appears" set to "Look for it" it goes from place to place, the ones near a teleport first. What it does with a kibo it finds is set in [Special Kibo](#special-kibo). It stops looking once the two of the week are caught. The map does not always tell: for a species you never star-linked it visits the places once per refresh even without a notice.

**Kibo Duel**
- Challenges duelists you have not beaten, claims region level rewards and does the daily and weekly duels.
- A duelist who beat you twice waits until your deck is stronger or a week has passed. With nobody left to beat, APC starts a duel and gives up, which counts too.
- You can pick the region to challenge first; the others follow when nobody is left to beat there.
- When the next region level opens with a side quest 强者对决, APC plays that quest (not proven in the live game yet). The dialogues of these quests are skipped, their answers included. What it cannot do is in the daily report, with what is left for you.

**Kibo Box Organizer** (off by default)
- Looks through every box once a week and lists the 20 kibo most worth keeping in the log: why, and in which box, row and column.
- Locks kibo worth keeping: special ones, crowns, gold factors, high grades in the recommended stats, and training partners for the kibo you use. It never unlocks any.
- "Auto Release" is not available yet, for now it only lists: the kibo that could go by your highest grade, how many of a species stay and the most per run.
- Training partners all stay by default; you can choose to keep only those of planned kibo. The list tells how many each choice would let go.
- Kibo that are locked, special, crowned, valuable, in use, still planned or not read clearly are never on that list.

**Kibo Codex**
- Reads the codex every week. Hatching, catching and the shops use it to fill gaps.

**Kibo Skill Survey** (off by default)
- Casts kibo skills in a commission without spending stamina, for the codex cast tasks and their 尤尼.
- Uses the empty squad you choose and switches back to your own afterwards.
- Kibo houses may have any name; if the kibo list does not open it says so with a screenshot and tries again after 30 minutes, three times a day at most.

## Growth & Planning

**Growth Plan**
- Works out what your team still needs and how many days that takes. Daily Commissions, Weekly Remnant and the shops go by it. It only reads and spends nothing; while Growth is off it says that nobody carries the plan out.
- Plans the current team by default, or up to four characters you choose.
- "Plan the better squad" is off by default. With it on, materials are also gathered for the characters Team Setup suggests raising.

**Open Boxes**
- Opens all random and fixed boxes.
- Select boxes stay closed by default, because the choice is final. Set to "By plan", they are opened for what you lack. Boxes that offer a character or gear are never opened.
- 恒光之蛋·自选 is opened only for a kibo you never owned that you cannot get another way. One that other eggs hatch too is picked only if you set it as a combat or labour goal in the kibo plan yourself. If nothing fits, the box stays closed. To pick those eggs yourself, turn off "Open 恒光之蛋·自选 by Plan Too".
- A 星赐 that no box was opened for and that was not made still counts as missing in the growth plan and is farmed. The log names the box, or the smaller 星赐, that would give it, and why that was not done.
- When the gear or runes of a character, or the bag, could not be read in full, the select boxes concerned wait. "Boxes: not read" on the Overview and on the page of the task names who and which piece. For what ranks after a member of the next team that was not read they wait as long as that takes; making runes waits 3 days at most.

**Growth** (off by default, spends experience items and 尤尼)
- Levels one character, one 灵子 and one kibo a day for the activity quests, then raises the characters and kibo of the team to the target level, the lowest first. Automatic aims for the recommended level of your stages (default) or for the current level cap.
- Gear, 灵子 and 星赐 have their own switches, all off by default. 星赐 gives the runes of the current rank only. While one of them is not in the bag it gives none and never presses the game's button 补齐材料; the log names the rune. With "Team 临阶" also on, a character with all five runes rises to the next rank, its reward is claimed and the next runes follow. This cannot be undone and spends 尤尼 and boss materials. Ranks after VI also take boss materials, spent only with "临阶 with Boss Materials" on.
- Gear is raised in the order guides advise: weapon, earring and ring of the damage dealer and the rings of the others first, the rest later. Pieces the recommended set will replace are not raised all the way. The growth plan gathers materials in the same order.
- With 一键装备 set to "Wear the plan", team members put on recommended pieces from the bag when, by calculation, the squad is no weaker for it. A set taken off goes to the member who can use it. Crit rate and crit damage are read from each member's 详情 page; if that fails an estimate is used, and the log says which. This costs nothing and never smelts. The log and the daily report say why a piece was put on: from which level on it is better than the old one. A screenshot with the piece on is kept in the log folder, UID and nickname blacked out. When a change brings next to nothing now and the next step is clearly worth more, the materials are kept for that step. If a piece cannot be put on in two runs in a row, its materials go to other gear and the daily report says so. A piece worn by a character outside the team is only named in the daily report, unless "Planned gear worn outside the team" is set to "Give it to the team". By default nothing is changed; the daily report names the pieces left in the bag, roughly what they would bring and which materials are missing.
- Always keeps the amounts you set.

**Kibo Plan**
- Lists which kibo to catch and raise next and what that takes. It only calculates.

**Kibo growth** (off by default, spends 尤尼 and growth items)
- Does 源脉, factor fruits and factor mutation for your battle kibo by the plan, keeping at least 200,000 尤尼. Of the factors the game recommends, only 优良 and 卓越 fruits are fed by default; you can change that. You can limit it to the kibo of the damage dealer, and set the last 源脉 stage. With the whole team, the damage dealer's kibo comes first: what it takes up to its next 源脉蜕变 is kept before the others get any.
- 源脉, factor fruits, factor mutation and "Evolve" are not open on JP yet.
- 源脉 comes after the characters: the 尤尼 their levels, 灵子, gear and 星赐 still need is kept first. A kibo that is about to be replaced gets no 源脉. When 回响 or 源脉果 are short it does not press, and the daily report says how many are missing.
- "Evolve" is off by default because it cannot be undone.
- Potential fruits are off by default because a fruit cannot be taken back: 波力果, 命灯笼 and the like go to the kibo your team carries, only for potentials the game recommends, attack first, up to the grade the kibo plan aims at, one a day at most. The fruit, its count, the grade and the gain of the preview are checked first; if anything differs nothing is fed. It is not open yet, switched on it uses up no fruit.
- Potential training is off by default: spare ordinary kibo of the same form are the partners, and they are gone afterwards. Locked kibo, the species you never release and those the codex or the homestead still need are left alone. So are wild ones caught at level 20 or higher, unless you allow them: only at the level of a wild camp and with 0 exp does one count as never raised. Beside the battle kibo you can name others to train, by name and place; if a line is wrong or another kibo stands there now, nobody is trained and the log says why. It is not open yet, switched on it uses up no kibo.

**Character Affinity**
- Claims affinity rewards and gives gifts to the characters who like them.
- "Buy gifts" is off by default. On, it buys missing gifts with 闪亮的硬币, at most 80,000 a week and keeping 100,000.

## Shops

What is spent cannot be got back, so buying is off by default: look at the classes to buy, then turn it on.

**Shops** (off by default)
- Visits 危机讨伐, 日渡尘影, 星轨兑换 and 闪亮奇珍 every day, each with its own switch and classes to buy.
- Gacha tickets first, then goods with a purchase limit in the order you set. The weekly 潜能训练补给 of 危机讨伐 come before the monthly 灵粹. 灵粹 that your growth plan lacks are counted into it once bought, so the commissions of that day do not farm them again.
- For the last species never star-linked, 危机讨伐 can buy eggs ("Eggs for species never star-linked", off by default): with 5 of them or fewer left, one egg a day that is most likely to hatch one, and none while the last one is not hatched yet. Tickets and 潜能训练补给 come before it, 灵粹 wait until its 钥晶片 are there.
- 回归的星轨 are not spent by default, they stay for the tickets you choose. Name other goods under "Goods to buy at 星辉重聚" to have APC buy them.
- Before common goods (灵粹, experience, star bond cards) are bought, enough for the better goods of the next refresh stays: 1,650 游离的星轨, 660 晦影星沙, 92 钥晶片, up to 320 shells. Each shop has a switch for it.
- 闪亮奇珍 spends at most 50,000 闪亮的硬币 a week by default (tickets not counted) and keeps 20,000. The weekly 原初水滴 is bought here with coins. With the homestead coin guide on, the weekly growth goods come first, and your classes to buy get what is left of the weekly limit once those are bought. Goods that are sold out are remembered until their limit refreshes (daily, weekly, monthly or never), so the shop is not searched for them every day. It is read in full again once a week, after a change of the shop settings, and after an update that changed the shops.
- The event shop (星光商店) spends the event's 流光棱片 in the order you set, and you can name goods it should buy before all others. One of these choices is what your growth plan is short of, such as 灵粹: it buys only as many as the plan lacks, and the daily commissions then stop farming them. On the first day it buys only the goods you named (not those behind what the growth plan is short of) and lists the rest, so you can still change the order. It saves for the next goods it cannot pay yet, except in the last two days. If it cannot read how many of some goods are left, it buys nothing that comes after them that day. It does not wait for locked goods, unless you put them first: then it keeps the 流光棱片 and tells you once what unlocks them.
- Never buys goods without a limit, vehicles or the 幻彩 star-link card.
- If a purchase cannot be confirmed, it looks at the page once more. If that does not tell either, nothing is counted and the next visit checks it before buying.

**Special Exchange** (off by default)
- Trades 精致的贝壳 (shells) for limited goods every week. "Shells to keep" sets a reserve.
- "What the growth plan lacks first" is on by default: 灵粹 your characters lack come first. 回响 are bought early only for the kibo you raise, the others with what is left at the end.

**World Shops** (off by default)
- Walks to the town shops and the travelling merchant and buys limited goods with 尤尼, after setting aside what growth needs.
- Homestead materials and experience items are only bought when you lack them. Purple accessories and books are not bought by default.

## Main Story

**Main Story** (in development, off by default)
- Advances the main story in idle time: only when no other task is due, and it gives way after the step at hand.
- Follows the quest like a player, talks, fights and hands items in. Scenes are skipped by default, or played with the game's AUTO (one talk of a side quest played to its end in the live JP game).
- A step it cannot do (story dungeons, puzzles, lost fights, missing items) is left after a try or two. "Progress" names the step and what to do by hand, and you get a message.
- Once you have done that step, or tick "Try Again", it goes on.
- Does not change your team.

**Side Quests** (in development, off by default)
- Advances the 长路余音 side quests you have accepted, first those it can finish by itself, then by reward.
- Scenes of side and event quests are skipped by default, or played, set apart from the main story.
- Hands in what a quest asks for when it is in the bag. Missing items and steps it cannot do (photos, kibo duels, story dungeons) leave a screenshot and are tried again the next day.
- A quest without progress in 3 tries waits for the next day too.
- Afterwards it tracks the side quest you had tracked before.
- Does the quests of the 活动任务 tab first (not yet tried in the game, can be turned off); 「星冕杯」 大赛 is left to you, with one reminder.
- World Trials are handled by their own task.

## Tools

Press Start and they run once.

- **One-Click Presets**: Casual Dailies, Full-Auto Farming and Overnight Shiny Hunter. "Preview Only" lists what would change. Accounts, notifications and spending settings are never touched, and neither Growth nor the shops are switched on.
- **Team Setup**: builds the two strongest squads at your characters' present levels and picks a kibo for each member. Squad 1 fights by default ("Active squad"). If raising someone would make a better squad, the log only tells you whom. You can enter your own lineup, change the kibo only, preview, or restore the last kibo. Kibo at work in the homestead are left there by default.
- **Game Settings Calibration**: sets graphics, minimap and so on the way APC needs them. Runs by itself at the first login on a new device.
- **Device check**: checks connection, resolution and screenshot speed, and tells you what to change.
- **Full-map Stroll**: rides across the maps, notes chests and tells you about special kibo. It gathers and opens nothing and only fights back when attacked. With its switch on, it runs once when APC is idle.
- **Feedback Pack**: packs the log, error records and changed settings into a zip without your UID and keys. Nothing is uploaded, you send it yourself.

## Interface

- "Now running" on the overview shows the current task, its step and what comes next. If APC stopped by itself, it says why and what to do.
- The dashboard shows stamina, activity, currencies and progress. Cards without data yet are left out; press "All" to see them, the choice is remembered.
- Desktop apps for Windows, macOS and Linux, a web mode and Docker. APC updates itself, tries the system proxy when the direct way fails, and says why if an update did not work.
- Settings can be exported and imported when you change computers, without accounts and keys.
