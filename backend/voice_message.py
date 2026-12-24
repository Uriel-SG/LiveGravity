"""When a voice message being recorded is over, and whether the right words were said in it."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

PAUSE_SECONDS = 2.5  # a breath between two sentences is shorter
PATIENCE_SECONDS = 10.0  # nobody said anything
MAX_SECONDS = 180.0
DEAF_SECONDS = 3.0  # a real microphone is never perfectly silent for so long
_QUIETEST, _LOUDEST = 0.012, 0.12  # limits of the threshold between room noise and voice, 1 being the loudest possible


class SpeechGate:
    """Fed with the level of the microphone, from 0 to 1. It never receives the audio itself."""

    def __init__(self, pause: float = PAUSE_SECONDS, patience: float = PATIENCE_SECONDS) -> None:
        self.pause, self.patience = pause, patience
        self.heard = 0.0  # seconds listened to
        self.spoken = 0.0  # seconds of it above the noise
        self._quiet = 0.0
        self._floor = _LOUDEST
        self._loudest = 0.0

    def level(self, level: float, seconds: float) -> None:
        self._loudest = max(self._loudest, level)
        self._floor = min(level, self._floor * (1 + 0.1 * seconds) + 0.00003)  # follows a fan being switched on, not a sentence
        self.heard += seconds
        if level > min(_LOUDEST, max(_QUIETEST, self._floor * 3)):
            self.spoken += seconds
            self._quiet = 0.0
        else:
            self._quiet += seconds

    @property
    def started(self) -> bool:
        return self.spoken >= 0.3  # a knock on the desk is not speech

    @property
    def finished(self) -> bool:
        return self.started and self._quiet >= self.pause

    @property
    def deaf(self) -> bool:
        """Nothing at all is being measured."""
        return self.heard >= DEAF_SECONDS and self._loudest < 0.0005

    @property
    def faint(self) -> bool:
        """Something is measured, but never as loud as a voice."""
        return self.heard > 1 and self._loudest >= 0.0005 and not self.started

    @property
    def silent(self) -> bool:
        return not self.started and self.heard >= self.patience


def _plain(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text.lower())
    return " ".join(re.sub(r"[^\w\s]", " ", "".join(c for c in folded if not unicodedata.combining(c))).split())


def closeness(heard: str, text: str) -> float:
    return SequenceMatcher(None, _plain(heard), _plain(text), autojunk=False).ratio()


def says(heard: str, text: str) -> bool:
    """The transcript never matches to the letter: numbers and names are written differently."""
    return not heard.strip() or closeness(heard, text) >= 0.6  # some models give no transcript
