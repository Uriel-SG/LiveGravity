# Read by PyInstaller: see build_app.py, which starts it.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent.parent
sys.path.insert(0, str(ROOT))
from backend import __version__

WHY = {
    "NSMicrophoneUsageDescription": "LiveGravity listens to what you ask it.",
    "NSAppleEventsUsageDescription": "LiveGravity controls other programs when you ask it to.",
}

analysis = Analysis(
    [str(ROOT / "launcher.py")],
    pathex=[str(ROOT)],
    datas=[
        (str(ROOT / "static"), "static"), (str(ROOT / "extension"), "extension"), (str(ROOT / "LICENSE"), "."),
        *collect_data_files("certifi"),
    ],
    hiddenimports=[*collect_submodules("backend"), *collect_submodules("uvicorn"), *collect_submodules("websockets"), "httptools"],
    excludes=["tkinter", "pytest", "matplotlib", "scipy", "IPython", "comtypes", "uiautomation", "winrt", "pyautogui"],
    noarchive=False,
)
program = EXE(PYZ(analysis.pure), analysis.scripts, exclude_binaries=True, name="LiveGravity", console=False, target_arch=None)
app = BUNDLE(
    COLLECT(program, analysis.binaries, analysis.datas, name="LiveGravity"),
    name="LiveGravity.app",
    icon=str(ROOT / "build" / "livegravity.icns"),
    bundle_identifier="com.urielsec.livegravity",
    version=__version__,
    info_plist={
        **WHY,
        "LSUIElement": True,  # its window belongs to the browser: a second icon in the Dock would do nothing
        "LSMinimumSystemVersion": "13.0",
        "NSHighResolutionCapable": True,
        "NSHumanReadableCopyright": "MIT License",
    },
)
