from __future__ import annotations

import io
import json
from typing import Any

from google import genai
from google.genai import types
from PIL import Image, ImageGrab

from backend.tools import desktop

_CLIENT_CACHE: dict[str, genai.Client] = {}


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


def locate_target_on_screen(
    target: str,
    api_key: str,
    model: str = "gemini-flash-lite-latest",
) -> dict[str, Any]:
    clean_target = (target or "").strip()
    if not clean_target:
        raise ValueError("target description must not be empty.")
    if not api_key:
        raise ValueError("GEMINI_API_KEY mancante per il grounding visivo.")

    img = ImageGrab.grab(all_screens=False).convert("RGB")
    orig_w, orig_h = img.size

    # Keep crisp 1280px width JPEG 80 for fast upload (~60% smaller payload, ~500ms faster)
    max_w = 1280
    if orig_w > max_w:
        scale = max_w / orig_w
        img = img.resize((max_w, max(1, round(orig_h * scale))), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    jpeg_bytes = buf.getvalue()

    client = _get_client(api_key)
    response = client.models.generate_content(
        model=model,
        contents=[
            types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"),
            f"{GROUNDING_PROMPT}\nTarget to locate: {clean_target}",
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
    if not isinstance(data, dict) or not data.get("found"):
        return {
            "found": False,
            "target": clean_target,
            "label": str(data.get("label", "")) if isinstance(data, dict) else "",
        }

    box = data.get("box_2d")
    cx_norm, cy_norm = parse_box_2d_center(box)
    px, py = desktop.norm_to_screen(cx_norm, cy_norm)
    return {
        "found": True,
        "target": clean_target,
        "label": str(data.get("label", clean_target)),
        "box_2d": [int(round(float(v))) for v in box],
        "x_norm": cx_norm,
        "y_norm": cy_norm,
        "x_px": px,
        "y_px": py,
        "confidence": float(data.get("confidence", 0.0)),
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
