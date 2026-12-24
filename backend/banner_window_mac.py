"""The approval banner on a Mac: same messages and same rules as `banner_window`, drawn with AppKit.

It is a panel that never becomes the active window, asks macOS to stay out of screenshots, and whose buttons do nothing for a
moment, so that a click already under way cannot turn into a yes.
"""

from __future__ import annotations

import base64
import json
import os
import queue
import sys
import threading
import time
from typing import Any

import objc
import Quartz  # noqa: F401 - it teaches PyObjC the colours of the layers
from AppKit import (
    NSApplication,
    NSBackingStoreBuffered,
    NSColor,
    NSFont,
    NSImage,
    NSImageView,
    NSPanel,
    NSScreen,
    NSSound,
    NSTextField,
    NSTrackingArea,
    NSView,
)
from Foundation import NSData, NSMakeRect, NSObject, NSTimer

ARM_SECONDS = 0.7
WIDTH, MARGIN_TOP, PAD, SIDE = 560, 44, 18, 150
_BORDERLESS_NONACTIVATING = 1 << 7
_EVERY_SPACE = (1 << 0) | (1 << 8)  # canJoinAllSpaces, fullScreenAuxiliary


def color(code: str) -> Any:
    red, green, blue = (int(code[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return NSColor.colorWithSRGBRed_green_blue_alpha_(red, green, blue, 1)


CARD, TEXT, MUTED, TRACK = "#1e1f20", "#e8eaed", "#a8adb3", "#3c4043"
ACCENT, ACCENT_HOVER, DANGER, DANGER_HOVER = "#8ab4f8", "#aecbfa", "#f28b82", "#f6aea9"
NEUTRAL, NEUTRAL_HOVER, INK = "#3c4043", "#50555a", "#0f1419"


def label(size: float, code: str, bold: bool = False) -> Any:
    field = NSTextField.wrappingLabelWithString_("")
    field.setSelectable_(False)
    field.setFont_(NSFont.boldSystemFontOfSize_(size) if bold else NSFont.systemFontOfSize_(size))
    field.setTextColor_(color(code))
    return field


class AnswerButton(NSView):
    """Counts only a press and a release that both happen on it, both after it became active."""

    def initWithBanner_approved_(self, banner, approved):  # noqa: N802
        self = self.init()
        self.banner, self.approved, self.hovered, self.held = banner, approved, False, None
        self.setWantsLayer_(True)
        self.layer().setCornerRadius_(8)
        self.text = label(13, INK, True)
        self.addSubview_(self.text)
        area = NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(NSMakeRect(0, 0, 0, 0), 0x01 | 0x80 | 0x200, self, None)
        self.addTrackingArea_(area)
        return self

    def acceptsFirstMouse_(self, _event):  # noqa: N802
        return True

    def mouseEntered_(self, _event):  # noqa: N802
        self.hovered = True
        self.banner.paint()

    def mouseExited_(self, _event):  # noqa: N802
        self.hovered = False
        self.banner.paint()

    def mouseDown_(self, _event):  # noqa: N802
        self.held = self.banner.shown if self.banner.armed() else None

    def mouseUp_(self, event):  # noqa: N802
        held, self.held = self.held, None
        spot = self.convertPoint_fromView_(event.locationInWindow(), None)
        size = self.bounds().size
        if held is not None and held is self.banner.shown and 0 <= spot.x < size.width and 0 <= spot.y < size.height:
            self.banner.answer(held, self.approved)


class Banner(NSObject):
    def initWithCapturable_(self, capturable):  # noqa: N802
        self = self.init()
        self.inbox: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self.waiting, self.shown, self.armed_at = [], None, 0.0
        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, WIDTH, 120), _BORDERLESS_NONACTIVATING, NSBackingStoreBuffered, False
        )
        self.panel.setHidesOnDeactivate_(False)
        self.panel.setFloatingPanel_(True)
        self.panel.setLevel_(25)  # above ordinary windows and the menu bar; the line before would lower it
        self.panel.setBecomesKeyOnlyIfNeeded_(True)
        self.panel.setCollectionBehavior_(_EVERY_SPACE)
        self.panel.setOpaque_(False)
        self.panel.setBackgroundColor_(NSColor.clearColor())
        self.panel.setHasShadow_(True)
        self.panel.setTitle_("LiveGravity banner")
        if not capturable:
            self.panel.setSharingType_(0)  # NSWindowSharingNone
        card = self.panel.contentView()
        card.setWantsLayer_(True)
        card.layer().setBackgroundColor_(color(CARD).CGColor())
        card.layer().setCornerRadius_(14)
        card.layer().setMasksToBounds_(True)
        self.picture = NSImageView.alloc().init()
        self.title, self.action, self.where, self.clock = label(11, MUTED), label(16, TEXT, True), label(11, MUTED), label(11, MUTED)
        self.yes = AnswerButton.alloc().initWithBanner_approved_(self, True)
        self.no = AnswerButton.alloc().initWithBanner_approved_(self, False)
        self.track, self.bar = NSView.alloc().init(), NSView.alloc().init()
        for strip, code in ((self.track, TRACK), (self.bar, ACCENT)):
            strip.setWantsLayer_(True)
            strip.layer().setBackgroundColor_(color(code).CGColor())
        for part in (self.picture, self.title, self.action, self.where, self.clock, self.yes, self.no, self.track, self.bar):
            card.addSubview_(part)
        return self

    @objc.python_method
    def armed(self):
        return self.shown is not None and time.monotonic() >= self.armed_at

    @objc.python_method
    def paint(self):
        danger = bool(self.shown and self.shown.get("danger"))
        main, main_hover = (DANGER, DANGER_HOVER) if danger else (ACCENT, ACCENT_HOVER)
        self.bar.layer().setBackgroundColor_(color(main).CGColor())
        for button, plain, hover, ink in ((self.yes, main, main_hover, INK), (self.no, NEUTRAL, NEUTRAL_HOVER, TEXT)):
            back = (hover if button.hovered else plain) if self.armed() else TRACK
            button.layer().setBackgroundColor_(color(back).CGColor())
            button.text.setTextColor_(color(ink if self.armed() else MUTED))

    @objc.python_method
    def answer(self, ask, approved):
        self.waiting = [a for a in self.waiting if a is not ask]
        self.refresh()  # off the screen before the action starts
        self.emit({"answer": ask["id"], "approved": approved})

    @objc.python_method
    def emit(self, message):
        sys.stdout.write(json.dumps(message) + "\n")
        sys.stdout.flush()

    @objc.python_method
    def refresh(self):
        head = self.waiting[0] if self.waiting else None
        if head is None:
            self.shown = None
            self.panel.orderOut_(None)
        elif head is not self.shown:
            self.shown = head
            self.show(head)

    @objc.python_method
    def show(self, ask):
        self.armed_at = time.monotonic() + 3600
        image = None
        if ask.get("image"):
            data = base64.b64decode(str(ask["image"]).partition(",")[2])
            image = NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(data, len(data)))
        self.picture.setHidden_(image is None)
        left = PAD
        if image is not None:
            self.picture.setImage_(image)
            left += SIDE + 16
        room = WIDTH - left - PAD
        lines = []
        for part, key in ((self.where, "where"), (self.action, "action"), (self.title, "title")):  # AppKit counts from the bottom
            text = str(ask.get(key) or "")
            part.setStringValue_(text)
            part.setHidden_(not text)
            part.setPreferredMaxLayoutWidth_(room)
            lines.append((part, part.sizeThatFits_((room, 1000)).height if text else 0))
        y = 4 + 14
        x = left
        for button, key in ((self.yes, "yes"), (self.no, "no")):
            button.text.setStringValue_(str(ask.get(key) or key))
            size = button.text.fittingSize()
            button.setFrame_(NSMakeRect(x, y, size.width + 44, 34))
            button.text.setFrame_(NSMakeRect(22, (34 - size.height) / 2, size.width + 2, size.height))
            x += size.width + 44 + 10
        self.clock.setFrame_(NSMakeRect(WIDTH - PAD - 44, y + 8, 44, 16))
        y += 34 + 12
        for part, height in lines:
            part.setFrame_(NSMakeRect(left, y, room, height))
            y += height + (2 if height else 0)
        height = max(y + 12, SIDE + 2 * PAD if image is not None else 0)
        self.picture.setFrame_(NSMakeRect(PAD, (height - SIDE) / 2, SIDE, SIDE))
        self.track.setFrame_(NSMakeRect(0, 0, WIDTH, 4))
        screen = NSScreen.screens()[0].frame()
        x, top = (screen.size.width - WIDTH) / 2, MARGIN_TOP
        spot = ask.get("avoid")
        if spot and x - 40 <= spot[0] <= x + WIDTH + 40 and spot[1] <= top + height + 40:
            top = screen.size.height - height - 110  # never hide what is being asked about
        self.panel.setFrame_display_(NSMakeRect(x, screen.size.height - top - height, WIDTH, height), True)
        self.paint()
        self.count()
        self.panel.orderFrontRegardless()
        self.armed_at = time.monotonic() + ARM_SECONDS  # from when it can be seen, not from when it was asked
        if ask.get("sound", True) and (chime := NSSound.soundNamed_("Glass")):
            chime.play()

    @objc.python_method
    def left_of(self, ask):
        return float(ask["received"] + (ask.get("seconds") or 60) - time.monotonic())

    @objc.python_method
    def count(self):
        if self.shown:
            left = max(0.0, self.left_of(self.shown))
            self.bar.setFrame_(NSMakeRect(0, 0, WIDTH * left / (self.shown.get("seconds") or 60), 4))
            self.clock.setStringValue_(f"{left:.0f} s")

    def tick_(self, _timer):  # noqa: N802
        try:
            while True:
                message = self.inbox.get_nowait()
                if message is None:
                    os._exit(0)  # LiveGravity is gone
                if "ask" in message:
                    self.waiting.append({**message["ask"], "received": time.monotonic()})
                    self.refresh()
                elif "dismiss" in message:
                    self.waiting = [a for a in self.waiting if a["id"] != message["dismiss"]]
                    self.refresh()
                    self.emit({"hidden": True})
        except queue.Empty:
            pass
        self.waiting = [a for a in self.waiting if self.left_of(a) > -1]  # safety net: normally it is dismissed
        self.refresh()
        if self.shown:
            self.count()
            self.paint()

    @objc.python_method
    def listen(self):
        for line in sys.stdin:
            try:
                self.inbox.put(json.loads(line))
            except ValueError:
                continue
        self.inbox.put(None)


def main() -> None:
    sys.stdin.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(1)  # no icon in the Dock, never in front
    banner = Banner.alloc().initWithCapturable_("--capturable" in sys.argv)
    threading.Thread(target=banner.listen, daemon=True).start()
    NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(0.05, banner, "tick:", None, True)
    app.run()


if __name__ == "__main__":
    main()
