"""Loads the files in config/, makes gap questions from the notes (mainText), and works out
progress from the logs. Nothing in here draws anything. See config/README.md for the XML."""
import random
import re
import xml.etree.ElementTree as ET
from functools import lru_cache

BOLD_TAG = re.compile(r"(</?b>)", re.IGNORECASE)

def plain(text):
    return BOLD_TAG.sub("", text)

def markup(element):
    """Text of an element, keeping any <b> and <br/> inside it as plain characters."""
    if element is None:
        return None
    out = element.text or ""
    for child in element:
        inner = markup(child)
        out += "<br/>" if child.tag == "br" else f"<b>{inner}</b>" if child.tag == "b" else inner
        out += child.tail or ""
    return out

def bold_runs(text, bold=False):
    """Split into (text, is it bold) pieces, and whether bold is still on at the end."""
    runs = []
    for part in BOLD_TAG.split(text):
        if BOLD_TAG.fullmatch(part):
            bold = part[1] != "/"
        elif part:
            runs.append((part, bold))
    return runs, bold

def number(text):
    value = float(text)
    return int(value) if value.is_integer() else value

# ---------- config files ----------
# type: the attributes it needs
EFFECTS = {  # relics, scholars, challenges and events
    "attack": ["value"], "attack_random": ["min", "max"], "first_strike": ["value"],
    "streak_multiplier": ["every", "value"], "streak_attack": ["value", "max"], "damage": ["value"],
    "low_health_damage": ["value"], "new_question_attack": ["value"], "missed_question_attack": ["value"],
    "quick_attack": ["value", "within"], "patient_attack": ["value", "after"], "recall_attack": ["value"],
    "health": ["value"], "heal": ["value"], "damage_taken": ["value"], "dodge": ["chance"], "thorns": ["value"],
    "shield": ["value"], "revive": ["value"], "wrong_stun": ["value"], "forgive": ["value"], "keep_streak": [],
    "start_stun": ["value"], "stun": ["value"], "wait_for_answer": [], "eliminate": ["chance"],
    "random_chance": ["value"], "item_chance": ["value"], "item_slots": ["value"], "points": ["value"],
    "elite_chance": ["value"], "enemy_health": ["value"], "enemy_damage": ["value"], "enemy_interval": ["value"]}
TRAIT_EFFECTS = {  # enemies
    "damage_taken": ["value"], "block": ["value"], "damage": ["value"], "interval": ["value"], "health": ["value"],
    "rage": ["start", "multiply"], "stun_immune": [], "no_bonuses": [], "drain": ["every", "multiply"],
    "thorns": ["value"], "ignore_hits": ["value"], "regenerate": ["value"], "heal_on_wrong": ["value"],
    "asks_missed": ["value"], "own_category": [], "reshuffle": ["seconds"], "no_items": []}
ACTIONS = {  # items
    "notes": [], "clue": [], "eliminate": ["value"], "heal": ["value"], "stun": ["value"], "shield": ["value"],
    "cure": [], "skip": [], "boost": ["value"], "forgive": ["value"]}
STATS = ("fights", "wins", "losses", "correct", "streak", "flawless", "elites", "bosses", "hard_wins", "nohints_wins",
         "speedrun_wins", "challenge_wins", "most_challenges", "recall_right", "recall_perfect", "events", "items",
         "days", "mastered", "mastered_percent")

GAME = {  # used for anything game.xml leaves out
    "player": {"health": 100, "wrong_stun": 5, "item_slots": 4},
    "skills": {"attack": 3, "health": 15, "random": 5, "initiative": 1},
    "questions": {"random_chance": 20, "pool": 3, "pool_hard": 4, "missed_weight": 2},
    "hard": {"health": 1.25, "damage": 1.15, "interval": 0.85},
    "wildcard": {"chance": 5, "bonus": 10, "colour": "#000000"},
    "home_enemy": {"damage": 1.2},
    "recall": {"questions": 3, "attack": 2, "item": True, "practice": 10},
    "elites": {"chance": 20, "points": 1, "item": True},
    "events": {"chance": 35},
    "items": {"drop_chance": 15, "price": 1},
    "mastery": {"right": 3},
    "notes": {"fold_lines": 12, "show_when_wrong": True}}
LEVELS = {1: (134, 5, 8, 2.4), 2: (195, 6, 8, 2.8), 3: (254, 7, 9, 3.0),  # health, min and max attack, interval
          4: (360, 8, 10, 3.6), 5: (459, 8, 11, 3.8), 6: (648, 9, 11, 4.2)}

class Content:
    """Everything from config/. Mistakes are collected in problems instead of stopping the game."""
    def __init__(self, folder):
        self.folder, self.problems = folder, []
        self.game = {section: dict(values) for section, values in GAME.items()}
        self.levels, self.beyond = dict(LEVELS), (150, 0.5, 0.3)
        self.read("game.xml", self.load_game)
        self.traits = self.load("traits", TRAIT_EFFECTS)
        self.relics = self.load("relics", EFFECTS)
        self.items = self.load("items", ACTIONS, "action")
        self.events = self.load("events", EFFECTS, build=self.event)
        self.achievements = self.load("achievements", {}, build=self.achievement)
        self.scholars = self.load("scholars", EFFECTS, build=self.unlockable)
        self.challenges = self.load("challenges", EFFECTS, build=self.unlockable)
        self.enemies, self.bosses = [], []
        self.read("enemies.xml", self.load_enemies)

    def problem(self, text):
        print("Config:", text)
        self.problems.append(text)

    def read(self, name, use, folder=None):
        path = (folder or self.folder) / name
        if not path.exists():
            if folder is None:
                self.problem(f"config/{name} is missing")
            return
        try:
            use(ET.parse(path).getroot())
        except Exception as error:
            self.problem(f"{name}: {error}")

    def load(self, kind, effects, tag="effect", build=None, folder=None, prefix=""):
        """id -> record, from <kind>.xml. A record that is wrong is left out."""
        out, name = {}, f"{prefix}{kind}.xml"

        def use(root):
            for element in root.findall(kind[:-1]):
                key = element.get("id") or element.findtext("id")
                try:
                    if not key:
                        raise ValueError("no id")
                    record = dict(element.attrib, id=key)
                    # question sets use <name> and <description> elements for their relics
                    record["name"] = element.get("name") or element.get("title") or markup(element.find("name")) or key
                    record["desc"] = element.get("desc") or markup(element.find("description")) or ""
                    record["effects"] = self.effects(element, effects, tag)
                    out[key] = build(element, record) if build else record
                except (ValueError, KeyError, TypeError) as error:
                    self.problem(f"{name}, {key or 'something'}: {error}")
        self.read(name, use, folder)
        return out

    def effects(self, element, allowed, tag="effect"):
        out = []
        for e in element.findall(tag):
            kind = e.get("type")
            if kind not in allowed:
                raise ValueError(f"unknown {tag} '{kind}'")
            missing = [a for a in allowed[kind] if a not in e.attrib]
            if missing:
                raise ValueError(f"{kind} needs {', '.join(missing)}")
            effect = {"type": kind, **{a: number(e.get(a)) for a in allowed[kind]}}
            if effect.get("every", 1) < 1:
                raise ValueError(f"{kind}: every must be at least 1")
            out.append(effect)
        return out

    def load_game(self, root):
        for section, values in self.game.items():
            element = root.find(section)
            for key, usual in values.items():
                given = element.get(key) if element is not None else None
                if given is None:
                    continue
                try:
                    values[key] = (given.lower() == "yes" if isinstance(usual, bool)
                                   else given if isinstance(usual, str) else number(given))
                except ValueError:
                    self.problem(f"game.xml, {section}: {key}='{given}' is not a number")
        levels = root.find("levels")
        if levels is not None and levels.find("level") is not None:
            self.levels = {int(e.get("number")): tuple(number(e.get(a)) for a in ("health", "min_attack", "max_attack", "interval"))
                           for e in levels.findall("level")}
            beyond = levels.find("beyond")
            if beyond is not None:
                self.beyond = tuple(number(beyond.get(a)) for a in ("health", "attack", "interval"))

    def level_stats(self, level):  # levels past the last one listed carry on from it
        known = max((n for n in self.levels if n <= level), default=min(self.levels))
        health, low, high, interval = self.levels[known]
        extra = max(level - max(self.levels), 0)
        more_attack = int(self.beyond[1] * extra + 0.5)
        return (health + self.beyond[0] * extra, low + more_attack, high + more_attack, interval + self.beyond[2] * extra)

    def unlockable(self, element, record):
        if record.get("unlock") and record["unlock"] not in self.achievements:
            raise ValueError(f"unlock: there is no achievement '{record['unlock']}'")
        for item in filter(None, record.get("item", "").split(",")):
            if item != "random" and item not in self.items:
                raise ValueError(f"there is no item '{item}'")
        if record.get("relic", "random") != "random" and record["relic"] not in self.relics:
            raise ValueError(f"there is no relic '{record['relic']}'")
        return record

    def achievement(self, element, record):
        if record["stat"] not in STATS:
            raise ValueError(f"unknown stat '{record['stat']}'")
        return dict(record, at_least=number(record["at_least"]))

    def event(self, element, record):
        record.update(text=markup(element.find("text")) or "", choices=[])
        for c in element.findall("choice"):
            outcomes = []
            for o in c.findall("outcome"):
                if o.get("item") and o.get("item") not in self.items:
                    raise ValueError(f"there is no item '{o.get('item')}'")
                outcomes.append({"on": o.get("on"), "chance": number(o.get("chance", "1")), "text": o.get("text", ""),
                                 "points": int(o.get("points", 0)), "relics": int(o.get("relics", 0)),
                                 "item": o.get("item"), "items": int(o.get("items", 1 if o.get("item") else 0)),
                                 "lose_item": o.get("lose_item") == "yes", "fights": int(o.get("fights", 0)),
                                 "effects": self.effects(o, EFFECTS)})
            test = int(c.get("test", 0))
            needed = {"right", "wrong"} if test else {None}
            if not needed <= {o["on"] for o in outcomes}:
                raise ValueError(f"choice '{c.get('label')}' needs an outcome"
                                 + (" for right and for wrong" if test else ""))
            record["choices"].append({"label": c.get("label"), "cost": int(c.get("cost", 0)), "test": test,
                                      "outcomes": outcomes})
        if not any(not c["cost"] for c in record["choices"]):
            raise ValueError("needs a choice that is free")  # or a player without points would be stuck
        return record

    def load_enemies(self, root):
        for e in root:
            if e.tag not in ("enemy", "boss"):
                continue
            power = e.get("power")
            if power and power not in self.traits:
                self.problem(f"enemies.xml, {e.get('name')}: there is no trait '{power}'")
                continue
            (self.bosses if e.tag == "boss" else self.enemies).append(
                {"name": e.get("name"), "power": power, "from": int(e.get("from", 1)),
                 **{k: number(e.get(k, "1")) for k in ("health", "damage", "interval")}})

    def make_enemy(self, template, level, category=""):
        health, low, high, interval = self.level_stats(level)
        enemy = {"name": template["name"], "category": category, "level": level,
                 "health": round(health * template["health"]), "minAttack": round(low * template["damage"]),
                 "maxAttack": round(high * template["damage"]), "speed": interval * template["interval"]}
        if template["power"]:
            enemy.update(power=template["power"], desc=self.traits[template["power"]]["desc"])
        return enemy

    def for_set(self, folder, name):
        """Relics, items and events as one question set sees them: its own files go on top of config/."""
        out = {}
        for kind, allowed, tag, build in (("relics", EFFECTS, "effect", None), ("items", ACTIONS, "action", None),
                                          ("events", EFFECTS, "effect", self.event)):
            usual = getattr(self, kind)
            own = self.load(kind, allowed, tag, build, folder, name + ".")
            merged = dict(usual)
            for key, record in own.items():
                if key in usual and kind != "events" and not record["effects"]:
                    record = dict(record, effects=usual[key]["effects"])  # only renamed
                if kind != "events" and not record["effects"]:
                    self.problem(f"{name}.{kind}.xml, {key}: does nothing")
                    continue
                merged[key] = {**usual.get(key, {}), **record}
            out[kind] = merged
        return out

# ---------- the notes (mainText) ----------
GAP = "_____"
COMMON = set("""about above after again against almost along also although always among another around because been
before being below between both called came come could does during each either enough even ever every first
following found from gets give given goes have having here however into itself just keep kept known large later least
less like made make makes many means might more most much must near need never next often once only other others over
part people quite rather really same should since small some something still such take taken than that their them then there
these they thing things this those three through time together under until upon used uses using usually very want well
went were what when where which while whose will with within without would your""".split())

def sentences(text):
    return [s.strip() for line in plain(text).split("\n") for s in re.split(r"(?<=[.!?])\s+", line) if s.strip()]

def find_word(term, text):
    """Where a whole word or phrase appears, ignoring case."""
    return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, re.IGNORECASE) if term else None

def key_words(text):
    return {w.lower() for w in re.findall(r"[^\W\d_]{4,}|\d+", plain(text))} - COMMON

def notes_line(question):
    """The sentence of the notes a question is about, or None."""
    answer, asked = plain(question["answers"][0]).strip(), key_words(question["text"])
    best, best_score = None, 1
    for s in sentences(question["cat"]["text"]):
        score = len(asked & key_words(s)) + (2 if find_word(answer, s) else 0)
        if score > best_score:
            best, best_score = s, score
    return best

def cover(sentence, term):
    return re.sub(rf"(?<!\w){re.escape(term)}(?!\w)", GAP, sentence, flags=re.IGNORECASE)

def near_numbers(term):
    value = int(term)
    spread = max(2, min(value // 5, 20))
    options = {value + d for d in range(-spread, spread + 1) if d and value + d >= 0}
    return [str(n) for n in random.sample(sorted(options), min(4, len(options)))]

def term_kind(term):
    return "number" if term[:1].isdigit() else "name" if term[:1].isupper() else "word"

def automatic_terms(sentence):
    """Words worth covering up in a sentence that has nothing marked: numbers, names, then long words."""
    words = [(m.group(), m.start()) for m in re.finditer(r"\d[\d,.]*\d|\d|[^\W\d_](?:[\w'’-]*\w)?", sentence)]
    numbers = [w for w, _ in words if w[0].isdigit()]
    names = [w for w, at in words if at and w[0].isupper() and len(w) > 2 and w.lower() not in COMMON]
    others = [w for w, at in words if at and w[0].islower() and len(w) > 3 and w.lower() not in COMMON]
    return numbers or names or others[-2:]

def bold_terms(text):
    return [t.strip(" .,;:!?") for t in re.findall(r"<b>(.*?)</b>", text.replace("\n", " "), re.IGNORECASE)
            if t.strip(" .,;:!?")]

@lru_cache(maxsize=2000)
def terms_of(text):  # everything in some notes that could be covered up; remembered, as notes can be long
    return bold_terms(text) + [t for s in sentences(text) for t in automatic_terms(s)]

def wrong_options(term, sentence, offered, everywhere):
    """Two wrong options: the question's own, then nearby numbers, then similar terms from any notes."""
    options = {}
    def add(candidates):
        for w in candidates:
            if len(options) == 2:
                return
            if w and w.lower() != term.lower() and w.lower() not in options and not find_word(w, sentence):
                options[w.lower()] = w
    add(offered)
    if term.isdecimal():
        add(near_numbers(term))
    if len(options) < 2:
        mixed = random.sample(everywhere, len(everywhere))
        add(t for t in mixed if term_kind(t) == term_kind(term))
        add(mixed)
    return list(options.values())

def gaps(category, categories, count):
    """Up to count fill-in-the-gap questions made from a category's notes.
    What gets covered: answers to the category's questions, then bold words, then automatic picks."""
    bold = {t for t in bold_terms(category["text"]) if len(t.split()) <= 5}
    answers = [[plain(a).strip() for a in q["answers"]] for q in category["questions"]]
    marked, automatic = [], []  # (sentence, [(what to cover, wrong options that came with it)])
    for s in sentences(category["text"]):
        room = len(s.split()) - 1
        if room < 3:
            continue
        choices = [(a[0], a[1:]) for a in answers if len(a[0].split()) < room and find_word(a[0], s)]
        choices += [(t, []) for t in bold if len(t.split()) < room and find_word(t, s)]
        if choices:
            marked.append((s, choices))
        else:
            automatic.append((s, [(t, []) for t in automatic_terms(s) if find_word(t, s)]))  # not the 2 in "2ab"
    random.shuffle(marked)
    random.shuffle(automatic)
    everywhere = [t for c in [category] + [c for c in categories if c is not category] for t in terms_of(c["text"])]
    picked = []
    for s, choices in marked + automatic:
        if len(picked) >= count:
            break
        random.shuffle(choices)
        for term, offered in choices:
            options = wrong_options(term, s, offered, everywhere)
            if options:
                options.append(term)
                random.shuffle(options)
                covered = cover(s, term)
                picked.append({"cat": category, "gap": covered, "answer": term, "options": options,
                               "full": covered.replace(GAP, f"<b>{term}</b>")})
                break
    random.shuffle(picked)
    return picked

# ---------- progress ----------
def is_mastered(right, wrong, needed):
    return right >= needed and right > wrong

def work_out_stats(logs, sets, needed):
    """logs: set name -> its log lines; sets: set name -> texts of its questions."""
    stats = dict.fromkeys(STATS, 0)
    days = set()
    for name, lines in logs.items():
        streak, clean, counts = 0, True, {}
        for line in lines:
            part = line.split("\t")
            kind = part[0]
            if kind == "CORRECT" or kind == "WRONG":
                right = kind == "CORRECT"
                stats["correct"] += right
                streak = streak + 1 if right else 0
                stats["streak"] = max(stats["streak"], streak)
                clean = clean and right
                counts.setdefault(part[2], [0, 0])[not right] += 1
            elif kind == "RUN STARTED":
                days.add(part[1][:10])
                clean = True
            elif kind == "FIGHT WON":
                stats["fights"] += part[-1] != "debug skip"
                stats["flawless"] += clean and part[-1] != "debug skip"
                clean = True
            elif kind == "RUN WON":
                on = next((p[11:].split(",") for p in part if p.startswith("CHALLENGES ")), [])
                stats["wins"] += 1
                stats["hard_wins"] += "HARD" in part
                stats["nohints_wins"] += "NOHINTS" in part
                stats["speedrun_wins"] += "SPEEDRUN" in part
                stats["challenge_wins"] += bool(on)
                stats["most_challenges"] = max(stats["most_challenges"], len(on))
            elif kind == "RUN LOST":
                stats["losses"] += 1
            elif kind == "RECALL":
                right, total = map(int, part[2].split("/"))
                stats["recall_right"] += right
                stats["recall_perfect"] += right == total
            elif kind in ("ELITE", "BOSS", "EVENT", "ITEM"):
                stats[{"ELITE": "elites", "BOSS": "bosses", "EVENT": "events", "ITEM": "items"}[kind]] += 1
        mastered = {text for text, (r, w) in counts.items() if is_mastered(r, w, needed)}
        if name in sets:  # the random mix repeats questions from the sets
            stats["mastered"] += len(mastered & sets[name])
            if sets[name]:
                stats["mastered_percent"] = max(stats["mastered_percent"],
                                                100 * len(mastered & sets[name]) // len(sets[name]))
    stats["days"] = len(days)
    return stats

# ---------- describing effects ----------
def percent(value):
    return f"{(value - 1) * 100:+.0f}%"

DESCRIBE = {
    "attack": "{value:+} damage", "attack_random": "+{min}-{max} damage", "first_strike": "{value:+} damage on your first hit",
    "streak_multiplier": "every {every} in a row does {value}x damage", "streak_attack": "{value:+} damage per streak, up to {max}",
    "damage": "{percent} damage", "low_health_damage": "{percent} damage below half health",
    "new_question_attack": "{value:+} damage on new questions", "missed_question_attack": "{value:+} damage on questions you have missed",
    "quick_attack": "{value:+} damage within {within}s", "patient_attack": "{value:+} damage after {after}s",
    "recall_attack": "{value:+} attack per memory test answer", "health": "{value:+} health", "heal": "heal {value} per right answer",
    "damage_taken": "{percent} damage taken", "dodge": "{chance}% dodge", "thorns": "{value} damage to enemies that hit you",
    "shield": "{value} shield each fight", "revive": "survive once with {value} health", "wrong_stun": "{percent} stun time",
    "forgive": "{value} wrong answer(s) forgiven each fight", "keep_streak": "wrong answers keep your streak",
    "start_stun": "enemies start stunned for {value}s", "stun": "right answers stun for {value}s",
    "wait_for_answer": "enemies wait for your first answer", "eliminate": "{chance}% chance to remove a wrong answer",
    "random_chance": "{value:+}% random questions", "item_chance": "{value:+}% item finds", "item_slots": "{value:+} item slots",
    "points": "{value:+} skill points per win", "elite_chance": "{value:+}% elites", "enemy_health": "{percent} enemy health",
    "enemy_damage": "{percent} enemy damage", "enemy_interval": "{percent} time between enemy attacks"}

def describe(effect):
    return DESCRIBE[effect["type"]].format(percent=percent(effect.get("value", 1)), **effect)
