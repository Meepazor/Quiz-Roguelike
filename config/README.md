# Config guide

These files are shared by every question set. Restart the game after changing one.
If something is wrong, that entry is skipped and the title screen says which one and why.

| File | What it holds |
|---|---|
| `game.xml` | Health, skill points, chances, Hard mode, level strength |
| `relics.xml` | Relics that can turn up in the shop, from elites and in events |
| `items.xml` | One-use items for fights |
| `traits.xml` | Powers for bosses and elite enemies |
| `enemies.xml` | Enemies and bosses for levels where a set has none of its own |
| `events.xml` | Things that happen between fights |
| `scholars.xml` | Characters to play as |
| `challenges.xml` | Options that make a run harder |
| `achievements.xml` | Goals, which can unlock scholars and challenges |

To switch a feature off, set its number to 0 in `game.xml`: `events chance`, `elites chance`,
`recall questions` (memory tests) or `player item_slots`.

## Files for one question set

Next to `question_sets/Space.xml` you can put `Space.enemies.xml`, `Space.relics.xml`, `Space.items.xml`
and `Space.events.xml`. Relics, items and events are added to the shared ones. Using the id of a shared one
replaces it; a relic or item with only a new name and description keeps its effects. TRUE RANDOM uses the shared ones.

## Gaps from the notes

Memory tests, event tests and Library practice are made from `mainText`. What gets covered up, in order:

1. an answer to one of that category's questions, if it appears in the sentence
2. words in `<b>bold</b>` (up to 5 words)
3. in sentences with neither, a number, a name or a longer word picked automatically

So the best way to choose what is tested is to put it in bold. Sentences under 4 words are skipped.

## Effects: relics, scholars, challenges, events

Written as `<effect type="attack" value="3" />`. An entry can have several.
"Multiplies" means 1.1 is 10% more and 0.9 is 10% less.

| type | needs | what it does |
|---|---|---|
| `attack` | value | Extra damage for every right answer |
| `attack_random` | min, max | Random extra damage |
| `first_strike` | value | Extra damage on the first hit of a fight |
| `streak_attack` | value, max | Extra damage for each right answer in a row, up to max |
| `streak_multiplier` | every, value | Every so many right in a row, multiplies damage |
| `damage` | value | Multiplies your damage |
| `low_health_damage` | value | Multiplies your damage below half health |
| `new_question_attack` | value | Extra damage the first time you ever get a question right |
| `missed_question_attack` | value | Extra damage on questions you have got wrong before |
| `quick_attack` | value, within | Extra damage if you answer within so many seconds |
| `patient_attack` | value, after | Extra damage if you wait at least so many seconds |
| `recall_attack` | value | More attack for each right answer in a memory test |
| `health` | value | Extra health |
| `heal` | value | Heals on every right answer |
| `damage_taken` | value | Multiplies damage you take |
| `dodge` | chance | % chance to avoid an attack |
| `thorns` | value | Damages enemies that hit you |
| `shield` | value | Absorbs this much damage each fight |
| `revive` | value | Once a run, survive with this much health |
| `wrong_stun` | value | Multiplies how long wrong answers stun you |
| `forgive` | value | Wrong answers each fight that do not stun |
| `keep_streak` | | Wrong answers do not end your streak |
| `start_stun` | value | Enemies start stunned for so many seconds |
| `stun` | value | Right answers stun for so many seconds |
| `wait_for_answer` | | Enemies wait for your first answer |
| `eliminate` | chance | % chance that a question has one wrong answer removed |
| `random_chance` | value | Added to the % chance of a question you did not select |
| `item_chance` | value | Added to the % chance of an item after a fight |
| `item_slots` | value | Extra items you can carry (the fight screen shows up to 8) |
| `points` | value | Extra skill points for each win |
| `elite_chance` | value | Added to the % chance of elites. Only works on scholars and challenges |
| `enemy_health`, `enemy_damage` | value | Multiplies enemy health or damage |
| `enemy_interval` | value | Multiplies the time between enemy attacks |

## Effects: traits

| type | needs | what it does |
|---|---|---|
| `damage_taken`, `damage`, `health` | value | Multiplies damage it takes, damage it deals, or its health |
| `interval` | value | Multiplies the time between its attacks |
| `block` | value | Takes this much less from every hit |
| `rage` | start, multiply | Attack starts multiplied by start, then by multiply after each wrong answer |
| `drain` | every, multiply | Every so many attacks, heals by a multiple of the hit instead |
| `thorns` | value | Right answers cost you health |
| `ignore_hits` | value | Avoids your first hits |
| `regenerate` | value | Heals this much a second |
| `heal_on_wrong` | value | Heals when you answer wrong |
| `asks_missed` | value | Asks any unlocked question, and ones you get wrong far more often |
| `own_category` | | Only asks about the current category |
| `reshuffle` | seconds | Shuffles the answers every so many seconds |
| `stun_immune` | | Cannot be stunned |
| `no_bonuses` | | Attack and health bonuses from questions do nothing |
| `no_items` | | You cannot use items |

## Actions: items

Written as `<action type="heal" value="30" />`.

| type | needs | what it does |
|---|---|---|
| `notes` | | Pauses the fight and opens the question's notes |
| `clue` | | Shows the matching line of the notes with the answer covered |
| `eliminate` | value | Removes this many wrong answers |
| `heal`, `shield` | value | Heals, or absorbs damage |
| `stun` | value | Stuns the enemy for so many seconds |
| `cure` | | Ends your stun |
| `skip` | | Swaps the question |
| `boost` | value | Multiplies your next hit |
| `forgive` | value | This many wrong answers do not stun |

## Stats: achievements

`fights`, `wins`, `losses`, `correct` (right answers), `streak` (best in a row), `flawless` (fights with no wrong
answer), `elites`, `bosses`, `hard_wins`, `nohints_wins`, `speedrun_wins`, `challenge_wins`, `most_challenges`
(in one win), `recall_right`, `recall_perfect` (gap questions), `events`, `items` (used), `days` (played on),
`mastered`, `mastered_percent`.
