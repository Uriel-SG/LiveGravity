from __future__ import annotations

import json
import re
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import Any

from google import genai
from google.genai import types
from PIL import Image, ImageDraw

from backend.tools import desktop, office, pixels, slides, spreadsheet, win32

_CLIENT_CACHE: dict[str, genai.Client] = {}

# Whole words only: "Get started", "Restart" or "Start date" are ordinary page targets.
_TASKBAR_RE = re.compile(
    r"\b(?:taskbar|system tray|tray icon|barra delle applicazioni|barra di windows|"
    r"(?:menu|pulsante|tasto|windows) start|start (?:menu|button)|"
    r"notifiche (?:di )?windows|windows notifications?|orologio di (?:windows|sistema)|system clock)\b",
    re.IGNORECASE,
)

STAGE1_WIDTH = 1920  # below this, dense tables are read one row off
ZOOM_CROP = 480
ZOOM_SCALE = 2
# A refinement landing further than this from the previous estimate is looked at once more.
MAX_TRUSTED_SHIFT_PX = 70

# Quotas are per model: when one is exhausted or overloaded the next one takes over.
FALLBACK_MODELS: tuple[str, ...] = ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-flash-latest")
REQUEST_TIMEOUT_MS = 12_000  # without it an overloaded API blocks the assistant for minutes
HEDGE_AFTER_SEC = 2.5
_resting_until: dict[str, float] = {}
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="gemini-vision")


class VisionUnavailable(RuntimeError):
    """No vision model could answer (quota, overload or network)."""


def _is_taskbar_target(target: str) -> bool:
    return bool(_TASKBAR_RE.search(target or ""))


def _taskbar_box(size: tuple[int, int]) -> tuple[int, int, int, int] | None:
    """Real taskbar area (its height depends on DPI, its side on user settings), or None if hidden."""
    rect = win32.taskbar_rect()
    if rect is None:
        return None
    left, top, right, bottom = max(0, rect[0]), max(0, rect[1]), min(size[0], rect[2]), min(size[1], rect[3])
    return (left, top, right, bottom) if right - left > 8 and bottom - top > 8 else None


def _mask_windows_taskbar(img: Image.Image) -> Image.Image:
    """Hides the Windows taskbar so in-page bottom-right targets never hit the tray or notifications."""
    box = _taskbar_box(img.size)
    if box is None:
        return img
    out = img.copy()
    draw = ImageDraw.Draw(out)
    draw.rectangle(box, fill=(12, 12, 14))
    draw.text((box[0] + 16, box[1] + 16), "WINDOWS TASKBAR EXCLUDED - DO NOT CLICK HERE", fill=(180, 60, 60))
    return out


def _get_client(api_key: str, timeout_ms: int = REQUEST_TIMEOUT_MS) -> genai.Client:
    cache_key = f"{timeout_ms}:{api_key}"
    client = _CLIENT_CACHE.get(cache_key)
    if client is None:
        client = genai.Client(
            api_key=api_key,
            http_options={"api_version": "v1beta", "timeout": timeout_ms},
        )
        _CLIENT_CACHE[cache_key] = client
    return client


def _generate(
    client: genai.Client,
    model: str,
    contents: list[Any],
    config: types.GenerateContentConfig,
    hedge_after: float | None = HEDGE_AFTER_SEC,
) -> str:
    """generate_content that survives slow or unavailable models.

    On quota, overload or timeout the next model takes over. The same request can take 1 or 11 seconds
    depending on server load, so after `hedge_after` a second model is asked too and the first answer wins.
    """
    now = time.monotonic()
    chain = [model, *(m for m in FALLBACK_MODELS if m != model)]
    waiting = [m for m in chain if _resting_until.get(m, 0.0) <= now][:3] or [model]
    running: dict[Future[str], str] = {}
    last: Exception | None = None

    def ask(name: str) -> str:
        return client.models.generate_content(model=name, contents=contents, config=config).text or ""

    while waiting or running:
        if waiting:
            candidate = waiting.pop(0)
            running[_POOL.submit(ask, candidate)] = candidate
        done, _ = wait(running, timeout=hedge_after if waiting else None, return_when=FIRST_COMPLETED)
        for future in done:
            candidate = running.pop(future)
            try:
                return future.result()
            except Exception as exc:
                code = getattr(exc, "code", None)
                if code in (400, 401, 403):  # bad key or request: another model would not help
                    raise
                _resting_until[candidate] = time.monotonic() + (45.0 if code == 429 else 20.0)
                last = exc
    reason = "Gemini quota exhausted" if getattr(last, "code", None) == 429 else "Gemini vision models unavailable"
    raise VisionUnavailable(
        f"{reason}. Visual search is off for a moment: use desktop_som_snapshot, desktop_click_element or dom_* tools."
    ) from last


GROUNDING_PROMPT = """Locate the exact UI element on this desktop screenshot matching the user's description.
Return ONLY a JSON object with this exact schema:
{
  "found": true | false,
  "label": "short description of matched element",
  "box_2d": [ymin, xmin, ymax, xmax],
  "row_text_box_2d": [ymin, xmin, ymax, xmax],
  "confidence": 0.0 to 1.0
}
Rules:
- row_text_box_2d: ONLY when the description identifies the target by the text of its table row or list line (e.g. "delete icon on row INV-204"), the tight box of that text (INV-204). Otherwise [0, 0, 0, 0].
- box_2d coordinates MUST be integers in [0, 1000] ordered strictly as [ymin, xmin, ymax, xmax], where (0, 0) is top-left and (1000, 1000) is bottom-right of the image.
- Keep box_2d tightly fitted around the clickable button, icon, link, or input field itself.
- IMPORTANT: When looking for an element INSIDE a website (like LinkedIn's search bar or a post's close X), NEVER pick the browser's top address bar, bookmarks bar, or browser window close X at the very top of the screen! Look inside the webpage content below the bookmarks bar.
- When several elements look alike, use every positional or contextual hint in the description to pick the right one.
- If the target is not clearly visible on the screenshot, set "found": false and "box_2d": [0, 0, 0, 0].
"""

VERIFY_PROMPT = """You are a strict inspector. An assistant operated a Windows PC for a user. Decide from the evidence whether the user's request is REALLY done.
Return ONLY a JSON object:
{
  "achieved": true | false,
  "assistant_admits": true | false,
  "actual_state": "1 concise sentence: what is really there now, about the thing the user asked for",
  "issue": "empty if achieved, otherwise what is missing, wrong, or changed without being asked",
  "suggested_next_step": "empty if achieved, otherwise 1 concrete corrective action"
}
How to judge:
- The user's request is the yardstick. The assistant's words and the list of actions prove nothing.
- Look for side effects: something the user wanted unchanged that changed too (e.g. the whole text is bold when only the title was asked) means achieved=false.
- Compare the BEFORE and AFTER images when both are given. If nothing relevant changed, the action had no effect.
- The numbered actions say which row was used and which text appeared afterwards. The program's own messages ("saved", "deleted", an error) are strong evidence. A record that was listed, was deleted and is no longer listed has been deleted correctly.
- If the assistant says it did something to a different record than the one the user named, achieved=false and say so.
- Say achieved=false only if you can name what contradicts the request. Never suggest deleting or confirming something the user did not name.
- Facts read from the application are more reliable than the images.
- If the requested result is not clearly visible or proven, achieved=false.
- assistant_admits: true ONLY if the assistant's last words ask the user something, or openly say that the task is unfinished or failed.
- Write actual_state, issue and suggested_next_step in the language of the user's request.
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


REFINE_PROMPT = """This is a ZOOMED-IN crop of the desktop around a candidate target.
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


_BOX_SCHEMA = types.Schema(
    type=types.Type.OBJECT,
    properties={
        "found": types.Schema(type=types.Type.BOOLEAN),
        "label": types.Schema(type=types.Type.STRING),
        "box_2d": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.INTEGER)),
        "row_text_box_2d": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.INTEGER)),
        "confidence": types.Schema(type=types.Type.NUMBER),
    },
    required=["found", "label", "box_2d", "confidence"],
)


def _parse_json(raw_text: str) -> dict[str, Any]:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    data = json.loads(text)
    if isinstance(data, list):  # detection models like to wrap the single answer in a list
        data = data[0] if data else {}
    return data if isinstance(data, dict) else {}


def _valid_box(data: dict[str, Any], key: str = "box_2d") -> bool:
    """A 'found' answer with an empty box would otherwise become a click in the screen corner."""
    box = data.get(key)
    if data.get("found") is not True or not isinstance(box, (list, tuple)) or len(box) != 4:
        return False
    try:
        ymin, xmin, ymax, xmax = (float(v) for v in box)
    except (TypeError, ValueError):
        return False
    return abs(ymax - ymin) >= 1 and abs(xmax - xmin) >= 1


def _call_box_model(client: genai.Client, model: str, img: Image.Image, prompt_text: str, quality: int = 82) -> dict[str, Any]:
    text = _generate(
        client,
        model,
        [
            types.Part.from_bytes(data=desktop.encode_jpeg(img, max_w=img.width, quality=quality), mime_type="image/jpeg"),
            prompt_text,
        ],
        types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_BOX_SCHEMA,
            temperature=0.0,
        ),
    )
    return _parse_json(text)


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


def _zoom_window(px: int, py: int, size: int, bounds: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """Square of `size` pixels around the candidate, shifted to stay inside `bounds`."""
    left = max(bounds[0], min(bounds[2] - size, px - size // 2))
    top = max(bounds[1], min(bounds[3] - size, py - size // 2))
    return left, top, min(bounds[2], left + size), min(bounds[3], top + size)


def _refine_prompt(target: str, px: int, py: int, window: tuple[int, int, int, int]) -> str:
    """The crop often cuts away what identifies the target (e.g. the row label of a table), so the
    refinement is told which of several identical elements the full-screen look has chosen."""
    hx = round((px - window[0]) / max(1, window[2] - window[0]) * 1000)
    hy = round((py - window[1]) / max(1, window[3] - window[1]) * 1000)
    return (
        f"{REFINE_PROMPT}"
        f"- A previous look at the whole screen placed the target around y={hy}, x={hx} of THIS crop. Row labels or other "
        "context may be outside the crop: among identical elements return the one closest to that point.\n"
        f"\nTarget to locate: {target}"
    )


class _RowLook:
    """Close look at a table row whose identifying text is far from the target.

    The text and the target are cut out of the same horizontal band and placed side by side, so the
    model does not have to follow a line across the whole screen (where it slips to a nearby row).
    """

    HALF_HEIGHT = 80
    TARGET_WIDTH = 240
    GAP = 6
    MAX_MISALIGNMENT = 10

    def __init__(self, image: Image.Image, text_width: int, target_left: int, top: int) -> None:
        self.image, self.text_width, self.target_left, self.top = image, text_width, target_left, top

    @classmethod
    def build(cls, source: Image.Image, px: int, data: dict[str, Any]) -> _RowLook | None:
        if not _valid_box(data, "row_text_box_2d"):
            return None
        width, height = source.size
        ymin, xmin, ymax, xmax = (float(v) / 1000.0 for v in data["row_text_box_2d"])
        text_left, text_right = max(0, round(xmin * width) - 12), min(width, round(xmax * width) + 60)
        target_left = max(0, min(width - cls.TARGET_WIDTH, px - cls.TARGET_WIDTH // 2))
        if text_right - text_left > 700 or (text_left < target_left + cls.TARGET_WIDTH and target_left < text_right):
            return None  # already close to each other: the ordinary zoom shows both
        row_y = round((ymin + ymax) / 2 * height)
        top, bottom = max(0, row_y - cls.HALF_HEIGHT), min(height, row_y + cls.HALF_HEIGHT)
        text_width = text_right - text_left
        image = Image.new("RGB", (text_width + cls.GAP + cls.TARGET_WIDTH, bottom - top), (255, 0, 255))
        image.paste(source.crop((text_left, top, text_right, bottom)), (0, 0))
        image.paste(source.crop((target_left, top, target_left + cls.TARGET_WIDTH, bottom)), (text_width + cls.GAP, 0))
        return cls(image, text_width, target_left, top)

    def locate(self, client: genai.Client, model: str, target: str) -> tuple[int, int] | None:
        enlarged = self.image.resize((self.image.width * 3, self.image.height * 3), Image.Resampling.LANCZOS)
        prompt = (
            f"{REFINE_PROMPT}"
            "- This image joins two parts of the same screen band, separated by a magenta line: row texts on the left, "
            "the area of the target on the right. Same height means same table row.\n"
            "- First find the row text and return its box as \"row_text_box_2d\". Then return as \"box_2d\" the element on "
            "the RIGHT side at exactly the same height.\n"
            f"\nTarget to locate: {target}"
        )
        data = _call_box_model(client, model, enlarged, prompt, quality=88)
        if not _valid_box(data):
            return None
        x, y = map_crop_box_to_screen(0, 0, self.image.width, self.image.height, data["box_2d"])
        if _valid_box(data, "row_text_box_2d"):
            _, text_y = map_crop_box_to_screen(0, 0, self.image.width, self.image.height, data["row_text_box_2d"])
            if abs(text_y - y) > self.MAX_MISALIGNMENT:
                return None  # the element belongs to another row: better no click than the wrong record
        x -= self.text_width + self.GAP
        return (self.target_left + x, self.top + y) if x >= 0 else None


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
        raise ValueError("GEMINI_API_KEY is missing for visual grounding.")

    full_img = desktop.grab_screen()
    if full_img is None:
        raise RuntimeError("Screenshot not available (locked screen or secure desktop).")
    orig_w, orig_h = full_img.size
    allow_taskbar = _is_taskbar_target(clean_target)
    source = full_img if allow_taskbar else _mask_windows_taskbar(full_img)

    # Stage 1 (coarse): downscaled overview of the whole monitor
    overview = source
    if orig_w > STAGE1_WIDTH:
        overview = source.resize(
            (STAGE1_WIDTH, max(1, round(orig_h * STAGE1_WIDTH / orig_w))), Image.Resampling.LANCZOS
        )
    client = _get_client(api_key)
    data1 = _call_box_model(client, model, overview, f"{GROUNDING_PROMPT}\nTarget to locate: {clean_target}", quality=80)
    if not _valid_box(data1):
        return {"found": False, "target": clean_target, "label": str(data1.get("label", ""))}

    box1 = [float(v) for v in data1["box_2d"]]
    px, py = map_crop_box_to_screen(0, 0, orig_w, orig_h, box1)
    label = str(data1.get("label") or clean_target)
    confidence = float(data1.get("confidence") or 0.0)
    refined = False

    # Stage 2 (fine): native pixels around the candidate, enlarged. Skipped for targets bigger than the crop.
    box_w = abs(box1[3] - box1[1]) / 1000.0 * orig_w
    box_h = abs(box1[2] - box1[0]) / 1000.0 * orig_h
    can_zoom = two_stage_zoom and orig_w >= 600 and orig_h >= 400 and max(box_w, box_h) < ZOOM_CROP * 0.8
    row_look = _RowLook.build(source, px, data1) if can_zoom else None
    if row_look is not None:
        try:
            spot = row_look.locate(client, model, clean_target)
        except VisionUnavailable:
            spot = (px, py)
        else:
            refined = spot is not None
        if spot is None:
            return {"found": False, "target": clean_target, "label": label, "rejected_by_zoom_verification": True}
        px, py = spot
    elif can_zoom:
        rejected_label = ""
        confirmed = api_failed = False
        size = ZOOM_CROP
        for _ in range(3):
            window = _zoom_window(px, py, min(size, orig_w, orig_h), (0, 0, orig_w, orig_h))
            crop = source.crop(window)
            if size == ZOOM_CROP:
                enlarged = crop.resize((crop.width * ZOOM_SCALE, crop.height * ZOOM_SCALE), Image.Resampling.LANCZOS)
            else:
                enlarged = crop
            try:
                data2 = _call_box_model(
                    client, model, enlarged, _refine_prompt(clean_target, px, py, window), quality=88
                )
            except VisionUnavailable:
                api_failed = True  # keep the estimate so far; zoom_refined=False tells the caller
                break
            if not _valid_box(data2):
                rejected_label = str(data2.get("label") or "no match")
                if size != ZOOM_CROP:
                    break
                size = ZOOM_CROP * 2  # the first estimate was off: take a wider look
                continue
            nx_px, ny_px = map_crop_box_to_screen(window[0], window[1], crop.width, crop.height, data2["box_2d"])
            shift = max(abs(nx_px - px), abs(ny_px - py))
            px, py, refined, rejected_label = nx_px, ny_px, True, ""
            label = str(data2.get("label") or label)
            confidence = float(data2.get("confidence") or confidence)
            if shift <= MAX_TRUSTED_SHIFT_PX and size == ZOOM_CROP:
                confirmed = True
                break
            size = ZOOM_CROP  # large correction: confirm it from up close
        if not confirmed and (rejected_label or not api_failed):
            return {
                "found": False,
                "target": clean_target,
                "label": rejected_label,
                "rejected_by_zoom_verification": True,
            }

    if not allow_taskbar:
        bar = _taskbar_box((orig_w, orig_h))
        if bar and bar[0] <= px < bar[2] and bar[1] <= py < bar[3]:
            return {
                "found": False,
                "target": clean_target,
                "label": label,
                "message": "The best match is on the Windows taskbar. Mention the taskbar explicitly to click it.",
            }

    nx, ny = desktop.screen_to_norm(px, py)
    return {
        "found": True,
        "target": clean_target,
        "label": label,
        "box_2d": [int(round(v)) for v in box1],
        "x_norm": nx,
        "y_norm": ny,
        "x_px": px,
        "y_px": py,
        "confidence": confidence,
        "zoom_refined": refined,
    }


def _document_facts() -> str:
    """Content of the Office document in front: exact where the image is only an impression."""
    program = win32.process_name(win32.target_hwnd())
    if program == "excel.exe":
        return spreadsheet.sheet_facts()
    if program == "powerpnt.exe":
        return slides.deck_facts()
    return office.word_facts()


def verify_screen_state(
    expected_state: str,
    api_key: str,
    model: str = "gemini-flash-lite-latest",
    request: str = "",
    actions: list[str] | None = None,
    reply: str = "",
    before: Image.Image | None = None,
) -> dict[str, Any]:
    clean_expected = (expected_state or "").strip()
    if not clean_expected and not request:
        raise ValueError("expected_state must not be empty.")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is missing for visual verification.")

    img = desktop.grab_screen()
    if img is None:
        raise RuntimeError("Screenshot not available (locked screen or secure desktop).")

    def picture(frame: Image.Image) -> types.Part:
        return types.Part.from_bytes(data=desktop.encode_jpeg(frame, max_w=1600, quality=80), mime_type="image/jpeg")

    parts: list[Any] = [VERIFY_PROMPT]
    if request:
        parts.append(f"User's request: {request}")
    if clean_expected:
        parts.append(f"Result the assistant says it obtained: {clean_expected}")
    if actions:
        parts.append("Actions performed:\n" + "\n".join(actions))
    if reply:
        parts.append(f"Assistant's last words: {reply}")
    facts = _document_facts()
    if facts:
        parts.append(facts)
    elif pixels.available():
        try:
            lines = desktop.desktop_read_screen()["lines"]
            parts.append("Text read from the active window right now (more precise than the image):\n" + "\n".join(lines[:70]))
        except Exception:
            pass
    if before is not None:
        parts += ["BEFORE the first action:", picture(before)]
    parts += ["AFTER, right now:", picture(img)]

    raw_text = _generate(
        _get_client(api_key),
        model,
        parts,
        types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0),
    )
    try:
        data = _parse_json(raw_text)
    except json.JSONDecodeError:
        data = {}
    if not data:
        raise VisionUnavailable("The verifier gave no usable answer. Look at the latest frame yourself before claiming success.")

    return {
        "status": "ok",
        "achieved": data.get("achieved") is True,
        "assistant_admits": data.get("assistant_admits") is True,
        "actual_state": str(data.get("actual_state", "")),
        "issue": str(data.get("issue", "")),
        "suggested_next_step": str(data.get("suggested_next_step", "")),
        "active_window": desktop.get_active_window_title(),
    }
