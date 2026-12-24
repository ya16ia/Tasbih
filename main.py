# -*- coding: utf-8 -*-
"""
مسبحتي - تطبيق تسبيح (Kivy): يعمل على أندرويد وعلى الكمبيوتر.

الكمبيوتر:  pip install kivy arabic-reshaper python-bidi==0.4.2   ثم   python main.py
أندرويد:    يُبنى تلقائياً من GitHub Actions (انظر README.md)
"""
import json
import math
import os
import struct
import threading
import wave

from kivy.app import App
from kivy.clock import Clock
from kivy.core.audio import SoundLoader
from kivy.core.text import LabelBase
from kivy.core.window import Window
from kivy.graphics import Color, Ellipse, Line, RoundedRectangle
from kivy.metrics import dp, sp
from kivy.utils import platform
from kivy.uix.behaviors import ButtonBehavior
from kivy.properties import BooleanProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.scrollview import ScrollView
from kivy.uix.slider import Slider
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

HERE = os.path.dirname(os.path.abspath(__file__))

# الخط العربي يُسجَّل كخط افتراضي لكل العناصر
LabelBase.register(
    "Roboto",
    fn_regular=os.path.join(HERE, "assets", "NotoSansArabic-Regular.ttf"),
    fn_bold=os.path.join(HERE, "assets", "NotoSansArabic-Bold.ttf"),
)

# ---------------------------------------------------------------- تشكيل الحروف العربية
# كيفي لا يشكّل الحروف العربية بنفسه، فنستخدم مكتبتين خفيفتين.
try:
    import arabic_reshaper
    try:
        from bidi.algorithm import get_display
    except ImportError:
        from bidi import get_display

    _RESHAPER = arabic_reshaper.ArabicReshaper()

    def ar(s):
        return get_display(_RESHAPER.reshape(str(s)))
except Exception:  # يعمل بدونها لكن الحروف تظهر مفككة
    def ar(s):
        return str(s)

AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def rgb(h, a=1.0):
    h = h.lstrip("#")
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)


THEMES = {
    "dark": dict(bg="#082B25", surface="#0E352E", fg="#EEF4EF", muted="#8FB0A6", line="#1D524A",
                 bead_off="#1B4A42", disc="#12413A", disc_edge="#2C6C60", pad="#06201C",
                 on_accent="#08221C"),
    "light": dict(bg="#E9F2EE", surface="#FFFFFF", fg="#0E2B24", muted="#58766D", line="#BCD3C9",
                  bead_off="#C2D6CD", disc="#F7FBF9", disc_edge="#BCD3C9", pad="#DCEBE5",
                  on_accent="#FFFFFF"),
}
ACCENTS = {  # (للفاتح، للداكن)
    "ذهبي": ("#B88A1E", "#E3BC62"),
    "أخضر": ("#1F8A6E", "#58D3AE"),
    "وردي": ("#B63A63", "#F08FB0"),
    "أزرق": ("#2F6FBF", "#86B8F5"),
    "فضي": ("#51606B", "#B7C4CE"),
}
TAP_SOUNDS = {"bead": "حبة مسبحة", "wood": "خشب", "soft": "ناعم", "tick": "نقرة خفيفة"}
GOAL_SOUNDS = {"chime": "نغمات صاعدة", "bell": "جرس", "ding": "نغمتان"}
GOAL_CHOICES = [0, 33, 99, 100]
PRESETS = ["سبحان الله", "الحمد لله", "الله أكبر", "لا إله إلا الله", "أستغفر الله", "اللهم صل على محمد"]
DEFAULTS = dict(dhikr="سبحان الله", target=0, count=0, rounds=0, total=0, tap_on=True, goal_on=True,
                tap_type="bead", goal_type="chime", volume=0.7, vibrate=True, auto_loop=True,
                accent="ذهبي", theme="dark", ar_digits=True, presets=PRESETS)

# ---------------------------------------------------------------- الأصوات (تُولَّد برمجياً)
SR = 22050


def _wave(kind, ph):
    x = ph % 1.0
    if kind == "sine":
        return math.sin(2 * math.pi * x)
    if kind == "triangle":
        return 4 * abs(x - 0.5) - 1
    return 1.0 if x < 0.5 else -1.0


def synth(notes, volume):
    total = max(t0 + d for _, t0, d, *_ in notes) + 0.05
    buf = [0.0] * int(total * SR)
    for f, t0, d, kind, gain, f2 in notes:
        i0, ln, phase = int(t0 * SR), int(d * SR), 0.0
        atk = max(1, int(0.005 * SR))
        for k in range(ln):
            t = k / ln
            fr = f * (f2 / f) ** t if f2 else f
            phase += fr / SR
            buf[i0 + k] += _wave(kind, phase) * gain * volume * min(1.0, k / atk) * math.exp(-6.9 * t)
    return b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32000)) for s in buf)


SOUND_DEFS = {
    "bead": [(1200, 0, .05, "sine", .5, 600), (300, 0, .04, "triangle", .4, 150)],
    "wood": [(420, 0, .09, "triangle", .7, 200), (1500, 0, .02, "square", .12, None)],
    "soft": [(520, 0, .14, "sine", .45, 480)],
    "tick": [(2200, 0, .03, "square", .16, 1800)],
    "chime": [(f, i * .14, .9, "sine", .4, None) for i, f in enumerate([659.25, 783.99, 987.77, 1318.5])],
    "bell": [(523.25 * m, 0, 1.8 - i * .3, "sine", .35 / (i + 1), None)
             for i, m in enumerate([1, 2.76, 5.4, 8.93])],
    "ding": [(880, 0, .6, "sine", .5, None), (1174.7, .18, .9, "sine", .5, None)],
}


class Sfx:
    def __init__(self, folder):
        self.dir = folder
        os.makedirs(folder, exist_ok=True)
        self.sounds = {}

    def path(self, name, vol):
        return os.path.join(self.dir, "%s_%d.wav" % (name, round(vol * 20) * 5))

    def ensure(self, name, vol):
        p = self.path(name, vol)
        if not os.path.exists(p):
            with wave.open(p, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(SR)
                w.writeframes(synth(SOUND_DEFS[name], vol))
        return p

    def warm(self, names, vol):
        threading.Thread(target=lambda: [self.ensure(n, vol) for n in names], daemon=True).start()

    def play(self, name, vol):
        if vol <= 0 or name not in SOUND_DEFS:
            return
        try:
            p = self.ensure(name, vol)
            snd = self.sounds.get(p)
            if snd is None:
                snd = self.sounds[p] = SoundLoader.load(p)
            if snd:
                snd.stop()
                snd.play()
        except Exception:
            pass


def vibrate(ms):
    try:
        from jnius import autoclass
        act = autoclass("org.kivy.android.PythonActivity").mActivity
        ctx = autoclass("android.content.Context")
        act.getSystemService(ctx.VIBRATOR_SERVICE).vibrate(int(ms))
    except Exception:
        pass


# ---------------------------------------------------------------- عناصر الواجهة
class RB(ButtonBehavior, Label):
    """زر بحواف دائرية"""

    def __init__(self, text="", bg=(1, 1, 1, 1), fg=(0, 0, 0, 1), line=None, radius=12, lw=1, **kw):
        kw.setdefault("font_size", sp(15))
        super().__init__(text=text, color=fg, **kw)
        self.r = dp(radius)
        with self.canvas.before:
            self._cb = Color(*bg)
            self._rect = RoundedRectangle(radius=[self.r])
            self._cl = Color(*(line or (0, 0, 0, 0)))
            self._ln = Line(width=dp(lw), rounded_rectangle=(0, 0, 1, 1, self.r))
        self.bind(pos=self._upd, size=self._upd)

    def _upd(self, *_):
        self._rect.pos, self._rect.size = self.pos, self.size
        self._ln.rounded_rectangle = (self.x, self.y, self.width, self.height, self.r)

    def on_press(self):
        self.opacity = .7

    def on_release(self):
        self.opacity = 1


def lbl(text, color, size=15, bold=False, halign="center", **kw):
    l = Label(text=ar(text), color=color, font_size=sp(size), bold=bold, halign=halign, valign="middle", **kw)
    l.bind(size=lambda w, s: setattr(w, "text_size", s))
    return l


class Toggle(ButtonBehavior, Widget):
    """مفتاح تشغيل/إيقاف"""
    active = BooleanProperty(False)

    def __init__(self, app, active=False, **kw):
        kw.setdefault("size_hint", (None, None))
        kw.setdefault("size", (dp(54), dp(30)))
        super().__init__(**kw)
        self.app = app
        self.active = active
        self.bind(pos=self.draw, size=self.draw, active=self.draw)
        self.draw()

    def on_release(self):
        self.active = not self.active

    def draw(self, *_):
        C = self.app.C
        self.canvas.clear()
        with self.canvas:
            Color(*(rgb(self.app.accent) if self.active else rgb(C["line"])))
            RoundedRectangle(pos=self.pos, size=self.size, radius=[self.height / 2])
            Color(1, 1, 1, 1)
            d = self.height - dp(8)
            x = self.right - d - dp(4) if self.active else self.x + dp(4)
            Ellipse(pos=(x, self.y + dp(4)), size=(d, d))


class MenuIcon(ButtonBehavior, Widget):
    """أيقونة الإعدادات: ثلاثة خطوط"""

    def __init__(self, app, **kw):
        super().__init__(**kw)
        self.app = app
        self.bind(pos=self.draw, size=self.draw)

    def draw(self, *_):
        C = self.app.C
        self.canvas.clear()
        with self.canvas:
            Color(*rgb(C["surface"]))
            Ellipse(pos=self.pos, size=self.size)
            Color(*rgb(C["line"]))
            Line(circle=(self.center_x, self.center_y, self.width / 2), width=dp(1))
            Color(*rgb(C["fg"]))
            for dy, w in ((dp(6), dp(20)), (0, dp(14)), (-dp(6), dp(20))):
                Line(points=[self.center_x - w / 2, self.center_y + dy, self.center_x + w / 2, self.center_y + dy],
                     width=dp(1.8), cap="round")


class Ring(Widget):
    def __init__(self, app, **kw):
        super().__init__(**kw)
        self.app = app
        self.count_l = Label(font_size=sp(56), bold=True, halign="center", valign="middle")
        self.sub_l = Label(font_size=sp(14), halign="center", valign="middle")
        self.add_widget(self.count_l)
        self.add_widget(self.sub_l)
        self.bind(pos=self.redraw, size=self.redraw)

    def inner_r(self):
        return min(self.size) / 2 - dp(14) - dp(34)

    def redraw(self, *_):
        a, S, C = self.app, self.app.S, self.app.C
        self.canvas.before.clear()
        cx, cy = self.center
        R = min(self.size) / 2 - dp(14)
        n = a.bead_count()
        L = a.lit(n)
        rb = max(dp(3), min(dp(9), 2 * math.pi * R / n * 0.34))
        with self.canvas.before:
            for i in range(n):
                ang = -math.pi / 2 + i * 2 * math.pi / n
                # محور y في كيفي للأعلى: الحبة الأولى من الأعلى وتتجه مع عقارب الساعة
                x, y = cx + R * math.cos(ang), cy - R * math.sin(ang)
                on = i < L or a.flash
                r = rb + (dp(2) if (i == L - 1 and L < n and i < L) else 0)
                Color(*(rgb(a.accent) if on else rgb(C["bead_off"])))
                Ellipse(pos=(x - r, y - r), size=(2 * r, 2 * r))
            r1 = self.inner_r()
            Color(*rgb(C["pad"]))
            Ellipse(pos=(cx - r1 - dp(7), cy - r1 - dp(7)), size=(2 * r1 + dp(14),) * 2)
            Color(*rgb(C["disc"]))
            Ellipse(pos=(cx - r1, cy - r1), size=(2 * r1, 2 * r1))
            Color(*rgb(C["disc_edge"]))
            Line(circle=(cx, cy, r1), width=dp(1.5))
        w = r1 * 2
        self.count_l.text = ar(a.num(S["count"]))
        self.count_l.color = rgb(C["fg"])
        self.count_l.size = (w, dp(80))
        self.count_l.text_size = self.count_l.size
        self.count_l.center = (cx, cy + dp(12))
        self.sub_l.text = ar("من " + a.num(S["target"])) if S["target"] > 0 else ar("بدون هدف")
        self.sub_l.color = rgb(C["muted"])
        self.sub_l.size = (w, dp(24))
        self.sub_l.text_size = self.sub_l.size
        self.sub_l.center = (cx, cy - dp(38))

    def on_touch_down(self, t):
        cx, cy = self.center
        if math.hypot(t.x - cx, t.y - cy) <= self.inner_r() + dp(7) and self.collide_point(*t.pos):
            self.app.tap()
            return True
        return super().on_touch_down(t)


# ---------------------------------------------------------------- التطبيق
class Tasbih(App):
    title = "Tasbih"

    # ---- الحالة
    def build(self):
        self.S = self.load()
        self.sfx = Sfx(os.path.join(self.user_data_dir, "sfx"))
        self.sfx.warm([self.S["tap_type"], self.S["goal_type"]], self.S["volume"])
        self.locked = False
        self.flash = False
        self.reset_ev = None
        self.settings = None
        Window.softinput_mode = "below_target"
        Window.bind(on_keyboard=self.on_key)
        if platform in ("win", "linux", "macosx"):
            Window.size = (420, 800)  # على الكمبيوتر فقط
        self.host = FloatLayout()
        self.build_ui()
        return self.host

    @property
    def state_file(self):
        return os.path.join(self.user_data_dir, "state.json")

    def load(self):
        s = dict(DEFAULTS)
        try:
            with open(self.state_file, encoding="utf-8") as f:
                s.update(json.load(f))
        except Exception:
            pass
        if not isinstance(s["target"], int) or s["target"] < 0:
            s["target"] = 0
        if s["accent"] not in ACCENTS:
            s["accent"] = "ذهبي"
        if s["theme"] not in THEMES:
            s["theme"] = "dark"
        return s

    def save(self):
        try:
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump(self.S, f, ensure_ascii=False)
        except Exception:
            pass

    def on_pause(self):
        self.save()
        return True

    def on_stop(self):
        self.save()

    def on_key(self, window, key, *args):
        if key == 27 and self.settings:  # زر الرجوع
            self.settings.dismiss()
            return True
        return False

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

    def bead_count(self):
        t = self.S["target"]
        return t if 0 < t <= 100 else 33

    def lit(self, n):
        S = self.S
        if S["target"] > 0:
            return min(n, int(S["count"] / S["target"] * n + 1e-9))
        m = S["count"] % 33
        return 33 if (S["count"] > 0 and m == 0) else m

    # ---- بناء الواجهة
    def build_ui(self):
        C = self.C
        Window.clearcolor = rgb(C["bg"])
        self.host.clear_widgets()
        root = BoxLayout(orientation="vertical", padding=(dp(16), dp(10), dp(16), dp(12)), spacing=dp(8),
                         size_hint=(1, 1))
        self.host.add_widget(root)

        top = BoxLayout(size_hint_y=None, height=dp(48))
        top.add_widget(MenuIcon(self, size_hint=(None, None), size=(dp(44), dp(44)), pos_hint={"center_y": .5},
                                on_release=lambda *_: self.open_settings()))
        top.add_widget(Widget())
        top.add_widget(lbl("مسبحتي", rgb(self.accent), 26, True, halign="right", size_hint_x=None, width=dp(140)))
        root.add_widget(top)

        self.chip_scroll = ScrollView(size_hint_y=None, height=dp(40), do_scroll_y=False, bar_width=0)
        self.chip_box = BoxLayout(size_hint_x=None, spacing=dp(8), padding=(0, dp(2)))
        self.chip_box.bind(minimum_width=self.chip_box.setter("width"))
        self.chip_scroll.add_widget(self.chip_box)
        root.add_widget(self.chip_scroll)

        self.dhikr_l = lbl("", rgb(C["fg"]), 30, True, size_hint_y=None, height=dp(56))
        root.add_widget(self.dhikr_l)

        self.ring = Ring(self)
        root.add_widget(self.ring)

        # الهدف
        gbox = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(100), padding=dp(10), spacing=dp(6))
        with gbox.canvas.before:
            Color(*rgb(C["surface"]))
            gr = RoundedRectangle(radius=[dp(16)])
            Color(*rgb(C["line"]))
            gl = Line(width=dp(1), rounded_rectangle=(0, 0, 1, 1, dp(16)))

        def upd(*_):
            gr.pos, gr.size = gbox.pos, gbox.size
            gl.rounded_rectangle = (gbox.x, gbox.y, gbox.width, gbox.height, dp(16))
        gbox.bind(pos=upd, size=upd)
        head = BoxLayout(size_hint_y=None, height=dp(22))
        self.goal_hint = lbl("", rgb(C["muted"]), 12, halign="left")
        head.add_widget(self.goal_hint)
        head.add_widget(lbl("الهدف", rgb(C["fg"]), 15, True, halign="right", size_hint_x=None, width=dp(70)))
        gbox.add_widget(head)
        grow = BoxLayout(spacing=dp(6))
        self.goal_in = TextInput(multiline=False, input_filter="int", hint_text=ar("رقم آخر"), halign="center",
                                 font_size=sp(16), size_hint_x=1.3, padding=(dp(6), dp(10)),
                                 background_normal="", background_active="", write_tab=False,
                                 background_color=rgb(C["bg"]), foreground_color=rgb(C["fg"]),
                                 hint_text_color=rgb(C["muted"]), cursor_color=rgb(self.accent))
        self.goal_in.bind(text=self.on_goal_text)
        grow.add_widget(self.goal_in)
        self.goal_btns = {}
        for n in reversed(GOAL_CHOICES):  # يمين←يسار: بدون، ٣٣، ٩٩، ١٠٠
            b = RB("", bg=rgb(C["surface"]), fg=rgb(C["fg"]), line=rgb(C["line"]), radius=20,
                   on_release=lambda *_, n=n: self.set_goal(n))
            self.goal_btns[n] = b
            grow.add_widget(b)
        gbox.add_widget(grow)
        root.add_widget(gbox)

        self.stats = BoxLayout(size_hint_y=None, height=dp(58))
        root.add_widget(self.stats)

        acts = BoxLayout(size_hint_y=None, height=dp(50), spacing=dp(12), padding=(dp(30), 0))
        self.reset_b = RB(ar("تصفير"), bg=(0, 0, 0, 0), fg=rgb("#E0645B"), line=rgb("#C0463E"),
                          on_release=lambda *_: self.reset())
        undo = RB(ar("تراجع"), bg=rgb(C["surface"]), fg=rgb(C["fg"]), line=rgb(C["line"]),
                  on_release=lambda *_: self.undo())
        acts.add_widget(undo)
        acts.add_widget(self.reset_b)
        root.add_widget(acts)

        self.toast_l = RB("", bg=rgb(C["fg"]), fg=rgb(C["bg"]), radius=20, size_hint=(None, None),
                          height=dp(40), opacity=0, font_size=sp(14))
        self.host.add_widget(self.toast_l)
        self.render()

    def render(self):
        S, C = self.S, self.C
        # الأذكار المحفوظة (الأول يمين)
        self.chip_box.clear_widgets()
        for p in reversed(S["presets"]):
            on = p == S["dhikr"]
            b = RB(ar(p), bg=rgb(self.accent) if on else (0, 0, 0, 0),
                   fg=rgb(C["on_accent"]) if on else rgb(C["muted"]),
                   line=rgb(self.accent) if on else rgb(C["line"]), radius=18, bold=on,
                   size_hint_x=None, font_size=sp(14),
                   on_release=lambda *_, p=p: self.pick_dhikr(p))
            b.texture_update()
            b.width = b.texture_size[0] + dp(28)
            self.chip_box.add_widget(b)
        Clock.schedule_once(lambda dt: setattr(self.chip_scroll, "scroll_x", 1), 0)
        self.dhikr_l.text = ar(S["dhikr"])
        self.ring.redraw()
        for n, b in self.goal_btns.items():
            on = n == S["target"]
            b.text = ar("بدون") if n == 0 else self.num(n)
            b._cb.rgba = rgb(self.accent) if on else rgb(C["surface"])
            b.color = rgb(C["on_accent"]) if on else rgb(C["fg"])
            b._cl.rgba = rgb(self.accent) if on else rgb(C["line"])
        custom = S["target"] > 0 and S["target"] not in GOAL_CHOICES
        if not self.goal_in.focus:
            self.goal_in.unbind(text=self.on_goal_text)
            self.goal_in.text = str(S["target"]) if custom else ""
            self.goal_in.bind(text=self.on_goal_text)
        self.goal_hint.text = ar("يُنبَّه عند الوصول" if S["target"] > 0 else "بدون هدف: يعدّ بلا حد")
        # الإحصاءات (الجولات يميناً)
        self.stats.clear_widgets()
        items = [("total", "الإجمالي", S["total"])]
        if S["target"] > 0:
            items = [("total", "الإجمالي", S["total"]), ("left", "المتبقي", max(S["target"] - S["count"], 0)),
                     ("rounds", "الجولات", S["rounds"])]
        for _, title, v in items:
            box = BoxLayout(orientation="vertical")
            box.add_widget(lbl(self.num(v), rgb(C["fg"]), 22, True))
            box.add_widget(lbl(title, rgb(C["muted"]), 12, size_hint_y=None, height=dp(18)))
            self.stats.add_widget(box)

    def toast(self, msg):
        t = self.toast_l
        t.text = ar(msg)
        t.texture_update()
        t.width = t.texture_size[0] + dp(36)
        t.pos = ((Window.width - t.width) / 2, dp(150))
        t.opacity = 1
        Clock.unschedule(self._hide_toast)
        Clock.schedule_once(self._hide_toast, 1.8)

    def _hide_toast(self, dt):
        self.toast_l.opacity = 0

    # ---- العد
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
        if has and S["count"] >= S["target"]:
            S["rounds"] += 1
            if S["goal_on"]:
                self.sfx.play(S["goal_type"], S["volume"])
            if S["vibrate"]:
                vibrate(250)
            self.flash = True
            Clock.schedule_once(self._end_flash, .7)
            self.toast("أتممت " + self.num(S["target"]))
            if S["auto_loop"]:
                self.locked = True
                Clock.schedule_once(self._new_round, .7)
        else:
            if S["tap_on"]:
                self.sfx.play(S["tap_type"], S["volume"])
            if S["vibrate"]:
                vibrate(15)
        self.save()
        self.render()

    def _end_flash(self, dt):
        self.flash = False
        self.ring.redraw()

    def _new_round(self, dt):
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
        C = self.C
        if self.reset_ev:
            self.reset_ev.cancel()
            self.reset_ev = None
            self._disarm()
            self.S["count"] = 0
            self.locked = False
            self.save()
            self.render()
            return
        self.reset_b.text = ar("اضغط مرة ثانية للتأكيد")
        self.reset_b._cb.rgba = rgb("#C0463E")
        self.reset_b.color = (1, 1, 1, 1)
        self.reset_ev = Clock.schedule_once(lambda dt: (setattr(self, "reset_ev", None), self._disarm()), 3)

    def _disarm(self):
        self.reset_b.text = ar("تصفير")
        self.reset_b._cb.rgba = (0, 0, 0, 0)
        self.reset_b.color = rgb("#E0645B")

    def pick_dhikr(self, p):
        self.S["dhikr"] = p
        self.S["count"] = 0
        self.save()
        self.render()

    def set_goal(self, n):
        S = self.S
        S["target"] = n
        if n > 0 and S["count"] >= n:
            S["count"] %= n
        self.goal_in.focus = False
        self.save()
        self.render()

    def on_goal_text(self, inst, text):
        try:
            n = int(text)
        except ValueError:
            n = 0
        S = self.S
        S["target"] = min(max(n, 0), 100000)
        if S["target"] > 0 and S["count"] >= S["target"]:
            S["count"] %= S["target"]
        self.save()
        self.render()

    # ---- الإعدادات
    def open_settings(self):
        S, C = self.S, self.C
        mv = ModalView(size_hint=(.96, .92), auto_dismiss=True, background="", background_color=(0, 0, 0, .55))
        self.settings = mv
        mv.bind(on_dismiss=lambda *_: setattr(self, "settings", None))
        panel = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        with panel.canvas.before:
            Color(*rgb(C["bg"]))
            pr = RoundedRectangle(radius=[dp(22)])
        panel.bind(pos=lambda w, v: setattr(pr, "pos", v), size=lambda w, v: setattr(pr, "size", v))
        mv.add_widget(panel)

        head = BoxLayout(size_hint_y=None, height=dp(46))
        head.add_widget(RB(ar("تم"), bg=rgb(self.accent), fg=rgb(C["on_accent"]), bold=True, size_hint_x=None,
                           width=dp(80), on_release=lambda *_: mv.dismiss()))
        head.add_widget(Widget())
        head.add_widget(lbl("الإعدادات", rgb(C["fg"]), 20, True, halign="right", size_hint_x=None, width=dp(140)))
        panel.add_widget(head)

        sv = ScrollView(bar_width=dp(3))
        col = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(6), padding=(0, 0, 0, dp(20)))
        col.bind(minimum_height=col.setter("height"))
        sv.add_widget(col)
        panel.add_widget(sv)

        def section(title):
            col.add_widget(lbl(title, rgb(C["muted"]), 13, halign="right", size_hint_y=None, height=dp(30)))

        def row(label, control, h=52):
            r = BoxLayout(size_hint_y=None, height=dp(h), padding=(dp(12), 0), spacing=dp(8))
            with r.canvas.before:
                Color(*rgb(C["surface"]))
                rr = RoundedRectangle(radius=[dp(12)])
            r.bind(pos=lambda w, v: setattr(rr, "pos", v), size=lambda w, v: setattr(rr, "size", v))
            r.add_widget(control)
            r.add_widget(lbl(label, rgb(C["fg"]), 15, halign="right"))
            col.add_widget(r)

        def switch(label, key, after=None):
            sw = Toggle(self, active=S[key], pos_hint={"center_y": .5})

            def chg(inst, v):
                S[key] = v
                self.save()
                self.render()
                if after:
                    after()
            sw.bind(active=chg)
            row(label, sw)

        def chooser(label, key, mapping):
            rev = {ar(v): k for k, v in mapping.items()}
            sp_ = Spinner(text=ar(mapping[S[key]]), values=[ar(v) for v in mapping.values()], size_hint_x=None,
                          width=dp(150), background_normal="", background_color=rgb(C["bg"]),
                          color=rgb(C["fg"]), font_size=sp(14))

            def chg(inst, v):
                S[key] = rev[v]
                self.save()
                self.sfx.play(S[key], S["volume"])
            sp_.bind(text=chg)
            row(label, sp_)

        section("الذكر")
        di = TextInput(text=S["dhikr"], multiline=False, halign="right", font_size=sp(16),
                       padding=(dp(8), dp(10)), background_normal="", background_active="",
                       background_color=rgb(C["bg"]), foreground_color=rgb(C["fg"]),
                       cursor_color=rgb(self.accent), size_hint_y=None, height=dp(42))
        preview = lbl(S["dhikr"], rgb(self.accent), 22, True, size_hint_y=None, height=dp(34))

        def dchg(inst, v):
            S["dhikr"] = v.strip() or DEFAULTS["dhikr"]
            preview.text = ar(S["dhikr"])
            self.save()
            self.render()
        di.bind(text=dchg)
        dbox = BoxLayout(orientation="vertical", spacing=dp(2), padding=(0, dp(6)), size_hint_x=1.8)
        dbox.add_widget(di)
        dbox.add_widget(preview)
        row("نص الذكر", dbox, h=104)

        plist = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(4))
        plist.bind(minimum_height=plist.setter("height"))

        def fill():
            plist.clear_widgets()
            for i, p in enumerate(S["presets"]):
                r = BoxLayout(size_hint_y=None, height=dp(40), padding=(dp(12), 0))
                r.add_widget(RB(ar("حذف"), bg=(0, 0, 0, 0), fg=rgb("#E0645B"), size_hint_x=None, width=dp(60),
                                font_size=sp(13), on_release=lambda *_, i=i: (S["presets"].pop(i), self.save(),
                                                                              fill(), self.render())))
                r.add_widget(lbl(p, rgb(C["fg"]), 14, halign="right"))
                plist.add_widget(r)
        fill()
        col.add_widget(lbl("الأذكار المحفوظة، وتظهر أعلى الشاشة", rgb(C["muted"]), 12, halign="right",
                           size_hint_y=None, height=dp(26)))
        col.add_widget(plist)

        def add_preset():
            if S["dhikr"] not in S["presets"]:
                S["presets"].append(S["dhikr"])
                self.save()
                fill()
                self.render()
        col.add_widget(RB(ar("حفظ الذكر الحالي في القائمة"), bg=rgb(C["surface"]), fg=rgb(C["fg"]),
                          line=rgb(C["line"]), size_hint_y=None, height=dp(44),
                          on_release=lambda *_: add_preset()))

        section("الأصوات")
        switch("صوت عند كل ضغطة", "tap_on")
        chooser("نوع صوت الضغطة", "tap_type", TAP_SOUNDS)
        switch("صوت عند الوصول للهدف", "goal_on")
        chooser("نوع صوت الهدف", "goal_type", GOAL_SOUNDS)
        vol = Slider(min=0, max=100, value=S["volume"] * 100, step=5, size_hint_x=1.5, cursor_size=(dp(24), dp(24)),
                     value_track=True, value_track_color=rgb(self.accent), value_track_width=dp(3))
        vol.bind(value=lambda i, v: S.__setitem__("volume", v / 100))
        vol.bind(on_touch_up=lambda i, t: (self.save(), self.sfx.play(S["tap_type"], S["volume"]))
                 if i.collide_point(*t.pos) else None)
        row("مستوى الصوت", vol)

        section("السلوك")
        switch("اهتزاز", "vibrate")
        switch("جولة جديدة تلقائياً عند الوصول للهدف", "auto_loop")

        section("المظهر")
        seg = BoxLayout(size_hint_x=None, width=dp(170), spacing=dp(6), padding=(0, dp(8)))
        for val, txt in (("dark", "داكن"), ("light", "فاتح")):
            on = S["theme"] == val
            seg.add_widget(RB(ar(txt), bg=rgb(self.accent) if on else rgb(C["bg"]),
                              fg=rgb(C["on_accent"]) if on else rgb(C["fg"]), radius=10, font_size=sp(14),
                              on_release=lambda *_, v=val: self.change(theme=v)))
        row("الوضع", seg)
        sws = BoxLayout(size_hint_x=None, width=dp(200), spacing=dp(6), padding=(0, dp(10)))
        for name, (l, d) in ACCENTS.items():
            colr = d if S["theme"] == "dark" else l
            sel = name == S["accent"]
            sws.add_widget(RB("", bg=rgb(colr), line=rgb(C["fg"]) if sel else (0, 0, 0, 0), lw=3, radius=16,
                              on_release=lambda *_, n=name: self.change(accent=n)))
        row("لون الحبات", sws)
        switch("أرقام عربية (٠١٢)", "ar_digits")

        section("البيانات")

        def clear():
            S["count"] = S["rounds"] = S["total"] = 0
            self.save()
            self.render()
            self.toast("تم المسح")
        col.add_widget(RB(ar("مسح الإجمالي والجولات"), bg=(0, 0, 0, 0), fg=rgb("#E0645B"), line=rgb("#C0463E"),
                          size_hint_y=None, height=dp(46), on_release=lambda *_: clear()))
        mv.open()

    def change(self, **kw):
        self.S.update(kw)
        self.save()
        if self.settings:
            self.settings.dismiss()
        self.build_ui()
        Clock.schedule_once(lambda dt: self.open_settings(), .15)


if __name__ == "__main__":
    Tasbih().run()
