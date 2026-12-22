from __future__ import annotations

import io
import json
from typing import Any

from google import genai
from google.genai import types
from PIL import Image, ImageGrab

from backend.tools import desktop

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
- If the target is not clearly visible on the screenshot, set "found": false and "box_2d": [0, 0, 0, 0].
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

    # Keep crisp resolution (up to 1920px wide) for accurate small-button detection
    max_w = 1920
    if orig_w > max_w:
        scale = max_w / orig_w
        img = img.resize((max_w, max(1, round(orig_h * scale))), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    jpeg_bytes = buf.getvalue()

    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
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
