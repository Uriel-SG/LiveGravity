"""Windows itself: installed apps, volume, brightness, media, settings pages, window layout and a health check.

Everything goes through the operating system, not through clicks, and every change is read back.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import re
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.tools import win32
from backend.tools.uia import norm_text

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@contextlib.contextmanager
def com() -> Iterator[Any]:
    """COM must be initialised in each worker thread."""
    if not win32.IS_WINDOWS:
        raise RuntimeError("This is only available on Windows.")
    import comtypes
    import comtypes.client

    comtypes.CoInitialize()
    try:
        yield comtypes
    finally:
        comtypes.CoUninitialize()


def powershell(script: str, timeout: float = 25) -> str:
    utf8 = "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
    done = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", utf8 + script],
        capture_output=True, timeout=timeout, creationflags=_NO_WINDOW, stdin=subprocess.DEVNULL, check=False,
    )  # fmt: skip
    return done.stdout.decode("utf-8", errors="replace").strip()


# ------------------------------------------------------------------ installed apps

# Names people use, in both languages, for apps that Windows lists under one name only.
_APP_NAMES: tuple[frozenset[str], ...] = tuple(
    frozenset(group.split("|"))
    for group in (
        "impostazioni|settings", "orologio|clock|sveglia|allarmi", "calcolatrice|calculator", "blocco note|notepad|block notes",
        "fotocamera|camera|webcam", "foto|photos", "posta|mail|outlook|outlook (new)", "calendario|calendar", "meteo|weather",
        "strumento di cattura|snipping tool", "registratore di suoni|sound recorder", "mappe|maps", "teams|microsoft teams",
        "edge|microsoft edge", "chrome|google chrome", "microsoft store|store", "lettore multimediale|media player",
        "gestione attivita|task manager", "pannello di controllo|control panel", "visualizzatore eventi|event viewer",
        "word|microsoft word", "excel|microsoft excel", "powerpoint|microsoft powerpoint|power point", "telegram|telegram desktop",
        "whatsapp|whatsapp desktop",
        # On a Mac
        "impostazioni|settings|system settings|impostazioni di sistema|preferenze di sistema|system preferences", "note|notes",
        "blocco note|notepad|textedit", "finder|esplora file|file explorer|esplora risorse", "promemoria|reminders", "anteprima|preview",
        "monitoraggio attivita|activity monitor|gestione attivita|task manager", "terminale|terminal", "messaggi|messages", "musica|music",
        "contatti|contacts", "libri|books", "comandi rapidi|shortcuts", "borsa|stocks", "casa|home", "schermo|screen sharing|condivisione schermo",
    )
)  # fmt: skip
_apps: list[tuple[str, str]] = []
_apps_read_at = 0.0
_apps_lock = threading.Lock()


def installed_apps(refresh: bool = False) -> list[tuple[str, str]]:
    """(name, AppID) of everything in the Start menu, Store apps included: those have no shortcut file to look for."""
    global _apps_read_at
    with _apps_lock:
        if _apps and not refresh:
            return list(_apps)
        if win32.IS_MAC:
            _apps[:], _apps_read_at = _mac.installed_apps(), time.monotonic()
            return list(_apps)
        with com() as comtypes:
            shell = comtypes.client.CreateObject("Shell.Application", dynamic=True)
            items = shell.NameSpace("shell:AppsFolder").Items()
            found = [(str(items.Item(i).Name), str(items.Item(i).Path)) for i in range(items.Count)]
        _apps[:] = found
        _apps_read_at = time.monotonic()
        return found


def _app_queries(name: str) -> list[str]:
    needle = re.sub(r"^(?:(?:il|lo|la|i|gli|le|the|app|programma)\s+|l['’]\s*)+", "", norm_text(name))
    others = [n for group in _APP_NAMES if needle in group for n in sorted(group) if n != needle]
    return [needle, *others]


def match_app(name: str, apps: list[tuple[str, str]]) -> tuple[str, str] | None:
    """Exact name first, then whole words. The shortest name wins: 'Excel' and not 'Excel Viewer Tools'."""
    ranked: list[tuple[int, int, int, tuple[str, str]]] = []
    for order, needle in enumerate(q for q in _app_queries(name) if len(q) >= 3):
        for app in apps:
            title = norm_text(app[0])
            if "uninstall" in title or "disinstalla" in title:
                continue
            if title == needle:
                ranked.append((0, order, len(title), app))
            elif order == 0 and re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", title):
                ranked.append((1, order, len(title), app))
    return min(ranked, key=lambda r: r[:3])[3] if ranked else None


def find_app(name: str) -> tuple[str, str] | None:
    try:
        found = match_app(name, installed_apps())
        if found is None and time.monotonic() - _apps_read_at > 30:  # maybe installed a minute ago
            found = match_app(name, installed_apps(refresh=True))
        return found
    except Exception:
        return None


def start_app(app_id: str) -> None:
    if win32.IS_MAC:
        _mac.open_with_mac(app_id)
        return
    os.startfile(f"shell:AppsFolder\\{app_id}")


# ------------------------------------------------------------------ sound


def _endpoint(comtypes: Any, meter: bool = False, role: int = 1, microphone: bool = False) -> Any:
    from ctypes import HRESULT, POINTER, c_float, c_int, c_uint32, c_void_p

    from comtypes import COMMETHOD, GUID, IUnknown

    class IAudioEndpointVolume(IUnknown):
        _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        _methods_ = [
            COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], c_void_p, "n")),
            COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], c_void_p, "n")),
            COMMETHOD([], HRESULT, "GetChannelCount", (["out"], POINTER(c_uint32), "n")),
            COMMETHOD([], HRESULT, "SetMasterVolumeLevel", (["in"], c_float, "db"), (["in"], c_void_p, "ctx")),
            COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float, "level"), (["in"], c_void_p, "ctx")),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(c_float), "db")),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(c_float), "level")),
            COMMETHOD([], HRESULT, "SetChannelVolumeLevel", (["in"], c_uint32, "ch"), (["in"], c_float, "db"), (["in"], c_void_p, "ctx")),
            COMMETHOD([], HRESULT, "SetChannelVolumeLevelScalar", (["in"], c_uint32, "ch"), (["in"], c_float, "l"), (["in"], c_void_p, "ctx")),
            COMMETHOD([], HRESULT, "GetChannelVolumeLevel", (["in"], c_uint32, "ch"), (["out"], POINTER(c_float), "db")),
            COMMETHOD([], HRESULT, "GetChannelVolumeLevelScalar", (["in"], c_uint32, "ch"), (["out"], POINTER(c_float), "l")),
            COMMETHOD([], HRESULT, "SetMute", (["in"], c_int, "mute"), (["in"], c_void_p, "ctx")),
            COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(c_int), "mute")),
        ]

    class IMMDevice(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [
            COMMETHOD(
                [], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], c_uint32, "ctx"),
                (["in"], c_void_p, "params"), (["out"], POINTER(POINTER(IUnknown)), "out"),
            ),
        ]  # fmt: skip

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [
            COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_uint32, "f"), (["in"], c_uint32, "s"), (["out"], POINTER(c_void_p), "d")),
            COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_uint32, "f"), (["in"], c_uint32, "r"), (["out"], POINTER(POINTER(IMMDevice)), "d")),
        ]

    class IAudioMeterInformation(IUnknown):
        _iid_ = GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
        _methods_ = [COMMETHOD([], HRESULT, "GetPeakValue", (["out"], POINTER(c_float), "peak"))]

    wanted = IAudioMeterInformation if meter else IAudioEndpointVolume
    enumerator = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), IMMDeviceEnumerator, 23)
    device = enumerator.GetDefaultAudioEndpoint(1 if meter or microphone else 0, role)
    return device.Activate(wanted._iid_, 23, None).QueryInterface(wanted)


def _volume(action: str, value: int | None) -> dict[str, Any]:
    with com() as comtypes:
        speaker = _endpoint(comtypes)
        now = round(speaker.GetMasterVolumeLevelScalar() * 100)
        wanted_level, wanted_mute = now, bool(speaker.GetMute())
        if action == "volume":
            if value is not None:
                wanted_level, wanted_mute = max(0, min(100, value)), False
        elif action in {"volume_up", "volume_down"}:
            step = abs(value) if value else 10
            wanted_level = max(0, min(100, now + (step if action == "volume_up" else -step)))
            wanted_mute = False if action == "volume_up" else wanted_mute
        else:
            wanted_mute = action == "mute"
        speaker.SetMasterVolumeLevelScalar(wanted_level / 100, None)
        speaker.SetMute(int(wanted_mute), None)
        level, muted = round(speaker.GetMasterVolumeLevelScalar() * 100), bool(speaker.GetMute())
        ok = abs(level - wanted_level) <= 1 and muted == wanted_mute
        del speaker  # released while COM is still initialised
    result: dict[str, Any] = {"status": "ok" if ok else "error", "verified": ok, "volume": level, "muted": muted, "volume_before": now}
    if level < 10 or muted:
        result["note"] = "Your own voice comes from the same speakers: the user may not hear you."
    return result


def unmute() -> None:
    """A voice message is said through the speakers: muted, or almost, it would be empty."""
    try:
        now = _volume("volume", None)
        if now["muted"] or now["volume"] < 20:
            _volume("volume", max(40, now["volume"]))
    except Exception:
        pass  # no speakers: the recording itself will tell


def microphone_level(level: float | None = None) -> float | None:
    """Input level of the microphone set in Windows, 0 to 1; given one, sets it and returns the one before. The assistant's
    voice crosses the room to get there, and not every chat program raises what it records."""
    try:
        with com() as comtypes:
            microphone = _endpoint(comtypes, role=0, microphone=True)
            before = float(microphone.GetMasterVolumeLevelScalar())
            if level is not None:
                microphone.SetMasterVolumeLevelScalar(max(0.0, min(1.0, level)), None)
            del microphone
            return before
    except Exception:
        return None


class MicrophoneMeter(threading.Thread):
    """How loud the microphone is, as Windows measures it for the program that is recording. No audio is received here."""

    EVERY = 0.05

    def __init__(self, tell: Callable[[float, float], None]) -> None:
        super().__init__(daemon=True, name="microphone-meter")
        self._tell, self._over = tell, threading.Event()

    def stop(self) -> None:
        self._over.set()

    def run(self) -> None:
        try:
            with com() as comtypes:
                meters = []
                for role in (0, 2):  # the usual microphone and the one for calls
                    try:
                        meters.append(_endpoint(comtypes, meter=True, role=role))
                    except Exception:
                        continue
                before = time.monotonic()
                while not self._over.wait(self.EVERY):
                    now = time.monotonic()
                    self._tell(max((m.GetPeakValue() for m in meters), default=0.0), now - before)
                    before = now
                meters.clear()  # released while COM is still initialised
        except Exception as exc:
            print(f"Microphone level not available: {type(exc).__name__}")


# ------------------------------------------------------------------ screen, media, settings


def _brightness(value: int | None) -> dict[str, Any]:
    change = ""
    if value is not None:
        change = (
            "Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop | "
            f"Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1;Brightness={max(5, min(100, value))}}} | Out-Null;"
            "Start-Sleep -Milliseconds 300;"
        )
    out = powershell(f"try{{{change}(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop).CurrentBrightness}}catch{{'none'}}")
    if not out.split("\n")[0].strip().isdigit():
        return {"status": "error", "error": "This screen does not let Windows change its brightness (usual with external monitors): use its own buttons."}
    now = int(out.split("\n")[0])
    ok = value is None or abs(now - max(5, min(100, value))) <= 5
    return {"status": "ok" if ok else "error", "verified": ok, "brightness": now}


def _theme(dark: bool) -> dict[str, Any]:
    import winreg

    path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    names = ("AppsUseLightTheme", "SystemUsesLightTheme")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_ALL_ACCESS) as key:
        for name in names:
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 0 if dark else 1)
        ok = all(winreg.QueryValueEx(key, name)[0] == (0 if dark else 1) for name in names)
    result = ctypes.c_size_t(0)
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 0x0002, 800, ctypes.byref(result))
    return {"status": "ok" if ok else "error", "verified": ok, "theme": "dark" if dark else "light"}


def _screenshot() -> dict[str, Any]:
    from backend.tools import desktop, files

    image = desktop.grab_screen()
    if image is None:
        return {"status": "error", "error": "The screen could not be captured."}
    folder = files.known_folder("pictures") / "Screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"LiveGravity {datetime.now():%Y-%m-%d %H.%M.%S}.png"
    image.save(path)
    return {"status": "ok", "verified": path.is_file(), "file": str(path)}


SETTINGS_PAGES: dict[str, str] = {
    "home": "", "display": "display", "sound": "sound", "notifications": "notifications", "battery": "batterysaver",
    "power": "powersleep", "storage": "storagesense", "bluetooth": "bluetooth", "printers": "printers", "mouse": "mousetouchpad",
    "wifi": "network-wifi", "network": "network", "vpn": "network-vpn", "proxy": "network-proxy", "airplane_mode": "network-airplanemode",
    "wallpaper": "personalization-background", "colors": "colors", "taskbar": "taskbar", "apps": "appsfeatures",
    "default_apps": "defaultapps", "startup_apps": "startupapps", "accounts": "yourinfo", "sign_in": "signinoptions",
    "date_time": "dateandtime", "language": "regionlanguage", "accessibility": "easeofaccess", "microphone_privacy": "privacy-microphone",
    "camera_privacy": "privacy-webcam", "windows_update": "windowsupdate", "security": "windowsdefender", "about": "about",
}  # fmt: skip
_MEDIA_KEYS = {"media_play_pause": 0xB3, "media_next": 0xB0, "media_previous": 0xB1, "media_stop": 0xB2}
SYSTEM_ACTIONS = [
    "volume", "volume_up", "volume_down", "mute", "unmute", "brightness", *_MEDIA_KEYS, "dark_theme", "light_theme",
    "screenshot", "show_desktop", "open_settings",
]  # fmt: skip


def system_control(action: str, value: int | None = None, page: str = "") -> dict[str, Any]:
    act = norm_text(action).replace(" ", "_")
    number = None if value is None else int(value)
    if act in {"volume", "volume_up", "volume_down", "mute", "unmute"}:
        return _volume(act, number)
    if act == "brightness":
        return _brightness(number)
    if act in _MEDIA_KEYS:
        if win32.IS_MAC:
            return _mac.media(act)
        for flags in (0x1, 0x3):  # extended key down, then up
            ctypes.windll.user32.keybd_event(_MEDIA_KEYS[act], 0, flags, 0)
        return {"status": "ok", "sent": act, "note": "The key was sent to the player: whether something plays depends on it."}
    if act in {"dark_theme", "light_theme"}:
        return _theme(act == "dark_theme")
    if act == "screenshot":
        return _screenshot()
    if act == "show_desktop":
        if win32.IS_MAC:
            return _mac.show_desktop()
        with com() as comtypes:
            comtypes.client.CreateObject("Shell.Application", dynamic=True).MinimizeAll()
        return {"status": "ok"}
    if act == "open_settings":
        from backend.tools import desktop

        key = norm_text(page).replace(" ", "_") or "home"
        if key not in SETTINGS_PAGES:
            raise ValueError(f"Unknown settings page. Available: {', '.join(SETTINGS_PAGES)}.")
        if win32.IS_MAC:
            return desktop.launch("settings", key, lambda: _mac.open_settings(key), ("System Settings", "Impostazioni di Sistema"))
        uri = f"ms-settings:{SETTINGS_PAGES[key]}"
        return desktop.launch("settings", key, lambda: os.startfile(uri), ("Impostazioni", "Settings"))
    raise ValueError(f"Unknown action. Available: {', '.join(SYSTEM_ACTIONS)}.")


# ------------------------------------------------------------------ window layout

LAYOUTS = ["maximize", "minimize", "restore", "left", "right", "top", "bottom"]


def _work_area() -> tuple[int, int, int, int]:
    from ctypes import wintypes

    rect = wintypes.RECT()
    ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
    return rect.left, rect.top, rect.right, rect.bottom


def arrange_window(hwnd: int, layout: str) -> dict[str, Any]:
    from ctypes import wintypes

    if layout not in LAYOUTS:
        raise ValueError(f"layout must be one of {', '.join(LAYOUTS)}.")
    user32 = ctypes.windll.user32
    handle = wintypes.HWND(hwnd)
    if layout in {"maximize", "minimize", "restore"}:
        user32.ShowWindow(handle, {"maximize": 3, "minimize": 6, "restore": 9}[layout])
        time.sleep(0.15)
        ok = bool({"maximize": user32.IsZoomed, "minimize": user32.IsIconic}.get(layout, lambda _h: not user32.IsIconic(handle))(handle))
        if layout != "minimize":
            win32.force_foreground(hwnd)
        return {"status": "ok" if ok else "error", "verified": ok, "layout": layout}
    left, top, right, bottom = _work_area()
    middle_x, middle_y = (left + right) // 2, (top + bottom) // 2
    want = {
        "left": (left, top, middle_x, bottom), "right": (middle_x, top, right, bottom),
        "top": (left, top, right, middle_y), "bottom": (left, middle_y, right, bottom),
    }[layout]  # fmt: skip
    user32.ShowWindow(handle, 9)
    # Windows 10 and 11 add an invisible border of about 7 px around each window: compensate for it.
    real, visible = win32.window_rect(hwnd), win32.visible_rect(hwnd)
    edge = [v - r for v, r in zip(visible, real, strict=True)] if real and visible else [0, 0, 0, 0]
    x, y, x2, y2 = (w - e for w, e in zip(want, edge, strict=True))
    user32.SetWindowPos(handle, None, x, y, x2 - x, y2 - y, 0x0014)  # no z-order change, no activation
    win32.force_foreground(hwnd)
    time.sleep(0.15)
    now = win32.visible_rect(hwnd) or (0, 0, 0, 0)
    ok = all(abs(a - b) <= 12 for a, b in zip(now, want, strict=True))
    result: dict[str, Any] = {"status": "ok" if ok else "warning", "verified": ok, "layout": layout}
    if not ok:
        result["warning"] = "The window did not take exactly that size: some programs have a minimum size."
    return result


# ------------------------------------------------------------------ health check

# Three scripts side by side: one after the other they take 8 seconds.
_CHECK_SCRIPTS = (
    r"""
$os=Get-CimInstance Win32_OperatingSystem
$r.windows="$($os.Caption) $($os.BuildNumber)"
$r.uptime_hours=[math]::Round(((Get-Date)-$os.LastBootUpTime).TotalHours,1)
$r.memory_total_gb=[math]::Round($os.TotalVisibleMemorySize/1MB,1)
$r.memory_free_gb=[math]::Round($os.FreePhysicalMemory/1MB,1)
$r.drives=@(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3'|%{@{name=$_.DeviceID;free_gb=[math]::Round($_.FreeSpace/1GB,1);total_gb=[math]::Round($_.Size/1GB,1)}})
$r.disks=@(Get-PhysicalDisk|%{@{name=$_.FriendlyName;health="$($_.HealthStatus)"}})
$b=Get-CimInstance Win32_Battery|Select -First 1
if($b){$r.battery=@{percent=$b.EstimatedChargeRemaining;charging=($b.BatteryStatus -ne 1)}
 $full=(Get-CimInstance -Namespace root/wmi -ClassName BatteryFullChargedCapacity|Select -First 1).FullChargedCapacity
 $design=(Get-CimInstance -Namespace root/wmi -ClassName BatteryStaticData|Select -First 1).DesignedCapacity
 if($full -and $design){$r.battery.capacity_left_percent=[math]::Round(100*$full/$design)}}
$r.devices_with_errors=@(Get-CimInstance Win32_PnPEntity -Filter 'ConfigManagerErrorCode<>0'|?{$_.ConfigManagerErrorCode -notin 22,45}|Select -First 8|%{@{name="$($_.Name)";code=$_.ConfigManagerErrorCode}})
$r.sound_devices=@(Get-CimInstance Win32_SoundDevice|?{$_.Status -eq 'OK'}).Count
""",
    r"""
$d=Get-MpComputerStatus
if($d){$r.antivirus=@{real_time=$d.RealTimeProtectionEnabled;definitions_age_days=$d.AntivirusSignatureAge;last_quick_scan_days=$d.QuickScanAge}}
$r.antivirus_products=@(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct|%{$_.displayName})
$r.firewall_off=@(Get-NetFirewallProfile|?{$_.Enabled -eq 'False'}|%{$_.Name})
""",
    r"""
$r.restart_pending=(Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired') -or (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending')
$h=Get-HotFix|?{$_.InstalledOn}|Sort InstalledOn -Descending|Select -First 1
if($h){$r.last_update_days=[math]::Floor(((Get-Date)-$h.InstalledOn).TotalDays)}
""",
    r"""
$since=(Get-Date).AddDays(-3)
$r.crashes=@(Get-WinEvent -FilterHashtable @{LogName='System';Id=41,1001,6008;StartTime=$since} -MaxEvents 20|?{$_.ProviderName -match 'Kernel-Power|WER-SystemErrorReporting|EventLog'}|%{@{when=$_.TimeCreated.ToString('yyyy-MM-dd HH:mm');id=$_.Id}})
$r.app_crashes=@(Get-WinEvent -FilterHashtable @{LogName='Application';ProviderName='Application Error';StartTime=$since} -MaxEvents 60|Group-Object {$_.Properties[0].Value}|Sort Count -Descending|Select -First 5|%{@{app=$_.Name;times=$_.Count}})
$r.disk_errors=@(Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='disk','Ntfs','Microsoft-Windows-Ntfs';Level=1,2;StartTime=$since} -MaxEvents 20).Count
$r.heaviest=@(Get-Process|Group-Object ProcessName|?{$_.Name -notin 'svchost','Memory Compression','System'}|%{@{app=$_.Name;memory_mb=[math]::Round(($_.Group|Measure-Object WorkingSet64 -Sum).Sum/1MB)}}|Sort {$_.memory_mb} -Descending|Select -First 5)
$r.cpu_percent=(Get-CimInstance Win32_Processor|Measure-Object LoadPercentage -Average).Average
""",
)


def _run_check(script: str) -> dict[str, Any]:
    wrapped = f"$ErrorActionPreference='SilentlyContinue';$r=[ordered]@{{}};{script}\n$r|ConvertTo-Json -Depth 4 -Compress"
    try:
        raw = powershell(wrapped, timeout=40)
        return json.loads(raw[raw.index("{") :])
    except (subprocess.TimeoutExpired, ValueError):
        return {}


def _network_check() -> dict[str, Any]:
    """Three separate questions, because the remedy is different: is there a network, internet, name resolution?"""
    import socket

    def reach(host: str, port: int) -> float | None:
        started = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=2.5):
                return round((time.perf_counter() - started) * 1000)
        except OSError:
            return None

    direct = reach("1.1.1.1", 443) or reach("8.8.8.8", 443)
    named = reach("www.microsoft.com", 443) or reach("www.google.com", 443)
    return {"internet": direct is not None or named is not None, "names": named is not None, "response_ms": direct or named}


def find_problems(facts: dict[str, Any], language: str = "en") -> list[str]:
    """What deserves attention, worst first, in words the user understands."""
    it = language == "it"
    out: list[str] = []

    def add(italian: str, english: str) -> None:
        out.append(italian if it else english)

    network = facts.get("network") or {}
    if network and not network.get("internet"):
        add("Internet non è raggiungibile.", "The internet cannot be reached.")
    elif network and not network.get("names"):
        add("La rete c'è, ma i nomi dei siti non vengono risolti (problema DNS).", "Connected, but site names are not resolved (DNS problem).")
    for disk in facts.get("disks") or []:
        if disk.get("health") and disk["health"] not in {"Healthy", "Unknown", "0"}:
            add(f"Il disco {disk['name']} segnala problemi: fare subito una copia dei dati.", f"Disk {disk['name']} reports problems: back up now.")
    if facts.get("disk_errors"):
        add(f"{facts['disk_errors']} errori del disco negli ultimi 3 giorni.", f"{facts['disk_errors']} disk errors in the last 3 days.")
    for drive in facts.get("drives") or []:
        if drive.get("total_gb") and (drive["free_gb"] < 10 or drive["free_gb"] / drive["total_gb"] < 0.08):
            add(f"Poco spazio su {drive['name']}: {drive['free_gb']} GB liberi.", f"Little space on {drive['name']}: {drive['free_gb']} GB free.")
    crashes = facts.get("crashes") or []
    if crashes:
        add(f"{len(crashes)} arresti anomali o riavvii improvvisi negli ultimi 3 giorni.", f"{len(crashes)} crashes or sudden restarts in the last 3 days.")
    antivirus = facts.get("antivirus") or {}
    others = [p for p in facts.get("antivirus_products") or [] if "defender" not in str(p).lower()]
    if antivirus and not antivirus.get("real_time") and not others:
        add("La protezione antivirus in tempo reale è spenta.", "Real-time antivirus protection is off.")
    elif antivirus.get("real_time") and (antivirus.get("definitions_age_days") or 0) > 7:
        add("Le definizioni dell'antivirus sono vecchie di oltre una settimana.", "Antivirus definitions are more than a week old.")
    if facts.get("firewall_off"):
        add(f"Firewall spento per: {', '.join(facts['firewall_off'])}.", f"Firewall off for: {', '.join(facts['firewall_off'])}.")
    for device in facts.get("devices_with_errors") or []:
        add(f"Il dispositivo «{device['name']}» non funziona (codice {device['code']}).", f"Device “{device['name']}” is not working (code {device['code']}).")
    total, free = facts.get("memory_total_gb") or 0, facts.get("memory_free_gb") or 0
    if total and free / total < 0.1:
        heavy = (facts.get("heaviest") or [{}])[0].get("app", "")
        add(f"Memoria quasi piena: {free} GB liberi su {total}. Il programma più pesante è {heavy}.", f"Memory almost full: {free} of {total} GB free. The heaviest program is {heavy}.")
    battery = facts.get("battery") or {}
    if (battery.get("capacity_left_percent") or 100) < 60:
        add(f"La batteria tiene solo il {battery['capacity_left_percent']}% della carica originale.", f"The battery holds only {battery['capacity_left_percent']}% of its original charge.")
    if facts.get("updates_waiting"):
        add(f"Aggiornamenti di macOS da installare: {facts['updates_waiting']}.", f"macOS updates to install: {facts['updates_waiting']}.")
    if facts.get("disk_not_encrypted"):
        add("FileVault è spento: chi prende il Mac può leggere i dati.", "FileVault is off: whoever takes the Mac can read the data.")
    if facts.get("restart_pending"):
        add("Windows aspetta un riavvio per finire gli aggiornamenti.", "Windows is waiting for a restart to finish updating.")
    if (facts.get("last_update_days") or 0) > 45:
        add(f"Nessun aggiornamento di Windows da {facts['last_update_days']} giorni.", f"No Windows update for {facts['last_update_days']} days.")
    for app in facts.get("app_crashes") or []:
        if app.get("times", 0) >= 3:
            add(f"{app['app']} si è chiuso da solo {app['times']} volte in 3 giorni.", f"{app['app']} crashed {app['times']} times in 3 days.")
    if facts.get("sound_devices") == 0:
        add("Nessun dispositivo audio funzionante.", "No working audio device.")
    if (facts.get("uptime_hours") or 0) > 24 * 14:
        days = round(facts["uptime_hours"] / 24)
        what = "Mac" if win32.IS_MAC else "PC"
        add(f"Il {what} è acceso da {days} giorni: un riavvio può aiutare.", f"The {what} has been on for {days} days: a restart may help.")
    return out


def pc_check(language: str = "en") -> dict[str, Any]:
    """Reads only, changes nothing."""
    with ThreadPoolExecutor(max_workers=len(_CHECK_SCRIPTS) + 1) as pool:
        network = pool.submit(_network_check)
        parts = [_mac.check_facts()] if win32.IS_MAC else list(pool.map(_run_check, _CHECK_SCRIPTS))
    facts: dict[str, Any] = {k: v for part in parts for k, v in part.items()}
    if not facts:
        return {"status": "error", "error": "Windows did not return the diagnostic data."}
    facts["network"] = network.result()
    problems = find_problems(facts, language)
    return {
        "status": "ok",
        "problems": problems,
        "facts": facts,
        "note": "Tell the problems first, in order, then one sentence on the rest. Nothing was changed: propose the remedy and "
        "ask before applying it."
        if problems
        else "No problem found in what was checked: disks, space, memory, network, antivirus, firewall, devices, crashes, updates.",
    }


def user_folder(path: str | Path) -> str:
    """Path without the account name, to be read aloud."""
    return str(path).replace(str(Path.home()), "~")


if win32.IS_MAC:
    from backend.tools.mac import system as _mac

    _volume, _brightness, _theme, microphone_level = _mac.volume, _mac.brightness, _mac.theme, _mac.microphone_level
    MicrophoneMeter, SETTINGS_PAGES, arrange_window = _mac.MicrophoneMeter, _mac.SETTINGS_PAGES, _mac.arrange_window
