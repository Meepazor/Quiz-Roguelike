"""Quiz Roguelike. Run: python quiz_game.py"""
import random
import tkinter as tk
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from tkinter import messagebox

HERE = Path(__file__).parent
LOG = HERE / "progress_log.txt"
TICK = 100  # ms

# ---------- data ----------
def load_categories():
    cats = []
    for c in ET.parse(HERE / "question_sets/General Knowledge.xml").getroot().findall("category"):
        col = c.find("colourId")
        cat = {"id": c.findtext("id"), "level": int(c.findtext("level")),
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

def load_enemies():
    out = []
    for e in ET.parse(HERE / "question_sets/General Knowledge.enemies.xml").getroot():
        d = dict(e.attrib)
        for k in ("level", "minAttack", "maxAttack", "health"):
            d[k] = int(d[k])
        d["speed"] = float(d["speed"])
        out.append(d)
    return out

def log(line):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")

def read_log():
    lines = LOG.read_text(encoding="utf-8").splitlines() if LOG.exists() else []
    answered = {l.split("\t")[2] for l in lines if l.startswith("CORRECT\t")}
    wins = sum(l.startswith("RUN WON") for l in lines)
    losses = sum(l.startswith("RUN LOST") for l in lines)
    return answered, wins, losses

# ---------- game ----------
class Game:
    def __init__(self, root):
        self.root, self.job = root, None
        self.cats, self.enemies = load_categories(), load_enemies()
        root.title("Quiz Roguelike")
        root.geometry("900x650")
        self.title_screen()

    def clear(self):
        if self.job:
            self.root.after_cancel(self.job)
            self.job = None
        for key in "123":
            self.root.unbind(key)
        for w in self.root.winfo_children():
            w.destroy()

    def label(self, text, size=12, **kw):
        w = tk.Label(self.root, text=text, font=("Arial", size), wraplength=820, **kw)
        w.pack(pady=5)
        return w

    def button(self, text, command, parent=None):
        b = tk.Button(parent or self.root, text=text, font=("Arial", 12), command=command)
        b.pack(pady=4)
        return b

    def title_screen(self):
        self.clear()
        answered, wins, losses = read_log()
        total = sum(len(c["questions"]) for c in self.cats)
        known = sum(q["text"] in answered for c in self.cats for q in c["questions"])
        self.label("Quiz Roguelike", 28)
        self.label(f"Runs won: {wins}   Runs lost: {losses}\nQuestions answered: {known}/{total}")
        if wins and known == total:
            self.label("★ 100% COMPLETE ★", 18)
        self.button("New run", self.new_run)

    def new_run(self):
        self.visited, self.selected = [], []
        self.points = self.atk = self.hp_up = self.rand_up = self.init_up = 0
        log(f"RUN STARTED\t{datetime.now():%Y-%m-%d %H:%M}")
        self.map_screen()

    # --- map ---
    def map_screen(self):
        self.clear()
        left = [c for c in self.cats if c not in self.visited]
        level = min(c["level"] for c in left)
        self.label(f"Map: choose a level {level} category", 18)
        info = self.label("Hover over a circle to see its category")
        cv = tk.Canvas(self.root, width=860, height=470, highlightthickness=0)
        cv.pack()
        levels = sorted({c["level"] for c in self.cats})
        for i, lv in enumerate(levels):
            x = 80 + i * 140
            cv.create_text(x, 20, text=f"Level {lv}")
            group = [c for c in self.cats if c["level"] == lv]
            for j, c in enumerate(group):
                y = 250 + (j - (len(group) - 1) / 2) * 130
                open_ = c in left and lv == level
                item = cv.create_oval(x - 35, y - 35, x + 35, y + 35, fill=c["colour"],
                                      width=5 if open_ else 1)
                tags = [item]
                if c in self.visited:
                    tags.append(cv.create_text(x, y, text="✓", fill="white", font=("Arial", 24)))
                for t in tags:
                    cv.tag_bind(t, "<Enter>", lambda e, c=c: info.config(text=c["id"]))
                    cv.tag_bind(t, "<Leave>", lambda e: info.config(text=""))
                    if open_:
                        cv.tag_bind(t, "<Button-1>", lambda e, c=c: self.info_screen(c))

    def info_screen(self, cat):
        self.clear()
        self.cat = cat
        self.visited.append(cat)
        self.label(cat["id"], 22, bg=cat["colour"], fg="white", padx=20)
        self.label(cat["text"], 14)
        if len(self.visited) == 1:  # no shop on the first level
            self.selected = list(cat["questions"])
            self.button("Fight!", self.start_fight)
        else:
            self.button("Go to shop", self.shop_screen)

    # --- shop ---
    def upgrade(self, attr):
        setattr(self, attr, getattr(self, attr) + 1)
        self.points -= 1
        self.shop_screen()

    def shop_screen(self):
        self.clear()
        self.label(f"Shop: {self.points} skill point(s)", 18)
        row = tk.Frame(self.root)
        row.pack()
        skills = [("atk", f"Attack +3 (now {self.atk * 3})"),
                  ("hp_up", f"Health +15 (now {100 + self.hp_up * 15})"),
                  ("rand_up", f"Random -5% (now {25 - self.rand_up * 5}%)"),
                  ("init_up", f"Initiative +1s (now {self.init_up}s)")]
        for attr, text in skills:
            b = self.button(text, lambda a=attr: self.upgrade(a), row)
            b.pack(side="left", padx=4)
            if not self.points or (attr == "rand_up" and self.rand_up >= 5):
                b.config(state="disabled")
        need = min(9, sum(len(c["questions"]) for c in self.visited))
        count = self.label("")
        fight = self.button("Fight!", self.try_fight)
        box = tk.Text(self.root, wrap="word", font=("Arial", 11), cursor="arrow")
        bar = tk.Scrollbar(self.root, command=box.yview)
        box.config(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        box.pack(fill="both", expand=True, padx=10, pady=5)
        self.checks = {}

        def refresh():
            count.config(text=f"Tick questions to select them: {len(self.selected)}/{need}")
            fight.config(state="normal" if len(self.selected) == need else "disabled")
            for text, (var, w) in self.checks.items():
                full = len(self.selected) >= need and not var.get()
                w.config(state="disabled" if full else "normal")

        def toggle(q):
            if self.checks[q["text"]][0].get():
                self.selected.append(q)
            else:
                self.selected.remove(q)
            refresh()

        def wheel(e):
            step = -3 if e.num == 4 or e.delta > 0 else 3
            box.yview_scroll(step, "units")
            return "break"

        for c in self.visited:
            box.insert("end", f"\n{c['id']}\n{c['text']}\n\n")
            for q in c["questions"]:
                extras = "".join(f", {lbl} {q[k]}" for k, lbl in
                                 (("plusAttack", "+attack"), ("plusHealth", "+health"),
                                  ("stunTime", "stun")) if q[k])
                var = tk.BooleanVar(value=q in self.selected)
                w = tk.Checkbutton(
                    box, variable=var, command=lambda q=q: toggle(q),
                    text=f"{q['text']}  [{q['minPower']}-{q['maxPower']} dmg{extras}]",
                    bg=c["colour"], activebackground=c["colour"], fg="white",
                    activeforeground="white", selectcolor="black", font=("Arial", 11),
                    anchor="w", justify="left", wraplength=780)
                for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                    w.bind(event, wheel)
                box.window_create("end", window=w)
                box.insert("end", "\n")
                self.checks[q["text"]] = (var, w)
        box.config(state="disabled")
        refresh()

    def try_fight(self):
        if not self.points or messagebox.askyesno("Shop", "Fight without spending your point?"):
            self.start_fight()

    # --- fight ---
    def start_fight(self):
        self.clear()
        self.enemy = random.choice([e for e in self.enemies if e["level"] == self.cat["level"]])
        self.max_hp = self.hp = 100 + self.hp_up * 15
        self.foe_hp = self.enemy["health"]
        self.bonus_atk = 0
        self.foe_stun, self.my_stun, self.charge = float(self.init_up), 0.0, 0.0
        self.correct = set()
        bonus = " (home category: +20% damage)" if self.enemy["category"] == self.cat["id"] else ""
        self.label(f"{self.enemy['name']}{bonus}", 18)
        self.status = self.label("")
        self.feed = self.label("Fight!")
        self.qlabel = self.label("", 15, fg="white", pady=10, padx=10)
        self.buttons = [self.button("", lambda i=i: self.answer(i)) for i in range(3)]
        for i in range(3):
            self.root.bind(str(i + 1), lambda e, i=i: self.answer(i))
        self.next_question()
        self.tick()

    def next_question(self):
        unlocked = [q for c in self.visited for q in c["questions"]]
        chance = 0.25 - 0.05 * self.rand_up
        roll = random.random()
        if roll < chance:
            pool = unlocked
        elif roll < chance + (1 - chance) / 2:
            pool = [q for q in self.selected if q["text"] not in self.correct] or self.selected
        else:
            pool = self.selected
        self.q = random.choice(pool)
        self.options = random.sample(self.q["answers"], len(self.q["answers"]))
        self.qlabel.config(text=self.q["text"], bg=self.q["cat"]["colour"])
        for i, (b, a) in enumerate(zip(self.buttons, self.options)):
            b.config(text=f"{i + 1}. {a}", state="normal")

    def answer(self, i):
        if self.my_stun > 0 or i >= len(self.options):
            return
        q = self.q
        right = q["answers"][0]
        if self.options[i] != right:
            self.my_stun = 5.0
            self.feed.config(text=f"Wrong! The answer is: {right}", fg="red")
            for b in self.buttons:
                b.config(state="disabled")
            return
        damage = random.randint(q["minPower"], q["maxPower"]) + self.atk * 3 + self.bonus_atk
        self.foe_hp -= damage
        self.bonus_atk += q["plusAttack"]  # applies from the next hit
        self.max_hp += q["plusHealth"]
        self.hp += q["plusHealth"]
        self.foe_stun += q["stunTime"]
        self.correct.add(q["text"])
        log(f"CORRECT\t{q['cat']['id']}\t{q['text']}")
        self.feed.config(text=f"Correct! You deal {damage} damage.", fg="green")
        if self.foe_hp <= 0:
            self.win()
        else:
            self.next_question()

    def tick(self):
        dt = TICK / 1000
        if self.my_stun > 0:
            self.my_stun = round(self.my_stun - dt, 2)
            if self.my_stun <= 0:
                self.next_question()
        if self.foe_stun > 0:
            self.foe_stun = round(self.foe_stun - dt, 2)
        else:
            self.charge += dt
        if self.charge >= self.enemy["speed"] - 1e-6:
            self.charge = 0
            hit = random.randint(self.enemy["minAttack"], self.enemy["maxAttack"])
            if self.enemy["category"] == self.cat["id"]:
                hit = round(hit * 1.2)
            self.hp -= hit
            if self.hp <= 0:
                return self.lose()
        foe = (f"stunned {self.foe_stun:.1f}s" if self.foe_stun > 0
               else f"attacks in {self.enemy['speed'] - self.charge:.1f}s")
        me = f"   STUNNED {self.my_stun:.1f}s" if self.my_stun > 0 else ""
        self.status.config(text=f"You: {self.hp}/{self.max_hp} HP{me}\n"
                                f"Enemy: {max(self.foe_hp, 0)}/{self.enemy['health']} HP, {foe}")
        self.job = self.root.after(TICK, self.tick)

    def win(self):
        self.clear()
        log(f"FIGHT WON\t{self.cat['id']}\t{self.enemy['name']}")
        if len(self.visited) == len(self.cats):
            log(f"RUN WON\t{datetime.now():%Y-%m-%d %H:%M}")
            self.label("Victory! You beat every category.", 22)
            self.button("Main menu", self.title_screen)
        else:
            self.points += 1
            self.label(f"You defeated {self.enemy['name']}! +1 skill point", 18)
            self.button("Continue", self.map_screen)

    def lose(self):
        self.clear()
        log(f"RUN LOST\t{datetime.now():%Y-%m-%d %H:%M}\t{self.cat['id']}")
        self.label(f"{self.enemy['name']} defeated you. The run is over.", 20)
        self.button("Main menu", self.title_screen)

if __name__ == "__main__":
    window = tk.Tk()
    Game(window)
    window.mainloop()
