from __future__ import annotations

import io
import json
from typing import Any

from google import genai
from google.genai import types
from PIL import Image, ImageDraw, ImageGrab

from backend.tools import desktop

_CLIENT_CACHE: dict[str, genai.Client] = {}

TASKBAR_TARGET_HINTS: tuple[str, ...] = (
    "taskbar",
    "barra delle applicazioni",
    "barra di windows",
    "start",
    "system tray",
    "notifiche di windows",
    "notifiche windows",
    "windows notifications",
    "orologio",
    "clock",
    "tray",
)
WINDOWS_TASKBAR_HEIGHT_PX = 52


def _is_taskbar_target(target: str) -> bool:
    low = (target or "").lower()
    return any(h in low for h in TASKBAR_TARGET_HINTS)


def _mask_windows_taskbar(img: Image.Image) -> Image.Image:
    """Masks the bottom Windows taskbar strip so in-page bottom-right targets never hit Windows tray/notifications."""
    if img.height <= WINDOWS_TASKBAR_HEIGHT_PX * 2:
        return img
    out = img.copy()
    draw = ImageDraw.Draw(out)
    top = out.height - WINDOWS_TASKBAR_HEIGHT_PX
    draw.rectangle([(0, top), (out.width, out.height)], fill=(12, 12, 14))
    draw.text((16, top + 16), "WINDOWS TASKBAR EXCLUDED - DO NOT CLICK HERE", fill=(180, 60, 60))
    return out


def _get_client(api_key: str) -> genai.Client:
    client = _CLIENT_CACHE.get(api_key)
    if client is None:
        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        _CLIENT_CACHE[api_key] = client
    return client

GROUNDING_PROMPT = """Locate the exact UI element on this desktop screenshot matching the user's description.
Return ONLY a JSON object with this exact schema:
{
  "found": true | false,
  "label": "short description of matched element",
  "box_2d": [ymin, xmin, ymax, xmax],
  "confidence": 0.0 to 1.0
}
Rules:
- box_2d coordinates MUST be integers in [0, 1000] ordered strictly as [ymin, xmin, ymax, xmax], where (0, 0) is top-left and (1000, 1000) is bottom-right of the image.
- Keep box_2d tightly fitted around the clickable button, icon, link, or input field itself.
- IMPORTANT: When looking for an element INSIDE a website (like LinkedIn's search bar or a post's close X), NEVER pick the browser's top address bar, bookmarks bar, or browser window close X at the very top of the screen! Look inside the webpage content below the bookmarks bar.
- If the target is not clearly visible on the screenshot, set "found": false and "box_2d": [0, 0, 0, 0].
"""

VERIFY_PROMPT = """You are a strict visual verifier checking whether a desktop action achieved its expected outcome on this screenshot.
Return ONLY a JSON object with this exact schema:
{
  "achieved": true | false,
  "actual_state": "1 concise sentence describing what is actually visible and focused right now (active page/app, search bar, modal, etc.)",
  "issue": "empty string if achieved=true, otherwise concise explanation of what went wrong (e.g. clicked browser address bar or bookmark instead of website search box)",
  "suggested_next_step": "empty string if achieved=true, otherwise 1 concrete corrective tool action"
}
Be strictly honest: if the expected state is NOT clearly visible on screen, set "achieved": false.
"""


def parse_box_2d_center(box_2d: list[Any]) -> tuple[int, int]:
    if not isinstance(box_2d, (list, tuple)) or len(box_2d) != 4:
        raise ValueError(f"Invalid box_2d: {box_2d!r}")
    ymin, xmin, ymax, xmax = [max(0.0, min(1000.0, float(v))) for v in box_2d]
    if ymax < ymin:
        ymin, ymax = ymax, ymin
    if xmax < xmin:
        xmin, xmax = xmax, xmin
    cx_norm = round((xmin + xmax) / 2.0)
    cy_norm = round((ymin + ymax) / 2.0)
    return cx_norm, cy_norm


REFINE_PROMPT = """This is a 3x ZOOMED-IN native-resolution crop of the desktop around a candidate target.
Verify whether the exact requested UI element is clearly visible inside THIS zoomed crop, and return ONLY a JSON object:
{
  "found": true | false,
  "label": "exact label or icon seen inside this zoomed crop",
  "box_2d": [ymin, xmin, ymax, xmax],
  "confidence": 0.0 to 1.0
}
Rules:
- box_2d MUST be integers in [0, 1000] relative to THIS cropped image, tightly fitted around the clickable button/icon/row itself.
- If the requested element is NOT actually inside this crop (e.g. wrong area or taskbar), set "found": false.
"""


def _call_box_model(client: genai.Client, model: str, img: Image.Image, prompt_text: str, quality: int = 82) -> dict[str, Any]:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    response = client.models.generate_content(
        model=model,
        contents=[
            types.Part.from_bytes(data=buf.getvalue(), mime_type="image/jpeg"),
            prompt_text,
        ],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.0,
        ),
    )
    raw_text = (response.text or "").strip()
    if raw_text.startswith("```"):
        raw_text = raw_text.strip("`").removeprefix("json").strip()
    data = json.loads(raw_text)
    return data if isinstance(data, dict) else {}


def map_crop_box_to_screen(
    crop_left: int,
    crop_top: int,
    crop_w: int,
    crop_h: int,
    box_2d: list[Any],
) -> tuple[int, int]:
    cx_norm, cy_norm = parse_box_2d_center(box_2d)
    px = crop_left + round((cx_norm / 1000.0) * max(0, crop_w - 1))
    py = crop_top + round((cy_norm / 1000.0) * max(0, crop_h - 1))
    return px, py


def locate_target_on_screen(
    target: str,
    api_key: str,
    model: str = "gemini-flash-lite-latest",
    two_stage_zoom: bool = True,
) -> dict[str, Any]:
    clean_target = (target or "").strip()
    if not clean_target:
        raise ValueError("target description must not be empty.")
    if not api_key:
        raise ValueError("GEMINI_API_KEY mancante per il grounding visivo.")

    full_img = ImageGrab.grab(all_screens=False).convert("RGB")
    orig_w, orig_h = full_img.size
    allow_taskbar = _is_taskbar_target(clean_target)
    stage1_src = full_img if allow_taskbar else _mask_windows_taskbar(full_img)

    # Stage 1 (Coarse): 1280px wide overview
    stage1_img = stage1_src
    max_w = 1280
    if orig_w > max_w:
        scale = max_w / orig_w
        stage1_img = stage1_src.resize((max_w, max(1, round(orig_h * scale))), Image.Resampling.LANCZOS)

    client = _get_client(api_key)
    data1 = _call_box_model(
        client,
        model,
        stage1_img,
        f"{GROUNDING_PROMPT}\nTarget to locate: {clean_target}",
        quality=80,
    )
    if not data1.get("found"):
        return {
            "found": False,
            "target": clean_target,
            "label": str(data1.get("label", "")),
        }

    box1 = data1.get("box_2d")
    cx1_norm, cy1_norm = parse_box_2d_center(box1)
    px, py = desktop.norm_to_screen(cx1_norm, cy1_norm)
    final_label = str(data1.get("label", clean_target))
    final_conf = float(data1.get("confidence", 0.0))
    refined = False

    # Stage 2 (Fine 3x native-resolution zoom crop): pinpoint small buttons/icons within +/-3px
    if two_stage_zoom and orig_w >= 600 and orig_h >= 400:
        crop_radius = 240
        max_y = orig_h if allow_taskbar else max(crop_radius * 2, orig_h - WINDOWS_TASKBAR_HEIGHT_PX)
        left = max(0, min(orig_w - crop_radius * 2, px - crop_radius))
        top = max(0, min(max_y - crop_radius * 2, py - crop_radius))
        right = min(orig_w, left + crop_radius * 2)
        bottom = min(max_y, top + crop_radius * 2)
        crop = stage1_src.crop((left, top, right, bottom))

        try:
            data2 = _call_box_model(
                client,
                model,
                crop,
                f"{REFINE_PROMPT}\nTarget to locate: {clean_target}",
                quality=88,
            )
            if not data2.get("found"):
                return {
                    "found": False,
                    "target": clean_target,
                    "label": str(data2.get("label", "")),
                    "rejected_by_zoom_verification": True,
                }
            px, py = map_crop_box_to_screen(left, top, crop.width, crop.height, data2.get("box_2d"))
            if not allow_taskbar:
                py = min(py, max(0, orig_h - WINDOWS_TASKBAR_HEIGHT_PX - 2))
            final_label = str(data2.get("label", final_label))
            final_conf = float(data2.get("confidence", final_conf))
            refined = True
        except Exception:
            pass

    nx, ny = desktop.screen_to_norm(px, py)
    return {
        "found": True,
        "target": clean_target,
        "label": final_label,
        "box_2d": [int(round(float(v))) for v in box1],
        "x_norm": nx,
        "y_norm": ny,
        "x_px": px,
        "y_px": py,
        "confidence": final_conf,
        "zoom_refined": refined,
    }


def verify_screen_state(
    expected_state: str,
    api_key: str,
    model: str = "gemini-flash-lite-latest",
) -> dict[str, Any]:
    clean_expected = (expected_state or "").strip()
    if not clean_expected:
        raise ValueError("expected_state must not be empty.")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is missing for visual verification.")

    img = ImageGrab.grab(all_screens=False).convert("RGB")
    max_w = 1280
    if img.width > max_w:
        scale = max_w / img.width
        img = img.resize((max_w, max(1, round(img.height * scale))), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=76)
    jpeg_bytes = buf.getvalue()

    client = _get_client(api_key)
    response = client.models.generate_content(
        model=model,
        contents=[
            types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"),
            f"{VERIFY_PROMPT}\nExpected state to verify: {clean_expected}",
        ],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.0,
        ),
    )

    raw_text = (response.text or "").strip()
    if raw_text.startswith("```"):
        raw_text = raw_text.strip("`").removeprefix("json").strip()
    data = json.loads(raw_text)
    if not isinstance(data, dict):
        return {"achieved": False, "actual_state": raw_text[:200], "issue": "Malformed verifier response.", "suggested_next_step": ""}

    return {
        "achieved": bool(data.get("achieved", False)),
        "actual_state": str(data.get("actual_state", "")),
        "issue": str(data.get("issue", "")),
        "suggested_next_step": str(data.get("suggested_next_step", "")),
        "active_window": desktop.get_active_window_title(),
        "focused_control": desktop.get_focused_control_info(),
    }
