"""The approval banner itself: a small always-on-top window, run as a separate process.

Reads JSON lines on stdin ({"ask": {...}} / {"dismiss": id}), writes them on stdout ({"answer": id, "approved": bool} /
{"hidden": true}). It ends when stdin closes, so it can never outlive LiveGravity.

Three properties matter more than its look:
- it never takes the focus, so the program being operated stays exactly as it was;
- it is invisible to screen captures, so the assistant can neither read it nor aim at its buttons;
- its buttons are inert for a moment, so a click already under way cannot turn into a yes.
"""

from __future__ import annotations

import base64
import ctypes
import io
import json
import queue
import sys
import threading
import time
import tkinter as tk
from ctypes import wintypes
from typing import Any

from PIL import Image, ImageTk

CARD, TEXT, MUTED, TRACK = "#1e1f20", "#e8eaed", "#a8adb3", "#3c4043"
ACCENT, ACCENT_HOVER, DANGER, DANGER_HOVER = "#8ab4f8", "#aecbfa", "#f28b82", "#f6aea9"
NEUTRAL, NEUTRAL_HOVER, INK = "#3c4043", "#50555a", "#0f1419"
ARM_SECONDS = 0.7
WIDTH, MARGIN_TOP = 560, 44  # clear of the Remote Desktop connection bar

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
dwmapi = ctypes.WinDLL("dwmapi")
dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]


class Banner:
    def __init__(self, capturable: bool = False) -> None:
        self.inbox: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self.waiting: list[dict[str, Any]] = []
        self.shown: dict[str, Any] | None = None
        self.armed_at = 0.0
        self.capturable = capturable
        in_use = user32.GetForegroundWindow()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("LiveGravity banner")
        self.root.overrideredirect(True)
        self.root.geometry("+-20000+-20000")
        self.root.attributes("-topmost", True)
        self.root.configure(bg=CARD)
        self.scale = self.root.winfo_fpixels("1i") / 96
        self.build()
        self.root.update_idletasks()
        self.hwnd = int(self.root.wm_frame(), 16)
        self.dress()
        # Tk maps the window once, off the screen. From here on only place() and hide() touch it: Tk's own way of
        # showing a window may activate it, and the program being operated would lose the focus.
        self.root.deiconify()
        self.root.update()
        self.dress()
        if in_use and user32.GetForegroundWindow() == self.hwnd:
            user32.SetForegroundWindow(in_use)  # Tk activates the first window of a process: hand the focus back
        self.hide()

    def px(self, value: float) -> int:
        return round(value * self.scale)

    def dress(self) -> None:
        style = user32.GetWindowLongW(self.hwnd, -20)
        user32.SetWindowLongW(self.hwnd, -20, style | 0x08000000 | 0x80 | 0x8)  # NOACTIVATE | TOOLWINDOW | TOPMOST
        if not self.capturable:
            user32.SetWindowDisplayAffinity(self.hwnd, 0x11)  # WDA_EXCLUDEFROMCAPTURE
        rounded = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(self.hwnd, 33, ctypes.byref(rounded), ctypes.sizeof(rounded))

    def build(self) -> None:
        track = tk.Frame(self.root, bg=TRACK, height=self.px(4))
        track.pack(side="bottom", fill="x")
        self.bar = tk.Frame(track, bg=ACCENT)
        body = tk.Frame(self.root, bg=CARD, padx=self.px(18), pady=self.px(14))
        body.pack(fill="both", expand=True)
        self.picture = tk.Label(body, bg=CARD, bd=0)
        self.column = tk.Frame(body, bg=CARD)
        self.column.pack(side="left", fill="both", expand=True)

        def line(size: int, color: str, weight: str = "normal") -> tk.Label:
            label = tk.Label(self.column, bg=CARD, fg=color, font=("Segoe UI", size, weight), justify="left", anchor="w")
            label.pack(fill="x")
            return label

        self.title, self.action, self.where = line(9, MUTED), line(13, TEXT, "bold"), line(9, MUTED)
        row = tk.Frame(self.column, bg=CARD)
        row.pack(fill="x", pady=(self.px(12), 0))
        self.yes = self.button(row, True)
        self.no = self.button(row, False)
        self.clock = tk.Label(row, bg=CARD, fg=MUTED, font=("Segoe UI", 9))
        self.clock.pack(side="right")

    def button(self, parent: tk.Frame, approved: bool) -> tk.Label:
        label = tk.Label(parent, font=("Segoe UI", 11, "bold"), padx=self.px(22), pady=self.px(7), cursor="hand2")
        label.pack(side="left", padx=(0, self.px(10)))
        # The press must also happen on the armed button: half a click started before does not count.
        label.bind("<ButtonPress-1>", lambda _e: self.pressed(label))
        label.bind("<ButtonRelease-1>", lambda e: self.released(e, label, approved))
        label.bind("<Enter>", lambda _e: self.paint(label))
        label.bind("<Leave>", lambda _e: self.paint())
        return label

    def paint(self, hovered: tk.Label | None = None) -> None:
        danger = bool(self.shown and self.shown.get("danger"))
        armed = time.monotonic() >= self.armed_at
        main, main_hover = (DANGER, DANGER_HOVER) if danger else (ACCENT, ACCENT_HOVER)
        self.bar.configure(bg=main)
        for label, color, hover, ink in ((self.yes, main, main_hover, INK), (self.no, NEUTRAL, NEUTRAL_HOVER, TEXT)):
            if armed:
                label.configure(bg=hover if label is hovered else color, fg=ink)
            else:
                label.configure(bg=TRACK, fg=MUTED)

    def pressed(self, label: tk.Label) -> None:
        self.held = (label, self.shown) if self.shown and time.monotonic() >= self.armed_at else None

    held: tuple[tk.Label, dict[str, Any]] | None = None

    def released(self, event: Any, label: tk.Label, approved: bool) -> None:
        inside = 0 <= event.x < label.winfo_width() and 0 <= event.y < label.winfo_height()
        held, self.held = self.held, None
        if not inside or held is None or held[0] is not label or held[1] is not self.shown:
            return
        answered = held[1]["id"]
        self.waiting.pop(0)
        self.refresh()  # off the screen before the action starts
        self.emit({"answer": answered, "approved": approved})

    @staticmethod
    def emit(message: dict[str, Any]) -> None:
        sys.stdout.write(json.dumps(message) + "\n")
        sys.stdout.flush()

    def refresh(self) -> None:
        head = self.waiting[0] if self.waiting else None
        if head is None:
            self.shown = None
            self.hide()
        elif head is not self.shown:
            self.shown = head
            self.show(head)

    def show(self, ask: dict[str, Any]) -> None:
        self.armed_at = time.monotonic() + ARM_SECONDS
        image = self.decode(ask.get("image", ""))
        self.picture.pack_forget()
        if image is not None:
            self.photo = ImageTk.PhotoImage(image)  # Tk keeps no reference of its own
            self.picture.configure(image=self.photo)
            self.picture.pack(side="left", padx=(0, self.px(16)), before=self.column)
        wrap = self.px(WIDTH - 40) - (image.width + self.px(16) if image is not None else 0)
        for label, key in ((self.title, "title"), (self.action, "action"), (self.where, "where")):
            label.configure(text=ask.get(key, ""), wraplength=wrap)
        self.yes.configure(text=ask.get("yes", "Yes"))
        self.no.configure(text=ask.get("no", "No"))
        self.paint()
        self.tick()
        self.root.update_idletasks()
        width, height = self.px(WIDTH), self.root.winfo_reqheight()
        x = (self.root.winfo_screenwidth() - width) // 2
        y = self.px(MARGIN_TOP)
        spot, gap = ask.get("avoid"), self.px(40)
        if spot and x - gap <= spot[0] <= x + width + gap and spot[1] <= y + height + gap:
            y = self.root.winfo_screenheight() - height - self.px(90)  # never hide what is being asked about
        self.place(x, y, width, height)
        self.root.after(round(ARM_SECONDS * 1000) + 20, self.paint)
        if ask.get("sound", True):
            import winsound

            winsound.PlaySound("SystemNotification", winsound.SND_ALIAS | winsound.SND_ASYNC)

    def place(self, x: int, y: int, width: int, height: int) -> None:
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.update_idletasks()
        user32.SetWindowPos(self.hwnd, -1, x, y, width, height, 0x0010 | 0x0040)  # NOACTIVATE | SHOWWINDOW

    def hide(self) -> None:
        user32.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0080)  # ... | HIDEWINDOW

    def raise_up(self) -> None:
        user32.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # NOSIZE | NOMOVE | NOACTIVATE

    def decode(self, data_url: str) -> Image.Image | None:
        try:
            image = Image.open(io.BytesIO(base64.b64decode(data_url.partition(",")[2]))).convert("RGB")
        except Exception:
            return None
        side = self.px(150)
        image.thumbnail((side, side), Image.Resampling.LANCZOS)
        return image

    def seconds_left(self, ask: dict[str, Any]) -> float:
        return float(ask["received"] + (ask.get("seconds") or 60) - time.monotonic())

    def tick(self) -> None:
        if self.shown:
            left = max(0.0, self.seconds_left(self.shown))
            self.bar.place(x=0, y=0, relheight=1, relwidth=left / (self.shown.get("seconds") or 60))
            self.clock.configure(text=f"{left:.0f} s")

    def poll(self) -> None:
        try:
            while True:
                message = self.inbox.get_nowait()
                if message is None:
                    self.root.destroy()
                    return
                if "ask" in message:
                    self.waiting.append({**message["ask"], "received": time.monotonic()})
                    self.refresh()
                elif "dismiss" in message:
                    self.waiting = [a for a in self.waiting if a["id"] != message["dismiss"]]
                    self.refresh()
                    self.emit({"hidden": True})
        except queue.Empty:
            pass
        self.root.after(30, self.poll)

    def keep_visible(self) -> None:
        self.waiting = [a for a in self.waiting if self.seconds_left(a) > -1]  # safety net: normally it is dismissed
        self.refresh()
        if self.shown:
            self.tick()
            self.raise_up()
        self.root.after(500, self.keep_visible)

    def listen(self) -> None:
        for line in sys.stdin:
            try:
                self.inbox.put(json.loads(line))
            except ValueError:
                continue
        self.inbox.put(None)

    def run(self) -> None:
        threading.Thread(target=self.listen, daemon=True).start()
        self.poll()
        self.keep_visible()
        self.root.mainloop()


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except OSError:
        pass
    Banner(capturable="--capturable" in sys.argv).run()
