"""Smoke local de MuScriptor directo con un arpegio procedural sin derechos de terceros."""

import asyncio
import json
import math
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from mtt_orchestrator.muscriptor_client import transcribe_with_muscriptor


def _piano_like_fixture(path: Path, sample_rate: int = 16_000) -> None:
    note_seconds = 0.8
    frequencies = (261.63, 329.63, 392.00, 523.25, 392.00, 329.63)
    pieces = []
    for frequency in frequencies:
        t = np.arange(round(note_seconds * sample_rate), dtype=np.float32) / sample_rate
        envelope = np.exp(-3.2 * t)
        signal = sum(
            (1.0 / harmonic**1.4) * np.sin(2 * math.pi * frequency * harmonic * t)
            for harmonic in range(1, 7)
        )
        pieces.append((0.32 * envelope * signal).astype(np.float32))
    audio = np.concatenate(pieces)
    sf.write(path, audio, sample_rate, subtype="PCM_16")


async def main() -> None:
    progress: list[tuple[int, int]] = []
    with tempfile.TemporaryDirectory(prefix="mtt-muscriptor-smoke-") as directory:
        fixture = Path(directory) / "piano-arpeggio.wav"
        _piano_like_fixture(fixture)
        started = time.perf_counter()
        result = await transcribe_with_muscriptor(
            fixture,
            base_url="http://127.0.0.1:8222",
            timeout_seconds=1800,
            client_id="mtt-procedural-smoke",
            on_progress=lambda completed, total: _record(progress, completed, total),
        )
        elapsed = time.perf_counter() - started
    print(
        json.dumps(
            {
                "elapsed_seconds": round(elapsed, 3),
                "progress": progress,
                "beat_grid": result.beat_grid,
                "instruments": {
                    instrument: {
                        "notes": len(events["notes"]),
                        "hits": len(events["hits"]),
                    }
                    for instrument, events in result.instruments.items()
                },
            },
            ensure_ascii=False,
        )
    )


async def _record(progress: list[tuple[int, int]], completed: int, total: int) -> None:
    progress.append((completed, total))


if __name__ == "__main__":
    asyncio.run(main())
