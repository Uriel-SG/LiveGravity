"""Reading a window that is only a picture, as in Remote Desktop."""

from __future__ import annotations

import sys

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from backend.tools import desktop, pixels


def test_codes_are_repaired_and_words_are_not() -> None:
    assert pixels._fix_code("ART-IOO5") == "ART-1005"
    assert pixels._fix_code("(FIO)") == "(F10)"
    assert pixels._fix_code("MIOx50") == "M10x50"
    assert pixels._fix_code("85O") == "850"
    assert pixels._fix_code("MIO") == "MIO"
    assert pixels.fold("Bullone Ml 2x60") == pixels.fold("bullone M12x60")


def test_codes_follow_the_shape_of_their_column() -> None:
    def column(*names: str) -> list[dict[str, object]]:
        return [{"type": "Text", "name": n, "rect": [40, i * 24, 90, i * 24 + 16]} for i, n in enumerate(names)]

    codes = column("cool", "C002", "C003", "C004", "Codice")
    pixels.repair_columns(codes)  # type: ignore[arg-type]
    assert [c["name"] for c in codes] == ["C001", "C002", "C003", "C004", "Codice"]
    shelves = column("A-01", "8-01", "B-02", "C-04")
    pixels.repair_columns(shelves)  # type: ignore[arg-type]
    assert shelves[1]["name"] == "B-01"


@pytest.mark.skipif(not pixels.available(), reason="Windows OCR not installed")
def test_legacy_form_is_rebuilt_from_pixels() -> None:
    font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc" if sys.platform == "darwin" else "segoeui.ttf", 16)
    image = Image.new("RGB", (900, 420), "#ece9d8")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 20, 780, 130), fill="white", outline="gray")
    for row, cells in enumerate((("C001", "Rossi Srl", "Modena"), ("C002", "Rossi Spa", "Bologna"))):
        for x, cell in zip((30, 200, 480), cells, strict=True):
            draw.text((x, 40 + row * 34), cell, font=font, fill="black")
    draw.text((30, 200), "Scaffale:", font=font, fill="black")
    draw.rectangle((120, 197, 300, 225), fill="white", outline="gray")
    draw.text((126, 200), "B-01", font=font, fill="black")
    draw.rectangle((30, 300, 150, 334), fill="#f0f0f0", outline="black")
    draw.text((70, 305), "Salva", font=font, fill="black")

    found = pixels.collect_image(np.asarray(image))
    pixels.add_rows(found)
    field = next(e for e in found if e["type"] == "Edit")
    assert field["name"] == "Scaffale" and pixels.fold(field["value"]) == pixels.fold("B-01")
    assert [e["name"] for e in found if e["type"] == "Button"] == ["Salva"]
    spa = next(e for e in found if e["name"] == "Rossi Spa")
    assert pixels.fold(spa["row"]) == pixels.fold("C002 | Rossi Spa | Bologna")  # Vision may read O for 0: comparisons ignore it
    assert desktop.score_uia_match(spa, "Rossi Spa") > 0
    assert not any(desktop.score_uia_match(e, "Rossi Spa") for e in found if e["name"] == "Rossi Srl")
