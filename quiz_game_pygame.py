"""Quiz Roguelike, pygame version. Run: python quiz_game_pygame.py"""
import math
import random
import xml.etree.ElementTree as ET
from array import array
from datetime import datetime
from pathlib import Path

import pygame

HERE = Path(__file__).parent
LOGS = HERE / "logs"  # progress files, kept out of git
LOG = LOGS / "progress_log_pygame.txt"

# ---------- data ----------
# Sets are question_sets/<Name>.xml, with optional <Name>.enemies.xml and <Name>.relics.xml
# Sets without their own relics file use General Knowledge.relics.xml
# A relic's <id> picks its effect in the code; <name> and <description> are only displayed
OLD_LOGS = {"General Knowledge": "progress_log_pygame.txt", "World War II": "progress_log_pygame_ww2.txt"}
RANDOM = "TRUE RANDOM"  # mixes categories from every set; unlocked by winning any set
# health, min attack, max attack, speed per level, for sets without enemies
STATS = {1: (134,5,8,2.4), 2: (195,6,8,2.8), 3: (254,7,9,3.0), 4: (360,8,10,3.6), 5: (459,8,11,3.8), 6: (648,9,11,4.2)}
# Hard mode multiplies enemy stats (HARD_INTERVAL is the time between attacks)
HARD_HEALTH, HARD_DAMAGE, HARD_INTERVAL = 1.25, 1.15, 0.85

# Wildcards: questions borrowed from completed sets
WILD_CHANCE, WILD_BONUS, WILD_COLOUR = 0.05, 10, "#000000"

def log_path(name):
    return LOGS / OLD_LOGS.get(name, f"progress_log_pygame_{name}.txt")

COMBINED = LOGS / "combined_log.txt"  # one line per winning run, across all sets

def combined_row(name, date, hard, wildcards, bosses):
    return f"{name}\t{date}\tHard: {'on' if hard else 'off'}\tWildcards: {wildcards}\tBosses: {'on' if bosses else 'off'}"

def move_old_logs():  # progress files used to sit next to the game
    LOGS.mkdir(exist_ok=True)
    for old in HERE.glob("progress_log_pygame*.txt"):
        if not (LOGS / old.name).exists():
            old.rename(LOGS / old.name)

def find_sets():
    sets, bad = {}, []
    for f in sorted((HERE / "question_sets").glob("*.xml")):
        if f.name.endswith((".enemies.xml", ".relics.xml")):
            continue
        try:
            cats = load_categories(f)
            assert cats and all(any(not q["hard"] for q in c["questions"]) for c in cats)
            ef = f.with_name(f.stem + ".enemies.xml")
            rf = f.with_name(f.stem + ".relics.xml")
            if not rf.exists():
                rf = f.with_name("General Knowledge.relics.xml")
            sets[f.stem] = (cats, load_enemies(ef) if ef.exists() else [],
                            load_relics(rf) if rf.exists() else {})
        except Exception as error:
            print(f"Skipped {f.name}: {error!r}")
            bad.append(f.name)
    return sets, bad

def history():  # question text -> [times right, times wrong]
    out = {}
    for line in LOG.read_text(encoding="utf-8").splitlines() if LOG.exists() else []:
        part = line.split("\t")
        if part[0] in ("CORRECT", "WRONG"):
            out.setdefault(part[2], [0, 0])[part[0] == "WRONG"] += 1
    return out

def load_categories(filename):
    cats = []
    for c in ET.parse(HERE / filename).getroot().findall("category"):
        col = c.find("colourId")
        cat = {"id": c.findtext("id"), "level": min(max(int(c.findtext("level")), 1), 6),
               "colour": "#%02x%02x%02x" % tuple(int(col.get(k)) for k in "rgb"),
               "text": c.findtext("mainText").replace("<br/>", "\n\n"), "questions": []}
        for q in c.find("questions"):
            data = {k: int(q.findtext(k)) for k in
                    ("minPower", "maxPower", "plusAttack", "plusHealth", "stunTime")}
            answers = q.find("answerList")
            data.update(text=q.findtext("questionText"), cat=cat,
                        hard=q.get("type") == "difficult",  # question only asked on hard
                        # first normal answer is the correct one
                        answers=[a.text for a in answers if a.get("type") != "difficult"],
                        extra=[a.text for a in answers if a.get("type") == "difficult"])
            cat["questions"].append(data)
        cats.append(cat)
    return cats

def for_difficulty(cats, hard):
    """Copy of the categories with only what this difficulty is allowed to see."""
    out = []
    for c in cats:
        cat = dict(c, questions=[])
        cat["questions"] = [dict(q, cat=cat, answers=q["answers"] + (q["extra"] if hard else []))
                            for q in c["questions"] if hard or not q["hard"]]
        out.append(cat)
    return out

def load_enemies(filename):
    out = []
    for e in ET.parse(HERE / filename).getroot():
        d = dict(e.attrib)
        for k in ("level", "minAttack", "maxAttack", "health"):
            d[k] = int(d[k])
        d["speed"] = float(d["speed"])
        out.append(d)
    return out

def load_relics(filename):  # id -> (name, description)
    return {r.findtext("id"): (r.findtext("name"), r.findtext("description"))
            for r in ET.parse(HERE / filename).getroot().findall("relic")}

def log(line):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")

def read_log():
    lines = LOG.read_text(encoding="utf-8").splitlines() if LOG.exists() else []
    answered = {l.split("\t")[2] for l in lines if l.startswith("CORRECT\t")}
    wins = sum(l.startswith("RUN WON") for l in lines)
    losses = sum(l.startswith("RUN LOST") for l in lines)
    return answered, wins, losses

# ---------- sound ----------
# name: list of (frequency in Hz, seconds), played one after another
SOUNDS = {"click": [(600, .04)], "upgrade": [(523, .07), (784, .12)],
          "correct": [(660, .08), (990, .12)], "wrong": [(200, .15), (140, .25)],
          "hit": [(110, .12)], "win": [(523, .1), (659, .1), (784, .1), (1047, .3)],
          "lose": [(392, .2), (311, .2), (196, .45)]}
VOLUME = 0.25  # 0 to 1

def make_sounds():
    if not pygame.mixer.get_init():  # no audio device: play silently
        return {}
    rate, _, channels = pygame.mixer.get_init()
    out = {}
    for name, notes in SOUNDS.items():
        samples = array("h")
        for freq, secs in notes:
            n = int(rate * secs)
            for i in range(n):
                fade = min(1, i / 100, (n - i) / n * 2)  # avoids clicks
                value = int(32767 * VOLUME * fade * math.sin(2 * math.pi * freq * i / rate))
                samples.extend([value] * channels)
        out[name] = pygame.mixer.Sound(buffer=samples.tobytes())
    return out

WHITE, BLACK, GREY, BG = (255,255,255), (20,20,20), (185,185,185), (242,242,238)

class Game:
    def __init__(self):
        move_old_logs()
        pygame.mixer.pre_init(44100, -16, 1, 512)
        pygame.init()
        self.sounds, self.muted = make_sounds(), False
        pygame.display.set_caption("Quiz Roguelike (pygame)")
        self.screen = pygame.display.set_mode((900, 650))
        self.fonts = {s: pygame.font.SysFont("arial", s) for s in (16, 20, 28, 40)}
        self.sets, self.bad = find_sets()
        self.max_scroll, self.floats, self.shake = 0, [], 0
        self.hits, self.view, self.scroll = [], self.title, 0
        self.page, self.pages = 0, 1
        self.hard_on, self.hard = set(), False  # set names switched to hard
        self.wild_on, self.wild = set(), []  # sets switched on as wildcards
        self.bosses_on, self.boss = False, None

    def play(self, name):
        if not self.muted and name in self.sounds:
            self.sounds[name].play()

    def wrap(self, text, size, width):
        lines = []
        for para in text.split("\n"):
            line = ""
            for word in para.split():
                test = f"{line} {word}".strip()
                if line and self.fonts[size].size(test)[0] > width:
                    lines.append(line)
                    line = word
                else:
                    line = test
            lines.append(line)
        return lines

    def text(self, text, y, size=20, colour=BLACK, x=450, width=840, centre=True):
        for line in self.wrap(text, size, width):
            img = self.fonts[size].render(line, True, colour)
            self.screen.blit(img, img.get_rect(midtop=(x, y)) if centre else (x, y))
            y += size + 6
        return y

    def button(self, rect, label, action, colour=(60,70,90), size=20, on=True):
        r = pygame.Rect(rect)
        pygame.draw.rect(self.screen, colour if on else GREY, r, border_radius=8)
        lines = self.wrap(label, size, r.w - 16)
        self.text(label, r.centery - len(lines) * (size + 6) // 2 + 2, size, WHITE, r.centerx, r.w - 16)
        if on:
            self.hits.append((r, action))

    def go(self, view):
        self.view, self.scroll, self.confirm, self.max_scroll = view, 0, False, 0

    # --- screens ---
    def title(self):
        global LOG
        per_page = 5
        names = list(self.sets) + ([RANDOM] if self.random_unlocked() else [])  # random is last
        self.pages = pages = max(1, (len(names) + per_page - 1) // per_page)
        for i, name in enumerate(names[self.page * per_page:(self.page + 1) * per_page]):
            y = 134 + i * 94
            LOG = log_path(name)
            answered, wins, losses = read_log()
            sets = self.sets.values() if name == RANDOM else [self.sets[name]]
            stripes = [cats[0]["colour"] for cats, _, _ in sets]
            texts = [] if name == RANDOM else [q["text"] for c in self.sets[name][0] for q in c["questions"] if not q["hard"]]
            known = sum(t in answered for t in texts)
            done = wins and texts and known == len(texts)
            card = pygame.Rect(100, y, 700, 82)
            hover = card.collidepoint(pygame.mouse.get_pos())
            pygame.draw.rect(self.screen, (226, 232, 244) if hover else WHITE, card, border_radius=10)
            pygame.draw.rect(self.screen, (60, 70, 90) if hover else GREY, card, 2, border_radius=10)
            for j, colour in enumerate(stripes):  # several colours for the random mix
                pygame.draw.rect(self.screen, colour, (112, y + 12 + j * 58 // len(stripes), 10,
                                 (j + 1) * 58 // len(stripes) - j * 58 // len(stripes)))
            self.text(name, y + 12, 28, x=140, width=440, centre=False)
            self.text(f"Won {wins}  |  Lost {losses}", y + 18, 16, x=700, width=180)
            if name == RANDOM:
                self.text("A different mix of categories from every set each run", y + 52, 16,
                          x=140, width=440, centre=False)
            else:
                pygame.draw.rect(self.screen, GREY, (140, y + 58, 320, 8), border_radius=4)
                if known:
                    pygame.draw.rect(self.screen, (40, 150, 70),
                                     (140, y + 58, 320 * known // len(texts), 8), border_radius=4)
                self.text("100% COMPLETE" if done else f"Answered {known}/{len(texts)}", y + 52, 16,
                          (20, 130, 40) if done else BLACK, x=700, width=180)
            self.hits.append((card, lambda n=name: self.choose(n)))
            if wins:  # hard switch, added after the card so it takes the click
                on = name in self.hard_on
                switch = pygame.Rect(480, y + 14, 46, 22)
                pygame.draw.rect(self.screen, (190, 40, 40) if on else GREY, switch, border_radius=11)
                pygame.draw.circle(self.screen, WHITE, (switch.right - 11 if on else switch.x + 11,
                                                        switch.centery), 9)
                self.text("Hard", y + 16, 16, (190, 40, 40) if on else BLACK, x=556, width=50)
                self.hits.append((pygame.Rect(474, y + 8, 140, 34),
                                  lambda n=name: self.hard_on.symmetric_difference_update({n})))
            if done:  # completed sets can be used as wildcards
                on = name in self.wild_on
                switch = pygame.Rect(480, y + 47, 46, 22)
                pygame.draw.rect(self.screen, BLACK if on else GREY, switch, border_radius=11)
                pygame.draw.circle(self.screen, WHITE, (switch.right - 11 if on else switch.x + 11,
                                                        switch.centery), 9)
                self.text("Wildcard", y + 49, 16, x=570, width=80)
                self.hits.append((pygame.Rect(474, y + 42, 140, 34),
                                  lambda n=name: self.wild_on.symmetric_difference_update({n})))
        self.text("Quiz Roguelike", 24, 40)
        self.text("Choose a question set to start a new run", 80, 20)
        if self.bad:
            self.text("Could not load: " + ", ".join(self.bad), 108, 16, (190, 30, 30))
        if self.bosses_unlocked():
            on = self.bosses_on
            switch = pygame.Rect(30, 612, 46, 22)
            pygame.draw.rect(self.screen, (120, 70, 150) if on else GREY, switch, border_radius=11)
            pygame.draw.circle(self.screen, WHITE, (switch.right - 11 if on else switch.x + 11,
                                                    switch.centery), 9)
            self.text("Bosses", 614, 16, x=115, width=70)
            self.hits.append((pygame.Rect(24, 606, 130, 34), self.toggle_bosses))
        if pages > 1:
            self.button((30, 325, 50, 70), "<", lambda: self.turn(-1), size=28, on=self.page > 0)
            self.button((820, 325, 50, 70), ">", lambda: self.turn(1), size=28, on=self.page < pages - 1)
            self.text(f"Page {self.page + 1} of {pages}", 612, 16)
        if not COMBINED.exists():
            self.button((20, 20, 90, 32), "Sync", self.sync, size=16)
        self.help_button(names)  # last, so the pop-up covers the cards

    def unlocked_help(self, names):
        """(title, explanation) for each extra that is available on any set."""
        hard = wild = False
        for name in names:
            path = log_path(name)
            lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
            if not any(l.startswith("RUN WON") for l in lines):
                continue
            hard = True
            if name != RANDOM:
                answered = {l.split("\t")[2] for l in lines if l.startswith("CORRECT\t")}
                wild = wild or all(q["text"] in answered for c in self.sets[name][0]
                                   for q in c["questions"] if not q["hard"])
        entries = [
            (hard, "Hard mode", "Enemies have more health, hit harder and attack faster. Adds difficult "
                   "questions and answers where a set has them, and allows a bigger question pool."),
            (wild, "Wildcard", "Switch on a 100% complete set to mix its questions into other sets' runs. "
                   f"{WILD_CHANCE:.0%} chance in total, shown in black, +{WILD_BONUS} damage."),
            (self.bosses_unlocked(), "Bosses", "The last fight of each level from 2 to 6 is a boss "
                                               "with a special power.")]
        return [(title, text) for on, title, text in entries if on]

    def help_button(self, names):
        entries = self.unlocked_help(names)
        if not entries:
            return
        icon = pygame.Rect(848, 20, 32, 32)
        pygame.draw.circle(self.screen, (60, 70, 90), icon.center, 16)
        self.text("i", 24, 20, WHITE, icon.centerx)
        if not icon.collidepoint(pygame.mouse.get_pos()):
            return
        height = 16 + sum(30 + 22 * len(self.wrap(text, 16, 390)) for _, text in entries)
        box = pygame.Rect(460, 58, 420, height)
        pygame.draw.rect(self.screen, WHITE, box, border_radius=10)
        pygame.draw.rect(self.screen, (60, 70, 90), box, 2, border_radius=10)
        y = box.y + 12
        for title, text in entries:
            y = self.text(title, y, 20, x=475, width=390, centre=False)
            y = self.text(text, y, 16, x=475, width=390, centre=False) + 4

    def sync(self):
        """Build the combined log from the per-set logs."""
        boss_names = {e["name"] for _, enemies, _ in self.sets.values()
                      for e in enemies if e["category"] == "Boss"}
        rows = []
        for name in [*self.sets, RANDOM]:
            path = log_path(name)
            if not path.exists():
                continue
            own = {c["id"] for c in self.sets[name][0]} if name in self.sets else None
            boss = wild = False
            for line in path.read_text(encoding="utf-8").splitlines():
                part = line.split("\t")
                if part[0] == "RUN STARTED":
                    boss = wild = False
                elif part[0] == "FIGHT WON" and part[-1] in boss_names:
                    boss = True
                elif part[0] in ("CORRECT", "WRONG") and own and part[1] not in own:
                    wild = True  # a question from outside this set
                elif part[0] == "RUN WON":
                    # no sign of a wildcard does not prove they were off
                    rows.append((part[1], combined_row(name, part[1], "HARD" in part,
                                 "on (sets not recorded)" if wild else "unknown", boss)))
        LOGS.mkdir(exist_ok=True)
        COMBINED.write_text("".join(row + "\n" for _, row in sorted(rows)), encoding="utf-8")

    def turn(self, step):
        self.page += step

    def random_unlocked(self):
        return any(line.startswith("RUN WON")
                   for name in self.sets if log_path(name).exists()
                   for line in log_path(name).read_text(encoding="utf-8").splitlines())

    def bosses_unlocked(self):  # every set must have been won
        return bool(self.sets) and all(
            log_path(n).exists() and "RUN WON" in log_path(n).read_text(encoding="utf-8")
            for n in self.sets)

    def toggle_bosses(self):
        self.bosses_on = not self.bosses_on

    def random_set(self):
        cats, enemies = [], []
        for level in sorted({c["level"] for s in self.sets.values() for c in s[0]}):
            pool = [(c, s[1]) for s in self.sets.values() for c in s[0] if c["level"] == level]
            usual = max(sum(c["level"] == level for c in s[0]) for s in self.sets.values())
            for c, foes in random.sample(pool, min(usual + 1, len(pool))):
                cats.append(c)
                enemies += [e for e in foes if e["category"] == c["id"]]
        bosses = [[e for e in s[1] if e["category"] == "Boss"] for s in self.sets.values()]
        enemies += next((b for b in bosses if b), [])
        relics = [s[2] for n, s in sorted(self.sets.items(), key=lambda i: i[0] != "General Knowledge") if s[2]]
        return cats, enemies, relics[0] if relics else {}

    def choose(self, name):
        global LOG
        LOG = log_path(name)
        self.set_name = name
        cats, self.enemies, self.relic_info = (
            self.random_set() if name == RANDOM else self.sets[name])
        self.hard = name in self.hard_on
        self.cats = for_difficulty(cats, self.hard)
        self.wild = []  # one list of questions per wildcard set, never the set being played
        for other in sorted(self.wild_on - {name}):
            black = [dict(c, colour=WILD_COLOUR) for c in self.sets[other][0]]
            self.wild.append([dict(q, wild=True) for c in for_difficulty(black, self.hard)
                              for q in c["questions"]])
        self.history = history()
        self.new_run()

    def new_run(self):
        self.visited, self.selected = [], []
        self.relics = set()
        self.revived = False
        self.points = self.atk = self.hp_up = self.rand_up = self.init_up = 0
        log(f"RUN STARTED\t{datetime.now():%Y-%m-%d %H:%M}")
        self.go(self.map)

    def map(self):
        level = min(c["level"] for c in self.cats if c not in self.visited)
        self.text(f"Map: choose a level {level} category", 20, 28)
        levels = sorted({c["level"] for c in self.cats})
        for i, lv in enumerate(levels):
            x = 100 + i * 140
            self.text(f"Level {lv}", 110, x=x)
            group = [c for c in self.cats if c["level"] == lv]
            for j, c in enumerate(group):
                gap = min(130, 360 // max(len(group) - 1, 1))
                y = int(350 + (j - (len(group) - 1) / 2) * gap)
                open_ = lv == level and c not in self.visited
                pygame.draw.circle(self.screen, c["colour"], (x, y), 35)
                pygame.draw.circle(self.screen, BLACK, (x, y), 35, 5 if open_ else 1)
                if c in self.visited:
                    pygame.draw.lines(self.screen, WHITE, False, [(x-15, y), (x-4, y+12), (x+17, y-13)], 6)
                r = pygame.Rect(x - 35, y - 35, 70, 70)
                if r.collidepoint(pygame.mouse.get_pos()):
                    self.text(c["id"], 60)
                if open_:
                    self.hits.append((r, lambda c=c: self.enter(c)))

    def enter(self, cat):
        self.cat = cat
        self.visited.append(cat)
        last = all(c in self.visited for c in self.cats if c["level"] == cat["level"])
        bosses = [e for e in self.enemies if e["category"] == "Boss" and e["level"] == cat["level"]]
        self.boss = random.choice(bosses) if self.bosses_on and last and bosses else None
        self.go(self.info)

    def info(self):
        pygame.draw.rect(self.screen, self.cat["colour"], (0, 30, 900, 60))
        self.text(self.cat["id"], 44, 28, WHITE)
        self.text(self.cat["text"], 140)
        if self.boss:
            self.text(f"BOSS FIGHT: {self.boss['name']} - {self.boss['desc']}", 450, 20, (120, 70, 150))
        if len(self.visited) == 1:  # no shop on the first level
            self.button((350, 500, 200, 50), "Fight!", self.first_fight)
        else:
            self.button((350, 500, 200, 50), "Go to shop", self.open_shop)

    def first_fight(self):
        self.selected = list(self.cat["questions"])
        self.start_fight()

    def open_shop(self):
        left = [r for r in self.relic_info if r not in self.relics]
        self.offer = random.choice(left) if left else None
        self.go(self.shop)

    def buy(self):
        self.relics.add(self.offer)
        self.offer = None
        self.points -= 1
        self.play("upgrade")

    def upgrade(self, attr):
        setattr(self, attr, getattr(self, attr) + 1)
        self.points -= 1
        self.play("upgrade")
        self.confirm = False

    def toggle(self, q):
        if q in self.selected:
            self.selected.remove(q)
        elif len(self.selected) < self.need:
            self.selected.append(q)

    def try_fight(self):
        if self.points and not self.confirm:
            self.confirm = True
        else:
            self.start_fight()

    def shop(self):
        # up to 3x (hard: 4x) the normal question count of the first category played
        base = sum(not q["hard"] for q in self.visited[0]["questions"])
        self.need = min((4 if self.hard else 3) * base, sum(len(c["questions"]) for c in self.visited))
        # scrolling list first, header drawn over it
        top, y = 215, 225 - self.scroll
        for c in self.visited:
            y = self.text(f"{c['id']}", y, 28, c["colour"], 30, 830, False)
            y = self.text(c["text"], y, 16, BLACK, 30, 830, False) + 8
            for q in c["questions"]:
                extras = "".join(f", {lbl} {q[k]}" for k, lbl in
                                 (("plusAttack", "+attack"), ("plusHealth", "+health"),
                                  ("stunTime", "stun")) if q[k])
                label = f"{q['text']}  [{q['minPower']}-{q['maxPower']} dmg{extras}]"
                lines = self.wrap(label, 16, 780)
                r = pygame.Rect(30, y, 840, len(lines) * 22 + 12)
                pygame.draw.rect(self.screen, c["colour"], r, border_radius=6)
                tick = pygame.Rect(40, r.centery - 9, 18, 18)
                pygame.draw.rect(self.screen, WHITE, tick, 0 if q in self.selected else 2)
                if q in self.selected:
                    pygame.draw.lines(self.screen, BLACK, False,
                                      [(tick.x+3, tick.y+9), (tick.x+7, tick.y+14), (tick.x+15, tick.y+4)], 3)
                self.text(label, y + 8, 16, WHITE, 70, 780, False)
                if r.bottom > top:
                    self.hits.append((r.clip((0, top, 900, 650 - top)), lambda q=q: self.toggle(q)))
                y = r.bottom + 6
        self.max_scroll = max(0, y + self.scroll - 640)
        pygame.draw.rect(self.screen, BG, (0, 0, 900, top))
        self.text(f"Shop: {self.points} skill point(s)", 10, 28)
        skills = [("atk", f"Attack +3 (now {self.atk * 3})"),
                  ("hp_up", f"Health +15 (now {100 + self.hp_up * 15})"),
                  ("rand_up", f"Random -5% (now {20 - self.rand_up * 5}%)"),
                  ("init_up", f"Initiative +1s (now {self.init_up}s)")]
        for i, (attr, label) in enumerate(skills):
            on = self.points > 0 and not (attr == "rand_up" and self.rand_up >= 4)
            self.button((20 + i * 218, 50, 206, 44), label, lambda a=attr: self.upgrade(a), size=16, on=on)
        self.text(f"Selected {len(self.selected)}/{self.need}  (scroll for more)" + (f"  |  BOSS: {self.boss['desc']}" if self.boss else ""), 142,
                  16 if self.boss else 20)
        relic = ("Relic - {}: {}".format(*self.relic_info[self.offer]) if self.offer
                 else "No relic on offer")
        self.button((60, 100, 780, 36), relic, self.buy, (120, 70, 150), 16,
                    on=self.points > 0 and self.offer is not None)
        self.button((300, 168, 300, 40), "Click again to keep point" if self.confirm else "Fight!",
                    self.try_fight, on=len(self.selected) == self.need)

    # --- fight ---
    def start_fight(self):
        level = self.cat["level"]
        pool = [e for e in self.enemies if e["level"] == level and e["category"] != "Boss"]
        if not pool:
            hp, lo, hi, speed = STATS[level]
            pool = [dict(name=n, category="", health=hp, minAttack=lo, maxAttack=hi, speed=speed)
                    for n in ("Pop Quiz Goblin", "Exam Ogre", "Trivia Troll")]
        self.enemy = dict(self.boss or random.choice(pool))  # copy, so hard mode never alters the set
        if self.hard:
            self.enemy["health"] = round(self.enemy["health"] * HARD_HEALTH)
            self.enemy["speed"] *= HARD_INTERVAL
        self.max_hp = self.hp = 100 + self.hp_up * 15
        self.foe_hp = self.enemy["health"]
        self.bonus_atk = self.streak = self.shake = 0
        self.foe_stun, self.my_stun, self.charge = float(self.init_up), 0.0, 0.0
        self.frozen = "hourglass" in self.relics  # enemy waits for your first answer
        self.power, self.attacks = self.enemy.get("power"), 0
        self.rage = 0.75 if self.power == "enrage" else 1
        if self.power == "immune":
            self.foe_stun, self.frozen = 0.0, False
        self.correct, self.missed, self.floats, self.q = set(), {}, [], None
        self.spared, self.struck = False, False
        self.feed, self.feed_colour = "Fight!", BLACK
        self.next_question()
        self.go(self.fight)

    def next_question(self):
        unlocked = [q for c in self.visited for q in c["questions"]]
        chance = 0.20 - 0.05 * self.rand_up
        roll = random.random()
        wild = WILD_CHANCE if self.wild else 0  # fixed, comes out of the non-random share
        if roll < chance:
            pool = unlocked
        elif roll < chance + wild:
            pool = random.choice(self.wild)
        elif roll < chance + wild + (1 - chance - wild) / 2:
            pool = [q for q in self.selected if q["text"] not in self.correct]
        else:
            pool = self.selected
        # never the same question twice in a row (unless there is only one)
        pool = ([q for q in pool if q is not self.q]
                or [q for q in self.selected if q is not self.q] or self.selected)
        weights = []
        for q in pool:  # often-missed questions are up to 3x as likely
            right, wrong = self.history.get(q["text"], (0, 0))
            weights.append(1 + 2 * wrong / max(right + wrong, 1))
        self.q = random.choices(pool, weights)[0]
        self.options = random.sample(self.q["answers"], len(self.q["answers"]))

    def record(self, q, right):
        self.history.setdefault(q["text"], [0, 0])[not right] += 1
        log(f"{'CORRECT' if right else 'WRONG'}\t{q['cat']['id']}\t{q['text']}")

    def float_text(self, text, x, colour):
        self.floats.append([text, x, colour, 0.0])

    def answer(self, i):
        if self.view != self.fight or self.my_stun > 0 or i >= len(self.options):
            return
        q, right = self.q, self.q["answers"][0]
        self.frozen = False
        if self.options[i] != right:
            self.record(q, False)
            self.missed[q["text"]] = q
            self.streak = 0
            if self.power == "enrage":
                self.rage *= 2
            self.play("wrong")
            self.feed, self.feed_colour = f"Wrong! The answer is: {right}", (190, 30, 30)
            if "second_chance" in self.relics and not self.spared:
                self.spared = True
                self.next_question()
            else:
                self.my_stun = 2.5 if "quick_recovery" in self.relics else 5.0
            return
        self.streak += 1
        damage = random.randint(q["minPower"], q["maxPower"]) + self.atk * 3 + self.bonus_atk
        if "sharpened_quill" in self.relics:
            damage += random.randint(2, 5)
        if "opening_strike" in self.relics and not self.struck:
            damage += 25
        self.struck = True
        if "combo_charm" in self.relics and self.streak % 3 == 0:
            damage *= 2
        if q.get("wild"):
            damage += WILD_BONUS
        if self.power == "armour":
            damage = round(damage * 0.6)
        elif self.power == "block":
            damage = max(damage - 5, 0)
        self.foe_hp -= damage
        plus_atk, plus_hp = (0, 0) if self.power == "nullify" else (q["plusAttack"], q["plusHealth"])
        self.bonus_atk += plus_atk
        self.max_hp += plus_hp
        heal = plus_hp + (1 if "vampire_fang" in self.relics else 0)
        self.hp = min(self.max_hp, self.hp + heal)
        if self.power != "immune":
            self.foe_stun += q["stunTime"]
        self.correct.add(q["text"])
        self.record(q, True)
        self.play("correct")
        self.float_text(f"-{damage}", 670, (190, 50, 50))
        self.feed, self.feed_colour = f"Correct! You deal {damage} damage.", (20, 130, 40)
        if self.foe_hp <= 0:
            self.win()
        else:
            self.next_question()

    def update(self, dt):
        if self.view != self.fight:
            return
        self.shake = max(0, self.shake - dt)
        for f in self.floats:
            f[3] += dt
        self.floats = [f for f in self.floats if f[3] < 1]
        if self.my_stun > 0:
            self.my_stun -= dt
            if self.my_stun <= 0:
                self.next_question()
        if self.frozen:
            pass
        elif self.foe_stun > 0:
            self.foe_stun -= dt
        else:
            self.charge += dt
        if self.charge >= self.enemy["speed"]:
            self.charge = 0
            hit = random.randint(self.enemy["minAttack"], self.enemy["maxAttack"])
            if self.enemy["category"] == self.cat["id"]:
                hit *= 1.2
            if self.hard:
                hit *= HARD_DAMAGE
            if "iron_shield" in self.relics:
                hit *= 0.9
            if self.power == "brutal":
                hit *= 1.25
            hit = round(hit * self.rage)
            self.attacks += 1
            if self.power == "leech" and self.attacks % 3 == 0:
                heal = hit * 4  # four times what the attack would have done
                self.foe_hp = min(self.enemy["health"], self.foe_hp + heal)
                self.float_text(f"+{heal}", 670, (20, 130, 40))
                return
            self.hp -= hit
            self.shake = 0.25
            self.float_text(f"-{hit}", 230, (190, 50, 50))
            self.play("hit")
            if self.hp <= 0 and "phoenix_feather" in self.relics and not self.revived:
                self.revived = True
                self.hp = 25
                self.feed, self.feed_colour = "Phoenix Feather saved you!", (20, 130, 40)
            if self.hp <= 0:
                log(f"RUN LOST\t{datetime.now():%Y-%m-%d %H:%M}\t{self.cat['id']}")
                self.play("lose")
                self.go(self.lost)

    def bar(self, x, y, value, maximum, label, colour):
        pygame.draw.rect(self.screen, GREY, (x, y, 380, 22))
        pygame.draw.rect(self.screen, colour, (x, y, int(380 * max(value, 0) / maximum), 22))
        self.text(f"{label}: {max(value, 0)}/{maximum}", y + 30, x=x + 190)

    def fight(self):
        bonus = "  (+20% damage)" if self.enemy["category"] == self.cat["id"] else ""
        self.text(("HARD: " if self.hard else "") + self.enemy["name"] + bonus, 15, 28)
        if self.power:
            self.text("BOSS: " + self.enemy["desc"], 48, 16, (120, 70, 150))
        self.bar(40, 70, self.hp, self.max_hp, "You", (40, 150, 70))
        self.bar(480, 70, self.foe_hp, self.enemy["health"], "Enemy", (190, 50, 50))
        charge = min(self.charge / self.enemy["speed"], 1)  # enemy attack meter
        pygame.draw.rect(self.screen, (230, 150, 30), (480, 94, int(380 * charge), 6))
        foe = ("Enemy stunned until you answer" if self.frozen
               else f"Enemy stunned {self.foe_stun:.1f}s" if self.foe_stun > 0
               else "Orange bar: enemy attack")
        me = f"    YOU ARE STUNNED {self.my_stun:.1f}s" if self.my_stun > 0 else ""
        self.text(foe + me, 135)
        self.text(self.feed, 175, colour=self.feed_colour)
        pygame.draw.rect(self.screen, self.q["cat"]["colour"], (40, 220, 820, 100), border_radius=10)
        self.text(self.q["text"], 240, 20, WHITE, width=780)
        step = min(72, 260 // len(self.options))  # squeeze to fit more than 3 answers
        for i, a in enumerate(self.options):
            self.button((150, 340 + i * step, 600, min(60, step - 6)), f"{a}",
                        lambda i=i: self.answer(i), on=self.my_stun <= 0)
        if self.relics:
            self.text("Relics: " + ", ".join(sorted(self.relic_info[r][0] for r in self.relics)), 600, 16, width=660)
        for text, x, colour, age in self.floats:
            self.text(text, int(70 - age * 45), 40, colour, x)

    def win(self):
        log(f"FIGHT WON\t{self.cat['id']}\t{self.enemy['name']}")
        if len(self.visited) == len(self.cats):
            if not COMBINED.exists():
                self.sync()  # keep earlier wins, before this one is logged
            date = f"{datetime.now():%Y-%m-%d %H:%M}"
            log(f"RUN WON\t{date}" + ("\tHARD" if self.hard else ""))
            wildcards = ", ".join(sorted(self.wild_on - {self.set_name})) or "none"
            with COMBINED.open("a", encoding="utf-8") as f:
                f.write(combined_row(self.set_name, date, self.hard, wildcards, self.bosses_on) + "\n")
        else:
            self.points += 1
        self.play("win")
        self.go(self.won)

    def review(self, heading, label, action):
        y = 180 - self.scroll
        self.text("Questions you missed" if self.missed else "No questions missed!", y, 20)
        y += 40
        for q in self.missed.values():
            y = self.text(q["text"], y, 20, q["cat"]["colour"])
            y = self.text("Answer: " + q["answers"][0], y, 16) + 14
        self.max_scroll = max(0, y + self.scroll - 630)
        pygame.draw.rect(self.screen, BG, (0, 0, 900, 170))
        self.text(heading, 30, 28)
        self.button((350, 105, 200, 45), label, action)

    def won(self):
        final = len(self.visited) == len(self.cats)
        self.review("Victory! You beat every category." if final
                    else f"You defeated {self.enemy['name']}! +1 skill point",
                    "Main menu" if final else "Continue",
                    lambda: self.go(self.title if final else self.map))

    def lost(self):
        self.review(f"{self.enemy['name']} defeated you. The run is over.",
                    "Main menu", lambda: self.go(self.title))

    # --- loop ---
    def draw(self):
        self.screen.fill(BG)
        self.hits = []
        self.view()
        if self.view == self.fight and self.shake > 0:  # shake and red border
            frame = self.screen.copy()
            self.screen.fill(BG)
            self.screen.blit(frame, (random.randint(-6, 6), random.randint(-6, 6)))
            pygame.draw.rect(self.screen, (210, 40, 40), (0, 0, 900, 650), 8)
        self.text("M: sound " + ("off" if self.muted else "on"), 628, 16, x=840, width=110)
        pygame.display.flip()

    def handle(self, e):
        if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            for rect, action in reversed(self.hits):
                if rect.collidepoint(e.pos):
                    if self.view != self.fight:
                        self.play("click")
                    action()
                    break
        elif e.type == pygame.MOUSEWHEEL and self.view in (self.shop, self.won, self.lost):
            self.scroll = max(0, min(self.max_scroll, self.scroll - e.y * 40))
        elif e.type == pygame.KEYDOWN and self.view == self.title and e.key in (pygame.K_LEFT, pygame.K_RIGHT):
            step = 1 if e.key == pygame.K_RIGHT else -1
            if 0 <= self.page + step < self.pages:
                self.turn(step)
        elif e.type == pygame.KEYDOWN and e.key == pygame.K_m:
            self.muted = not self.muted
            pygame.mixer.get_init() and pygame.mixer.stop()
        elif e.type == pygame.KEYDOWN and e.key in (pygame.K_1, pygame.K_2, pygame.K_3,
                                                  pygame.K_4, pygame.K_5, pygame.K_6):
            self.answer(e.key - pygame.K_1)

    def run(self):
        clock = pygame.time.Clock()
        while True:
            self.update(clock.tick(30) / 1000)
            self.draw()
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    pygame.quit()
                    return
                self.handle(e)
                self.draw()  # refresh hit boxes before the next event

if __name__ == "__main__":
    Game().run()
