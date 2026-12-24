"""Screenshots of the main screen, in points."""

from __future__ import annotations

import subprocess
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import Quartz as Q
from PIL import Image


def _pixels(image: Any) -> np.ndarray:
    width, height, row = Q.CGImageGetWidth(image), Q.CGImageGetHeight(image), Q.CGImageGetBytesPerRow(image)
    data = np.frombuffer(bytes(Q.CGDataProviderCopyData(Q.CGImageGetDataProvider(image))), dtype=np.uint8)
    bgra = data[: row * height].reshape(height, row // 4, 4)[:, :width]
    return cv2.cvtColor(bgra, cv2.COLOR_BGRA2RGB)


def _direct() -> np.ndarray | None:
    image = Q.CGDisplayCreateImage(Q.CGMainDisplayID())
    return _pixels(image) if image is not None else None


def _with_kit() -> np.ndarray | None:
    """The newer way, for a macOS that should drop the one above."""
    import ScreenCaptureKit as Kit

    def wait(ask: Callable[[Any], None]) -> Any:
        done, box = threading.Event(), [None]

        def answer(value: Any, _error: Any) -> None:
            box[0] = value
            done.set()

        ask(answer)
        done.wait(4)
        return box[0]

    content = wait(Kit.SCShareableContent.getShareableContentWithCompletionHandler_)
    main = next((d for d in (content.displays() if content else []) if d.displayID() == Q.CGMainDisplayID()), None)
    if main is None:
        return None
    what = Kit.SCContentFilter.alloc().initWithDisplay_excludingWindows_(main, [])
    settings = Kit.SCStreamConfiguration.alloc().init()
    settings.setWidth_(main.width())
    settings.setHeight_(main.height())
    settings.setShowsCursor_(False)
    image = wait(lambda answer: Kit.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(what, settings, answer))
    return _pixels(image) if image is not None else None


def _with_program() -> np.ndarray | None:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "screen.png"
        subprocess.run(["/usr/sbin/screencapture", "-x", "-m", str(path)], capture_output=True, timeout=8, check=False)
        return np.asarray(Image.open(path).convert("RGB")) if path.is_file() else None


_ways = [_direct, _with_kit, _with_program]


def native() -> np.ndarray | None:
    """Every pixel of the screen: on a Retina one they are twice the points in each direction."""
    for way in list(_ways):
        try:
            found = way()
        except Exception:
            found = None
        if found is not None:
            if way is not _ways[0]:  # the one that works is tried first from now on
                _ways.remove(way)
                _ways.insert(0, way)
            return found
    return None


def grab() -> Image.Image | None:
    found = native()
    if found is None:
        return None
    bounds = Q.CGDisplayBounds(Q.CGMainDisplayID())
    size = (int(bounds.size.width), int(bounds.size.height))
    if (found.shape[1], found.shape[0]) != size:
        found = cv2.resize(found, size, interpolation=cv2.INTER_AREA)
    return Image.fromarray(found)


def allowed() -> bool:
    return bool(Q.CGPreflightScreenCaptureAccess())


def ask() -> None:
    """macOS shows its own request, and only the first time."""
    Q.CGRequestScreenCaptureAccess()
