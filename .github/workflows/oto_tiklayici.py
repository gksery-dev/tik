#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Oto Tıklayıcı - Windows ve macOS için otomatik fare tıklayıcı.

Özellikler:
  - Tıklama aralığı (saat / dakika / saniye / milisaniye) + rastgele sapma
  - Tıklama sayısı ve toplam süre sınırı
  - Sol / sağ / orta tuş, tek veya çift tıklama
  - Mevcut imleç konumunda veya sabit (X, Y) koordinatında tıklama
  - Başlat / durdur için genel (global) kısayol tuşları
  - Seçilen tuşu basılı tutma (tuşa basınca tutar, tekrar basınca bırakır)
  - Tüm işlemleri tek tuşla aç/kapat (Seçenekler menüsünden atanır)
  - Açılır kapanır ayar kenar çubuğu, boyutlandırılabilir pencere
  - Çalışan işlemler için yeşil, çalışmayanlar için kırmızı ışık
  - Ayarlar otomatik kaydedilir
"""

import json
import os
import platform
import queue
import random
import re
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from pynput import keyboard, mouse

from version import VERSION

# pynput 1.8.2 macOS dinleyicisi _run içinde giriş kaynağına erişir.
# Bu dinleyicide karakter çeviri bağlamı kullanılmadığından temel
# olay döngüsünü doğrudan başlatıyoruz. Controller ana iş parçacığında kurulur.
if platform.system() == "Darwin":
    class MacKeyboardListener(keyboard.Listener):
        def _run(self):
            return super(keyboard.Listener, self)._run()
else:
    MacKeyboardListener = keyboard.Listener


APP_NAME = "Oto Tıklayıcı v%s" % VERSION
SYSTEM = platform.system()  # "Windows", "Darwin" (macOS), "Linux"

GREEN = "#2da44e"
RED = "#d1242f"

# Windows'ta yüksek DPI ekranlarda koordinatların doğru olması için
if SYSTEM == "Windows":
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


# --------------------------------------------------------------------------
# Ayarlar
# --------------------------------------------------------------------------
DEFAULTS = {
    "hours": 0,
    "minutes": 0,
    "seconds": 0,
    "millis": 100,
    "jitter_ms": 0,
    "start_delay": 2,
    "button": "left",  # left / right / middle
    "click_type": "single",  # single / double
    "max_clicks": 0,  # 0 = sınırsız
    "max_duration": 0,  # saniye, 0 = sınırsız
    "location": "current",  # current / fixed
    "x": 500,
    "y": 500,
    "stop_on_move": False,
    "start_key": "Key.f6",
    "stop_key": "Key.f7",
    "hold_enabled": False,
    "hold_key": "w",
    "hold_repeat": True,
    "master_key": "Key.f8",  # tüm işlemleri aç/kapat ("" = atanmamış)
    "always_on_top": True,
    "sidebar_open": True,
    "win_size": "",  # örn. "720x480"
}


def config_path():
    if SYSTEM == "Windows":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
    elif SYSTEM == "Darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.path.expanduser("~/.config")
    folder = os.path.join(base, "OtoTiklayici")
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        pass
    return os.path.join(folder, "ayarlar.json")


def load_settings():
    cfg = dict(DEFAULTS)
    try:
        with open(config_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        for k in DEFAULTS:
            if k in data:
                cfg[k] = data[k]
    except Exception:
        pass
    return cfg


def save_settings(cfg):
    try:
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# --------------------------------------------------------------------------
# Tuş yardımcıları
# --------------------------------------------------------------------------
def key_to_str(key):
    if isinstance(key, str):
        return key
    if isinstance(key, keyboard.KeyCode):
        if key.char:
            return key.char.lower()
        return "vk:%s" % key.vk
    return str(key)  # örn. "Key.f6"


def key_label(s):
    if not s:
        return "Yok"
    if s.startswith("Key."):
        return s[4:].upper()
    if s.startswith("vk:"):
        return "TUŞ " + s[3:]
    return s.upper()


def str_to_key(s):
    """key_to_str ile üretilen metni tekrar pynput tuşuna çevirir."""
    if s.startswith("Key."):
        return getattr(keyboard.Key, s[4:])
    if s.startswith("vk:"):
        return keyboard.KeyCode.from_vk(int(s[3:]))
    return keyboard.KeyCode.from_char(s)


def mac_accessibility_trusted():
    """macOS'ta Erişilebilirlik izni verilmiş mi?"""
    try:
        import ctypes
        import ctypes.util

        lib = ctypes.cdll.LoadLibrary(ctypes.util.find_library("ApplicationServices"))
        lib.AXIsProcessTrusted.restype = ctypes.c_bool
        return bool(lib.AXIsProcessTrusted())
    except Exception:
        return True


def mac_event_posting_granted():
    """macOS olay gönderme iznini denetler."""
    if SYSTEM != "Darwin":
        return True
    try:
        import ctypes
        import ctypes.util
        path = ctypes.util.find_library("CoreGraphics")
        if path:
            lib = ctypes.CDLL(path)
            fn = lib.CGPreflightPostEventAccess
            fn.argtypes = []
            fn.restype = ctypes.c_bool
            return bool(fn())
    except (OSError, AttributeError):
        pass
    return mac_accessibility_trusted()


def mac_input_monitoring_granted():
    """macOS'ta Girdi İzleme izni geçerli mi? Belirlenemezse True döner."""
    try:
        import ctypes
        import ctypes.util

        for name in ("ApplicationServices", "CoreGraphics"):
            path = ctypes.util.find_library(name)
            if not path:
                continue
            try:
                fn = ctypes.cdll.LoadLibrary(path).CGPreflightListenEventAccess
            except AttributeError:
                continue
            fn.restype = ctypes.c_bool
            fn.argtypes = []
            return bool(fn())
    except Exception:
        pass
    return True


# --------------------------------------------------------------------------
# Tıklama motoru
# --------------------------------------------------------------------------
class Clicker:
    BUTTONS = {
        "left": mouse.Button.left,
        "right": mouse.Button.right,
        "middle": mouse.Button.middle,
    }

    def __init__(self):
        self.mouse = mouse.Controller()
        self.stop_event = threading.Event()
        self.thread = None
        self.running = False
        self.clicks = 0
        self.message = "Hazır"

    def start(self, cfg):
        if self.running:
            return
        self.stop_event.clear()
        self.clicks = 0
        self.running = True
        self.message = "Başlıyor..."
        self.thread = threading.Thread(target=self._run, args=(cfg,), daemon=True)
        self.thread.start()

    def stop(self, reason="Durduruldu"):
        if self.running:
            self.message = reason
            self.stop_event.set()

    def _run(self, cfg):
        try:
            button = self.BUTTONS[cfg["button"]]
            per_action = 2 if cfg["click_type"] == "double" else 1
            interval = cfg["interval_ms"] / 1000.0
            jitter = cfg["jitter_ms"] / 1000.0
            max_clicks = cfg["max_clicks"]
            max_duration = cfg["max_duration"]
            fixed = cfg["location"] == "fixed"
            target = (cfg["x"], cfg["y"])
            stop_on_move = fixed and cfg["stop_on_move"]

            if cfg["start_delay"] > 0:
                self.message = "Başlamadan önce bekleniyor..."
                if self.stop_event.wait(cfg["start_delay"]):
                    return

            self.message = "Çalışıyor"
            t0 = time.perf_counter()
            last_pos = None

            while not self.stop_event.is_set():
                if max_clicks and self.clicks >= max_clicks:
                    self.message = "Tıklama sayısına ulaşıldı"
                    break
                elapsed = time.perf_counter() - t0
                if max_duration and elapsed >= max_duration:
                    self.message = "Süre doldu"
                    break

                if fixed:
                    if stop_on_move and last_pos is not None:
                        cx, cy = self.mouse.position
                        if abs(cx - last_pos[0]) > 10 or abs(cy - last_pos[1]) > 10:
                            self.message = "Fare hareket ettirildi, durduruldu"
                            break
                    self.mouse.position = target

                self.mouse.click(button, per_action)
                self.clicks += 1

                if fixed:
                    last_pos = self.mouse.position

                wait = interval
                if jitter:
                    wait += random.uniform(-jitter, jitter)
                wait = max(0.001, wait)
                if max_duration:
                    remaining = max_duration - (time.perf_counter() - t0)
                    wait = min(wait, max(0.0, remaining))
                if self.stop_event.wait(wait):
                    break
        except Exception as e:  # noqa: BLE001
            self.message = "Hata: %s" % e
        finally:
            self.running = False


# --------------------------------------------------------------------------
# Arayüz
# --------------------------------------------------------------------------
BUTTON_LABELS = {"Sol tuş": "left", "Sağ tuş": "right", "Orta tuş": "middle"}
TYPE_LABELS = {"Tek tıklama": "single", "Çift tıklama": "double"}


def reverse(d, value):
    for k, v in d.items():
        if v == value:
            return k
    return next(iter(d))


class App:
    def __init__(self, root):
        self.root = root
        root.title(APP_NAME)
        root.resizable(True, True)

        self.cfg = load_settings()
        self.clicker = Clicker()
        self.q = queue.Queue()
        self.capturing = None
        self.pressed = set()
        self.start_key = self.cfg["start_key"]
        self.stop_key = self.cfg["stop_key"]
        self.master_key = self.cfg["master_key"]
        self.master_dlg = None
        self.master_lbl = None
        self.master_btn = None
        self.sidebar_open = True

        # Tuşu basılı tutma özelliği
        self.kb = keyboard.Controller()
        self.hold_enabled = bool(self.cfg["hold_enabled"])
        self.hold_repeat = bool(self.cfg["hold_repeat"])
        self.hold_key = self.cfg["hold_key"]
        self.hold_active = False  # tutma modu açık mı
        self.hold_skip_release = False  # tetikleyen basışın bırakılışını atla
        self.hold_block_until = 0.0  # bırakmadan hemen sonra gelen yankıları yoksay
        self.hold_stop = None  # tuş çıkışı başladıysa durdurma olayı
        self.hold_lock = threading.Lock()
        self.press_lock = threading.Lock()

        self.v_topmost = tk.BooleanVar(value=bool(self.cfg["always_on_top"]))
        self.v_sidebar = tk.BooleanVar(value=True)
        self.apply_topmost()

        self.build_ui()

        # kenar çubuğu ve pencere boyutu
        if not self.cfg["sidebar_open"]:
            self.set_sidebar(False, adjust=False)
        self.update_minsize()
        size = str(self.cfg.get("win_size") or "")
        if re.fullmatch(r"\d{3,4}x\d{3,4}", size):
            root.geometry(size)

        # Genel kısayollar pencere odağından bağımsız çalışır.
        self.listener = MacKeyboardListener(
            on_press=self.on_press, on_release=self.on_release
        )
        self.listener.daemon = True
        self.listener.start()

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.poll()

        if SYSTEM == "Darwin" and not (
            mac_accessibility_trusted() and mac_input_monitoring_granted()
        ):
            root.after(600, self.mac_warning)

    # ---- menü ----
    def build_menu(self):
        menubar = tk.Menu(self.root)
        opt = tk.Menu(menubar, tearoff=False)
        opt.add_checkbutton(
            label="Her zaman üstte",
            variable=self.v_topmost,
            command=self.apply_topmost,
        )
        opt.add_checkbutton(
            label="Ayarlar paneli (kenar çubuğu)",
            variable=self.v_sidebar,
            command=lambda: self.set_sidebar(self.v_sidebar.get()),
        )
        opt.add_separator()
        opt.add_command(
            label="Hepsini durdurma tuşunu ata...", command=lambda: self.root.after_idle(self.open_master_dialog)
        )
        menubar.add_cascade(label="Seçenekler", menu=opt)
        self.root.config(menu=menubar)

    def apply_topmost(self):
        value = bool(self.v_topmost.get())
        for w in (self.root, self.master_dlg):
            if w is not None:
                try:
                    w.attributes("-topmost", value)
                except tk.TclError:
                    pass

    # ---- arayüz kurulumu ----
    def build_ui(self):
        pad = {"padx": 6, "pady": 4}
        self.build_menu()

        main = ttk.Frame(self.root, padding=6)
        main.grid(row=0, column=0, sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main.columnconfigure(1, weight=1)
        main.rowconfigure(0, weight=1)

        self.sidebar = ttk.Frame(main)
        self.sidebar.grid(row=0, column=0, sticky="ns", padx=(0, 6))
        content = ttk.Frame(main)
        content.grid(row=0, column=1, sticky="nsew")
        content.columnconfigure(0, weight=1)

        def sv(name):
            return tk.StringVar(value=str(self.cfg[name]))

        self.v_hours = sv("hours")
        self.v_minutes = sv("minutes")
        self.v_seconds = sv("seconds")
        self.v_millis = sv("millis")
        self.v_jitter = sv("jitter_ms")
        self.v_delay = sv("start_delay")
        self.v_max_clicks = sv("max_clicks")
        self.v_max_duration = sv("max_duration")
        self.v_x = sv("x")
        self.v_y = sv("y")
        self.v_button = tk.StringVar(value=reverse(BUTTON_LABELS, self.cfg["button"]))
        self.v_type = tk.StringVar(value=reverse(TYPE_LABELS, self.cfg["click_type"]))
        self.v_location = tk.StringVar(value=self.cfg["location"])
        self.v_stop_on_move = tk.BooleanVar(value=False)
        self.v_hold = tk.BooleanVar(value=self.hold_enabled)
        self.v_hold_repeat = tk.BooleanVar(value=self.hold_repeat)

        def spin(parent, var, to=999999, width=7):
            return ttk.Spinbox(parent, from_=0, to=to, width=width, textvariable=var)

        # ================= KENAR ÇUBUĞU =================
        side = self.sidebar

        # Zamanlama
        f = ttk.LabelFrame(side, text="Tıklama aralığı")
        f.grid(row=0, column=0, sticky="ew", **pad)
        for i, (txt, var, to) in enumerate(
            [
                ("Saat", self.v_hours, 99),
                ("Dakika", self.v_minutes, 999),
                ("Saniye", self.v_seconds, 9999),
                ("Milisaniye", self.v_millis, 999999),
            ]
        ):
            ttk.Label(f, text=txt).grid(row=0, column=i, padx=4)
            spin(f, var, to, 6).grid(row=1, column=i, padx=4, pady=(0, 6))
        ttk.Label(f, text="Rastgele sapma (± ms)").grid(
            row=2, column=0, columnspan=3, sticky="w", padx=4
        )
        spin(f, self.v_jitter, 999999, 6).grid(row=2, column=3, pady=2)
        ttk.Label(f, text="Başlamadan önce bekle (sn)").grid(
            row=3, column=0, columnspan=3, sticky="w", padx=4
        )
        spin(f, self.v_delay, 3600, 6).grid(row=3, column=3, pady=(2, 6))

        # Tıklama ayarları
        f = ttk.LabelFrame(side, text="Tıklama ayarları")
        f.grid(row=1, column=0, sticky="ew", **pad)
        ttk.Label(f, text="Fare tuşu").grid(row=0, column=0, sticky="w", padx=6, pady=3)
        ttk.Combobox(
            f,
            textvariable=self.v_button,
            values=list(BUTTON_LABELS),
            state="readonly",
            width=13,
        ).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Label(f, text="Tür").grid(row=1, column=0, sticky="w", padx=6, pady=3)
        ttk.Combobox(
            f,
            textvariable=self.v_type,
            values=list(TYPE_LABELS),
            state="readonly",
            width=13,
        ).grid(row=1, column=1, sticky="w", padx=6)
        ttk.Label(f, text="Tıklama sayısı (0 = sınırsız)").grid(
            row=2, column=0, sticky="w", padx=6, pady=3
        )
        spin(f, self.v_max_clicks, 99999999, 9).grid(row=2, column=1, sticky="w", padx=6)
        ttk.Label(f, text="Toplam süre, sn (0 = sınırsız)").grid(
            row=3, column=0, sticky="w", padx=6, pady=(3, 6)
        )
        spin(f, self.v_max_duration, 99999999, 9).grid(
            row=3, column=1, sticky="w", padx=6, pady=(3, 6)
        )

        # Konum
        f = ttk.LabelFrame(side, text="Tıklanacak yer")
        f.grid(row=2, column=0, sticky="ew", **pad)
        ttk.Radiobutton(
            f,
            text="Fare imlecinin bulunduğu yer",
            variable=self.v_location,
            value="current",
        ).grid(row=0, column=0, columnspan=5, sticky="w", padx=6, pady=(4, 0))
        ttk.Radiobutton(
            f, text="Sabit konum:", variable=self.v_location, value="fixed"
        ).grid(row=1, column=0, sticky="w", padx=6)
        ttk.Label(f, text="X").grid(row=1, column=1)
        ttk.Entry(f, textvariable=self.v_x, width=6).grid(row=1, column=2)
        ttk.Label(f, text="Y").grid(row=1, column=3)
        ttk.Entry(f, textvariable=self.v_y, width=6).grid(row=1, column=4, padx=(0, 6))
        self.pick_btn = ttk.Button(f, text="Konumu seç", command=self.pick_position)
        self.pick_btn.grid(row=2, column=0, sticky="w", padx=6, pady=4)
        self.pos_label = ttk.Label(f, text="Fare: -, -")
        self.pos_label.grid(row=2, column=1, columnspan=4, sticky="w")
        ttk.Checkbutton(
            f,
            text="Fare oynatılırsa durdur (güvenlik)",
            variable=self.v_stop_on_move, state="disabled",
        ).grid(row=3, column=0, columnspan=5, sticky="w", padx=6, pady=(0, 6))

        # ================= ANA İÇERİK =================
        self.sidebar_btn = ttk.Button(
            content, command=lambda: self.set_sidebar(not self.sidebar_open)
        )
        self.sidebar_btn.grid(row=0, column=0, sticky="w", **pad)
        self.sidebar_btn.config(text="◀ Ayarlar panelini gizle")

        # İşlemler + durum ışıkları
        f = ttk.LabelFrame(content, text="İşlemler")
        f.grid(row=1, column=0, sticky="ew", **pad)
        f.columnconfigure(1, weight=1)
        self.led_click = ttk.Label(f, text="●", font=("TkDefaultFont", 14))
        self.led_click.grid(row=0, column=0, padx=(8, 4))
        self.click_status = ttk.Label(f, text="Otomatik tıklama: Hazır")
        self.click_status.grid(row=0, column=1, sticky="w")
        self.count_lbl = ttk.Label(f, text="Tıklama: 0", foreground="#666")
        self.count_lbl.grid(row=1, column=1, sticky="w")
        self.led_hold = ttk.Label(f, text="●", font=("TkDefaultFont", 14))
        self.led_hold.grid(row=2, column=0, padx=(8, 4))
        self.hold_status = ttk.Label(f, text="Tuşu basılı tut: Kapalı")
        self.hold_status.grid(row=2, column=1, sticky="w")
        btns = ttk.Frame(f)
        btns.grid(row=3, column=0, columnspan=2, sticky="w", padx=6, pady=(6, 6))
        self.go_btn = ttk.Button(btns, text="Başlat", width=12, command=self.start_from_ui)
        self.go_btn.grid(row=0, column=0, padx=(0, 6))
        self.halt_btn = ttk.Button(
            btns, text="Durdur", width=12, command=lambda: self.clicker.stop("Durduruldu")
        )
        self.halt_btn.grid(row=0, column=1)
        self.set_led(self.led_click, False)
        self.set_led(self.led_hold, False)

        # Kısayollar
        f = ttk.LabelFrame(content, text="Kısayol tuşları")
        f.grid(row=2, column=0, sticky="ew", **pad)
        ttk.Label(f, text="Başlat:").grid(row=0, column=0, sticky="w", padx=6, pady=4)
        self.start_lbl = ttk.Label(f, text=key_label(self.start_key), width=8)
        self.start_lbl.grid(row=0, column=1)
        self.start_btn_key = ttk.Button(
            f, text="Değiştir", command=lambda: self.begin_capture("start")
        )
        self.start_btn_key.grid(row=0, column=2, padx=6)
        ttk.Label(f, text="Durdur:").grid(row=1, column=0, sticky="w", padx=6, pady=(0, 6))
        self.stop_lbl = ttk.Label(f, text=key_label(self.stop_key), width=8)
        self.stop_lbl.grid(row=1, column=1)
        self.stop_btn_key = ttk.Button(
            f, text="Değiştir", command=lambda: self.begin_capture("stop")
        )
        self.stop_btn_key.grid(row=1, column=2, padx=6, pady=(0, 6))
        hint = "Başlat ve durdur aynı tuşsa o tuş aç/kapa gibi çalışır."
        if SYSTEM == "Darwin":
            hint += " Mac'te F tuşları için Fn ile birlikte basmanız gerekebilir."
        ttk.Label(f, text=hint, foreground="#666", wraplength=260, justify="left").grid(
            row=2, column=0, columnspan=3, sticky="w", padx=6, pady=(0, 6)
        )

        # Tuşu basılı tut
        f = ttk.LabelFrame(content, text="Tuşu basılı tut")
        f.grid(row=3, column=0, sticky="ew", **pad)
        ttk.Checkbutton(
            f,
            text="Etkin: seçili tuşa basınca tutar, tekrar basınca bırakır",
            variable=self.v_hold,
            command=self.on_hold_toggle,
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=6, pady=(4, 0))
        ttk.Label(f, text="Tuş:").grid(row=1, column=0, sticky="w", padx=6, pady=4)
        self.hold_lbl = ttk.Label(f, text=key_label(self.hold_key), width=8)
        self.hold_lbl.grid(row=1, column=1)
        self.hold_btn_key = ttk.Button(
            f, text="Değiştir", command=lambda: self.begin_capture("hold")
        )
        self.hold_btn_key.grid(row=1, column=2, padx=6)
        ttk.Checkbutton(
            f,
            text="Tuş tekrarı gönder (yazı kutularında basılı tutmak için)",
            variable=self.v_hold_repeat,
            command=self.on_hold_repeat_toggle,
        ).grid(row=2, column=0, columnspan=3, sticky="w", padx=6)
        ttk.Button(f, text="Şimdi bırak", command=self.release_hold).grid(
            row=3, column=0, columnspan=2, sticky="w", padx=6, pady=4
        )
        ttk.Label(
            f,
            text="Etkinken bu tuş normal yazmak için kullanılamaz. Bırakma, tuşu "
            "ikinci kez bıraktığın anda olur. Oyunlarda tuş tekrarı sorun "
            "çıkarırsa kapat.",
            foreground="#666",
            wraplength=260,
            justify="left",
        ).grid(row=4, column=0, columnspan=3, sticky="w", padx=6, pady=(0, 6))

    # ---- kenar çubuğu ----
    def update_minsize(self):
        self.root.update_idletasks()
        self.root.minsize(self.root.winfo_reqwidth(), self.root.winfo_reqheight())

    def set_sidebar(self, open_, adjust=True):
        open_ = bool(open_)
        if adjust and open_ == self.sidebar_open:
            return
        self.root.update_idletasks()
        width = self.root.winfo_width()
        if open_:
            self.sidebar.grid()
            self.root.update_idletasks()
            new_width = width + self.sidebar.winfo_reqwidth() + 6
        else:
            new_width = width - (self.sidebar.winfo_width() + 6)
            self.sidebar.grid_remove()
        self.sidebar_open = open_
        self.v_sidebar.set(open_)
        self.sidebar_btn.config(
            text="◀ Ayarlar panelini gizle" if open_ else "▶ Ayarlar panelini göster"
        )
        self.update_minsize()
        if adjust:
            new_width = max(new_width, self.root.winfo_reqwidth())
            self.root.geometry("%dx%d" % (new_width, self.root.winfo_height()))

    # ---- ışıklar ----
    @staticmethod
    def set_led(label, on):
        label.config(foreground=GREEN if on else RED)

    # ---- ayarları topla ----
    @staticmethod
    def to_int(var, name, minimum=0):
        try:
            value = int(float(var.get().strip().replace(",", ".")))
        except ValueError:
            raise ValueError("%s için geçerli bir sayı girin." % name)
        if value < minimum:
            raise ValueError("%s en az %d olmalı." % (name, minimum))
        return value

    def ui_state(self):
        return {
            "start_key": self.start_key,
            "stop_key": self.stop_key,
            "master_key": self.master_key,
            "hold_enabled": self.hold_enabled,
            "hold_key": self.hold_key,
            "hold_repeat": self.hold_repeat,
            "always_on_top": bool(self.v_topmost.get()),
            "sidebar_open": self.sidebar_open,
            "win_size": "%dx%d" % (self.root.winfo_width(), self.root.winfo_height()),
        }

    def collect(self):
        h = self.to_int(self.v_hours, "Saat")
        m = self.to_int(self.v_minutes, "Dakika")
        s = self.to_int(self.v_seconds, "Saniye")
        ms = self.to_int(self.v_millis, "Milisaniye")
        interval_ms = h * 3600000 + m * 60000 + s * 1000 + ms
        if interval_ms < 1:
            raise ValueError("Tıklama aralığı en az 1 milisaniye olmalı.")
        data = {
            "hours": h,
            "minutes": m,
            "seconds": s,
            "millis": ms,
            "interval_ms": interval_ms,
            "jitter_ms": self.to_int(self.v_jitter, "Rastgele sapma"),
            "start_delay": self.to_int(self.v_delay, "Başlangıç beklemesi"),
            "button": BUTTON_LABELS[self.v_button.get()],
            "click_type": TYPE_LABELS[self.v_type.get()],
            "max_clicks": self.to_int(self.v_max_clicks, "Tıklama sayısı"),
            "max_duration": self.to_int(self.v_max_duration, "Toplam süre"),
            "location": self.v_location.get(),
            "x": self.to_int(self.v_x, "X", minimum=-100000),
            "y": self.to_int(self.v_y, "Y", minimum=-100000),
            "stop_on_move": False,
        }
        data.update(self.ui_state())
        return data

    def persist(self, data):
        to_save = {k: data[k] for k in DEFAULTS if k in data}
        save_settings(to_save)

    # ---- başlat / durdur ----
    def start_from_ui(self):
        self.do_start(show_dialog=True)

    def can_send_input(self):
        if mac_event_posting_granted():
            return True
        messagebox.showwarning(
            APP_NAME,
            "macOS tıklama ve tuş gönderme izni vermiyor.\n\n"
            "Sistem Ayarları > Gizlilik ve Güvenlik > Erişilebilirlik bölümünde "
            "bu uygulamaya izin verin. Ardından uygulamayı kapatıp yeniden açın.",
            parent=self.root,
        )
        return False

    def do_start(self, show_dialog=False):
        if self.clicker.running or not self.can_send_input():
            return
        try:
            data = self.collect()
        except ValueError as e:
            if show_dialog:
                messagebox.showerror(APP_NAME, str(e))
            else:
                self.clicker.message = "Ayar hatası: %s" % e
            return
        self.persist(data)
        self.clicker.start(data)

    def toggle_all(self):
        """Tüm tıklamaları durdurur ve basılı tutulan tuşu bırakır."""
        self.clicker.stop("Tüm işlemler durduruldu")
        self.release_hold()

    def pick_position(self):
        self.pick_btn.state(["disabled"])
        self.pick_countdown(3)

    def pick_countdown(self, n):
        if n > 0:
            self.pick_btn.config(text="Hedefe götür... %d" % n)
            self.root.after(1000, lambda: self.pick_countdown(n - 1))
            return
        x, y = mouse.Controller().position
        self.v_x.set(str(int(x)))
        self.v_y.set(str(int(y)))
        self.v_location.set("fixed")
        self.pick_btn.config(text="Konumu seç")
        self.pick_btn.state(["!disabled"])

    # ---- tuşu basılı tutma ----
    def on_hold_toggle(self):
        enabled = bool(self.v_hold.get())
        if enabled and self.key_conflict("hold", self.hold_key):
            messagebox.showwarning(
                APP_NAME,
                "Seçili tuş başka bir kısayolla çakışıyor. Önce başka bir tuş seçin.",
            )
            self.v_hold.set(False)
            return
        self.hold_enabled = enabled
        if not enabled:
            self.release_hold()

    def on_hold_repeat_toggle(self):
        self.hold_repeat = bool(self.v_hold_repeat.get())

    def activate_hold(self):
        """Tuşu hemen basılı tutmaya başlar (tuşa basmaya gerek kalmadan)."""
        with self.hold_lock:
            if self.hold_active:
                return
            self.hold_active = True
            self.hold_skip_release = False
        self.start_hold_output()

    def start_hold_output(self):
        """Tuşu sistemde basılı hale getirir; istenirse tuş tekrarı da gönderir."""
        if not self.can_send_input():
            with self.hold_lock:
                self.hold_active = False
                self.hold_skip_release = False
            return
        key = str_to_key(self.hold_key)
        stop = threading.Event()
        self.hold_stop = stop
        with self.press_lock:
            try:
                self.kb.press(key)
            except Exception as exc:
                stop.set()
                self.hold_stop = None
                with self.hold_lock:
                    self.hold_active = False
                    self.hold_skip_release = False
                messagebox.showerror(APP_NAME, "Tuş gönderilemedi: %s" % exc, parent=self.root)
                return
        if self.hold_repeat:
            if SYSTEM == "Darwin":
                self.root.after(500, self.repeat_on_main, key, stop)
            else:
                threading.Thread(
                    target=self.repeat_loop, args=(key, stop), daemon=True
                ).start()

    def repeat_on_main(self, key, stop):
        if stop.is_set():
            return
        with self.press_lock:
            try:
                self.kb.press(key)
            except Exception:
                pass
        self.root.after(30, self.repeat_on_main, key, stop)

    def repeat_loop(self, key, stop):
        """İşletim sisteminin tuş tekrarını taklit eder (yaklaşık 0.5 sn sonra, saniyede ~30)."""
        if stop.wait(0.5):
            return
        while not stop.wait(0.03):
            with self.press_lock:
                if stop.is_set():
                    return
                try:
                    self.kb.press(key)
                except Exception:
                    pass

    def release_hold(self):
        with self.hold_lock:
            if not self.hold_active:
                return
            self.hold_active = False
            self.hold_skip_release = False
            self.hold_block_until = time.perf_counter() + 0.3
            stop, self.hold_stop = self.hold_stop, None
        if stop is not None:
            stop.set()
        with self.press_lock:
            try:
                self.kb.release(str_to_key(self.hold_key))
            except Exception:
                pass

    # ---- tuş atama ----
    def key_conflict(self, which, k):
        """k tuşu başka bir kısayolla çakışıyor mu?"""
        others = {
            "start": self.start_key,
            "stop": self.stop_key,
            "master": self.master_key,
            "hold": self.hold_key,
        }
        for name, key in others.items():
            if name == which or not key or key != k:
                continue
            if {which, name} == {"start", "stop"}:
                continue  # başlat ve durdur aynı tuş olabilir (aç/kapa)
            if name == "hold" and not self.hold_enabled:
                continue
            return True
        return False

    def reset_capture_buttons(self):
        buttons = [self.start_btn_key, self.stop_btn_key, self.hold_btn_key]
        if self.master_btn is not None:
            buttons.append(self.master_btn)
        for b in buttons:
            try:
                b.config(text="Değiştir")
            except tk.TclError:
                pass

    def begin_capture(self, which):
        self.capturing = which
        btn = {
            "start": self.start_btn_key,
            "stop": self.stop_btn_key,
            "hold": self.hold_btn_key,
            "master": self.master_btn,
        }[which]
        if btn is not None:
            btn.config(text="Bir tuşa bas...")

    # ---- "hepsini aç/kapat" tuşu penceresi ----
    def open_master_dialog(self):
        if self.master_dlg is not None:
            self.master_dlg.lift()
            return
        d = tk.Toplevel(self.root)
        d.title("Hepsini durdurma tuşu")
        d.resizable(False, False)
        d.transient(self.root)
        self.master_dlg = d
        self.apply_topmost()
        d.lift()
        d.after_idle(d.focus_force)
        f = ttk.Frame(d, padding=12)
        f.grid()
        ttk.Label(
            f,
            text="Bu tuşa basınca tüm tıklamalar durur ve basılı tutulan tuşlar bırakılır.",
            wraplength=290,
            justify="left",
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
        ttk.Label(f, text="Tuş:").grid(row=1, column=0, sticky="w")
        self.master_lbl = ttk.Label(f, text=key_label(self.master_key), width=10)
        self.master_lbl.grid(row=1, column=1)
        self.master_btn = ttk.Button(
            f, text="Değiştir", command=lambda: self.begin_capture("master")
        )
        self.master_btn.grid(row=1, column=2, padx=(6, 0))
        row = ttk.Frame(f)
        row.grid(row=2, column=0, columnspan=3, sticky="e", pady=(10, 0))
        ttk.Button(row, text="Temizle", command=self.clear_master).grid(
            row=0, column=0, padx=(0, 6)
        )
        ttk.Button(row, text="Kapat", command=self.close_master_dialog).grid(
            row=0, column=1
        )
        d.protocol("WM_DELETE_WINDOW", self.close_master_dialog)

    def close_master_dialog(self):
        if self.capturing == "master":
            self.capturing = None
        if self.master_dlg is not None:
            try:
                self.master_dlg.destroy()
            except tk.TclError:
                pass
        self.master_dlg = None
        self.master_lbl = None
        self.master_btn = None

    def clear_master(self):
        if self.capturing == "master":
            self.capturing = None
            self.reset_capture_buttons()
        self.master_key = ""
        if self.master_lbl is not None:
            self.master_lbl.config(text=key_label(""))

    # ---- klavye dinleyici ----
    def on_press(self, key):
        k = key_to_str(key)

        # Basılı tutma tuşu: tetikleme, tuş bırakılınca tamamlanır.
        # Programın kendi gönderdiği tuş olayları tutma açıkken zaten yoksayılır.
        if self.hold_enabled and k == self.hold_key and not self.capturing:
            with self.hold_lock:
                if (
                    not self.hold_active
                    and time.perf_counter() >= self.hold_block_until
                ):
                    self.hold_active = True
                    self.hold_skip_release = True
            return

        if k in self.pressed:  # tuş basılı tutma tekrarlarını yoksay
            return
        self.pressed.add(k)

        if self.capturing:
            which = self.capturing
            self.capturing = None
            self.q.put(("captured", which, k))
            return

        if self.master_key and k == self.master_key:
            self.q.put(("master",))
            return

        if self.start_key == self.stop_key and k == self.start_key:
            if self.clicker.running:
                self.clicker.stop("Kısayolla durduruldu")
            else:
                self.q.put(("start",))
        elif k == self.stop_key:
            self.q.put(("master",))
        elif k == self.start_key:
            if not self.clicker.running:
                self.q.put(("start",))

    def on_release(self, key):
        k = key_to_str(key)
        if self.hold_enabled and k == self.hold_key:
            action = None
            with self.hold_lock:
                if self.hold_active:
                    if self.hold_skip_release:
                        self.hold_skip_release = False
                        action = "start"
                    else:
                        action = "stop"
            if action == "start":
                # tetikleyen basış bitti: tuşu sistemde basılı tutmaya başla
                self.q.put(("hold_start",))
                return
            if action == "stop":
                # ikinci basış bitti: tutmayı bırak
                self.q.put(("hold_stop",))
                return
        self.pressed.discard(k)

    # ---- ana döngü ----
    def poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                if item[0] == "start":
                    self.do_start(show_dialog=False)
                elif item[0] == "master":
                    self.toggle_all()
                elif item[0] == "hold_start":
                    self.start_hold_output()
                elif item[0] == "hold_stop":
                    self.release_hold()
                elif item[0] == "captured":
                    _, which, k = item
                    self.reset_capture_buttons()
                    if self.key_conflict(which, k):
                        messagebox.showwarning(
                            APP_NAME,
                            "Bu tuş başka bir kısayolla çakışıyor. Başka bir tuş seçin.",
                        )
                    elif which == "hold":
                        self.release_hold()
                        self.hold_key = k
                        self.hold_lbl.config(text=key_label(k))
                    elif which == "start":
                        self.start_key = k
                        self.start_lbl.config(text=key_label(k))
                    elif which == "stop":
                        self.stop_key = k
                        self.stop_lbl.config(text=key_label(k))
                    elif which == "master":
                        if messagebox.askyesno(
                            "Tuş atamasını onayla",
                            key_label(k) + " tuşu tüm işlemleri durdurmak için atansın mı?",
                            parent=self.master_dlg or self.root,
                        ):
                            self.master_key = k
                            if self.master_lbl is not None:
                                self.master_lbl.config(text=key_label(k))
                            try:
                                self.persist(self.collect())
                            except ValueError:
                                pass
        except queue.Empty:
            pass

        running = self.clicker.running
        holding = self.hold_stop is not None
        self.click_status.config(text="Otomatik tıklama: %s" % self.clicker.message)
        self.count_lbl.config(text="Tıklama: %d" % self.clicker.clicks)
        if holding:
            hold_text = "Basılı tutuluyor (%s)" % key_label(self.hold_key)
        elif self.hold_enabled:
            hold_text = "Hazır, %s tuşuna bas" % key_label(self.hold_key)
        else:
            hold_text = "Kapalı"
        self.hold_status.config(text="Tuşu basılı tut: %s" % hold_text)
        self.set_led(self.led_click, running)
        self.set_led(self.led_hold, holding)
        if running:
            self.go_btn.state(["disabled"])
            self.halt_btn.state(["!disabled"])
        else:
            self.go_btn.state(["!disabled"])
            self.halt_btn.state(["disabled"])
        try:
            x, y = mouse.Controller().position
            self.pos_label.config(text="Fare: %d, %d" % (x, y))
        except Exception:
            pass
        self.root.after(50, self.poll)

    def mac_warning(self):
        messagebox.showwarning(
            APP_NAME,
            "macOS fareyi kontrol etme iznini henüz vermemiş.\n\n"
            "Sistem Ayarları > Gizlilik ve Güvenlik bölümünde şu iki başlıkta "
            "uygulamayı açın:\n"
            "  • Erişilebilirlik\n"
            "  • Girdi İzleme (kısayol tuşları için)\n\n"
            "İzin verdikten sonra uygulamayı yeniden başlatın.\n\n"
            "İzin açık görünüp hâlâ çalışmıyorsa listeden uygulamayı - (eksi) "
            "ile silip yeniden ekleyin.",
        )

    def on_close(self):
        self.clicker.stop("Kapatıldı")
        self.release_hold()
        try:
            data = self.collect()
        except ValueError:
            data = load_settings()  # sayı alanları hatalıysa son kayıtlı ayarlar korunur
            data.update(self.ui_state())
        self.persist(data)
        self.close_master_dialog()
        try:
            if self.listener is not None:
                self.listener.stop()
        except Exception:
            pass
        self.root.destroy()


def main():
    root = tk.Tk()
    try:
        ttk.Style().theme_use(
            "vista" if SYSTEM == "Windows" else "aqua" if SYSTEM == "Darwin" else "clam"
        )
    except tk.TclError:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
