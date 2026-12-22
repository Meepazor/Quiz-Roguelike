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
def log_path(name):
    return LOGS / OLD_LOGS.get(name, f"progress_log_pygame_{name}.txt")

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
            assert cats and all(c["questions"] for c in cats)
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
            data.update(text=q.findtext("questionText"), cat=cat,
                        answers=[a.text for a in q.find("answerList")])  # first is correct
            cat["questions"].append(data)
        cats.append(cat)
    return cats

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
            texts = [] if name == RANDOM else [q["text"] for c in self.sets[name][0] for q in c["questions"]]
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
                pygame.draw.rect(self.screen, GREY, (140, y + 58, 440, 8), border_radius=4)
                if known:
                    pygame.draw.rect(self.screen, (40, 150, 70),
                                     (140, y + 58, 440 * known // len(texts), 8), border_radius=4)
                self.text("100% COMPLETE" if done else f"Answered {known}/{len(texts)}", y + 52, 16,
                          (20, 130, 40) if done else BLACK, x=700, width=180)
            self.hits.append((card, lambda n=name: self.choose(n)))
        self.text("Quiz Roguelike", 24, 40)
        self.text("Choose a question set to start a new run", 80, 20)
        if self.bad:
            self.text("Could not load: " + ", ".join(self.bad), 108, 16, (190, 30, 30))
        if pages > 1:
            self.button((30, 325, 50, 70), "<", lambda: self.turn(-1), size=28, on=self.page > 0)
            self.button((820, 325, 50, 70), ">", lambda: self.turn(1), size=28, on=self.page < pages - 1)
            self.text(f"Page {self.page + 1} of {pages}", 612, 16)

    def turn(self, step):
        self.page += step

    def random_unlocked(self):
        return any(line.startswith("RUN WON")
                   for name in self.sets if log_path(name).exists()
                   for line in log_path(name).read_text(encoding="utf-8").splitlines())

    def random_set(self):
        cats, enemies = [], []
        for level in sorted({c["level"] for s in self.sets.values() for c in s[0]}):
            pool = [(c, s[1]) for s in self.sets.values() for c in s[0] if c["level"] == level]
            usual = max(sum(c["level"] == level for c in s[0]) for s in self.sets.values())
            for c, foes in random.sample(pool, min(usual + 1, len(pool))):
                cats.append(c)
                enemies += [e for e in foes if e["category"] == c["id"]]
        relics = [s[2] for n, s in sorted(self.sets.items(), key=lambda i: i[0] != "General Knowledge") if s[2]]
        return cats, enemies, relics[0] if relics else {}

    def choose(self, name):
        global LOG
        LOG = log_path(name)
        self.cats, self.enemies, self.relic_info = (
            self.random_set() if name == RANDOM else self.sets[name])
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
        self.go(self.info)

    def info(self):
        pygame.draw.rect(self.screen, self.cat["colour"], (0, 30, 900, 60))
        self.text(self.cat["id"], 44, 28, WHITE)
        self.text(self.cat["text"], 140)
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
        # up to 3x the size of the first category played
        self.need = min(3 * len(self.visited[0]["questions"]), sum(len(c["questions"]) for c in self.visited))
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
                  ("rand_up", f"Random -5% (now {25 - self.rand_up * 5}%)"),
                  ("init_up", f"Initiative +1s (now {self.init_up}s)")]
        for i, (attr, label) in enumerate(skills):
            on = self.points > 0 and not (attr == "rand_up" and self.rand_up >= 5)
            self.button((20 + i * 218, 50, 206, 44), label, lambda a=attr: self.upgrade(a), size=16, on=on)
        self.text(f"Selected {len(self.selected)}/{self.need}  (scroll for more)", 142)
        relic = ("Relic - {}: {}".format(*self.relic_info[self.offer]) if self.offer
                 else "No relic on offer")
        self.button((60, 100, 780, 36), relic, self.buy, (120, 70, 150), 16,
                    on=self.points > 0 and self.offer is not None)
        self.button((300, 168, 300, 40), "Click again to keep point" if self.confirm else "Fight!",
                    self.try_fight, on=len(self.selected) == self.need)

    # --- fight ---
    def start_fight(self):
        level = self.cat["level"]
        pool = [e for e in self.enemies if e["level"] == level]
        if not pool:
            hp, lo, hi, speed = STATS[level]
            pool = [dict(name=n, category="", health=hp, minAttack=lo, maxAttack=hi, speed=speed)
                    for n in ("Pop Quiz Goblin", "Exam Ogre", "Trivia Troll")]
        self.enemy = random.choice(pool)
        self.max_hp = self.hp = 100 + self.hp_up * 15
        self.foe_hp = self.enemy["health"]
        self.bonus_atk = self.streak = self.shake = 0
        self.foe_stun, self.my_stun, self.charge = float(self.init_up), 0.0, 0.0
        self.frozen = "hourglass" in self.relics  # enemy waits for your first answer
        self.correct, self.missed, self.floats, self.q = set(), {}, [], None
        self.spared, self.struck = False, False
        self.feed, self.feed_colour = "Fight!", BLACK
        self.next_question()
        self.go(self.fight)

    def next_question(self):
        unlocked = [q for c in self.visited for q in c["questions"]]
        chance = 0.25 - 0.05 * self.rand_up
        roll = random.random()
        if roll < chance:
            pool = unlocked
        elif roll < chance + (1 - chance) / 2:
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
        self.foe_hp -= damage
        self.bonus_atk += q["plusAttack"]
        self.max_hp += q["plusHealth"]
        heal = q["plusHealth"] + (1 if "vampire_fang" in self.relics else 0)
        self.hp = min(self.max_hp, self.hp + heal)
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
            if "iron_shield" in self.relics:
                hit *= 0.8
            hit = round(hit)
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
        self.text(self.enemy["name"] + bonus, 15, 28)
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
            self.button((150, 340 + i * step, 600, min(60, step - 6)), f"{i + 1}. {a}",
                        lambda i=i: self.answer(i), on=self.my_stun <= 0)
        if self.relics:
            self.text("Relics: " + ", ".join(sorted(self.relic_info[r][0] for r in self.relics)), 600, 16, width=660)
        for text, x, colour, age in self.floats:
            self.text(text, int(70 - age * 45), 40, colour, x)

    def win(self):
        log(f"FIGHT WON\t{self.cat['id']}\t{self.enemy['name']}")
        if len(self.visited) == len(self.cats):
            log(f"RUN WON\t{datetime.now():%Y-%m-%d %H:%M}")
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
                                                  pygame.K_4, pygame.K_5):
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
