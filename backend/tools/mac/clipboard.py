"""Clipboard, with the two functions of pyperclip. Without its helper programs, which garble accents in an installed app."""

from __future__ import annotations

from AppKit import NSPasteboard, NSPasteboardTypeString


def paste() -> str:
    return str(NSPasteboard.generalPasteboard().stringForType_(NSPasteboardTypeString) or "")


def copy(text: str) -> None:
    board = NSPasteboard.generalPasteboard()
    board.clearContents()
    board.setString_forType_(text, NSPasteboardTypeString)


def is_text_or_empty() -> bool:
    """False when it holds an image or files, which a round trip as text would destroy."""
    kinds = {str(k) for k in NSPasteboard.generalPasteboard().types() or []}
    return not kinds & {"public.file-url", "public.tiff", "public.png", "NSFilenamesPboardType"}
