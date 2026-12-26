"""Builds LiveGravity-<version>.msi: a program with its own Python inside, installed for the current user only.

    python -m pip install -r requirements.txt cx_Freeze==8.8.0
    python installer/build_msi.py bdist_msi

The result is in dist/. Settings, skills, memory and logs live in %LOCALAPPDATA%/LiveGravity, so updating or removing the
program never touches them.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cx_Freeze import Executable, setup  # noqa: E402

from backend import __version__  # noqa: E402

NAME = "LiveGravity"
ICON = str(ROOT / "assets" / "livegravity.ico")
# Never change it: Windows uses it to recognise an update of the same program.
UPGRADE_CODE = "{6E1C1E0B-3E0C-4E0E-9B1D-6B0F2B7C4A51}"


def shortcut(ident: str, folder: str) -> tuple[object, ...]:
    return (
        ident, folder, NAME, "TARGETDIR", f"[TARGETDIR]{NAME}.exe", None,
        "Voice assistant that sees and operates your PC", None, None, None, None, "TARGETDIR",
    )  # fmt: skip


build_exe = {
    "packages": [
        "backend", "uvicorn", "websockets", "httptools", "google.genai", "comtypes", "uiautomation", "winrt", "tkinter",
        "anyio", "pyautogui", "certifi", "dateutil", "tzdata",
    ],
    # Namespace packages: the automatic search does not see them, and without them no text could be read from the screen
    "includes": [
        "winrt.windows.foundation", "winrt.windows.foundation.collections", "winrt.windows.globalization",
        "winrt.windows.graphics", "winrt.windows.graphics.imaging", "winrt.windows.media", "winrt.windows.media.ocr",
        "winrt.windows.security", "winrt.windows.security.cryptography", "winrt.windows.storage", "winrt.windows.storage.streams",
    ],
    "excludes": ["pytest", "_pytest", "pip", "setuptools", "wheel", "cx_Freeze", "lxml", "matplotlib", "scipy", "IPython", "numpy.tests", "tkinter.test", "test", "unittest.mock"],
    "include_files": [
        (str(ROOT / "static"), "static"), (str(ROOT / "extension"), "extension"), (str(ROOT / "LICENSE"), "LICENSE.txt"),
        # Empty file that comtypes would otherwise write there at the first start, and that removal would leave behind
        (str(ROOT / "backend" / "tools" / "__init__.py"), "lib/comtypes/gen/__init__.py"),
    ],
    "include_msvcr": True,
    "bin_excludes": ["opencv_videoio_ffmpeg*.dll"],  # video files are never opened: 28 MB less
    "optimize": 0,  # some libraries read their own docstrings
    "zip_include_packages": [],
    "zip_exclude_packages": ["*"],
}  # fmt: skip

bdist_msi = {
    "upgrade_code": UPGRADE_CODE,
    "product_name": NAME,
    "product_version": __version__,
    "all_users": False,
    "initial_target_dir": rf"[LocalAppDataFolder]\Programs\{NAME}",
    "install_icon": ICON,
    "launch_on_finish": True,
    "summary_data": {"author": "Uriel-SG", "comments": "Open-source voice assistant for Windows", "keywords": "assistant, voice, Gemini"},
    "data": {
        "Shortcut": [shortcut("StartMenuShortcut", "ProgramMenuFolder"), shortcut("DesktopShortcut", "DesktopFolder")],
        # Made by the program when the user asks it to start with Windows: it goes away with the program (2 = on removal)
        "RemoveFile": [("StartWithWindows", "TARGETDIR", "LIVEGR~1.LNK|LiveGravity.lnk", "StartupFolder", 2)],
    },
}

setup(
    name=NAME,
    version=__version__,
    description="LiveGravity voice assistant",
    author="Uriel-SG",
    options={"build_exe": build_exe, "bdist_msi": bdist_msi},
    executables=[Executable(str(ROOT / "launcher.py"), base="gui", target_name=NAME, icon=ICON, copyright="MIT License")],
)
