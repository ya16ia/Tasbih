#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
مسبحتي - تطبيق تسبيح بسيط (Tkinter، بدون أي مكتبات خارجية)

التشغيل:   python tasbih.py
الاختصارات: مسطرة المسافة أو Enter = تسبيحة | Backspace = تراجع | Ctrl+, = الإعدادات

- الهدف يُحدَّد من الشاشة الرئيسية (بدون / ٣٣ / ٩٩ / ١٠٠ / رقم مخصص).
  بدون هدف يعدّ عدّاداً عادياً بلا حد.
- صوت عند كل ضغطة وصوت عند الوصول للهدف، ويمكن إيقاف كل واحد من الإعدادات.
- كل الإعدادات والعدّاد تُحفظ في ملف .tasbih.json في مجلد المستخدم.
"""
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import tkinter as tk
import wave

# ------------------------------------------------------------------ عربي على لينكس
# ويندوز وماك يعرضان العربية متصلة تلقائياً. على لينكس نستخدم المكتبتين إن وُجدتا:
#   pip install arabic-reshaper python-bidi
try:
    if sys.platform.startswith("linux"):
        import arabic_reshaper
        from bidi.algorithm import get_display

        def ar(s):
            return get_display(arabic_reshaper.reshape(str(s)))
    else:
        raise ImportError
except Exception:
    def ar(s):
        return str(s)

CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".tasbih.json")
AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")

if sys.platform.startswith("win"):
    FONT = "Segoe UI"
    FONT_NUM = "Segoe UI"
elif sys.platform == "darwin":
    FONT = "Geeza Pro"
    FONT_NUM = "Geeza Pro"
else:
    FONT = "DejaVu Sans"
    FONT_NUM = "DejaVu Sans"

# ------------------------------------------------------------------ الألوان
THEMES = {
    "dark": dict(bg="#082B25", surface="#0E352E", fg="#EEF4EF", muted="#8FB0A6",
                 line="#1D524A", bead_off="#1B4A42", disc="#12413A", disc_edge="#2C6C60",
                 pad="#06201C", on_accent="#08221C"),
    "light": dict(bg="#E9F2EE", surface="#FFFFFF", fg="#0E2B24", muted="#58766D",
                  line="#BCD3C9", bead_off="#C2D6CD", disc="#F7FBF9", disc_edge="#BCD3C9",
                  pad="#DCEBE5", on_accent="#FFFFFF"),
}
ACCENTS = {  # الاسم: (للوضع الفاتح، للوضع الداكن)
    "ذهبي": ("#B88A1E", "#E3BC62"),
    "أخضر": ("#1F8A6E", "#58D3AE"),
    "وردي": ("#B63A63", "#F08FB0"),
    "أزرق": ("#2F6FBF", "#86B8F5"),
    "فضي": ("#51606B", "#B7C4CE"),
}
TAP_SOUNDS = {"bead": "حبة مسبحة", "wood": "خشب", "soft": "ناعم", "tick": "نقرة خفيفة"}
GOAL_SOUNDS = {"chime": "نغمات صاعدة", "bell": "جرس", "ding": "نغمتان"}
GOAL_CHOICES = [0, 33, 99, 100]
DEFAULT_PRESETS = ["سبحان الله", "الحمد لله", "الله أكبر", "لا إله إلا الله",
                   "أستغفر الله", "اللهم صل على محمد"]

DEFAULTS = dict(
    dhikr="سبحان الله", target=0, count=0, rounds=0, total=0,
    tap_on=True, goal_on=True, tap_type="bead", goal_type="chime",
    volume=0.7, auto_loop=True, accent="ذهبي", theme="dark", ar_digits=True,
    presets=DEFAULT_PRESETS,
)

# ------------------------------------------------------------------ الأصوات (تُولَّد برمجياً)
SR = 22050


def _wave(kind, ph):
    x = ph % 1.0
    if kind == "sine":
        return math.sin(2 * math.pi * x)
    if kind == "triangle":
        return 4 * abs(x - 0.5) - 1
    return 1.0 if x < 0.5 else -1.0  # square


def synth(notes, volume):
    """notes: (تردد، بداية، مدة، موجة، شدة، تردد_نهاية أو None)"""
    total = max(t0 + d for _, t0, d, *_ in notes) + 0.05
    buf = [0.0] * int(total * SR)
    for f, t0, d, kind, gain, f2 in notes:
        i0, ln, phase = int(t0 * SR), int(d * SR), 0.0
        atk = max(1, int(0.005 * SR))
        for k in range(ln):
            t = k / ln
            fr = f * (f2 / f) ** t if f2 else f
            phase += fr / SR
            env = min(1.0, k / atk) * math.exp(-6.9 * t)
            buf[i0 + k] += _wave(kind, phase) * gain * volume * env
    return b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32000)) for s in buf)


SOUND_DEFS = {
    "bead": [(1200, 0, .05, "sine", .5, 600), (300, 0, .04, "triangle", .4, 150)],
    "wood": [(420, 0, .09, "triangle", .7, 200), (1500, 0, .02, "square", .12, None)],
    "soft": [(520, 0, .14, "sine", .45, 480)],
    "tick": [(2200, 0, .03, "square", .16, 1800)],
    "chime": [(f, i * .14, .9, "sine", .4, None)
              for i, f in enumerate([659.25, 783.99, 987.77, 1318.5])],
    "bell": [(523.25 * m, 0, 1.8 - i * .3, "sine", .35 / (i + 1), None)
             for i, m in enumerate([1, 2.76, 5.4, 8.93])],
    "ding": [(880, 0, .6, "sine", .5, None), (1174.7, .18, .9, "sine", .5, None)],
}


class Player:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="tasbih_")
        self.cache = {}
        self.cmd = None
        if sys.platform == "darwin":
            self.cmd = ["afplay"]
        elif not sys.platform.startswith("win"):
            for c in (["paplay"], ["aplay", "-q"], ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"]):
                if shutil.which(c[0]):
                    self.cmd = c
                    break

    def _file(self, name, volume):
        key = (name, round(volume, 2))
        if key not in self.cache:
            path = os.path.join(self.dir, "%s_%d.wav" % (name, int(volume * 100)))
            with wave.open(path, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(SR)
                w.writeframes(synth(SOUND_DEFS[name], volume))
            self.cache[key] = path
        return self.cache[key]

    def play(self, name, volume):
        if volume <= 0 or name not in SOUND_DEFS:
            return
        try:
            path = self._file(name, volume)
            if sys.platform.startswith("win"):
                import winsound
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            elif self.cmd:
                subprocess.Popen(self.cmd + [path], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            else:
                print("\a", end="", flush=True)
        except Exception:
            pass

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


# ------------------------------------------------------------------ التطبيق
class App:
    def __init__(self, root):
        self.root = root
        self.S = self.load()
        self.player = Player()
        self.locked = False
        self.flash = False
        self.reset_armed = None
        self.settings_win = None
        self.toast_job = None
        root.title(ar("مسبحتي"))
        root.geometry("470x780")
        root.minsize(440, 700)
        root.protocol("WM_DELETE_WINDOW", self.quit)
        root.bind("<space>", lambda e: self.tap() if not self._typing() else None)
        root.bind("<Return>", lambda e: self.tap() if not self._typing() else None)
        root.bind("<BackSpace>", lambda e: self.undo() if not self._typing() else None)
        root.bind("<Control-comma>", lambda e: self.open_settings())
        self.build()

    # ---------- بيانات
    def load(self):
        s = dict(DEFAULTS)
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                s.update(json.load(f))
        except Exception:
            pass
        if not isinstance(s.get("target"), int) or s["target"] < 0:
            s["target"] = 0
        if s["accent"] not in ACCENTS:
            s["accent"] = "ذهبي"
        if s["theme"] not in THEMES:
            s["theme"] = "dark"
        s["presets"] = [p for p in s.get("presets", []) if isinstance(p, str) and p]
        return s

    def save(self):
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.S, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def quit(self):
        self.save()
        self.player.close()
        self.root.destroy()

    def _typing(self):
        return isinstance(self.root.focus_get(), (tk.Entry, tk.Text))

    # ---------- ألوان وأرقام
    @property
    def C(self):
        return THEMES[self.S["theme"]]

    @property
    def accent(self):
        light, dark = ACCENTS[self.S["accent"]]
        return dark if self.S["theme"] == "dark" else light

    def num(self, n):
        s = str(n)
        return s.translate(AR_DIGITS) if self.S["ar_digits"] else s

    # ---------- الواجهة الرئيسية
    def build(self):
        S, C = self.S, self.C
        for w in self.root.winfo_children():
            if w is not self.settings_win:
                w.destroy()
        self.root.configure(bg=C["bg"])
        self.main = tk.Frame(self.root, bg=C["bg"])
        self.main.pack(fill="both", expand=True, padx=18, pady=12)

        # الشريط العلوي
        top = tk.Frame(self.main, bg=C["bg"])
        top.pack(fill="x")
        tk.Label(top, text=ar("مسبحتي"), bg=C["bg"], fg=self.accent,
                 font=(FONT, 20, "bold")).pack(side="right")
        self.btn(top, "⚙", self.open_settings, w=3).pack(side="left")

        # الأذكار المحفوظة
        self.chips = tk.Frame(self.main, bg=C["bg"])
        self.chips.pack(fill="x", pady=(10, 4))

        self.dhikr_lbl = tk.Label(self.main, bg=C["bg"], fg=C["fg"],
                                  font=(FONT, 26, "bold"), wraplength=360)
        self.dhikr_lbl.pack(pady=(4, 0))

        # الحبات والدائرة
        self.size = 330
        self.cv = tk.Canvas(self.main, width=self.size, height=self.size,
                            bg=C["bg"], highlightthickness=0)
        self.cv.pack(pady=6)
        self.cv.tag_bind("disc", "<Button-1>", lambda e: self.tap())
        self.cv.tag_bind("disc", "<Enter>", lambda e: self.cv.config(cursor="hand2"))
        self.cv.tag_bind("disc", "<Leave>", lambda e: self.cv.config(cursor=""))

        # الهدف
        box = tk.Frame(self.main, bg=C["surface"], highlightthickness=1,
                       highlightbackground=C["line"])
        box.pack(fill="x", pady=8)
        head = tk.Frame(box, bg=C["surface"])
        head.pack(fill="x", padx=12, pady=(8, 4))
        tk.Label(head, text=ar("الهدف"), bg=C["surface"], fg=C["fg"],
                 font=(FONT, 11, "bold")).pack(side="right")
        self.goal_hint = tk.Label(head, bg=C["surface"], fg=C["muted"], font=(FONT, 9))
        self.goal_hint.pack(side="left")
        row = tk.Frame(box, bg=C["surface"])
        row.pack(fill="x", padx=12, pady=(0, 10))
        self.goal_btns = {}
        for n in GOAL_CHOICES:
            b = tk.Button(row, bd=0, relief="flat", cursor="hand2", padx=10, pady=5,
                          font=(FONT, 10), command=lambda n=n: self.set_goal(n))
            b.pack(side="right", padx=3)
            self.goal_btns[n] = b
        self.goal_var = tk.StringVar()
        self.goal_entry = tk.Entry(row, textvariable=self.goal_var, width=7, justify="center",
                                   bg=C["bg"], fg=C["fg"], insertbackground=C["fg"],
                                   relief="flat", highlightthickness=1,
                                   highlightbackground=C["line"], highlightcolor=self.accent,
                                   font=(FONT, 11))
        self.goal_entry.pack(side="right", padx=6, ipady=4)
        self.goal_var.trace_add("write", self.on_goal_typed)

        # الإحصاءات
        st = tk.Frame(self.main, bg=C["bg"])
        st.pack(fill="x", pady=4)
        self.stat = {}
        for key, title in (("rounds", "الجولات"), ("left", "المتبقي"), ("total", "الإجمالي")):
            f = tk.Frame(st, bg=C["bg"], highlightthickness=0)
            f.pack(side="right", expand=True, fill="x")
            tk.Frame(f, bg=C["line"], height=2).pack(fill="x", padx=6)
            v = tk.Label(f, bg=C["bg"], fg=C["fg"], font=(FONT_NUM, 18, "bold"))
            v.pack(pady=(6, 0))
            tk.Label(f, text=ar(title), bg=C["bg"], fg=C["muted"], font=(FONT, 9)).pack()
            self.stat[key] = (f, v)

        # الأزرار
        act = tk.Frame(self.main, bg=C["bg"])
        act.pack(pady=10)
        self.btn(act, "تراجع", self.undo).pack(side="right", padx=6)
        self.reset_btn = self.btn(act, "تصفير", self.reset, danger=True)
        self.reset_btn.pack(side="right", padx=6)

        self.toast_lbl = tk.Label(self.main, bg=C["fg"], fg=C["bg"], font=(FONT, 10),
                                  padx=14, pady=6)
        self.render()

    def btn(self, parent, text, cmd, danger=False, w=None):
        C = self.C
        fg = "#C0463E" if danger else C["fg"]
        b = tk.Button(parent, text=ar(text), command=cmd, bd=0, relief="flat", cursor="hand2",
                      bg=C["surface"], fg=fg, activebackground=C["line"], activeforeground=fg,
                      highlightthickness=1, highlightbackground="#C0463E" if danger else C["line"],
                      font=(FONT, 11), padx=16, pady=6)
        if w:
            b.config(width=w)
        return b

    # ---------- الرسم
    def bead_count(self):
        t = self.S["target"]
        return t if 0 < t <= 100 else 33

    def lit(self, n):
        S = self.S
        if S["target"] > 0:
            return min(n, int(S["count"] / S["target"] * n + 1e-9))
        m = S["count"] % 33
        return 33 if (S["count"] > 0 and m == 0) else m

    def render(self):
        S, C = self.S, self.C
        # الأذكار
        for w in self.chips.winfo_children():
            w.destroy()
        for p in S["presets"][:4]:
            on = p == S["dhikr"]
            tk.Button(self.chips, text=ar(p), bd=0, relief="flat", cursor="hand2", padx=10, pady=3,
                      font=(FONT, 9, "bold" if on else "normal"),
                      bg=self.accent if on else C["bg"],
                      fg=C["on_accent"] if on else C["muted"],
                      highlightthickness=1, highlightbackground=self.accent if on else C["line"],
                      command=lambda p=p: self.pick_dhikr(p)).pack(side="right", padx=3)
        self.dhikr_lbl.config(text=ar(S["dhikr"]))

        # الحلقة
        cv, sz = self.cv, self.size
        cv.delete("all")
        cx = cy = sz / 2
        n = self.bead_count()
        R = sz / 2 - 18
        rb = max(3.0, min(9.0, 2 * math.pi * R / n * 0.34))
        L = self.lit(n)
        for i in range(n):
            a = -math.pi / 2 + i * 2 * math.pi / n
            x, y = cx + R * math.cos(a), cy + R * math.sin(a)
            on = i < L
            col = self.accent if on else C["bead_off"]
            if self.flash:
                col = self.accent
            r = rb + (2 if (on and i == L - 1 and L < n) else 0)
            cv.create_oval(x - r, y - r, x + r, y + r, fill=col, outline="")
        # الدائرة
        r1 = R - 28
        cv.create_oval(cx - r1 - 7, cy - r1 - 7, cx + r1 + 7, cy + r1 + 7,
                       fill=C["pad"], outline="", tags=("disc",))
        press = getattr(self, "pressed", False)
        r2 = r1 - (4 if press else 0)
        cv.create_oval(cx - r2, cy - r2, cx + r2, cy + r2, fill=C["disc"],
                       outline=C["disc_edge"], width=2, tags=("disc",))
        cv.create_text(cx, cy - 10, text=self.num(S["count"]), fill=C["fg"],
                       font=(FONT_NUM, 54, "bold"), tags=("disc",))
        sub = ar("من " + self.num(S["target"])) if S["target"] > 0 else ar("بدون هدف")
        cv.create_text(cx, cy + 45, text=sub, fill=C["muted"], font=(FONT, 11), tags=("disc",))

        # الهدف
        for n_, b in self.goal_btns.items():
            on = n_ == S["target"]
            b.config(text=ar("بدون") if n_ == 0 else self.num(n_),
                     bg=self.accent if on else C["surface"],
                     fg=C["on_accent"] if on else C["fg"],
                     activebackground=self.accent, activeforeground=C["on_accent"],
                     highlightthickness=1, highlightbackground=self.accent if on else C["line"])
        custom = S["target"] > 0 and S["target"] not in GOAL_CHOICES
        self.goal_entry.config(highlightbackground=self.accent if custom else C["line"])
        if self.root.focus_get() is not self.goal_entry:
            self.goal_var.trace_remove("write", self.goal_var.trace_info()[0][1])
            self.goal_var.set(str(S["target"]) if custom else "")
            self.goal_var.trace_add("write", self.on_goal_typed)
        self.goal_hint.config(text=ar("يُنبَّه عند الوصول" if S["target"] > 0
                                      else "بدون هدف: يعدّ بلا حد"))

        # الإحصاءات
        has = S["target"] > 0
        for key in ("rounds", "left"):
            f, _ = self.stat[key]
            if has:
                f.pack(side="right", expand=True, fill="x")
            else:
                f.pack_forget()
        self.stat["rounds"][1].config(text=self.num(S["rounds"]))
        self.stat["left"][1].config(text=self.num(max(S["target"] - S["count"], 0)))
        self.stat["total"][1].config(text=self.num(S["total"]))
        # إعادة ترتيب: الإجمالي دائماً آخراً
        f, _ = self.stat["total"]
        f.pack_forget()
        f.pack(side="right", expand=True, fill="x")

    def toast(self, msg):
        self.toast_lbl.config(text=ar(msg))
        self.toast_lbl.place(relx=0.5, rely=0.97, anchor="s")
        if self.toast_job:
            self.root.after_cancel(self.toast_job)
        self.toast_job = self.root.after(1800, self.toast_lbl.place_forget)

    # ---------- العد
    def tap(self):
        S = self.S
        if self.locked:
            return
        has = S["target"] > 0
        if has and S["count"] >= S["target"] and not S["auto_loop"]:
            self.toast("وصلت للهدف، صفّر العداد لتكمل")
            return
        S["count"] += 1
        S["total"] += 1
        self.pressed = True
        self.render()
        self.root.after(80, self._release)
        if has and S["count"] >= S["target"]:
            S["rounds"] += 1
            if S["goal_on"]:
                self.player.play(S["goal_type"], S["volume"])
            self.flash = True
            self.toast("أتممت %s ✓" % self.num(S["target"]))
            self.root.after(700, self._end_flash)
            if S["auto_loop"]:
                self.locked = True
                self.root.after(700, self._new_round)
        elif S["tap_on"]:
            self.player.play(S["tap_type"], S["volume"])
        self.save()

    def _release(self):
        self.pressed = False
        self.render()

    def _end_flash(self):
        self.flash = False
        self.render()

    def _new_round(self):
        self.S["count"] = 0
        self.locked = False
        self.save()
        self.render()

    def undo(self):
        S = self.S
        if S["count"] > 0 and not self.locked:
            S["count"] -= 1
            S["total"] = max(S["total"] - 1, 0)
            self.save()
            self.render()

    def reset(self):
        if self.reset_armed:
            self.root.after_cancel(self.reset_armed)
            self.reset_armed = None
            self.reset_btn.config(text=ar("تصفير"), bg=self.C["surface"], fg="#C0463E")
            self.S["count"] = 0
            self.locked = False
            self.save()
            self.render()
            return
        self.reset_btn.config(text=ar("اضغط مرة ثانية للتأكيد"), bg="#C0463E", fg="#FFFFFF")
        self.reset_armed = self.root.after(3000, self._disarm)

    def _disarm(self):
        self.reset_armed = None
        self.reset_btn.config(text=ar("تصفير"), bg=self.C["surface"], fg="#C0463E")

    def pick_dhikr(self, p):
        self.S["dhikr"] = p
        self.S["count"] = 0
        self.save()
        self.render()

    # ---------- الهدف
    def set_goal(self, n):
        S = self.S
        S["target"] = n
        if n > 0 and S["count"] >= n:
            S["count"] %= n
        self.goal_entry.master.focus_set()
        self.save()
        self.render()

    def on_goal_typed(self, *_):
        txt = self.goal_var.get().strip().translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
        try:
            n = int(txt)
        except ValueError:
            n = 0
        self.S["target"] = min(max(n, 0), 100000)
        if self.S["target"] > 0 and self.S["count"] >= self.S["target"]:
            self.S["count"] %= self.S["target"]
        self.save()
        self.render()

    # ---------- الإعدادات
    def open_settings(self):
        if self.settings_win and self.settings_win.winfo_exists():
            self.settings_win.destroy()
        S, C = self.S, self.C
        win = tk.Toplevel(self.root)
        self.settings_win = win
        win.title(ar("الإعدادات"))
        win.geometry("400x720")
        win.configure(bg=C["bg"])
        win.transient(self.root)

        outer = tk.Frame(win, bg=C["bg"])
        outer.pack(fill="both", expand=True)
        canvas = tk.Canvas(outer, bg=C["bg"], highlightthickness=0)
        sb = tk.Scrollbar(outer, command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="left", fill="y")
        canvas.pack(side="right", fill="both", expand=True)
        body = tk.Frame(canvas, bg=C["bg"])
        wid = canvas.create_window((0, 0), window=body, anchor="nw")
        body.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(wid, width=e.width))
        win.bind("<MouseWheel>", lambda e: canvas.yview_scroll(int(-e.delta / 40) or -1, "units"))
        win.bind("<Button-4>", lambda e: canvas.yview_scroll(-2, "units"))
        win.bind("<Button-5>", lambda e: canvas.yview_scroll(2, "units"))

        def group(title):
            tk.Label(body, text=ar(title), bg=C["bg"], fg=C["muted"], font=(FONT, 10),
                     anchor="e").pack(fill="x", padx=16, pady=(14, 3))
            g = tk.Frame(body, bg=C["surface"], highlightthickness=1, highlightbackground=C["line"])
            g.pack(fill="x", padx=14)
            return g

        def row(g, label):
            r = tk.Frame(g, bg=C["surface"])
            r.pack(fill="x", padx=12, pady=7)
            tk.Label(r, text=ar(label), bg=C["surface"], fg=C["fg"], font=(FONT, 11),
                     anchor="e").pack(side="right")
            return r

        def check(g, label, key, after=None):
            r = row(g, label)
            v = tk.BooleanVar(value=S[key])

            def chg():
                S[key] = v.get()
                self.save()
                self.render()
                if after:
                    after()
            tk.Checkbutton(r, variable=v, command=chg, bg=C["surface"], activebackground=C["surface"],
                           selectcolor=C["bg"], fg=C["fg"], bd=0, highlightthickness=0).pack(side="left")

        def option(g, label, key, mapping, preview):
            r = row(g, label)
            rev = {ar(v): k for k, v in mapping.items()}
            var = tk.StringVar(value=ar(mapping[S[key]]))

            def chg(*_):
                S[key] = rev[var.get()]
                self.save()
                self.player.play(S[key], S["volume"])
            om = tk.OptionMenu(r, var, *[ar(v) for v in mapping.values()], command=chg)
            om.config(bg=C["bg"], fg=C["fg"], activebackground=C["line"], highlightthickness=0,
                      bd=0, font=(FONT, 10))
            om.pack(side="left")

        # الذكر
        g = group("الذكر")
        r = row(g, "نص الذكر")
        dv = tk.StringVar(value=S["dhikr"])

        def dchg(*_):
            S["dhikr"] = dv.get().strip() or DEFAULTS["dhikr"]
            self.save()
            self.render()
        dv.trace_add("write", dchg)
        tk.Entry(r, textvariable=dv, justify="right", bg=C["bg"], fg=C["fg"],
                 insertbackground=C["fg"], relief="flat", highlightthickness=1,
                 highlightbackground=C["line"], width=20, font=(FONT, 11)).pack(side="left", ipady=4)

        tk.Label(g, text=ar("الأذكار المحفوظة (تظهر أعلى الشاشة)"), bg=C["surface"], fg=C["muted"],
                 font=(FONT, 9), anchor="e").pack(fill="x", padx=12, pady=(6, 2))
        plist = tk.Frame(g, bg=C["surface"])
        plist.pack(fill="x", padx=12)

        def fill_presets():
            for w in plist.winfo_children():
                w.destroy()
            for i, p in enumerate(S["presets"]):
                rr = tk.Frame(plist, bg=C["surface"])
                rr.pack(fill="x", pady=2)
                tk.Label(rr, text=ar(p), bg=C["surface"], fg=C["fg"], font=(FONT, 10)).pack(side="right")
                tk.Button(rr, text=ar("حذف"), bd=0, fg="#C0463E", bg=C["surface"],
                          activebackground=C["surface"], cursor="hand2", font=(FONT, 9),
                          command=lambda i=i: (S["presets"].pop(i), self.save(),
                                               fill_presets(), self.render())).pack(side="left")

        fill_presets()

        def add_preset():
            if S["dhikr"] in S["presets"]:
                return
            S["presets"].append(S["dhikr"])
            self.save()
            fill_presets()
            self.render()
        self.btn(g, "حفظ الذكر الحالي في القائمة", add_preset).pack(pady=8)

        # الأصوات
        g = group("الأصوات")
        check(g, "صوت عند كل ضغطة", "tap_on")
        option(g, "نوع صوت الضغطة", "tap_type", TAP_SOUNDS, True)
        check(g, "صوت عند الوصول للهدف", "goal_on")
        option(g, "نوع صوت الهدف", "goal_type", GOAL_SOUNDS, True)
        r = row(g, "مستوى الصوت")
        vs = tk.Scale(r, from_=0, to=100, orient="horizontal", showvalue=False, length=170,
                      bg=C["surface"], fg=C["fg"], troughcolor=C["line"], highlightthickness=0,
                      activebackground=self.accent, bd=0,
                      command=lambda v: S.__setitem__("volume", int(v) / 100))
        vs.set(int(S["volume"] * 100))
        vs.bind("<ButtonRelease-1>", lambda e: (self.save(), self.player.play(S["tap_type"], S["volume"])))
        vs.pack(side="left")

        # السلوك
        g = group("السلوك")
        check(g, "جولة جديدة تلقائياً عند الوصول للهدف", "auto_loop")

        # المظهر
        g = group("المظهر")
        r = row(g, "الوضع")
        tv = tk.StringVar(value=S["theme"])
        for val, txt in (("light", "فاتح"), ("dark", "داكن")):
            tk.Radiobutton(r, text=ar(txt), value=val, variable=tv, bg=C["surface"], fg=C["fg"],
                           selectcolor=C["bg"], activebackground=C["surface"], highlightthickness=0,
                           command=lambda: self.change_theme(tv.get())).pack(side="left", padx=4)
        r = row(g, "لون الحبات")
        for name, (l, d) in ACCENTS.items():
            col = d if S["theme"] == "dark" else l
            tk.Button(r, bg=col, width=2, bd=2 if name == S["accent"] else 0, relief="solid",
                      cursor="hand2", activebackground=col,
                      command=lambda n=name: self.change_accent(n)).pack(side="left", padx=3)
        check(g, "أرقام عربية (٠١٢)", "ar_digits")

        # البيانات
        g = group("البيانات")

        def clear_stats():
            S["count"] = S["rounds"] = S["total"] = 0
            self.save()
            self.render()
            self.toast("تم المسح")
        self.btn(g, "مسح الإجمالي والجولات", clear_stats, danger=True).pack(pady=10)
        tk.Frame(body, bg=C["bg"], height=16).pack()

    def change_theme(self, t):
        self.S["theme"] = t
        self.save()
        self.build()
        self.open_settings()

    def change_accent(self, n):
        self.S["accent"] = n
        self.save()
        self.build()
        self.open_settings()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
