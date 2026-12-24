"""When a voice message being recorded is over: listens for the pause that follows the speech."""

from __future__ import annotations

import array
import math

PAUSE_SECONDS = 2.5  # a breath between two sentences is shorter
PATIENCE_SECONDS = 10.0  # nobody said anything
MAX_SECONDS = 180.0
_SECONDS_PER_BYTE = 1 / 32000  # 16 kHz, 16 bit, mono
_QUIETEST, _LOUDEST = 350.0, 1500.0  # limits of the threshold between room noise and voice


class SpeechGate:
    """Fed with the microphone's audio. Time is counted on the audio itself, so a slow computer does not cut a sentence."""

    def __init__(self, pause: float = PAUSE_SECONDS, patience: float = PATIENCE_SECONDS) -> None:
        self.pause, self.patience = pause, patience
        self.heard = 0.0  # seconds of audio received
        self.spoken = 0.0  # seconds of it above the noise
        self._quiet = 0.0
        self._floor = _LOUDEST

    def feed(self, pcm: bytes) -> None:
        samples = array.array("h", pcm[: len(pcm) // 2 * 2])
        if not samples:
            return
        level = math.sqrt(sum(s * s for s in samples) / len(samples))
        seconds = len(samples) * 2 * _SECONDS_PER_BYTE
        self._floor = min(level, self._floor * 1.01 + 0.1)  # follows a fan being switched on, not a sentence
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
    def silent(self) -> bool:
        return not self.started and self.heard >= self.patience
