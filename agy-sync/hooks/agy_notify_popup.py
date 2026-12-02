"""Zero-animation lightweight Windows popup for agy_notify.py.

Replaces WinRT Toast when agy_notify.json sets "toast_backend": "popup".
- Uses a single on-demand tkinter host guarded by a Windows Named Mutex.
- Exits automatically as soon as all cards are closed (no idle background process).
- Never steals focus (WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST).
- 0ms instant close on clicking anywhere on the card, the close button, or "知道了".
- Automatically stacks multiple sessions' cards and updates/clears by tag.
"""
import base64
import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import time
import winreg

STATE_DIR = os.path.join(os.path.expanduser("~"), ".gemini", "state", "agy-notify")
CARDS_DIR = os.path.join(STATE_DIR, "popup_cards")
LOG_PATH = os.path.join(STATE_DIR, "agy_notify.log")
MUTEX_NAME = "Local\\AgyNotifyPopupHost_v1"

POLL_MS = 80
AUTO_CLOSE_SEC = 5.0
STALE_CARD_SEC = 12 * 3600

# Win32 constants
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000

HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040

SPI_GETWORKAREA = 0x0030
GA_ROOT = 2

DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2
DWMWA_BORDER_COLOR = 34

ERROR_ALREADY_EXISTS = 183


def log(msg):
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} popup: {msg}\n")
    except OSError:
        pass


def safe_tag(tag):
    s = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(tag or "default"))
    return s[:80] or "default"


def card_path(tag):
    return os.path.join(CARDS_DIR, f"{safe_tag(tag)}.json")


def write_card_file(payload):
    os.makedirs(CARDS_DIR, exist_ok=True)
    tag = str(payload.get("tag") or "default")
    path = card_path(tag)
    data = {
        "tag": tag,
        "title": str(payload.get("title") or "Antigravity CLI"),
        "lines": [str(x) for x in (payload.get("lines") or []) if x],
        "sound": bool(payload.get("sound")),
        "persist": bool(payload.get("persist", True)),
        "updated_at": time.time(),
    }
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    for _ in range(15):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.02)
    try:
        os.remove(tmp)
    except OSError:
        pass


def remove_card_file(tag):
    try:
        os.remove(card_path(tag))
    except FileNotFoundError:
        pass
    except OSError:
        pass


def play_sound_if_needed(sound):
    if not sound:
        return
    try:
        import winsound
        winsound.PlaySound("Notification.Reminder", winsound.SND_ALIAS | winsound.SND_ASYNC)
    except Exception:
        pass


def is_light_theme():
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "SystemUsesLightTheme")
            return bool(val)
    except OSError:
        return True


def enable_dpi_awareness():
    try:
        # Per-Monitor V2 DPI awareness (Windows 10 1703+)
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass


def get_work_area():
    rect = wt.RECT()
    if ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
        return rect.left, rect.top, rect.right, rect.bottom
    u32 = ctypes.windll.user32
    return 0, 0, u32.GetSystemMetrics(0), u32.GetSystemMetrics(1) - 48


def get_dpi_scale():
    try:
        dpi = ctypes.windll.user32.GetDpiForSystem()
        if dpi and dpi > 0:
            return dpi / 96.0
    except Exception:
        pass
    return 1.0


def rgb_to_colorref(hex_color):
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return r | (g << 8) | (b << 16)


def apply_win32_style(hwnd, border_hex):
    u32 = ctypes.windll.user32
    root_hwnd = u32.GetAncestor(hwnd, GA_ROOT) or hwnd

    get_wl = getattr(u32, "GetWindowLongPtrW", u32.GetWindowLongW)
    set_wl = getattr(u32, "SetWindowLongPtrW", u32.SetWindowLongW)
    get_wl.restype = ctypes.c_ssize_t
    get_wl.argtypes = [wt.HWND, ctypes.c_int]
    set_wl.restype = ctypes.c_ssize_t
    set_wl.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]

    ex_style = get_wl(root_hwnd, GWL_EXSTYLE)
    new_ex = ex_style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST
    set_wl(root_hwnd, GWL_EXSTYLE, new_ex)
    u32.SetWindowPos(
        root_hwnd, HWND_TOPMOST, 0, 0, 0, 0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
    )

    try:
        dwm = ctypes.windll.dwmapi
        pref = ctypes.c_int(DWMWCP_ROUND)
        dwm.DwmSetWindowAttribute(
            root_hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(pref), ctypes.sizeof(pref)
        )
        color = ctypes.c_uint32(rgb_to_colorref(border_hex))
        dwm.DwmSetWindowAttribute(
            root_hwnd, DWMWA_BORDER_COLOR, ctypes.byref(color), ctypes.sizeof(color)
        )
    except Exception:
        pass
    return root_hwnd


def accent_color(title, light):
    if "❌" in title:
        return "#C42B1C" if light else "#FF6B6B"
    if "✅" in title:
        return "#107C10" if light else "#54B054"
    if "⏳" in title:
        return "#9D5D00" if light else "#F0B429"
    return "#0067C0" if light else "#4CC2FF"


def read_all_cards():
    cards = {}
    now = time.time()
    if not os.path.isdir(CARDS_DIR):
        return cards
    try:
        for entry in os.scandir(CARDS_DIR):
            if not entry.name.endswith(".json"):
                continue
            try:
                if now - entry.stat().st_mtime > STALE_CARD_SEC:
                    os.remove(entry.path)
                    continue
                with open(entry.path, encoding="utf-8") as f:
                    obj = json.load(f)
                if isinstance(obj, dict) and obj.get("tag"):
                    key = safe_tag(obj["tag"])
                    cards[key] = obj
            except (OSError, ValueError):
                continue
    except OSError:
        pass
    return cards


def acquire_host_mutex():
    k32 = ctypes.windll.kernel32
    k32.CreateMutexW.restype = wt.HANDLE
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
    k32.GetLastError.restype = wt.DWORD
    handle = k32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return None, False
    already = k32.GetLastError() == ERROR_ALREADY_EXISTS
    if already:
        k32.CloseHandle(handle)
        return None, True
    return handle, False


def release_host_mutex(handle):
    if handle:
        try:
            ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            pass


class PopupHost:
    def __init__(self):
        enable_dpi_awareness()
        import tkinter as tk
        self.tk = tk
        self.scale = get_dpi_scale()
        self.root = tk.Tk()
        self.root.withdraw()
        self.cards = {}  # key -> dict(win, hwnd, data, updated_at, hover, expire_at, height, ...)
        self.empty_polls = 0
        self.needs_reload = False
        try:
            self.script_mtime = os.path.getmtime(os.path.abspath(__file__))
        except OSError:
            self.script_mtime = None

    def px(self, n):
        return max(1, int(round(n * self.scale)))

    def theme_palette(self):
        light = is_light_theme()
        if light:
            return {
                "light": True,
                "bg": "#FFFFFF",
                "border": "#D1D1D1",
                "app_fg": "#666666",
                "title_fg": "#1A1A1A",
                "where_fg": "#5C5C5C",
                "detail_fg": "#333333",
                "close_fg": "#666666",
                "close_hover_bg": "#E81123",
                "close_hover_fg": "#FFFFFF",
                "btn_bg": "#F3F3F3",
                "btn_hover_bg": "#E5E5E5",
                "btn_fg": "#1A1A1A",
                "btn_border": "#DCDCDC",
            }
        return {
            "light": False,
            "bg": "#2B2B2B",
            "border": "#454545",
            "app_fg": "#A0A0A0",
            "title_fg": "#FFFFFF",
            "where_fg": "#B8B8B8",
            "detail_fg": "#DCDCDC",
            "close_fg": "#BDBDBD",
            "close_hover_bg": "#E81123",
            "close_hover_fg": "#FFFFFF",
            "btn_bg": "#3A3A3A",
            "btn_hover_bg": "#4A4A4A",
            "btn_fg": "#FFFFFF",
            "btn_border": "#505050",
        }

    def close_card(self, key, remove_file=True):
        if remove_file:
            info = self.cards.get(key)
            tag = (info or {}).get("data", {}).get("tag", key)
            remove_card_file(tag)
        info = self.cards.pop(key, None)
        if info:
            try:
                info["win"].destroy()
            except Exception:
                pass
            self.layout_cards()
        if not self.cards:
            self.root.quit()

    def build_or_update_card(self, key, data):
        existing = self.cards.get(key)
        if existing and existing["updated_at"] == data.get("updated_at"):
            return
        if existing:
            try:
                existing["win"].destroy()
            except Exception:
                pass
            self.cards.pop(key, None)

        play_sound_if_needed(data.get("sound"))

        tk = self.tk
        pal = self.theme_palette()
        card_w = self.px(420)
        accent_w = self.px(5)
        pad_x = self.px(14)
        wrap_w = card_w - accent_w - pad_x * 2 - self.px(6)

        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.0)
        win.configure(bg=pal["border"])

        outer = tk.Frame(win, bg=pal["bg"])
        outer.pack(fill="both", expand=True, padx=1, pady=1)

        accent = tk.Frame(outer, bg=accent_color(data.get("title", ""), pal["light"]), width=accent_w)
        accent.pack(side="left", fill="y")
        accent.pack_propagate(False)

        body = tk.Frame(outer, bg=pal["bg"], width=card_w - accent_w - 2)
        body.pack(side="left", fill="both", expand=True, padx=pad_x, pady=(self.px(10), self.px(12)))

        # Top bar: App name + close button
        top = tk.Frame(body, bg=pal["bg"])
        top.pack(fill="x")

        app_lbl = tk.Label(
            top, text="Antigravity CLI", bg=pal["bg"], fg=pal["app_fg"],
            font=("Microsoft YaHei UI", 10), anchor="w",
        )
        app_lbl.pack(side="left", fill="x", expand=True)

        close_lbl = tk.Label(
            top, text="✕", bg=pal["bg"], fg=pal["close_fg"],
            font=("Segoe UI", 11), width=3, cursor="hand2",
        )
        close_lbl.pack(side="right")

        # Title
        title_lbl = tk.Label(
            body, text=data.get("title", ""), bg=pal["bg"], fg=pal["title_fg"],
            font=("Microsoft YaHei UI", 13, "bold"), anchor="w", justify="left",
            wraplength=wrap_w,
        )
        title_lbl.pack(fill="x", pady=(self.px(4), self.px(3)))

        # Lines (where, detail)
        lines = [x for x in (data.get("lines") or []) if x][:2]
        line_widgets = []
        for idx, text in enumerate(lines):
            clipped = text if len(text) <= 130 else text[:129] + "…"
            fg = pal["where_fg"] if idx == 0 else pal["detail_fg"]
            sz = 10 if idx == 0 else 11
            lbl = tk.Label(
                body, text=clipped, bg=pal["bg"], fg=fg,
                font=("Microsoft YaHei UI", sz), anchor="w", justify="left",
                wraplength=wrap_w,
            )
            lbl.pack(fill="x", pady=(self.px(2), self.px(2)))
            line_widgets.append(lbl)

        # Action button for persist mode
        btn_wrap = None
        btn_lbl = None
        if data.get("persist", True):
            btn_wrap = tk.Frame(body, bg=pal["btn_border"])
            btn_wrap.pack(fill="x", pady=(self.px(10), 0))
            btn_lbl = tk.Label(
                btn_wrap, text="知道了", bg=pal["btn_bg"], fg=pal["btn_fg"],
                font=("Microsoft YaHei UI", 11), pady=self.px(5), cursor="hand2",
            )
            btn_lbl.pack(fill="x", padx=1, pady=1)

        info = {
            "win": win,
            "hwnd": None,
            "data": data,
            "updated_at": data.get("updated_at", time.time()),
            "created_order": time.time(),
            "hover": False,
            "expire_at": None if data.get("persist", True) else (time.time() + AUTO_CLOSE_SEC),
            "width": card_w,
            "height": self.px(100),
        }

        def on_dismiss(_event=None):
            self.close_card(key, remove_file=True)

        def on_enter(_event=None):
            info["hover"] = True

        def on_leave(_event=None):
            info["hover"] = False
            if not data.get("persist", True) and info["expire_at"] is not None:
                info["expire_at"] = max(info["expire_at"], time.time() + 1.5)

        close_lbl.bind("<Enter>", lambda _e: close_lbl.configure(bg=pal["close_hover_bg"], fg=pal["close_hover_fg"]))
        close_lbl.bind("<Leave>", lambda _e: close_lbl.configure(bg=pal["bg"], fg=pal["close_fg"]))

        if btn_lbl is not None:
            btn_lbl.bind("<Enter>", lambda _e: btn_lbl.configure(bg=pal["btn_hover_bg"]))
            btn_lbl.bind("<Leave>", lambda _e: btn_lbl.configure(bg=pal["btn_bg"]))

        clickable = [win, outer, accent, body, top, app_lbl, close_lbl, title_lbl] + line_widgets
        if btn_wrap is not None:
            clickable.extend([btn_wrap, btn_lbl])
        for w in clickable:
            w.bind("<Button-1>", on_dismiss)
            w.bind("<Button-2>", on_dismiss)
            w.bind("<Button-3>", on_dismiss)

        win.bind("<Enter>", on_enter)
        win.bind("<Leave>", on_leave)

        win.update_idletasks()
        req_h = max(win.winfo_reqheight(), self.px(84))
        info["height"] = req_h

        win.geometry(f"{card_w}x{req_h}+-10000+-10000")
        win.deiconify()
        win.update_idletasks()
        info["hwnd"] = apply_win32_style(win.winfo_id(), pal["border"])
        self.cards[key] = info
        self.layout_cards()
        win.attributes("-alpha", 1.0)

    def layout_cards(self):
        if not self.cards:
            return
        _left, top, right, bottom = get_work_area()
        margin = self.px(12)
        gap = self.px(10)
        u32 = ctypes.windll.user32

        ordered = sorted(self.cards.values(), key=lambda c: c["created_order"])
        y_cursor = bottom - margin
        for info in ordered:
            w, h = info["width"], info["height"]
            x = right - margin - w
            y = max(top + margin, y_cursor - h)
            y_cursor = y - gap

            info["win"].geometry(f"{w}x{h}+{x}+{y}")
            u32.SetWindowPos(
                info["hwnd"], HWND_TOPMOST, x, y, w, h,
                SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )

    def poll(self):
        try:
            if self.script_mtime is not None:
                try:
                    if os.path.getmtime(os.path.abspath(__file__)) != self.script_mtime:
                        self.needs_reload = True
                        self.root.quit()
                        return
                except OSError:
                    pass

            disk_cards = read_all_cards()
            now = time.time()

            # Remove cards whose files were deleted externally (e.g. clear on session resume)
            for key in list(self.cards.keys()):
                if key not in disk_cards:
                    self.close_card(key, remove_file=False)

            # Create or update cards from disk
            for key, data in disk_cards.items():
                self.build_or_update_card(key, data)

            # Auto-expire non-persistent cards
            for key, info in list(self.cards.items()):
                exp = info.get("expire_at")
                if exp is not None and not info.get("hover") and now >= exp:
                    self.close_card(key, remove_file=True)

            if not self.cards:
                self.empty_polls += 1
                if self.empty_polls >= 3:
                    self.root.quit()
                    return
            else:
                self.empty_polls = 0
        except Exception as e:
            log(f"poll error: {type(e).__name__}: {e}")

        self.root.after(POLL_MS, self.poll)

    def run(self):
        self.poll()
        if self.cards:
            self.root.mainloop()
        try:
            self.root.destroy()
        except Exception:
            pass


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--sync":
        if not read_all_cards():
            return 0
    elif len(sys.argv) >= 3 and sys.argv[1] in ("--payload", "-Payload"):
        payload = json.loads(base64.b64decode(sys.argv[2]).decode("utf-8"))
        if payload.get("clear"):
            remove_card_file(payload.get("tag"))
            return 0
        write_card_file(payload)
    else:
        return 0

    while True:
        handle, already_running = acquire_host_mutex()
        if already_running:
            return 0
        needs_reload = False
        try:
            host = PopupHost()
            host.run()
            needs_reload = host.needs_reload
        except Exception as e:
            log(f"host error: {type(e).__name__}: {e}")
        finally:
            release_host_mutex(handle)
        if needs_reload:
            flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            subprocess.Popen(
                [sys.executable, "-I", os.path.abspath(__file__), "--sync"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                close_fds=True, creationflags=flags,
            )
            return 0
        if not read_all_cards():
            return 0


if __name__ == "__main__":
    sys.exit(main())
