"""Text recognition with Vision, built into macOS: local, no data leaves the Mac."""

from __future__ import annotations

import re
from typing import Any

import cv2
import numpy as np
import objc
import Quartz as Q
import Vision
from Foundation import NSLocale

REMOTE_PROCESSES = {
    "microsoft remote desktop", "windows app", "citrix viewer", "citrix workspace", "vmware horizon client", "omnissa horizon client",
    "anydesk", "teamviewer", "rustdesk", "parallels client", "screen sharing",
}  # fmt: skip


def _languages() -> list[str]:
    """The user's languages first, then English: codes and names of programs are often written in it."""
    known = {"en": "en-US", "it": "it-IT", "fr": "fr-FR", "de": "de-DE", "es": "es-ES", "pt": "pt-BR"}
    wanted = [known[p[:2]] for p in map(str, NSLocale.preferredLanguages()) if p[:2] in known]
    return list(dict.fromkeys([*wanted, "en-US"]))[:3]


def read_words(rgb: np.ndarray, scale: float = 2.0) -> list[dict[str, Any]]:
    """Words with their box, in the pixels of the given image."""
    height, width = rgb.shape[:2]
    if not height or not width:
        return []
    big = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    rows, columns = big.shape[:2]
    data = cv2.cvtColor(big, cv2.COLOR_RGB2BGRA).tobytes()
    words: list[dict[str, Any]] = []
    with objc.autorelease_pool():
        image = Q.CGImageCreate(
            columns, rows, 8, 32, columns * 4, Q.CGColorSpaceCreateDeviceRGB(), Q.kCGImageAlphaNoneSkipFirst | Q.kCGBitmapByteOrder32Little,
            Q.CGDataProviderCreateWithCFData(data), None, False, Q.kCGRenderingIntentDefault,
        )  # fmt: skip
        request = Vision.VNRecognizeTextRequest.alloc().init()
        request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        request.setRecognitionLanguages_(_languages())
        request.setUsesLanguageCorrection_(False)  # it would "correct" codes and names
        Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(image, {}).performRequests_error_([request], None)
        for line in request.results() or []:
            best = line.topCandidates_(1)[0]
            text = str(best.string())
            for match in re.finditer(r"\S+", text):
                start, length = len(text[: match.start()].encode("utf-16-le")) // 2, len(match.group().encode("utf-16-le")) // 2
                box, _error = best.boundingBoxForRange_error_((start, length), None)
                area = (box or line).boundingBox()  # from the bottom left corner, 0 to 1
                left, top = area.origin.x * width, (1 - area.origin.y - area.size.height) * height
                words.append(
                    {
                        "text": match.group(),
                        "rect": (round(left), round(top), round(left + area.size.width * width), round(top + area.size.height * height)),
                    }
                )
    return words
