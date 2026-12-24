"""Builds LiveGravity.app and the disk image that carries it. It must run on a Mac:

    python -m pip install -r requirements.txt pyinstaller==6.16.0
    python installer/mac/build_app.py

The result is dist/LiveGravity-<version>-macos-<arm64|intel>.dmg. Settings, skills, memory and logs live in
~/Library/Application Support/LiveGravity, so replacing or removing the app never touches them.

The app is signed without an Apple certificate: macOS lets it start only after the user agrees in its settings. With one, put
its name in MAC_SIGN_IDENTITY.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from backend import __version__  # noqa: E402


def run(*command: str) -> None:
    print("+", *command, flush=True)
    subprocess.run(command, check=True, cwd=ROOT)


def main() -> None:
    build, dist = ROOT / "build", ROOT / "dist"
    build.mkdir(exist_ok=True)
    Image.open(ROOT / "static" / "icon-512.png").convert("RGBA").save(build / "livegravity.icns")
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(ROOT / "installer" / "mac" / "LiveGravity.spec"))
    app = dist / "LiveGravity.app"
    run("codesign", "--force", "--deep", "--sign", os.environ.get("MAC_SIGN_IDENTITY") or "-", str(app))
    run("codesign", "--verify", "--deep", "--strict", str(app))

    chip = "arm64" if platform.machine() == "arm64" else "intel"
    image, folder = dist / f"LiveGravity-{__version__}-macos-{chip}.dmg", build / "disk"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    run("ditto", str(app), str(folder / "LiveGravity.app"))
    (folder / "Applications").symlink_to("/Applications")
    image.unlink(missing_ok=True)
    run("hdiutil", "create", "-volname", "LiveGravity", "-srcfolder", str(folder), "-format", "UDZO", "-ov", str(image))
    print(f"{image.name}: {image.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
