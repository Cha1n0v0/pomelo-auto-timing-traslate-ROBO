"""Small dependency-free PCM energy VAD with integer millisecond offsets."""

from __future__ import annotations

import math
import wave
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Segment:
    index: int
    start_ms: int
    end_ms: int

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms


@dataclass(frozen=True)
class SegmentSettings:
    ideal_min_ms: int = 3_000
    ideal_max_ms: int = 8_000
    max_ms: int = 15_000
    min_ms: int = 800
    silence_ms: int = 400
    padding_ms: int = 150
    frame_ms: int = 20
    silence_threshold: float = 0.018


def segment_wav(path: Path, settings: SegmentSettings | None = None) -> list[Segment]:
    config = settings or SegmentSettings()
    with wave.open(str(path), "rb") as audio:
        rate, channels, width, frame_count = audio.getframerate(), audio.getnchannels(), audio.getsampwidth(), audio.getnframes()
        if rate <= 0 or channels <= 0 or width != 2:
            raise ValueError("VAD 只接受 16-bit PCM WAV。")
        raw = audio.readframes(frame_count)
    bytes_per_frame = channels * 2
    frame_size = max(1, round(rate * config.frame_ms / 1000))
    energies: list[float] = []
    for offset in range(0, frame_count, frame_size):
        chunk = raw[offset * bytes_per_frame:min(frame_count, offset + frame_size) * bytes_per_frame]
        samples = [int.from_bytes(chunk[i:i + 2], "little", signed=True) for i in range(0, len(chunk), 2)]
        energies.append(math.sqrt(sum(sample * sample for sample in samples) / max(1, len(samples))) / 32768)
    if not energies:
        return []
    threshold = max(config.silence_threshold, max(energies) * 0.08)
    silent_frames = max(1, math.ceil(config.silence_ms / config.frame_ms))
    active = [energy >= threshold for energy in energies]
    regions: list[tuple[int, int]] = []
    start: int | None = None
    silence = 0
    for index, is_active in enumerate(active + [False]):
        if is_active and start is None:
            start = index
            silence = 0
        elif start is not None and not is_active:
            silence += 1
            if silence >= silent_frames:
                end = index - silence + 1
                regions.append((start * config.frame_ms, min(frame_count * 1000 // rate, end * config.frame_ms)))
                start = None
                silence = 0
    total_ms = frame_count * 1000 // rate
    padded = [(max(0, start - config.padding_ms), min(total_ms, end + config.padding_ms)) for start, end in regions]
    merged: list[tuple[int, int]] = []
    for start, end in padded:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    result: list[Segment] = []
    for start, end in merged:
        if end - start < config.min_ms:
            continue
        cursor = start
        while cursor < end:
            next_end = min(end, cursor + config.max_ms)
            result.append(Segment(len(result) + 1, int(cursor), int(next_end)))
            cursor = next_end
    return result
