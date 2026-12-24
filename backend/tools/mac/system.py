"""macOS itself: installed apps, sound, brightness, media, settings, window layout and the health check of `system`."""

from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import Quartz as Q
from AppKit import NSEvent, NSFileManager, NSScreen, NSWorkspace

from backend.tools.mac import ax, windows


def run(*command: str, timeout: float = 12) -> str:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL, check=False).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


# ------------------------------------------------------------------ installed apps

_APP_FOLDERS = ("/Applications", "/System/Applications", "/System/Applications/Utilities", "/Applications/Utilities", "~/Applications")


def installed_apps() -> list[tuple[str, str]]:
    """(name, path): each app once with its own name and, if different, once with the one shown in the user's language."""
    manager = NSFileManager.defaultManager()
    found: list[tuple[str, str]] = [("Finder", "/System/Library/CoreServices/Finder.app")]
    for folder in _APP_FOLDERS:
        base = Path(folder).expanduser()
        for path in [*base.glob("*.app"), *base.glob("*/*.app")] if base.is_dir() else []:
            shown = str(manager.displayNameAtPath_(str(path))).removesuffix(".app")
            found += [(name, str(path)) for name in dict.fromkeys((shown, path.stem))]
    return found


def open_with_mac(*what: str) -> None:
    done = subprocess.run(["/usr/bin/open", *what], capture_output=True, text=True, timeout=30, check=False)
    if done.returncode:
        raise ValueError(f"macOS could not open it: {done.stderr.strip()[:200]}")


# ------------------------------------------------------------------ sound


def sound() -> dict[str, Any]:
    said = run("/usr/bin/osascript", "-e", "get volume settings")
    number = {k: int(v) for k, v in re.findall(r"(\w+) volume:(\d+)", said)}
    return {"output": number.get("output"), "input": number.get("input"), "muted": "output muted:true" in said}


def _set_sound(what: str) -> None:
    run("/usr/bin/osascript", "-e", f"set volume {what}")


def volume(action: str, value: int | None) -> dict[str, Any]:
    before = sound()
    now, wanted, wanted_mute = before["output"], before["output"], before["muted"]
    if now is None:
        return {"status": "error", "error": "The volume of this output (often a monitor) is not controlled by the Mac: use its own buttons."}
    if action == "volume":
        if value is not None:
            wanted, wanted_mute = max(0, min(100, value)), False
    elif action in {"volume_up", "volume_down"}:
        step = abs(value) if value else 10
        wanted = max(0, min(100, now + (step if action == "volume_up" else -step)))
        wanted_mute = False if action == "volume_up" else wanted_mute
    else:
        wanted_mute = action == "mute"
    if wanted != now:
        _set_sound(f"output volume {wanted}")
    if wanted_mute != before["muted"]:
        _set_sound(f"output muted {str(wanted_mute).lower()}")
    after = sound()
    level, muted = after["output"] or 0, after["muted"]
    ok = abs(level - wanted) <= 4 and muted == wanted_mute  # some devices only have 16 steps
    result: dict[str, Any] = {"status": "ok" if ok else "error", "verified": ok, "volume": level, "muted": muted, "volume_before": now}
    if level < 10 or muted:
        result["note"] = "Your own voice comes from the same speakers: the user may not hear you."
    return result


def microphone_level(level: float | None = None) -> float | None:
    before = sound()["input"]
    if before is None:
        return None
    if level is not None:
        _set_sound(f"input volume {round(max(0.0, min(1.0, level)) * 100)}")
    return before / 100


class MicrophoneMeter(threading.Thread):
    """How loud the microphone is. macOS tells it only to those who record, so this records into nothing."""

    EVERY = 0.05

    def __init__(self, tell: Callable[[float, float], None]) -> None:
        super().__init__(daemon=True, name="microphone-meter")
        self._tell, self._over = tell, threading.Event()

    def stop(self) -> None:
        self._over.set()

    def run(self) -> None:
        import AVFoundation as AV
        from Foundation import NSURL

        settings = {AV.AVFormatIDKey: 1633772320, AV.AVSampleRateKey: 16000.0, AV.AVNumberOfChannelsKey: 1}  # kAudioFormatMPEG4AAC
        recorder, error = AV.AVAudioRecorder.alloc().initWithURL_settings_error_(NSURL.fileURLWithPath_("/dev/null"), settings, None)
        if recorder is None:
            print(f"Microphone level not available: {error}")
            return
        recorder.setMeteringEnabled_(True)
        if not recorder.record():
            print("Microphone level not available: macOS did not allow it")
            return
        before = time.monotonic()
        while not self._over.wait(self.EVERY):
            now = time.monotonic()
            recorder.updateMeters()
            self._tell(min(1.0, 10 ** (recorder.peakPowerForChannel_(0) / 20)), now - before)
            before = now
        recorder.stop()


# ------------------------------------------------------------------ screen, media, settings


def brightness(value: int | None) -> dict[str, Any]:
    try:
        lib = ctypes.CDLL("/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices")
        display, level = Q.CGMainDisplayID(), ctypes.c_float(-1)
        lib.DisplayServicesSetBrightness.argtypes = [ctypes.c_uint32, ctypes.c_float]
        if value is not None:
            lib.DisplayServicesSetBrightness(display, max(5, min(100, value)) / 100)
            time.sleep(0.3)
        failed = lib.DisplayServicesGetBrightness(display, ctypes.byref(level))
    except (OSError, AttributeError):
        failed, level = 1, ctypes.c_float(-1)
    if failed or level.value < 0:
        return {"status": "error", "error": "This screen does not let the Mac change its brightness (usual with external monitors): use its own buttons."}
    now = round(level.value * 100)
    ok = value is None or abs(now - max(5, min(100, value))) <= 5
    return {"status": "ok" if ok else "error", "verified": ok, "brightness": now}


def theme(dark: bool) -> dict[str, Any]:
    try:
        lib = ctypes.CDLL("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight")
        lib.SLSGetAppearanceThemeLegacy.restype = ctypes.c_bool
        lib.SLSSetAppearanceThemeLegacy(ctypes.c_bool(dark))
        time.sleep(0.4)
        ok = bool(lib.SLSGetAppearanceThemeLegacy()) == dark
    except (OSError, AttributeError):
        ok = False
    if not ok:
        run("/usr/bin/osascript", "-e", f'tell application "System Events" to tell appearance preferences to set dark mode to {str(dark).lower()}')
        ok = (run("/usr/bin/defaults", "read", "-g", "AppleInterfaceStyle") == "Dark") == dark
    return {"status": "ok" if ok else "error", "verified": ok, "theme": "dark" if dark else "light"}


_MEDIA_KEYS = {"media_play_pause": 16, "media_next": 17, "media_previous": 18, "media_stop": 16}


def media(action: str) -> dict[str, Any]:
    key = _MEDIA_KEYS[action]
    for state in (0xA, 0xB):  # down, up
        event = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
            14, (0, 0), state << 8, 0, 0, None, 8, (key << 16) | (state << 8), -1
        )
        Q.CGEventPost(Q.kCGHIDEventTap, event.CGEvent())
    return {"status": "ok", "sent": action, "note": "The key was sent to the player: whether something plays depends on it."}


SETTINGS_PAGES: dict[str, str] = {
    "home": "", "display": "com.apple.Displays-Settings.extension", "sound": "com.apple.Sound-Settings.extension",
    "notifications": "com.apple.Notifications-Settings.extension", "battery": "com.apple.Battery-Settings.extension",
    "power": "com.apple.Battery-Settings.extension", "storage": "com.apple.settings.Storage", "bluetooth": "com.apple.BluetoothSettings",
    "printers": "com.apple.Print-Scan-Settings.extension", "mouse": "com.apple.Mouse-Settings.extension",
    "trackpad": "com.apple.Trackpad-Settings.extension", "keyboard": "com.apple.Keyboard-Settings.extension",
    "wifi": "com.apple.wifi-settings-extension", "network": "com.apple.Network-Settings.extension",
    "vpn": "com.apple.NetworkExtensionSettingsUI.NESettingsUIExtension", "wallpaper": "com.apple.Wallpaper-Settings.extension",
    "colors": "com.apple.Appearance-Settings.extension", "taskbar": "com.apple.Desktop-Settings.extension",
    "default_apps": "com.apple.Desktop-Settings.extension", "startup_apps": "com.apple.LoginItems-Settings.extension",
    "accounts": "com.apple.systempreferences.AppleIDSettings", "sign_in": "com.apple.Touch-ID-Settings.extension",
    "date_time": "com.apple.Date-Time-Settings.extension", "language": "com.apple.Localization-Settings.extension",
    "accessibility": "com.apple.Accessibility-Settings.extension",
    "accessibility_privacy": "com.apple.settings.PrivacySecurity.extension?Privacy_Accessibility",
    "screen_privacy": "com.apple.settings.PrivacySecurity.extension?Privacy_ScreenCapture",
    "microphone_privacy": "com.apple.settings.PrivacySecurity.extension?Privacy_Microphone",
    "camera_privacy": "com.apple.settings.PrivacySecurity.extension?Privacy_Camera",
    "software_update": "com.apple.Software-Update-Settings.extension", "security": "com.apple.settings.PrivacySecurity.extension",
    "about": "com.apple.SystemProfiler.AboutExtension",
}  # fmt: skip


def open_settings(page: str) -> None:
    where = SETTINGS_PAGES[page]
    open_with_mac(f"x-apple.systempreferences:{where}") if where else open_with_mac("-a", "System Settings")


def show_desktop() -> dict[str, Any]:
    for app in NSWorkspace.sharedWorkspace().runningApplications():
        if app.activationPolicy() == 0 and str(app.bundleIdentifier()) != "com.apple.finder":
            app.hide()
    time.sleep(0.4)
    left = [w["app"] for w in windows.app_windows() if not w["minimized"] and w["app"] != "Finder"]
    return {"status": "ok" if not left else "warning", **({"still_visible": left[:5]} if left else {})}


# ------------------------------------------------------------------ window layout


def _work_area() -> tuple[int, int, int, int]:
    """The screen without menu bar and Dock. AppKit counts from the bottom."""
    screen = NSScreen.screens()[0]
    whole, free = screen.frame(), screen.visibleFrame()
    top = whole.size.height - free.origin.y - free.size.height
    return round(free.origin.x), round(top), round(free.origin.x + free.size.width), round(top + free.size.height)


def _place(window: Any, box: tuple[int, int, int, int]) -> None:
    left, top, right, bottom = box
    for _ in range(2):  # the size is limited by the position, and the other way round
        ax.put(window, "AXPosition", ax.AXValueCreate(1, (float(left), float(top))))
        ax.put(window, "AXSize", ax.AXValueCreate(2, (float(right - left), float(bottom - top))))


_before: dict[int, tuple[int, int, int, int]] = {}


def arrange_window(hwnd: int, layout: str) -> dict[str, Any]:
    window = ax.window_element(windows.window_pid(hwnd), hwnd)
    if window is None:
        return {"status": "error", "error": "This window cannot be moved by other programs."}
    if layout == "minimize":
        ax.put(window, "AXMinimized", True)
        time.sleep(0.6)
        ok = bool(ax.get(window, "AXMinimized"))
        return {"status": "ok" if ok else "error", "verified": ok, "layout": layout}
    if ax.get(window, "AXFullScreen"):
        ax.put(window, "AXFullScreen", False)
        time.sleep(1.0)
    windows.force_foreground(hwnd)
    left, top, right, bottom = _work_area()
    middle_x, middle_y = (left + right) // 2, (top + bottom) // 2
    now = ax.frame(window) or (left, top, right, bottom)
    places = {
        "maximize": (left, top, right, bottom), "left": (left, top, middle_x, bottom), "right": (middle_x, top, right, bottom),
        "top": (left, top, right, middle_y), "bottom": (left, middle_y, right, bottom), "restore": _before.get(hwnd, now),
    }  # fmt: skip
    if layout not in places:
        raise ValueError(f"layout must be one of {', '.join(['minimize', *places])}.")
    if layout != "restore":
        _before.setdefault(hwnd, now)
    want = places[layout]
    _place(window, want)
    time.sleep(0.2)
    got = ax.frame(window) or (0, 0, 0, 0)
    ok = all(abs(a - b) <= 14 for a, b in zip(got, want, strict=True))
    result: dict[str, Any] = {"status": "ok" if ok else "warning", "verified": ok, "layout": layout}
    if not ok:
        result["warning"] = "The window did not take exactly that size: some programs have a minimum size or fixed steps."
    return result


# ------------------------------------------------------------------ health check


def _machine() -> dict[str, Any]:
    facts: dict[str, Any] = {"windows": f"macOS {run('/usr/bin/sw_vers', '-productVersion')}"}
    if boot := re.search(r"sec = (\d+)", run("/usr/sbin/sysctl", "-n", "kern.boottime")):
        facts["uptime_hours"] = round((time.time() - int(boot.group(1))) / 3600, 1)
    total = int(run("/usr/sbin/sysctl", "-n", "hw.memsize") or 0) / 2**30
    free = re.search(r"free percentage: (\d+)%", run("/usr/bin/memory_pressure", "-Q"))
    if total and free:
        facts.update(memory_total_gb=round(total, 1), memory_free_gb=round(total * int(free.group(1)) / 100, 1))
    disk = os.statvfs("/System/Volumes/Data" if Path("/System/Volumes/Data").is_dir() else "/")
    facts["drives"] = [{"name": "Macintosh HD", "free_gb": round(disk.f_bavail * disk.f_frsize / 1e9, 1), "total_gb": round(disk.f_blocks * disk.f_frsize / 1e9, 1)}]
    smart = re.search(r"SMART Status:\s*(.+)", run("/usr/sbin/diskutil", "info", "disk0"))
    if smart:
        health = {"Verified": "Healthy", "Not Supported": "Unknown"}.get(smart.group(1).strip(), smart.group(1).strip())
        facts["disks"] = [{"name": "disk0", "health": health}]
    return facts


def _battery() -> dict[str, Any]:
    said = run("/usr/bin/pmset", "-g", "batt")
    charge = re.search(r"(\d+)%", said)
    if not charge:
        return {}
    battery: dict[str, Any] = {"percent": int(charge.group(1)), "charging": "AC Power" in said}
    try:
        power = json.loads(run("/usr/sbin/system_profiler", "-json", "SPPowerDataType"))["SPPowerDataType"]
        health = next(p["sppower_battery_health_info"] for p in power if "sppower_battery_health_info" in p)
        battery["capacity_left_percent"] = int(re.sub(r"\D", "", str(health["sppower_battery_health_maximum_capacity"])))
    except (ValueError, KeyError, StopIteration):
        pass
    return {"battery": battery}


def _protection() -> dict[str, Any]:
    facts: dict[str, Any] = {}
    if "disabled" in run("/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate").lower():
        facts["firewall_off"] = ["macOS"]
    if "Off" in run("/usr/bin/fdesetup", "status"):
        facts["disk_not_encrypted"] = True
    waiting = run("/usr/bin/defaults", "read", "/Library/Preferences/com.apple.SoftwareUpdate", "LastRecommendedUpdatesAvailable")
    if waiting.isdigit() and int(waiting):
        facts["updates_waiting"] = int(waiting)
    return facts


def _troubles() -> dict[str, Any]:
    since = datetime.now() - timedelta(days=3)
    crashed: dict[str, int] = {}
    sudden = 0
    for folder in (Path.home() / "Library/Logs/DiagnosticReports", Path("/Library/Logs/DiagnosticReports")):
        try:
            reports = [p for p in folder.iterdir() if p.is_file() and datetime.fromtimestamp(p.stat().st_mtime) > since]
        except OSError:
            continue
        for report in reports:
            if report.name.startswith("panic-") or report.suffix == ".panic":
                sudden += 1
            elif report.suffix == ".ips" and (app := re.match(r"(.+?)-\d{4}-\d\d-\d\d", report.name)):
                crashed[app.group(1)] = crashed.get(app.group(1), 0) + 1
    memory: dict[str, float] = {}
    for line in run("/bin/ps", "-axo", "rss=,comm=").splitlines():
        size, _, path = line.strip().partition(" ")
        app = re.search(r"/([^/]+)\.app/", path)
        name = app.group(1) if app else path.rsplit("/", 1)[-1]
        memory[name] = memory.get(name, 0) + int(size) / 1024
    heaviest = sorted(memory.items(), key=lambda m: -m[1])[:5]
    return {
        "crashes": [{"id": "panic"}] * sudden,
        "app_crashes": [{"app": a, "times": n} for a, n in sorted(crashed.items(), key=lambda c: -c[1])[:5]],
        "heaviest": [{"app": a, "memory_mb": round(mb)} for a, mb in heaviest],
    }


def check_facts() -> dict[str, Any]:
    with ThreadPoolExecutor(max_workers=4) as pool:
        parts = [pool.submit(part) for part in (_machine, _battery, _protection, _troubles)]
        facts: dict[str, Any] = {}
        for part in parts:
            try:
                facts.update(part.result())
            except Exception as exc:
                print(f"Part of the check failed: {type(exc).__name__}: {exc}")
    return facts
