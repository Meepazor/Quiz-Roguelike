"""Quiz Roguelike, tkinter version. Run: python quiz_game_tkinter.py"""
import math
import random
import re
import subprocess
import sys
import time
import tkinter as tk
import xml.etree.ElementTree as ET
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from tkinter import font as tkfont

from quiz_content import (BOLD_TAG, EFFECTS, Content, bold_runs, cover, describe, gaps, is_mastered, markup, notes_line,
                          plain, work_out_stats)

HERE = Path(__file__).parent
LOGS = HERE / "logs"  # progress files, kept out of git
SAVES = HERE / "saves"  # one unfinished run per user, also kept out of git
USER = ""  # set on the first screen, part of every log's name
LOG = None  # progress file of the current set and user
MAX_USERNAME = 20

# ---------- data ----------
# Sets are question_sets/<Name>.xml, with optional <Name>.enemies.xml, .relics.xml, .items.xml and .events.xml
# Everything shared by all sets, including the balance numbers, is in config/ (see config/README.md)
# Text can use <b>bold</b>, and hints <br/>, written either as tags or escaped (&lt;b&gt;)
RANDOM = "TRUE RANDOM"  # mixes categories from every set; unlocked by winning any set
SET_EXTRAS = ("enemies", "relics", "items", "events")
CONTENT = Content(HERE / "config")
GAME = CONTENT.game
SKILLS, HARD = GAME["skills"], GAME["hard"]
# Wildcards: questions borrowed from completed sets
WILD_CHANCE, WILD_BONUS, WILD_COLOUR = (GAME["wildcard"]["chance"] / 100, GAME["wildcard"]["bonus"],
                                        GAME["wildcard"]["colour"])

def log_path(name):  # "World War II" played by john: progress_world_war_ii_john.txt
    return LOGS / f"progress_{name.lower().replace(' ', '_')}_{USER.lower()}.txt"

def save_path():
    return SAVES / f"save_{USER.lower()}.xml"

def combined_path():  # one line per winning run, across all of this user's sets
    return LOGS / f"combined_log_{USER.lower()}.txt"

def combined_row(name, date, hard, wildcards, bosses, no_hints, speedrun=False, run_time=None, extras=""):
    return f"{name}\t{date}\tHard: {'on' if hard else 'off'}\tWildcards: {wildcards}\tBosses: {'on' if bosses else 'off'}\tNo Hints: {'on' if no_hints else 'off'}\tSpeedrun: {'on' if speedrun else 'off'}" + (f"\tTime: {run_time}" if run_time else "") + extras

def find_sets():
    sets, bad = {}, []
    for f in sorted((HERE / "question_sets").glob("*.xml")):
        if f.stem.rpartition(".")[2] in SET_EXTRAS:
            continue
        try:
            cats = load_categories(f)
            assert cats and all(any(not q["hard"] for q in c["questions"]) for c in cats)
            for c in cats:
                c["set"] = f.stem
            ef = f.with_name(f.stem + ".enemies.xml")
            sets[f.stem] = (cats, load_enemies(ef) if ef.exists() else [], CONTENT.for_set(f.parent, f.stem))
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
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")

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
LONG_HINT = GAME["notes"]["fold_lines"]  # hints with more lines than this are folded away in the shop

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
        self.scholar_on, self.challenges_on = None, set()  # picked in the settings
        self.earned, self.stats = set(), {}  # achievements
        self.toasts = []  # [message, when it goes away]
        self.quiz = self.event = None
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
            self.refresh_progress(announce=False)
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
        if CONTENT.problems:
            more = f" (+{len(CONTENT.problems) - 1} more)" if len(CONTENT.problems) > 1 else ""
            problems.append(f"Config - {CONTENT.problems[0]}{more}")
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
        self.button((14, 616, 110, 26), "Library", self.open_library, (40, 110, 180), 16)
        self.button((132, 616, 170, 26), f"Achievements {len(self.earned)}/{len(CONTENT.achievements)}",
                    lambda: self.go(self.achievements), (120, 70, 150), 16)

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
        self.can_wild = [n for n in self.sets if n != name and self.completed(n)]
        self.scholars = [r for r in CONTENT.scholars.values() if self.unlocked(r)]
        extras = len(self.scholars) > 1 or any(map(self.unlocked, CONTENT.challenges.values()))
        if self.can_hard or self.can_boss or self.can_nohints or self.can_wild or extras:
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
        scholar = CONTENT.scholars.get(self.scholar_id())
        if scholar:
            self.button((180, 512, 260, 40), f"Playing as: {scholar['name']}",
                        lambda: self.go(self.pick_scholar), (40, 110, 180), 16)
        if CONTENT.challenges:
            self.button((460, 512, 260, 40), f"Challenges: {len(self.challenge_ids())} on",
                        lambda: self.go(self.pick_challenges), (120, 70, 150), 16)
        self.button((230, 570, 200, 48), "Back", lambda: self.go(self.title), (110, 110, 120))
        self.button((470, 570, 200, 48), "Start run", lambda: self.choose(name))
        self.help_button([*self.sets, RANDOM])  # last, so the pop-up covers the switches

    def unlocked(self, record):  # scholars and challenges; the debug user has everything
        return not record.get("unlock") or record["unlock"] in self.earned or USER.lower() == "debug"

    def scholar_id(self):
        if self.scholar_on in CONTENT.scholars and self.unlocked(CONTENT.scholars[self.scholar_on]):
            return self.scholar_on
        return next((k for k, r in CONTENT.scholars.items() if self.unlocked(r)), None)

    def challenge_ids(self):
        return [k for k, r in CONTENT.challenges.items() if k in self.challenges_on and self.unlocked(r)]

    def cards(self, records, chosen, action):
        """A scrolling list of things to pick, with what unlocks the locked ones."""
        y = 150 - self.scroll
        for key, record in records.items():
            open_ = self.unlocked(record)
            card = Rect(80, y, 780, 56)
            y += 64
            if card.bottom <= 140 or card.y >= HEIGHT:
                continue
            on = key in chosen
            self.rect((226, 240, 228) if on else WHITE if open_ else (230, 230, 228), card, radius=8)
            self.rect((40, 150, 70) if on else GREY, card, 3 if on else 1, radius=8)
            self.text(record["name"], card.y + 6, 20, BLACK if open_ else (120, 120, 120), 96, 740, False)
            needs = "" if open_ else "Locked: " + CONTENT.achievements[record["unlock"]]["desc"]
            self.text(needs or record["desc"], card.y + 31, 16, (90, 90, 90), 96, 750, False)
            if open_:
                self.hits.append((card.below(140), lambda k=key: action(k)))
        self.rect(BG, (0, 0, WIDTH, 140))
        self.scrollbar(145, 640, y + 10)
        self.button((350, 88, 200, 40), "Done", lambda: self.go(self.settings))

    def pick_scholar(self):
        def pick(key):
            self.scholar_on = key
        self.cards(CONTENT.scholars, {self.scholar_id()}, pick)
        self.text("Who will you play as?", 30, 28)

    def pick_challenges(self):
        self.cards(CONTENT.challenges, self.challenge_ids(), lambda k: self.challenges_on.symmetric_difference_update({k}))
        self.text("Challenges make a run harder", 30, 28)

    # --- achievements and library ---
    def refresh_progress(self, announce=True):
        """Work out this user's achievements from their logs."""
        logs = {name: self.log_lines(name) for name in [*self.sets, RANDOM]}
        texts = {name: {q["text"] for c in s[0] for q in c["questions"]} for name, s in self.sets.items()}
        self.stats = work_out_stats(logs, texts, GAME["mastery"]["right"])
        earned = {k for k, a in CONTENT.achievements.items() if self.stats[a["stat"]] >= a["at_least"]}
        if announce:
            for key in CONTENT.achievements:
                if key in earned - self.earned:
                    opens = [r["name"] for r in [*CONTENT.scholars.values(), *CONTENT.challenges.values()]
                             if r.get("unlock") == key]
                    self.toast(f"Achievement: {CONTENT.achievements[key]['name']}"
                               + (f" - unlocked {', '.join(opens)}" if opens else ""))
        self.earned = earned

    def toast(self, message):
        start = max([time.monotonic()] + [end for _, end in self.toasts])  # one after another
        self.toasts.append([message, start + 4])

    def achievements(self):
        y = 130 - self.scroll
        for key, a in CONTENT.achievements.items():
            if 90 < y + 56 and y < HEIGHT:
                have, done = min(self.stats[a["stat"]], a["at_least"]), key in self.earned
                self.rect((226, 240, 228) if done else WHITE, (80, y, 780, 50), radius=8)
                self.text(a["name"], y + 4, 20, x=96, width=560, centre=False)
                self.text(a["desc"], y + 28, 16, (90, 90, 90), 96, 560, False)
                self.rect(GREY, (680, y + 30, 160, 8), radius=4)
                self.rect((40, 150, 70), (680, y + 30, int(160 * have / max(a["at_least"], 1)), 8), radius=4)
                self.text("Done" if done else f"{have}/{a['at_least']}", y + 8, 16, x=760, width=160)
            y += 58
        self.rect(BG, (0, 0, WIDTH, 120))
        self.scrollbar(125, 640, y + 10)
        self.text(f"Achievements: {len(self.earned)} of {len(CONTENT.achievements)}", 16, 28)
        self.button((350, 64, 200, 40), "Back", lambda: self.go(self.title))

    def open_library(self):
        if len(self.sets) == 1:
            self.open_book(next(iter(self.sets)))
        else:
            self.go(self.library)

    def library(self):  # only needed with more than one set
        y = 140 - self.scroll
        for name in self.sets:
            if 120 < y + 50 and y < HEIGHT:
                self.button((200, y, 500, 44), name, lambda n=name: self.open_book(n), self.sets[name][0][0]["colour"])
            y += 54
        self.rect(BG, (0, 0, WIDTH, 130))
        self.scrollbar(135, 640, y + 10)
        self.text("Library", 16, 28)
        self.button((350, 64, 200, 40), "Back", lambda: self.go(self.title))

    def open_book(self, name):
        global LOG
        LOG = log_path(name)
        self.book, self.history = name, history()
        self.go(self.contents)

    def mastery(self, category):  # (mastered, all)
        needed = GAME["mastery"]["right"]
        counts = [self.history.get(q["text"], (0, 0)) for q in category["questions"]]
        return sum(is_mastered(r, w, needed) for r, w in counts), len(counts)

    def contents(self):
        y = 140 - self.scroll
        for c in sorted(self.sets[self.book][0], key=lambda c: c["level"]):
            card = Rect(80, y, 780, 50)
            y += 58
            if card.bottom <= 130 or card.y >= HEIGHT:
                continue
            done, total = self.mastery(c)
            hover = card.collidepoint(self.mouse) and self.mouse[1] >= 130
            self.rect((226, 232, 244) if hover else WHITE, card, radius=8)
            self.rect(c["colour"], (88, card.y + 8, 8, 34))
            self.text(f"Level {c['level']}: {c['id']}", card.y + 14, 20, x=110, width=520, centre=False)
            self.rect(GREY, (660, card.y + 32, 180, 8), radius=4)
            self.rect((40, 150, 70), (660, card.y + 32, 180 * done // max(total, 1), 8), radius=4)
            self.text(f"{done}/{total} mastered", card.y + 10, 16, x=750, width=180)
            self.hits.append((card.below(130), lambda c=c: self.open_page(c)))
        self.rect(BG, (0, 0, WIDTH, 130))
        self.scrollbar(135, 640, y + 10)
        self.text(self.book, 16, 28)
        self.button((350, 64, 200, 40), "Back", lambda: self.go(self.library if len(self.sets) > 1 else self.title))

    def open_page(self, category):
        self.page_cat = category
        self.go(self.library_page)

    def library_page(self):
        c = self.page_cat
        y = self.text(c["text"], 165 - self.scroll, 20, x=40, width=830, centre=False)
        self.rect(BG, (0, 0, WIDTH, 155))
        self.scrollbar(160, 640, y + 10)
        self.rect(c["colour"], (0, 45, 900, 50))
        self.text(c["id"], 54, 28, WHITE)
        self.button((230, 106, 200, 40), "Back", lambda: self.go(self.contents), (110, 110, 120))
        self.button((470, 106, 200, 40), "Practise", self.practise)

    def practise(self):
        c = self.page_cat
        items = gaps(c, self.sets[self.book][0], GAME["recall"]["practice"])
        if not items:
            self.toast("These notes are too short to practise with")
            return
        def done(right, total):
            self.toast(f"{right} out of {total}")
            self.go(self.library_page)
        self.start_quiz(items, done)

    # --- gap questions from the notes ---
    def start_quiz(self, items, done):
        """Ask the gap questions in items, then call done(right, total)."""
        self.quiz = {"items": items, "at": 0, "right": 0, "picked": None, "done": done}
        self.go(self.quiz_view)

    def quiz_pick(self, i):
        quiz = self.quiz
        item = quiz["items"][quiz["at"]]
        if quiz["picked"] is None and i < len(item["options"]):
            quiz["picked"] = item["options"][i]
            quiz["right"] += quiz["picked"] == item["answer"]

    def quiz_next(self):
        quiz = self.quiz
        if quiz["picked"] is None:
            return
        quiz["at"], quiz["picked"] = quiz["at"] + 1, None
        if quiz["at"] == len(quiz["items"]):
            self.quiz = None
            log(f"RECALL\t{quiz['items'][-1]['cat']['id']}\t{quiz['right']}/{len(quiz['items'])}")
            self.refresh_progress()
            quiz["done"](quiz["right"], len(quiz["items"]))

    def quiz_view(self):
        quiz = self.quiz
        item, picked = quiz["items"][quiz["at"]], quiz["picked"]
        self.rect(item["cat"]["colour"], (0, 30, 900, 60))
        self.text(f"From the notes: {item['cat']['id']}", 44, 28, WHITE)
        self.text(f"Fill the gap: {quiz['at'] + 1} of {len(quiz['items'])}  |  Right so far: {quiz['right']}", 110, 16)
        lines = item["gap"] if picked is None else item["full"]
        size = 28 if len(self.wrap(lines, 28, 800)) <= 4 else 20 if len(self.wrap(lines, 20, 820)) <= 6 else 16
        self.text(lines, 155, size, width=800)
        for i, option in enumerate(item["options"]):
            colour = (60, 70, 90)
            if picked is not None:
                colour = ((40, 150, 70) if option == item["answer"] else (190, 50, 50) if option == picked else GREY)
            self.button((150, 330 + i * 66, 600, 56), option, lambda i=i: self.quiz_pick(i), colour)
        if picked is not None:
            good = picked == item["answer"]
            self.text("Right!" if good else "Not quite - read the line above once more.", 536, 20,
                      (20, 130, 40) if good else (190, 30, 30))
            self.button((350, 572, 200, 46), "Continue", self.quiz_next)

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
            (wild, "Wildcard", "Switch on a 100% complete set to mix its questions into other sets' runs. "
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
                      for e in enemies if e["category"] == "Boss"} | {b["name"] for b in CONTENT.bosses}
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
        cats = []
        for level in sorted({c["level"] for s in self.sets.values() for c in s[0]}):
            pool = [c for s in self.sets.values() for c in s[0] if c["level"] == level]
            usual = max(sum(c["level"] == level for c in s[0]) for s in self.sets.values())
            cats += random.sample(pool, min(usual + 1, len(pool)))
        return cats, *self.random_extras(cats)

    def random_extras(self, cats):  # enemies and shared content for a mix of categories
        enemies = [e for c in cats for e in self.sets[c["set"]][1] if e["category"] == c["id"]]
        for level in sorted({c["level"] for c in cats}):
            bosses = [[e for e in s[1] if e["category"] == "Boss" and e["level"] == level]
                      for s in self.sets.values()]
            enemies += next((b for b in bosses if b), [])  # from the first set with one at this level
        return enemies, {"relics": CONTENT.relics, "items": CONTENT.items, "events": CONTENT.events}

    def choose(self, name):
        self.set_up(name, self.random_set() if name == RANDOM else self.sets[name], name in self.hard_on,
                    self.bosses_on and self.bosses_unlocked(), self.nohints_on and self.nohints_available(name),
                    self.speed_on and self.speedrun_available(name), self.wild_on - {name})
        self.run_saved = False  # whether the save file belongs to this run
        self.scholar, self.challenges = self.scholar_id(), self.challenge_ids()
        scholar = CONTENT.scholars.get(self.scholar, {})
        for item in filter(None, scholar.get("item", "").split(",")):
            self.gain_item(None if item == "random" else item)
        if scholar.get("relic"):
            self.gain_relic(scholar["relic"])
        elite = [k for k, t in CONTENT.traits.items() if t.get("elite") == "yes"]
        first = min(c["level"] for c in self.cats)
        chance = GAME["elites"]["chance"] + self.plus("elite_chance")
        self.elites = {c: random.choice(elite) for c in self.cats
                       if elite and c["level"] > first and random.random() * 100 < chance}
        log(f"RUN STARTED\t{datetime.now():%Y-%m-%d %H:%M}")
        self.go(self.map)

    def set_up(self, name, content, hard, bosses, no_hints, speedrun, wild):
        """Everything a run needs, with nothing visited or bought yet."""
        global LOG
        LOG = log_path(name)
        self.set_name = name
        cats, self.enemies, extras = content
        self.relic_info, self.item_info, self.event_info = extras["relics"], extras["items"], extras["events"]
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
        self.boss = self.offer = self.item_offer = self.scholar = None
        self.items, self.challenges = [], []
        self.boons = []  # from events and memory tests: name, effects, fights left (0 = whole run)
        self.elites = {}  # category -> trait id
        self.seen_events = set()
        self.recall_result = ""
        self.gains = []  # what the last win earned
        self.points = self.atk = self.hp_up = self.rand_up = self.init_up = 0

    # --- effects: everything that changes the rules for you, whichever file it came from ---
    def own(self, kind):
        """Every effect of one type that you have."""
        sources = [self.relic_info[r]["effects"] for r in self.relics]
        sources += [CONTENT.challenges[c]["effects"] for c in self.challenges] + [b["effects"] for b in self.boons]
        if self.scholar:
            sources.append(CONTENT.scholars[self.scholar]["effects"])
        return [e for effects in sources for e in effects if e["type"] == kind]

    def plus(self, kind):
        return sum(e["value"] for e in self.own(kind))

    def times(self, kind):
        return math.prod(e["value"] for e in self.own(kind))

    def foe(self, kind):
        """The same for the enemy's traits."""
        return [e for t in self.traits for e in t["effects"] if e["type"] == kind]

    def foe_times(self, kind):
        return math.prod(e["value"] for e in self.foe(kind))

    # --- rewards ---
    def slots(self):
        return max(0, GAME["player"]["item_slots"] + self.plus("item_slots"))

    def random_item(self):
        hints = not (self.no_hints or self.speedrun)
        pool = [k for k, r in self.item_info.items() if hints or r.get("hint") != "yes"]
        return random.choices(pool, [float(self.item_info[k].get("weight", 1)) for k in pool])[0] if pool else None

    def gain_item(self, item=None):  # returns what to tell the player
        item = item or self.random_item()
        if item is None or self.slots() == 0:
            return ""
        name = self.item_info[item]["name"]
        if len(self.items) >= self.slots():
            return f"no room for {name}"
        self.items.append(item)
        return f"item: {name}"

    def gain_relic(self, relic="random"):
        left = [r for r in self.relic_info if r not in self.relics]
        if relic == "random" or relic in self.relics:
            relic = random.choice(left) if left else None
        if relic is None:
            return ""
        self.relics.add(relic)
        return "relic: {name} ({desc})".format(**self.relic_info[relic])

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
        for key in ("offer", "item_offer", "scholar"):
            if getattr(self, key):
                root.set(key, getattr(self, key))
        for item in self.items:
            ET.SubElement(root, "item", id=item)
        for challenge in self.challenges:
            ET.SubElement(root, "challenge", id=challenge)
        for event in sorted(self.seen_events):
            ET.SubElement(root, "event", id=event)
        for c, trait in self.elites.items():
            ET.SubElement(root, "elite", set=c["set"], id=c["id"], trait=trait)
        for boon in self.boons:
            element = ET.SubElement(root, "boon", name=boon["name"], fights=str(boon["fights"]))
            for effect in boon["effects"]:
                ET.SubElement(element, "effect", {k: str(v) for k, v in effect.items()})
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
        self.offer, self.item_offer, self.scholar = root.get("offer"), root.get("item_offer"), root.get("scholar")
        self.items = [e.get("id") for e in root.findall("item")]
        self.challenges = [e.get("id") for e in root.findall("challenge")]
        self.seen_events = {e.get("id") for e in root.findall("event")}
        self.boons = [{"name": b.get("name"), "fights": int(b.get("fights")), "effects": CONTENT.effects(b, EFFECTS)}
                      for b in root.findall("boon")]
        for e in root.findall("elite"):
            spot = []
            take([c for c in self.cats if c not in self.elites], spot, category(e))
            self.elites[spot[0]] = e.get("trait")
        for known, used in ((self.relic_info, [*self.relics, self.offer]), (self.item_info, [*self.items, self.item_offer]),
                            (CONTENT.challenges, self.challenges), (CONTENT.scholars, [self.scholar]),
                            (CONTENT.traits, self.elites.values())):
            gone = {u for u in used if u and u not in known}
            if gone:
                raise ValueError(f"{', '.join(gone)} no longer exists")
        if root.get("boss"):
            level = self.cat["level"]
            self.boss = next(e for e in self.enemies + [CONTENT.make_enemy(b, level, "Boss") for b in CONTENT.bosses]
                             if (e["category"], e["name"], e["level"]) == ("Boss", root.get("boss"), level))
        self.saved_state, self.run_saved = self.snapshot(), True
        self.go(self.shop)

    def clear_save(self):  # the run is over; leaves a save from a different run alone
        if self.run_saved:
            save_path().unlink(missing_ok=True)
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
                elite = c in self.elites and c not in self.visited
                if elite:  # a gold ring and a mark
                    self.circle((230, 170, 30), (x, y), size + 5, 4)
                    self.text("!", y - 14, 28, WHITE, x)
                if c in self.visited:
                    k = size / 35
                    self.lines(WHITE, [(x-15*k, y), (x-4*k, y+12*k), (x+17*k, y-13*k)], 6 * k)
                r = Rect(x - size, y - size, 2 * size, 2 * size)
                if r.collidepoint(self.mouse):
                    trait = CONTENT.traits[self.elites[c]] if elite else None
                    self.text(c["id"] + (f"  -  ELITE, {trait['name']}: {trait['desc']}" if elite else ""), 60)
                if open_:
                    self.hits.append((r, lambda c=c: self.enter(c)))
                    if USER.lower() == "debug":
                        self.skips.append((r, lambda c=c: self.skip(c)))

    def answered_now(self):  # includes answers from the run in progress
        return {text for text, (right, _) in self.history.items() if right}

    def enter(self, cat):
        self.cat = cat
        self.visited.append(cat)
        self.recall_result = ""
        level = cat["level"]
        last = all(c in self.visited for c in self.cats if c["level"] == level)
        self.boss = None
        if self.bosses and last:
            bosses = ([e for e in self.enemies if e["category"] == "Boss" and e["level"] == level]
                      or [CONTENT.make_enemy(b, level, "Boss") for b in CONTENT.bosses if b["from"] <= level])
            self.boss = random.choice(bosses) if bosses else None
        if self.speedrun:
            self.pick_newest()
            self.start_fight()
        elif not self.no_hints or self.warning():  # the warning is still worth showing
            self.go(self.info)
        elif len(self.visited) == 1:
            self.first_fight()
        else:
            self.open_shop()

    def elite(self):  # the trait of the elite about to be fought; a boss takes its place
        return None if self.boss else CONTENT.traits.get(self.elites.get(self.cat))

    def warning(self):
        if self.boss:
            return f"BOSS FIGHT: {self.boss['name']} - {self.boss.get('desc', '')}"
        elite = self.elite()
        return f"ELITE ENEMY: {elite['name']} - {elite['desc']}" if elite else ""

    def skip(self, cat):
        """Debug user only: count a category as won without fighting, then open the shop."""
        self.cat, self.boss = cat, None
        self.visited.append(cat)
        if len(self.visited) == 1:
            self.selected = list(cat["questions"])  # as the first fight would have
        self.enemy, self.missed = {"name": "debug skip"}, {}
        self.win()
        if len(self.visited) < len(self.cats) and not self.speedrun:  # speedruns have no shops
            self.gains = []
            self.skipped = True
            self.open_shop()

    def leave_skipped(self):
        self.skipped = False
        self.next_stop()

    # --- events ---
    def next_stop(self):
        """After a win: sometimes an event, then the map."""
        left = [k for k in self.event_info if k not in self.seen_events]
        if left and not self.speedrun and random.random() * 100 < GAME["events"]["chance"]:
            self.start_event(random.choice(left))
        else:
            self.go(self.map)

    def start_event(self, key):
        self.seen_events.add(key)
        self.event, self.event_result = self.event_info[key], None
        self.event_topic = self.cat["id"]
        pool = gaps(self.cat, self.visited, 6)  # mostly the topic just finished, then earlier ones
        for c in random.sample(self.visited, len(self.visited)):
            if c is not self.cat:
                pool += gaps(c, self.visited, 1)
        self.event_gaps = pool
        self.go(self.event_view)

    def pick_choice(self, i):
        if self.event_result is not None or i >= len(self.event["choices"]):
            return
        choice = self.event["choices"][i]
        if not self.can_choose(choice):
            return
        self.points -= choice["cost"]
        log(f"EVENT\t{self.event['id']}")
        if not choice["test"]:
            self.settle(choice, None)
            return
        def done(right, total):
            self.go(self.event_view)
            self.settle(choice, "right" if right == total else "wrong")
        self.start_quiz(random.sample(self.event_gaps, choice["test"]), done)

    def can_choose(self, choice):
        return self.points >= choice["cost"] and len(self.event_gaps) >= choice["test"]

    def settle(self, choice, on):
        options = [o for o in choice["outcomes"] if o["on"] == on]
        outcome = random.choices(options, [o["chance"] for o in options])[0]
        gains = []
        if outcome["lose_item"] and self.items:
            gains.append("lost item: " + self.item_info[self.items.pop(random.randrange(len(self.items)))]["name"])
        if outcome["points"]:
            before, self.points = self.points, max(0, self.points + outcome["points"])
            gains.append(f"{self.points - before:+} skill point(s)")
        gains += [self.gain_relic() for _ in range(outcome["relics"])]
        gains += [self.gain_item(outcome["item"]) for _ in range(outcome["items"])]
        if outcome["effects"]:
            self.boons.append({"name": self.event["name"], "effects": outcome["effects"], "fights": outcome["fights"]})
            lasts = f"next {outcome['fights']} fight(s)" if outcome["fights"] else "rest of the run"
            gains.append(f"{', '.join(map(describe, outcome['effects']))} ({lasts})")
        self.event_result = outcome["text"], [g for g in gains if g]
        self.refresh_progress()

    def event_view(self):
        self.rect((120, 70, 150), (0, 30, 900, 60))
        self.text(self.event["name"], 44, 28, WHITE)
        self.text(self.event["text"].replace("{topic}", self.event_topic), 130, 20, width=760)
        if self.event_result is None:
            for i, choice in enumerate(self.event["choices"]):
                price = f"  ({choice['cost']} of your {self.points} skill points)" if choice["cost"] else ""
                self.button((150, 280 + i * 70, 600, 58), choice["label"] + price, lambda i=i: self.pick_choice(i),
                            on=self.can_choose(choice))
        else:
            text, gains = self.event_result
            y = self.text(text, 290, 20, width=760) + 20
            for gain in gains:
                y = self.text(gain[0].upper() + gain[1:], y, 20, (20, 130, 40), width=760)
            self.button((350, 540, 200, 50), "Back to map", lambda: self.go(self.map))

    def info(self):
        hint = "No Hints" if self.no_hints else self.cat["text"]
        fits = 140 + 26 * len(self.wrap(hint, 20, 840)) <= 440
        button_y = 500 if fits else 590
        warning = self.warning()
        bottom = button_y - (60 if warning else 10)
        if fits:
            self.text(hint, 140)
        else:  # scrolls between the title bar and the button, which are drawn over it
            y = self.text(hint, 105 - self.scroll)
            self.rect(BG, (0, 0, 900, 95))
            self.rect(BG, (0, bottom, 900, HEIGHT - bottom))
            self.scrollbar(100, bottom, y)
        self.rect(self.cat["colour"], (0, 30, 900, 60))
        self.text(self.cat["id"], 44, 28, WHITE)
        if warning:
            self.text(warning, button_y - 50, 20, (120, 70, 150) if self.boss else (190, 120, 10))
        if self.recall_result:
            self.text(self.recall_result, button_y + 4, 16, (20, 130, 40), x=180, width=300)
        elif not self.no_hints and GAME["recall"]["questions"]:
            self.button((60, button_y, 240, 50), "Test your memory", self.recall, (40, 110, 180))
        if len(self.visited) == 1:  # no shop on the first level
            self.button((350, button_y, 200, 50), "Fight!", self.first_fight)
        else:
            self.button((350, button_y, 200, 50), "Go to shop", self.open_shop)

    def recall(self):
        """Gap questions from the notes just read, for a bonus in the coming fight."""
        items = gaps(self.cat, self.cats, GAME["recall"]["questions"])
        if not items:
            self.recall_result = "These notes are too short for a test"
            return
        def done(right, total):
            bonus = right * (GAME["recall"]["attack"] + self.plus("recall_attack"))
            self.recall_result = f"{right} of {total} right"
            if bonus:
                self.boons.append({"name": "Memory test", "fights": 1, "effects": [{"type": "attack", "value": bonus}]})
                self.recall_result += f": +{bonus} damage next fight"
            if right == total == GAME["recall"]["questions"] and GAME["recall"]["item"]:
                self.recall_result += ", " + (self.gain_item() or "well done")
            self.go(self.info)
        self.start_quiz(items, done)

    def first_fight(self):
        self.selected = list(self.cat["questions"])
        self.start_fight()

    def open_shop(self):
        left = [r for r in self.relic_info if r not in self.relics]
        self.offer = random.choice(left) if left else None
        self.item_offer = self.random_item() if self.slots() else None
        self.saved_state = None  # what the save file holds, once saved from this shop
        self.go(self.shop)

    def buy(self):
        self.relics.add(self.offer)
        self.offer = None
        self.points -= 1

    def buy_item(self):
        self.gain_item(self.item_offer)
        self.item_offer = None
        self.points -= GAME["items"]["price"]
        self.confirm = False

    def upgrade(self, attr):
        setattr(self, attr, getattr(self, attr) + 1)
        self.points -= 1
        self.confirm = False

    def toggle(self, q):
        if q in self.selected:
            self.selected.remove(q)
        elif len(self.selected) < self.need:
            self.selected.append(q)

    def question_limit(self):
        # up to 3x (hard: 4x, both set in game.xml) the normal question count of the first category played
        base = sum(not q["hard"] for q in self.visited[0]["questions"])
        return min(int(GAME["questions"]["pool_hard" if self.hard else "pool"] * base) or 1, sum(len(c["questions"]) for c in self.visited))

    def pick_newest(self):
        """Select the last questions in unlock order, replacing the current choice."""
        self.selected = [q for c in self.visited for q in c["questions"]][-self.question_limit():]

    def try_fight(self):
        if self.points and not self.confirm:
            self.confirm = True
        else:
            self.start_fight()

    def shop(self):
        self.need = self.question_limit()
        answered = self.answered_now()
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
                if r.bottom <= top or r.y - 11 >= HEIGHT:  # scrolled out of view
                    continue
                self.rect(c["colour"], r, radius=6)
                tick = Rect(40, r.centery - 9, 18, 18)
                self.rect(WHITE, tick, 0 if q in self.selected else 2)
                if q in self.selected:
                    self.lines(BLACK, [(tick.x+3, tick.y+9), (tick.x+7, tick.y+14), (tick.x+15, tick.y+4)], 3)
                self.text(label, r.y + 8, 16, WHITE, 70, 780, False)
                if needed:
                    self.circle((250, 200, 40), (870, r.y), 11)  # top right corner
                    self.text("*", r.y - 9, 28 if 28 in self.fonts else 20, BLACK, 870)
                self.hits.append((r.below(top), lambda q=q: self.toggle(q)))
        self.rect(BG, (0, 0, 900, top))
        self.scrollbar(top + 5, 640, y)
        self.text(f"Shop: {self.points} skill point(s)", 10, 28)
        chance = GAME["questions"]["random_chance"]
        skills = [("atk", f"Attack +{SKILLS['attack']} (now {self.atk * SKILLS['attack']})"),
                  ("hp_up", f"Health +{SKILLS['health']} (now {self.base_health()})"),
                  ("rand_up", f"Random -{SKILLS['random']}% (now {max(chance - self.rand_up * SKILLS['random'], 0)}%)"),
                  ("init_up", f"Initiative +{SKILLS['initiative']}s (now {self.init_up * SKILLS['initiative']}s)")]
        for i, (attr, label) in enumerate(skills):
            on = self.points > 0 and not (attr == "rand_up" and self.rand_up * SKILLS["random"] >= chance)
            self.button((20 + i * 218, 50, 206, 44), label, lambda a=attr: self.upgrade(a), size=16, on=on)
        self.text(f"Selected {len(self.selected)}/{self.need}  (scroll for more)" + (f"  |  {self.warning()}" if self.warning() else ""), 142,
                  16 if self.warning() else 20)
        relic = ("Relic - {name}: {desc}".format(**self.relic_info[self.offer]) if self.offer
                 else "No relic on offer")
        self.button((20, 100, 612, 36), relic, self.buy, (120, 70, 150), 16,
                    on=self.points > 0 and self.offer is not None)
        item, price = self.item_info.get(self.item_offer), GAME["items"]["price"]
        full = len(self.items) >= self.slots()
        self.button((640, 100, 240, 36), f"Item - {item['name']}" + (" (bag full)" if full else "") if item
                    else "No item on offer", self.buy_item, (170, 100, 40), 16,
                    on=item is not None and self.points >= price and not full)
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
        if auto.collidepoint(self.mouse):  # drawn last so it sits on top
            self.tip(150, 214, f"Selects the {self.need} newest questions you have unlocked, replacing your current picks.")
        if item and Rect(640, 100, 240, 36).collidepoint(self.mouse):
            self.tip(560, 140, f"{item['desc']}. Costs {price} skill point(s). You carry {len(self.items)} of {self.slots()} items.")

    def tip(self, x, y, text, width=320, up=False):  # a small box of text; up: y is its bottom edge
        height = 16 + 22 * len(self.wrap(text, 16, width - 20))
        box = Rect(x, y - height if up else y, width, height)
        self.rect(WHITE, box, radius=8)
        self.rect((60, 70, 90), box, 2, radius=8)
        self.text(text, box.y + 10, 16, BLACK, x + 10, width - 20, False)

    def base_health(self):
        return max(1, GAME["player"]["health"] + self.hp_up * SKILLS["health"] + self.plus("health"))

    def pack(self):
        """Top left corner of the map, shop and fight: hover for everything you have."""
        chip = Rect(14, 10, 110, 26)
        self.rect((120, 70, 150), chip, radius=8)
        self.text(f"Relics: {len(self.relics)}", 14, 16, WHITE, chip.centerx)
        if not chip.collidepoint(self.mouse):
            return
        rows = []
        if self.scholar:
            rows.append("<b>{name}</b> - {desc}".format(**CONTENT.scholars[self.scholar]))
        rows += ["<b>{name}</b> - {desc}".format(**self.relic_info[r])
                 for r in sorted(self.relics, key=lambda r: self.relic_info[r]["name"])]
        for boon in self.boons:
            lasts = f"{boon['fights']} fight(s) left" if boon["fights"] else "whole run"
            rows.append(f"<b>{boon['name']}</b> - {', '.join(map(describe, boon['effects']))} ({lasts})")
        rows += ["<b>Challenge: {name}</b> - {desc}".format(**CONTENT.challenges[c]) for c in self.challenges]
        if self.items:
            rows.append("<b>Items</b> - " + ", ".join(self.item_info[i]["name"] for i in self.items))
        text = "\n".join(rows) or "Nothing yet. Relics come from the shop, elites and events."
        self.tip(14, 40, text, 700)

    # --- fight ---
    def start_fight(self):
        level = self.cat["level"]
        pool = [e for e in self.enemies if e["level"] == level and e["category"] != "Boss"]
        if not pool:
            usual = {"name": "Pop Quiz", "health": 1, "damage": 1, "interval": 1, "power": None}
            pool = [CONTENT.make_enemy(e, level) for e in CONTENT.enemies if e["from"] <= level] or [
                CONTENT.make_enemy(usual, level)]
        self.enemy = dict(self.boss or random.choice(pool))  # copy, so nothing here alters the set
        self.traits = [CONTENT.traits[t] for t in (self.enemy.get("power"), self.elites.get(self.cat) if self.elite() else None)
                       if t in CONTENT.traits]
        health = self.foe_times("health") * self.times("enemy_health")
        self.enemy["speed"] *= self.foe_times("interval") * self.times("enemy_interval")
        if self.hard:
            health *= HARD["health"]
            self.enemy["speed"] *= HARD["interval"]
        self.enemy["health"] = round(self.enemy["health"] * health)
        self.max_hp = self.hp = self.base_health()
        self.foe_hp = self.enemy["health"]
        self.bonus_atk = self.streak = self.shake = 0
        self.foe_stun = float(self.init_up * SKILLS["initiative"] + self.plus("start_stun"))
        self.my_stun = self.charge = 0.0
        self.frozen = bool(self.own("wait_for_answer"))  # enemy waits for your first answer
        self.attacks, self.dodges = 0, sum(e["value"] for e in self.foe("ignore_hits"))
        self.rage = math.prod(e["start"] for e in self.foe("rage"))
        if self.foe("stun_immune"):
            self.foe_stun, self.frozen = 0.0, False
        self.correct, self.missed, self.floats, self.q = set(), {}, [], None
        self.shield, self.forgiven, self.boost = self.plus("shield"), self.plus("forgive"), 1
        self.regrown = self.reshuffled = 0.0
        self.struck = False
        self.feed, self.feed_colour = "Fight!", BLACK
        self.next_question()
        self.go(self.fight)

    def next_question(self):
        unlocked = [q for c in self.visited for q in c["questions"]]
        self.clue, self.asked = "", 0.0  # a line of the notes to show, and how long the question has been up
        chance = max(0, GAME["questions"]["random_chance"] - self.rand_up * SKILLS["random"]
                     + self.plus("random_chance")) / 100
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
        if self.foe("own_category"):
            pool = self.cat["questions"]
        elif self.foe("asks_missed"):
            pool = unlocked
        # never the same question twice in a row (unless there is only one)
        pool = ([q for q in pool if q is not self.q]
                or [q for q in self.selected if q is not self.q] or self.selected)
        weights = []
        extra = GAME["questions"]["missed_weight"] + sum(e["value"] for e in self.foe("asks_missed"))
        for q in pool:  # often-missed questions are up to 3x as likely (missed_weight in game.xml)
            right, wrong = self.history.get(q["text"], (0, 0))
            weights.append(1 + extra * wrong / max(right + wrong, 1))
        self.q = random.choices(pool, weights)[0]
        self.options = random.sample(self.q["answers"], len(self.q["answers"]))
        for e in self.own("eliminate"):
            if random.random() * 100 < e["chance"]:
                self.remove_wrong()

    def remove_wrong(self):  # always leaves something to choose between
        wrong = [o for o in self.options if o != self.q["answers"][0]]
        if len(wrong) > 1:
            self.options.remove(random.choice(wrong))
            return True
        return False

    def record(self, q, right):
        self.history.setdefault(q["text"], [0, 0])[not right] += 1
        log(f"{'CORRECT' if right else 'WRONG'}\t{q['cat']['id']}\t{q['text']}")

    def float_text(self, text, x, colour):
        self.floats.append([text, x, colour, 0.0])

    def answer(self, i):
        if self.view != self.fight or self.my_stun > 0 or i >= len(self.options):
            return
        if self.options[i] == self.q["answers"][0]:
            self.answer_right()
        else:
            self.answer_wrong()

    def answer_wrong(self):
        q = self.q
        self.frozen = False
        self.record(q, False)
        self.missed[q["text"]] = q
        if not self.own("keep_streak"):
            self.streak = 0
        self.rage *= math.prod(e["multiply"] for e in self.foe("rage"))
        for e in self.foe("heal_on_wrong"):
            self.heal_foe(e["value"])
        self.feed, self.feed_colour = f"Wrong! The answer is: {q['answers'][0]}", (190, 30, 30)
        if self.forgiven > 0:
            self.forgiven -= 1
            self.next_question()
        else:
            self.my_stun = GAME["player"]["wrong_stun"] * self.times("wrong_stun")
            if GAME["notes"]["show_when_wrong"] and not self.no_hints:  # something to read while stunned
                self.clue = notes_line(q) or ""

    def answer_right(self):
        q = self.q
        self.frozen = False
        self.streak += 1
        right, wrong = self.history.get(q["text"], (0, 0))  # before this answer
        damage = (random.randint(q["minPower"], q["maxPower"]) + self.atk * SKILLS["attack"] + self.bonus_atk
                  + self.plus("attack"))
        damage += sum(random.randint(e["min"], e["max"]) for e in self.own("attack_random"))
        damage += sum(min(e["value"] * self.streak, e["max"]) for e in self.own("streak_attack"))
        damage += sum(e["value"] for e in self.own("quick_attack") if self.asked <= e["within"])
        damage += sum(e["value"] for e in self.own("patient_attack") if self.asked >= e["after"])
        if not right:
            damage += self.plus("new_question_attack")
        if wrong:
            damage += self.plus("missed_question_attack")
        if not self.struck:
            damage += self.plus("first_strike")
        self.struck = True
        damage *= self.times("damage") * self.boost
        self.boost = 1
        if self.hp * 2 < self.max_hp:
            damage *= self.times("low_health_damage")
        damage *= math.prod(e["value"] for e in self.own("streak_multiplier") if self.streak % e["every"] == 0)
        if q.get("wild"):
            damage += WILD_BONUS
        damage = max(round(damage * self.foe_times("damage_taken")) - sum(e["value"] for e in self.foe("block")), 0)
        if self.dodges > 0:
            self.dodges -= 1
            damage = 0
        self.foe_hp -= damage
        plus_atk, plus_hp = (0, 0) if self.foe("no_bonuses") else (q["plusAttack"], q["plusHealth"])
        self.bonus_atk += plus_atk
        self.max_hp += plus_hp
        self.heal(plus_hp + self.plus("heal"))
        self.stun_foe(q["stunTime"] + self.plus("stun"))
        self.correct.add(q["text"])
        self.record(q, True)
        self.float_text(f"-{damage}" if damage else "Missed", 670, (190, 50, 50))
        self.feed, self.feed_colour = f"Correct! You deal {damage} damage.", (20, 130, 40)
        if self.foe_hp <= 0:
            self.win()
        elif not self.hurt(sum(e["value"] for e in self.foe("thorns")), shake=False):
            self.next_question()

    def heal(self, amount):
        self.hp = min(self.max_hp, self.hp + amount)

    def stun_foe(self, seconds):
        if not self.foe("stun_immune"):
            self.foe_stun += seconds

    def heal_foe(self, amount):
        self.foe_hp = min(self.enemy["health"], self.foe_hp + amount)
        self.float_text(f"+{amount}", 670, (20, 130, 40))

    def hurt(self, amount, shake=True):
        """Take damage. Returns True if that ended the run."""
        if amount <= 0:
            return False
        absorbed = min(self.shield, amount)
        self.shield -= absorbed
        amount -= absorbed
        if shake:
            self.shake = 0.25
        self.float_text(f"-{amount}" if amount else "Blocked", 230, (190, 50, 50))
        self.hp -= amount
        if self.hp > 0:
            return False
        revive = self.own("revive")
        if revive and not self.revived:
            self.revived = True
            self.hp = min(self.max_hp, max(e["value"] for e in revive))
            saver = next((r["name"] for k, r in self.relic_info.items() if k in self.relics and revive[0] in r["effects"]),
                         "Something")
            self.feed, self.feed_colour = f"{saver} saved you!", (20, 130, 40)
            return False
        log(f"RUN LOST\t{datetime.now():%Y-%m-%d %H:%M}\t{self.cat['id']}" + self.stop_timer())
        self.clear_save()
        self.go(self.lost)
        self.refresh_progress()
        return True

    # --- items ---
    def use_item(self, i):
        if self.view != self.fight or i >= len(self.items):
            return
        item = self.item_info[self.items[i]]
        actions = {a["type"]: a.get("value") for a in item["effects"]}
        line = notes_line(self.q)
        refuse = ("Items are not allowed in this fight" if self.foe("no_items")
                  else "Not while you are stunned" if self.my_stun > 0 and actions.keys() & {"skip", "eliminate", "clue"}
                  else "You are not stunned" if self.my_stun <= 0 and actions.keys() == {"cure"}
                  else "The notes do not cover this one directly" if "clue" in actions and not line
                  else "Only one wrong answer is left" if actions.keys() == {"eliminate"} and len(self.options) <= 2
                  else "This enemy cannot be stunned" if actions.keys() == {"stun"} and self.foe("stun_immune") else "")
        if refuse:
            self.feed, self.feed_colour = refuse, (120, 70, 150)
            return
        del self.items[i]
        log(f"ITEM\t{item['id']}")
        self.feed, self.feed_colour = f"Used {item['name']}", (120, 70, 150)
        self.heal(actions.get("heal", 0))
        self.stun_foe(actions.get("stun", 0))
        self.shield += actions.get("shield", 0)
        self.forgiven += actions.get("forgive", 0)
        self.boost *= actions.get("boost", 1)
        for _ in range(actions.get("eliminate", 0)):
            self.remove_wrong()
        if "clue" in actions:
            self.clue = cover(line, plain(self.q["answers"][0]).strip())
        if "cure" in actions and self.my_stun > 0:
            self.my_stun = 0.0
            self.next_question()
        if "skip" in actions:
            self.next_question()
        self.refresh_progress()
        if "notes" in actions:
            self.go(self.open_notes)

    def open_notes(self):  # the fight only runs on its own screen, so this pauses it
        c = self.q["cat"]
        y = self.text(c["text"], 165 - self.scroll, 20, x=40, width=830, centre=False)
        self.rect(BG, (0, 0, WIDTH, 155))
        self.scrollbar(160, 640, y + 10)
        self.rect(c["colour"], (0, 45, 900, 50))
        self.text(f"Notes: {c['id']}", 54, 28, WHITE)
        self.button((350, 106, 200, 40), "Back to the fight", lambda: self.go(self.fight))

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
        else:
            self.asked += dt
            for e in self.foe("reshuffle"):
                self.reshuffled += dt
                if self.reshuffled >= e["seconds"]:
                    self.reshuffled = 0.0
                    random.shuffle(self.options)
        if self.frozen:
            pass
        elif self.foe_stun > 0:
            self.foe_stun -= dt
        else:
            self.charge += dt
        if not self.frozen:
            self.regrown += dt * sum(e["value"] for e in self.foe("regenerate"))
            if self.regrown >= 1:
                self.foe_hp = min(self.enemy["health"], self.foe_hp + int(self.regrown))
                self.regrown %= 1
        if self.charge >= self.enemy["speed"]:
            self.charge = 0
            self.enemy_attack()

    def enemy_attack(self):
        hit = random.randint(self.enemy["minAttack"], self.enemy["maxAttack"])
        if self.enemy["category"] == self.cat["id"]:
            hit *= GAME["home_enemy"]["damage"]
        if self.hard:
            hit *= HARD["damage"]
        hit = round(hit * self.times("damage_taken") * self.times("enemy_damage") * self.foe_times("damage") * self.rage)
        self.attacks += 1
        for e in self.foe("drain"):
            if self.attacks % e["every"] == 0:
                self.heal_foe(round(hit * e["multiply"]))  # a multiple of what the attack would have done
                return
        if any(random.random() * 100 < e["chance"] for e in self.own("dodge")):
            self.float_text("Dodged", 230, (20, 130, 40))
            return
        if self.hurt(hit):
            return
        thorns = self.plus("thorns")
        if thorns:
            self.foe_hp -= thorns
            self.float_text(f"-{thorns}", 670, (190, 50, 50))
            if self.foe_hp <= 0:
                self.win()

    def bar(self, x, y, value, maximum, label, colour):
        self.rect(GREY, (x, y, 380, 22))
        self.rect(colour, (x, y, int(380 * max(value, 0) / maximum), 22))
        self.text(f"{label}: {max(value, 0)}/{maximum}", y + 30, x=x + 190)

    def fight(self):
        home = GAME["home_enemy"]["damage"]
        bonus = f"  ({home - 1:+.0%} damage)" if home != 1 and self.enemy["category"] == self.cat["id"] else ""
        self.text(("HARD: " if self.hard else "") + self.enemy["name"] + bonus, 15, 28)
        if self.traits:
            label = "BOSS" if self.boss else "ELITE" if self.elite() else "SPECIAL"
            self.text(f"{label}: " + self.traits[0]["desc"] if self.elite() or not self.enemy.get("desc")
                      else f"{label}: {self.enemy['desc']}", 48, 16, (120, 70, 150))
        self.bar(40, 70, self.hp, self.max_hp, "You", (40, 150, 70))
        self.bar(480, 70, self.foe_hp, self.enemy["health"], "Enemy", (190, 50, 50))
        charge = min(self.charge / self.enemy["speed"], 1)  # enemy attack meter
        self.rect((230, 150, 30), (480, 94, int(380 * charge), 6))
        foe = ("Enemy stunned until you answer" if self.frozen
               else f"Enemy stunned {self.foe_stun:.1f}s" if self.foe_stun > 0
               else "Orange bar: enemy attack")
        me = f"    YOU ARE STUNNED {self.my_stun:.1f}s" if self.my_stun > 0 else ""
        shield = f"Shield {self.shield}  |  " if self.shield > 0 else ""
        self.text(shield + foe + me, 135)
        self.text(self.feed, 175, colour=self.feed_colour)
        self.rect(self.q["cat"]["colour"], (40, 220, 820, 100), radius=10)
        lines = len(self.wrap(self.q["shown"], 20, 780))
        self.text(self.q["shown"], 228 if self.clue else 240, 20, WHITE, width=780)
        if self.clue:  # a line of the notes, under the question
            room = max(1, (88 - 26 * lines) // 22)
            text = self.wrap("Notes: " + self.clue, 16, 790)
            shown = "\n".join(text[:room]) + ("..." if len(text) > room else "")
            self.text(shown, 316 - 22 * min(len(text), room), 16, (255, 240, 170), width=830)
        step = min(72, 260 // len(self.options))  # squeeze to fit more than 3 answers
        for i, a in enumerate(self.options):
            self.button((150, 340 + i * step, 600, min(60, step - 6)), f"{a}",
                        lambda i=i: self.answer(i), on=self.my_stun <= 0)
        slots = min(self.slots(), 8)
        wide = min(120, 744 // max(slots, 1) - 5)
        tip = None
        for i, key in enumerate(self.items[:slots]):
            item, box = self.item_info[key], Rect(14 + i * (wide + 5), 603, wide, 42)
            self.button((box.x, box.y, box.w, box.h), item["name"], lambda i=i: self.use_item(i), (170, 100, 40), 16,
                        on=not self.foe("no_items"))
            if box.collidepoint(self.mouse):
                tip = box.x, f"{item['name']} (key {'QWERTYUI'[i]}): {item['desc']}"
        if tip:
            self.tip(tip[0], 599, tip[1], up=True)
        for text, x, colour, age in self.floats:
            self.text(text, int(70 - age * 45), 40, colour, x)

    def win(self):
        log(f"FIGHT WON\t{self.cat['id']}\t{self.enemy['name']}")
        fought = self.enemy["name"] != "debug skip"
        elite = self.elite() if fought else None
        if fought and self.boss:
            log(f"BOSS\t{self.cat['id']}\t{self.enemy['name']}")
        if elite:
            log(f"ELITE\t{self.cat['id']}\t{elite['id']}")
        for boon in self.boons:
            boon["fights"] -= boon["fights"] > 0 and (1 if boon["fights"] > 1 else 2)  # -1 means used up
        self.boons = [b for b in self.boons if b["fights"] >= 0]
        self.gains = []
        final = len(self.visited) == len(self.cats)
        if final:
            if not combined_path().exists():
                self.sync()  # keep earlier wins, before this one is logged
            date = f"{datetime.now():%Y-%m-%d %H:%M}"
            log(f"RUN WON\t{date}" + ("\tHARD" if self.hard else "") + ("\tNOHINTS" if self.no_hints else "")
                + ("\tSPEEDRUN" if self.speedrun else "")
                + (f"\tCHALLENGES {','.join(self.challenges)}" if self.challenges else "")
                + (f"\tSCHOLAR {self.scholar}" if self.scholar else "") + self.stop_timer())
            self.clear_save()
            wildcards = ", ".join(sorted(self.wild_used)) or "none"
            extras = "".join(f"\t{label}" for label in self.extra_labels())
            with combined_path().open("a", encoding="utf-8") as f:
                f.write(combined_row(self.set_name, date, self.hard, wildcards, self.bosses, self.no_hints, self.speedrun,
                                     self.run_time, extras) + "\n")
        else:
            points = 1 + self.plus("points") + (GAME["elites"]["points"] if elite else 0)
            self.points += points
            self.gains.append(f"+{points} skill point" + "s" * (points != 1))
            if elite and GAME["elites"]["item"]:
                self.gains.append(self.gain_item())
            if fought and random.random() * 100 < GAME["items"]["drop_chance"] + self.plus("item_chance"):
                self.gains.append(self.gain_item())
            self.gains = [g for g in self.gains if g]
        if self.speedrun and not final:
            self.speedrun_reward()
            self.go(self.map)
        else:
            self.go(self.won)
        self.refresh_progress()

    def extra_labels(self):  # scholar and challenges, for the combined log and sharing
        out = [f"Scholar: {CONTENT.scholars[self.scholar]['name']}"] if self.scholar else []
        if self.challenges:
            out.append("Challenges: " + ", ".join(CONTENT.challenges[c]["name"] for c in self.challenges))
        return out

    def speedrun_reward(self):
        self.gains.append(self.gain_relic())
        self.notice = f"You defeated {self.enemy['name']}! " + ", ".join(g for g in self.gains[1:] if g)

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
        lines += self.extra_labels()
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
            y = self.text("Answer: " + q["answers"][0], y, 16)
            line = None if self.no_hints else notes_line(q)
            if line:
                y = self.text("From the notes: " + line, y, 16, (90, 90, 90), width=800)
            y += 14
        self.rect(BG, (0, 0, 900, 170))
        self.scrollbar(175, 640, y + 10)
        self.text(heading, 30, 28)
        final = self.view == self.lost or len(self.visited) == len(self.cats)
        if final and self.run_time:
            self.text(f"Time: {self.run_time}", 70)
        elif not final:
            self.text("  |  ".join(g[0].upper() + g[1:] for g in self.gains), 72, 16, (20, 130, 40))
        self.button((240 if final else 350, 105, 200, 45), label, action)
        if final:
            self.button((460, 105, 200, 45), self.share_label, self.share, (40, 110, 180))

    def won(self):
        final = len(self.visited) == len(self.cats)
        self.review("Victory! You beat every category." if final
                    else f"You defeated {self.enemy['name']}!",
                    "Main menu" if final else "Continue",
                    (lambda: self.go(self.title)) if final else self.next_stop)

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
        scrolls = self.view in (self.shop, self.won, self.lost, self.missing_list, self.pick_scholar, self.open_notes,
                                self.pick_challenges, self.achievements, self.library, self.contents, self.library_page)
        self.button((776, 10 if scrolls else 616, 110, 26), "Exit fullscreen" if self.fullscreen else "Fullscreen",
                    self.toggle_fullscreen, (110, 110, 120), 16)
        if self.view in (self.map, self.shop, self.fight):
            self.pack()
        self.toasts = [t for t in self.toasts if t[1] > time.monotonic()]
        if self.toasts:
            message = self.toasts[0][0]
            lines = len(self.wrap(message, 16, 460))
            height = 12 + 22 * lines
            y = 6 if self.view == self.fight else 646 - height  # items are along the bottom in a fight
            self.rect((40, 40, 50), (200, y, 500, height), radius=8)
            self.text(message, y + 8, 16, WHITE, width=460)
        if self.view == self.fight and self.shake > 0:  # shake and red border
            self.canvas.move("all", random.randint(-6, 6) * self.scale, random.randint(-6, 6) * self.scale)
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
            pick = (self.quiz_pick if self.view == self.quiz_view else self.pick_choice if self.view == self.event_view
                    else self.answer)
            pick(int(e.keysym) - 1)
        elif self.view == self.quiz_view and e.keysym in ("Return", "KP_Enter", "space"):
            self.quiz_next()
        elif self.view == self.fight and e.keysym.upper() in tuple("QWERTYUI"):
            self.use_item("QWERTYUI".index(e.keysym.upper()))
        self.draw()

    def tick(self):
        now = time.monotonic()
        dt, self.last_tick = now - self.last_tick, now
        fighting = self.view == self.fight
        self.update(dt)
        if fighting or self.dirty or self.toasts:  # other screens only change after input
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
