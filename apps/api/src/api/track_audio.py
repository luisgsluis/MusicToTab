"""Ficheros que se calculan a partir de una pista y se guardan junto al proyecto."""

import asyncio
import sys
from pathlib import Path

from mtt_core.models import AudioAsset

# Al cambiar un cálculo, subir su versión: lo guardado con la anterior deja de usarse.
WAVEFORM_VERSION = 1
PITCH_VERSION = 1
# Tonos que se guardan de cada pista: cada uno ocupa lo que un WAV entero.
KEPT_PITCHES = 2

# Cada transporte ocupa un núcleo y varios cientos de MB.
_shifting = asyncio.Semaphore(2)
_in_progress: dict[str, asyncio.Lock] = {}


def waveform_key(asset: AudioAsset) -> str:
    return f"projects/{asset.project_id}/waveforms/{asset.id}-{WAVEFORM_VERSION}.json"


def pitched_key(asset: AudioAsset, semitones: int) -> str:
    return f"projects/{asset.project_id}/pitched/{asset.id}/{semitones}-{PITCH_VERSION}.wav"


def kept_pitches(asset: AudioAsset) -> list[int]:
    return list((asset.meta or {}).get("pitched") or [])


def derived_keys(asset: AudioAsset) -> list[str]:
    """Lo que hay que borrar cuando se borra la pista."""
    return [waveform_key(asset), *(pitched_key(asset, value) for value in kept_pitches(asset))]


def preparing(key: str) -> asyncio.Lock:
    """Dos peticiones del mismo fichero no lo calculan dos veces."""
    return _in_progress.setdefault(key, asyncio.Lock())


async def shift_file(source: Path, target: Path, semitones: int) -> None:
    """Transporta en otro proceso: el motor no suelta el intérprete y pararía la API entera."""
    async with _shifting:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "api.audio_pitch",
            str(source),
            str(target),
            str(semitones),
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, error = await process.communicate()
        except BaseException:
            process.kill()
            raise
    if process.returncode != 0:
        raise RuntimeError(error.decode(errors="replace").strip().splitlines()[-1:])
