"""Quiz Roguelike, tkinter version. Run: python quiz_game_tkinter.py"""
import math
import random
import re
import subprocess
import sys
import time
import traceback
import tkinter as tk
import xml.etree.ElementTree as ET
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from tkinter import font as tkfont

# ---------- settings ----------
MULTI_SET_EXTRAS = True  # False hides TRUE RANDOM and Wildcards, which need more than one question set

HERE = Path(__file__).parent
LOGS = HERE / "logs"  # progress files, kept out of git
SAVES = HERE / "saves"  # one unfinished run per user, also kept out of git
USER = ""  # set on the first screen, part of every log's name
LOG = None  # progress file of the current set and user
MAX_USERNAME = 20

# ---------- data ----------
# Sets are question_sets/<Name>.xml, with optional <Name>.enemies.xml and <Name>.relics.xml
# Sets without their own relics file use General Knowledge.relics.xml
# Text can use <b>bold</b>, and hints <br/>, written either as tags or escaped (&lt;b&gt;)
# A relic's <id> picks its effect in the code; <name> and <description> are only displayed
RANDOM = "TRUE RANDOM"  # mixes categories from every set; unlocked by winning any set
# health, min attack, max attack, speed per level, for sets without enemies
STATS = {1: (134,5,8,2.4), 2: (195,6,8,2.8), 3: (254,7,9,3.0), 4: (360,8,10,3.6), 5: (459,8,11,3.8), 6: (648,9,11,4.2)}

def level_stats(level):  # levels past the table carry on its trend, so there is no top level
    last = max(STATS)
    if level <= last:
        return STATS[level]
    extra, (health, low, high, speed) = level - last, STATS[last]
    return health + 150 * extra, low + (extra + 1) // 2, high + (extra + 1) // 2, speed + 0.3 * extra

# Hard mode multiplies enemy stats (HARD_INTERVAL is the time between attacks)
HARD_HEALTH, HARD_DAMAGE, HARD_INTERVAL = 1.25, 1.15, 0.85

# Wildcards: questions borrowed from completed sets
WILD_CHANCE, WILD_BONUS, WILD_COLOUR = 0.05, 10, "#000000"

def log_path(name):  # "World War II" played by john: progress_world_war_ii_john.txt
    return LOGS / f"progress_{name.lower().replace(' ', '_')}_{USER.lower()}.txt"

def save_path():
    return SAVES / f"save_{USER.lower()}.xml"

def combined_path():  # one line per winning run, across all of this user's sets
    return LOGS / f"combined_log_{USER.lower()}.txt"

def combined_row(name, date, hard, wildcards, bosses, no_hints, speedrun=False, run_time=None):
    return f"{name}\t{date}\tHard: {'on' if hard else 'off'}\tWildcards: {wildcards}\tBosses: {'on' if bosses else 'off'}\tNo Hints: {'on' if no_hints else 'off'}\tSpeedrun: {'on' if speedrun else 'off'}" + (f"\tTime: {run_time}" if run_time else "")

def find_sets():
    sets, bad = {}, []
    for f in sorted((HERE / "question_sets").glob("*.xml")):
        if f.name.endswith((".enemies.xml", ".relics.xml")):
            continue
        try:
            cats = load_categories(f)
            assert cats and all(any(not q["hard"] for q in c["questions"]) for c in cats)
            for c in cats:
                c["set"] = f.stem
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

BOLD_TAG = re.compile(r"(</?b>)", re.IGNORECASE)

def bold_runs(text, bold=False):
    """Split into (text, is it bold) pieces, and whether bold is still on at the end."""
    runs = []
    for part in BOLD_TAG.split(text):
        if BOLD_TAG.fullmatch(part):
            bold = part[1] != "/"
        elif part:
            runs.append((part, bold))
    return runs, bold

def load_categories(filename):
    cats = []
    for c in ET.parse(HERE / filename).getroot().findall("category"):
        col = c.find("colourId")
        cat = {"id": c.findtext("id"), "level": max(int(c.findtext("level")), 1),
               "colour": "#%02x%02x%02x" % tuple(int(col.get(k)) for k in "rgb"),
               "text": re.sub(r"<br\s*/?>", "\n", markup(c.find("mainText"))), "questions": []}
        for q in c.find("questions"):
            data = {k: int(q.findtext(k)) for k in
                    ("minPower", "maxPower", "plusAttack", "plusHealth", "stunTime")}
            answers = q.find("answerList")
            shown = markup(q.find("questionText"))
            # text is the question's name in the logs, so adding bold later keeps its progress
            data.update(text=BOLD_TAG.sub("", shown), shown=shown, cat=cat,
                        hard=q.get("type") == "difficult",  # question only asked on hard
                        # first normal answer is the correct one
                        answers=[markup(a) for a in answers if a.get("type") != "difficult"],
                        extra=[markup(a) for a in answers if a.get("type") == "difficult"])
            cat["questions"].append(data)
        cats.append(cat)
    return cats

class Item(dict):
    """A category or question. Only equal to itself: they contain each other, so comparing
    the contents of two identical ones (from different sets) would never end."""
    __eq__, __ne__, __hash__ = object.__eq__, object.__ne__, object.__hash__

def for_difficulty(cats, hard):
    """Copy of the categories with only what this difficulty is allowed to see."""
    out = []
    for c in cats:
        cat = Item(c, questions=[])
        cat["questions"] = [Item(q, cat=cat, answers=q["answers"] + (q["extra"] if hard else []))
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
    return {r.findtext("id"): (markup(r.find("name")), markup(r.find("description")))
            for r in ET.parse(HERE / filename).getroot().findall("relic")}

def format_time(seconds):
    minutes, tenths = divmod(round(seconds * 10), 600)
    return f"{minutes}:{tenths / 10:04.1f}"

def copy_to_clipboard(text):  # uses the system's own tool; False if there isn't one
    if sys.platform == "win32":
        commands, data = [["clip"]], text.encode("utf-16")
    else:
        commands = ([["pbcopy"]] if sys.platform == "darwin" else
                    [["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]])
        data = text.encode("utf-8")
    for command in commands:
        try:
            subprocess.run(command, input=data, check=True, timeout=3,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return True
        except (OSError, subprocess.SubprocessError):
            pass
    return False

def log(line):
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError as error:  # a locked file must not stop the fight
        print("Could not write to the log:", error)

def read_log():
    lines = LOG.read_text(encoding="utf-8").splitlines() if LOG.exists() else []
    answered = {l.split("\t")[2] for l in lines if l.startswith("CORRECT\t")}
    wins = sum(l.startswith("RUN WON") for l in lines)
    losses = sum(l.startswith("RUN LOST") for l in lines)
    return answered, wins, losses

# ---------- drawing ----------
WHITE, BLACK, GREY, BG = (255,255,255), (20,20,20), (185,185,185), (242,242,238)

WIDTH, HEIGHT = 900, 650  # everything is laid out at this size, then scaled to the window
FRAME_MS = 30
LONG_HINT = 12  # hints with more lines than this are folded away in the shop

def hex_colour(colour):  # tkinter wants "#rrggbb"
    return colour if isinstance(colour, str) else "#%02x%02x%02x" % colour

class Rect:
    def __init__(self, x, y, w, h):
        self.x, self.y, self.w, self.h = x, y, w, h
        self.right, self.bottom = x + w, y + h
        self.centerx, self.centery = x + w // 2, y + h // 2
        self.center = self.centerx, self.centery

    def collidepoint(self, point):
        return self.x <= point[0] < self.right and self.y <= point[1] < self.bottom

    def below(self, top):  # the part of the rect lower than top
        y = max(self.y, top)
        return Rect(self.x, y, self.w, self.bottom - y)

class Game:
    def __init__(self):
        LOGS.mkdir(exist_ok=True)
        self.root = tk.Tk()
        self.root.title("Quiz Roguelike (tkinter)")
        self.root.minsize(WIDTH // 2, HEIGHT // 2)
        self.fullscreen = False
        self.scale, self.left, self.top = 1, 0, 0  # window pixels per layout unit, and margins
        self.canvas = tk.Canvas(self.root, width=WIDTH, height=HEIGHT, bg=hex_colour(BG), highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        # negative sizes are pixels, positive ones would be points
        # Arial Narrow is what pygame picked for "arial" where it is installed
        family = "Arial Narrow" if "Arial Narrow" in tkfont.families(self.root) else "Arial"
        self.fonts = {s: tkfont.Font(self.root, family=family, size=-s) for s in (16, 20, 28, 40)}
        self.bold_fonts = {s: tkfont.Font(self.root, family=family, size=-s, weight="bold") for s in self.fonts}
        self.mouse, self.held, self.dirty = (-1, -1), set(), True
        self.sets, self.bad = find_sets()
        self.max_scroll, self.floats, self.shake = 0, [], 0
        self.track, self.dragging = None, False  # scrollbar
        self.opened = set()  # categories whose long hint is showing in the shop
        self.hits, self.view, self.scroll = [], self.login, 0
        self.username = ""  # as typed so far
        self.save_problem = ""  # why a saved run could not be opened
        self.skips = []  # map spots the debug user can right click
        self.page, self.pages = 0, 1
        self.hard_on, self.hard = set(), False  # set names switched to hard
        self.wild_on, self.wild = set(), []  # sets switched on as wildcards
        self.bosses_on, self.boss = False, None
        self.nohints_on = False
        self.speed_on, self.speedrun = False, False

    def on_resize(self, e):
        self.scale = min(e.width / WIDTH, e.height / HEIGHT)
        self.left, self.top = (e.width - WIDTH * self.scale) / 2, (e.height - HEIGHT * self.scale) / 2
        for size, font in [*self.fonts.items(), *self.bold_fonts.items()]:
            font.configure(size=-max(1, round(size * self.scale)))
        Game.wrap.cache_clear()  # measured with the old font sizes
        self.dirty = True

    def toggle_fullscreen(self):
        self.fullscreen = not self.fullscreen
        self.root.attributes("-fullscreen", self.fullscreen)  # on_resize does the rest

    def place(self, x, y):  # layout position -> window position
        return self.left + x * self.scale, self.top + y * self.scale

    def mouse_at(self, e):  # window position -> layout position
        return (e.x - self.left) / self.scale, (e.y - self.top) / self.scale

    @lru_cache(maxsize=4096)  # measuring text is slow in tkinter
    def wrap(self, text, size, width):
        lines, bold = [], False
        for para in text.split("\n"):
            line = ""
            for word in para.split():
                if "<" in word or bold:  # give each word its own tags, as bold can run over several lines
                    runs, bold = bold_runs(word, bold)
                    word = "".join(f"<b>{t}</b>" if b else t for t, b in runs)
                    if not word:  # just a tag
                        continue
                test = f"{line} {word}".strip().replace("</b> <b>", " ")
                if line and self.measure(test, size) > width * self.scale:
                    lines.append(line)
                    line = word
                else:
                    line = test
            lines.append(line)
        return lines

    def measure(self, line, size):
        return sum((self.bold_fonts if bold else self.fonts)[size].measure(part) for part, bold in bold_runs(line)[0])

    def rect(self, colour, rect, width=0, radius=0):
        """Filled rectangle, or an outline drawn inside its edge if width is given."""
        x, y, w, h = (rect.x, rect.y, rect.w, rect.h) if isinstance(rect, Rect) else rect
        if w <= 0 or h <= 0 or y >= HEIGHT or y + h <= 0:
            return
        colour = hex_colour(colour)
        (x, y), w, h = self.place(x, y), w * self.scale, h * self.scale
        width, radius = width * self.scale, radius * self.scale
        inset = width / 2
        x1, y1, x2, y2 = x + inset, y + inset, x + w - inset, y + h - inset
        style = dict(fill="", outline=colour, width=width) if width else dict(fill=colour, outline="", width=0)
        r = min(radius, w / 2, h / 2)
        if not r:
            self.canvas.create_rectangle(x1, y1, x2, y2, **style)
            return
        # tkinter has no rounded rectangles, so trace the corners as a polygon
        corners = (x2 - r, y1 + r, -90), (x2 - r, y2 - r, 0), (x1 + r, y2 - r, 90), (x1 + r, y1 + r, 180)
        points = [(cx + r * math.cos(math.radians(start + step)), cy + r * math.sin(math.radians(start + step)))
                  for cx, cy, start in corners for step in range(0, 91, 15)]
        self.canvas.create_polygon(points, **style)

    def circle(self, colour, centre, radius, width=0):
        (x, y), width = self.place(*centre), width * self.scale
        r = radius * self.scale - max(width, 1) / 2  # a fill gets a 1px edge
        style = dict(outline=hex_colour(colour), width=width) if width else dict(fill=hex_colour(colour), outline=hex_colour(colour))
        self.canvas.create_oval(x - r, y - r, x + r, y + r, **style)

    def lines(self, colour, points, width):
        self.canvas.create_line([self.place(*p) for p in points], fill=hex_colour(colour), width=width * self.scale)

    def text(self, text, y, size=20, colour=BLACK, x=450, width=840, centre=True):
        for line in self.wrap(text, size, width):
            if line and -2 * size < y < HEIGHT:  # skip text scrolled out of view
                left, top = self.place(x, y)
                if centre:
                    left -= self.measure(line, size) / 2
                for part, bold in bold_runs(line)[0]:
                    font = (self.bold_fonts if bold else self.fonts)[size]
                    self.canvas.create_text(left, top, text=part, font=font, fill=hex_colour(colour), anchor="nw")
                    left += font.measure(part)
            y += size + 6
        return y

    def button(self, rect, label, action, colour=(60,70,90), size=20, on=True):
        r = Rect(*rect)
        self.rect(colour if on else GREY, r, radius=8)
        lines = self.wrap(label, size, r.w - 16)
        self.text(label, r.centery - len(lines) * (size + 6) // 2 + 2, size, WHITE, r.centerx, r.w - 16)
        if on:
            self.hits.append((r, action))

    def go(self, view):
        self.view, self.scroll, self.confirm, self.max_scroll = view, 0, False, 0

    def scrollbar(self, top, bottom, end):
        """Set how far the area from top to bottom scrolls; end is where its content finished."""
        self.max_scroll = max(0, end + self.scroll - bottom)
        if self.max_scroll:
            height = bottom - top
            thumb = max(30, height * height // (height + self.max_scroll))
            y = top + (height - thumb) * min(self.scroll / self.max_scroll, 1)
            self.rect(GREY, (886, top, 10, height), radius=5)
            self.rect((60, 70, 90), (886, y, 10, thumb), radius=5)
            self.track = top, height, thumb

    def scroll_to(self, position):
        self.scroll = max(0, min(self.max_scroll, round(position)))
        self.draw()

    def drag_scrollbar(self, y):  # centres the thumb on the mouse
        top, height, thumb = self.track
        self.scroll_to((y - top - thumb / 2) / (height - thumb) * self.max_scroll)

    # --- screens ---
    def login(self):
        self.text("Quiz Roguelike", 150, 40)
        self.text("Enter your username", 230, 20)
        box = Rect(270, 270, 360, 54)
        self.rect(WHITE, box, radius=8)
        self.rect((60, 70, 90), box, 2, radius=8)
        self.text(self.username + "|", 282, 28)
        self.text(f"Example: barrettr", 334, 16)
        self.button((350, 380, 200, 50), "Continue", self.log_in, on=bool(self.username))

    def log_in(self):
        global USER
        if self.username:
            USER = self.username
            self.go(self.title)
            if save_path().exists():
                self.load_run()

    def type_username(self, e):
        if e.keysym in ("Return", "KP_Enter"):
            self.log_in()
        elif e.keysym == "BackSpace":
            self.username = self.username[:-1]
        elif len(self.username) < MAX_USERNAME and (e.char.isalnum() or e.char == "-"):
            self.username += e.char  # nothing that is unsafe in a file name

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
            card = Rect(100, y, 700, 82)
            hover = card.collidepoint(self.mouse)
            self.rect((226, 232, 244) if hover else WHITE, card, radius=10)
            self.rect((60, 70, 90) if hover else GREY, card, 2, radius=10)
            for j, colour in enumerate(stripes):  # several colours for the random mix
                self.rect(colour, (112, y + 12 + j * 58 // len(stripes), 10,
                          (j + 1) * 58 // len(stripes) - j * 58 // len(stripes)))
            self.text(name, y + 12, 28, x=140, width=440, centre=False)
            self.text(f"Won {wins}  |  Lost {losses}", y + 18, 16, x=700, width=180)
            if name == RANDOM:
                self.text("A different mix of categories from every set each run", y + 52, 16,
                          x=140, width=440, centre=False)
            else:
                self.rect(GREY, (140, y + 58, 440, 8), radius=4)
                if known:
                    self.rect((40, 150, 70), (140, y + 58, 440 * known // len(texts), 8), radius=4)
                if done:
                    self.text("100% COMPLETE", y + 52, 16, (20, 130, 40), x=700, width=180)
                elif known == len(texts):
                    self.text("Win a run for 100%", y + 52, 16, x=700, width=180)
            self.hits.append((card, lambda n=name: self.pick(n)))
            if name != RANDOM and known < len(texts):  # added after the card so it gets the click
                self.button((610, y + 44, 180, 30), f"{len(texts) - known} missing - view",
                            lambda n=name: self.show_missing(n), size=16)
        self.text("Quiz Roguelike", 24, 40)
        self.text(f"Playing as {USER}. Choose a question set to start a new run", 80, 20)
        problems = [self.save_problem] if self.save_problem else []
        if self.bad:
            problems.append("Could not load: " + ", ".join(self.bad))
        if problems:
            self.text("  |  ".join(problems), 108, 16, (190, 30, 30))
        if save_path().exists():
            self.button((20, 58, 130, 32), "Continue run", self.load_run, (40, 150, 70), 16)
        if pages > 1:
            self.button((30, 325, 50, 70), "<", lambda: self.turn(-1), size=28, on=self.page > 0)
            self.button((820, 325, 50, 70), ">", lambda: self.turn(1), size=28, on=self.page < pages - 1)
            self.text(f"Page {self.page + 1} of {pages}", 612, 16)
        if not combined_path().exists():
            self.button((20, 20, 90, 32), "Sync", self.sync, size=16)

    # --- run settings ---
    def log_lines(self, name):
        path = log_path(name)
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def won_set(self, name):
        return any(l.startswith("RUN WON") for l in self.log_lines(name))

    def completed(self, name):
        lines = self.log_lines(name)
        answered = {l.split("\t")[2] for l in lines if l.startswith("CORRECT\t")}
        return self.won_set(name) and all(q["text"] in answered for c in self.sets[name][0]
                                          for q in c["questions"] if not q["hard"])

    def nohints_available(self, name):  # once any other setting is, for this set
        return (self.won_set(name) or self.bosses_unlocked()
                or any(n != name and self.completed(n) for n in self.sets))

    def speedrun_available(self, name):  # beaten on Hard and 100% complete
        return (name in self.sets and self.completed(name)
                and any(l.startswith("RUN WON") and "HARD" in l.split("\t") for l in self.log_lines(name)))

    def pick(self, name):
        self.pending = name
        self.can_hard = self.won_set(name)
        self.can_boss = self.bosses_unlocked()
        self.can_nohints = self.nohints_available(name)
        self.can_speed = self.speedrun_available(name)
        self.can_wild = [n for n in self.sets if MULTI_SET_EXTRAS and n != name and self.completed(n)]
        if self.can_hard or self.can_boss or self.can_nohints or self.can_wild:
            self.go(self.settings)
        else:
            self.choose(name)

    def switch(self, x, y, label, on, action, colour):
        track = Rect(x, y, 46, 22)
        self.rect(colour if on else GREY, track, radius=11)
        self.circle(WHITE, (track.right - 11 if on else track.x + 11, track.centery), 9)
        self.text(label, y + 1, 16, x=x + 60, width=330, centre=False)
        self.hits.append((Rect(x - 6, y - 8, 380, 38), action))

    def settings(self):
        name = self.pending
        self.text(name, 24, 40)
        self.text("Choose your settings for this run", 80, 20)
        y = 140
        if self.can_hard:
            self.switch(260, y, "Hard", name in self.hard_on,
                        lambda: self.hard_on.symmetric_difference_update({name}), (190, 40, 40))
            y += 46
        if self.can_boss:
            self.switch(260, y, "Bosses", self.bosses_on, self.toggle_bosses, (120, 70, 150))
            y += 46
        if self.can_nohints:
            self.switch(260, y, "No Hints", self.nohints_on, self.toggle_nohints, (40, 110, 180))
            y += 46
        if self.can_speed:
            self.switch(260, y, "Speedrun", self.speed_on, self.toggle_speedrun, (220, 120, 20))
            y += 46
        if self.can_wild:
            self.text("Wildcard sets", y + 10, 20)
            for i, other in enumerate(self.can_wild):
                self.switch(80 + i % 2 * 400, y + 50 + i // 2 * 40, other, other in self.wild_on,
                            lambda o=other: self.wild_on.symmetric_difference_update({o}), BLACK)
        self.button((230, 570, 200, 48), "Back", lambda: self.go(self.title), (110, 110, 120))
        self.button((470, 570, 200, 48), "Start run", lambda: self.choose(name))
        self.help_button([*self.sets, RANDOM])  # last, so the pop-up covers the switches

    def toggle_nohints(self):
        self.nohints_on = not self.nohints_on

    def toggle_speedrun(self):
        self.speed_on = not self.speed_on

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
            (wild and MULTI_SET_EXTRAS, "Wildcard", "Switch on a 100% complete set to mix its questions into other sets' runs. "
                   f"{WILD_CHANCE:.0%} chance in total, shown in black, +{WILD_BONUS} damage."),
            (self.bosses_unlocked(), "Bosses", "The last fight of each level from 2 up is a boss "
                                               "with a special power, where the set has one."),
            (hard or wild or self.bosses_unlocked(), "No Hints",
             "Hides the information text in the shop and skips it before fights, except before a boss.")]
        entries.append((any(map(self.speedrun_available, names)), "Speedrun",
                        "No shops or hint screens. Win a fight to get a random relic. Your newest "
                        "questions are picked for you."))
        return [(title, text) for on, title, text in entries if on]

    def help_button(self, names):
        entries = self.unlocked_help(names)
        if not entries:
            return
        icon = Rect(848, 20, 32, 32)
        self.circle((60, 70, 90), icon.center, 16)
        self.text("i", 24, 20, WHITE, icon.centerx)
        if not icon.collidepoint(self.mouse):
            return
        height = 16 + sum(30 + 22 * len(self.wrap(text, 16, 390)) for _, text in entries)
        box = Rect(460, 58, 420, height)
        self.rect(WHITE, box, radius=10)
        self.rect((60, 70, 90), box, 2, radius=10)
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
                                 "on (sets not recorded)" if wild else "unknown", boss, "NOHINTS" in part, "SPEEDRUN" in part,
                                                  next((x[5:] for x in part if x.startswith("TIME ")), None))))
        LOGS.mkdir(exist_ok=True)
        combined_path().write_text("".join(row + "\n" for _, row in sorted(rows)), encoding="utf-8")

    def unanswered(self, c, answered):
        """Questions in a category that still count against 100%."""
        return [q for q in c["questions"] if not q["hard"] and q["text"] not in answered]

    def show_missing(self, name):
        self.missing_name = name
        self.go(self.missing_list)

    def missing_list(self):
        name = self.missing_name
        answered = {l.split("\t")[2] for l in self.log_lines(name) if l.startswith("CORRECT\t")}
        y = 150 - self.scroll
        for c in sorted(self.sets[name][0], key=lambda c: c["level"]):
            left = self.unanswered(c, answered)
            if not left:
                continue
            y = self.text(f"Level {c['level']}: {c['id']}  ({len(left)})", y, 20, c["colour"], 60, 780, False) + 2
            for q in left:
                y = self.text(q["shown"], y, 16, BLACK, 80, 760, False)
            y += 14
        self.rect(BG, (0, 0, 900, 140))  # header covers scrolled text
        self.scrollbar(145, 640, y + 20)
        self.text(f"{name}: missing for 100%", 20, 28)
        note = "Answer each of these correctly once in this set."
        if not self.won_set(name):
            note += " You also need to win a run."
        self.text(note, 62, 16)
        self.button((350, 92, 200, 40), "Back", lambda: self.go(self.title))

    def turn(self, step):
        self.page += step

    def random_unlocked(self):
        return MULTI_SET_EXTRAS and any(
                   line.startswith("RUN WON")
                   for name in self.sets if log_path(name).exists()
                   for line in log_path(name).read_text(encoding="utf-8").splitlines())

    def bosses_unlocked(self):  # every set must have been won
        return bool(self.sets) and all(
            log_path(n).exists() and "RUN WON" in log_path(n).read_text(encoding="utf-8")
            for n in self.sets)

    def toggle_bosses(self):
        self.bosses_on = not self.bosses_on

    def random_set(self):
        cats = []
        for level in sorted({c["level"] for s in self.sets.values() for c in s[0]}):
            pool = [c for s in self.sets.values() for c in s[0] if c["level"] == level]
            usual = max(sum(c["level"] == level for c in s[0]) for s in self.sets.values())
            cats += random.sample(pool, min(usual + 1, len(pool)))
        return cats, *self.random_extras(cats)

    def random_extras(self, cats):  # enemies and relics for a mix of categories
        enemies = [e for c in cats for e in self.sets[c["set"]][1] if e["category"] == c["id"]]
        for level in sorted({c["level"] for c in cats}):
            bosses = [[e for e in s[1] if e["category"] == "Boss" and e["level"] == level]
                      for s in self.sets.values()]
            enemies += next((b for b in bosses if b), [])  # from the first set with one at this level
        relics = [s[2] for n, s in sorted(self.sets.items(), key=lambda i: i[0] != "General Knowledge") if s[2]]
        return enemies, relics[0] if relics else {}

    def choose(self, name):
        self.set_up(name, self.random_set() if name == RANDOM else self.sets[name], name in self.hard_on,
                    self.bosses_on and self.bosses_unlocked(), self.nohints_on and self.nohints_available(name),
                    self.speed_on and self.speedrun_available(name), self.wild_on - {name})
        self.run_saved = False  # whether the save file belongs to this run
        log(f"RUN STARTED\t{datetime.now():%Y-%m-%d %H:%M}")
        self.go(self.map)

    def set_up(self, name, content, hard, bosses, no_hints, speedrun, wild):
        """Everything a run needs, with nothing visited or bought yet."""
        global LOG
        LOG = log_path(name)
        self.set_name = name
        cats, self.enemies, self.relic_info = content
        self.hard, self.bosses, self.no_hints, self.speedrun = hard, bosses, no_hints, speedrun
        self.cats = for_difficulty(cats, hard)
        self.wild_used = wild
        self.wild = []  # one list of questions per wildcard set, never the set being played
        for other in sorted(wild):
            black = [dict(c, colour=WILD_COLOUR) for c in self.sets[other][0]]
            self.wild.append([dict(q, wild=True) for c in for_difficulty(black, hard) for q in c["questions"]])
        self.history = history()
        self.visited, self.selected = [], []
        self.notice = ""  # speedrun: what the last fight earned
        self.started, self.run_time = time.monotonic(), None  # run_time: speedrun only
        self.share_label = "Share"
        self.opened = set()
        self.relics = set()
        self.revived = self.skipped = False
        self.boss = self.offer = None
        self.points = self.atk = self.hp_up = self.rand_up = self.init_up = 0

    # --- saved runs (only made in the shop) ---
    COUNTS = ("points", "atk", "hp_up", "rand_up", "init_up")
    SWITCHES = ("hard", "bosses", "no_hints", "revived", "skipped")

    def snapshot(self):
        """The run as XML. Categories and questions are saved by name and looked up again on loading."""
        root = ET.Element("save", set=self.set_name)
        for key in self.COUNTS:
            root.set(key, str(getattr(self, key)))
        for key in self.SWITCHES:
            root.set(key, "yes" if getattr(self, key) else "no")
        if self.boss:
            root.set("boss", self.boss["name"])
        if self.offer:
            root.set("offer", self.offer)
        for name in sorted(self.wild_used):
            ET.SubElement(root, "wildcard", set=name)
        for relic in sorted(self.relics):
            ET.SubElement(root, "relic", id=relic)
        if self.set_name == RANDOM:  # the mix is different every run
            for c in self.cats:
                ET.SubElement(root, "category", set=c["set"], id=c["id"])
        for c in self.visited:  # in the order they were played
            ET.SubElement(root, "visited", set=c["set"], id=c["id"])
        for q in self.selected:
            ET.SubElement(root, "selected", set=q["cat"]["set"], category=q["cat"]["id"]).text = q["text"]
        ET.indent(root)
        return ET.tostring(root, encoding="unicode")

    def save_run(self):
        data = self.snapshot()
        try:
            SAVES.mkdir(exist_ok=True)
            new = save_path().with_suffix(".tmp")  # swapped in when complete, so a crash can't spoil the old save
            new.write_text(data, encoding="utf-8")
            new.replace(save_path())
        except OSError as error:
            print(f"Could not save: {error!r}")
            self.saved_state = "failed"
        else:
            self.saved_state, self.run_saved = data, True

    def load_run(self):
        try:
            self.restore(ET.parse(save_path()).getroot())
            self.save_problem = ""
        except Exception as error:  # for example its question set was changed or removed
            print(f"Could not open {save_path().name}: {error!r}")
            self.save_problem = "Your saved run doesn't match the current question sets"
            self.go(self.title)

    def restore(self, root):
        def take(pool, taken, matches):  # the first match not already used, in case of repeated names
            found = next((x for x in pool if x not in taken and matches(x)), None)
            if found is None:
                raise ValueError("something in the save no longer exists")
            taken.append(found)

        def category(e):
            return lambda c: (c["set"], c["id"]) == (e.get("set"), e.get("id"))

        name, hard = root.get("set"), root.get("hard") == "yes"
        if name == RANDOM:
            cats, every = [], [Item(c) for s in self.sets.values() for c in s[0]]
            for e in root.findall("category"):
                take(every, cats, category(e))
            content = cats, *self.random_extras(cats)
        else:
            content = self.sets[name]
        self.set_up(name, content, hard, False, False, False, {e.get("set") for e in root.findall("wildcard")})
        for key in self.SWITCHES:
            setattr(self, key, root.get(key) == "yes")
        for key in self.COUNTS:
            setattr(self, key, int(root.get(key)))
        for e in root.findall("visited"):
            take(self.cats, self.visited, category(e))
        self.cat = self.visited[-1]
        for e in root.findall("selected"):
            take([q for c in self.visited for q in c["questions"]], self.selected, lambda q: (
                q["cat"]["set"], q["cat"]["id"], q["text"]) == (e.get("set"), e.get("category"), e.text))
        self.relics = {e.get("id") for e in root.findall("relic")}
        self.offer = root.get("offer")
        if not self.relic_info.keys() >= self.relics | ({self.offer} if self.offer else set()):
            raise ValueError("a relic in the save no longer exists")
        if root.get("boss"):
            self.boss = next(e for e in self.enemies if e["category"] == "Boss"
                             and (e["name"], e["level"]) == (root.get("boss"), self.cat["level"]))
        self.add_required()
        self.saved_state, self.run_saved = self.snapshot(), True
        self.go(self.shop)

    def clear_save(self):  # the run is over; leaves a save from a different run alone
        if self.run_saved:
            try:
                save_path().unlink(missing_ok=True)
            except OSError as error:
                print("Could not delete the save:", error)
            self.run_saved = False

    def map(self):
        level = min(c["level"] for c in self.cats if c not in self.visited)
        self.text(f"Map: choose a level {level} category", 20, 28)
        if self.notice:
            self.text(self.notice, 588, 16, (120, 70, 150), width=740)
        levels = sorted({c["level"] for c in self.cats})
        groups = [[c for c in self.cats if c["level"] == lv] for lv in levels]
        # squeeze columns, rows and circles to fit however many there are
        step = min(140, 700 / max(len(levels) - 1, 1))
        gaps = [min(130, 360 // max(len(group) - 1, 1)) for group in groups]
        size = int(min(35, step * 0.42, min(gaps) * 0.45))
        for i, (lv, group, gap) in enumerate(zip(levels, groups, gaps)):
            x = int(100 + i * step)
            self.text(f"Level {lv}" if step >= 70 else str(lv), 110, x=x)
            for j, c in enumerate(group):
                y = int(350 + (j - (len(group) - 1) / 2) * gap)
                open_ = lv == level and c not in self.visited
                self.circle(c["colour"], (x, y), size)
                self.circle(BLACK, (x, y), size, max(2, size // 7) if open_ else 1)
                if c in self.visited:
                    k = size / 35
                    self.lines(WHITE, [(x-15*k, y), (x-4*k, y+12*k), (x+17*k, y-13*k)], 6 * k)
                r = Rect(x - size, y - size, 2 * size, 2 * size)
                if r.collidepoint(self.mouse):
                    self.text(c["id"], 60)
                if open_:
                    self.hits.append((r, lambda c=c: self.enter(c)))
                    if USER.lower() == "debug":
                        self.skips.append((r, lambda c=c: self.skip(c)))

    def answered_now(self):  # includes answers from the run in progress
        return {text for text, (right, _) in self.history.items() if right}

    def enter(self, cat):
        self.cat = cat
        self.visited.append(cat)
        last = all(c in self.visited for c in self.cats if c["level"] == cat["level"])
        bosses = [e for e in self.enemies if e["category"] == "Boss" and e["level"] == cat["level"]]
        self.boss = random.choice(bosses) if self.bosses and last and bosses else None
        if self.speedrun:
            self.pick_newest()
            self.start_fight()
        elif not self.no_hints or self.boss:  # the boss warning is still worth showing
            self.go(self.info)
        elif len(self.visited) == 1:
            self.first_fight()
        else:
            self.open_shop()

    def skip(self, cat):
        """Debug user only: count a category as won without fighting, then open the shop."""
        self.cat, self.boss = cat, None
        self.visited.append(cat)
        if len(self.visited) == 1:
            self.selected = list(cat["questions"])  # as the first fight would have
        self.enemy, self.missed = {"name": "debug skip"}, {}
        self.win()
        if len(self.visited) < len(self.cats) and not self.speedrun:  # speedruns have no shops
            self.skipped = True
            self.open_shop()

    def leave_skipped(self):
        self.skipped = False
        self.go(self.map)

    def info(self):
        hint = "No Hints" if self.no_hints else self.cat["text"]
        fits = 140 + 26 * len(self.wrap(hint, 20, 840)) <= 440
        button_y = 500 if fits else 590
        bottom = button_y - (60 if self.boss else 10)
        if fits:
            self.text(hint, 140)
        else:  # scrolls between the title bar and the button, which are drawn over it
            y = self.text(hint, 105 - self.scroll)
            self.rect(BG, (0, 0, 900, 95))
            self.rect(BG, (0, bottom, 900, HEIGHT - bottom))
            self.scrollbar(100, bottom, y)
        self.rect(self.cat["colour"], (0, 30, 900, 60))
        self.text(self.cat["id"], 44, 28, WHITE)
        if self.boss:
            self.text(f"BOSS FIGHT: {self.boss['name']} - {self.boss['desc']}", button_y - 50, 20, (120, 70, 150))
        if len(self.visited) == 1:  # no shop on the first level
            self.button((350, button_y, 200, 50), "Fight!", self.first_fight)
        else:
            self.button((350, button_y, 200, 50), "Go to shop", self.open_shop)

    def first_fight(self):
        self.selected = list(self.cat["questions"])
        self.start_fight()

    def open_shop(self):
        left = [r for r in self.relic_info if r not in self.relics]
        self.offer = random.choice(left) if left else None
        self.saved_state = None  # what the save file holds, once saved from this shop
        self.add_required()
        self.go(self.shop)

    def buy(self):
        self.relics.add(self.offer)
        self.offer = None
        self.points -= 1

    def attack_step(self, upgrade):
        """Damage added by one attack upgrade, counting from 0: 3, 3, 2, 2, then 1 each."""
        return 3 if upgrade < 2 else 2 if upgrade < 4 else 1

    def attack_bonus(self):
        return sum(self.attack_step(i) for i in range(self.atk))

    def upgrade(self, attr):
        setattr(self, attr, getattr(self, attr) + 1)
        self.points -= 1
        self.confirm = False

    def toggle(self, q):
        if q in self.required_questions():
            return
        if q in self.selected:
            self.selected.remove(q)
        elif len(self.selected) < self.need:
            self.selected.append(q)

    def question_limit(self):
        # up to 3x (hard: 4x) the normal question count of the first category played
        base = sum(not q["hard"] for q in self.visited[0]["questions"])
        usual = min((4 if self.hard else 3) * base, sum(len(c["questions"]) for c in self.visited))
        return max(usual, len(self.required_questions()))  # grows to fit every required question

    def required_questions(self):
        """Always selected and asked first: the current category, and anything never answered correctly."""
        answered = self.answered_now()
        return [q for c in self.visited for q in c["questions"] if c is self.cat or q["text"] not in answered]

    def add_required(self):
        """Select the required questions, keeping the player's own picks that still fit."""
        required = self.required_questions()
        own = [q for q in self.selected if q not in required]
        room = self.question_limit() - len(required)
        self.selected = required + own[max(len(own) - room, 0):]

    def pick_newest(self):
        """Select the required questions, then the newest others that fit, replacing the current choice."""
        self.selected = [q for c in self.visited for q in c["questions"]]
        self.add_required()

    def try_fight(self):
        if self.points and not self.confirm:
            self.confirm = True
        else:
            self.start_fight()

    def shop(self):
        self.need = self.question_limit()
        answered, required = self.answered_now(), self.required_questions()
        # scrolling list first, header drawn over it
        top, y = 215, 225 - self.scroll
        for c in self.visited:
            y = self.text(f"{c['id']}", y, 28, c["colour"], 30, 830, False)
            if not self.no_hints:
                lines = len(self.wrap(c["text"], 16, 830))
                if lines > LONG_HINT:  # tucked away so the questions stay easy to reach
                    shown = c["id"] in self.opened
                    if top <= y < HEIGHT:
                        self.button((30, y, 130, 28), "Hide info" if shown else "Show info",
                                    lambda i=c["id"]: self.opened.symmetric_difference_update({i}), size=16)
                    y += 36
                if lines <= LONG_HINT or shown:
                    y = self.text(c["text"], y, 16, BLACK, 30, 830, False) + 8
            for q in c["questions"]:
                extras = "".join(f", {lbl} {q[k]}" for k, lbl in
                                 (("plusAttack", "+attack"), ("plusHealth", "+health"),
                                  ("stunTime", "stun")) if q[k])
                label = f"{q['shown']}  [{q['minPower']}-{q['maxPower']} dmg{extras}]"
                needed = (self.set_name != RANDOM and not q["hard"]
                          and q["text"] not in answered)
                lines = self.wrap(label, 16, 780)
                r = Rect(30, y, 840, len(lines) * 22 + 12)
                y = r.bottom + 6
                if r.bottom <= top or r.y - 10 >= HEIGHT:  # scrolled out of view
                    continue
                self.rect(c["colour"], r, radius=6)
                tick = Rect(40, r.centery - 9, 18, 18)
                self.rect(GREY if q in required else WHITE, tick, 0 if q in self.selected else 2)
                if q in self.selected:
                    self.lines(BLACK, [(tick.x+3, tick.y+9), (tick.x+7, tick.y+14), (tick.x+15, tick.y+4)], 3)
                self.text(label, r.y + 8, 16, WHITE, 70, 780, False)
                if needed:
                    self.rect((250, 200, 40), (762, r.y - 10, 112, 20), radius=8)  # top right corner
                    self.text("Not yet correct", r.y - 9, 16, BLACK, 818)
                self.hits.append((r.below(top), lambda q=q: self.toggle(q)))
        self.rect(BG, (0, 0, 900, top))
        self.scrollbar(top + 5, 640, y)
        self.text(f"Shop: {self.points} skill point(s)", 10, 28)
        skills = [("atk", f"Attack +{self.attack_step(self.atk)} (now {self.attack_bonus()})"),
                  ("hp_up", f"Health +15 (now {100 + self.hp_up * 15})"),
                  ("rand_up", f"Random -5% (now {20 - self.rand_up * 5}%)"),
                  ("init_up", f"Initiative +1s (now {self.init_up}s)")]
        for i, (attr, label) in enumerate(skills):
            on = self.points > 0 and not (attr == "rand_up" and self.rand_up >= 4)
            self.button((20 + i * 218, 50, 206, 44), label, lambda a=attr: self.upgrade(a), size=16, on=on)
        fixed = len(required)
        self.text(f"Your picks: {len(self.selected) - fixed}/{self.need - fixed}, plus {fixed} required" + (f"  |  BOSS: {self.boss['desc']}" if self.boss else ""), 142,
                  16 if self.boss else 20)
        relic = ("Relic - {}: {}".format(*self.relic_info[self.offer]) if self.offer
                 else "No relic on offer")
        self.button((60, 100, 780, 36), relic, self.buy, (120, 70, 150), 16,
                    on=self.points > 0 and self.offer is not None)
        auto = Rect(244, 168, 48, 40)
        self.button((auto.x, auto.y, auto.w, auto.h), "AUTO", self.pick_newest, size=16)
        if self.skipped:  # debug: this category is already done
            self.button((300, 168, 300, 40), "Back to map", self.leave_skipped)
        else:
            self.button((300, 168, 300, 40), "Click again to keep point" if self.confirm else "Fight!",
                        self.try_fight, on=len(self.selected) == self.need)
        saved = self.saved_state == self.snapshot()  # any change since makes it unsaved again
        self.button((608, 168, 100, 40), "Saved!" if saved else "Save failed" if self.saved_state == "failed" else "Save",
                    self.save_run, (40, 150, 70), 16)
        self.button((716, 168, 100, 40), "Main menu", lambda: self.go(self.title), (110, 110, 120), 16, on=saved)
        for area, x, y, tip in (  # drawn last so they sit on top
                (auto, 150, 214, f"Selects your required questions and the newest others, {self.need} in total, "
                                 "replacing your current picks."),
                (Rect(456, 50, 206, 44), 399, 98, "The chance of being asked any question you have unlocked, "
                                                  "not just the ones you selected."),
                (Rect(674, 50, 206, 44), 566, 98, "Enemies start each fight stunned for this long, "
                                                  "delaying their first attack.")):
            if area.collidepoint(self.mouse):
                box = Rect(x, y, 320, 16 + 22 * len(self.wrap(tip, 16, 300)))
                self.rect(WHITE, box, radius=8)
                self.rect((60, 70, 90), box, 2, radius=8)
                self.text(tip, box.y + 10, 16, BLACK, box.x + 10, 300, False)

    # --- fight ---
    def start_fight(self):
        level = self.cat["level"]
        pool = [e for e in self.enemies if e["level"] == level and e["category"] != "Boss"]
        if not pool:
            hp, lo, hi, speed = level_stats(level)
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
        self.must_ask = random.sample(self.required_questions(), len(self.required_questions()))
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
        if self.must_ask:  # required questions come first
            pool = [self.must_ask.pop()]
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
            self.feed, self.feed_colour = f"Wrong! The answer is: {right}", (190, 30, 30)
            if "second_chance" in self.relics and not self.spared:
                self.spared = True
                self.next_question()
            else:
                self.my_stun = 2.5 if "quick_recovery" in self.relics else 5.0
            return
        self.streak += 1
        damage = random.randint(q["minPower"], q["maxPower"]) + self.attack_bonus() + self.bonus_atk
        if "sharpened_quill" in self.relics:
            damage += random.randint(1, 4)
        if "opening_strike" in self.relics and not self.struck:
            damage += 20
        self.struck = True
        if "combo_charm" in self.relics and self.streak % 3 == 0:
            damage *= 2
        if q.get("wild"):
            damage += WILD_BONUS
        if self.power == "armour":
            damage = round(damage * 0.6)
        elif self.power == "block":
            damage = max(damage - 5, 0)
        before = max(self.foe_hp, 0)  # health as the player sees it
        self.foe_hp -= damage
        if damage and max(self.foe_hp, 0) == before:
            self.force_win()
            return
        plus_atk, plus_hp = (0, 0) if self.power == "nullify" else (q["plusAttack"], q["plusHealth"])
        self.bonus_atk += plus_atk
        self.max_hp += plus_hp
        heal = plus_hp + (1 if "vampire_fang" in self.relics else 0)
        self.hp = min(self.max_hp, self.hp + heal)
        if self.power != "immune":
            self.foe_stun += q["stunTime"]
        self.correct.add(q["text"])
        self.record(q, True)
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
            lost = 1 - self.hp / self.max_hp
            self.shake = 0.25 * min(lost / 0.8, 1)  # full shake at 20% health or less
            self.float_text(f"-{hit}", 230, (190, 50, 50))
            if self.hp <= 0 and "phoenix_feather" in self.relics and not self.revived:
                self.revived = True
                self.hp = 25
                self.feed, self.feed_colour = "Phoenix Feather saved you!", (20, 130, 40)
            if self.hp <= 0:
                log(f"RUN LOST\t{datetime.now():%Y-%m-%d %H:%M}\t{self.cat['id']}" + self.stop_timer())
                self.clear_save()
                self.go(self.lost)

    def bar(self, x, y, value, maximum, label, colour):
        self.rect(GREY, (x, y, 380, 22))
        self.rect(colour, (x, y, int(380 * max(value, 0) / maximum), 22))
        self.text(f"{label}: {max(value, 0)}/{maximum}", y + 30, x=x + 190)

    def fight(self):
        bonus = "  (+20% damage)" if self.enemy["category"] == self.cat["id"] else ""
        self.text(("HARD: " if self.hard else "") + self.enemy["name"] + bonus, 15, 28)
        if self.power:
            self.text("BOSS: " + self.enemy["desc"], 48, 16, (120, 70, 150))
        self.bar(40, 70, self.hp, self.max_hp, "You", (40, 150, 70))
        self.bar(480, 70, self.foe_hp, self.enemy["health"], "Enemy", (190, 50, 50))
        charge = min(self.charge / self.enemy["speed"], 1)  # enemy attack meter
        self.rect((230, 150, 30), (480, 94, int(380 * charge), 6))
        foe = ("Enemy stunned until you answer" if self.frozen
               else f"Enemy stunned {self.foe_stun:.1f}s" if self.foe_stun > 0
               else "Orange bar: enemy attack")
        me = f"    YOU ARE STUNNED {self.my_stun:.1f}s" if self.my_stun > 0 else ""
        self.text(foe + me, 135)
        self.text(self.feed, 175, colour=self.feed_colour)
        self.rect(self.q["cat"]["colour"], (40, 220, 820, 100), radius=10)
        self.text(self.q["shown"], 240, 20, WHITE, width=780)
        step = min(72, 260 // len(self.options))  # squeeze to fit more than 3 answers
        for i, a in enumerate(self.options):
            self.button((150, 340 + i * step, 600, min(60, step - 6)), f"{a}",
                        lambda i=i: self.answer(i), on=self.my_stun <= 0)
        if self.relics:
            self.text("Relics: " + ", ".join(sorted(self.relic_info[r][0] for r in self.relics)), 600, 16, width=660)
        for text, x, colour, age in self.floats:
            self.text(text, int(70 - age * 45), 40, colour, x)

    def force_win(self):
        """Fallback: the enemy was already at 0, so an earlier hit should have ended the fight but something failed."""
        print("Fallback used: the enemy was already at 0 health, so the fight was ended")
        try:
            self.win()
        except Exception:
            traceback.print_exc()
            self.go(self.map if self.speedrun and len(self.visited) < len(self.cats) else self.won)

    def win(self):
        log(f"FIGHT WON\t{self.cat['id']}\t{self.enemy['name']}")
        if len(self.visited) == len(self.cats):
            try:
                if not combined_path().exists():
                    self.sync()  # keep earlier wins, before this one is logged
            except OSError as error:
                print("Could not build the combined log:", error)
            date = f"{datetime.now():%Y-%m-%d %H:%M}"
            log(f"RUN WON\t{date}" + ("\tHARD" if self.hard else "") + ("\tNOHINTS" if self.no_hints else "")
                + ("\tSPEEDRUN" if self.speedrun else "") + self.stop_timer())
            self.clear_save()
            wildcards = ", ".join(sorted(self.wild_used)) or "none"
            try:
                with combined_path().open("a", encoding="utf-8") as f:
                    f.write(combined_row(self.set_name, date, self.hard, wildcards, self.bosses, self.no_hints,
                                         self.speedrun, self.run_time) + "\n")
            except OSError as error:
                print("Could not write to the combined log:", error)
        else:
            self.points += 1
        if self.speedrun and len(self.visited) < len(self.cats):
            self.speedrun_reward()
            self.go(self.map)
        else:
            self.go(self.won)

    def speedrun_reward(self):
        self.notice = f"You defeated {self.enemy['name']}!"
        left = [r for r in self.relic_info if r not in self.relics]
        if left:
            relic = random.choice(left)
            self.relics.add(relic)
            self.notice += " New relic - {}: {}".format(*self.relic_info[relic])

    def stop_timer(self):  # returns the extra log field
        if not self.speedrun:
            return ""
        self.run_time = format_time(time.monotonic() - self.started)
        return f"\tTIME {self.run_time}"

    def breakdown(self):
        won = self.view != self.lost
        settings = [label for on, label in ((self.hard, "Hard"), (self.bosses, "Bosses"),
                    (self.no_hints, "No Hints"), (self.speedrun, "Speedrun")) if on]
        wildcards = sorted(self.wild_used)
        if wildcards:
            settings.append("Wildcards: " + ", ".join(wildcards))
        lines = [f"Quiz Roguelike - {self.set_name}",
                 f"{'VICTORY' if won else 'DEFEAT'} - {datetime.now():%Y-%m-%d}",
                 "Settings: " + (", ".join(settings) or "Normal")]
        if self.run_time:
            lines.append(f"Time: {self.run_time}")
        return "\n".join(lines)

    def share(self):
        text = self.breakdown()
        if copy_to_clipboard(text):
            self.share_label = "Copied!"
        else:  # no clipboard tool: leave it somewhere it can be copied from
            (LOGS / f"last_share_{USER.lower()}.txt").write_text(text, encoding="utf-8")
            self.share_label = "Saved to logs"

    def review(self, heading, label, action):
        y = 180 - self.scroll
        self.text("Questions you missed" if self.missed else "No questions missed!", y, 20)
        y += 40
        for q in self.missed.values():
            y = self.text(q["shown"], y, 20, q["cat"]["colour"])
            y = self.text("Answer: " + q["answers"][0], y, 16) + 14
        self.rect(BG, (0, 0, 900, 170))
        self.scrollbar(175, 640, y + 10)
        self.text(heading, 30, 28)
        final = self.view == self.lost or len(self.visited) == len(self.cats)
        if final and self.run_time:
            self.text(f"Time: {self.run_time}", 70)
        self.button((240 if final else 350, 105, 200, 45), label, action)
        if final:
            self.button((460, 105, 200, 45), self.share_label, self.share, (40, 110, 180))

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
        self.dirty = False
        self.canvas.delete("all")
        self.hits, self.skips = [], []
        self.track = None
        self.view()
        if self.scroll > self.max_scroll:  # the content got shorter
            self.scroll_to(self.max_scroll)
            return
        # bottom right corner, or top right where a list scrolls through the bottom
        scrolls = self.view in (self.shop, self.won, self.lost, self.missing_list)
        self.button((776, 10 if scrolls else 616, 110, 26), "Exit fullscreen" if self.fullscreen else "Fullscreen",
                    self.toggle_fullscreen, (110, 110, 120), 16)
        if self.view == self.fight and self.shake > 0:  # shake and red border
            power = 6 * self.scale * self.shake / 0.25
            self.canvas.move("all", random.uniform(-power, power), random.uniform(-power, power))
            self.rect((210, 40, 40), (0, 0, WIDTH, HEIGHT), 8)
        self.cover_margins()

    def cover_margins(self):  # hides anything hanging over the edge of the layout
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        right, bottom = self.place(WIDTH, HEIGHT)
        for x1, y1, x2, y2 in ((0, 0, self.left, h), (right, 0, w, h), (0, 0, w, self.top), (0, bottom, w, h)):
            if x2 - x1 >= 1 and y2 - y1 >= 1:
                self.canvas.create_rectangle(x1, y1, x2, y2, fill=hex_colour(BG), width=0)

    def on_motion(self, e):
        self.mouse, self.dirty = self.mouse_at(e), True  # hover effects, redrawn on the next tick

    def on_leave(self, e):
        self.mouse, self.dirty = (-1, -1), True

    def on_click(self, e):
        self.mouse = x, y = self.mouse_at(e)
        if self.track and 884 <= x < WIDTH and self.track[0] <= y < self.track[0] + self.track[1]:
            self.dragging = True
            self.drag_scrollbar(y)
            return
        for rect, action in reversed(self.hits):
            if rect.collidepoint(self.mouse):
                action()
                break
        self.draw()  # refresh hit boxes before the next event

    def on_right_click(self, e):
        for rect, action in self.skips:
            if rect.collidepoint(self.mouse_at(e)):
                action()
                self.draw()
                break

    def on_wheel(self, notches):  # positive is up
        if self.max_scroll:
            self.scroll_to(self.scroll - notches * 40)

    def on_drag(self, e):
        self.mouse, self.dirty = self.mouse_at(e), True
        if self.dragging and self.track:
            self.drag_scrollbar(self.mouse[1])

    def on_release(self, e):
        self.dragging = False

    def on_key(self, e):
        if e.keysym == "F11" or (e.keysym == "Escape" and self.fullscreen):
            if e.keycode not in self.held:
                self.held.add(e.keycode)
                self.toggle_fullscreen()
            return
        if self.view == self.login:  # before the repeat check, so backspace can be held
            self.held.add(e.keycode)
            self.type_username(e)
            self.draw()
            return
        keys = {"Up": self.scroll - 40, "Down": self.scroll + 40, "Prior": self.scroll - 380,
                "Next": self.scroll + 380, "Home": 0, "End": self.max_scroll}
        if self.max_scroll and e.keysym in keys:  # these are fine to hold
            self.scroll_to(keys[e.keysym])
            return
        if e.keycode in self.held:  # tkinter repeats held keys, which would answer several questions
            return
        self.held.add(e.keycode)
        if self.view == self.title and e.keysym in ("Left", "Right"):
            step = 1 if e.keysym == "Right" else -1
            if 0 <= self.page + step < self.pages:
                self.turn(step)
        elif e.keysym in ("1", "2", "3", "4", "5", "6"):
            self.answer(int(e.keysym) - 1)
        self.draw()

    def tick(self):
        now = time.monotonic()
        dt, self.last_tick = now - self.last_tick, now
        fighting = self.view == self.fight
        self.update(dt)
        if fighting or self.dirty:  # other screens only change after input
            self.draw()
        self.root.after(FRAME_MS, self.tick)

    def run(self):
        self.canvas.bind("<Configure>", self.on_resize)
        self.canvas.bind("<Motion>", self.on_motion)
        self.canvas.bind("<Leave>", self.on_leave)
        self.canvas.bind("<Button-1>", self.on_click)
        self.canvas.bind("<Button-3>", self.on_right_click)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.root.bind("<KeyPress>", self.on_key)
        self.root.bind("<KeyRelease>", lambda e: self.held.discard(e.keycode))
        self.root.bind("<FocusOut>", lambda e: self.held.clear())  # the release would be missed
        per_notch = 1 if sys.platform == "darwin" and tk.TkVersion < 8.7 else 120
        self.root.bind("<MouseWheel>", lambda e: self.on_wheel(e.delta / per_notch))
        if self.root.tk.call("tk", "windowingsystem") == "x11":  # older Linux Tk: wheel is buttons 4 and 5
            self.root.bind("<Button-4>", lambda e: self.on_wheel(1))
            self.root.bind("<Button-5>", lambda e: self.on_wheel(-1))
        self.last_tick = time.monotonic()
        self.tick()
        self.root.mainloop()

if __name__ == "__main__":
    Game().run()
